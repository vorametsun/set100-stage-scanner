import requests, time, json
H = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124.0 Safari/537.36",
     "Accept": "application/json", "Referer": "https://www.set.or.th/th/home"}
s = requests.Session(); s.headers.update(H)
B = "https://www.set.or.th/api/set"
def show(p, n=400):
    try:
        r = s.get(B + p, timeout=25); t = r.text
        print(r.status_code, p, len(t)); print("   ", t[:n].replace("\n", " "))
        return r
    except Exception as e: print("ERR", p, e)
for per in ["3Y", "5Y", "MAX", "YTD"]:
    r = show(f"/index/SET/chart-quotation?period={per}&accumulated=false", 200)
    try:
        q = r.json()["quotations"]; print("    n=", len(q), q[0]["datetime"], q[-1]["datetime"], sorted(q[0].keys()))
    except Exception as e: print("   parse", e)
show("/index/SET/historical-trading?lang=en", 600)
show("/stock/PTT/historical-trading?lang=en", 400)
show("/stock/PTT/chart-quotation?period=3Y&accumulated=false", 200)
show("/stock/PTT/profile?lang=en", 1500)
show("/stock/PTT/highlight-data?lang=en", 1500)
show("/index/SET100/composition?lang=en", 300)
r = s.get(B + "/index/SET100/composition?lang=en", timeout=25).json()
print("composition keys", list(r.keys()), list(r["composition"].keys()), len(r["composition"]["stockInfos"]), sorted(r["composition"]["stockInfos"][0].keys()))
show("/stock/PTT/company-highlight/financial-data?lang=en", 2500)
# rate test: 100 sequential requests
syms = [x["symbol"] for x in r["composition"]["stockInfos"]]
t = time.time(); codes = {}
for sym in syms:
    c = s.get(f"{B}/stock/{sym}/highlight-data?lang=en", timeout=25).status_code; codes[c] = codes.get(c, 0) + 1
    time.sleep(0.2)
print("100 highlight requests", codes, round(time.time() - t, 1), "s")
