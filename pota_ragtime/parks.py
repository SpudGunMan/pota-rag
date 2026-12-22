"""Parks: find the local POTA parks for this station.

The data source is the "fancy" POTA CSV (all_parks_ext.csv), either the
bundled copy or a fresh download from https://pota.app/all_parks_ext.csv.
The file is treated as stale once it is more than 40 calendar days old,
and is refreshed in that case (or when the operator asks for an update);
any failure keeps the stale file in place.
"""

import csv
import io
import math
import os
import time
import urllib.request

from .location import decode_locator

CSV_NAME = "all_parks_ext.csv"
CSV_URL = "https://pota.app/all_parks_ext.csv"
STALE_DAYS = 40

_cache = {}  # (path, mtime) -> list of park dicts


def default_csv_path(plugin_dir=None):
    """The bundled CSV's path (next to the plugin's data/ folder)."""
    plugin_dir = plugin_dir or os.environ.get("RAGTIME_PLUGIN_DIR") or os.getcwd()
    return os.path.join(plugin_dir, "data", CSV_NAME)


def csv_age_days(path):
    """The CSV's age in days, or None when it does not exist."""
    try:
        mtime = os.path.getmtime(path)
    except OSError:
        return None
    return (time.time() - mtime) / 86400.0


def _load(path):
    """Parse the CSV into park dicts, skipping unparseable rows."""
    parks = []
    with open(path, newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            try:
                lat = float(row.get("latitude") or "")
                lon = float(row.get("longitude") or "")
            except ValueError:
                continue
            if not (-90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0):
                continue
            parks.append({
                "reference": (row.get("reference") or "").strip(),
                "name": (row.get("name") or "").strip(),
                "grid": (row.get("grid") or "").strip(),
                "location_desc": (row.get("locationDesc") or "").strip(),
                "lat": lat,
                "lon": lon,
            })
    return parks


def load_parks(path):
    """The parsed parks in `path`, cached by (path, mtime)."""
    try:
        mtime = os.path.getmtime(path)
    except OSError:
        return []
    key = (path, mtime)
    parks = _cache.get(key)
    if parks is None:
        parks = _load(path)
        _cache.clear()
        _cache[key] = parks
    return parks


def haversine_km(lat1, lon1, lat2, lon2):
    """Great-circle distance in kilometres."""
    r = 6371.0
    p1 = math.radians(lat1)
    p2 = math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def find_local_parks(locator, count=5, path=None):
    """The `count` nearest parks to `locator`.

    Returns a list of dicts with reference/name/grid/location_desc/lat/lon/km,
    closest first. Raises ValueError for an unusable locator.
    """
    lat, lon = decode_locator(locator)
    parks = [
        {**p, "km": haversine_km(lat, lon, p["lat"], p["lon"])}
        for p in load_parks(path or default_csv_path())
    ]
    parks.sort(key=lambda p: p["km"])
    return parks[:count]


def download_csv(path, url=CSV_URL, timeout=60):
    """Download the fancy CSV to `path`, atomically.

    Returns (status, detail): status is "updated" or "failed". Any failure
    leaves whatever file was at `path` untouched.
    """
    try:
        data = urllib.request.urlopen(url, timeout=timeout).read()
    except Exception as e:
        return "failed", "download failed: %s" % e
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return "failed", "download is not a POTA CSV (not UTF-8)"
    header = text.splitlines()[:1]
    if not header or "latitude" not in header[0].lower() or "longitude" not in header[0].lower():
        return "failed", "download is not a POTA CSV (no latitude/longitude header)"
    try:
        rows = list(csv.DictReader(io.StringIO(text)))
    except Exception as e:
        return "failed", "download is not a POTA CSV (%s)" % e
    parseable = 0
    for row in rows:
        try:
            float(row.get("latitude") or "")
            float(row.get("longitude") or "")
            parseable += 1
        except ValueError:
            pass
    if parseable == 0:
        return "failed", "download is not a POTA CSV (no parseable rows)"
    tmp = path + ".tmp"
    try:
        with open(tmp, "wb") as f:
            f.write(data)
        os.replace(tmp, path)
    except OSError as e:
        return "failed", "could not replace the CSV: %s" % e
    _cache.clear()
    return "updated", "CSV updated (%d bytes)" % len(data)
