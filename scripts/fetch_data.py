#!/usr/bin/env python3
"""Fetch daily prices from Yahoo Finance and write the JSON files the page reads.

Usage:  python scripts/fetch_data.py [market]      (default market: th)

Output (see README "Data format"):
  data/<market>.json                summary row per stock + index rows
  data/charts/<market>/<NAME>.json  weekly close/volume history for the chart

The weekly Stage engine follows the default settings in ORBIT V2.0.
"""
from phase4 import radar, risk_snapshot, stats
from price_quality import checked_prices, closed_day, OlderSession, us_close
from bisect import bisect_right
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from functools import partial
import csv
import json
import math
import os
import re
import sys
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

import pandas as pd
import requests
import yfinance as yf

from nasdaq100 import load_catalog
from us_dr import additional_dr_stocks

ROOT = Path(__file__).resolve().parent.parent
CHART_WEEKS = 170  # about 3 years of weekly bars for the chart
SCHEMA_VERSION = "1.1.0-preview.3"
PRICE_BASIS = "provider_close_auto_adjust_false"


def r(x, d=4):
    """Round for JSON; NaN/inf become null."""
    if x is None:
        return None
    try:
        x = float(x)
    except (TypeError, ValueError):
        return None
    if math.isnan(x) or math.isinf(x):
        return None
    return round(x, d)


def load_universe(path):
    out = []
    for line in (ROOT / path).read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            out.append(line)
    return out


def download(symbols, period="3y"):
    """Daily OHLCV for ~3 years. Returns {symbol: DataFrame}."""
    frames = {}
    for i in range(0, len(symbols), 50):
        chunk = symbols[i:i + 50]
        for attempt in range(3):
            try:
                df = yf.download(chunk, period=period, interval="1d", auto_adjust=False, actions=True,
                                 group_by="ticker", threads=True, progress=False)
                break
            except Exception as e:  # network hiccup: retry
                print("download failed, retrying:", e, file=sys.stderr)
                time.sleep(5 * (attempt + 1))
        else:
            continue
        for s in chunk:
            try:
                d = df[s] if isinstance(df.columns, pd.MultiIndex) else df
                d = d.dropna(subset=["Close"])
                if len(d):
                    frames[s] = d
            except KeyError:
                pass
    return frames


def download_us(symbols, period, *, now):
    """Keep the metadata attached to each daily history. Bulk download discards it."""
    def history(key):
        try:
            ticker = yf.Ticker(key)
            frame = ticker.history(period=period, interval="1d", auto_adjust=False, actions=True)
            if not frame.empty and pd.isna(frame["Close"].iloc[-1]):
                frame = us_close(frame, key, ticker.history_metadata, now)
            return frame.dropna(subset=["Close"])
        except Exception as exc:
            print(f"US history unavailable for {key} ({type(exc).__name__})")
            return None

    with ThreadPoolExecutor(max_workers=6) as pool:
        return {s: d for s, d in zip(symbols, pool.map(history, symbols)) if d is not None and not d.empty}


def fetch_cfnai_monthly(previous):
    """Fetch monthly CFNAI-MA3 observations from Chicago Fed via FRED."""
    try:
        response = requests.get(
            "https://fred.stlouisfed.org/graph/fredgraph.csv",
            params={"id": "CFNAIMA3"},
            timeout=15,
        )
        response.raise_for_status()
        reader = csv.DictReader(response.content.decode("utf-8-sig").splitlines())
        points = {}
        for row in reader:
            date = row.get("observation_date") or row.get("DATE") or ""
            match = re.fullmatch(r"(\d{4}-(?:0[1-9]|1[0-2]))-01", date)
            value = r(row.get("CFNAIMA3"))
            if match and value is not None:
                points[match.group(1)] = value
        observations = sorted(points.items())[-30:]
        if not observations or (previous and observations[-1][0] < previous[-1][0]):
            raise ValueError("empty or older CFNAI-MA3 observations")
        return observations, False
    except (requests.RequestException, ValueError) as exc:
        print(f"CFNAI-MA3 refresh unavailable ({type(exc).__name__}); keeping prior observations")
        return previous, bool(previous)


def closed_month_prices(frame, now):
    if frame is None:
        return []
    current_month = now.astimezone(ZoneInfo("America/New_York")).strftime("%Y-%m")
    close = frame["Close"].dropna().sort_index()
    monthly = close.groupby(close.index.strftime("%Y-%m")).last()
    return [
        [month, price]
        for month, value in monthly.items()
        if month < current_month and (price := r(value, 2)) is not None and price > 0
    ][-24:]


def completed_cutoff(last_trade, market, now):
    """Friday label for the latest eligible market week."""
    local = now.astimezone(ZoneInfo({"th": "Asia/Bangkok", "us": "America/New_York"}[market]))
    friday = local.date() - timedelta(days=(local.weekday() - 4) % 7)
    if local.weekday() == 4 and local.hour < 17:
        friday -= timedelta(days=7)
    # On a Friday holiday, advance once a later observation is available.
    return min(last_trade, friday)


def weekly_rsi14(closes):
    """Wilder's seed is the arithmetic mean of the first 14 weekly changes."""
    if len(closes) < 15:
        return None
    gain = loss = 0.
    for i in range(1, len(closes)):
        change = closes[i] - closes[i-1]
        if not math.isfinite(change):
            return None
        if i <= 14:
            gain += max(0., change) / 14
            loss += max(0., -change) / 14
        else:
            gain = (13 * gain + max(0., change)) / 14
            loss = (13 * loss + max(0., -change)) / 14
    return r(100 * gain / (gain + loss), 2) if gain + loss else None


