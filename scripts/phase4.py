"""Closed-week radar and cross-asset stress indicators for STAGE."""
from datetime import timedelta
from statistics import mean


def stats(sample):
    return {"n": len(sample), "mean": round(mean(sample), 2) if sample else None,
            "positive": sum(x > 0 for x in sample)}


def radar(weekly, cutoff, orbit, outcomes, replay=None):
    dates = list(weekly.index.date)
    c, h, low, vol = (weekly[k].tolist() for k in ("Close", "High", "Low", "Volume"))
    history = orbit(dates, c, h, low, vol, cutoff, history=170 if replay is None else len(dates))
    index = {d.isoformat(): i for i, d in enumerate(dates)}
    latest, pivot, crossed = None, None, None
    entry = None
    for bar in history:
        i = index[bar["week"]]
        stage, age = bar["stage"], bar["age"]
        resistance = max(h[i-13:i])
        if c[i] > resistance and c[i-1] <= max(h[i-14:i-1]):
            pivot, crossed = resistance, i
        ma = bar["s30"]
        if not ma or not c[i]:
            continue
        distance = 100 * (c[i] / ma - 1)
        if stage == 2 and age == 1:
            entry = pivot if crossed is not None and i-crossed <= 3 else None
        label = None
        if stage == 1 and 0 <= distance <= 5 and bar["slope"] >= 0 and c[i] > c[i-4]:
            label = "1B"
        elif stage == 2:
            if age <= 4 and entry and c[i] > entry:
                label = "2A"
            elif age >= 26 or distance >= 25:
                label = "2C"
            else:
                label = "2B"
        if replay is not None:
            replay[bar["week"]] = [round(c[i], 5), stage, age, label, int(bar["breakout"])]
        if not label:
            latest = None
            continue
        if label == "2A" and age == 1 and outcomes is not None and i+4 < len(c) and dates[i+4] <= cutoff and (dates[i+4]-dates[i]).days == 28:
            outcomes.append(100 * (c[i+4]/c[i]-1))
        level = resistance if stage == 1 else entry
        latest = dict(label=label, week=bar["week"], age=age, level=level,
                      gap=round(100*(c[i]/level-1), 2) if level else None,
                      distance=round(distance, 2), rvol=bar["rvol"])
    return latest


# Numerator, optional denominator, stress rule, weight.
FACTORS = {
    "VIX": ("^VIX", None, "above", 20),
    "DXY": ("DX-Y.NYB", None, "above", 10),
    "US10Y": ("^TNX", None, "above", 10),
    "Gold": ("GC=F", None, "above", 5),
    "BTC": ("BTC-USD", None, "below", 10),
    "WTI": ("CL=F", None, "above", 5),
    "HYG/IEF": ("HYG", "IEF", "below", 20),
    "Copper/Gold": ("HG=F", "GC=F", "below", 10),
    "10Y−13W": ("^TNX", "^IRX", "inverted", 10)
}


def risk_snapshot(download, cutoff):
    symbols = sorted({s for a, b, _, _ in FACTORS.values() for s in (a, b) if s} | {"^GSPC"})
    frames = download(symbols)
    missing = [s for s in symbols if s not in frames]
    if missing:
        frames.update(download(missing))
    prices = {}
    for key, frame in frames.items():
        series = frame.loc[frame.index.weekday < 5, "Close"].resample("W-FRI").last().dropna()
        prices[key] = {day.date(): float(v) for day, v in series.items() if day.date() <= cutoff and v > 0}
    return risk_history(prices, cutoff)


def risk_history(prices, cutoff):
    history, groups = [], [[], [], []]
    sp = prices.get("^GSPC", {})
    for offset in range(103, -1, -1):
        day = cutoff - timedelta(weeks=offset)
        factors, points, available = [], 0, 0
        for key, (a, b, rule, weight) in FACTORS.items():
            values = []
            for i in range(1 if rule == "inverted" else 13):
                date = day - timedelta(weeks=i)
                x, y = prices.get(a, {}).get(date), prices.get(b, {}).get(date) if b else 1
                if not x or not y:
                    break
                values.append(x-y if rule == "inverted" else x/y)
            ref = 0 if rule == "inverted" else mean(values) if len(values) == 13 else None
            hit = None
            if values and ref is not None:
                hit = values[0] > ref if rule == "above" else values[0] < ref
                available += weight
                points += weight if hit else 0
            factors.append(dict(name=key, rule=rule, weight=weight, hit=hit,
                                value=values[0] if values else None, ref=ref))
        score = round(100*points/available) if available >= 80 else None
        history.append(dict(week=day.isoformat(), score=score, coverage=available))
        future = day + timedelta(weeks=4)
        if score is not None and future <= cutoff and sp.get(day) and sp.get(future):
            groups[0 if score < 35 else 1 if score < 65 else 2].append(100*(sp[future]/sp[day]-1))
    return dict(history=history, factors=factors, forward=[stats(g) for g in groups])
