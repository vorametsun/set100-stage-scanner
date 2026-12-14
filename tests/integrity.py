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
print("Close time and health checks passed")
