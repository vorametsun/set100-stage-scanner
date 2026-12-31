"""Offline checks for source, period and announcement metadata in fund_{market}.json."""
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import fetch_fundamentals as fund


class FundMetadataTests(unittest.TestCase):
    def test_source_and_basis(self):
        meta = fund.snapshot_metadata()
        tv, yf = meta["fieldBasis"]["tradingview"], meta["fieldBasis"]["yahoo"]
        self.assertEqual(set(tv), set(fund.TV_COLS) - set(fund.DY_ALT))
        self.assertEqual(set(yf), set(fund.YF_KEYS))
        self.assertEqual([tv[k] for k in ("eps", "epsG", "revG", "equity")],
                         ["TTM", "TTM_YoY", "TTM_YoY", "FQ"])
        self.assertEqual(yf["epsG"], "quarterly_earnings_YoY")
        self.assertEqual(meta["sourceColumns"]["yahoo"]["epsG"], "earningsGrowth")
        row = {"pe": 12, "epsG": 7, "yahoo": ["epsG"], "asof": "2026-11-18"}
        self.assertEqual(fund.annotate_row(row)["source"], "mixed")
        self.assertEqual(fund.annotate_row({**row, "yahoo": ["epsG", "pe"]})["source"], "yahoo")
        self.assertEqual(fund.annotate_row({"pe": 12})["source"], "tradingview")
        self.assertNotIn("source", row)
        self.assertIsNone(fund.annotate_row(row)["reportedQuarter"])

    def test_vendor_session_and_unknowns(self):
        out = {}
        fields = ["next", "nextSession", "reportedQuarter", "name", "dy2"]
        rows = [{"s": "SET:" + n, "d": [ts, code, "Q2 2026", "XYZ", 0]}
                for n, code, ts in [("A", 1, 1798761600), ("B", -1, 1798761600),
                                    ("C", 0, 1798761600), ("D", 1, "bad"), ("E", True, 1798761600)]]
        rows.append({"s": "SET:F", "d": [None, -1, "Q2 2026", None, None]})
        fund.parse_tv(rows, fields, set("ABCDEF"), out)
        self.assertNotIn("F", out)
        self.assertNotIn("next", out["D"])
        self.assertEqual(out["A"]["reportedQuarter"], "Q2 2026")
        self.assertEqual(out["A"]["dyColumn"], fund.TV_COLS["dy2"])
        self.assertEqual(out["A"]["next"], "2027-01-01")
        self.assertEqual([fund.annotate_row(out[n])["nextSession"] for n in "ABCDE"],
                         ["BMO", "AMC", "unknown", "unknown", "unknown"])
        self.assertEqual(fund.annotate_row(out["A"])["nextStatus"], "unknown")

    def test_batch_and_legacy_retry(self):
        row = {"s": "SET:A", "d": ["ABC"]}
        for reply, calls in [([[row]], 1), ([fund.requests.HTTPError(), [row]], 2)]:
            with patch.object(fund, "tv_post", side_effect=reply) as post:
                self.assertEqual(fund.from_tradingview("th", ["A"]), {"A": {"name": "ABC"}})
                self.assertEqual(post.call_count, calls)
                self.assertIn("earnings_release_next_time", post.call_args_list[0].args[1]["columns"])
                if calls == 2:
                    self.assertEqual(post.call_args.args[1]["columns"], list(fund.TV_COLS.values()))

    def test_verified_date_requires_matching_issuer_announcement(self):
        row = {"asof": "2026-12-23", "next": "2027-01-19", "nextStatus": "estimated",
               "nextStatusSource": "yahoo", "nextSession": "BMO", "nextSessionSource": "tradingview"}
        verified = {"date": row["next"], "url": "https://investor.example/notice",
                    "verifiedOn": "2026-12-21", "session": "AMC"}
        item = fund.annotate_row(row, verified)
        self.assertEqual(item["nextStatus"], "confirmed")
        self.assertEqual(item["nextSession"], "AMC")
        self.assertEqual(item["nextStatusSource"], "issuer")
        self.assertEqual(item["nextSessionSource"], "issuer")
        self.assertEqual(item["nextConfirmationUrl"], verified["url"])
        for invalid in [{"date": "2027-01-20"}, {"verifiedOn": "2026-12-24"},
                        {"url": "http://example.com"}, {"url": "https://["}, {"verifiedOn": None}]:
            self.assertEqual(fund.annotate_row(row, {**verified, **invalid})["nextStatus"], "estimated")
        self.assertEqual(fund.annotate_row({**row, "stale": True}, verified)["nextStatus"], "estimated")

    def test_yahoo_same_market_day_only(self):
        # Midnight UTC Jan 1 is still December 31 in New York.
        info = {"earningsGrowth": 0.1, "mostRecentQuarter": 1782777600,
                "isEarningsDateEstimate": True, "earningsTimestamp": 1798761600}
        with TemporaryDirectory() as tmp, patch.object(fund, "ROOT", Path(tmp)), \
                patch.object(fund.time, "sleep"), patch.dict(sys.modules, {"yfinance": Mock()}):
            (Path(tmp) / "config").mkdir()
            (Path(tmp) / "config/markets.json").write_text('{"us":{}}')
            for day, estimate, status in [("2026-12-31", True, "estimated"),
                                          ("2026-12-31", False, "unknown"),
                                          ("2027-01-01", True, "unknown")]:
                sys.modules["yfinance"].Ticker.return_value.info = {**info, "isEarningsDateEstimate": estimate}
                rows, src = {"A": {"next": day}}, {}
                fund.fill_from_yahoo("us", ["A"], rows, src)
                item = fund.annotate_row({**rows["A"], "yahoo": src["A"]})
                self.assertEqual(item["nextStatus"], status)
                self.assertEqual(item["yahooQuarterEnd"], "2026-06-30")
                self.assertEqual(item["epsG"], 10.0)
                self.assertEqual(item["nextSession"], "unknown")

    def test_main_writes_schema_and_leaves_stale_rows_dated(self):
        with TemporaryDirectory() as tmp, patch.object(fund, "ROOT", Path(tmp)), \
                patch.object(fund, "load_universe", return_value=["A", "B"]), \
                patch.object(fund, "from_tradingview", return_value={"A": {"eps": 1}}), \
                patch.object(fund, "fill_from_yahoo"), patch.object(sys, "argv", ["fund.py", "th"]):
            root = Path(tmp)
            (root / "config").mkdir()
            (root / "data").mkdir()
            (root / "config/markets.json").write_text('{"th":{"universe_file":"unused"}}')
            path = root / "data/fund_th.json"
            path.write_text('{"rows":{"B":{"pe":0,"asof":"2026-03-01"}}}')
            fund.main()
            doc = json.loads(path.read_text())
            self.assertEqual(doc["schemaVersion"], "1.1.0-preview.3")
            self.assertTrue(doc["rows"]["B"]["stale"])
            self.assertEqual(doc["rows"]["B"]["asof"], "2026-03-01")
            self.assertEqual(doc["rows"]["B"]["pe"], 0)
            self.assertEqual(doc["rows"]["A"]["nextStatus"], "unknown")


if __name__ == "__main__":
    unittest.main()
