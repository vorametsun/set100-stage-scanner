"""Regression check for the optional SET spot vs benchmark detail."""
import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"scripts"))
import data_health as health

day = "2026-12-30"
snapshot = dict(sessionDate=day, missing=["^SET.BK"], rows=[dict(sym="ABC", date=day)],
                benchmark="TDEX.BK", spot=dict(sym="^SET.BK", date=day, c=10),
                indices=[dict(sym="TDEX.BK", date=day, orbitWeeks=[{"week":"2026-12-25"}], p6=0)])
expected = ({"ABC"}, set(), {"^SET.BK", "TDEX.BK"})
with TemporaryDirectory() as path, patch.object(health, "ROOT", Path(path)), \
        patch.object(health, "TARGET", Path(path)/"missing"), \
        patch.object(health, "expected_symbols", return_value=expected):
    target = Path(path)/"data/th.json"
    target.parent.mkdir()
    def status():
        target.write_text(json.dumps(snapshot))
        result = health.report({"th":{"outcome":"success"}}, day)
        assert result["schemaVersion"] == "1.1.0-preview.3"
        item = result["sources"]["th"]
        assert item["state"] == "Partial" and "^SET.BK" in item["missing"]
        return item["setIndex"]
    assert status() == dict(spotDate=day, history="unavailable", benchmark="TDEX.BK")
    snapshot["spot"]["date"] = "2026-12-29"
    snapshot["indices"][0]["stale"] = True
    assert status() == dict(spotDate=None, history="unavailable", benchmark=None)
print("SET spot, stale benchmark and Partial status passed")
