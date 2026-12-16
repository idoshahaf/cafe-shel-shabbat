"""Israeli day types, changing at local civil midnight."""

DAY_TYPES = ("shabbat", "chag", "erev_shabbat", "erev_chag", "chol")


def _new_year(year):
    """Gregorian ordinal of 1 Tishrei in a Hebrew year."""
    # Mean lunar conjunction in parts (1080 per hour), then the four
    # postponement rules for Rosh Hashanah.
    months = (235 * year - 234) // 19
    day, parts = divmod(31524 + 765433 * months, 25920)
    leap = (7 * year + 1) % 19 < 7
    previous_leap = (7 * (year - 1) + 1) % 19 < 7
    if (parts >= 19440 or
            (day % 7 == 2 and parts >= 9924 and not leap) or
            (day % 7 == 1 and parts >= 16789 and previous_leap)):
        day += 1
    if day % 7 in (0, 3, 5):
        day += 1
    return day - 1373428


# Israel: first and last Pesach, Shavuot, both Rosh Hashanah days,
# first Sukkot and Shemini Atzeret, relative to 1 Tishrei.
CHAG_OFFSETS = (-163, -157, -113, 0, 1, 14, 21)


def day_types(local):
    year, weekday, yday = local[0], local[6], local[7]
    prior = year - 1
    ordinal = prior * 365 + prior // 4 - prior // 100 + prior // 400 + yday
    delta = ordinal - _new_year(year + 3761)
    if delta == 9:  # 10 Tishrei, even on Shabbat
        return []
    days = []
    if weekday == 5:
        days.append("shabbat")
    elif weekday == 4:
        days.append("erev_shabbat")
    if delta in CHAG_OFFSETS:
        days.append("chag")
    elif delta + 1 in CHAG_OFFSETS:
        days.append("erev_chag")

    # Weekday Chol HaMoed also matches Chol on a Friday or festival eve.
    chol_hamoed = -162 <= delta <= -158 or 15 <= delta <= 20
    if not days or (chol_hamoed and weekday != 5):
        days.append("chol")
    return days