def describe_week(bar):
    """Describe actual availability, without implying a second provider verified the pivot."""
    bar["pivotStatus"] = "available" if bar.get("h26_prior") is not None else "unavailable"
    bar["adjustedBasis"] = ("provider_adj_close" if any(bar.get(k) is not None for k in
                            ("closeAdjusted", "s30Adjusted", "h26_priorAdjusted")) else None)


def observed_weeks(d, weekly):
    """Reject partial inputs for the new fields without changing legacy signals."""
    periods = d.index.to_period("W-FRI")
    labels = weekly.index.to_period("W-FRI")
    observed = {}
    for name in ("High", "Low", "Volume"):
        values = d[name]
        valid = values.ge(0) if name == "Volume" else values.gt(0)
        valid = (valid & values.lt(math.inf)).fillna(False)
        missing = periods[~valid.to_numpy(dtype=bool)]
        observed[name] = weekly[name].mask(labels.isin(missing)).to_numpy(
            dtype=float, na_value=math.nan).tolist()
    # A resampled .last() can silently substitute Thursday for a missing
    # Friday adjustment. Select the actual final trading record of each week.
    if "Adj Close" in d:
        calendar = pd.period_range(labels[0], labels[-1], freq="W-FRI")
        close = pd.to_numeric(d["Close"], errors="coerce")
        close = close.where((close > 0) & (close < math.inf))
        adj = pd.to_numeric(d["Adj Close"], errors="coerce")
        adj = adj.where((adj > 0) & (adj < math.inf) & close.notna())
        # Adjust before grouping. The day's factor may change within a week.
        # A single missing daily component invalidates that week's high.
        high = pd.to_numeric(d["High"], errors="coerce")
        scaled = high.where(high >= close) * (adj / close)
        valid = ((scaled > 0) & (scaled < math.inf)).fillna(False)
        weekly_high = scaled.groupby(periods).max().where(valid.groupby(periods).all())
        pivot = weekly_high.reindex(calendar).shift(1).rolling(26, min_periods=26).max()
        adj.index = periods
        final = adj[~periods.duplicated(keep="last")].reindex(calendar)
        ma = final.rolling(30, min_periods=30).mean()
        adjusted_fields = {
            "closeAdjusted": final,
            "s30Adjusted": ma,
            "slope5wAdjusted": 100 * (ma / ma.shift(5) - 1),
            "h26_priorAdjusted": pivot,
            "gap26PctAdjusted": 100 * (final / pivot - 1),
        }
        for key, values in adjusted_fields.items():
            observed[key] = values.reindex(labels).tolist()
    return observed


def volume_multiple(values, i, length):
    window = values[i-length:i+1]
    if len(window) != length + 1 or not all(math.isfinite(v) and v >= 0 for v in window):
        return None
    average = sum(window[:-1]) / length
    return window[-1] / average if average > 0 else None


def orbit_weeks(week_ends, closes, highs, lows, volumes, cutoff, history=2, *, details=False,
                observed=None):
    """Replay ORBIT V2.0's f_weekly state transitions on closed bars."""
    end = bisect_right(week_ends, cutoff)
    stage, age = 0, 0
    average = []
    prior_high, prior_low = None, None
    since_up, since_down = math.inf, math.inf
    previous_above, previous_below = False, False
    result = []

    for i in range(end):
        close = closes[i]
        ma = sum(closes[i - 29:i + 1]) / 30 if i >= 29 else None
        average.append(ma)
        # Keep the prior range from the previous bar for the crossing test.
        resistance = max(highs[i - 13:i]) if i >= 13 else None
        support = min(lows[i - 13:i]) if i >= 13 else None
        up_break = prior_high is not None and close > resistance and closes[i - 1] <= prior_high
        down_break = prior_low is not None and close < support and closes[i - 1] >= prior_low
        since_up = 0 if up_break else since_up + 1
        since_down = 0 if down_break else since_down + 1
        prior_high, prior_low = resistance, support

        above = ma is not None and close > ma * 1.01
        below = ma is not None and close < ma * 0.99
        above_two = above and previous_above
        below_two = below and previous_below
        previous_above, previous_below = above, below

        if i < 42 or average[i - 4] <= 0:
            continue
        slope = 100 * (ma / average[i - 4] - 1)
        bull = above and slope >= 0.75
        bear = below and slope <= -0.75
        advance = bull and since_up <= 3
        decline = bear and (below_two or since_down <= 3)
        previous_stage = stage

        if stage == 0:
            stage = 2 if bull else 4 if bear else 3 if ma >= average[i - 13] else 1
        elif stage == 2:
            if decline:
                stage = 4
            elif slope < 0.75 or below_two:
                stage = 3
        elif stage == 3 and decline:
            stage = 4
        elif advance:
            stage = 2
        elif stage == 1 and decline:
            stage = 4
        elif stage == 4 and (slope > -0.75 or above_two):
            stage = 1

        age = age + 1 if stage == previous_stage else 1
        if i >= end - history:
            avg_volume = sum(volumes[i - 10:i]) / 10
            rvol = volumes[i] / avg_volume if avg_volume > 0 else None
            result.append({
                "week": week_ends[i].isoformat(),
                "stage": stage,
                "s30": r(ma),
                "slope": r(slope),
                "age": age,
                "rvol": r(rvol, 2),
                "breakout": bool(up_break and rvol is not None and rvol >= 1.5),
            })
            # Only enrich the published bars, without changing Replay or ORBIT.
            if details and i >= end - 2:
                source = observed or {}
                hi = source.get("High", highs)
                lo = source.get("Low", lows)
                vol = source.get("Volume", volumes)
                window = hi[i - 26:i]
                h26 = max(window) if all(math.isfinite(v) and v > 0 for v in window) else None
                vr10 = volume_multiple(vol, i, 10)
                # Keep the two price bases separate. Both tests use unrounded
                # inputs and the same original weekly volume ratio.
                slope5 = 100 * (ma / average[i-5] - 1) if average[i-5] > 0 else None
                ready = h26 and vr10 is not None and slope5 is not None and math.isfinite(slope5)
                adjusted_signal = None
                adj_keys = ("closeAdjusted", "h26_priorAdjusted", "slope5wAdjusted")
                if vr10 is not None and all(key in source for key in adj_keys):
                    ac, ah, slope_adj = (source[key][i] for key in adj_keys)
                    if (all(v is not None and math.isfinite(v) for v in (ac, ah, slope_adj))
                            and ac > 0 and ah > 0):
                        adjusted_signal = bool(ac > ah and slope_adj > 0 and vr10 >= 1.5)
                result[-1].update(
                    close=r(close), slope5w=r(slope5),
                    high=r(hi[i]), low=r(lo[i]), volume=r(vol[i]),
                    vr30=r(volume_multiple(vol, i, 30), 2),
                    rsi14=weekly_rsi14(closes[:i+1]),
                    pctAboveS30=r(100 * (close / ma - 1)) if ma > 0 else None,
                    h26_prior=r(h26), gap26Pct=r(100 * (close / h26 - 1)) if h26 else None,
                    breakout26=bool(close > h26 and vr10 >= 1.5 and slope5 > 0) if ready else None,
                    breakout26Adjusted=adjusted_signal,
                    h13_prior=r(resistance), priceCross=bool(up_break))
                for key in ("closeAdjusted", "s30Adjusted", "slope5wAdjusted",
                            "h26_priorAdjusted", "gap26PctAdjusted"):
                    result[-1][key] = r(source[key][i]) if key in source else None
                describe_week(result[-1])
    return result


