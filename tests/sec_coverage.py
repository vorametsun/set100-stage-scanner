"""Offline check for a ticker transferred to a successor issuer."""
from contextlib import redirect_stderr
from io import StringIO
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import fetch_sec_fundamentals as sec


def facts(form):
    fact = {"form": form, "start": "2026-01-01", "end": "2026-03-31", "filed": "2026-05-01",
            "accn": "0000000001-26-000001", "val": 1}
    return {"facts": {"us-gaap": {"Revenues": {"units": {"USD": [fact]}}}}}


with TemporaryDirectory() as tmp:
    sec.ROOT = Path(tmp)
    sec.OUTPUT = sec.ROOT / "snapshot.json"
    (sec.ROOT / "config").mkdir()
    (sec.ROOT / "config/sp500.txt").write_text("HOLD\nBASE\n")
    sec.OUTPUT.write_text(json.dumps({"rows": {"HOLD": {"cik": 1, "end": "2026-03-31"}}}))
    fixture = {
        sec.TICKERS: {"0": {"ticker": "HOLD", "cik_str": 2}, "1": {"ticker": "BASE", "cik_str": 3}},
        sec.FACTS.format(cik=2): facts("8-K12B"),
        sec.FACTS.format(cik=3): facts("10-Q"),
    }
    log = StringIO()
    output = sec.ROOT / "output.txt"
    with patch.dict(os.environ, GITHUB_OUTPUT=str(output)), patch.object(sec, "CONTACT", "offline@example.invalid"), \
            patch.object(sec, "additional_dr_stocks", return_value={}), \
            patch.object(sec, "additional_ndx_stocks", return_value={}), \
            patch.object(sec, "download", side_effect=fixture.__getitem__), redirect_stderr(log):
        sec.main()
        assert set(json.loads(sec.OUTPUT.read_text())["rows"]) == {"BASE"}
        assert "issuer changed" in log.getvalue() and "no eligible periodic facts" in log.getvalue()
        assert output.read_text().splitlines()[-1] == "no_eligible=HOLD"
        def unavailable(url):
            if url == sec.FACTS.format(cik=2):
                raise TimeoutError("temporary provider failure")
            return fixture[url]

        with patch.object(sec, "download", side_effect=unavailable):
            sec.main()
            assert output.read_text().splitlines()[-1] == "no_eligible="
        fixture[sec.FACTS.format(cik=2)] = facts("10-Q")
        sec.main()
        snapshot = json.loads(sec.OUTPUT.read_text())
        assert snapshot["rows"]["HOLD"]["cik"] == 2 and snapshot["refreshed"] == 2
print("SEC issuer transition checks passed")
