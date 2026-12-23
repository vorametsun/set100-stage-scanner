#!/usr/bin/env python3
"""Fetch company fundamentals and write data/fund_<market>.json.

Usage:  python scripts/fetch_fundamentals.py [market]      (default market: th)

Primary source: TradingView's public screener endpoint (one request per market).
Fallback: Yahoo Finance `.info` via yfinance, only for stocks still missing a
core field. Neither source is official; if both fail the previous file is kept,
and the price/Stage data in data/<market>.json is never touched.
See README "Fundamentals".
"""
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fetch_data import ROOT, load_universe, r  # noqa: E402
from nasdaq100 import additional_ndx_stocks  # noqa: E402
from us_dr import additional_dr_stocks  # noqa: E402

TV_URL = "https://scanner.tradingview.com/{market}/scan"
TV = {
    "th": {"market": "thailand", "symbolset": "SYML:SET;SET100", "exchanges": ["SET"]},
    "us": {"market": "america", "symbolset": "SYML:SP;SPX", "exchanges": ["NASDAQ", "NYSE", "AMEX", "CBOE"]},
}
# our field -> TradingView column. Percent fields are already in % on TradingView.
TV_COLS = {
    "name": "description", "sector": "sector", "industry": "industry",
    "mcap": "market_cap_basic", "pe": "price_earnings_ttm", "pb": "price_book_fq",
    "eps": "earnings_per_share_diluted_ttm", "epsG": "earnings_per_share_diluted_yoy_growth_ttm",
    "revG": "total_revenue_yoy_growth_ttm", "roe": "return_on_equity",
    "margin": "net_margin_ttm", "dy": "dividends_yield_current", "next": "earnings_release_next_date",
    "roic": "return_on_invested_capital", "de": "debt_to_equity",
    "liquidity": "current_ratio", "ocf": "cash_f_operating_activities_ttm",
    "fcf": "free_cash_flow_ttm", "profit": "net_income_ttm",
    "revenue": "total_revenue_ttm", "equity": "total_equity_fq",
    # extra dividend columns: the first non-empty one becomes "dy"
    "dy2": "dividends_yield", "dy3": "dividend_yield_recent",
}
DY_ALT = ["dy2", "dy3"]
# our field -> (Yahoo .info key, multiply by). Yahoo gives ratios as fractions.
YF_KEYS = {
    "name": ("longName", None), "sector": ("sector", None), "industry": ("industry", None),
    "mcap": ("marketCap", 1), "pe": ("trailingPE", 1), "pb": ("priceToBook", 1),
    "eps": ("trailingEps", 1), "epsG": ("earningsGrowth", 100), "revG": ("revenueGrowth", 100),
    "roe": ("returnOnEquity", 100), "margin": ("profitMargins", 100),
    "dy": ("trailingAnnualDividendYield", 100),
}
CORE = ["name", "pe", "roe", "revG"]   # a stock missing any of these goes to the Yahoo fallback
YF_MAX_CALLS = 200                     # keep the daily job short and polite


def tv_post(market, payload):
    res = requests.post(TV_URL.format(market=market), json=payload, timeout=30,
                        headers={"User-Agent": "Mozilla/5.0", "Content-Type": "application/json"})
    res.raise_for_status()
    return res.json().get("data") or []


def tv_valid_columns(market, probe_ticker):
    """Drop any column TradingView rejects, so one renamed field cannot sink the request."""
    ok = {}
    for field, col in TV_COLS.items():
        try:
            tv_post(market, {"symbols": {"tickers": [probe_ticker]}, "columns": [col]})
            ok[field] = col
        except Exception as e:
            print(f"TradingView column {col} rejected: {e}", file=sys.stderr)
    return ok


def parse_tv(rows, cols, names, out):
    fields = list(cols)
    for row in rows:
        sym = row["s"].split(":", 1)[1]
        if sym not in names or sym in out:
            continue
        d = row.get("d") or []
        item = {}
        for field, val in zip(fields, d):
            if val in (None, ""):
                continue
            if field in ("name", "sector", "industry"):
                item[field] = str(val)
            elif field == "next":
                item[field] = datetime.fromtimestamp(val, timezone.utc).strftime("%Y-%m-%d")
            else:
                v = r(val, 2 if field != "mcap" else 0)
                if v is not None:
                    item[field] = v
        for alt in DY_ALT:
            val = item.pop(alt, None)
            if "dy" not in item and val is not None:
                item["dy"] = val
        if item:
            out[sym] = item


