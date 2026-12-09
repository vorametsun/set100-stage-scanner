"""One-off check: can GitHub Actions reach set.or.th / settrade.com JSON endpoints?"""
import requests
H = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36",
     "Accept": "application/json, text/plain, */*", "Accept-Language": "th,en;q=0.8"}
TESTS = {
    "https://www.set.or.th": ["/th/home", "/api/set/stock/PTT/profile?lang=th", "/api/set/stock/PTT/info?lang=th",
        "/api/set/stock/PTT/highlight-data?lang=th", "/api/set/factsheet/PTT/highlight-data?lang=th",
        "/api/set/stock/PTT/company-highlight/financial-data?lang=th", "/api/set/index/SET/info",
        "/api/set/index/SET/chart-quotation?period=1Y&accumulated=false", "/api/set/index/SET100/composition?lang=th"],
    "https://www.settrade.com": ["/th/home", "/api/set/stock/PTT/info", "/api/set/stock/PTT/profile?lang=th",
        "/api/set/index/SET/info", "/api/set/stock/PTT/company-highlight/financial-data?lang=th"],
}
for base, paths in TESTS.items():
    s = requests.Session(); s.headers.update(H)
    for p in paths:
        try:
            r = s.get(base + p, timeout=25, headers={"Referer": base + "/th/home"})
            body = r.text.replace("\n", " ")[:300]
            print(f"{r.status_code} {r.headers.get('content-type','')[:30]:30} {base}{p}\n    {body}")
        except Exception as e:
            print(f"ERR {base}{p}: {e}")