def trend_template(d):
    """Seven daily price checks used by ORBIT V2.0."""
    close = d["Close"]
    if len(close) < 252:
        return None
    last = close.iloc[-1]
    s50, s150, s200 = (close.iloc[-n:].mean() for n in (50, 150, 200))
    previous200 = close.iloc[-221:-21].mean()
    high = d["High"].iloc[-252:].max()
    low = d["Low"].iloc[-252:].min()
    if not all(math.isfinite(x) and x > 0 for x in (last, s50, s150, s200, previous200, high, low)):
        return None
    return list(map(bool, (
        last > s150 and last > s200,
        s150 > s200,
        s200 > previous200,
        s50 > s150 and s50 > s200,
        last > s50,
        last >= low * 1.30,
        last >= high * 0.75,
    )))


def collect_breadth(buckets, d, weekly, cutoff, history):
    """Calculate each fresh stock's closed-week counts once for all its indexes."""
    dates = list(weekly.index.date)
    closes = weekly["Close"].tolist()
    highs, lows = weekly["High"].tolist(), weekly["Low"].tolist()
    stages = {x["week"]: x["stage"] for x in history}
    days = list(d.index.date)
    daily = d["Close"].tolist()
    fast = slow = closes[0]
    end = bisect_right(dates, cutoff)
    for i in range(end):
        c = closes[i]
        fast += (c - fast) * 2 / 13
        slow += (c - slow) * 2 / 27
        if i < end - 53:
            continue
        day = dates[i]
        key = day.isoformat()
        b = dict(total=1, n50=0, n200=0, above50=0, above200=0,
                 staged=0, s2=0, s4=0, macd=0, nMacd=0, high=0, low=0, n52=0, up=0, down=0, compared=0)
        j = bisect_right(days, day)
        for period in (50, 200):
            if j >= period:
                avg = sum(daily[j-period:j]) / period
                if math.isfinite(avg):
                    b[f"n{period}"] += 1
                    b[f"above{period}"] += int(c > avg)
        if key in stages:
            b["staged"] += 1
            for stage in (2, 4):
                b[f"s{stage}"] += int(stages[key] == stage)
        if i >= 25:
            b["nMacd"] += 1
            b["macd"] += int(fast > slow)
        if i >= 51 and (day - dates[i-51]).days == 357:
            b["n52"] += 1
            b["high"] += int(highs[i] >= max(highs[i-51:i]))
            b["low"] += int(lows[i] <= min(lows[i-51:i]))
        if i and (day - dates[i-1]).days == 7:
            b["compared"] += 1
            b["up"] += int(c > closes[i-1])
            b["down"] += int(c < closes[i-1])
        for bucket in buckets:
            bucket.setdefault(key, Counter()).update(b)


def breadth_series(bucket, frame, size):
    prices = {}
    if frame is not None:
        weekly = frame["Close"].resample("W-FRI").last().dropna()
        prices = {day.date().isoformat(): r(price, 4) for day, price in weekly.items()}
    result, line = [], 0
    for week in sorted(bucket)[-52:]:
        b = bucket[week]
        if b["total"] < size * .8:
            continue
        line += b["up"] - b["down"]
        result.append(dict(b, week=week, price=prices.get(week), ad=line if b["compared"] else None))
    return result


