"""
Dates as plain numbers.

Every date inside the agent is "days since project start" (a float), so the
simulation can work on numpy arrays. These helpers convert back and forth and
look up the calendar month of many day numbers at once.
"""

import datetime as dt

import numpy as np

_RANGE = 2000  # supports dates within ~5.5 years either side of project start


class Timeline:
    def __init__(self, project_start):
        self.start = dt.date.fromisoformat(project_start)
        days = np.arange(-_RANGE, _RANGE + 1)
        self._months = np.array([(self.start + dt.timedelta(days=int(x))).month for x in days])

    def day(self, date_str):
        return float((dt.date.fromisoformat(date_str) - self.start).days)

    def date(self, day):
        return (self.start + dt.timedelta(days=int(np.floor(day)))).isoformat()

    def months(self, days):
        """Calendar month (1-12) of each day number in an array."""
        idx = np.clip(np.floor(days).astype(int) + _RANGE, 0, 2 * _RANGE)
        return self._months[idx]

    def month(self, day):
        return int(self.months(np.array([day]))[0])


def season_of_month(month):
    """Two seasons are enough to see a year-end effect; extend if history allows."""
    return "Jan-Mar" if month in (1, 2, 3) else "rest of year"
