"""Validate a market batch before publishing any of its price files."""
from collections import Counter
from datetime import date, datetime, timedelta
import math
from zoneinfo import ZoneInfo

import pandas as pd
import requests


class OlderSession(ValueError):
    """An older batch may be discarded if we already have the final close."""


def closed_day(now, market):
    local = now.astimezone(ZoneInfo({"th": "Asia/Bangkok", "us": "America/New_York"}[market]))
    day = local.date() - timedelta(days=int(local.hour < 17))
    return day - timedelta(days=max(day.weekday() - 4, 0))


def clean(frame, limit):
    if frame is None or frame.empty:
        return None
    # Yahoo's daily index represents exchange-local dates, even when tz-aware.
    frame = frame.copy()
    frame.index = frame.index.tz_localize(None).normalize()
    frame = frame.loc[(frame.index <= pd.Timestamp(limit)) & (frame["Close"] > 0)]
    frame = frame[~frame.index.duplicated(keep="last")].sort_index()
    return None if frame.empty else frame


def last(frame):
    return frame.index[-1].date().isoformat() if frame is not None else ""


def segment_start(frame):
    """A missing weekly bar inside recent history must not compress the SMA."""
    if frame is None or len(frame) < 2:
        return 0
    dates = frame.index.to_period("W-FRI").asi8
    breaks = ((dates[1:] - dates[:-1]) > 1).nonzero()[0]
    return int(breaks[-1]) + 1 if len(breaks) else 0


def repair(frame, recent):
    """Join overlapping price series only when the price bases agree."""
    if recent is None or last(recent) < last(frame):
        return frame
    if frame is None:
        return recent
    common = frame.index.intersection(recent.index)[-5:]
    if len(common) == 0 or ((frame.loc[common, "Close"] / recent.loc[common, "Close"] - 1).abs() > .001).any():
        return recent if last(recent) > last(frame) else frame
    joined = pd.concat([frame, recent]).sort_index(kind="stable")
    return joined[~joined.index.duplicated(keep="last")]


def thai_quotes(tickers):
    """One batch. The newest candle may still be trading in Bangkok."""
    fields = ("time", "open", "high", "low", "close", "volume")
    columns = [field + suffix for suffix in ("", "[1]", "[2]") for field in fields]
    res = requests.post("https://scanner.tradingview.com/thailand/scan",
                        headers={"User-Agent": "Mozilla/5.0"}, timeout=15,
                        json={"symbols": {"tickers": list(tickers)}, "columns": columns})
    res.raise_for_status()
    return res.json().get("data") or []


def valid_bar(bar, session, index=False):
    if not isinstance(bar, list) or len(bar) != 6:
        return False
    day, op, high, low, close, volume = bar
    try:
        when = date.fromisoformat(day)
    except (TypeError, ValueError):
        return False
    numbers = (op, high, low, close) if index and volume is None else (op, high, low, close, volume)
    return (when.weekday() < 5 and when.isoformat() == day <= session
            and all(type(x) in (float, int) and math.isfinite(x) for x in numbers)
            and (volume is None or volume >= 0) and 0 < low <= min(op, close) <= max(op, close) <= high)


