#!/usr/bin/env python3
"""Build a compact snapshot of selected, comparable SEC EDGAR facts."""
import json
import math
import os
import re
import sys
import time
from datetime import date
from functools import lru_cache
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
    "shareBasedComp": ("ShareBasedCompensation",),
}
# Restrict receivables to current trade/accounts receivables. Do not substitute
# broader 'trade and other' balances, allowances or movements in working capital.
BALANCES = {
    "receivables": (("us-gaap", "AccountsReceivableNetCurrent"),
                    ("ifrs-full", "CurrentTradeReceivables")),
    "inventory": (("us-gaap", "InventoryNet"), ("ifrs-full", "Inventories")),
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


def iso_day(value):
    try:
        return date.fromisoformat(value).isoformat() == value
    except (TypeError, ValueError):
        return False


def eligible(series):
    for fact in series:
        if (fact.get("form") in FORMS and all(iso_day(fact.get(k)) for k in ("start", "end", "filed"))
                and fact["start"] <= fact["end"] <= fact["filed"]
                and isinstance(fact.get("accn"), str) and ACCESSION.fullmatch(fact["accn"])
                and type(fact.get("val")) in (int, float) and math.isfinite(fact["val"])):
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


def selected_metric(observations, anchor, currency, concept, basis):
    """Keep only unambiguous facts from the anchor filing and a like year-ago period."""
    def unique(values):
        distinct = {(f.get("start"), f["end"], f["val"]): f for f in values}
        return next(iter(distinct.values())) if len(distinct) == 1 else None

    matched = [f for f in observations if f.get("accn") == anchor["accn"]
               and f.get("form") == anchor["form"] and f.get("filed") == anchor["filed"]
               and (not anchor.get("fp") or f.get("fp") in (None, anchor["fp"]))
               and (not anchor.get("fy") or f.get("fy") in (None, anchor["fy"]))
               and type(f.get("val")) in (int, float) and math.isfinite(f["val"]) and iso_day(f.get("end"))]
    current = unique(f for f in matched if f["end"] == anchor["end"])
    if not current:
        return None
    prior = unique(f for f in matched
                   if 357 <= (date.fromisoformat(current["end"]) - date.fromisoformat(f["end"])).days <= 374
                   and (basis == "instant" or abs(duration(f) - duration(current)) <= 8))
    return {"value": current["val"], "currency": currency, "concept": concept, "basis": basis,
            "start": current.get("start"), "end": current["end"],
            "prior": prior["val"] if prior else None, "priorStart": prior.get("start") if prior else None,
            "priorEnd": prior["end"] if prior else None}


def _extract(document, cik, target=None):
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
                    series[metric].append((currency, f"{taxonomy}:{tag}", observations))
                    for fact in observations:
                        # SBC is supplementary; it cannot establish the financial period.
                        if metric == "shareBasedComp" or fact["end"] > fact["filed"]:
                            continue
                        if target and identity(fact) != identity(target):
                            continue
                        days = duration(fact)
                        annual = fact["form"].split("/")[0] != "10-Q"
                        if (annual and 350 <= days <= 380) or (not annual and 75 <= days <= 105):
                            candidates.append(fact)
    if not candidates:
        return None

    anchor = max(candidates, key=lambda fact: (fact["end"], fact["filed"], fact["accn"]))
    start, end, accession = anchor["start"], anchor["end"], anchor["accn"]
    quarterly = anchor["form"].split("/")[0] == "10-Q"
    basis = "quarter" if quarterly else "annual"
    result = {}
    for metric, entries in series.items():
        for currency, concept, values in entries:
            if result and currency != next(iter(result.values()))["currency"]:
                continue
            compatible = (f for f in values if f["end"] != end or f["start"] == start)
            selected = selected_metric(compatible, anchor, currency, concept, basis)
            if selected:
                result[metric] = selected
                break
    if not result:
        return None

    # Attach balances and cumulative cash flows only in the same currency as
    # the selected income statement. Neither type may become an anchor.
    currency = next(iter(result.values()))["currency"]
    for metric, concepts in BALANCES.items():
        for taxonomy, tag in concepts:
            units = facts.get(taxonomy, {}).get(tag, {}).get("units", {})
            balances = (f for f in units.get(currency, []) if not f.get("start"))
            selected = selected_metric(balances, anchor, currency, f"{taxonomy}:{tag}", "instant")
            if selected:
                result[metric] = selected
                break
    # A Q2/Q3 filing often reports only cumulative cash flows. Never relabel
    # them as a standalone quarter or infer a quarterly value by subtraction.
    span = {"Q2": (165, 200), "Q3": (255, 290)}.get(anchor.get("fp"))
    if quarterly and span:
        for metric in ("operatingCashFlow", "shareBasedComp", "netIncome", "revenue"):
            for unit, concept, values in series[metric]:
                if unit != currency:
                    continue
                ytd = (f for f in values if f.get("fp") == anchor["fp"] and span[0] <= duration(f) <= span[1])
                selected = selected_metric(ytd, anchor, currency, concept, "ytd")
                if selected:
                    result[metric + "Ytd"] = selected
                    break
    return {"cik": cik, "start": start, "end": end, "filed": anchor["filed"], "form": anchor["form"],
            "accn": accession, "fiscalYear": anchor.get("fy"), "fiscalPeriod": anchor.get("fp"),
            "url": f"https://www.sec.gov/Archives/edgar/data/{cik}/{accession.replace('-', '')}/{accession}-index.html",
            "metrics": result, "earnings": earnings_history(facts)}


def identity(fact):
    return fact["end"], fact["filed"], fact["accn"], fact["form"]


def filing_ref(cik, fact):
    accn = fact["accn"]
    return {"accession": accn, "filedDate": fact["filed"], "form": fact["form"],
            "url": f"https://www.sec.gov/Archives/edgar/data/{cik}/{accn.replace('-', '')}/{accn}-index.html"}


@lru_cache(maxsize=1)
def _reference_table(path):
    try:
        table = json.loads(path.read_text(encoding="utf-8"))
        return table if isinstance(table, dict) else {}
    except (OSError, ValueError):
        return {}


def reviewed_index(cik, extracted, evidence):
    """An individual public EDGAR index can establish a period, never filing completeness."""
    key = str(int(cik))
    entry = _reference_table(ROOT / "config/sec_filing_references.json").get(key)
    if not isinstance(entry, dict):
        return None
    accn, form = entry.get("accession"), entry.get("form")
    end, filed, reviewed = (entry.get(k) for k in ("periodOfReport", "filedDate", "reviewedOn"))
    if (not isinstance(accn, str) or not ACCESSION.fullmatch(accn)
            or not isinstance(form, str) or form not in FORMS
            or not all(iso_day(d) for d in (end, filed, reviewed))
            or not end <= filed <= reviewed <= date.today().isoformat()):
        return None
    ref = dict(end=end, filed=filed, accn=accn, form=form)
    url = filing_ref(key, ref)["url"]
    if entry.get("url") not in (url, url[:-1]):  # EDGAR uses both .html and .htm
        return None
    for candidate in (extracted, evidence):
        if not candidate:
            continue
        if (identity(candidate)[:2] > (end, filed)
                or (candidate["filed"] == filed and
                    (candidate["accn"], candidate["form"]) != (accn, form))):
            return None
    return dict(ref, url=entry["url"], indexReviewedOn=reviewed)


def read_submissions(cik):
    """Use an optional preloaded EDGAR Submissions export. Never request another URL."""
    folder = os.environ.get("SEC_SUBMISSIONS_DIR")
    if not folder:
        return None
    try:
        return json.loads((Path(folder) / f"CIK{int(cik):010d}.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        return {}  # invalid evidence, distinct from an absent export


def submission_history(doc, cik):
    """Latest reported period in the supplied recent table, with a deterministic amendment tie-break."""
    if int(doc["cik"]) != int(cik):
        raise ValueError("SEC submissions: CIK mismatch")
    recent = doc["filings"]["recent"]
    forms = recent["form"]
    count = len(forms)
    columns = ("form", "filingDate", "reportDate", "accessionNumber")
    if not all(isinstance(recent[name], list) and len(recent[name]) == count for name in columns):
        raise ValueError("SEC submissions: mismatched columns")
    items = recent.get("items")
    has_items = isinstance(items, list) and len(items) == count
    candidates, warnings = [], []
    for i, form in enumerate(forms):
        if form not in FORMS | {"NT 10-Q", "NT 10-K", "8-K", "8-K/A"}:
            continue
        filed, end, accn = (recent[name][i] for name in columns[1:])
        if not ACCESSION.fullmatch(accn) or date.fromisoformat(filed).isoformat() != filed:
            raise ValueError("SEC submissions: bad filing identity")
        entry = {"accn": accn, "filed": filed, "form": form, "end": end}
        if form in FORMS:
            if date.fromisoformat(end).isoformat() != end or end > filed:
                raise ValueError("SEC submissions: bad report date")
            candidates.append(entry)
        if form in {"NT 10-Q", "NT 10-K", "10-Q/A", "10-K/A"}:
            warnings.append(filing_ref(cik, entry))
        if form in {"8-K", "8-K/A"} and has_items:
            hits = sorted(set(re.findall(r"(?<![\d.])(?:4\.02|1\.05|3\.01)(?![\d.])", items[i] or "")))
            if hits:
                warnings.append({**filing_ref(cik, entry), "items": hits})
    return max(candidates, key=identity, default=None), warnings, has_items


def latest_evidence(facts):
    """Detect newer duration facts, including non-standalone cash flows and EPS.

    A Companyfacts end date alone does not certify the EDGAR period of report.
    Ignore balances, cover-page dates and forward periods as filing anchors.
    """
    names = {name for tags in METRICS.values() for name in tags}
    names.update({"EarningsPerShareDiluted", "DilutedEarningsLossPerShare",
                  "EarningsPerShareBasic", "OperatingIncomeLoss", "IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest"})
    candidates = []
    for taxonomy in ("us-gaap", "ifrs-full"):
        for tag in sorted(names):
            units = facts.get(taxonomy, {}).get(tag, {}).get("units", {})
            for unit, values in units.items():
                if not re.fullmatch(r"[A-Z]{3}(?:/shares)?", unit):
                    continue
                for fact in eligible(values):
                    days = duration(fact)
                    quarter = fact["form"].split("/")[0] == "10-Q"
                    if fact["end"] <= fact["filed"] and (
                        (quarter and (75 <= days <= 105 or 165 <= days <= 200 or 255 <= days <= 290))
                        or (not quarter and 350 <= days <= 380)
                    ):
                        candidates.append(fact)
    return max(candidates, key=identity, default=None)


def summarize(document, cik, submissions=None):
    """Keep filing identity independent of whether comparable metrics can be extracted."""
    if "cik" in document and int(document["cik"]) != int(cik):
        raise ValueError("SEC facts: CIK mismatch")
    extracted = _extract(document, cik)
    evidence = latest_evidence(document.get("facts", {}))
    latest = warnings = items_checked = None
    status = "submissions_unavailable"
    if submissions is not None:
        try:
            latest, warnings, items_checked = submission_history(submissions, cik)
            status = "matched" if latest else "no_periodic_submission"
        except (ValueError, TypeError, KeyError, AttributeError):
            status = "invalid_submissions"
    reference = None if latest else reviewed_index(cik, extracted, evidence)
    target = latest or reference or extracted
    if not target:
        return None
    if reference:
        status = "reviewed_index"
    # A different accession on the same reporting and filing dates is a
    # mismatch, not proof of a newer filing than the one in Submissions.
    if evidence and identity(evidence)[:2] > identity(target)[:2]:
        target = evidence
        status = "submissions_behind_facts" if latest else "newer_facts_candidate"
    row = extracted
    if not row or identity(row) != identity(target):
        row = _extract(document, cik, target)
    if not row:
        # Never attach metrics from another period, accession or amendment.
        if latest is target or reference is target:
            status = "filing_without_matching_facts"
        row = {"cik": cik, "accn": target["accn"], "filed": target["filed"], "form": target["form"],
               "start": None, "end": target["end"], "metrics": {}, "earnings": None,
               "fiscalPeriod": None, "fiscalYear": None}
    row.update(filing_ref(cik, target))
    if reference is target:
        row.update(url=reference["url"], indexReviewedOn=reference["indexReviewedOn"])
    row.update({
        "periodOfReport": target["end"] if latest is target or reference is target else None,
        "latestFiling": {**filing_ref(cik, latest), "periodOfReport": latest["end"]} if latest else None,
        "extractableFiling": {**filing_ref(cik, extracted), "factEnd": extracted["end"]} if extracted else None,
        "filingStatus": status, "filingWarnings": warnings, "warningItemsChecked": items_checked,
    })
    if row["metrics"]:
        from sec_ttm import attach_ttm
        attach_ttm(row, document)
    return row


def issuer_facts(cik):
    """Distinguish a recent listing with no periodic filings from a failed download."""
    try:
        doc = download(FACTS.format(cik=cik))
    except HTTPError as exc:
        if exc.code != 404:
            raise
        issuer = read_submissions(cik)
        if issuer is None:
            issuer = download(SUBMISSIONS.format(cik=cik))
        # A Companyfacts 404 need not mean that no periodic filing was made.
        metadata_only = summarize({"facts": {}}, cik, issuer)
        if metadata_only:
            return metadata_only
        filings = issuer.get("filings", {})
        forms = filings.get("recent", {}).get("form")
        if (str(issuer.get("cik", "")).lstrip("0") == str(cik)
                and filings.get("files") == [] and isinstance(forms, list) and forms
                and not FORMS.intersection(forms)):
            return None
        raise
    if not isinstance(doc.get("facts"), dict) or ("cik" in doc and int(doc["cik"]) != int(cik)):
        raise ValueError("Invalid issuer facts")
    return summarize(doc, cik, read_submissions(cik))


def add_statement_review(row):
    """Optional HTML readings stay separate from Companyfacts, warnings and TTM."""
    row.pop("reviewedHTML", None)
    if row.get("stale") or row.get("metrics") or row.get("filingStatus") != "filing_without_matching_facts":
        return
    cik = str(row.get("cik"))
    ref = _reference_table(ROOT / "config/sec_filing_references.json").get(cik)
    if not isinstance(ref, dict) or not isinstance(ref.get("reviewedHTML"), dict):
        return
    if (any(not row.get(k) or row[k] != ref.get(k) for k in
            ("form", "accession", "filedDate", "periodOfReport"))
            or row.get("indexReviewedOn") != ref.get("reviewedOn")
            or row.get("end") != ref["periodOfReport"] or row.get("accn") != ref["accession"]
            or row.get("filed") != ref["filedDate"]):
        return
    review = ref["reviewedHTML"]
    # A combined statement can live under the joint filer's CIK in the same accession.
    folder = str(review.get("jointFilerCik", cik))
    if not folder.isdigit() or not review.get("scope"):
        return
    prefix = f"https://www.sec.gov/Archives/edgar/data/{folder}/{row['accession'].replace('-', '')}/"
    if not re.fullmatch(re.escape(prefix) + r"[A-Za-z0-9_.-]+[.]html?", str(review.get("url"))):
        return
    fields = review.get("metrics")
    if not isinstance(fields, dict) or set(fields) != {
            "revenue", "netIncome", "revenueYtd", "netIncomeYtd", "operatingCashFlowYtd"}:
        return
    for name, fact in fields.items():
        if (not isinstance(fact, dict) or not fact.get("label") or fact.get("currency") != "USD"
                or fact.get("basis") != ("ytd" if name.endswith("Ytd") else "quarter")
                or type(fact.get("value")) not in (int, float) or not math.isfinite(fact["value"])
                or not iso_day(fact.get("start")) or fact.get("end") != row["end"]
                or fact["start"] >= fact["end"]):
            return
    row["reviewedHTML"] = dict(review, reviewedOn=ref["reviewedOn"], accession=row["accession"],
                               source="SEC_filing_HTML_review")


def save_snapshot(rows, refreshed, no_eligible, *, updated=None):
    for row in rows.values():
        add_statement_review(row)
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=OUTPUT.parent, delete=False) as file:
        json.dump({"schemaVersion": "1.1.0-preview.3", "rows": rows, "updated": updated or date.today().isoformat(), "refreshed": refreshed,
                   "noEligible": sorted(no_eligible)}, file, allow_nan=False, separators=(",", ":"), sort_keys=True)
        file.write("\n")
    Path(file.name).replace(OUTPUT)


def retained_filing(stored):
    # Keep the historical filing reference for diagnosis. Never publish its
    # metrics, warning scan or TTM as if a new request had verified them.
    stored = {k: v for k, v in stored.items() if k != "reviewedHTML"}
    return {**stored, "stale": True, "filingStatus": "retained_previous",
            "latestFiling": None, "filingWarnings": None, "warningItemsChecked": None,
            "metrics": {}, "earnings": None, "ttm": {}}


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
            if stored and (stored["end"], stored["filed"]) > (current["end"], current["filed"]):
                rows[symbol] = retained_filing(stored)
            else:
                rows[symbol] = current
                successes += 1
        elif stored:
            rows[symbol] = retained_filing(stored)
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
