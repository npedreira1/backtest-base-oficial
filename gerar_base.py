import os
import pandas as pd
import requests
import yfinance as yf
from datetime import datetime


def _sgs_json(codigo, data_inicial, data_final):
    url = (
        f"https://api.bcb.gov.br/dados/serie/bcdata.sgs.{codigo}/dados"
        f"?formato=json&dataInicial={data_inicial}&dataFinal={data_final}"
    )
    resp = requests.get(url, timeout=60)
    resp.raise_for_status()
    return pd.DataFrame(resp.json())


def get_bcb_sgs_mensal(codigo, nome, data_inicial="01/01/2000"):
    """Séries que o BCB já publica como mensais (ex.: 4391 CDI acumulado no mês)."""
    data_final = datetime.today().strftime("%d/%m/%Y")
    df = _sgs_json(codigo, data_inicial, data_final)
    df["data"] = pd.to_datetime(df["data"], dayfirst=True)
    df["valor"] = pd.to_numeric(df["valor"], errors="coerce")
    df = df.dropna(subset=["data", "valor"]).sort_values("data")
    df["Data"] = df["data"].dt.strftime("%Y-%m")
    df = df.groupby("Data", as_index=False)["valor"].last()
    return df.rename(columns={"valor": nome}).sort_values("Data")


def get_ptax_fim_de_mes(ano_inicial=1999):
    """
    PTAX de venda DIÁRIA (SGS 1), fechamento do último dia útil de cada mês.
    A API diária do BCB aceita no máximo 10 anos por consulta, por isso baixa em blocos.
    Começa em 1999 para ter dez/1999 e calcular o retorno de jan/2000.
    """
    hoje = datetime.today()
    partes = []
    ano = ano_inicial
    while ano <= hoje.year:
        ano_fim = min(ano + 9, hoje.year)
        di = f"01/01/{ano}"
        df_ = f"31/12/{ano_fim}" if ano_fim < hoje.year else hoje.strftime("%d/%m/%Y")
        partes.append(_sgs_json(1, di, df_))
        ano = ano_fim + 1
    df = pd.concat(partes, ignore_index=True)
    df["data"] = pd.to_datetime(df["data"], dayfirst=True)
    df["valor"] = pd.to_numeric(df["valor"], errors="coerce")
    df = df.dropna(subset=["data", "valor"]).drop_duplicates("data").sort_values("data")
    df["Data"] = df["data"].dt.strftime("%Y-%m")
    fim = df.groupby("Data", as_index=False).last()  # último dia útil do mês
    fim = fim.rename(columns={"valor": "PTAX", "data": "Dia_PTAX"})
    fim["PTAX_ret"] = fim["PTAX"].pct_change()
    return fim[["Data", "Dia_PTAX", "PTAX", "PTAX_ret"]]


def get_yf_monthly(ticker, nome, start="1999-12-01"):
    hist = yf.download(ticker, start=start, progress=False, auto_adjust=False)
    if hist.empty:
        return pd.DataFrame(columns=["Data", nome])
    if isinstance(hist.columns, pd.MultiIndex):
        col_price = "Adj Close" if "Adj Close" in hist.columns.get_level_values(0) else "Close"
    else:
        col_price = "Adj Close" if "Adj Close" in hist.columns else "Close"
    price = hist[col_price].squeeze()
    monthly = price.sort_index().resample("ME").last().pct_change() * 100
    df = monthly.reset_index()
    df.columns = ["data", nome]
    df["Data"] = df["data"].dt.strftime("%Y-%m")
    return df[["Data", nome]].dropna().sort_values("Data")


print("1) Baixando CDI mensal (BCB SGS 4391) e PTAX de venda diária (BCB SGS 1, fim de mês)...")
df_cdi = get_bcb_sgs_mensal(4391, "CDI")
df_ptax = get_ptax_fim_de_mes()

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

# Conversão para reais: (1 + ret_USD) * (1 + ret_PTAX_fim_de_mes) - 1
base["MSCI/S&P (R$)"] = ((1 + base["GLOBAL_EQ_USD"] / 100) * (1 + base["PTAX_ret"]) - 1) * 100
base["Global Agg (R$)"] = ((1 + base["GLOBAL_AGG_USD"] / 100) * (1 + base["PTAX_ret"]) - 1) * 100
base["BTC (R$)"] = ((1 + base["BTC_USD"] / 100) * (1 + base["PTAX_ret"]) - 1) * 100

if os.path.exists("anbima_b3.csv"):
    print("3) Mesclando anbima_b3.csv (IMA-S, IMA-B, IRF-M, IDA, IHFA, IFIX)...")
    df_extra = pd.read_csv("anbima_b3.csv", sep=";")
    df_extra["Data"] = df_extra["Data"].astype(str).str.slice(0, 7)
    base = base.merge(df_extra, on="Data", how="left")

# Mantém só meses fechados
mes_atual = datetime.today().strftime("%Y-%m")
base = base[(base["Data"] >= "2000-01") & (base["Data"] < mes_atual)].sort_values("Data").copy()

cols_ordem = [
    "Data", "CDI", "IMA-S", "IMA-B", "IRF-M", "IDA (isentos)", "IHFA",
    "Ibovespa", "IFIX", "Global Agg (R$)", "MSCI/S&P (R$)", "Alternativos", "BTC (R$)",
]
cols_finais = [c for c in cols_ordem if c in base.columns]
out = base[cols_finais].copy()
for c in cols_finais[1:]:
    out[c] = pd.to_numeric(out[c], errors="coerce").round(4)

print("\n=== AUDITORIA AUTOMÁTICA: PTAX DE FIM DE MÊS (ÚLTIMOS 3 MESES FECHADOS) ===")
ult = sorted(out["Data"].unique())[-3:]
print(df_ptax[df_ptax["Data"].isin(ult)].to_string(index=False))
print("\nRetornos em USD dos mesmos meses:")
aud = df_global_eq.merge(df_global_agg, on="Data", how="outer").merge(df_btc_usd, on="Data", how="outer")
print(aud[aud["Data"].isin(ult)].to_string(index=False))
print("\nLinhas finais gravadas no CSV (%):")
cols_check = [c for c in ["Data", "CDI", "Ibovespa", "Global Agg (R$)", "MSCI/S&P (R$)", "BTC (R$)"] if c in out.columns]
print(out[out["Data"].isin(ult)][cols_check].to_string(index=False))

# Alerta automático: variação mensal do dólar fora do comum
alerta = df_ptax[(df_ptax["Data"].isin(out["Data"])) & (df_ptax["PTAX_ret"].abs() > 0.08)]
if len(alerta):
    print("\nATENÇÃO: meses com variação da PTAX acima de 8% (confira se são reais):")
    print(alerta.to_string(index=False))
print("==========================================================================\n")

out.to_csv("base_oficial_auditada.csv", sep=";", index=False, encoding="utf-8")
print(f"CSV salvo: {len(out)} meses (último mês fechado: {out['Data'].max()}).")
