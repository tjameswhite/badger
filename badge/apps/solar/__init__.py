"""
The Sun and the eight planets where they are today, with the date, the local
time and the Moon's phase beside them.

Positions are worked out on the badge from each planet's orbit (see
ephemeris.py), so there is nothing to fetch: the only thing the app needs is
the right time. Once the badge clock is set it runs offline; if it has never
been set, it connects to Wi-Fi once to set it over NTP.

The rings are evenly spaced, so a planet's angle around the Sun is true but
its distance is not. Angle 0 (to the right) is the March equinox direction,
and the planets go round anticlockwise, as seen from above the North Pole.

Controls:
* Select = Work the positions out again now
"""

APP_DIR = "/system/apps/solar"

import os
import sys

os.chdir(APP_DIR)
sys.path.insert(0, APP_DIR)

import math
import time

import secrets

import ephemeris
from daylightsaving import DaylightSavingPolicy, DaylightSaving

secrets.require("REGION", "TIMEZONE")

badge.mode(HIRES | VSYNC)
screen.antialias = image.X2

WIDTH, HEIGHT = 320, 240

# the left panel holds the date, time and Moon; the system fills the rest
PANEL_W = 92
PANEL_CX = PANEL_W // 2
SUN_X, SUN_Y = 208, 120
RING_FIRST, RING_LAST = 16, 104
RING_STEP = (RING_LAST - RING_FIRST) / 7
LABEL_OUT = 9               # how far past its dot a planet's initial sits

MOON_Y = 146
MOON_R = 17

# a clock reading before this year has never been set
FIRST_GOOD_YEAR = 2025

space = color.rgb(6, 8, 18)
ring = color.rgb(120, 140, 190, 45)
star = color.rgb(200, 210, 255, 90)
divider = color.rgb(120, 140, 190, 50)
text = color.rgb(228, 232, 240)
muted = color.rgb(130, 140, 160)
faint = color.rgb(90, 98, 118)
warning = color.rgb(255, 125, 120)
sun_core = color.rgb(255, 214, 90)
sun_glow = color.rgb(255, 170, 40, 60)
moon_dark = color.rgb(40, 44, 58)
moon_lit = color.rgb(236, 232, 214)

# Mercury outwards: colour and radius in pixels
LOOKS = (
    (color.rgb(170, 160, 150), 2.0),
    (color.rgb(240, 205, 140), 3.0),
    (color.rgb(80, 150, 255), 3.2),
    (color.rgb(235, 100, 60), 2.6),
    (color.rgb(225, 175, 125), 5.0),
    (color.rgb(230, 205, 140), 4.2),
    (color.rgb(150, 220, 230), 3.4),
    (color.rgb(90, 120, 240), 3.4),
)
EARTH = 2
SATURN = 5

small_font = font.sins
body_font = font.bacteria
big_font = font.futile

WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday",
            "Saturday", "Sunday")
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep",
          "Oct", "Nov", "Dec")

# "zonename": (hemisphere, week, month, weekday, hour, week out, month out,
# weekday out, hour out, minutes the clocks change by), as in the Clock app
REGIONS = {
    "us": (0, 2, 3, 6, 2, 1, 11, 6, 2, 60),
    "cuba": (0, 2, 3, 6, 0, 1, 11, 6, 1, 60),
    "eu": (0, 0, 3, 6, 1, 0, 10, 6, 1, 60),
    "moldova": (0, 0, 3, 6, 2, 0, 10, 6, 3, 60),
    "lebanon": (0, 0, 3, 6, 0, 0, 10, 6, 0, 60),
    "egypt": (0, 0, 4, 4, 0, 0, 10, 3, 24, 60),
    "chile": (1, 1, 9, 5, 24, 1, 4, 5, 24, 60),
    "australia": (1, 1, 10, 6, 2, 1, 4, 6, 3, 60),
    "nz": (1, 0, 9, 6, 2, 1, 4, 6, 3, 60),
}


