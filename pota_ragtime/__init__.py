"""POTA: log and activate a POTA park from Ragtime.

Framework built on the Hello example (plugins/python/examples/hello/).
Ragtime tells us where we are; this plugin decodes the locator and lists
the nearest POTA parks from the fancy CSV (all_parks_ext.csv), which is
the default data source and is refreshed when it is stale (>40 days) or
when the operator asks for an update.
"""

import os
import threading

from ragtime_plugin import Plugin, menu_item, ui

from . import qso_log
from .location import current_locator
from .parks import (
    CSV_URL,
    STALE_DAYS,
    csv_age_days,
    default_csv_path,
    download_csv,
    find_local_parks,
    load_parks,
)

APP = 0xF001
NAME = "POTA"
VERSION = "0.5.0"
TAB = "pota"

_COLUMNS = [ui.column("Park"), ui.column("Grid"), ui.column("km", "right"), ui.column("Ref"), ui.column("Activations")]

_QSO_COLUMNS = [
    ui.column("Call"),
    ui.column("UTC"),
    ui.column("Freq (MHz)"),
    ui.column("RST sent"),
    ui.column("RST rcvd"),
    ui.column("Park"),
]


def _nearest(plugin, count=5):
    """The nearest parks to the current locator, or [] on any problem."""
    locator = current_locator(plugin)
    if not locator:
        return []
    try:
        return find_local_parks(locator, count=count, path=plugin.csv_path)
    except (ValueError, OSError):
        return []


def _refresh_default(plugin, nearest):
    """The default park ID: the nearest park, unless the operator set one.

    `nearest` is the list from `_nearest` (or a shorter one); the current
    park ID only changes when it was not typed in by hand.
    """
    if plugin.park_id_manual:
        return
    plugin.park_id = nearest[0]["reference"] if nearest else ""


def _park_by_reference(plugin, reference):
    """The park with this reference, or None when it cannot be found."""
    reference = (reference or "").strip()
    if not reference:
        return None
    try:
        parks = load_parks(plugin.csv_path)
    except OSError:
        return None
    for p in parks:
        if p["reference"] == reference:
            return p
    return None


def _park_text(plugin):
    """The local-park line for the tab: the current park, honestly."""
    park = _park_by_reference(plugin, plugin.park_id)
    if park:
        return "%s (%s)" % (park["name"] or "(unnamed park)", park["reference"])
    if plugin.park_id:
        return "Park %s" % plugin.park_id
    locator = current_locator(plugin)
    if not locator:
        return "No locator set"
    try:
        nearest = find_local_parks(locator, count=1, path=plugin.csv_path)
    except ValueError as e:
        return "Unusable locator: %s" % e
    except OSError as e:
        return "CSV unavailable: %s" % e
    if not nearest:
        return "(no park found)"
    p = nearest[0]
    return "%s (%s)" % (p["name"] or "(unnamed park)", p["reference"] or "?")


def _status(plugin):
    """The status line: callsign, locator, park ID (default or manual),
    then the POTA activation status."""
    parts = [plugin.call or "?", current_locator(plugin) or "(no locator)"]
    if plugin.park_id:
        parts.append("Park %s" % plugin.park_id)
    parts.append(qso_log.status_text(qso_log.park_count(plugin.qsos, plugin.park_id)))
    return " · ".join(parts)


def _layout(plugin):
    """The tab's current layout: title, toolbar, side, bottom, status."""
    call = plugin.call or "?"
    locator = current_locator(plugin)
    nearest = _nearest(plugin, count=5)
    _refresh_default(plugin, nearest)
    rows = [
        ui.cells(
            p["reference"] or "park-%d" % i,
            p["name"] or "(unnamed park)",
            p["grid"] or "?",
            "%.1f" % p["km"],
            p["reference"] or "?",
            qso_log.progress_text(qso_log.park_count(plugin.qsos, p["reference"])),
        )
        for i, p in enumerate(nearest)
    ]
    park = _park_by_reference(plugin, plugin.park_id)
    if park:
        value = "%s · %s" % (plugin.park_id, park["name"] or "(unnamed park)")
    else:
        value = plugin.park_id
    bottom = [
        ui.label("Park"),
        ui.entry("park-id", value=value, placeholder="e.g. US-0581", max=120),
    ]
    if plugin.csv_detail:
        bottom.append(ui.label(plugin.csv_detail))
    qso_rows = [
        ui.cells(
            "%s@%s" % (entry["call"], entry["qso_date"]),
            entry["call"],
            qso_log.utc_label(entry),
            entry["freq"],
            entry["rst_sent"],
            entry["rst_rcvd"],
            entry["park_id"] or "?",
        )
        for entry in plugin.qsos
    ]
    return {
        "title": "POTA",
        "toolbar": [
            ui.button("refresh", "Refresh"),
            ui.button("update-csv", "Update CSV"),
            ui.button("export-adif", "Export ADIF"),
            ui.stretch(),
            ui.label("Callsign"),
            ui.label(call),
            ui.space(),
            ui.label("Locator"),
            ui.label(locator or "(none)"),
            ui.space(),
            ui.label("Local park"),
            ui.label(_park_text(plugin)),
        ],
        "side": [
            ui.label("Nearest parks"),
            ui.table("nearest", _COLUMNS, rows),
            ui.label("QSO log"),
            ui.table("qso-log", _QSO_COLUMNS, qso_rows),
        ],
        "bottom": bottom,
        "status": _status(plugin),
    }


