"""Validate one checkout against an explicit trading session. No provider or AI calls."""
import argparse
from datetime import date, datetime, timedelta
import json
import math
import os
from pathlib import Path
import re
import subprocess

from nasdaq100 import load_catalog
from us_dr import additional_dr_stocks
from data_health import expected_symbols, fund_coverage, price_coverage


ROOT = Path(__file__).resolve().parents[1]
ACTIVE = {"th": {"th", "thFund"}, "us": {"us", "usFund", "members", "ndxMembers", "global", "risk", "sec"}}


def unique_object(pairs):
    # Reject repeated symbols in keyed snapshots before JSON can silently overwrite them.
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("Duplicate JSON key")
    return obj


def read(path):
    try:
        return json.loads((ROOT / path).read_text(encoding="utf-8"), object_pairs_hook=unique_object)
    except ValueError as exc:
        raise ValueError(f"Invalid JSON in {path}") from exc


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT, text=True, stderr=subprocess.PIPE)


def timestamp(value):
    stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if stamp.tzinfo is None:
        raise ValueError("Missing timestamp offset")
    return stamp


def positive(value):
    return type(value) in (int, float) and math.isfinite(value) and value > 0


def closed_week(session):
    # The caller supplies a completed session, never a holiday. A Friday holiday
    # first becomes a closed Friday-labelled bar on the next trading day.
    return (session - timedelta(days=(session.weekday() - 4) % 7)).isoformat()


def compare_previous(previous, market, health, doc, fund, check):
    if not re.fullmatch("[0-9a-f]{7,40}", previous):
        raise ValueError("Expected a previous commit SHA")
    rev = git("rev-parse", "--verify", previous + "^{commit}").strip()

    def old(name):
        return json.loads(git("show", f"{rev}:data/{name}.json"))

    previous_doc = old(market)
    previous_health = old("health")
    for name, current, before in (("health", health, previous_health), (market, doc, previous_doc),
                                  ("fundamentals", fund, old("fund_" + market))):
        check(timestamp(current["updated"]) > timestamp(before["updated"]), f"{name} time did not advance")
    check(doc["sessionDate"] >= previous_doc["sessionDate"], "Session went backwards")

    def inactive(report):
        return {k: v for k, v in report["sources"].items() if k not in ACTIVE[market]}

    check(inactive(health) == inactive(previous_health), "Other market source status or time changed")
    allowed = {"data/health.json", f"data/{market}.json", f"data/fund_{market}.json",
               f"data/portfolio-{market}.json", f"data/replay/{market}.json"}
    if market == "us":
        allowed.update({"data/global.json", "data/fundamentals-us.json", "config/sp500.txt",
                        "config/sp500_sectors.csv", "config/nasdaq100.json"})
        missing = set(health["sources"]["sec"].get("missing", []))
        if missing:
            check(not missing.intersection(old("fundamentals-us")["rows"]), "Lost previously available SEC filing")
    changes = git("diff", "--no-renames", "--name-only", rev, "--", "data", "config").splitlines()
    changes += git("ls-files", "--others", "--exclude-standard", "--", "data", "config").splitlines()
    unexpected = [p for p in changes if p not in allowed and not
                  p.startswith((f"data/charts/{market}/", f"data/replay/{market}-"))]
    check(not unexpected, f"Out-of-scope files changed: {unexpected[:5]}")


def check_nasdaq(doc, day, week, stocks, check):
    catalog = load_catalog()
    names = doc["nasdaq100"]
    members = set(names)
    check(catalog["asOf"] == doc["nasdaqAsOf"] == day, "Nasdaq-100 membership date")
    check(len(names) == len(catalog["stocks"]) and
          {s.replace("-", ".") for s in members} == catalog["stocks"].keys(), "Nasdaq-100 membership mismatch")
    selected = [r for r in stocks if r["sym"] in members]
    check(len(selected) == len(members) and {r["sym"] for r in selected} == members, "Nasdaq-100 coverage")
    bars = [r["orbitWeeks"][-1] for r in selected if r["orbitWeeks"]]
    series = doc["nasdaqBreadth"]
    check(len(series) == 52 and all(positive(b["price"]) for b in series) and
          all(a["week"] < b["week"] for a, b in zip(series, series[1:])), "Nasdaq-100 breadth history")
    last = series[-1]
    check(last["week"] == week and last["staged"] == len(bars) and
          last["s2"] == sum(b["stage"] == 2 for b in bars) and
          last["s4"] == sum(b["stage"] == 4 for b in bars), "Nasdaq-100 Stage counts")


