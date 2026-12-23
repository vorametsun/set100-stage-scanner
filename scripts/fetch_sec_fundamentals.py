#!/usr/bin/env python3
"""Build a compact snapshot of selected, comparable SEC EDGAR facts."""
import json
import os
import re
import sys
import time
from datetime import date
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from nasdaq100 import additional_ndx_stocks
from us_dr import additional_dr_stocks

ROOT = Path(__file__).resolve().parent.parent
TICKERS = "https://www.sec.gov/files/company_tickers.json"
FACTS = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json"
SUBMISSIONS = "https://data.sec.gov/submissions/CIK{cik:010d}.json"
OUTPUT = ROOT / "data/fundamentals-us.json"
CONTACT = os.environ.get("SEC_EDGAR_CONTACT", "").strip()
USER_AGENT = "STAGE Scanner " + CONTACT
FORMS = {"10-K", "10-Q", "20-F", "40-F", "10-K/A", "10-Q/A", "20-F/A", "40-F/A"}
METRICS = {
    "revenue": ("RevenueFromContractWithCustomerExcludingAssessedTax",
                "Revenues", "SalesRevenueNet", "Revenue"),
    "netIncome": ("NetIncomeLoss", "ProfitLossAttributableToOwnersOfParent", "ProfitLoss"),
    "operatingCashFlow": ("NetCashProvidedByUsedInOperatingActivities",
                          "CashFlowsFromUsedInOperatingActivities"),
}
CURRENCY = re.compile(r"[A-Z]{3}")
ACCESSION = re.compile(r"\d{10}-\d{2}-\d{6}")


def download(url):
    # At most four sequential requests per second, below SEC's published limit.
    time.sleep(0.25)
    request = Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    with urlopen(request, timeout=12) as response:
        return json.load(response)


def ticker_key(ticker):
    return ticker.strip().upper().replace(".", "-")


def duration(fact):
    return (date.fromisoformat(fact["end"]) - date.fromisoformat(fact["start"])).days


def eligible(series):
    for fact in series:
        if (fact.get("form") in FORMS and fact.get("start") and fact.get("end")
                and fact.get("filed") and ACCESSION.fullmatch(fact.get("accn", ""))
                and type(fact.get("val")) in (int, float)):
            yield fact


def earnings_history(facts):
    """Return diluted EPS with periods explicitly kept on their reported basis."""
    by_currency = {}
    for taxonomy, tag in (("us-gaap", "EarningsPerShareDiluted"), ("ifrs-full", "DilutedEarningsLossPerShare")):
        units = facts.get(taxonomy, {}).get(tag, {}).get("units", {})
        for unit, values in units.items():
            if re.fullmatch(r"[A-Z]{3}/shares", unit):
                by_currency[unit[:3]] = list(eligible(values))
    if not any(by_currency.values()):
        return None
    currency, data = max(by_currency.items(),
                         key=lambda pair: max((fact["end"] for fact in pair[1]), default=""))
    quarterly = [fact for fact in data if fact["form"].split("/")[0] == "10-Q"
                 and 75 <= duration(fact) <= 105]
    annual = [fact for fact in data if fact["form"].split("/")[0] != "10-Q"
              and 350 <= duration(fact) <= 380]

    def recent(records):
        return sorted(records, key=lambda fact: (fact["end"], fact["filed"], fact["accn"]), reverse=True)

    def public(fact):
        return {k: fact[k] for k in ("start", "end", "filed", "val", "accn")}

    yearly = {}
    for fact in recent(annual):
        yearly.setdefault(fact["end"], public(fact))
    quarter = None
    if quarterly:
        latest = recent(quarterly)[0]
        prior = next((fact for fact in quarterly if fact["accn"] == latest["accn"]
                      and 357 <= (date.fromisoformat(latest["end"]) - date.fromisoformat(fact["end"])).days <= 374
                      and abs(duration(latest) - duration(fact)) <= 8), None)
        quarter = {**public(latest), "prior": prior["val"] if prior is not None else None}
    return {"currency": currency, "quarter": quarter, "years": list(yearly.values())[:3]}


def summarize(document, cik):
    facts = document.get("facts", {})
    series = {metric: [] for metric in METRICS}
    candidates = []
    for metric, tags in METRICS.items():
        for taxonomy in ("us-gaap", "ifrs-full"):
            for tag in tags:
                units = facts.get(taxonomy, {}).get(tag, {}).get("units", {})
                for currency, values in units.items():
                    if not CURRENCY.fullmatch(currency):
                        continue
                    observations = list(eligible(values))
                    series[metric].append((currency, observations))
                    for fact in observations:
                        days = duration(fact)
                        annual = fact["form"].split("/")[0] != "10-Q"
                        if (annual and 350 <= days <= 380) or (not annual and 75 <= days <= 105):
                            candidates.append(fact)
    if not candidates:
        return None

    anchor = max(candidates, key=lambda fact: (fact["end"], fact["filed"], fact["accn"]))
    start, end, accession = anchor["start"], anchor["end"], anchor["accn"]
    result = {}
    for metric, entries in series.items():
        for currency, values in entries:
            compatible = [fact for fact in values if fact["accn"] == accession]
            current = next((fact for fact in compatible
                            if fact["start"] == start and fact["end"] == end), None)
            if current is None:
                continue
            prior = next((fact for fact in compatible
                          if 357 <= (date.fromisoformat(end) - date.fromisoformat(fact["end"])).days <= 374
                          and abs(duration(fact) - duration(current)) <= 8), None)
            result[metric] = {"value": current["val"], "currency": currency,
                              "prior": prior["val"] if prior else None}
            break
    if not result:
        return None
    return {"cik": cik, "start": start, "end": end, "filed": anchor["filed"], "form": anchor["form"],
            "url": f"https://www.sec.gov/Archives/edgar/data/{cik}/{accession.replace('-', '')}/{accession}-index.html",
            "metrics": result, "earnings": earnings_history(facts)}