def _open_pota(plugin):
    if not plugin.has_tabs:
        plugin.log("This Ragtime shows no plugin tabs: nothing to show.")
        return
    plugin.open_tab(TAB, focus=True, **_layout(plugin))


def _state_values(call, state):
    """(freq, rst_sent, rst_rcvd) from a `state.get` result for `call`.

    Freq comes from the dial (MHz), RST sent from the gear's path SNR
    (only when that path SNR was set by `call`'s own reports) and RST
    rcvd from `call`'s SNR; anything unknown is "".
    """
    state = state if isinstance(state, dict) else {}
    rig = state.get("rig") or {}
    freq = qso_log.format_freq_mhz(rig.get("dial_hz"))
    gear = state.get("gear") or {}
    call = (call or "").strip().upper()
    snr_from = (gear.get("snr_from") or "").strip().upper()
    if snr_from == call:
        rst_sent = qso_log.format_rst_db(gear.get("path_snr_db"))
    else:
        # The gear's path SNR is the weakest path across all live-heard
        # stations, so it must not be shown as this contact's RST sent
        # unless it was set by this station's own reports.
        rst_sent = ""
    rst_rcvd = ""
    for st in state.get("stations") or []:
        st = st if isinstance(st, dict) else {}
        if (st.get("call") or "").strip().upper() == call:
            rst_rcvd = qso_log.format_rst_db(st.get("snr_db"))
            break
    return freq, rst_sent, rst_rcvd


def _finish_log_qso(plugin, call, freq, rst_sent, rst_rcvd):
    """Add the entry (with its columns) and refresh the tab."""
    entry, error = qso_log.add_entry(
        plugin, call, freq=freq, rst_sent=rst_sent, rst_rcvd=rst_rcvd
    )
    if error == "no-call":
        plugin.note("Log QSO: no callsign to log", tab="broadcast")
    elif error == "duplicate":
        plugin.note(
            "Log QSO: %s already logged today (UTC) at %s" % (call, plugin.park_id or "(no park)"),
            tab="broadcast",
        )
    else:
        plugin.note(
            "Logged QSO with %s (%s)" % (entry["call"], entry["park_id"] or "(no park)"),
            tab="broadcast",
        )
    if TAB in plugin.open_tabs:
        plugin.update_tab(TAB, **_layout(plugin))


def _log_qso(plugin, call):
    """Log a QSO for the clicked callsign, then refresh the tab.

    The frequency and the RST columns are read from the station with
    `state.get` (the dial, the gear's path SNR and the heard station's
    SNR). If the station cannot be read, the entry is logged with those
    columns empty rather than filled with invented values.
    """
    call = (call or "").strip().upper()
    if call and plugin.call and call == plugin.call.strip().upper():
        plugin.note("Log QSO: can't log your own callsign", tab="broadcast")
        return

    def _unavailable(err):
        # e.g. -32005 when the operator hasn't ticked "May read the
        # station": log the contact with those columns empty.
        plugin.log("Log QSO: station state unavailable: %s" % err)
        _finish_log_qso(plugin, call, "", "", "")

    try:
        plugin.get_state(
            ["rig", "gear", "stations"],
            on_result=lambda result: _finish_log_qso(
                plugin, call, *_state_values(call, result)
            ),
            on_error=_unavailable,
        )
    except Exception as e:
        # A request can be refused before it is even sent (e.g. hello
        # not answered yet); log the contact with the columns empty.
        plugin.log("Log QSO: station state unavailable: %s" % e)
        _finish_log_qso(plugin, call, "", "", "")


def _export_adif(plugin):
    """Export the current log to one ADIF file per park, then clear it
    for a new park.

    The files are written first, so a failed write never loses the log;
    only a successful export clears it.
    """
    try:
        paths, error = qso_log.export_adif(plugin)
    except OSError as e:
        plugin.note("Export ADIF failed: %s" % e, tab="broadcast")
        if TAB in plugin.open_tabs:
            plugin.update_tab(TAB, **_layout(plugin))
        return
    if error == "empty":
        plugin.note("Export ADIF: nothing to export", tab="broadcast")
    else:
        n = len(plugin.qsos)
        names = ", ".join(os.path.basename(p) for p in paths)
        plugin.note(
            "Exported %d contact%s to %s"
            % (n, "" if n == 1 else "s", names),
            tab="broadcast",
        )
        plugin.qsos = []
    if TAB in plugin.open_tabs:
        plugin.update_tab(TAB, **_layout(plugin))