def check_us(day, week, expected, portfolio, sec_status, check):
    check(max(portfolio["fx"], default=None) == day and positive(portfolio["fx"].get(day)), "USDTHB date or price")
    world = read("data/global.json")
    check(world["week"] == week and world["indices"] and
          all(i["history"] and i["history"][-1][0] == week for i in world["indices"]), "Global data stale")
    sec = read("data/fundamentals-us.json")
    rows = sec["rows"]
    absent = expected.difference(rows)
    check(rows.keys() <= expected, "Unexpected SEC symbols")
    check(absent == set(sec["noEligible"]), f"Unconfirmed SEC gaps: {sorted(absent)[:8]}")
    check(absent == set(sec_status.get("missing", [])) and
          sec_status.get("coverage") == [len(expected - absent), len(expected)], "SEC coverage mismatch")
    check(sec["updated"] >= day and sec["refreshed"] == len(rows) and
          all(r and not r.get("stale") for r in rows.values()), "Stale or retained SEC filings")
    if "SEC_NO_ELIGIBLE" in os.environ:
        check(absent == set(filter(None, os.environ["SEC_NO_ELIGIBLE"].split(","))), "Live SEC coverage mismatch")
    return sum(bool(rows[s]) and not rows[s].get("stale") for s in expected.intersection(rows))