def from_tradingview(market, names, include_index=True):
    cfg = TV[market]
    cols = dict(TV_COLS)
    want = set(names)
    out = {}
    tickers = [f"{ex}:{n}" for n in names for ex in cfg["exchanges"]]
    payloads = []
    if include_index:
        payloads.append({"symbols": {"symbolset": [cfg["symbolset"]]}, "range": [0, 1000]})
    payloads.append({"symbols": {"tickers": tickers}})
    for base in payloads:
        if want <= set(out):
            break
        try:
            rows = tv_post(cfg["market"], {**base, "columns": list(cols.values())})
        except requests.HTTPError as e:
            print("TradingView request failed, checking columns:", e, file=sys.stderr)
            cols = tv_valid_columns(cfg["market"], tickers[0])
            if not cols:
                return out
            try:
                rows = tv_post(cfg["market"], {**base, "columns": list(cols.values())})
            except Exception as e2:
                print("TradingView request failed again:", e2, file=sys.stderr)
                continue
        except Exception as e:
            print("TradingView request failed:", e, file=sys.stderr)
            continue
        parse_tv(rows, cols, want, out)
    return out


def fill_from_yahoo(market, names, out, src):
    try:
        import yfinance as yf
    except ImportError:
        return
    mcfg = json.loads((ROOT / "config/markets.json").read_text(encoding="utf-8"))[market]
    suffix = mcfg.get("yahoo_suffix", "")
    conv = (lambda n: n.replace(".", "-")) if mcfg.get("dot_to_dash") else (lambda n: n)
    todo = [n for n in names if any(k not in out.get(n, {}) for k in CORE)][:YF_MAX_CALLS]
    for n in todo:
        try:
            info = yf.Ticker(conv(n) + suffix).info or {}
        except Exception as e:
            print(f"Yahoo {n}: {e}", file=sys.stderr)
            time.sleep(2)
            continue
        item = out.setdefault(n, {})
        for field, (key, mult) in YF_KEYS.items():
            if field in item or info.get(key) in (None, "", "Infinity"):
                continue
            val = str(info[key]) if mult is None else r(float(info[key]) * mult, 0 if field == "mcap" else 2)
            if val is not None:
                item[field] = val
                src.setdefault(n, []).append(field)
        if not item:
            del out[n]
        time.sleep(0.4)


def main():
    market = sys.argv[1] if len(sys.argv) > 1 else "th"
    cfg = json.loads((ROOT / "config/markets.json").read_text(encoding="utf-8"))[market]
    names = load_universe(cfg["universe_file"])
    extra_symbols = list(additional_dr_stocks(names)) if market == "us" else []
    if market == "us":
        extra_symbols.extend(additional_ndx_stocks(names, extra_symbols, ROOT / cfg["nasdaq_file"]))
    path = ROOT / "data" / f"fund_{market}.json"
    prev = {}
    if path.exists():
        try:
            prev = json.loads(path.read_text(encoding="utf-8")).get("rows", {})
        except ValueError:
            prev = {}

    out = from_tradingview(market, names)
    print(f"{market}: TradingView returned {len(out)}/{len(names)}")
    if extra_symbols:
        out.update(from_tradingview(market, extra_symbols, include_index=False))
    symbols = [*names, *extra_symbols]
    src = {}
    fill_from_yahoo(market, symbols, out, src)
    for n, fields in src.items():
        out[n]["yahoo"] = fields  # which fields came from Yahoo

    fresh = sum(1 for n in names if n in out)
    if fresh < len(names) * 0.5:
        sys.exit(f"Only {fresh}/{len(names)} stocks have fundamentals; keeping the previous file.")
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    rows = {}
    for n in symbols:
        if n in out:
            rows[n] = {**out[n], "asof": today}
        elif n in prev:
            rows[n] = {**prev[n], "stale": True}

    cover = {f: sum(1 for v in rows.values() if f in v) for f in TV_COLS if f not in DY_ALT}
    data = {
        "market": market,
        "updated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "source": "TradingView screener, Yahoo Finance fallback",
        "rows": rows,
    }
    path.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"{market}: fundamentals for {len(rows)}/{len(symbols)} ({len(src)} helped by Yahoo)")
    print("coverage per field:", json.dumps(cover))
    print("no data:", [n for n in symbols if n not in rows])


if __name__ == "__main__":
    main()
