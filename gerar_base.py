import os
import pandas as pd
import requests
import yfinance as yf
from datetime import datetime


def get_bcb_sgs(codigo, nome, data_inicial="01/01/2000"):
    data_final = datetime.today().strftime("%d/%m/%Y")
    url = (
        f"https://api.bcb.gov.br/dados/serie/bcdata.sgs.{codigo}/dados"
        f"?formato=json&dataInicial={data_inicial}&dataFinal={data_final}"
    )
    resp = requests.get(url, timeout=30)
    resp.raise_for_status()

    df = pd.DataFrame(resp.json())
    df["data"] = pd.to_datetime(df["data"], dayfirst=True)
    df["valor"] = pd.to_numeric(df["valor"], errors="coerce")
    df = df.dropna(subset=["data", "valor"]).sort_values("data")
    df["Data"] = df["data"].dt.strftime("%Y-%m")
    df = df.groupby("Data", as_index=False)["valor"].last()
    return df.rename(columns={"valor": nome}).sort_values("Data")


def get_yf_monthly(ticker, nome, start="1999-12-01"):
    hist = yf.download(ticker, start=start, progress=False, auto_adjust=False)
    if hist.empty:
        return pd.DataFrame(columns=["Data", nome])

    if isinstance(hist.columns, pd.MultiIndex):
        col_price = "Adj Close" if "Adj Close" in hist.columns.get_level_values(0) else "Close"
        price = hist[col_price].squeeze()
    else:
        col_price = "Adj Close" if "Adj Close" in hist.columns else "Close"
        price = hist[col_price].squeeze()

    monthly = price.sort_index().resample("ME").last().pct_change() * 100
    df = monthly.reset_index()
    df.columns = ["data", nome]
    df["Data"] = df["data"].dt.strftime("%Y-%m")
    return df[["Data", nome]].dropna().sort_values("Data")


print("1) Baixando CDI mensal (BCB SGS 4391) e PTAX (BCB SGS 3698)...")
df_cdi = get_bcb_sgs(4391, "CDI")
df_ptax = get_bcb_sgs(3698, "PTAX")
df_ptax["PTAX_ret"] = df_ptax["PTAX"].pct_change()

print("2) Baixando Ibovespa, S&P 500 Total Return (^SP500TR), AGG (Adj Close) e BTC...")
df_ibov = get_yf_monthly("^BVSP", "Ibovespa")
df_global_eq = get_yf_monthly("^SP500TR", "GLOBAL_EQ_USD")
df_global_agg = get_yf_monthly("AGG", "GLOBAL_AGG_USD", start="2003-09-01")
df_btc_usd = get_yf_monthly("BTC-USD", "BTC_USD", start="2014-09-01")

base = df_cdi.merge(df_ptax[["Data", "PTAX_ret"]], on="Data", how="left")
base = base.merge(df_ibov, on="Data", how="left")
base = base.merge(df_global_eq, on="Data", how="left")
base = base.merge(df_global_agg, on="Data", how="left")
base = base.merge(df_btc_usd, on="Data", how="left")

# Conversão exata para Reais: (1 + ret_USD) * (1 + ret_PTAX) - 1
base["MSCI/S&P (R$)"] = ((1 + base["GLOBAL_EQ_USD"] / 100) * (1 + base["PTAX_ret"]) - 1) * 100
base["Global Agg (R$)"] = ((1 + base["GLOBAL_AGG_USD"] / 100) * (1 + base["PTAX_ret"]) - 1) * 100
base["BTC (R$)"] = ((1 + base["BTC_USD"] / 100) * (1 + base["PTAX_ret"]) - 1) * 100

# Mescla automaticamente as séries ANBIMA/B3 se anbima_b3.csv existir
if os.path.exists("anbima_b3.csv"):
    print("3) Mesclando anbima_b3.csv (IMA-S, IMA-B, IRF-M, IDA, IHFA, IFIX)...")
    df_extra = pd.read_csv("anbima_b3.csv", sep=";")
    df_extra["Data"] = df_extra["Data"].astype(str).str.slice(0, 7)
    base = base.merge(df_extra, on="Data", how="left")

# Remove o mês atual em aberto (mantém apenas meses fechados)
mes_atual = datetime.today().strftime("%Y-%m")
base = base[(base["Data"] >= "2000-01") & (base["Data"] < mes_atual)].sort_values("Data").copy()

cols_ordem = [
    "Data",
    "CDI",
    "IMA-S",
    "IMA-B",
    "IRF-M",
    "IDA (isentos)",
    "IHFA",
    "Ibovespa",
    "IFIX",
    "Global Agg (R$)",
    "MSCI/S&P (R$)",
    "Alternativos",
    "BTC (R$)",
]
cols_finais = [c for c in cols_ordem if c in base.columns]
out = base[cols_finais].copy()

for c in cols_finais[1:]:
    out[c] = pd.to_numeric(out[c], errors="coerce").round(4)

print("\n=== AUDITORIA AUTOMÁTICA: PTAX E AGG (OUT/2026 E NOV/2026) ===")
print("1) PTAX (BCB SGS 3698 - últimos dias úteis de out/2026 e nov/2026):")
ptax_check = df_ptax[df_ptax["Data"].isin(["2026-10", "2026-11"])]
print(ptax_check.to_string(index=False))

print("\n2) AGG (Yahoo Finance - fechamentos diários perto da virada):")
agg_raw = yf.download("AGG", start="2026-10-25", end="2026-12-05", progress=False, auto_adjust=False)
print(agg_raw[["Close", "Adj Close"]].to_string())

print("\n3) Retorno mensal calculado (AGG em USD):")
print(df_global_agg[df_global_agg["Data"].isin(["2026-10", "2026-11"])].to_string(index=False))

print("\n4) Linha final gravada no CSV para 2026-11 (%):")
cols_check = [c for c in ["Data", "CDI", "Ibovespa", "Global Agg (R$)", "MSCI/S&P (R$)", "BTC (R$)"] if c in out.columns]
print(out[out["Data"] == "2026-11"][cols_check].to_string(index=False))
print("==============================================================\n")

out.to_csv("base_oficial_auditada.csv", sep=";", index=False, encoding="utf-8")
print(f"\nCSV salvo com sucesso: {len(out)} meses (último mês fechado: {out['Data'].max()}).")