def make_daylight_saving(region, timezone):
    minutes = timezone * 60
    (hemisphere, week_in, month_in, weekday_in, hour_in,
     week_out, month_out, weekday_out, hour_out, change) = REGIONS[region]
    dst = DaylightSavingPolicy(hemisphere, week_in, month_in, weekday_in,
                               hour_in, minutes + change)
    std = DaylightSavingPolicy(hemisphere, week_out, month_out, weekday_out,
                               hour_out, minutes)
    return DaylightSaving(dst, std)


daylight_saving = make_daylight_saving(secrets.REGION, secrets.TIMEZONE)


def local_time():
    return time.gmtime(daylight_saving.localtime(time.time()))


# --- the static sky, built once ---------------------------------------------

RINGS = [shape.circle(SUN_X, SUN_Y, RING_FIRST + RING_STEP * i).stroke(1)
         for i in range(8)]


def make_stars(count):
    """A fixed scatter of stars over the system's side, from a small LCG so
    it is the same every time without needing random."""
    seed = 2026
    stars = []
    while len(stars) < count:
        seed = (seed * 1103515245 + 12345) & 0x7FFFFFFF
        x = PANEL_W + 4 + seed % (WIDTH - PANEL_W - 8)
        seed = (seed * 1103515245 + 12345) & 0x7FFFFFFF
        y = 4 + seed % (HEIGHT - 8)
        stars.append(shape.circle(x, y, 0.7))
    return stars


STARS = make_stars(45)


# --- what's worked out each hour --------------------------------------------

planets = []                # (initial, x, y, label x, label y) Mercury outwards
moon = None                 # (age, lit fraction, name)
moon_shape = None           # the lit part of the Moon, or None when new
worked_hour = None          # the UTC hour the positions belong to
worked_local = None         # and that hour on the local clock, for the panel


def lit_moon(age):
    """The lit part of the Moon as a polygon, as seen from the north.

    One side is the limb, a half circle; the other is the terminator, a half
    ellipse whose width runs from the limb (new) through a straight line
    (quarter) to the far limb (full).
    """
    month = ephemeris.SYNODIC_MONTH
    k = math.cos(2 * math.pi * age / month)
    if k > 0.995:
        return None
    # waxing lights the right-hand side, waning the left
    side = 1 if age < month / 2 else -1
    points = []
    steps = 16
    for i in range(steps + 1):
        a = math.pi * i / steps - math.pi / 2
        points.append(vec2(PANEL_CX + side * MOON_R * math.cos(a),
                           MOON_Y + MOON_R * math.sin(a)))
    for i in range(steps + 1):
        a = math.pi / 2 - math.pi * i / steps
        points.append(vec2(PANEL_CX + side * k * MOON_R * math.cos(a),
                           MOON_Y + MOON_R * math.sin(a)))
    return shape.custom(points)


def work_out():
    global planets, moon, moon_shape, worked_hour, worked_local
    now = time.time()
    utc = time.gmtime(now)
    d = ephemeris.days_since_j2000(utc[0], utc[1], utc[2], utc[3], utc[4], utc[5])

    planets = []
    for i, (_, initial, lon) in enumerate(ephemeris.positions(d)):
        r = RING_FIRST + RING_STEP * i
        a = math.radians(lon)
        x = SUN_X + r * math.cos(a)
        y = SUN_Y - r * math.sin(a)
        lx = SUN_X + (r + LABEL_OUT) * math.cos(a)
        ly = SUN_Y - (r + LABEL_OUT) * math.sin(a)
        planets.append((initial, x, y, lx, ly))

    moon = ephemeris.moon_phase(d)
    moon_shape = lit_moon(moon[0])
    worked_hour = now // 3600
    worked_local = local_time()


# --- drawing ------------------------------------------------------------------

def centred(words, cx, y):
    width, _ = screen.measure_text(words)
    screen.text(words, cx - width / 2, y)


def draw_sky():
    screen.pen = space
    screen.clear()
    screen.pen = star
    for s in STARS:
        screen.shape(s)
    screen.pen = divider
    screen.rectangle(PANEL_W + 2, 10, 1, HEIGHT - 20)


