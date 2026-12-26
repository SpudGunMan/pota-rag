"""The POTA QSO log.

One entry per callsign per UTC day, kept in memory for the session (like
the rest of the plugin's state). Entries are shaped for POTA/ADIF export
(see `adif_record` and `adif_text`); `export_adif` writes the current
log to an ADIF file, ready for a new park.

Freq (MHz) and the RST columns are filled from what the station shows
when Ragtime may be read (`state.get`, with `desk`: "read" and the
operator's tick): the dial for freq, the gear's path SNR for RST sent
(only when it was set by the heard station's own reports) and the heard
station's SNR for RST rcvd. Anything that is not known
is left empty rather than filled with an invented value. Dates and
times are UTC always.
"""

import datetime
import os
import time

ACTIVATE_AFTER = 10

ADIF_VERSION = "3.1.4"
PROGRAM_ID = "POTA-Ragtime"

MODE = "PSK"


def _normalize_call(call):
    return (str(call).strip().upper() if call is not None else "")


def _now_epoch(plugin):
    """Wall-clock seconds (UTC). The fake clock in tests exposes `wall()`."""
    clock = getattr(plugin, "_clock", None)
    wall = getattr(clock, "wall", None)
    if callable(wall):
        try:
            return int(wall())
        except Exception:
            pass
    return int(time.time())


def _utc_parts(epoch):
    dt = datetime.datetime.fromtimestamp(int(epoch), datetime.timezone.utc)
    return dt.strftime("%Y%m%d"), dt.strftime("%H%M%S")


def format_freq_mhz(hz):
    """Hz as a MHz string for the log's "Freq (MHz)" column, "" when the
    dial is not read (or the value is not a number)."""
    try:
        value = float(hz)
    except (TypeError, ValueError):
        return ""
    if value <= 0:
        return ""
    return "%.3f" % (value / 1e6)


def format_rst_db(db):
    """SNR in dB as the RST column's string ("+8.0 dB"), "" when the
    value is not a number."""
    try:
        value = float(db)
    except (TypeError, ValueError):
        return ""
    return "%+.1f dB" % value


def add_entry(plugin, call, now=None, freq="", rst_sent="", rst_rcvd=""):
    """Add one QSO entry for `call` (the other party).

    `freq`, `rst_sent` and `rst_rcvd` are the already-formatted column
    values ("" leaves the column empty). Returns (entry, error): on
    success `error` is None and `entry` is the new entry dict (also
    appended to `plugin.qsos`); on a duplicate (the call is already
    logged today, UTC) `entry` is None and error is "duplicate"; on an
    empty call `error` is "no-call".
    """
    call = _normalize_call(call)
    if not call:
        return None, "no-call"
    if now is None:
        now = _now_epoch(plugin)
    qso_date, time_on = _utc_parts(now)
    for entry in plugin.qsos:
        if entry["call"] == call and entry["qso_date"] == qso_date:
            return None, "duplicate"
    entry = {
        "call": call,
        "operator": _normalize_call(plugin.call),
        "park_id": (plugin.park_id or "").strip().upper(),
        "band": "",
        "mode": MODE,
        "freq": (freq or "").strip(),
        "rst_sent": (rst_sent or "").strip(),
        "rst_rcvd": (rst_rcvd or "").strip(),
        "qso_date": qso_date,
        "time_on": time_on,
        "epoch": int(now),
    }
    plugin.qsos.append(entry)
    return entry, None


def status_text(qsos, after=ACTIVATE_AFTER):
    """The activation status line: "Not Activated" until `after` entries,
    then "Activated" with the total contact count."""
    n = len(qsos)
    if n < after:
        return "POTA: Not Activated (%d/%d)" % (n, after)
    return "POTA: Activated · %d contacts" % n


def utc_label(entry):
    """A compact UTC label for the table: "2026-11-28 22:30Z"."""
    dt = datetime.datetime.fromtimestamp(int(entry["epoch"]), datetime.timezone.utc)
    return dt.strftime("%Y-%m-%d %H:%MZ")


# --- ADIF ------------------------------------------------------------------


def _field(name, value):
    v = str(value).strip() if value is not None else ""
    if not v:
        return ""
    return "<%s:%d>%s" % (name.upper(), len(v), v)


def adif_record(entry):
    """One ADIF record for one entry, per POTA/ADIF conventions:
    MY_SIG=POTA, MY_SIG_INFO=<park_id>, OPERATOR=our call, CALL=the other
    party, MODE=PSK (for now), UTC dates/times; empty values omitted."""
    parts = [
        _field("STATION_CALLSIGN", entry.get("operator")),
        _field("OPERATOR", entry.get("operator")),
        _field("CALL", entry.get("call")),
        _field("QSO_DATE", entry.get("qso_date")),
        _field("TIME_ON", entry.get("time_on")),
        _field("BAND", entry.get("band")),
        _field("MODE", entry.get("mode")),
        _field("RST_SENT", entry.get("rst_sent")),
        _field("RST_RCVD", entry.get("rst_rcvd")),
        _field("MY_SIG", "POTA"),
        _field("MY_SIG_INFO", entry.get("park_id")),
        "<EOR>",
    ]
    return "\n".join(p for p in parts if p)


def adif_text(entries):
    """A whole ADIF file (header + one record per entry)."""
    header = "\n".join(
        [
            _field("ADIF_VER", ADIF_VERSION),
            _field("PROGRAMID", PROGRAM_ID),
            "<EOH>",
            "",
        ]
    )
    records = [adif_record(e) for e in entries]
    if not records:
        return header
    return header + "\n".join(records) + "\n"


# --- ADIF export helpers -----------------------------------------------------


def _slugify_filename_part(value):
    """Parkpilot-style filename part: uppercase, [A-Za-z0-9-_] kept, the
    rest becomes "_", with an UNKNOWN fallback when nothing survives."""
    cleaned = (str(value).strip().upper() if value is not None else "")
    if not cleaned:
        return "UNKNOWN"
    out = []
    for char in cleaned:
        if char.isalnum() or char in {"-", "_"}:
            out.append(char)
        else:
            out.append("_")
    return "".join(out).strip("_") or "UNKNOWN"


def export_dir(plugin):
    """Where the ADIF export goes: next to the bundled CSV, like parkpilot
    (an explicit `plugin.export_dir` wins, which is how tests redirect it)."""
    explicit = getattr(plugin, "export_dir", None)
    if explicit:
        return explicit
    return os.path.join(plugin.plugin_dir, "data", "exports")


def export_filename(plugin, now=None):
    """<UTC-date>_<park>_<operator>.adi (parkpilot-style), the export-time
    UTC date."""
    if now is None:
        now = _now_epoch(plugin)
    date, _ = _utc_parts(now)
    park = (plugin.park_id or "").strip()
    operator = (plugin.call or "").strip()
    return "%s_%s_%s.adi" % (
        _slugify_filename_part(date),
        _slugify_filename_part(park),
        _slugify_filename_part(operator),
    )


def export_adif(plugin, now=None):
    """Write the current log to an ADIF file (atomically).

    Returns (path, error): `error` is "empty" when the log has no entries
    (nothing is written); otherwise `error` is None and `path` is the file.
    Raises OSError if the file cannot be written.
    """
    if not plugin.qsos:
        return None, "empty"
    d = export_dir(plugin)
    os.makedirs(d, exist_ok=True)
    path = os.path.join(d, export_filename(plugin, now))
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write(adif_text(plugin.qsos))
    os.replace(tmp, path)
    return path, None
