# Solar

The Sun and the eight planets where they are right now, with the date, the time and tonight's Moon.

![Solar on the badge: the date, time and a waxing gibbous Moon on the left, the Sun and eight planets on their rings on the right](screenshot.png)

Each planet sits at its real angle around the Sun, worked out on the badge from its orbit, and the positions are refreshed every hour. The rings are evenly spaced so all eight fit on the screen, which means the angles are true but the distances are not. Straight to the right of the Sun (0°) is the direction of the March equinox, and the planets travel anticlockwise, as seen from above the Earth's North Pole.

The left side shows the day, the date, the local time and the Moon's phase, with the hour the positions were last worked out at the bottom.

## Controls

| Button | Action |
| --- | --- |
| Select | Work the positions out again now |

## Requirements

- `REGION` and `TIMEZONE` in `secrets.py`, the same settings the Clock app uses, for the local date and time.
- The badge clock must be set. It normally is, by the System app or the battery-backed clock. If it has never been set, Solar connects to Wi-Fi once (`WIFI_SSID` and `WIFI_PASSWORD` in `secrets.py`) to set it over NTP. Otherwise it needs no network.

## Accuracy

Positions come from JPL's approximate Keplerian elements (valid 1800–2050) and are within about a degree of JPL Horizons. The Moon's phase uses the mean lunar month, so its name can be up to about half a day early or late.