def make_plugin(**kwargs):
    plugin = Plugin(app=APP, name=NAME, version=VERSION, max_data=32, **kwargs)
    plugin.park_id = ""
    plugin.park_id_manual = False
    plugin.qsos = []
    plugin.csv_path = default_csv_path(plugin.plugin_dir)
    plugin.csv_url = CSV_URL
    plugin.csv_status = "unknown"
    plugin.csv_detail = ""

    def _csv_done(status, detail):
        plugin.csv_status = status
        if status == "updated":
            plugin.csv_detail = "CSV updated"
        elif status == "failed":
            plugin.csv_detail = "CSV stale - download failed"
        else:
            plugin.csv_detail = "CSV fresh"
        plugin.log("CSV:", status, detail)
        _refresh_default(plugin, _nearest(plugin, count=1))
        if TAB in plugin.open_tabs:
            plugin.update_tab(TAB, **_layout(plugin))

    def _csv_freshness(force=False):
        """Refresh the CSV when it is stale (or `force`); the download runs
        in the background and the tab is re-laid out when it finishes."""
        age = csv_age_days(plugin.csv_path)
        if not force and age is not None and age <= STALE_DAYS:
            plugin.csv_status = "fresh"
            plugin.csv_detail = "CSV fresh (%.0f days)" % age
            return
        plugin.csv_status = "updating"
        plugin.csv_detail = "CSV updating…"
        plugin.log("Updating POTA CSV from", plugin.csv_url)

        def work():
            try:
                status, detail = download_csv(plugin.csv_path, url=plugin.csv_url, timeout=60)
            except Exception as e:
                status, detail = "failed", str(e)
            plugin.call_soon(_csv_done, status, detail)

        threading.Thread(target=work, daemon=True).start()

    @plugin.on_ready
    def ready():
        # The "Show POTA" item is deliberately absent: Ragtime adds an
        # automatic "Show <name>" item to every plugin's submenu, and it
        # raises "window.raise". The handler below opens the tab.
        plugin.set_menu([
            menu_item("where-am-i", "Where am I?"),
            menu_item("local-park", "Local park"),
            menu_item("log-qso", "Log QSO"),
        ])
        _csv_freshness()
        _refresh_default(plugin, _nearest(plugin, count=1))
        # Open the tab with Ragtime
        _open_pota(plugin)

    @plugin.on_window_raise
    def show():
        _open_pota(plugin)

    @plugin.on_menu
    def picked(item, call, source):
        if item == "where-am-i":
            plugin.note(
                "%s · %s · %s" % (
                    plugin.call or "?",
                    current_locator(plugin) or "(no locator)",
                    _park_text(plugin),
                ),
                tab="broadcast",
            )
        elif item == "local-park":
            plugin.note(plugin.park_id or "(no park)", tab="broadcast")
        elif item == "log-qso":
            _log_qso(plugin, call)

    @plugin.on_control
    def control(tab, control_id, value, what):
        if tab != TAB:
            return
        if control_id == "refresh":
            _csv_freshness()
            plugin.update_tab(TAB, **_layout(plugin))
        elif control_id == "update-csv":
            if plugin.csv_status == "updating":
                return
            _csv_freshness(force=True)
            plugin.update_tab(TAB, **_layout(plugin))
        elif control_id == "export-adif":
            _export_adif(plugin)
        elif control_id == "park-id":
            # The box may show "<id> · <park name>"; keep the ID part.
            raw = (value or "").strip() if isinstance(value, str) else ""
            plugin.park_id = raw.split(" · ", 1)[0].strip()
            plugin.park_id_manual = True
            # Re-lay the tab (the entry keeps its shape, so it stays in
            # place) and refresh the status line, the local-park line
            # and the entry's value together.
            plugin.update_tab(TAB, **_layout(plugin))
        elif control_id == "nearest" and what in ("pick", "open"):
            # A click on a park row (single click, or double click)
            # makes it the current park.
            for p in _nearest(plugin, count=5):
                if p["reference"] and p["reference"] == value:
                    plugin.park_id = p["reference"]
                    plugin.park_id_manual = True
                    plugin.update_tab(TAB, **_layout(plugin))
                    break

    @plugin.on_station
    def station(call, locator):
        # Framework seam: Ragtime tells us when this station moves.
        # The default (nearest) park ID follows the station, unless the
        # operator set one by hand; refresh the tab if it is open.
        _refresh_default(plugin, _nearest(plugin, count=1))
        if TAB in plugin.open_tabs:
            plugin.update_tab(TAB, **_layout(plugin))

    @plugin.on_tab_closed
    def tab_closed(tab):
        # The operator closed the tab; Ragtime has already dropped it.
        pass

    return plugin