def summarize(d, market, now, breadth=None, outcomes=None, ndx_breadth=None):
    """Compute the fields the page needs from a daily DataFrame."""
    close = d["Close"]
    weekly = d.resample("W-FRI").agg({"Close": "last", "High": "max", "Low": "min", "Volume": "sum"}).dropna(subset=["Close"])
    cutoff = completed_cutoff(d.index[-1].date(), market, now)
    buckets = [b for b in (breadth, ndx_breadth) if b is not None]
    wc = weekly["Close"]
    observed = observed_weeks(d, weekly)
    history = orbit_weeks(weekly.index.date, wc.tolist(), weekly["High"].tolist(),
                          weekly["Low"].tolist(), weekly["Volume"].tolist(), cutoff,
                          history=53 if buckets else 2, details=True, observed=observed)
    closed_count = bisect_right(weekly.index.date, cutoff)
    if history:
        days = d.index.date
        for bar in history[-2:]:
            label = date.fromisoformat(bar["week"])
            end = bisect_right(days, label)
            bar["lastTradeDate"] = days[end-1].isoformat()
            bar["observations"] = end - bisect_right(days, label - timedelta(days=7))
    if buckets:
        collect_breadth(buckets, d, weekly, cutoff, history)

    def sma(n, back=0):
        s = wc.iloc[: len(wc) - back] if back else wc
        return s.iloc[-n:].mean() if len(s) >= n else None

    def perf(days):
        return (close.iloc[-1] / close.iloc[-1 - days] - 1) * 100 if len(close) > days else None

    last252 = d.iloc[-252:]
    vol = d["Volume"]
    vr = None
    if len(vol) > 11 and vol.iloc[-11:-1].mean() > 0:
        vr = vol.iloc[-1] / vol.iloc[-11:-1].mean()

    summary = {
        "schemaVersion": SCHEMA_VERSION,
        "priceBasis": PRICE_BASIS,
        "rowIncludesOpenWeek": closed_count < len(weekly),
        "c": r(close.iloc[-1]),
        "trendTemplate": trend_template(d),
        "orbitWeeks": history[-2:],
        "s10": r(sma(10)),
        "s30": r(sma(30)),
        "s40": r(sma(40)),
        "s30_4w": r(sma(30, 4)),  # 30-week average 4 weeks ago: true slope
        "h52": r(last252["High"].max()) if len(weekly) >= 52 else None,
        "l52": r(last252["Low"].min()) if len(weekly) >= 52 else None,
        "p3": r(perf(63), 2),
        "p6": r(perf(126), 2),
        "pY": r(perf(252), 2),
        "vr": r(vr, 2),
        "date": d.index[-1].strftime("%Y-%m-%d"),
    }
    w = weekly.iloc[-CHART_WEEKS:]
    chart = {
        "t": [int(ts.timestamp()) for ts in w.index],
        "c": [r(x) for x in w["Close"]],
        "h": [r(x) for x in observed["High"][-CHART_WEEKS:]],
        "l": [r(x) for x in observed["Low"][-CHART_WEEKS:]],
        "v": [int(x) if math.isfinite(x) else 0 for x in w["Volume"]],
    }
    if outcomes is not None:
        summary["radar"] = radar(weekly, cutoff, orbit_weeks, outcomes)
        summary["closedWeeks"] = closed_count
        summary["orbitReason"] = (None if history else "insufficient_closed_weeks"
                                  if closed_count < 43 else "unavailable")
        summary["radarReason"] = (None if summary["radar"] else
                                  summary["orbitReason"] or "no_matching_label")
    return summary, chart


def replay_score(close):
    return sum(weight * ((close / close.shift(n) - 1) * 100).round(2)
               for weight, n in ((.4, 63), (.3, 126), (.3, 252)))


def replay_features(frame, weekly, events):
    """Append signal-time data and stop execution inputs. Rank only after all stocks."""
    close = frame["Close"]
    ma50, ma150, ma200 = (close.rolling(n).mean() for n in (50, 150, 200))
    high = frame["High"].rolling(252).max()
    low = frame["Low"].rolling(252).min()
    template = ((close > ma150) & (close > ma200) & (ma150 > ma200)
                & (ma200 > ma200.shift(21)) & (ma50 > ma150) & (ma50 > ma200)
                & (close > ma50) & (close >= low * 1.3) & (close >= high * .75))
    raw = replay_score(close)
    wc = weekly["Close"]
    macd = wc.ewm(span=12, adjust=False).mean() - wc.ewm(span=26, adjust=False).mean()
    cross = (macd > 0) & (macd.shift() <= 0)
    volume = weekly["Volume"]
    avg = volume.shift().rolling(10).mean()
    surge = (avg > 0) & (volume >= avg * 1.5)
    # Only opens below every earlier low this week can gap across a still-active stop.
    gaps, running = {}, {}
    for day, op, lo in zip(frame.index, frame["Open"], frame["Low"]):
        key = (day.date() + timedelta(days=4-day.weekday())).isoformat()
        if key not in events:
            continue
        floor = running.get(key, math.inf)
        if 0 < op < floor:
            gaps.setdefault(key, []).append([None if math.isinf(floor) else r(floor, 5), r(op, 5)])
        if lo > 0:
            running[key] = min(floor, lo)
    daily = pd.DataFrame({"score": raw, "pass": template}).resample("W-FRI").last()
    for date, score, passed, up, heavy, bottom in zip(
            weekly.index, daily["score"].reindex(weekly.index), daily["pass"].reindex(weekly.index),
            cross, surge, weekly["Low"]):
        key = date.date().isoformat()
        if key in events:
            flags = int(passed) + 2 * int(up) + 4 * int(heavy)
            events[key].extend([r(score, 5), flags, r(bottom, 5), gaps.get(key, [])])


def percentile(scores, value):
    if not scores or value is None:
        return None
    return max(1, math.floor(99 * bisect_right(scores, value) / len(scores) + .5))


def rank_replay(records, weeks):
    scores = []
    for i in range(len(weeks)):
        eligible = [series[i] for series in records.values() if series[i] and series[i][5] is not None]
        scores = sorted(bar[5] for bar in eligible)
        for bar in eligible:
            bar[5] = percentile(scores, bar[5])
    return scores


