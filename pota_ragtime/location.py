"""Location: what Ragtime tells us about this station.

Ragtime tells us the locator we are in (4- or 6-character Maidenhead);
this module turns it into coordinates.
"""

import re

_LOCATOR_RE = re.compile(r"^[A-Za-z]{2}[0-9]{2}(?:[a-z]{2})?$")


def current_locator(plugin):
    """The locator Ragtime reports for this station ("" if none)."""
    return (plugin.locator or "").strip()


def parse_locator(locator):
    """Validate and normalize a Maidenhead locator (4- or 6-character)."""
    locator = (locator or "").strip().lower()
    if not _LOCATOR_RE.match(locator):
        raise ValueError("not a Maidenhead locator: %r" % (locator,))
    return locator


def decode_locator(locator):
    """Maidenhead locator -> (latitude, longitude) in degrees.

    A 4-character locator gives the centre of its 2-degree x 1-degree
    field; a 6-character locator gives the centre of its 5-minute x
    2.5-minute square.
    """
    loc = parse_locator(locator)
    lon = (ord(loc[0]) - ord("a")) * 20 - 180
    lat = (ord(loc[1]) - ord("a")) * 10 - 90
    lon += int(loc[2]) * 2
    lat += int(loc[3]) * 1
    if len(loc) == 6:
        lon += (ord(loc[4]) - ord("a")) / 12.0
        lat += (ord(loc[5]) - ord("a")) / 24.0
        return lat + 1.0 / 48.0, lon + 1.0 / 24.0
    return lat + 0.5, lon + 1.0