def inspect(market, session, previous, result):
    day = session.isoformat()
    week = closed_week(session)
    issues = result["issues"]

    def check(ok, message):
        if not ok and len(issues) < 30:
            issues.append(message)

    health = read("data/health.json")
    sources = health["sources"]
    doc = read(f"data/{market}.json")
    fund = read(f"data/fund_{market}.json")
    primary, extra, index_names = expected_symbols(market)
    expected = primary | extra

    def canonical(symbol):
        return symbol.replace("-", ".") if market == "us" else symbol

    # BF-B and BF.B identify one security. Keep the spelling used for its chart.
    result["expected"] = len({canonical(s) for s in expected})
    check(result["expected"] == len(expected) and not primary & extra, "Duplicate configured stocks")
    rows = doc["rows"]
    dr = doc.get("drRows", [])
    ndx = doc.get("ndxRows", [])
    stocks = rows + dr + ndx
    check(len({canonical(r["sym"]) for r in stocks}) == len(stocks), "Duplicate stock prices")
    dr_names = set(additional_dr_stocks(primary)) if market == "us" else set()
    indices = {r["sym"]: r for r in doc["indices"]}
    benchmark = doc["benchmark"]
    checked = sources[market]["checked"]
    check(timestamp(checked) <= timestamp(health["updated"]), "Future source check")
    if previous is not None:
        check(checked == health["updated"], "No new checks for the selected market")
    result.update(session=doc["sessionDate"], checked=checked, week=doc["breadth"][-1]["week"],
                  primary=len(rows), extra=len(dr) + len(ndx), indices=len(indices), benchmark=benchmark)
    check(session.weekday() < 5 and doc["sessionDate"] == day, f"Expected trading date {day}, got {doc['sessionDate']}")
    check(doc["market"] == fund["market"] == market, "Wrong market in snapshot")
    for label, payload in (("Prices", doc), ("Fundamentals", fund)):
        stamp = timestamp(payload["updated"])
        check(session <= stamp.date() and stamp <= timestamp(checked), f"{label} update time inconsistent")
    if previous is not None:
        compare_previous(previous, market, health, doc, fund, check)

    # A Partial state must match a specific recorded gap, not stale derivative
    # data or previously retained prices. Verify the fallback itself below.
    for key in sorted(ACTIVE[market]):
        source = sources[key]
        missing = set(source.get("missing", []))
        allowed = {"th": {"^SET.BK"}, "sec": {"SYY"} | {r["sym"] for r in ndx}}.get(key, set())
        accepted = source["state"] == ("Partial" if missing else "Updated") and missing <= allowed
        check(accepted and not source.get("reason"), f"{key}: {source['state']} {sorted(missing)[:8]}")
        check(source["checked"] == checked, f"{key} check time differs")
        if missing and accepted:
            result["known_missing"][key] = sorted(missing)
    check(primary and doc["universeSize"] == len(primary), "Incorrect universe size")
    for label, group, universe in (("Primary", rows, primary), ("DR", dr, dr_names), ("Nasdaq-only", ndx, extra - dr_names)):
        actual = {r["sym"] for r in group}
        check(actual == universe and len(group) == len(universe), f"{label} symbols differ: {sorted(actual ^ universe)[:8]}")
    missing, partial = price_coverage(doc, (primary, extra, index_names))
    check(not partial and missing == set(sources[market].get("missing", [])), "Price coverage or stale derivatives")
    absent = index_names - indices.keys()
    check(len(indices) == len(doc["indices"]) and indices.keys() <= index_names and absent == missing,
          "Index coverage mismatch")
    check(benchmark in indices and indices[benchmark].get("p6") is not None, "Missing usable benchmark")
    if market == "th" and "^SET.BK" in absent:
        spot = doc.get("spot") or {}
        check(benchmark == "TDEX.BK" and spot.get("sym") == "^SET.BK" and spot.get("date") == day
              and positive(spot.get("c")), "Invalid SET spot or TDEX fallback")
    # Count valid stock quotes against the requested day independently of the
    # primary-list majority used by price_coverage. Never count a reference index.
    reported_missing = set().union(*(doc.get(k, []) for k in ("missing", "drMissing", "ndxMissing")))
    current = set()
    for group in (stocks, doc["indices"]):
        for r in group:
            valid = not r.get("stale") and r.get("date") == day and positive(r.get("c"))
            check(valid, f"{r['sym']} stale or invalid close")
            if valid and group is stocks and r["sym"] in expected and r["sym"] not in reported_missing:
                current.add(canonical(r["sym"]))
    result["stocks"] = len(current)
    check(result["stocks"] == result["expected"], "Stock coverage mismatch")
    missing, partial = fund_coverage(fund, (primary, extra, index_names), False)
    result["fundamentals"] = len({canonical(s) for s in expected - missing})
    check(fund["rows"].keys() <= expected, "Unexpected fundamental symbols")
    check(not missing and not partial, f"Missing or stale fundamentals: {sorted(missing)[:8]}")

    portfolio = read(f"data/portfolio-{market}.json")
    prices = portfolio["prices"]
    check(portfolio["benchmark"] == benchmark and max(prices, default=None) == day and
          benchmark in indices and abs(prices[day] - indices[benchmark]["c"]) < .001, "Portfolio reference date or price")
    check(all(a["week"] == week and not a.get("stale") for a in portfolio["assets"].values()), "Stale portfolio assets")
    hist = read(f"data/replay/{market}.json")
    check(hist["version"] == 2 and hist["market"] == market and hist["size"] == len(primary), "Replay metadata")
    check(result["week"] == portfolio["week"] == hist["weeks"][-1] == week, f"Expected closed week {week}")
    if market == "us":
        ndx_index = indices.get("^NDX", {})
        check(ndx_index.get("p6") is not None and ndx_index.get("orbitWeeks") and
              ndx_index["orbitWeeks"][-1]["week"] == week, "Missing Nasdaq-100 benchmark history")
        check_nasdaq(doc, day, week, stocks, check)
        result["nasdaq100"] = len(doc["nasdaq100"])
        risk = doc["risk"]["history"][-1]
        check(not doc.get("globalStale") and not doc.get("riskStale") and risk["week"] == week and
              risk.get("score") is not None, "Global or risk snapshot stale")
        result["sec"] = check_us(day, week, expected, portfolio, sources["sec"], check)

    series = {}
    for part in hist["parts"]:
        if not re.fullmatch(rf"{market}-[0-9]+\.json", part):
            raise ValueError("Unexpected replay chunk name")
        chunk = read("data/replay/" + part)
        check(not series.keys() & chunk.keys() and chunk.keys() <= primary, "Duplicate or unexpected replay names")
        series.update(chunk)
    chart_week = session + timedelta(days=4 - session.weekday())
    verified_charts = set()
    for row in stocks:
        symbol = row["sym"]
        if not re.fullmatch(r"[a-zA-Z0-9._&-]+", symbol):
            raise ValueError("Unexpected chart name")
        chart = read(f"data/charts/{market}/{symbol}.json")
        valid = (positive(chart["c"][-1]) and chart["c"][-1] == row.get("c") and
                 chart["t"][-1] == (chart_week - date(1970, 1, 1)).days * 86400)
        check(valid, f"{symbol} chart date or close differs")
        if valid and canonical(symbol) in current:
            verified_charts.add(canonical(symbol))
        bars = row["orbitWeeks"]
        if bars:
            check(bars[-1]["week"] == week and symbol in portfolio["assets"], f"{symbol} Stage or portfolio week")
        if symbol not in primary:
            continue
        entry = (series.get(symbol) or [None])[-1]
        if bars:
            result["paired"] += 1
            check(entry and len(series[symbol]) == len(hist["weeks"]) and
                  entry[1:3] == [bars[-1]["stage"], bars[-1]["age"]], f"{symbol} scanner and replay differ")
        else:
            check(not entry, f"{symbol} missing scanner history")
    result["charts"] = len(verified_charts)
    check(result["charts"] == result["expected"], "Chart coverage mismatch")
    check(result["paired"] == doc["breadth"][-1]["staged"], "Stage count differs from breadth")


def verify(market, target, previous=None):
    result = dict(market=market, target=target, session=None, checked=None, week=None, primary=0,
                  extra=0, indices=0, expected=0, stocks=0, fundamentals=0, charts=0, paired=0,
                  known_missing={}, issues=[])
    try:
        inspect(market, date.fromisoformat(target), previous, result)
    except (OSError, ValueError, KeyError, TypeError, IndexError, AttributeError, OverflowError,
            subprocess.CalledProcessError) as exc:
        result["issues"].append(f"{type(exc).__name__}: {str(exc)[:200]}")
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("market", choices=sorted(ACTIVE))
    parser.add_argument("session", help="Expected exchange trading day YYYY-MM-DD")
    parser.add_argument("--previous", help="Compare with this commit SHA before a single-market refresh")
    args = parser.parse_args()
    report = verify(args.market, args.session, args.previous)
    print(json.dumps(report, ensure_ascii=False))
    raise SystemExit(1 if report["issues"] else 0)
