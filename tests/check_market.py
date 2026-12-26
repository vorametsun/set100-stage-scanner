"""Offline tests for scheduled market checks. No writes to generated files."""
from datetime import date, timedelta
import json
from pathlib import Path
import sys
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import check_market as monitor

DAY = "2026-12-28"  # Monday after a US Friday holiday
WEEK = "2026-12-25"
NOW = DAY + "T22:31:00+00:00"
BEFORE = "2026-12-24T22:31:00+00:00"
assert monitor.closed_week(date(2026, 12, 24)) == "2026-12-18"
assert monitor.closed_week(date(2026, 12, 28)) == WEEK
assert monitor.closed_week(date(2026, 12, 18)) == "2026-12-18"


def fixture(market):
    us = market == "us"
    ref = "^GSPC" if us else "TDEX.BK"
    primary = {"SYY"} if us else {"TTB"}
    extra = {"EXTRA"} if us else set()
    names = (primary, extra, {ref, "^NDX"} if us else {ref, "^SET.BK"})
    status = {k: {"state": "Updated", "checked": NOW} for k in monitor.ACTIVE[market]}
    bar = {"week": WEEK, "stage": 2, "age": 7}
    quote = {"c": 8, "date": DAY, "orbitWeeks": [bar]}
    doc = {"market": market, "sessionDate": DAY, "updated": NOW, "universeSize": 1,
           "breadth": [{"week": WEEK, "staged": 1}], "benchmark": ref,
           "indices": [dict(quote, sym=ref, p6=1)], "rows": [dict(quote, sym=s) for s in primary],
           "drRows": [dict(quote, sym=s) for s in extra]}
    chunk = f"{market}-0.json"
    files = {
        "data/health.json": {"updated": NOW, "sources": status},
        f"data/{market}.json": doc,
        f"data/fund_{market}.json": {"market": market, "updated": NOW,
                                    "rows": {s: {"asof": DAY} for s in primary | extra}},
        f"data/portfolio-{market}.json": {"benchmark": ref, "week": WEEK, "prices": {DAY: 8},
                                       "assets": {s: {"week": WEEK} for s in primary | extra}},
        f"data/replay/{market}.json": {"market": market, "size": 1, "version": 2,
                                      "weeks": [WEEK], "parts": [chunk]},
        "data/replay/" + chunk: {s: [[8, 2, 7]] for s in primary},
    }
    for symbol in primary | extra:
        files[f"data/charts/{market}/{symbol}.json"] = {"c": [8], "t": [1798761600]}
    if us:
        doc["indices"].append(dict(quote, sym="^NDX", p6=2))
        doc.update(nasdaq100=["SYY", "EXTRA"], nasdaqAsOf=DAY,
                   nasdaqBreadth=[dict(week=(date.fromisoformat(WEEK) - timedelta(weeks=i)).isoformat(),
                                       price=8, staged=2, s2=2, s4=0) for i in reversed(range(52))])
        doc["risk"] = {"history": [{"week": WEEK, "score": 0}]}
        status["sec"].update(state="Partial", missing=["SYY"], coverage=[1, 2])
        files["data/portfolio-us.json"]["fx"] = {DAY: 31}
        files["data/global.json"] = {"week": WEEK, "indices": [{"history": [[WEEK]]}]}
        files["data/fundamentals-us.json"] = {"updated": DAY, "refreshed": 1, "noEligible": ["SYY"], "rows": {"EXTRA": {"cik": 1}}}
    else:
        doc["spot"] = dict(sym="^SET.BK", date=DAY, c=1450)
        status["th"].update(state="Partial", missing=["^SET.BK"])
    return names, files


def run(market, modify=None, day=DAY, no_eligible="SYY", previous=None):
    names, files = fixture(market)
    if modify:
        modify(files)
    with patch.object(monitor, "read", files.__getitem__), patch.object(monitor, "expected_symbols", return_value=names), \
            patch.object(monitor, "additional_dr_stocks", return_value={"EXTRA": {}}), \
            patch.object(monitor, "load_catalog", return_value={"asOf": DAY, "stocks": {"SYY": {}, "EXTRA": {}}}), \
            patch.dict("os.environ", SEC_NO_ELIGIBLE=no_eligible):
        return monitor.verify(market, day, previous)