def write_replay(market, now, names, ysym, frames, benchmarks, cutoff, history_starts):
    """Use only closed Friday-labelled bars, never fill absent weeks."""
    weeks = [(cutoff - timedelta(weeks=i)).isoformat() for i in reversed(range(468))]
    def bars(frame):
        return frame.resample("W-FRI").agg({"Close": "last", "High": "max",
                                            "Low": "min", "Volume": "sum"}).dropna(subset=["Close"])
    refs = {}
    for sym in benchmarks:
        if sym in frames:
            prices = bars(frames[sym])["Close"]
            refs[sym] = {d.date().isoformat(): r(p, 5) for d, p in prices.items() if d.date() <= cutoff}
    if not refs:
        raise ValueError("no current replay benchmark")
    benchmark = max(refs, key=lambda k: sum(w in refs[k] for w in weeks))
    records = {}
    for symbol in sorted(names):
        frame = frames.get(ysym[symbol])
        if frame is None or len(frame) < 30:
            continue
        events = {}
        weekly = bars(frame)
        radar(weekly, completed_cutoff(frame.index[-1].date(), market, now), orbit_weeks, None, events)
        if events:
            replay_features(frame, weekly, events)
            records[symbol] = [events.get(w) for w in weeks]
    if len(records) < len(names)*.8 or sum(bool(row[-1] or row[-2]) for row in records.values()) < len(names)*.75:
        raise ValueError("insufficient replay coverage")
    dest = ROOT / "data" / "replay"
    dest.mkdir(parents=True, exist_ok=True)
    scores = rank_replay(records, weeks)
    # Capture fresh ranks before any restoration from previous snapshots.
    ranks = {s: series[-1][5] for s, series in records.items() if series[-1]}
    for symbol in set(ysym).difference(names):
        frame = frames.get(ysym[symbol])
        if frame is None:
            continue
        prices = frame.loc[:cutoff.isoformat(), "Close"]
        if len(prices) > 252 and (cutoff - prices.index[-1].date()).days < 7:
            ranks[symbol] = percentile(scores, r(replay_score(prices.tail(253)).iloc[-1], 5))
    # Avoid deleting valid historical bars when a constituent drops out of the feed.
    manifest = dest / f"{market}.json"
    if manifest.exists():
        prior = json.loads(manifest.read_text())
        if prior["weeks"][-1] > weeks[-1]:
            raise ValueError("replay week regressed")
        if prior["version"] == 2:
            for part in prior["parts"]:
                saved = json.loads((dest / part).read_text())
                for symbol, series in saved.items():
                    if symbol not in names or symbol in history_starts:
                        continue
                    old = dict(zip(prior["weeks"], series))
                    bars = records.setdefault(symbol, [None] * len(weeks))
                    for i, day in enumerate(weeks):
                        if bars[i] is None and old.get(day):
                            bars[i] = old[day]
    items = sorted(records.items())
    parts = []
    for i in range(0, len(items), 30):
        name = f"{market}-{i//30}.json"
        content = json.dumps(dict(items[i:i+30]), separators=(",", ":"), allow_nan=False)
        parts.append(name)
        (dest / name).write_text(content, encoding="utf-8")
    summary = dict(version=2, weeks=weeks, parts=parts, market=market, size=len(names), benchmark=benchmark,
                   reference=[refs[benchmark].get(w) for w in weeks])
    (dest / f"{market}.json").write_text(json.dumps(summary, separators=(",", ":")), encoding="utf-8")
    return ranks, len(scores)


def portfolio_snapshot(market, now, frames, ysym, names, benchmarks, cutoff):
    """Public quotes and indicators only. No holdings are sent to the data job."""
    days = [cutoff - timedelta(weeks=1), cutoff]
    raw = [{}, {}]
    assets = {}
    for symbol, key in ysym.items():
        df = frames.get(key)
        if df is None or len(df) < 30:
            continue
        w = df.resample("W-FRI").agg({"Close":"last","High":"max","Low":"min"}).dropna(subset=["Close"])
        end = completed_cutoff(df.index[-1].date(), market, now)
        w = w[w.index.date <= end]
        if len(w) < 15:
            continue
        for i, day in enumerate(days):
            if day > end or day not in w.index.date:
                continue
            c = df.loc[df.index.date <= day, "Close"]
            if len(c) > 252 and all(c.iloc[-n-1] > 0 for n in (63,126,252)):
                raw[i][symbol] = sum(weight * round(100*(c.iloc[-1]/c.iloc[-n-1]-1), 2)
                                     for weight, n in ((.4,63),(.3,126),(.3,252)))
        close = w["Close"]
        macd = close.ewm(span=12, adjust=False).mean() - close.ewm(span=26, adjust=False).mean()
        gap = macd - macd.ewm(span=9, adjust=False).mean()
        tr = pd.concat([w["High"]-w["Low"], (w["High"]-close.shift()).abs(),
                        (w["Low"]-close.shift()).abs()], axis=1).max(axis=1)
        atr = tr.iloc[:14].mean()
        levels = []
        for i in range(13, len(w)):
            if i > 13:
                atr = (13*atr + tr.iloc[i])/14
            levels.append((w.index[i].date().isoformat(), r(close.iloc[i]-3*atr)))
        # Suffix maxima compressed into change points for any purchase date.
        trail = []
        for day, level in reversed(levels):
            if level is not None and (not trail or level > trail[-1][1]):
                trail.append([day, level])
        assets[symbol] = dict(week=w.index[-1].date().isoformat(), first=levels[0][0],
                              trail=trail[::-1], atr=r(atr),
                              gap=[r(v, 7) for v in gap.iloc[-2:]] if len(w)>=35 else [])
    for scores in raw:
        peers = sorted(scores[x] for x in names if x in scores)
        for symbol, item in assets.items():
            rank = None
            if symbol in scores and peers:
                rank = max(1, math.floor(99*bisect_right(peers,scores[symbol])/len(peers)+.5))
            item.setdefault("rs", []).append(rank)
    def daily(frame):
        if frame is None:
            return {}
        return {d.date().isoformat(): r(p, 6) for d,p in frame["Close"].items() if p > 0}
    ref = next((key for key in benchmarks if key in frames), None)
    result = dict(week=cutoff.isoformat(), benchmark=ref, prices=daily(frames.get(ref)), assets=assets)
    if market == "us":
        result["fx"] = daily(frames.get("USDTHB=X"))
        if not result["fx"]:
            raise ValueError("missing USDTHB")
    if not result["prices"] or len(assets) < len(names)*.8:
        raise ValueError("insufficient portfolio data")
    dest = ROOT / "data" / f"portfolio-{market}.json"
    if dest.exists():
        previous = json.loads(dest.read_text())
        if previous["week"] > result["week"]:
            raise ValueError("portfolio week regressed")

        for key in ("prices", "fx"):
            old = previous.get(key, {})
            if old and max(old) > max(result.get(key, {}), default=""):
                raise ValueError(f"portfolio {key} regressed")
        for symbol in ysym:
            if symbol not in assets and ysym[symbol] not in frames and symbol in previous["assets"]:
                assets[symbol] = {**previous["assets"][symbol], "stale": True}
    dest.write_text(json.dumps(result, allow_nan=False, separators=(",", ":")), encoding="utf-8")


