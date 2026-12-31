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
import re
import sys
import time
from datetime import date, datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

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
# Include these in existing scans. Context alone never counts as stock coverage.
TV_CONTEXT = {
    "reportedQuarter": "earnings_fiscal_period_fq",
    "nextSession": "earnings_release_next_time",
}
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


def snapshot_metadata():
    """Resolve each metric's provider via row.yahoo, then look up its basis here."""
    tv = {k: "provider_unspecified" for k in TV_COLS if k not in DY_ALT}
    tv.update({
        "name": "profile", "sector": "profile", "industry": "profile",
        "mcap": "snapshot", "pe": "TTM", "pb": "FQ", "eps": "TTM",
        "epsG": "TTM_YoY", "revG": "TTM_YoY", "margin": "TTM",
        "ocf": "TTM", "fcf": "TTM", "profit": "TTM", "revenue": "TTM",
        "equity": "FQ", "next": "calendar_date",
    })
    yf = {k: "provider_unspecified" for k in YF_KEYS}
    yf.update({
        "name": "profile", "sector": "profile", "industry": "profile",
        "mcap": "snapshot", "pe": "TTM", "eps": "TTM", "dy": "trailing_annual",
        "epsG": "quarterly_earnings_YoY", "revG": "quarterly_revenue_YoY",
    })
    return {
        "schemaVersion": "1.1.0-preview.3",
        "fieldBasis": {"tradingview": tv, "yahoo": yf},
        "sourceColumns": {
            "tradingview": {**{k: TV_COLS[k] for k in tv},
                            "dy": [TV_COLS[k] for k in ("dy", *DY_ALT)], **TV_CONTEXT},
            "yahoo": {**{k: v[0] for k, v in YF_KEYS.items()}, "yahooQuarterEnd": "mostRecentQuarter"},
        },
    }


def epoch_day(value, zone=timezone.utc):
    if not isinstance(value, (int, float)) or isinstance(value, bool) or value <= 0:
        return None
    try:
        return datetime.fromtimestamp(value, zone).date().isoformat()
    except (ValueError, OverflowError, OSError):
        return None


def load_confirmations(market):
    """Optional manually reviewed issuer announcements. Never fetch URLs in the data job."""
    path = ROOT / "config/earnings_confirmed.json"
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict) and isinstance(data.get(market), dict):
                return data[market]
        except (OSError, ValueError) as error:
            print("Ignoring invalid earnings confirmations:", error, file=sys.stderr)
    return {}


def iso_day(value):
    """Only accept full ISO dates. No inference from epochs or quarter numbers."""
    if isinstance(value, str) and len(value) == 10:
        try:
            result = date.fromisoformat(value)
            if result.isoformat() == value:
                return result
        except ValueError:
            pass
    return None


def quarter_label(value):
    """Keep the provider's fiscal notation. Never convert a calendar date to a fiscal quarter."""
    if isinstance(value, str) and re.fullmatch(
            r"(?:Q[1-4][ ./_-]*(?:FY[ ]*)?[12]\d{3}|(?:FY[ ]*)?[12]\d{3}[ ./_-]*Q[1-4])",
            value.strip(), re.IGNORECASE):
        return value.strip()
    return None


def attach_periods(item, yahoo):
    """Expose metric-level basis locally. Use only explicitly supplied metric-end evidence."""
    by_source = snapshot_metadata()["fieldBasis"]
    basis = {}
    for key in TV_COLS:
        if key in DY_ALT or key in ("name", "sector", "industry", "next") or item.get(key) is None:
            continue
        provider = "yahoo" if key in yahoo else "tradingview"
        basis[key] = by_source[provider].get(key, "provider_unspecified")
    item["fieldBasis"] = basis
    cutoff = iso_day(item.get("asof"))
    periods = item.get("fieldPeriod")
    item["fieldPeriod"] = {
        key: end for key, end in (periods.items() if isinstance(periods, dict) else ())
        if key in basis and cutoff and iso_day(end) and iso_day(end) <= cutoff
    }
    item["reportedQuarter"] = quarter_label(item.get("reportedQuarter"))
    if item["reportedQuarter"] and item["source"] != "yahoo":
        item["reportedQuarterSource"] = "tradingview"
    else:
        item["reportedQuarter"] = None
        item.pop("reportedQuarterSource", None)
    if "yahooQuarterEnd" in item:
        end = iso_day(item["yahooQuarterEnd"])
        if not yahoo or not end or (cutoff and end > cutoff):
            item.pop("yahooQuarterEnd")