for market in ("th", "us"):
    result = run(market)
    assert result["issues"] == [] and result["paired"] == 1 and result["known_missing"], result
    count = 2 if market == "us" else 1
    assert result["expected"] == result["stocks"] == result["fundamentals"] == result["charts"] == count
    if market == "us":
        assert result["nasdaq100"] == 2 and result["sec"] == 1
    assert run(market, day="2026-12-29")["issues"]
    assert run(market, day="invalid")["issues"]
    assert run(market, lambda f: f.pop("data/health.json"))["issues"]
    for bad in ({"stale": True}, {"date": WEEK}, {"c": 0}, {"c": float("nan")}, {"c": -1}):
        failed = run(market, lambda f: f[f"data/{market}.json"]["rows"][0].update(bad))
        assert failed["issues"] and failed["stocks"] == failed["charts"] == count - 1
    failed = run(market, lambda f: f[f"data/{market}.json"]["rows"].append(dict(f[f"data/{market}.json"]["rows"][0])))
    assert "Duplicate stock prices" in failed["issues"] and failed["stocks"] == count
    failed = run(market, lambda f: f[f"data/fund_{market}.json"]["rows"].popitem())
    assert failed["issues"] and failed["fundamentals"] == count - 1
    failed = run(market, lambda f: f[f"data/fund_{market}.json"]["rows"].update(UNKNOWN={"asof": DAY}))
    assert "Unexpected fundamental symbols" in failed["issues"]
    assert run(market, lambda f: f[f"data/replay/{market}-0.json"].clear())["issues"]
    assert run(market, lambda f: f[f"data/portfolio-{market}.json"]["prices"].clear())["issues"]
    assert run(market, lambda f: f["data/health.json"]["sources"][market].update(reason="retained"))["issues"]
assert run("th", lambda f: f["data/th.json"]["spot"].update(date="2026-12-24"))["issues"]
bad_chart = run("th", lambda f: f["data/charts/th/TTB.json"].update(c=[9]))
assert bad_chart["issues"] and bad_chart["charts"] == 0
assert run("us", lambda f: f["data/us.json"]["drRows"].clear())["issues"]
assert run("us", lambda f: f["data/us.json"].update(ndxMissing=["EXTRA"]))["stocks"] == 1
assert run("us", lambda f: f["data/us.json"]["drRows"][0].update(date=WEEK))["stocks"] == 1
assert run("us", lambda f: f["data/us.json"]["indices"].append(dict(f["data/us.json"]["indices"][0], sym="BAD")))["issues"]
assert run("us", lambda f: f["data/fundamentals-us.json"]["rows"].update(BAD={"cik": 2}))["issues"]
assert run("us", lambda f: f["data/portfolio-us.json"]["fx"].clear())["issues"]
assert run("us", lambda f: f["data/fundamentals-us.json"].update(refreshed=0))["issues"]
assert run("us", lambda f: f["data/global.json"].update(week="2026-12-18"))["issues"]
assert run("us", lambda f: f["data/us.json"]["indices"][-1].update(p6=None))["issues"]
assert run("us", lambda f: f["data/us.json"].update(nasdaq100=["SYY", "SYY"]))["issues"]
assert run("us", lambda f: f["data/us.json"]["nasdaqBreadth"][-1].update(s2=0))["issues"]
assert run("us", lambda f: f["data/us.json"].update(ndxRows=f["data/us.json"]["drRows"]))["issues"]
assert run("us", lambda f: f["data/fundamentals-us.json"].update(noEligible=[]))["issues"]
assert run("us", no_eligible="")["issues"]


def duplicate_alias(files):
    files["data/us.json"]["rows"][0].update(sym="BF.B")
    files["data/us.json"]["drRows"][0].update(sym="BF-B")


assert "Duplicate stock prices" in run("us", duplicate_alias)["issues"]

with patch.object(Path, "read_text", return_value='{"rows":{"ABC":{},"ABC":{}}}'):
    try:
        monitor.read("data/fund_us.json")
    except ValueError:
        pass
    else:
        raise AssertionError("A duplicate key in a fundamentals snapshot was silently overwritten")


def prior(*args):
    if args[0] == "show":
        return json.dumps({"sources": {}, "sessionDate": "2026-12-24", "updated": BEFORE})
    if args[0] == "diff":
        return "data/th.json\ndata/replay/th-0.json\n"
    return ""


with patch.object(monitor, "git", prior):
    assert not run("th", previous="a" * 40)["issues"]
    changed = run("th", lambda f: f["data/health.json"]["sources"].update(us={"checked": NOW}), previous="a" * 40)
    assert "Other market source status or time changed" in changed["issues"]
    assert run("th", lambda f: f["data/fund_th.json"].update(updated=BEFORE), previous="a" * 40)["issues"]
print("Both markets passed offline snapshot, stale data, coverage and scope checks")
