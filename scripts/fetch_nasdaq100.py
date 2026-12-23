"""Refresh the US session's Nasdaq-100 membership from a complete, dated table."""
import argparse
from datetime import date, datetime, timedelta
import json
import os
import re
import sys
from tempfile import NamedTemporaryFile
from zoneinfo import ZoneInfo

from nasdaq100 import CATALOG, SOURCE, load_catalog, validate

# Keep existing S&P 500 / DR company classifications in the scanner. For new
# securities only, use ICB industries with STAGE's sector labels.
LABELS = {"Technology": "Information Technology", "Telecommunications": "Communication Services",
          "Basic Materials": "Materials"}


def build(rows, effective, count, session, previous=None):
    stocks = {}
    for ticker, name, sector, industry in rows:
        ticker = ticker.replace("-", ".")
        if ticker in stocks:
            raise ValueError("Duplicate Nasdaq-100 symbol")
        stocks[ticker] = {"name": name, "sector": LABELS.get(sector, sector), "industry": industry}
    catalog = validate({"asOf": session.isoformat(), "effectiveDate": effective.isoformat(),
                        "source": SOURCE, "securityCount": count, "stocks": dict(sorted(stocks.items()))})
    if previous:
        if catalog["asOf"] < previous["asOf"] or catalog["effectiveDate"] < previous["effectiveDate"]:
            raise ValueError("Nasdaq-100 source went backwards")
        old = previous["stocks"].keys()
        if max(len(old - stocks.keys()), len(stocks.keys() - old)) > 15:
            raise ValueError("Unexpected Nasdaq-100 turnover, review the reconstitution")
    return catalog


def parse(page, session, previous):
    from lxml.html import fromstring
    if not page.strip():
        raise ValueError("Empty Nasdaq-100 response")
    tree = fromstring(page)
    tables = tree.xpath('//table[@id="constituents"]')
    if len(tables) != 1:
        raise ValueError("Missing Nasdaq-100 constituents table")
    table = tables[0]
    note = " ".join(table.xpath("preceding::p[1]//text()"))
    match = re.search(r"As of ([A-Za-z]+ \d{1,2}, \d{4}),.*?([0-9]{3}) securities", " ".join(note.split()))
    if not match:
        raise ValueError("Missing Nasdaq-100 membership date or security count")
    effective = datetime.strptime(match[1], "%B %d, %Y").date()
    for ref in table.xpath(".//sup"):
        ref.drop_tree()
    records = [[" ".join(cell.text_content().split()) for cell in row.xpath("./th|./td")]
               for row in table.xpath(".//tr")]
    columns = [records[0].index(field) for field in ("Ticker", "Company", "ICB Industry", "ICB Subsector")]
    rows = [[record[i] for i in columns] for record in records[1:]]
    return build(rows, effective, int(match[2]), session, previous)


def refresh(session, path=CATALOG):
    import requests
    previous = load_catalog(path) if path.exists() else None
    from requests.adapters import HTTPAdapter
    from urllib3.util import Retry

    retry = Retry(total=2, backoff_factor=1, status_forcelist=[429, 500, 502, 503, 504],
                  respect_retry_after_header=False)
    with requests.Session() as http:
        http.mount("https://", HTTPAdapter(max_retries=retry))
        response = http.get(SOURCE, headers={
            "User-Agent": "STAGE-scanner/1.0 (https://github.com/vorametsun/set100-stage-scanner)"
        }, timeout=30)
        response.raise_for_status()
    catalog = parse(response.content.decode("utf-8"), session, previous)
    if catalog != previous:
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as out:
            json.dump(catalog, out, ensure_ascii=False, indent=2)
            out.write("\n")
        os.replace(out.name, path)
    print(f"Nasdaq-100: {len(catalog['stocks'])} securities effective {catalog['effectiveDate']}, checked {session}")


def latest_weekday():
    now = datetime.now(ZoneInfo("America/New_York"))
    session = now.date() - timedelta(days=int(now.hour < 17))
    return session - timedelta(days=max(0, session.weekday() - 4))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--session", type=date.fromisoformat, default=latest_weekday())
    args = parser.parse_args()
    try:
        refresh(args.session)
    except (OSError, ValueError, TypeError, KeyError, IndexError) as exc:
        if CATALOG.exists() and os.environ.get("GITHUB_OUTPUT"):
            with open(os.environ["GITHUB_OUTPUT"], "a") as out:
                print("retained=true", file=out)
        sys.exit(f"::warning::Nasdaq-100 refresh failed ({type(exc).__name__}), leaving existing file untouched.")


if __name__ == "__main__":
    main()