def issuer_facts(cik):
    """Distinguish a recent listing with no periodic filings from a failed download."""
    try:
        doc = download(FACTS.format(cik=cik))
    except HTTPError as exc:
        if exc.code != 404:
            raise
        issuer = download(SUBMISSIONS.format(cik=cik))
        filings = issuer.get("filings", {})
        forms = filings.get("recent", {}).get("form")
        if (str(issuer.get("cik", "")).lstrip("0") == str(cik)
                and filings.get("files") == [] and isinstance(forms, list) and forms
                and not FORMS.intersection(forms)):
            return None
        raise
    if not isinstance(doc.get("facts"), dict) or ("cik" in doc and int(doc["cik"]) != int(cik)):
        raise ValueError("Invalid issuer facts")
    return summarize(doc, cik)


def save_snapshot(rows, refreshed, no_eligible):
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=OUTPUT.parent, delete=False) as file:
        json.dump({"rows": rows, "updated": date.today().isoformat(), "refreshed": refreshed,
                   "noEligible": sorted(no_eligible)}, file, allow_nan=False, separators=(",", ":"), sort_keys=True)
        file.write("\n")
    Path(file.name).replace(OUTPUT)


def main():
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", CONTACT):
        if os.environ.get("GITHUB_OUTPUT"):
            with open(os.environ["GITHUB_OUTPUT"], "a") as out:
                print("reason=contact", file=out)
        sys.exit("::error::Set SEC_EDGAR_CONTACT to a monitored email address for SEC access.")
    symbols = [line.strip() for line in (ROOT / "config/sp500.txt").read_text().splitlines()
               if line.strip() and not line.startswith("#")]
    if not symbols:
        raise RuntimeError("S&P 500 universe is empty")
    issuer_map = {ticker_key(entry["ticker"]): entry["cik_str"]
                  for entry in download(TICKERS).values()}
    if sum(ticker_key(symbol) in issuer_map for symbol in symbols) < len(symbols) * 0.8:
        raise RuntimeError("Too few symbols matched the SEC issuer list")
    dr = additional_dr_stocks(symbols)
    ndx = additional_ndx_stocks(symbols, dr, ROOT / "config/nasdaq100.json")
    symbols.extend(dr)
    symbols.extend(ndx)
    previous = json.loads(OUTPUT.read_text())["rows"] if OUTPUT.exists() else {}
    rows = {}
    issuers = {}
    no_facts = set()
    no_eligible = []
    successes = 0
    consecutive_errors = 0
    for symbol in symbols:
        cik = issuer_map.get(ticker_key(symbol))
        stored = previous.get(symbol)
        if cik is None:
            print(f"{symbol}: no current SEC ticker mapping", file=sys.stderr)
        if stored and cik is not None and stored.get("cik") != cik:
            print(f"{symbol}: issuer changed to CIK {cik}, excluding predecessor filings", file=sys.stderr)
            stored = None
        if cik is not None and cik not in issuers:
            try:
                issuers[cik] = issuer_facts(cik)
                if issuers[cik] is None:
                    no_facts.add(cik)
                    print(f"{symbol}: no eligible periodic facts for CIK {cik}", file=sys.stderr)
                consecutive_errors = 0
            except (HTTPError, URLError, TimeoutError, ValueError) as exc:
                if isinstance(exc, HTTPError) and exc.code in (403, 429):
                    raise RuntimeError("SEC rate/access limit; kept the previous snapshot") from exc
                consecutive_errors += 1
                if consecutive_errors >= 5:
                    raise RuntimeError("Repeated SEC errors; kept the previous snapshot") from exc
                print(f"{symbol}: SEC data unavailable ({exc})", file=sys.stderr)
                issuers[cik] = None
        if cik in no_facts:
            no_eligible.append(symbol)
        current = issuers.get(cik)
        if current:
            successes += 1
            if stored and (stored["end"], stored["filed"]) > (current["end"], current["filed"]):
                rows[symbol] = stored
            else:
                rows[symbol] = current
        elif stored:
            rows[symbol] = stored
    if not successes:
        raise RuntimeError("No eligible SEC filings retrieved; kept the previous snapshot")
    save_snapshot(rows, successes, no_eligible)
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a") as out:
            print("no_eligible=" + ",".join(s for s in no_eligible if re.fullmatch(r"[A-Z0-9.-]+", s)), file=out)
    print(f"EDGAR: {successes} symbols refreshed; {len(rows)}/{len(symbols)} have published facts.")


if __name__ == "__main__":
    try:
        main()
    except HTTPError as exc:
        sys.exit(f"::error::SEC HTTP {exc.code}; previous snapshot preserved. Check SEC contact and access.")
