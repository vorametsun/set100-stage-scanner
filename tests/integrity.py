"""Offline regression checks. Run from the repository root."""
import ast
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import data_health as health
import us_dr
from global_markets import closed_friday

# Extract just the date calculation so this test needs no data vendor SDK.
source = ast.parse(Path("scripts/fetch_data.py").read_text())
cutoff = next(x for x in source.body if isinstance(x, ast.FunctionDef) and x.name == "completed_cutoff")
exec(compile(ast.Module(body=[cutoff], type_ignores=[]), "cutoff", "exec"))
for month, day in [(7, 10), (12, 11)]:
    now = datetime(2026, month, day, 22, 30, tzinfo=timezone.utc)
    assert closed_friday(now) == completed_cutoff(now.date(), "us", now) == now.date()
    assert closed_friday(now - timedelta(hours=2)) == now.date() - timedelta(days=7)

with TemporaryDirectory() as tmp:
    health.ROOT = Path(tmp)
    health.DATA = health.ROOT / "data"
    health.DATA.mkdir()
    health.TARGET = health.DATA / "health.json"
    config = health.ROOT / "config"
    config.mkdir()
    (config / "markets.json").write_text(json.dumps({
        "th": {"universe_file": "config/set100.txt", "indices": [["SET"], ["TDEX"]]},
        "us": {"universe_file": "config/sp500.txt", "indices": [["SP"]]},
    }))
    (config / "set100.txt").write_text("AAA\nBBB\nCCC\n")
    (config / "sp500.txt").write_text("# symbols\nSYY\nBRK-B\n")
    us_dr.CATALOG = config / "us-dr.json"
    us_dr.CATALOG.write_text('{"stocks":{"BRK.B":{},"EXTRA":{}}}')
    (health.DATA / "th.json").write_text('{"missing":["ABC"]}')
    (health.DATA / "fund_us.json").write_text('{"rows":{}}')
    steps = {"th":{"outcome":"success"}, "usFund":{"outcome":"failure"}}
    doc = health.report(steps, "test")
    assert doc["sources"]["th"]["state"] == "Partial"
    assert doc["sources"]["usFund"]["state"] == "Stale"
    assert doc["sources"]["sec"]["state"] == "Failed"
    assert doc["sources"]["us"]["state"] == "Failed"
    health.TARGET.write_text(json.dumps(doc))
    steps["sec"] = {"outcome":"skipped"}
    assert health.report(steps,"later")["sources"]["sec"] == doc["sources"]["sec"]

    # Absent names (including supplemental US DR underlyings) cannot be hidden
    # by a successful provider response or refreshed == len(rows).
    def write(name, payload):
        (health.ROOT / health.FILES[name]).write_text(json.dumps(payload))

    def prices(symbols, day="2026-12-22"):
        return [{"sym": symbol, "date": day} for symbol in symbols]

    th = {"rows": prices(["AAA", "BBB"]) + prices(["CCC"], "2026-08-11"),
          "indices": prices(["TDEX"], "2026-12-18")}
    us = {"sessionDate": "2026-12-22", "rows": prices(["BRK-B", "SYY"]),
          "indices": prices(["SP"]), "drRows": prices(["EXTRA"], "2026-12-21")}
    write("th", th)
    write("us", us)
    write("sec", {"rows": {"BRK-B": {"cik": 1}, "EXTRA": {"cik": 2}}, "refreshed": 2})
    write("thFund", {"updated": "2026-12-22", "rows": {
        "AAA": {"asof": "2026-12-21"}, "BBB": {"asof": "2026-12-22", "stale": True}}})
    write("usFund", {"rows": {"BRK-B": {"pe": 10}, "SYY": {"pe": 15}}})
    steps = {name: {"outcome": "success"} for name in health.FILES}
    report = health.report(steps, "first")
    for source, missing in {"sec": ["SYY"], "th": ["CCC", "SET", "TDEX"],
                            "thFund": ["AAA", "BBB", "CCC"], "us": ["EXTRA"],
                            "usFund": ["EXTRA"]}.items():
        expected = {"state": "Partial", "checked": "first", "missing": missing}
        if source == "sec":
            expected["coverage"] = [2, 3]
        assert report["sources"][source] == expected
    health.TARGET.write_text(json.dumps(report))
    skipped = {name: {"outcome": "skipped"} for name in health.FILES}
    assert health.report(skipped, "second")["sources"] == report["sources"]
    retained = health.report({**steps, "us": {"outcome":"success", "outputs":{"retained":"true"}}}, "second")["sources"]
    assert retained["us"]["reason"] == "retained" and retained["us"]["missing"] == ["EXTRA"]
    for key in ("risk", "global"):
        assert retained[key] == report["sources"][key]

    us["drRows"] = prices(["EXTRA"])
    write("us", us)
    write("sec", {"rows": {s: {"cik": 1} for s in ["SYY", "BRK-B", "EXTRA"]}, "refreshed": 3})
    refreshed = health.report(steps, "second")["sources"]
    assert refreshed["us"]["state"] == refreshed["sec"]["state"] == "Updated"
    assert refreshed["sec"]["coverage"] == [3, 3]
    us["rows"][0]["date"] = "2026-12-21"
    assert health.price_coverage(us, health.expected_symbols("us"))[1]  # No majority.
    us["rows"] = prices(["BRK-B", "SYY"], "2026-12-21")
    assert health.price_coverage(us, health.expected_symbols("us"))[1]  # Wrong session.
    us["rows"] = prices(["BRK-B", "SYY"])
    us["portfolioStale"] = True
    assert health.price_coverage(us, health.expected_symbols("us"))[1]
print("Close time and health checks passed")