def draw_system():
    screen.pen = ring
    for r in RINGS:
        screen.shape(r)

    screen.pen = sun_glow
    screen.shape(shape.circle(SUN_X, SUN_Y, 10))
    screen.pen = sun_core
    screen.shape(shape.circle(SUN_X, SUN_Y, 6))

    screen.font = small_font
    for i, (initial, x, y, lx, ly) in enumerate(planets):
        tone, size = LOOKS[i]
        if i == EARTH:
            screen.pen = color.rgb(80, 150, 255, 70)
            screen.shape(shape.circle(x, y, size + 2.5))
        screen.pen = tone
        screen.shape(shape.circle(x, y, size))
        if i == SATURN:
            screen.shape(shape.line(x - size - 3, y + 1.5, x + size + 3, y - 1.5, 1))

        width, height = screen.measure_text(initial)
        tx = min(max(lx - width / 2, PANEL_W + 6), WIDTH - width - 1)
        ty = min(max(ly - height / 2, 1), HEIGHT - height - 1)
        screen.pen = muted
        screen.text(initial, tx, ty)


def draw_panel():
    now = local_time()
    year, month, day, hour, minute, _, weekday = now[:7]

    screen.pen = muted
    screen.font = small_font
    centred(WEEKDAYS[weekday].upper(), PANEL_CX, 12)

    screen.pen = text
    screen.font = big_font
    centred("%s %d" % (MONTHS[month - 1], day), PANEL_CX, 28)

    screen.pen = muted
    screen.font = small_font
    centred(str(year), PANEL_CX, 52)

    screen.pen = text
    screen.font = big_font
    centred("%02d:%02d" % (hour, minute), PANEL_CX, 80)

    screen.pen = moon_dark
    screen.shape(shape.circle(PANEL_CX, MOON_Y, MOON_R))
    if moon_shape:
        screen.pen = moon_lit
        screen.shape(moon_shape)

    # the phase name in two lines when it has two words; the small font
    # keeps the longest word ("Crescent") clear of the panel's edges
    screen.pen = text
    screen.font = small_font
    for n, word in enumerate(moon[2].split(" ")):
        centred(word, PANEL_CX, MOON_Y + MOON_R + 10 + n * 13)

    screen.pen = faint
    screen.font = small_font
    centred("upd %02d:00" % worked_local[3], PANEL_CX, HEIGHT - 16)


def draw_message(heading, saying, tone=muted):
    screen.pen = space
    screen.clear()
    screen.pen = text
    screen.font = big_font
    centred(heading, WIDTH / 2, 82)
    screen.pen = tone
    screen.font = body_font
    screen.text(saying, rect(26, 116, WIDTH - 52, 100), align=image.CENTER)


# --- setting the clock, only when it has never been set ---------------------

def clock_is_set():
    return time.gmtime()[0] >= FIRST_GOOD_YEAR


syncing = False             # True once Wi-Fi has been asked to connect
sync_fault = None
next_sync = 0               # ticks before which a failed NTP ask isn't repeated
SYNC_RETRY = 15_000


def set_clock():
    """Connect and set the clock over NTP, a step per frame so each step's
    page is up while it runs."""
    global syncing, sync_fault, next_sync
    import missing_details

    missing = missing_details.missing("WIFI_SSID")
    if missing:
        missing_details.show(missing, lambda: draw_message("", ""))
        return

    import wifi
    if not syncing:
        wifi.connect(timeout=10, retries=100000)
        syncing = True

    if not wifi.is_connected():
        code, saying = wifi.status()
        wifi.connect()
        if code < 0:
            draw_message("Can't connect", saying + "\n\nStill trying...", warning)
        else:
            draw_message("Setting the clock", "Connecting to Wi-Fi...\n" + saying)
        return

    # a failed ask is held for a while, as each one blocks the frame
    if badge.ticks >= next_sync:
        import ntptime
        try:
            ntptime.settime()
            sync_fault = None
        except OSError as reason:
            sync_fault = str(reason) or "no answer"
            next_sync = badge.ticks + SYNC_RETRY
    if sync_fault:
        draw_message("Setting the clock", "Time server didn't answer\n" + sync_fault, warning)


# --- loop ---------------------------------------------------------------------

def update():
    if not clock_is_set():
        set_clock()
        return

    if badge.pressed(BUTTON_SELECT) or worked_hour != time.time() // 3600:
        work_out()

    draw_sky()
    draw_system()
    draw_panel()


run(update)