def retain_current(path, previous, session):
    """Preserve a complete newer close. Migrate legacy long Stage ages using paired Replay weeks."""
    rows = previous.get("rows", [])
    if not rows or any(row.get("stale") or row.get("date") != session
                       for row in rows + previous.get("drRows", []) + previous.get("ndxRows", []) + previous.get("indices", [])):
        return False
    if not previous.get("sessionDate"):
        folder = path.parent / "replay"
        replay = json.loads((folder / path.name).read_text())
        days = replay["weeks"][-2:]
        by_symbol = {row["sym"]: row for row in rows}
        for part in replay["parts"]:
            for symbol, series in json.loads((folder / part).read_text()).items():
                row = by_symbol.get(symbol, {})
                weeks = row.get("orbitWeeks", [])
                bars = series[-2:]
                if ([w["week"] for w in weeks] != days or len(bars) != 2 or
                        not all(b and w["stage"] == b[1] and w["age"] >= 100 and b[2] > w["age"]
                                for w, b in zip(weeks, bars)) or bars[1][2] != bars[0][2]+1):
                    continue
                for w, b in zip(weeks, bars):
                    w["age"] = b[2]
                if row.get("radar") and row["radar"]["week"] == days[-1]:
                    row["radar"]["age"] = bars[-1][2]
        previous["sessionDate"] = session
        path.write_text(json.dumps(previous, ensure_ascii=False, allow_nan=False, separators=(",", ":")))
    if os.getenv("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a") as f:
            print("retained=true", file=f)
    return True


def action_flags(frame, reviewed=None):
    """Trailing 52 calendar weeks ending on the quote date, separate from weekly signals."""
    session = frame.index[-1].date()
    start = session - timedelta(days=363)
    values = frame.loc[start.isoformat():, "Stock Splits"] if "Stock Splits" in frame else None
    splits = []
    if values is not None:
        for stamp, ratio in values[values > 0].items():
            value = r(ratio, 8)
            if value and value != 1:
                splits.append({"date": stamp.date().isoformat(), "ratio": value})
    # No event reported is distinct from a missing or partial action feed.
    complete = (values is not None and frame.index[0].date() <= start
                and values.notna().all() and (values >= 0).all() and (values < math.inf).all())
    flags = {"split": "reported" if splits else "none_reported" if complete else "unknown",
             "spinOff": "unknown"}
    if splits:
        flags["splits"] = splits
    if isinstance(reviewed, list):
        events = []
        for entry in reviewed:
            try:
                day = date.fromisoformat(entry["date"])
                verified = date.fromisoformat(entry["verifiedOn"])
                url = urlsplit(entry["url"])
                if (start <= day <= session and verified <= session and url.scheme == "https"
                        and url.hostname and not url.username):
                    events.append(dict(date=day.isoformat(), verifiedOn=verified.isoformat(), url=entry["url"]))
            except (KeyError, TypeError, ValueError, AttributeError):
                continue
        if events:
            flags.update(spinOff="confirmed", spinOffs=events)
    return flags


def publish_weekly_fields(doc, cutoff, ranks, peers):
    """Publish valid transitions for all unique stocks, including DR and Nasdaq supplements."""
    week = cutoff.isoformat()
    prior = (cutoff - timedelta(weeks=1)).isoformat()
    changes = []
    compared = 0
    seen = set()
    for key in ("rows", "ndxRows", "drRows"):
        for row in doc.get(key, []):
            sym = row["sym"]
            if sym in seen:
                raise ValueError("Duplicate weekly symbol: " + sym)
            seen.add(sym)
            # Preserve a retained row verbatim, including its original data date.
            if row.get("stale") or row.get("date") != doc["sessionDate"]:
                continue
            row["rsRank"] = None
            bars = row.get("orbitWeeks") or []
            if not bars:
                continue
            if bars[-1]["week"] != week:
                row.update(orbitReason="week_mismatch", radarReason="week_mismatch")
                continue
            row["rsRank"] = ranks.get(sym)
            if len(bars) < 2 or bars[-2]["week"] != prior:
                continue
            before, after = bars[-2]["stage"], bars[-1]["stage"]
            if before in (1, 2, 3, 4) and after in (1, 2, 3, 4):
                compared += 1
                if before != after:
                    changes.append({"sym": sym, "from": before, "to": after})
    doc.update(schemaVersion=SCHEMA_VERSION, closedWeek=week,
               priceBasis=PRICE_BASIS,
               priceBasisDetails={"field": "Close", "autoAdjust": False,
                                  "dividendAdjustmentByStage": False,
                                  "splitAdjustment": "as_provided",
                                  "s30AdjustedField": "Adj Close",
                                  "h26_priorAdjustedMethod": "daily High * (Adj Close / Close)",
                                  "fallbackAdjustment": "unknown"},
               rsReference={"method": "Replay", "week": week, "eligible": peers,
                            "universe": "S&P 500" if doc["market"] == "us" else "SET100"},
               stageChanges={"fromWeek": prior, "toWeek": week, "compared": compared,
                             "excluded": len(seen) - compared, "changes": changes})


