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
    df["Data"] = df["data"].dt.strftime("%Y-%m")
    df = df.groupby("Data", as_index=False)["valor"].last()
    return df.rename(columns={"valor": nome})

def get_yf_monthly(ticker, nome, start="1999-12-01"):
    # auto_adjust=False para usar explicitamente "Adj Close" (garante cupons/dividendos reinvestidos)
    hist = yf.download(ticker, start=start, progress=False, auto_adjust=False)
    if hist.empty:
        return pd.DataFrame(columns=["Data", nome])
    
    # Seleciona Adj Close se disponível; senão usa Close
    if isinstance(hist.columns, pd.MultiIndex):
        col_price = "Adj Close" if "Adj Close" in hist.columns.get_level_values(0) else "Close"
        price = hist[col_price].squeeze()
    else:
        col_price = "Adj Close" if "Adj Close" in hist.columns else "Close"
        price = hist[col_price].squeeze()

    monthly = price.resample("ME").last().pct_change() * 100
    df = monthly.reset_index()
    df.columns = ["data", nome]
    df["Data"] = df["data"].dt.strftime("%Y-%m")
    return df[["Data", nome]].dropna()

print("1) Baixando CDI mensal (BCB SGS 4391) e PTAX (BCB SGS 3698)...")
df_cdi = get_bcb_sgs(4391, "CDI")
df_ptax = get_bcb_sgs(3698, "PTAX")
df_ptax["PTAX_ret"] = df_ptax["PTAX"].pct_change()

print("2) Baixando Ibovespa, S&P 500 Total Return (^SP500TR), Global Agg com cupons (AGG Adj Close) e BTC...")
df_ibov = get_yf_monthly("^BVSP", "Ibovespa")
df_global_eq = get_yf_monthly("^SP500TR", "GLOBAL_EQ_USD")   # Total Return (com dividendos)
df_global_agg = get_yf_monthly("AGG", "GLOBAL_AGG_USD", start="2003-09-01")  # Adj Close (com cupons)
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

# Mescla automaticamente as séries ANBIMA/B3 se o arquivo anbima_b3.csv existir no repositório
if os.path.exists("anbima_b3.csv"):
    print("3) Mesclando anbima_b3.csv (IMA-S, IMA-B, IRF-M, IDA, IHFA, IFIX)...")
    df_extra = pd.read_csv("anbima_b3.csv", sep=";")
    df_extra["Data"] = df_extra["Data"].astype(str).str.slice(0, 7)
    base = base.merge(df_extra, on="Data", how="left")

# Remove o mês atual em aberto (evita distorção de mês incompleto)
mes_atual = datetime.today().strftime("%Y-%m")
base = base[(base["Data"] >= "2000-01") & (base["Data"] < mes_atual)].copy()

cols_ordem = [
    "Data", "CDI", "IMA-S", "IMA-B", "IRF-M", "IDA (isentos)",
    "IHFA", "Ibovespa", "IFIX", "Global Agg (R$)", "MSCI/S&P (R$)",
    "Alternativos", "BTC (R$)"
]
cols_finais = [c for c in cols_ordem if c in base.columns]
out = base[cols_finais].copy()

for c in cols_finais[1:]:
    out[c] = pd.to_numeric(out[c], errors="coerce").round(4)

out.to_csv("base_oficial_auditada.csv", sep=";", index=False, encoding="utf-8")
print(f"CSV salvo com sucesso: {len(out)} meses (último mês fechado: {out['Data'].max()}).")
