"""Offline tests for SEC provenance and period alignment. All numbers are synthetic."""
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import fetch_sec_fundamentals as sec


Q2 = dict(accn="0000000001-26-000003", form="10-Q", filed="2026-07-21",
          fy=2026, fp="Q2", start="2026-04-01", end="2026-06-30", val=900)
OCF = "NetCashProvidedByUsedInOperatingActivities"


def balance(value, anchor=Q2, **more):
    item = dict(anchor, val=value, **more)
    del item["start"]
    return item


def concept(*values, unit="USD"):
    return {"units": {unit: list(values)}}


def summarize(entries, taxonomy="us-gaap"):
    return sec.summarize({"facts": {taxonomy: entries}}, 1)


class SecGrokTests(unittest.TestCase):
    def test_income_and_revenues_ytd(self):
        cumulative = dict(Q2, start="2026-01-01", val=321)
        row = summarize({"Revenues": concept(Q2, cumulative), "NetIncomeLoss": concept(
            dict(Q2, val=60), dict(cumulative, val=100)), OCF: concept(dict(cumulative, val=50))})
        m = row["metrics"]
        self.assertEqual((m["revenue"]["value"], m["revenueYtd"]["value"]), (900, 321))
        self.assertEqual(m["netIncomeYtd"]["start"], m["operatingCashFlowYtd"]["start"])
        self.assertEqual(m["netIncomeYtd"]["value"], 100)
        self.assertEqual(m["netIncome"]["value"], 60)

    def test_quarter_and_cumulative(self):
        row = summarize({"Revenues": concept(Q2), OCF: concept(
            dict(Q2, val=12), dict(Q2, val=29, start="2026-01-01"),
            dict(Q2, val=18, start="2025-01-01", end="2025-06-30"),
            dict(Q2, val=7, start="2025-04-01", end="2025-06-30"))})
        self.assertEqual((row["fiscalYear"], row["fiscalPeriod"], row["accn"]), (2026, "Q2", Q2["accn"]))
        q, y = [row["metrics"][k] for k in ("operatingCashFlow", "operatingCashFlowYtd")]
        self.assertEqual((q["basis"], q["value"], q["prior"]), ("quarter", 12, 7))
        self.assertEqual((y["basis"], y["value"], y["prior"]), ("ytd", 29, 18))
        self.assertEqual((y["start"], y["end"], y["priorStart"]), ("2026-01-01", "2026-06-30", "2025-01-01"))
        self.assertEqual(y["concept"], "us-gaap:" + OCF)

    def test_no_quarter_from_ytd_or_unsupported_span(self):
        q3 = dict(Q2, fp="Q3", start="2026-07-01", end="2026-09-30", filed="2026-10-30")
        cumulative = dict(q3, start="2026-01-01", val=-43)
        self.assertIsNone(summarize({OCF: concept(cumulative)}))
        row = summarize({"Revenues": concept(q3), OCF: concept(cumulative)})
        self.assertNotIn("operatingCashFlow", row["metrics"])
        self.assertEqual(row["metrics"]["operatingCashFlowYtd"]["value"], -43)
        for wrong in [dict(cumulative, fp="Q2"), dict(cumulative, start="2026-04-01")]:
            self.assertEqual(set(summarize({"Revenues": concept(q3), OCF: concept(wrong)})["metrics"]), {"revenue"})

    def test_balance_at_period_end(self):
        row = summarize({"Revenues": concept(Q2),
                         "AccountsReceivableNetCurrent": concept(balance(22), balance(11, end="2025-06-30")),
                         "InventoryNet": concept(balance(0), balance(19, end="2025-12-31"))})
        ar, inv = [row["metrics"][k] for k in ("receivables", "inventory")]
        self.assertEqual((ar["start"], ar["end"], ar["prior"], ar["priorEnd"]), (None, Q2["end"], 11, "2025-06-30"))
        self.assertEqual((inv["basis"], inv["value"], inv["prior"]), ("instant", 0, None))

    def test_refuse_unmatched_or_invalid_balances(self):
        mismatches = [concept(balance(1, accn="0000000001-26-000001")),
                      concept(balance(2, end="2026-03-31")),
                      concept(balance(3), unit="EUR"), concept(Q2),
                      concept(balance(True)), concept(balance(float("nan"))),
                      concept(balance(4), balance(5)), concept(balance(6, form="8-K"))]
        for invalid in mismatches:
            with self.subTest(invalid=invalid):
                result = summarize({"Revenues": concept(Q2), "InventoryNet": invalid,
                                    "IncreaseDecreaseInAccountsReceivable": concept(Q2)})
                self.assertEqual(set(result["metrics"]), {"revenue"})

    def test_ifrs_annual(self):
        fy = dict(Q2, form="20-F", fp="FY", start="2025-07-01")
        row = summarize({"Revenue": concept(fy, unit="EUR"),
                         "CashFlowsFromUsedInOperatingActivities": concept(dict(fy, val=42), unit="EUR"),
                         "CurrentTradeReceivables": concept(balance(35, fy), unit="EUR"),
                         "Inventories": concept(balance(15, fy), unit="EUR")}, "ifrs-full")
        self.assertEqual(row["metrics"]["operatingCashFlow"]["basis"], "annual")
        self.assertNotIn("operatingCashFlowYtd", row["metrics"])
        self.assertEqual(row["metrics"]["inventory"]["currency"], "EUR")
        self.assertEqual(row["metrics"]["receivables"]["concept"], "ifrs-full:CurrentTradeReceivables")

    def test_schema_and_missing_metrics(self):
        row = summarize({"Revenues": concept(Q2)})
        with TemporaryDirectory() as tmp, patch.object(sec, "OUTPUT", Path(tmp) / "out.json"):
            sec.save_snapshot({"ABC": row}, 1, ["XYZ"])
            doc = json.loads(sec.OUTPUT.read_text())
        self.assertEqual(doc["schemaVersion"], "1.1.0-preview.3")
        self.assertEqual(doc["noEligible"], ["XYZ"])
        self.assertEqual(set(doc["rows"]["ABC"]["metrics"]), {"revenue"})


if __name__ == "__main__":
    unittest.main()
