#!/usr/bin/env python3
"""Refresh the S&P 500 member list and GICS sectors from Wikipedia.

Writes config/sp500.txt (tickers) and config/sp500_sectors.csv
(symbol,sector,sub_industry,company). If the page can't be read or looks wrong,
the existing files are left untouched, so the daily job keeps working.
"""
import csv
import sys
from io import StringIO
from pathlib import Path

import pandas as pd
import requests

ROOT = Path(__file__).resolve().parent.parent
URL = "https://en.wikipedia.org/wiki/List_of_S%26P_500_companies"


def main():
    html = requests.get(URL, headers={"User-Agent": "Mozilla/5.0 (stage-scanner data job)"}, timeout=30).text
    tables = pd.read_html(StringIO(html))
    t = next(x for x in tables if "Symbol" in x.columns and "GICS Sector" in x.columns)
    t = t[["Symbol", "GICS Sector", "GICS Sub-Industry", "Security"]].dropna()
    if len(t) < 480:
        sys.exit(f"Only {len(t)} rows found; keeping existing files")
    t = t.sort_values("Symbol")

    with open(ROOT / "config/sp500_sectors.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["symbol", "sector", "sub_industry", "company"])
        for s, sec, sub, company in t.itertuples(index=False):
            w.writerow([s.strip(), sec.strip(), sub.strip(), company.strip()])

    lines = ["# S&P 500 constituents, refreshed automatically from Wikipedia by",
             "# scripts/fetch_sp500_sectors.py. Lines starting with # are ignored."]
    (ROOT / "config/sp500.txt").write_text("\n".join(lines + list(t["Symbol"].str.strip())) + "\n", encoding="utf-8")
    print(f"S&P 500: {len(t)} members, {t['GICS Sector'].nunique()} sectors")


if __name__ == "__main__":
    main()
