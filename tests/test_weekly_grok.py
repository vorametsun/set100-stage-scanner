"""Offline synthetic inputs for the machine-readable weekly fields."""
import json
import sys
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import fetch_data as app


FRI = date(2026, 12, 25)
NOW = datetime(2026, 12, 29, 23, tzinfo=timezone.utc)


def daily(n=360):
    dates = pd.bdate_range(end="2026-12-29", periods=n + 1).difference([pd.Timestamp(FRI)])
    c = pd.Series(range(100, 100+len(dates)), index=dates, dtype=float)
    return pd.DataFrame(dict(Open=c, High=c+3, Low=c-1, Close=c, Volume=100))


class WeeklyFields(unittest.TestCase):
    def test_short_week_and_partial(self):
        d = daily()
        d.loc["2026-12-28":, ["Close", "High", "Volume"]] = 9000
        row, _ = app.summarize(d, "us", NOW, outcomes=[])
        week = row["orbitWeeks"][-1]
        self.assertEqual((week["week"], week["lastTradeDate"], week["observations"]),
                         ("2026-12-25", "2026-12-24", 4))
        self.assertEqual(week["close"], d.loc["2026-12-24", "Close"])
        self.assertEqual(week["rvol"], .8)
        self.assertNotEqual(row["s30"], week["s30"])
        truncated = d.loc[:"2026-12-24"]
        self.assertEqual(app.summarize(truncated, "us", NOW)[0]["orbitWeeks"][-1]["week"], "2026-12-18")
        original = app.summarize(daily(), "us", NOW, outcomes=[])[0]
        self.assertEqual(original["orbitWeeks"], row["orbitWeeks"])
        self.assertEqual(original["radar"], row["radar"])

    def test_cutoff_and_four_and_five_week_slopes(self):
        for hour, expected in ((21, 11), (22, 18)):
            instant = datetime(2026, 12, 18, hour, tzinfo=timezone.utc)
            self.assertEqual(app.completed_cutoff(instant.date(), "us", instant).day, expected)
        d = daily()
        bars = app.summarize(d, "us", NOW)[0]["orbitWeeks"]
        for bar in bars:
            w = d.loc[:bar["week"]].resample("W-FRI").agg({"Close":"last","High":"max"})
            ma = w.Close.rolling(30).mean()
            for name, lag in (("slope",4),("slope5w",5)):
                self.assertAlmostEqual(bar[name], 100*(ma.iloc[-1]/ma.iloc[-1-lag]-1), places=4)
            high = w.High.iloc[-27:-1].max()
            self.assertEqual(bar["h26_prior"], high)
            self.assertAlmostEqual(bar["gap26Pct"], 100*(w.Close.iloc[-1]/high-1), places=4)
            self.assertEqual(bar["h13_prior"], w.High.iloc[-14:-1].max())

    def test_breakout_not_ma_or_h26_and_rvol_before_rounding(self):
        days = [FRI-timedelta(weeks=i) for i in reversed(range(60))]
        c = [300]*35 + [90]*24 + [105]
        h = [x+1 for x in c]
        h[-1] = 600
        def bar(v):
            return app.orbit_weeks(days, c, h, [x-1 for x in c], [100]*59+[v], FRI, details=True)[-1]
        self.assertTrue(bar(150)["breakout"])
        self.assertLess(bar(150)["slope"], 0)
        self.assertEqual(bar(150)["h26_prior"], 301)
        self.assertLess(bar(150)["gap26Pct"], 0)
        self.assertEqual(bar(149.9)["rvol"], 1.5)
        self.assertFalse(bar(149.9)["breakout"])
        c[-1] = 91
        self.assertFalse(bar(200)["breakout"])
        c[-2:] = [98, 105]
        h[-2] = 99
        self.assertFalse(bar(200)["priceCross"])

    def test_insufficient_history_vs_no_matches(self):
        for bars in (42, 43):
            d = daily(5*bars-1+2)
            d.loc[:, ["Close","Open","High","Low"]] = 200.
            row = app.summarize(d, "us", NOW, outcomes=[])[0]
            self.assertEqual(row["closedWeeks"], bars)
            self.assertEqual(row["orbitReason"], "insufficient_closed_weeks" if bars==42 else None)
            self.assertEqual(row["radarReason"], "insufficient_closed_weeks" if bars==42 else "no_matching_label")

    def test_changes_scope_gaps_and_stale(self):
        def row(sym, old="2026-12-18", new="2026-12-25", **opts):
            return dict(sym=sym, date="2026-12-29", orbitWeeks=[dict(week=old, stage=1),
                        dict(week=new, stage=2)], **opts)
        doc = dict(market="us", sessionDate="2026-12-29",
                   rows=[row("A"), row("B", stale=True), row("C","2026-12-11")],
                   ndxRows=[row("D", new="2026-12-18")], drRows=[row("E")])
        app.publish_weekly_fields(doc, FRI, {"A":56, "E":99}, 50)
        self.assertEqual(doc["schemaVersion"], "1.1.0-preview.3")
        self.assertEqual(doc["stageChanges"]["compared"], 2)
        self.assertEqual(doc["stageChanges"]["excluded"], 3)
        self.assertEqual([s["sym"] for s in doc["stageChanges"]["changes"]], ["A","E"])
        self.assertEqual(doc["drRows"][0]["rsRank"], 99)
        self.assertEqual(doc["ndxRows"][0]["orbitReason"], "week_mismatch")
        app.publish_weekly_fields(doc, FRI, {}, None)
        self.assertIsNone(doc["rows"][0]["rsRank"])

    def test_rank_same_as_replay_primary_and_supplements(self):
        self.assertEqual(app.percentile([1,1,2],1), 66)
        self.assertIsNone(app.percentile([],0))
        with TemporaryDirectory() as folder, patch.object(app, "ROOT", Path(folder)):
            frames = {"A":daily(), "B":daily(), "DR":daily(), "REF":daily()}
            frames["B"]["Close"] = 220.
            frames["DR"].loc["2026-12-28":, "Close"] = 1.
            ranks,n = app.write_replay("us", NOW, ["A","B"], {s:s for s in ("A","B","DR")},
                                       frames, ["REF"], FRI, {})
            archive = json.loads((Path(folder)/"data/replay/us-0.json").read_text())
            self.assertEqual(n, 2)
            self.assertEqual(ranks, {"A":99, "B":50, "DR":99})
            self.assertEqual(set(archive), {"A","B"})
            self.assertEqual(archive["A"][-1][5], ranks["A"])

    def test_corporate_actions(self):
        d = daily()
        self.assertEqual(app.action_flags(d), {"split":"unknown", "spinOff":"unknown"})
        d["Stock Splits"] = 0.
        self.assertEqual(app.action_flags(d)["split"], "none_reported")
        d.loc["2026-01-05", "Stock Splits"] = .2
        d.loc["2025-12-01", "Stock Splits"] = 3
        record = {"date":"2026-08-01","verifiedOn":"2026-07-15","url":"https://issuer.example/notice"}
        info = app.action_flags(d, [record,dict(record,date="2026-12-31"),{}])
        self.assertEqual(info["splits"], [{"date":"2026-01-05","ratio":.2}])
        self.assertEqual(info["spinOffs"], [record])
        self.assertEqual(app.action_flags(d.tail(20))["split"], "unknown")


if __name__ == "__main__":
    unittest.main()
