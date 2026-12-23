"""Offline end-to-end checks for the shared US snapshot and index boundaries."""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.error import HTTPError

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import fetch_data as app
import fetch_fundamentals as fund
import fetch_sec_fundamentals as sec


class Clock(datetime):
    @classmethod
    def now(cls, tz=None):
        return cls(2026, 12, 23, 7, tzinfo=timezone.utc)


def entry(name):
    return dict(name=name, sector="Industrials", industry="Machinery")


# W-A also belongs to the index with a dot alias. D is a DR and an NDX stock.
primary = ["W-A", "S", "T", "U"]
dr = {"D": entry("DR overlap"), "R": entry("Other DR")}
ndx = {s: entry("Nasdaq " + s) for s in ["W.A", "D", "X", "Y", "ANT"]}
stored_ndx = ["W-A", "D", "X", "Y", "ANT"]
catalog = {"stocks": ndx, "asOf": "2026-12-22"}
symbols = [*primary, *dr, "X", "Y", "ANT"]
dates = pd.bdate_range(end="2026-12-22", periods=375)
close = pd.Series(range(10, 10 + len(dates)), index=dates, dtype=float)
daily = pd.DataFrame(dict(Open=close, High=close + 1, Low=close - 1, Close=close, Volume=100))
quotes = {s: daily for s in [*symbols, "^GSPC", "USDTHB=X"]}
quotes["^NDX"] = daily * 2
quotes["D"] = daily.iloc[::-1].set_axis(dates)
calls = []


def download(keys, period, *, now):
    calls.append(keys)
    return {key: quotes[key] for key in keys}


def read(name):
    return json.loads((root / "data" / name).read_text())


with TemporaryDirectory() as tmp, patch.object(app, "ROOT", Path(tmp)), patch.object(app, "datetime", Clock), \
        patch.object(sys, "argv", ["fetch_data.py", "us"]), patch.object(app, "download_us", download), \
        patch.object(app, "load_catalog", return_value=catalog), patch.object(app, "additional_dr_stocks", return_value=dr), \
        patch("global_markets.refresh_global"), patch.object(app, "risk_snapshot", return_value={"history": [{"score": 20}]}), \
        patch.object(app, "fetch_cfnai_monthly", return_value=([], False)), patch("nasdaq100.load_members", return_value=ndx):
    root = Path(tmp)
    (root / "config").mkdir()
    cfg = {"us": {"universe_file": "config/sp500.txt", "nasdaq_file": "config/nasdaq100.json",
                  "benchmark": "^GSPC", "indices": [["^GSPC", "S&P 500"], ["^NDX", "Nasdaq-100"]],
                  "dot_to_dash": True, "history_starts": {"ANT": "2026-11-19"}}}
    (root / "config/markets.json").write_text(json.dumps(cfg))
    (root / "config/sp500.txt").write_text("\n".join(primary))
    app.main()
    assert len(calls) == 1 and len(calls[0]) == len(set(calls[0])) == len(quotes)
    doc = read("us.json")
    assert doc["sessionDate"] == doc["nasdaqAsOf"] == "2026-12-22"
    assert doc["nasdaq100"] == stored_ndx and doc["universeSize"] == len(primary)
    assert [r["sym"] for r in doc["rows"]] == primary
    assert [r["sym"] for r in doc["drRows"]] == list(dr)
    assert [r["sym"] for r in doc["ndxRows"]] == ["X", "Y", "ANT"] and not doc["ndxMissing"]
    assert doc["ndxRows"][0]["company"] == "Nasdaq X"
    ant = doc["ndxRows"][-1]
    assert not ant["orbitWeeks"] and ant["p3"] is None and ant["trendTemplate"] is None
    assert len(read("charts/us/ANT.json")["t"]) == 6
    assert len(list((root / "data/charts/us").glob("*.json"))) == len(symbols)
    assert read("replay/us.json")["size"] == len(primary)
    assert set(read("replay/us-0.json")) == set(primary)
    assert set(read("portfolio-us.json")["assets"]) == set(symbols) - {"ANT"}
    sp, nasdaq = doc["breadth"][-1], doc["nasdaqBreadth"][-1]
    assert sp["week"] == nasdaq["week"] == "2026-12-18"
    assert nasdaq["price"] == sp["price"] * 2
    assert len(doc["nasdaqBreadth"]) == 52
    assert (sp["total"], sp["staged"], sp["s2"], sp["s4"]) == (4, 4, 4, 0)
    assert (nasdaq["total"], nasdaq["staged"], nasdaq["s2"], nasdaq["s4"]) == (5, 4, 3, 1)
    assert nasdaq["n200"] == 4 and nasdaq["n52"] == 4 and nasdaq["nMacd"] == 4
    assert all(b["total"] == 4 for b in doc["nasdaqBreadth"][:-5])
    missing = dict(doc, ndxRows=[dict(ant, stale=True)])
    assert not app.retain_current(root / "data/us.json", missing, doc["sessionDate"])

    tv_calls = []

    def tv(market, names, include_index=True):
        tv_calls.append((list(names), include_index))
        return {name: {"name": name} for name in names}

    with patch.object(fund, "ROOT", root), patch.object(fund, "additional_dr_stocks", return_value=dr), \
            patch.object(fund, "from_tradingview", side_effect=tv), patch.object(fund, "fill_from_yahoo"):
        fund.main()
        assert tv_calls == [(primary, True), ([*dr, "X", "Y", "ANT"], False)]
        assert set(read("fund_us.json")["rows"]) == set(symbols)

    issuer_map = {i: {"ticker": s, "cik_str": i} for i, s in enumerate(symbols, 1)}
    fetched = []
    special = len(symbols)

    def edgar(url):
        if url == sec.TICKERS:
            return issuer_map
        if url == sec.SUBMISSIONS.format(cik=special):
            return {"cik": f"{special:010d}", "filings": {"files": [], "recent": {"form": ["S-1"]}}}
        fetched.append(url)
        if url == sec.FACTS.format(cik=special):
            raise HTTPError(url, 404, "No company facts yet", {}, None)
        fact = {"form": "10-Q", "start": "2026-01-01", "end": "2026-03-31", "filed": "2026-05-01",
                "accn": "0000000001-26-000001", "val": 1}
        return {"facts": {"us-gaap": {"Revenues": {"units": {"USD": [fact]}}}}}

    with patch.object(sec, "ROOT", root), patch.object(sec, "OUTPUT", root / "data/fundamentals-us.json"), \
            patch.object(sec, "additional_dr_stocks", return_value=dr), patch.object(sec, "CONTACT", "test@example.invalid"), \
            patch.object(sec, "download", side_effect=edgar), patch.dict(os.environ, GITHUB_OUTPUT=str(root / "out")):
        sec.main()
        filings = read("fundamentals-us.json")
        assert set(filings["rows"]) == set(symbols) - {"ANT"}
        assert len(fetched) == len(set(fetched)) == len(symbols)
        assert filings["noEligible"] == ["ANT"] and (root / "out").read_text() == "no_eligible=ANT\n"
        for forms in ([], ["10-Q"], ["10-K", "S-1"]):
            meta = {"cik": special, "filings": {"files": [], "recent": {"form": forms}}}
            with patch.object(sec, "download", side_effect=[HTTPError("", 404, "", {}, None), meta]):
                try:
                    sec.issuer_facts(special)
                except HTTPError:
                    pass
                else:
                    raise AssertionError("Unconfirmed SEC coverage gap treated as eligible absence")
print("Shared US universe, dual breadth, IPO, portfolio, fundamentals and SEC checks passed")
