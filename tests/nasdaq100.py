"""Offline Nasdaq-100 membership and rejection checks."""
from datetime import date
from importlib.util import find_spec
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import fetch_nasdaq100 as feed
from nasdaq100 import additional_ndx_stocks, load_catalog, load_members


catalog = load_catalog()
if catalog["effectiveDate"] == "2026-12-21":
    # https://www.nasdaq.com/press-release/nasdaq-announces-annual-reconstitution-nasdaq-100-indexr-2026-12-12
    current = load_members().keys()
    assert len(current) == 101 and {"ANT", "GM", "HLT", "KMB", "MDLN", "GOOG", "GOOGL"} <= current
    assert current.isdisjoint({"ALNY", "CRWV", "DXCM", "MCHP", "ODFL"})

day = date(2026, 12, 22)
effective = date(2026, 12, 21)
symbols = ["AA-B"] + [f"X{i}" for i in range(100)]
rows = [(s, "Example", "Technology", "Software") for s in symbols]
sample = feed.build(rows, effective, 101, day)
assert sample["stocks"]["AA.B"]["sector"] == "Information Technology"


def reject(*args):
    try:
        feed.build(*args)
    except ValueError:
        return
    raise AssertionError("Unsafe membership batch was accepted")


reject(rows[:-1], effective, 101, day)  # dropped row
reject(rows[:-2], effective, 99, day)   # truncated source
reject(rows[1:] + [rows[1]], effective, 101, day)
reject(rows[:-1] + [("AA.B", *rows[0][1:])], effective, 101, day)
reject(rows[:-1] + [("../bad", *rows[0][1:])], effective, 101, day)
reject(rows[:-1] + [("BAD", "Name", "unmapped", "field")], effective, 101, day)
reject(rows, date(2026, 12, 24), 101, day)
reject(rows, date(2026, 12, 18), 101, day, sample)
reject([("Y" + row[0], *row[1:]) for row in rows], effective, 101, day, sample)
assert feed.build(rows[1:] + [("NEW", *rows[0][1:])], day, 101, day, sample)["stocks"]["NEW"]

with TemporaryDirectory() as tmp:
    path = Path(tmp) / "nasdaq100.json"
    path.write_text(json.dumps(sample))
    extra = additional_ndx_stocks(["AA-B", "X1"], {"X1": {}, "X9": {}}, path)
    assert len(extra) == 98 and extra.keys().isdisjoint({"AA.B", "X1", "X9"})
    before = path.read_bytes()
    if find_spec("lxml") and find_spec("requests"):
        page = ('<p>As of December 21, 2026, the index comprised 101 securities.</p>'
                '<table id="constituents"><tr><th>Ticker</th><th>Company</th>'
                '<th>ICB Industry<sup>[1]</sup></th><th>ICB Subsector</th></tr>'
                + "".join("<tr><td>" + "</td><td>".join(r) + "</td></tr>" for r in rows) + "</table>")
        assert feed.parse(page, day, sample) == sample
        with patch("requests.Session.get") as get:
            get.return_value.content = page.replace("101 securities", "102 securities").encode()
            try:
                feed.refresh(day, path)
            except ValueError:
                pass
            else:
                raise AssertionError("Incomplete table was published")
            assert path.read_bytes() == before
print("Nasdaq-100 membership, aliases, effective date and change guards passed")