def annotate_row(row, confirmation=None, *, review_asof=None):
    """Attach compact field provenance, separating retrieval, reported period and calendar."""
    item = dict(row)
    yahoo = set(item.get("yahoo", []))
    has_tv = any(k in item and k not in yahoo for k in TV_COLS)
    item["source"] = "mixed" if yahoo and has_tv else "yahoo" if yahoo else "tradingview"
    attach_periods(item, yahoo)
    # Revalidate official status against the reviewed issuer record, never against a
    # previously cached flag. A time-of-day hint is independent of date confirmation.
    day = iso_day(item.get("next"))
    cutoff = iso_day(item.get("asof"))
    reviewed = iso_day(review_asof) if review_asof is not None else cutoff
    usable = (day and not item.get("stale") and (not cutoff or day >= cutoff)
              and (not reviewed or day >= reviewed))
    item.pop("nextConfirmationUrl", None)
    item.pop("nextVerifiedOn", None)
    # A stale snapshot can retain a dated Yahoo estimate, never an issuer confirmation.
    if not (day and (not reviewed or day >= reviewed)
            and item.get("nextStatus") == "estimated" and item.get("nextStatusSource") == "yahoo"):
        item["nextStatus"] = "unknown"
        item.pop("nextStatusSource", None)
    if not (usable and item.get("nextSession") in ("BMO", "AMC")
            and item.get("nextSessionSource") == "tradingview"):
        item["nextSession"] = "unknown"
        item.pop("nextSessionSource", None)
    if not usable or not cutoff or not reviewed or reviewed < cutoff or not isinstance(confirmation, dict):
        return item
    if confirmation.get("date") != item["next"]:
        return item
    try:
        verified = iso_day(confirmation["verifiedOn"])
        url = confirmation["url"]
        parts = urlsplit(url) if isinstance(url, str) else None
        if (not parts or parts.scheme != "https" or not parts.hostname or parts.username is not None
                or not parts.path.strip("/") or parts.port not in (None, 443)
                or not url.isprintable() or any(c.isspace() for c in url) or "\\" in url
                or not verified or verified > reviewed):
            return item
    except (KeyError, TypeError, ValueError):
        return item
    item.update(nextStatus="confirmed", nextStatusSource="issuer", nextVerifiedOn=verified.isoformat(),
                nextConfirmationUrl=url)
    if confirmation.get("session") in ("BMO", "AMC"):
        item.update(nextSession=confirmation["session"], nextSessionSource="issuer")
    return item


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
        context = {}
        for field, val in zip(fields, d):
            if val in (None, ""):
                continue
            if field in ("name", "sector", "industry"):
                item[field] = str(val)
            elif field == "next":
                day = epoch_day(val)
                if day:
                    item[field] = day
            elif field == "reportedQuarter":
                label = quarter_label(val)
                if label:
                    context[field] = label
            elif field == "nextSession":
                # A vendor session hint, not a timestamp or proof of company confirmation.
                if not isinstance(val, bool) and val in (1, -1):
                    context[field] = "BMO" if val == 1 else "AMC"
            else:
                v = r(val, 2 if field != "mcap" else 0)
                if v is not None:
                    item[field] = v
        for alt in DY_ALT:
            val = item.pop(alt, None)
            if "dy" not in item and val is not None:
                item["dy"] = val
                item["dyColumn"] = TV_COLS[alt]
        if item:
            if "next" not in item:
                context.pop("nextSession", None)
            elif "nextSession" in context:
                context["nextSessionSource"] = "tradingview"
            item.update(context)
            out[sym] = item


def from_tradingview(market, names, include_index=True):
    cfg = TV[market]
    cols = {**TV_COLS, **TV_CONTEXT}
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
            # Prefer a legacy batch retry over per-column requests for optional context.
            print("TradingView request failed, trying base fields:", e, file=sys.stderr)
            cols = dict(TV_COLS)
            try:
                rows = tv_post(cfg["market"], {**base, "columns": list(cols.values())})
            except requests.HTTPError:
                cols = tv_valid_columns(cfg["market"], tickers[0])
                if not cols:
                    return out
                try:
                    rows = tv_post(cfg["market"], {**base, "columns": list(cols.values())})
                except Exception as e3:
                    print("TradingView request failed after column check:", e3, file=sys.stderr)
                    continue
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
        else:
            quarter_end = epoch_day(info.get("mostRecentQuarter"))
            if n in src and quarter_end:
                item["yahooQuarterEnd"] = quarter_end
            if item.get("next") and info.get("isEarningsDateEstimate") is True:
                zone = ZoneInfo("America/New_York" if market == "us" else "Asia/Bangkok")
                if epoch_day(info.get("earningsTimestamp"), zone) == item["next"]:
                    item["nextStatus"] = "estimated"
                    item["nextStatusSource"] = "yahoo"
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
    confirmed = load_confirmations(market)
    for n in symbols:
        if n in out:
            rows[n] = annotate_row({**out[n], "asof": today}, confirmed.get(n))
        elif n in prev:
            rows[n] = annotate_row({**prev[n], "stale": True})

    cover = {f: sum(1 for v in rows.values() if f in v) for f in TV_COLS if f not in DY_ALT}
    data = {
        **snapshot_metadata(),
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
