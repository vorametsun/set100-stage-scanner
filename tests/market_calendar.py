"""Offline holiday gate checks, including its stdout contract for Actions."""
from datetime import date
from pathlib import Path
import subprocess
import sys

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
from market_calendar import HOLIDAYS, is_open


for market, years in HOLIDAYS.items():
    for year, holidays in years.items():
        assert holidays == sorted(set(holidays))
        for stamp in holidays:
            day = date.fromisoformat(f"{year}-{stamp}")
            assert day.weekday() < 5 and not is_open(market, day), (market, day)

for stamp, th, us in (
    ("2026-12-16", False, True),  # Additional SET holiday
    ("2026-12-22", True, True),
    ("2026-12-24", True, True),   # NYSE early close
    ("2026-12-25", True, False),
    ("2026-12-26", False, False),
    ("2026-12-31", False, True),
    ("2027-01-01", False, False),
    ("2027-03-26", True, False),  # Good Friday
    ("2027-04-14", False, True),
    ("2027-11-26", True, True),   # NYSE early close
    ("2027-12-31", False, True),  # NYSE does not observe New Year 2028 on Friday
):
    day = date.fromisoformat(stamp)
    assert (is_open("th", day), is_open("us", day)) == (th, us), stamp


def run(market, day):
    return subprocess.run([sys.executable, str(SCRIPTS / "market_calendar.py"), market, day],
                          text=True, capture_output=True)


for market, stamp, status in (("us", "2028-07-03", "open"), ("th", "2027-07-19", "closed")):
    result = run(market, stamp)
    assert result.returncode == 0 and result.stdout == status + "\n", result
for market, stamp in (("th", "2099-01-01"), ("us", "2027-02-29"), ("uk", "2027-01-01")):
    result = run(market, stamp)
    assert result.returncode != 0 and not result.stdout, result
print("Market calendar checks passed")
