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
    hist = yf.download(ticker, start=start, progress=False, auto_adjust=True)
    if hist.empty:
        return pd.DataFrame(columns=["Data", nome])
    close = hist["Close"].squeeze()
    monthly = close.resample("ME").last().pct_change() * 100
    df = monthly.reset_index()
    df.columns = ["data", nome]
    df["Data"] = df["data"].dt.strftime("%Y-%m")
    return df[["Data", nome]].dropna()

print("1) Baixando CDI mensal (BCB SGS 4391) e PTAX (BCB SGS 3698)...")
df_cdi = get_bcb_sgs(4391, "CDI")
df_ptax = get_bcb_sgs(3698, "PTAX")
df_ptax["PTAX_ret"] = df_ptax["PTAX"].pct_change()

print("2) Baixando Ibovespa, S&P 500 e BTC via yfinance...")
df_ibov = get_yf_monthly("^BVSP", "Ibovespa")
df_sp500_usd = get_yf_monthly("^GSPC", "SP500_USD")
df_btc_usd = get_yf_monthly("BTC-USD", "BTC_USD", start="2014-09-01")

base = df_cdi.merge(df_ptax[["Data", "PTAX_ret"]], on="Data", how="left")
base = base.merge(df_ibov, on="Data", how="left")
base = base.merge(df_sp500_usd, on="Data", how="left")
base = base.merge(df_btc_usd, on="Data", how="left")

base["MSCI/S&P (R$)"] = ((1 + base["SP500_USD"] / 100) * (1 + base["PTAX_ret"]) - 1) * 100
base["BTC (R$)"] = ((1 + base["BTC_USD"] / 100) * (1 + base["PTAX_ret"]) - 1) * 100
base = base[base["Data"] >= "2000-01"].copy()

cols_finais = ["Data", "CDI", "Ibovespa", "MSCI/S&P (R$)", "BTC (R$)"]
out = base[cols_finais].copy()
for c in cols_finais[1:]:
    out[c] = out[c].round(4)

out.to_csv("base_oficial_auditada.csv", sep=";", index=False, encoding="utf-8")
print(f"CSV salvo com sucesso: {len(out)} meses.")