def supplement_thai(frames, session, previous, result):
    """Keep dated real observations between jobs. Yahoo takes precedence on overlaps."""
    tickers = {}
    for key, frame in frames.items():
        if not key.endswith(".BK"):
            continue
        if last(frame) < session or (key == "^SET.BK" and len(frame) < 215) or segment_start(frame.tail(262)):
            tickers["SET:" + key[:-3].lstrip("^")] = key
    saved = previous.get("fallbackBars", {})
    bars = {key: {bar[0]: bar for bar in saved.get(key, []) if valid_bar(bar, session)}
            for key in frames if key.endswith(".BK")}
    try:
        quotes = thai_quotes(tickers) if tickers else []
    except (requests.RequestException, ValueError, AttributeError) as exc:
        print(f"::warning::Thai price fallback unavailable ({type(exc).__name__})")
        quotes = []
    for row in quotes:
        if not isinstance(row, dict) or not isinstance(row.get("s"), str) or row["s"] not in tickers:
            continue
        key = tickers[row["s"]]
        values = row.get("d")
        if not isinstance(values, list):
            continue
        for i in range(0, min(len(values), 18), 6):
            try:
                day = datetime.fromtimestamp(values[i], ZoneInfo("Asia/Bangkok")).date().isoformat()
            except (TypeError, ValueError, OverflowError, OSError):
                continue
            bar = [day, *values[i+1:i+6]]
            if not valid_bar(bar, session, index=key == "^SET.BK"):
                continue
            if key == "^SET.BK":
                if day == session:
                    result["spot"] = dict(sym=key, date=day, c=bar[4], source="TradingView")
            else:
                bars[key].setdefault(day, bar)
    cache = {}
    for key, by_date in bars.items():
        frame = frames[key]
        supplement = [bar for day, bar in sorted(by_date.items())
                      if frame is None or pd.Timestamp(day) not in frame.index][-520:]
        if not supplement:
            continue
        cache[key] = supplement
        if supplement[-1][0] != session and last(frame) != session:
            continue
        extra = pd.DataFrame(supplement, columns=["Date", "Open", "High", "Low", "Close", "Volume"])
        extra.index = pd.to_datetime(extra.pop("Date"))
        frames[key] = extra if frame is None else pd.concat([frame, extra]).sort_index()
    if cache:
        result["fallbackBars"] = cache


def checked_prices(market, now, names, ysym, indices, previous, download, history_starts=None, supplement=None):
    limit = closed_day(now, market)
    primary = [ysym[n] for n in names]
    starts = {ysym[n]: day for n, day in (history_starts or {}).items() if n in ysym}
    old = {ysym.get(r["sym"], r["sym"]): r
           for field in ("rows", "drRows", "indices") for r in previous.get(field, [])}
    keys = list(dict.fromkeys(indices + list(ysym.values()) + (["USDTHB=X"] if market == "us" else [])))
    raw = download(keys, "10y")
    frames = {s: clean(raw.get(s), limit) for s in keys}
    counts = Counter(last(frames[k]) for k in primary if frames[k] is not None)
    if not counts or max(counts.values()) <= len(names) / 2:
        raise ValueError("No majority price session; keeping previous market files")
    session = counts.most_common(1)[0][0]
    prior = Counter(r["date"] for r in previous.get("rows", []) if not r.get("stale") and r.get("date"))
    previous_session = previous.get("sessionDate") or (prior.most_common(1)[0][0] if prior else "")
    if session < previous_session and previous_session == limit.isoformat():
        raise OlderSession(f"Received {session}, already have {previous_session}")
    if session < previous_session or (limit - pd.Timestamp(session).date()).days > 7:
        raise ValueError(f"Outdated market session {session}; keeping previous market files")

    def needs_retry(key, frame):
        row = old.get(key, {})
        return (last(frame) != session or segment_start(frame.tail(262))
                or (key in indices and len(frame) < 215)
                or (row.get("pY") is not None and len(frame) <= 252))

    # Retry missing long histories as a batch. Bound the separate shorter requests
    # even when the vendor drops a whole chunk. Indices have priority.
    missing = [k for k in keys if frames[k] is None]
    if missing:
        for key, frame in download(missing, "10y").items():
            frames[key] = clean(frame, limit)
    retries = 0
    good = {}
    for key, frame in frames.items():
        if needs_retry(key, frame) and retries < 8:
            retries += 1
            recent = clean(download([key], "2y").get(key), limit)
            frames[key] = repair(frame, recent)
    if market == "th" and supplement is not None:
        supplement_thai(frames, session, previous, supplement)
    for key, frame in frames.items():
        if last(frame) == session and session >= old.get(key, {}).get("date", ""):
            # Keep the latest real quote but do not bridge a suspension or vendor gap.
            if key in starts:
                frame = frame.loc[starts[key]:]
                if frame.empty:
                    continue
            start = segment_start(frame)
            good[key] = frame.iloc[start:] if start else frame
    count = sum(k in good for k in primary)
    if count < len(names) * .8:
        raise ValueError(f"Only {count}/{len(names)} current quotes for {session}; keeping previous files")
    return good, session
