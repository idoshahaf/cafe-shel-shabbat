"""Compare the firmware's civil dates with Hebcal's Israeli calendar.

hebcal_israel.csv contains the dates marked yomtov in each 10-year response
for YEAR = 2027, 2037 and 2047, in chronological order within each year.
https://www.hebcal.com/hebcal?v=1&cfg=json&maj=on&i=on&year=YEAR&ny=10&leyning=off
"""
import csv
from datetime import date, timedelta
from pathlib import Path
import unittest

from device.days import day_types


DAY = timedelta(days=1)


def between(first, last):
    return (first + DAY * i for i in range(1, (last - first).days))


class IsraeliCalendarTests(unittest.TestCase):
    def test_every_day_through_2056(self):
        chag, kippur, intermediate = set(), set(), set()
        with Path(__file__).with_name("hebcal_israel.csv").open() as source:
            for row in csv.DictReader(source):
                dates = {name: date.fromisoformat(value) for name, value in row.items()}
                kippur.add(dates.pop("yom_kippur"))
                chag.update(dates.values())
                intermediate.update(between(dates["pesach_first"], dates["pesach_last"]))
                intermediate.update(between(dates["sukkot_first"], dates["shemini_atzeret"]))
        self.assertEqual(len(kippur), 30)
        self.assertEqual(len(chag), 210)
        # The first day of Rosh Hashanah is already Chag, never Erev Chag.
        eves = {d - DAY for d in chag} - chag

        # Include both the 30 years from Dec 22, 2026 and all of 2027–2056.
        current = date(2026, 12, 22)
        while current < date(2057, 1, 1):
            expected = set()
            if current not in kippur:
                if current.isoweekday() == 6:
                    expected.add("shabbat")
                if current.isoweekday() == 5:
                    expected.add("erev_shabbat")
                if current in chag:
                    expected.add("chag")
                if current in eves:
                    expected.add("erev_chag")
                if not expected or (current in intermediate and "shabbat" not in expected):
                    expected.add("chol")
            self.assertCountEqual(day_types(current.timetuple()), expected, str(current))
            current += DAY
