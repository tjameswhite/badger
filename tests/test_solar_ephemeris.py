"""Host-side checks of the Solar app's planet and Moon arithmetic.

Reference longitudes and Moon illumination are from JPL Horizons
(heliocentric ecliptic longitude, quantity 18; illuminated fraction,
quantity 10), at 00:00 UTC on each date.
"""

from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "badge/apps/solar"))

import ephemeris  # noqa: E402

# date: longitudes Mercury to Neptune
HORIZONS = {
    (2000, 6, 1): (176.1074, 63.9942, 250.8134, 85.1516,
                   50.0335, 51.2148, 318.0638, 304.8303),
    (2026, 12, 22): (250.8757, 125.2259, 89.7604, 124.0024,
                     137.6352, 13.6107, 63.5903, 3.1438),
    (2045, 3, 15): (157.2263, 351.8478, 174.1809, 13.0433,
                    321.7138, 245.5546, 144.5892, 43.5961),
}

# date: percent of the Moon lit
MOON = {
    (2000, 6, 1): 3.49674,
    (2024, 4, 8): 0.88373,     # the day of the North American eclipse
    (2026, 12, 22): 93.51589,
    (2026, 12, 29): 68.98323,
    (2045, 3, 15): 12.55266,
}


def gap(a, b):
    return abs((a - b + 180) % 360 - 180)


class EphemerisTests(unittest.TestCase):
    def test_days_since_j2000(self):
        self.assertEqual(ephemeris.days_since_j2000(2000, 1, 1, 12), 0)
        self.assertEqual(ephemeris.days_since_j2000(2000, 1, 2, 12), 1)
        self.assertEqual(ephemeris.days_since_j2000(1999, 12, 31, 12), -1)
        self.assertEqual(ephemeris.days_since_j2000(2001, 1, 1, 12), 366)

    def test_planets_match_horizons(self):
        for date, expected in HORIZONS.items():
            d = ephemeris.days_since_j2000(*date)
            for (name, _, lon), want in zip(ephemeris.positions(d), expected):
                # the outer planets' simple elements drift more
                allowed = 1.0 if name in ("Mercury", "Venus", "Earth", "Mars") else 2.0
                with self.subTest(date=date, planet=name):
                    self.assertLess(gap(lon, want), allowed, "%s %.3f vs %.3f" % (name, lon, want))

    def test_moon_matches_horizons(self):
        for date, percent in MOON.items():
            _, lit, _ = ephemeris.moon_phase(ephemeris.days_since_j2000(*date))
            with self.subTest(date=date):
                self.assertAlmostEqual(lit * 100, percent, delta=8)

    def test_moon_names(self):
        self.assertEqual(ephemeris.moon_phase(ephemeris.days_since_j2000(2024, 4, 8, 18))[2], "New Moon")
        self.assertEqual(ephemeris.moon_phase(ephemeris.days_since_j2000(2026, 12, 22))[2], "Waxing Gibbous")
        self.assertEqual(ephemeris.moon_phase(ephemeris.days_since_j2000(2026, 12, 29))[2], "Waning Gibbous")
        # the evening before the Dec 24 full moon is still gibbous, the
        # moment itself is full
        self.assertEqual(ephemeris.moon_phase(ephemeris.days_since_j2000(2026, 12, 22, 22))[2], "Waxing Gibbous")
        self.assertEqual(ephemeris.moon_phase(ephemeris.days_since_j2000(2026, 12, 24, 1, 28))[2], "Full Moon")
        # every age gets a name, through the month and across its end
        for tenth in range(0, 296):
            self.assertIn(ephemeris.moon_phase(ephemeris.NEW_MOON + tenth / 10)[2], ephemeris.PHASES)


if __name__ == "__main__":
    unittest.main()
