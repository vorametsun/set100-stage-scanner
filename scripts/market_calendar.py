"""Classify a local exchange date. Early closes are trading days."""
import argparse
from datetime import date


# Full-day closures checked 2026-12-23. Update for special announcements
# and new years before coverage expires. Never infer holidays from stale prices.
HOLIDAYS = {
    # https://www.set.or.th/en/about/event-calendar/holiday?year=2026
    # https://www.set.or.th/en/about/event-calendar/holiday?year=2027
    "th": {
        2026: ("01-01 01-02 03-03 04-06 04-13 04-14 04-15 05-01 05-04 06-01 06-03 "
               "07-28 07-29 08-12 10-13 10-16 10-23 12-07 12-10 12-16 12-31").split(),
        2027: ("01-01 02-22 04-06 04-13 04-14 04-15 05-03 05-04 05-20 06-03 "
               "07-19 07-28 08-12 10-13 10-25 12-06 12-10 12-31").split(),
    },
    # https://www.nyse.com/trade/hours-calendars
    "us": {
        2026: "01-01 01-19 02-16 04-03 05-25 06-19 07-03 09-07 11-26 12-25".split(),
        2027: "01-01 01-18 02-15 03-26 05-31 06-18 07-05 09-06 11-25 12-24".split(),
        2028: "01-17 02-21 04-14 05-29 06-19 07-04 09-04 11-23 12-25".split(),
    },
}


def is_open(market: str, day: date) -> bool:
    holidays = HOLIDAYS.get(market, {}).get(day.year)
    if not holidays:
        raise ValueError(f"Missing {market} calendar for {day.year}. Update scripts/market_calendar.py")
    return day.weekday() < 5 and day.isoformat()[5:] not in holidays


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("market", choices=HOLIDAYS)
    parser.add_argument("session", metavar="YYYY-MM-DD")
    args = parser.parse_args()
    try:
        session = date.fromisoformat(args.session)
        if session.isoformat() != args.session:
            raise ValueError("Expected YYYY-MM-DD")
        print("open" if is_open(args.market, session) else "closed")
    except ValueError as exc:
        parser.error(str(exc))