def save_market_snapshot(out):
    (ROOT / "data" / (out["market"] + ".json")).write_text(
        json.dumps(out, ensure_ascii=False, allow_nan=False, separators=(",", ":")), encoding="utf-8")


def main():
    market = sys.argv[1] if len(sys.argv) > 1 else "th"
    now = datetime.now(timezone.utc)
    if market == "global":
        from global_markets import refresh_global
        refresh_global(ROOT, now, download, orbit_weeks)
        return
    cfg = json.loads((ROOT / "config/markets.json").read_text(encoding="utf-8"))[market]
    reviewed = {}
    path = ROOT / "config/spin_offs.json"
    if path.exists():
        reviewed = json.loads(path.read_text(encoding="utf-8")).get(market, {})
    names = load_universe(cfg["universe_file"])
    dr_stocks = additional_dr_stocks(names) if market == "us" else {}
    catalog = load_catalog(ROOT / cfg["nasdaq_file"]) if market == "us" else {}
    # Keep the ticker spelling already used for charts, the watchlist and the portfolio.
    aliases = {n.replace("-", "."): n for n in [*names, *dr_stocks]}
    nasdaq = {aliases.get(n.replace("-", "."), n): info for n, info in catalog.get("stocks", {}).items()}
    ndx_stocks = {n: info for n, info in nasdaq.items() if n.replace("-", ".") not in aliases}
    symbols = [*names, *dr_stocks, *ndx_stocks]
    suffix = cfg.get("yahoo_suffix", "")
    # Yahoo writes class shares with a dash (BRK.B -> BRK-B)
    conv = (lambda n: n.replace(".", "-")) if cfg.get("dot_to_dash") else (lambda n: n)
    ysym = {n: conv(n) + suffix for n in symbols}
    idx = cfg.get("indices", [])

    bench_cfg = cfg["benchmark"]
    bench_list = bench_cfg if isinstance(bench_cfg, list) else [bench_cfg]
    if "SPY" in bench_list and not any(row[0] == "SPY" for row in idx):
        idx.append(["SPY", "S&P 500 (SPY ETF)"])

    # previous file: keep yesterday's row for a stock that still fails today
    prev_path = ROOT / "data" / f"{market}.json"
    prev = {}
    previous = {}
    if prev_path.exists():
        previous = json.loads(prev_path.read_text(encoding="utf-8"))
        prev = {row["sym"]: row for key in ("rows", "drRows", "ndxRows", "indices") for row in previous.get(key, [])}

    history_starts = cfg.get("history_starts", {})
    supplement = {} if cfg.get("tradingview_fallback") else None
    prices = partial(download_us, now=now) if market == "us" else download
    try:
        frames, session = checked_prices(market, now, names, ysym, [e[0] for e in idx],
                                         previous, prices, history_starts, supplement)
    except OlderSession as exc:
        if not retain_current(prev_path, previous, closed_day(now, market).isoformat()):
            raise
        print(f"::warning::{exc}. Kept the existing close and original update time.")
        return
    if market == "th":
        # The archive can contain a matching TV bar even when Yahoo supplied the close.
        fallback = {key for key, frame in frames.items() if frame.attrs.get("thai_fallback_close")}
    else:
        fallback = {key for key, bars in (supplement or {}).get("fallbackBars", {}).items()
                    if bars[-1][0] == session}
    # A single fresh index quote is not a usable benchmark. Require a closed
    # ORBIT state and a six-month return before selecting the primary or ETF.
    for symbol in bench_list:
        if symbol in frames:
            summary, _ = summarize(frames[symbol], market, now)
            if not summary["orbitWeeks"] or summary["p6"] is None:
                del frames[symbol]
    # A Friday without a session must not advance just the replay/portfolio.
    cutoff = completed_cutoff(datetime.fromisoformat(session).date(), market, now)
    cutoff -= timedelta(days=(cutoff.weekday() - 4) % 7)
    charts = {}
    chart_dir = ROOT / "data/charts" / market
    chart_dir.mkdir(parents=True, exist_ok=True)

    # optional sector map and hand-picked themes
    sectors = {}
    if cfg.get("sectors_file") and (ROOT / cfg["sectors_file"]).exists():
        with open(ROOT / cfg["sectors_file"], encoding="utf-8") as fh:
            sectors = {x["symbol"]: (x["sector"], x["sub_industry"], x.get("company", "")) for x in csv.DictReader(fh)}
    themes = {}
    tp = ROOT / "config/themes.json"
    if tp.exists():
        themes = json.loads(tp.read_text(encoding="utf-8")).get(market, {})

    rows, missing, dr_rows, dr_missing = [], [], [], []
    ndx_rows, ndx_missing = [], []
    breadth, ndx_breadth = {}, {}
    outcomes = []
    for n in symbols:
        if n in dr_stocks:
            destination, missing_list, extra = dr_rows, dr_missing, dr_stocks[n]
        elif n in ndx_stocks:
            destination, missing_list, extra = ndx_rows, ndx_missing, ndx_stocks[n]
        else:
            destination, missing_list, extra = rows, missing, None
        d = frames.get(ysym[n])
        if d is None:
            missing_list.append(n)
            if n in prev:
                destination.append({**prev[n], "stale": True})
            continue
        s, ch = summarize(d, market, now, breadth if extra is None else None,
                          outcomes if extra is None else [], ndx_breadth if n in nasdaq else None)
        row = {"sym": n, "n": n, **s}
        row["corporateActions"] = action_flags(d, reviewed.get(n))
        row["corporateActions"]["splitSource"] = "Yahoo Finance" if "Stock Splits" in d else None
        row["corporateActions"]["asOf"] = row["date"]
        if ysym[n] in fallback:
            row["source"] = "TradingView"
            row["priceBasis"] = "fallback_close_adjustment_unknown"
        if n in sectors:
            row["sec"], row["sub"], company = sectors[n]
            if company:
                row["company"] = company
        if extra is not None:
            row.update(company=extra["name"], sec=extra.get("sector", ""), sub=extra.get("industry", ""))
        destination.append(row)
        charts[n] = json.dumps(ch, allow_nan=False, separators=(",", ":"))

    indices = []
    for entry in idx:
        sym, label = entry[0], entry[1]
        if sym == "SPY" and "^GSPC" in frames:
            continue
        d = frames.get(sym)
        if d is None:
            missing.append(sym)
            if sym in prev:
                indices.append({**prev[sym], "stale": True})
            continue
        s, _ = summarize(d, market, now)
        item = {"sym": sym, "n": label, **s}
        if sym in fallback:
            item["source"] = "TradingView"
            item["priceBasis"] = "fallback_close_adjustment_unknown"
        if len(entry) > 2:
            item["gics"] = entry[2]  # the sector this index/ETF stands for
        indices.append(item)

    have = {i["sym"] for i in indices if not i.get("stale")}
    benchmark = next((b for b in bench_list if b in have), previous.get("benchmark", bench_list[0]))
    series = breadth_series(breadth, frames.get(benchmark), len(names))
    old_week = (previous.get("breadth") or [{}])[-1].get("week", "")
    if not series or series[-1]["week"] < old_week or series[-1]["week"] != cutoff.isoformat():
        raise ValueError("Incomplete or older week; keeping previous market files")
    if market == "us" and "USDTHB=X" not in frames:
        missing.append("USDTHB=X")
    out = {
        "market": market,
        "sessionDate": session,
        "updated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "source": "Yahoo Finance via yfinance",
        "benchmark": benchmark,
        "breadth": series,
        "universeSize": len(names),
        "earlyForward": stats(outcomes),
        "currency": cfg.get("currency", ""),
        "lot": cfg.get("lot", 1),
        "missing": missing,
        "indices": indices,
        "themes": themes,
        "rows": rows,
    }
    if supplement:
        out.update(supplement)
        out["source"] = "Yahoo Finance via yfinance + TradingView"
    if market == "us":
        try:
            from global_markets import refresh_global
            refresh_global(ROOT, now, download, orbit_weeks)
            out["globalStale"] = False
        except Exception as exc:
            print(f"::warning::Global refresh failed: {exc}")
            out["globalStale"] = True
        try:
            risk = risk_snapshot(download, cutoff)
            if risk["history"][-1]["score"] is None:
                raise ValueError("Insufficient risk coverage")
            out["risk"] = risk
        except Exception as exc:
            print(f"::warning::Risk refresh failed: {exc}")
            out["risk"] = previous.get("risk")
            out["riskStale"] = True
        out["drRows"] = dr_rows
        out["drMissing"] = dr_missing
        out["nasdaq100"] = list(nasdaq)
        out["nasdaqAsOf"] = catalog["asOf"]
        out["ndxRows"] = ndx_rows
        out["ndxMissing"] = ndx_missing
        out["nasdaqBreadth"] = breadth_series(ndx_breadth, frames.get("^NDX"), len(nasdaq))
        print(f"Nasdaq-100: {len(nasdaq)} members, {len(ndx_rows)} supplemental price rows; missing fresh prices: {ndx_missing}")
        print(f"US DR supplements: {len(dr_rows)}/{len(dr_stocks)} with price rows; missing fresh prices: {dr_missing}")
        out["sp500Monthly"] = closed_month_prices(frames.get("^GSPC"), now) or previous.get("sp500Monthly", [])
        out["cfnaiMonthly"], out["cfnaiMonthlyStale"] = fetch_cfnai_monthly(
            previous.get("cfnaiMonthly", [])
        )
    ranks, peers = {}, None
    try:
        ranks, peers = write_replay(market, now, names, ysym, frames, bench_list, cutoff, history_starts)
    except Exception as exc:
        print(f"::warning::Replay refresh failed: {exc}")
        out["replayStale"] = True
    publish_weekly_fields(out, cutoff, ranks, peers)
    try:
        portfolio_snapshot(market, now, frames, ysym, names, bench_list, cutoff)
    except Exception as exc:
        print(f"::warning::Portfolio snapshot failed: {exc}")
        out["portfolioStale"] = True
    for n, content in charts.items():
        (chart_dir / f"{n}.json").write_text(content, encoding="utf-8")
    save_market_snapshot(out)
    print(f"{market}: {len(rows)} stocks, {len(indices)} indices, missing: {missing}")


if __name__ == "__main__":
    main()
