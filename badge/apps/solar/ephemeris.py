"""Where the planets are around the Sun, and how full the Moon is.

Pure arithmetic with no badge globals, so it runs (and is tested) on the host
as well as on the badge.

The planets come from the Keplerian elements in JPL's "Approximate Positions
of the Planets" (E M Standish, table 1, valid 1800-2050). Only the angle seen
from above the ecliptic is drawn, so inclination and the node are left out:
that costs at most a fraction of a degree, for Mercury.

Dates are carried as days since J2000 (2000-01-01 12:00 UTC) rather than
Julian dates: MicroPython's floats are single precision, and a Julian date
needs about 9 significant figures where days since J2000 need 5 or 6.
"""

import math

# name, initial, a (au), e, mean longitude L, longitude of perihelion w,
# then the rates of e, L and w per Julian century. Degrees throughout.
PLANETS = (
    ("Mercury", "Me", 0.38709927, 0.20563593, 252.25032350, 77.45779628,
     0.00001906, 149472.67411175, 0.16047689),
    ("Venus", "V", 0.72333566, 0.00677672, 181.97909950, 131.60246718,
     -0.00004107, 58517.81538729, 0.00268329),
    ("Earth", "E", 1.00000261, 0.01671123, 100.46457166, 102.93768193,
     -0.00004392, 35999.37244981, 0.32327364),
    ("Mars", "Ma", 1.52371034, 0.09339410, -4.55343205, -23.94362959,
     0.00007882, 19140.30268499, 0.44441088),
    ("Jupiter", "J", 5.20288700, 0.04838624, 34.39644051, 14.72847983,
     -0.00013253, 3034.74612775, 0.21252668),
    ("Saturn", "S", 9.53667594, 0.05386179, 49.95424423, 92.59887831,
     -0.00050991, 1222.49362201, -0.41897216),
    ("Uranus", "U", 19.18916464, 0.04725744, 313.23810451, 170.95427630,
     -0.00004397, 428.48202785, 0.40805281),
    ("Neptune", "N", 30.06992276, 0.00859048, -55.12002969, 44.96476227,
     0.00005105, 218.45945325, -0.32241464),
)

# A new moon to count from, as days since J2000 (2000-01-06 18:14 UTC), and
# the mean length of a lunar month in days.
NEW_MOON = 5.2597
SYNODIC_MONTH = 29.530588
PRINCIPAL_DAYS = 1.0

PHASES = (
    "New Moon", "Waxing Crescent", "First Quarter", "Waxing Gibbous",
    "Full Moon", "Waning Gibbous", "Last Quarter", "Waning Crescent",
)


def _days_from_civil(year, month, day):
    """Whole days from 1970-01-01 to the date, by integer arithmetic."""
    year -= month <= 2
    era = (year if year >= 0 else year - 399) // 400
    yoe = year - era * 400
    doy = (153 * (month + (-3 if month > 2 else 9)) + 2) // 5 + day - 1
    doe = yoe * 365 + yoe // 4 - yoe // 100 + doy
    return era * 146097 + doe - 719468


# 2000-01-01 is day 10957 after 1970-01-01, and J2000 is noon on it.
_J2000_DAY = 10957


def days_since_j2000(year, month, day, hour=0, minute=0, second=0):
    """Days since J2000 for a UTC date and time.

    Taking the calendar fields, not a timestamp, keeps it clear of whichever
    epoch the port's time.time() counts from.
    """
    whole = _days_from_civil(year, month, day) - _J2000_DAY
    return whole - 0.5 + (hour * 3600 + minute * 60 + second) / 86400


def heliocentric_longitude(planet, d):
    """The planet's heliocentric ecliptic longitude, in degrees 0-360."""
    _, _, _, e0, l0, w0, e_rate, l_rate, w_rate = planet
    t = d / 36525
    e = e0 + e_rate * t
    w = w0 + w_rate * t
    # mean anomaly, reduced before it becomes radians so the big rates
    # don't cost precision
    m = math.radians((l0 + l_rate * t - w) % 360)

    # Kepler's equation, M = E - e sin E, by Newton's method
    big_e = m + e * math.sin(m)
    for _ in range(6):
        big_e -= (big_e - e * math.sin(big_e) - m) / (1 - e * math.cos(big_e))

    true_anomaly = 2 * math.atan2(math.sqrt(1 + e) * math.sin(big_e / 2),
                                  math.sqrt(1 - e) * math.cos(big_e / 2))
    return (math.degrees(true_anomaly) + w) % 360


def positions(d):
    """(name, initial, longitude) for every planet, Mercury outwards."""
    return [(p[0], p[1], heliocentric_longitude(p, d)) for p in PLANETS]


def moon_phase(d):
    """(age in days, lit fraction 0-1, phase name) from the mean lunar month.

    The real Moon runs up to about half a day either side of the mean one,
    which is plenty for an icon and its name.
    """
    age = (d - NEW_MOON) % SYNODIC_MONTH
    angle = 2 * math.pi * age / SYNODIC_MONTH
    lit = (1 - math.cos(angle)) / 2
    # the four principal phases are moments, so they're named only within a
    # day of one; the days between take the in-between names
    quarter = SYNODIC_MONTH / 4
    nearest = int(age / quarter + 0.5)
    if abs(age - nearest * quarter) <= PRINCIPAL_DAYS:
        name = PHASES[(nearest * 2) % 8]
    else:
        name = PHASES[int(age / quarter) * 2 + 1]
    return age, lit, name
