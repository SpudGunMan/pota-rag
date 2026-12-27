"""Tests for pota-ragtime: the framework's end against FakeRagtime.

Run from the repo root: python3 -m unittest discover -s tests -v
"""

import os
import shutil
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

try:
    import ragtime_plugin
except ImportError:
    sys.path.insert(
        0, os.path.expanduser("~/Documents/GitHub/ragtime/plugins/python")
    )
    import ragtime_plugin

from ragtime_plugin import FakeRagtime  # noqa: E402
from pota_ragtime import APP, TAB, make_plugin  # noqa: E402
from pota_ragtime.location import decode_locator  # noqa: E402
from pota_ragtime.parks import (  # noqa: E402
    STALE_DAYS,
    csv_age_days,
    download_csv,
    find_local_parks,
)

FIXTURE_CSV = """reference,name,active,entityId,locationDesc,latitude,longitude,grid
"US-TEST1","Nearby Park","1","1","US-OR","45.50","-122.70","CN85pm"
"US-TEST2","Mid Park","1","2","US-OR","45.60","-123.00","CN85pm"
"US-TEST3","Far Park","1","3","US-OR","45.90","-123.50","CN85pm"
"US-BAD1","Bad Latitude","1","4","US-OR","not-a-number","-122.70","CN85pm"
"US-BAD2","Bad Longitude","1","5","US-OR","45.50","-999","CN85pm"
"""

FIXTURE_NEW_CSV = """reference,name,active,entityId,locationDesc,latitude,longitude,grid
"US-NEW1","Freshly Downloaded Park","1","6","US-WA","45.52","-122.71","CN85pm"
"""


def write_fixture(path, text=FIXTURE_CSV, age_days=None):
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    if age_days is not None:
        old = time.time() - age_days * 86400.0
        os.utime(path, (old, old))


def read_text(path):
    with open(path, "r", encoding="utf-8") as f:
        return f.read()


def tmp_fixture(text=FIXTURE_CSV, age_days=None):
    tmp = tempfile.mkdtemp()
    path = os.path.join(tmp, "all_parks_ext.csv")
    write_fixture(path, text, age_days)
    return tmp, path


def started(tcase, **kwargs):
    """A plugin wired to a tiny fixture CSV, plus a fake end of the wire.

    `kwargs` go to FakeRagtime; `csv_url` (if given) is where the plugin
    would download the CSV from, `age_days` sets the fixture's age, and
    `tabs=False` makes the fake's hello answer say no tabs (as Ragtime
    without tabs would).
    """
    csv_url = kwargs.pop("csv_url", None)
    age_days = kwargs.pop("age_days", None)
    tabs = kwargs.pop("tabs", True)
    tmp, fixture = tmp_fixture(age_days=age_days)
    tcase.addCleanup(shutil.rmtree, tmp, True)
    plugin = make_plugin()
    plugin.csv_path = fixture
    if csv_url is not None:
        plugin.csv_url = csv_url
    fake = FakeRagtime(**kwargs)
    if not tabs:
        # Answer the hello the way a Ragtime without tabs would.
        real_answer = fake._answer

        def no_tabs(rid, result):
            result = dict(result)
            result["tabs"] = False
            real_answer(rid, result)

        fake._answer = no_tabs
    fake.attach(plugin)
    fake.pump()
    return fake, plugin


def open_tab(fake):
    """Open the POTA tab the way Ragtime does: the Show item raises
    'window.raise'."""
    fake.raise_window()
    fake.pump()


def bottom_entries(tab):
    return [c for c in tab["bottom"] if c.get("kind") == "entry"]


def side_labels(tab):
    return [c.get("label") for c in tab["side"] if c.get("kind") == "label"]


def toolbar_labels(tab):
    return [c.get("label") for c in tab["toolbar"] if c.get("kind") == "label"]


def bottom_labels(tab):
    return [c.get("label") for c in tab["bottom"] if c.get("kind") == "label"]


def side_table(tab):
    return next((c for c in tab["side"] if c.get("kind") == "table"), None)


def wait_for_csv(fake, plugin, status, timeout=10.0):
    """Pump until the background CSV download hands its result back."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        fake.pump()
        if plugin.csv_status == status:
            return True
        time.sleep(0.01)
    return False


class Framework(unittest.TestCase):
    def test_hello_and_menu(self):
        fake, plugin = started(self, call="AG7EW", locator="CN85pm", app=APP)
        self.assertEqual(
            fake.hello,
            {"api": 1, "app": APP, "name": "POTA", "version": "0.4.0", "max_data": 32},
        )
        self.assertEqual(
            fake.menu,
            [
                {"id": "where-am-i", "label": "Where am I?"},
                {"id": "local-park", "label": "Local park"},
                {"id": "log-qso", "label": "Log QSO"},
            ],
        )

    def test_where_am_i_reports_the_locator(self):
        fake, plugin = started(self, call="AG7EW", locator="CN85pm", app=APP)
        fake.invoke_menu("where-am-i", "AG7EW")
        fake.pump()
        self.assertEqual(
            fake.notes,
            [("broadcast", "AG7EW · CN85pm · Nearby Park (US-TEST1)", None)],
        )

    def test_local_park_reports_the_nearest_park(self):
        fake, plugin = started(self, call="AG7EW", locator="CN85pm", app=APP)
        fake.invoke_menu("local-park", "AG7EW")
        fake.pump()
        self.assertEqual(
            fake.notes,
            [("broadcast", "US-TEST1", None)],
        )

    def test_local_park_without_locator_explains(self):
        fake, plugin = started(self, call="AG7EW", locator="", app=APP)
        fake.invoke_menu("local-park", "AG7EW")
        fake.pump()
        self.assertEqual(
            fake.notes,
            [("broadcast", "(no park)", None)],
        )

    def test_bad_locator_reports_no_park(self):
        fake, plugin = started(self, call="AG7EW", locator="not-a-locator", app=APP)
        open_tab(fake)
        fake.invoke_menu("local-park", "AG7EW")
        fake.pump()
        self.assertEqual(
            fake.notes,
            [("broadcast", "(no park)", None)],
        )
        # ...while the toolbar still shows the unusable locator honestly
        self.assertTrue(
            any(
                label.startswith("Unusable locator:")
                for label in toolbar_labels(fake.tabs[TAB])
            ),
            toolbar_labels(fake.tabs[TAB]),
        )


class ShowPotA(unittest.TestCase):
    def test_show_pota_opens_the_tab(self):
        fake, plugin = started(self, call="AG7EW", locator="CN85pm", app=APP)
        open_tab(fake)
        self.assertIn(TAB, fake.tabs)
        tab = fake.tabs[TAB]
        self.assertEqual(tab["title"], "POTA")
        self.assertEqual(tab["status"], "AG7EW · CN85pm · Park US-TEST1 · POTA: Not Activated (0/10)")
        self.assertNotIn("CSV", tab["status"])
        self.assertEqual(
            [c["id"] for c in tab["toolbar"] if c.get("id")],
            ["refresh", "update-csv", "export-adif"],
        )

    def test_the_tab_shows_the_locator_and_park_state(self):
        fake, plugin = started(self, call="AG7EW", locator="CN85pm", app=APP)
        open_tab(fake)
        labels = toolbar_labels(fake.tabs[TAB])
        self.assertIn("AG7EW", labels)
        self.assertIn("CN85pm", labels)
        self.assertIn("Nearby Park (US-TEST1)", labels)

    def test_the_tab_shows_the_nearest_parks_table(self):
        fake, plugin = started(self, call="AG7EW", locator="CN85pm", app=APP)
        open_tab(fake)
        table = side_table(fake.tabs[TAB])
        self.assertIsNotNone(table)
        self.assertEqual(table["id"], "nearest")
        self.assertEqual(
            [c["label"] for c in table["columns"]],
            ["Park", "Grid", "km", "Ref", "Activations"],
        )
        self.assertEqual(len(table["rows"]), 3)
        first, second, third = table["rows"]
        self.assertEqual(first["id"], "US-TEST1")
        self.assertEqual(first["cells"], ["Nearby Park", "CN85pm", "2.4", "US-TEST1", "0/10"])
        self.assertEqual(second["cells"], ["Mid Park", "CN85pm", "24.4", "US-TEST2", "0/10"])
        self.assertEqual(third["cells"], ["Far Park", "CN85pm", "74.5", "US-TEST3", "0/10"])

    def test_refresh_re_lays_out_the_tab(self):
        fake, plugin = started(self, call="AG7EW", locator="CN85pm", app=APP)
        open_tab(fake)
        self.assertEqual(
            fake.tabs[TAB]["status"], "AG7EW · CN85pm · Park US-TEST1 · POTA: Not Activated (0/10)"
        )
        fake.set_station(locator="FN12ab")
        fake.pump()
        # on_station refreshed the tab and the default park ID followed it
        self.assertEqual(
            fake.tabs[TAB]["status"], "AG7EW · FN12ab · Park US-TEST1 · POTA: Not Activated (0/10)"
        )
        labels = toolbar_labels(fake.tabs[TAB])
        self.assertIn("FN12ab", labels)

    def test_refresh_button_re_lays_out_the_tab(self):
        fake, plugin = started(self, call="AG7EW", locator="CN85pm", app=APP)
        open_tab(fake)
        fake.set_station(locator="FN12ab")
        fake.pump()
        # the tab was refreshed by the station change; now the button does it again
        fake.control(TAB, "refresh", None, "")
        fake.pump()
        self.assertEqual(
            fake.tabs[TAB]["status"], "AG7EW · FN12ab · Park US-TEST1 · POTA: Not Activated (0/10)"
        )

    def test_show_pota_when_tabs_are_off_logs_and_opens_nothing(self):
        # Ragtime without tabs: the hello answer says so, so the tab
        # auto-open at ready is refused too.
        fake, plugin = started(self, call="AG7EW", locator="CN85pm", app=APP, tabs=False)
        self.assertNotIn(TAB, fake.tabs)
        fake.raise_window()
        fake.pump()
        self.assertNotIn(TAB, fake.tabs)


class TabClose(unittest.TestCase):
    def test_the_tab_closes_cleanly(self):
        fake, plugin = started(self, call="AG7EW", locator="CN85pm", app=APP)
        open_tab(fake)
        self.assertIn(TAB, fake.tabs)
        fake.close_tab(TAB)
        fake.pump()
        self.assertNotIn(TAB, fake.tabs)
        self.assertNotIn(TAB, plugin.open_tabs)


class ManualParkId(unittest.TestCase):
    def test_park_id_entry_is_in_the_bottom_row(self):
        fake, plugin = started(self, call="AG7EW", locator="CN85pm", app=APP)
        open_tab(fake)
        entries = bottom_entries(fake.tabs[TAB])
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["id"], "park-id")
        self.assertEqual(entries[0]["value"], "US-TEST1 · Nearby Park")

    def test_bottom_row_shows_park_entry_and_csv_freshness(self):
        fake, plugin = started(self, call="AG7EW", locator="CN85pm", app=APP)
        open_tab(fake)
        tab = fake.tabs[TAB]
        labels = bottom_labels(tab)
        self.assertIn("Park", labels)
        self.assertIn("CSV fresh (0 days)", labels)
        self.assertEqual(bottom_entries(tab)[0]["value"], "US-TEST1 · Nearby Park")

    def test_entering_a_park_id_stores_and_shows_it(self):
        fake, plugin = started(self, call="AG7EW", locator="CN85pm", app=APP)
        open_tab(fake)
        fake.control(TAB, "park-id", "12345", "done")
        fake.pump()
        self.assertEqual(plugin.park_id, "12345")
        self.assertEqual(
            fake.tabs[TAB]["status"],
            "AG7EW · CN85pm · Park 12345 · POTA: Not Activated (0/10)",
        )

    def test_local_park_with_a_park_id_reports_it(self):
        fake, plugin = started(self, call="AG7EW", locator="CN85pm", app=APP)
        open_tab(fake)
        fake.control(TAB, "park-id", "12345", "done")
        fake.pump()
        fake.invoke_menu("local-park", "AG7EW")
        fake.pump()
        self.assertEqual(
            fake.notes,
            [("broadcast", "12345", None)],
        )

    def test_where_am_i_includes_the_park_id(self):
        fake, plugin = started(self, call="AG7EW", locator="CN85pm", app=APP)
        open_tab(fake)
        fake.control(TAB, "park-id", "12345", "done")
        fake.pump()
        fake.invoke_menu("where-am-i", "AG7EW")
        fake.pump()
        self.assertEqual(
            fake.notes,
            [("broadcast", "AG7EW · CN85pm · Park 12345", None)],
        )

    def test_clearing_the_park_id_removes_it_everywhere(self):
        fake, plugin = started(self, call="AG7EW", locator="CN85pm", app=APP)
        open_tab(fake)
        fake.control(TAB, "park-id", "12345", "done")
        fake.pump()
        fake.control(TAB, "park-id", "", "done")
        fake.pump()
        self.assertEqual(plugin.park_id, "")
        self.assertEqual(
            fake.tabs[TAB]["status"], "AG7EW · CN85pm · POTA: Not Activated (0/10)"
        )
        labels = toolbar_labels(fake.tabs[TAB])
        self.assertIn("Nearby Park (US-TEST1)", labels)
        fake.invoke_menu("where-am-i", "AG7EW")
        fake.pump()
        self.assertEqual(
            fake.notes,
            [("broadcast", "AG7EW · CN85pm · Nearby Park (US-TEST1)", None)],
        )

    def test_station_refresh_keeps_the_park_id(self):
        fake, plugin = started(self, call="AG7EW", locator="CN85pm", app=APP)
        open_tab(fake)
        fake.control(TAB, "park-id", "12345", "done")
        fake.pump()
        fake.set_station(locator="FN12ab")
        fake.pump()
        self.assertEqual(
            fake.tabs[TAB]["status"],
            "AG7EW · FN12ab · Park 12345 · POTA: Not Activated (0/10)",
        )


class DefaultParkId(unittest.TestCase):
    """The default park ID: the nearest park, unless the operator set one."""

    def test_default_park_id_applied_on_open(self):
        fake, plugin = started(self, call="AG7EW", locator="CN85pm", app=APP)
        open_tab(fake)
        self.assertEqual(plugin.park_id, "US-TEST1")
        self.assertFalse(plugin.park_id_manual)
        tab = fake.tabs[TAB]
        self.assertEqual(
            tab["status"], "AG7EW · CN85pm · Park US-TEST1 · POTA: Not Activated (0/10)"
        )
        self.assertEqual(bottom_entries(tab)[0]["value"], "US-TEST1 · Nearby Park")
        self.assertIn("Nearby Park (US-TEST1)", toolbar_labels(tab))

    def test_default_park_id_recomputed_on_station_change(self):
        fake, plugin = started(self, call="AG7EW", locator="CN85pm", app=APP)
        open_tab(fake)
        fake.set_station(locator="FN12ab")
        fake.pump()
        self.assertEqual(plugin.park_id, "US-TEST1")
        self.assertFalse(plugin.park_id_manual)
        tab = fake.tabs[TAB]
        self.assertEqual(
            tab["status"], "AG7EW · FN12ab · Park US-TEST1 · POTA: Not Activated (0/10)"
        )
        self.assertEqual(bottom_entries(tab)[0]["value"], "US-TEST1 · Nearby Park")

    def test_double_click_a_row_sets_the_park_id(self):
        fake, plugin = started(self, call="AG7EW", locator="CN85pm", app=APP)
        open_tab(fake)
        fake.control(TAB, "nearest", "US-TEST2", "open")
        fake.pump()
        self.assertEqual(plugin.park_id, "US-TEST2")
        self.assertTrue(plugin.park_id_manual)
        tab = fake.tabs[TAB]
        self.assertEqual(
            tab["status"], "AG7EW · CN85pm · Park US-TEST2 · POTA: Not Activated (0/10)"
        )
        self.assertIn("Mid Park (US-TEST2)", toolbar_labels(tab))
        self.assertEqual(bottom_entries(tab)[0]["value"], "US-TEST2 · Mid Park")

    def test_double_click_switches_to_another_row(self):
        fake, plugin = started(self, call="AG7EW", locator="CN85pm", app=APP)
        open_tab(fake)
        fake.control(TAB, "nearest", "US-TEST2", "open")
        fake.pump()
        fake.control(TAB, "nearest", "US-TEST3", "open")
        fake.pump()
        self.assertEqual(plugin.park_id, "US-TEST3")
        self.assertTrue(plugin.park_id_manual)
        self.assertEqual(bottom_entries(fake.tabs[TAB])[0]["value"], "US-TEST3 · Far Park")

    def test_double_click_on_the_default_row_makes_it_manual(self):
        fake, plugin = started(self, call="AG7EW", locator="CN85pm", app=APP)
        open_tab(fake)
        self.assertFalse(plugin.park_id_manual)
        fake.control(TAB, "nearest", "US-TEST1", "open")
        fake.pump()
        self.assertEqual(plugin.park_id, "US-TEST1")
        self.assertTrue(plugin.park_id_manual)
        self.assertIn("Nearby Park (US-TEST1)", toolbar_labels(fake.tabs[TAB]))

    def test_single_click_on_a_row_sets_the_park_id(self):
        fake, plugin = started(self, call="AG7EW", locator="CN85pm", app=APP)
        open_tab(fake)
        fake.control(TAB, "nearest", "US-TEST2", "pick")
        fake.pump()
        self.assertEqual(plugin.park_id, "US-TEST2")
        self.assertTrue(plugin.park_id_manual)
        tab = fake.tabs[TAB]
        self.assertEqual(
            tab["status"], "AG7EW · CN85pm · Park US-TEST2 · POTA: Not Activated (0/10)"
        )
        self.assertIn("Mid Park (US-TEST2)", toolbar_labels(tab))
        self.assertEqual(bottom_entries(tab)[0]["value"], "US-TEST2 · Mid Park")

    def test_manual_clear_then_station_change_keeps_it_cleared(self):
        fake, plugin = started(self, call="AG7EW", locator="CN85pm", app=APP)
        open_tab(fake)
        fake.control(TAB, "park-id", "12345", "done")
        fake.pump()
        fake.control(TAB, "park-id", "", "done")
        fake.pump()
        fake.set_station(locator="FN12ab")
        fake.pump()
        self.assertEqual(plugin.park_id, "")
        self.assertTrue(plugin.park_id_manual)
        self.assertEqual(
            fake.tabs[TAB]["status"], "AG7EW · FN12ab · POTA: Not Activated (0/10)"
        )


class DecodeLocator(unittest.TestCase):
    def test_spot_check_cn85pm(self):
        lat, lon = decode_locator("CN85pm")
        self.assertAlmostEqual(lat, 45.5208333, places=4)
        self.assertAlmostEqual(lon, -122.7083333, places=4)

    def test_spot_check_fn12ab(self):
        lat, lon = decode_locator("FN12ab")
        self.assertAlmostEqual(lat, 42.0625, places=4)
        self.assertAlmostEqual(lon, -77.9583333, places=4)

    def test_four_char_locator_gives_the_field_center(self):
        lat, lon = decode_locator("CN85")
        self.assertAlmostEqual(lat, 45.5, places=4)
        self.assertAlmostEqual(lon, -123.0, places=4)

    def test_bad_locator_raises(self):
        with self.assertRaises(ValueError):
            decode_locator("not-a-locator")

    def test_case_is_normalized(self):
        lat, lon = decode_locator("cn85pm")
        self.assertAlmostEqual(lat, 45.5208333, places=4)


class FindLocalParks(unittest.TestCase):
    def setUp(self):
        self.tmp, self.fixture = tmp_fixture()
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def test_sorted_by_distance_and_count(self):
        parks = find_local_parks("CN85pm", count=3, path=self.fixture)
        self.assertEqual(
            [p["reference"] for p in parks], ["US-TEST1", "US-TEST2", "US-TEST3"]
        )
        self.assertAlmostEqual(parks[0]["km"], 2.41, places=1)
        self.assertAlmostEqual(parks[1]["km"], 24.35, places=1)
        self.assertAlmostEqual(parks[2]["km"], 74.54, places=1)

    def test_count_limits_the_list(self):
        parks = find_local_parks("CN85pm", count=1, path=self.fixture)
        self.assertEqual(len(parks), 1)
        self.assertEqual(parks[0]["reference"], "US-TEST1")

    def test_bad_rows_are_skipped(self):
        parks = find_local_parks("CN85pm", count=10, path=self.fixture)
        self.assertEqual(len(parks), 3)
        for p in parks:
            self.assertIn(p["reference"], ["US-TEST1", "US-TEST2", "US-TEST3"])

    def test_parks_carry_name_grid_and_location_desc(self):
        parks = find_local_parks("CN85pm", count=1, path=self.fixture)
        self.assertEqual(parks[0]["name"], "Nearby Park")
        self.assertEqual(parks[0]["grid"], "CN85pm")
        self.assertEqual(parks[0]["location_desc"], "US-OR")

    def test_unusable_locator_raises(self):
        with self.assertRaises(ValueError):
            find_local_parks("not-a-locator", path=self.fixture)


class CsvAge(unittest.TestCase):
    def test_fresh_file(self):
        tmp, fixture = tmp_fixture(age_days=10)
        self.addCleanup(shutil.rmtree, tmp, True)
        self.assertAlmostEqual(csv_age_days(fixture), 10.0, delta=0.01)

    def test_stale_file_is_over_the_threshold(self):
        tmp, fixture = tmp_fixture(age_days=45)
        self.addCleanup(shutil.rmtree, tmp, True)
        self.assertGreater(csv_age_days(fixture), STALE_DAYS)

    def test_missing_file_is_none(self):
        tmp, fixture = tmp_fixture(age_days=10)
        self.addCleanup(shutil.rmtree, tmp, True)
        os.remove(fixture)
        self.assertIsNone(csv_age_days(fixture))


class DownloadCsv(unittest.TestCase):
    def test_download_replaces_the_file(self):
        tmp, fixture = tmp_fixture()
        new_tmp, new_fixture = tmp_fixture(text=FIXTURE_NEW_CSV)
        self.addCleanup(shutil.rmtree, tmp, True)
        self.addCleanup(shutil.rmtree, new_tmp, True)
        status, detail = download_csv(fixture, url="file://%s" % new_fixture)
        self.assertEqual(status, "updated")
        self.assertIn("CSV updated", detail)
        self.assertIn("Freshly Downloaded Park", read_text(fixture))

    def test_failed_download_leaves_the_file_untouched(self):
        tmp, fixture = tmp_fixture()
        self.addCleanup(shutil.rmtree, tmp, True)
        status, detail = download_csv(fixture, url="file:///nonexistent/nope.csv")
        self.assertEqual(status, "failed")
        self.assertIn("download failed", detail)
        self.assertIn("Nearby Park", read_text(fixture))

    def test_non_csv_download_is_rejected_and_the_file_is_untouched(self):
        tmp, fixture = tmp_fixture()
        new_tmp, new_fixture = tmp_fixture(text="not,a,csv\n1,2,3\n")
        self.addCleanup(shutil.rmtree, tmp, True)
        self.addCleanup(shutil.rmtree, new_tmp, True)
        status, detail = download_csv(fixture, url="file://%s" % new_fixture)
        self.assertEqual(status, "failed")
        self.assertIn("not a POTA CSV", detail)
        self.assertIn("Nearby Park", read_text(fixture))

    def test_download_with_no_parseable_rows_is_rejected(self):
        tmp, fixture = tmp_fixture()
        new_tmp, new_fixture = tmp_fixture(
            text='reference,name,active,entityId,locationDesc,latitude,longitude,grid\n'
                 '"US-BAD1","Bad","1","4","US-OR","not-a-number","-122.70","CN85pm"\n'
        )
        self.addCleanup(shutil.rmtree, tmp, True)
        self.addCleanup(shutil.rmtree, new_tmp, True)
        status, detail = download_csv(fixture, url="file://%s" % new_fixture)
        self.assertEqual(status, "failed")
        self.assertIn("no parseable rows", detail)
        self.assertIn("Nearby Park", read_text(fixture))


class Freshness(unittest.TestCase):
    def test_fresh_csv_is_not_downloaded(self):
        fake, plugin = started(self, call="AG7EW", locator="CN85pm", app=APP)
        self.assertEqual(plugin.csv_status, "fresh")
        self.assertEqual(plugin.csv_detail, "CSV fresh (0 days)")

    def test_stale_csv_is_downloaded_on_ready(self):
        new_tmp, new_fixture = tmp_fixture(text=FIXTURE_NEW_CSV)
        self.addCleanup(shutil.rmtree, new_tmp, True)
        fake, plugin = started(
            self,
            call="AG7EW",
            locator="CN85pm",
            app=APP,
            age_days=41,
            csv_url="file://%s" % new_fixture,
        )
        self.assertTrue(wait_for_csv(fake, plugin, "updated"))
        self.assertEqual(plugin.csv_detail, "CSV updated")
        self.assertIn("Freshly Downloaded Park", read_text(plugin.csv_path))
        self.assertEqual(plugin.park_id, "US-NEW1")
        self.assertFalse(plugin.park_id_manual)

    def test_missing_csv_is_downloaded_on_ready(self):
        new_tmp, new_fixture = tmp_fixture(text=FIXTURE_NEW_CSV)
        self.addCleanup(shutil.rmtree, new_tmp, True)
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        missing = os.path.join(tmp, "all_parks_ext.csv")
        plugin = make_plugin()
        plugin.csv_path = missing
        plugin.csv_url = "file://%s" % new_fixture
        fake = FakeRagtime(call="AG7EW", locator="CN85pm", app=APP)
        fake.attach(plugin)
        fake.pump()
        self.assertTrue(wait_for_csv(fake, plugin, "updated"))
        self.assertIn("Freshly Downloaded Park", read_text(missing))
        self.assertEqual(plugin.park_id, "US-NEW1")

    def test_failed_download_keeps_the_stale_file_and_says_so(self):
        fake, plugin = started(
            self,
            call="AG7EW",
            locator="CN85pm",
            app=APP,
            age_days=41,
            csv_url="file:///nonexistent/nope.csv",
        )
        self.assertTrue(wait_for_csv(fake, plugin, "failed"))
        self.assertEqual(plugin.csv_detail, "CSV stale - download failed")
        self.assertIn("Nearby Park", read_text(plugin.csv_path))

    def test_update_csv_button_forces_a_download(self):
        new_tmp, new_fixture = tmp_fixture(text=FIXTURE_NEW_CSV)
        self.addCleanup(shutil.rmtree, new_tmp, True)
        fake, plugin = started(
            self,
            call="AG7EW",
            locator="CN85pm",
            app=APP,
            csv_url="file://%s" % new_fixture,
        )
        self.assertEqual(plugin.csv_status, "fresh")
        open_tab(fake)
        fake.control(TAB, "update-csv", None, "")
        self.assertTrue(wait_for_csv(fake, plugin, "updated"))
        self.assertEqual(plugin.csv_detail, "CSV updated")
        self.assertIn("Freshly Downloaded Park", read_text(plugin.csv_path))
        self.assertEqual(plugin.park_id, "US-NEW1")
        # the tab shows the new CSV's status and contents
        self.assertIn("CSV updated", bottom_labels(fake.tabs[TAB]))
        self.assertNotIn("CSV", fake.tabs[TAB]["status"])
        table = side_table(fake.tabs[TAB])
        self.assertIsNotNone(table)
        self.assertEqual(table["rows"][0]["cells"][0], "Freshly Downloaded Park")



def qso_table(tab):
    return next((c for c in tab["side"] if c.get("kind") == "table" and c.get("id") == "qso-log"), None)


class QsoLog(unittest.TestCase):
    def test_log_qso_menu_item_is_present(self):
        fake, plugin = started(self, call="AG7EW", locator="CN85pm", app=APP)
        self.assertIn({"id": "log-qso", "label": "Log QSO"}, fake.menu)

    def test_log_qso_adds_an_entry_row_and_note(self):
        fake, plugin = started(self, call="AG7EW", locator="CN85pm", app=APP)
        open_tab(fake)
        fake.invoke_menu("log-qso", "N0CALL")
        fake.pump()
        self.assertEqual(len(plugin.qsos), 1)
        entry = plugin.qsos[0]
        self.assertEqual(entry["call"], "N0CALL")
        self.assertEqual(entry["operator"], "AG7EW")
        self.assertEqual(entry["mode"], "PSK")
        self.assertEqual(entry["qso_date"], "20261128")
        self.assertEqual(entry["time_on"], "223000")
        self.assertEqual(fake.notes[-1][1], "Logged QSO with N0CALL (US-TEST1)")
        table = qso_table(fake.tabs[TAB])
        self.assertIsNotNone(table)
        self.assertEqual([c["label"] for c in table["columns"]], ["Call", "UTC", "Freq (MHz)", "RST sent", "RST rcvd", "Park"])
        self.assertEqual(len(table["rows"]), 1)
        row = table["rows"][0]
        self.assertEqual(row["id"], "N0CALL@20261128")
        self.assertEqual(row["cells"], ["N0CALL", "2026-11-28 22:30Z", "", "", "", "US-TEST1"])

    def test_duplicate_is_rejected_and_the_log_does_not_grow(self):
        fake, plugin = started(self, call="AG7EW", locator="CN85pm", app=APP)
        open_tab(fake)
        fake.invoke_menu("log-qso", "N0CALL")
        fake.pump()
        fake.invoke_menu("log-qso", "N0CALL")
        fake.pump()
        self.assertEqual(len(plugin.qsos), 1)
        self.assertEqual(fake.notes[-1][1], "Log QSO: N0CALL already logged today (UTC) at US-TEST1")
        table = qso_table(fake.tabs[TAB])
        self.assertEqual(len(table["rows"]), 1)

    def test_ten_entries_activates_the_status_and_counts_up(self):
        fake, plugin = started(self, call="AG7EW", locator="CN85pm", app=APP)
        open_tab(fake)
        for i in range(10):
            fake.invoke_menu("log-qso", "KB1AA%d" % i)
            fake.pump()
        self.assertEqual(len(plugin.qsos), 10)
        status = fake.tabs[TAB]["status"]
        self.assertIn("POTA: Activated · 10 contacts", status)
        fake.invoke_menu("log-qso", "KB1AA10")
        fake.pump()
        self.assertEqual(len(plugin.qsos), 11)
        self.assertIn("POTA: Activated · 11 contacts", fake.tabs[TAB]["status"])

    def test_status_is_not_activated_under_ten(self):
        fake, plugin = started(self, call="AG7EW", locator="CN85pm", app=APP)
        open_tab(fake)
        fake.invoke_menu("log-qso", "N0CALL")
        fake.pump()
        self.assertIn("POTA: Not Activated (1/10)", fake.tabs[TAB]["status"])

    def test_logging_your_own_callsign_is_rejected(self):
        fake, plugin = started(self, call="AG7EW", locator="CN85pm", app=APP)
        open_tab(fake)
        fake.invoke_menu("log-qso", "AG7EW")
        fake.pump()
        self.assertEqual(plugin.qsos, [])
        self.assertEqual(fake.notes[-1][1], "Log QSO: can't log your own callsign")

    def test_same_callsign_on_different_utc_days_does_not_collide(self):
        fake, plugin = started(self, call="AG7EW", locator="CN85pm", app=APP)
        from pota_ragtime import qso_log
        entry1, err1 = qso_log.add_entry(plugin, "N0CALL", now=1795905000)
        entry2, err2 = qso_log.add_entry(plugin, "N0CALL", now=1795905000 + 86400)
        self.assertIsNone(err1)
        self.assertIsNone(err2)
        self.assertEqual(entry1["qso_date"], "20261128")
        self.assertEqual(entry2["qso_date"], "20261129")
        self.assertEqual(len(plugin.qsos), 2)

    def test_empty_call_is_rejected(self):
        fake, plugin = started(self, call="AG7EW", locator="CN85pm", app=APP)
        from pota_ragtime import qso_log
        entry, error = qso_log.add_entry(plugin, "")
        self.assertIsNone(entry)
        self.assertEqual(error, "no-call")
        entry, error = qso_log.add_entry(plugin, "   ")
        self.assertIsNone(entry)
        self.assertEqual(error, "no-call")

    def test_log_qso_fills_freq_and_rst_from_state(self):
        fake, plugin = started(
            self, call="AG7EW", locator="CN85pm", app=APP,
            desk_read=True,
            desk={
                "rig": {"dial_hz": 7110000},
                "gear": {"path_snr_db": 8.0, "snr_from": "N0CALL"},
                "stations": [{"call": "N0CALL", "snr_db": 6.5}],
            },
        )
        open_tab(fake)
        fake.invoke_menu("log-qso", "N0CALL")
        fake.pump()
        self.assertEqual(len(plugin.qsos), 1)
        entry = plugin.qsos[0]
        self.assertEqual(entry["freq"], "7.110")
        self.assertEqual(entry["rst_sent"], "+8.0 dB")
        self.assertEqual(entry["rst_rcvd"], "+6.5 dB")
        self.assertEqual(fake.notes[-1][1], "Logged QSO with N0CALL (US-TEST1)")
        table = qso_table(fake.tabs[TAB])
        self.assertEqual(len(table["rows"]), 1)
        self.assertEqual(
            table["rows"][0]["cells"],
            ["N0CALL", "2026-11-28 22:30Z", "7.110", "+8.0 dB", "+6.5 dB", "US-TEST1"],
        )

    def test_log_qso_leaves_rst_sent_empty_when_path_snr_is_set_by_another_station(self):
        fake, plugin = started(
            self, call="AG7EW", locator="CN85pm", app=APP,
            desk_read=True,
            desk={
                "gear": {"path_snr_db": 8.0, "snr_from": "KB1AA2"},
                "stations": [{"call": "N0CALL", "snr_db": 6.5}],
            },
        )
        open_tab(fake)
        fake.invoke_menu("log-qso", "N0CALL")
        fake.pump()
        entry = plugin.qsos[0]
        self.assertEqual(entry["rst_sent"], "")
        self.assertEqual(entry["rst_rcvd"], "+6.5 dB")

    def test_log_qso_leaves_rst_sent_empty_when_gear_has_no_snr_from(self):
        fake, plugin = started(
            self, call="AG7EW", locator="CN85pm", app=APP,
            desk_read=True,
            desk={
                "gear": {"path_snr_db": 8.0},
                "stations": [{"call": "N0CALL", "snr_db": 6.5}],
            },
        )
        open_tab(fake)
        fake.invoke_menu("log-qso", "N0CALL")
        fake.pump()
        entry = plugin.qsos[0]
        self.assertEqual(entry["rst_sent"], "")
        self.assertEqual(entry["rst_rcvd"], "+6.5 dB")

    def test_log_qso_matches_snr_from_case_insensitively(self):
        fake, plugin = started(
            self, call="AG7EW", locator="CN85pm", app=APP,
            desk_read=True,
            desk={
                "gear": {"path_snr_db": 8.0, "snr_from": "n0call"},
                "stations": [{"call": "N0CALL", "snr_db": 6.5}],
            },
        )
        open_tab(fake)
        fake.invoke_menu("log-qso", "N0CALL")
        fake.pump()
        entry = plugin.qsos[0]
        self.assertEqual(entry["rst_sent"], "+8.0 dB")

    def test_log_qso_leaves_columns_empty_when_state_comes_back_empty(self):
        fake, plugin = started(
            self, call="AG7EW", locator="CN85pm", app=APP, desk_read=True, desk={}
        )
        open_tab(fake)
        fake.invoke_menu("log-qso", "N0CALL")
        fake.pump()
        self.assertEqual(len(plugin.qsos), 1)
        entry = plugin.qsos[0]
        self.assertEqual((entry["freq"], entry["rst_sent"], entry["rst_rcvd"]), ("", "", ""))

    def test_log_qso_handles_null_sections(self):
        fake, plugin = started(
            self, call="AG7EW", locator="CN85pm", app=APP,
            desk_read=True,
            desk={"rig": None, "gear": None, "stations": []},
        )
        open_tab(fake)
        fake.invoke_menu("log-qso", "N0CALL")
        fake.pump()
        entry = plugin.qsos[0]
        self.assertEqual((entry["freq"], entry["rst_sent"], entry["rst_rcvd"]), ("", "", ""))

    def test_log_qso_matches_the_station_call_case_insensitively(self):
        fake, plugin = started(
            self, call="AG7EW", locator="CN85pm", app=APP,
            desk_read=True,
            desk={"stations": [{"call": "n0call", "snr_db": -2.5}]},
        )
        open_tab(fake)
        fake.invoke_menu("log-qso", "N0CALL")
        fake.pump()
        self.assertEqual(plugin.qsos[0]["rst_rcvd"], "-2.5 dB")

    def test_log_qso_leaves_rst_rcvd_empty_when_station_is_missing(self):
        fake, plugin = started(
            self, call="AG7EW", locator="CN85pm", app=APP,
            desk_read=True,
            desk={"stations": [{"call": "KB1AA2", "snr_db": 4.0}]},
        )
        open_tab(fake)
        fake.invoke_menu("log-qso", "N0CALL")
        fake.pump()
        self.assertEqual(plugin.qsos[0]["rst_rcvd"], "")

    def test_same_callsign_is_allowed_at_a_different_park(self):
        fake, plugin = started(self, call="AG7EW", locator="CN85pm", app=APP)
        open_tab(fake)
        fake.invoke_menu("log-qso", "N0CALL")
        fake.pump()
        fake.control(TAB, "nearest", "US-TEST2", "pick")
        fake.pump()
        fake.invoke_menu("log-qso", "N0CALL")
        fake.pump()
        self.assertEqual(len(plugin.qsos), 2)
        self.assertEqual(plugin.qsos[0]["park_id"], "US-TEST1")
        self.assertEqual(plugin.qsos[1]["park_id"], "US-TEST2")
        table = side_table(fake.tabs[TAB])
        rows = {row["id"]: row["cells"][-1] for row in table["rows"]}
        self.assertEqual(rows["US-TEST1"], "1/10")
        self.assertEqual(rows["US-TEST2"], "1/10")
        self.assertEqual(
            fake.tabs[TAB]["status"],
            "AG7EW · CN85pm · Park US-TEST2 · POTA: Not Activated (1/10)",
        )

    def test_per_park_progress_column_and_status(self):
        fake, plugin = started(self, call="AG7EW", locator="CN85pm", app=APP)
        open_tab(fake)
        for i in range(3):
            fake.invoke_menu("log-qso", "KB1AA%d" % i)
            fake.pump()
        self.assertIn("POTA: Not Activated (3/10)", fake.tabs[TAB]["status"])
        table = side_table(fake.tabs[TAB])
        rows = {row["id"]: row["cells"][-1] for row in table["rows"]}
        self.assertEqual(rows["US-TEST1"], "3/10")
        self.assertEqual(rows["US-TEST2"], "0/10")
        fake.control(TAB, "nearest", "US-TEST2", "pick")
        fake.pump()
        fake.invoke_menu("log-qso", "KB1AA10")
        fake.pump()
        self.assertIn("POTA: Not Activated (1/10)", fake.tabs[TAB]["status"])
        table = side_table(fake.tabs[TAB])
        rows = {row["id"]: row["cells"][-1] for row in table["rows"]}
        self.assertEqual(rows["US-TEST1"], "3/10")
        self.assertEqual(rows["US-TEST2"], "1/10")

    def test_thirty_contacts_across_three_parks(self):
        fake, plugin = started(self, call="AG7EW", locator="CN85pm", app=APP)
        open_tab(fake)
        for park in ["US-TEST1", "US-TEST2", "US-TEST3"]:
            fake.control(TAB, "nearest", park, "pick")
            fake.pump()
            for i in range(10):
                fake.invoke_menu("log-qso", "KB1AA%d" % i)
                fake.pump()
        self.assertEqual(len(plugin.qsos), 30)
        for park in ["US-TEST1", "US-TEST2", "US-TEST3"]:
            self.assertEqual(
                sum(1 for e in plugin.qsos if e["park_id"] == park), 10
            )
        table = side_table(fake.tabs[TAB])
        rows = {row["id"]: row["cells"][-1] for row in table["rows"]}
        self.assertEqual(rows["US-TEST1"], "Activated")
        self.assertEqual(rows["US-TEST2"], "Activated")
        self.assertEqual(rows["US-TEST3"], "Activated")

    def test_format_helpers(self):
        from pota_ragtime import qso_log
        self.assertEqual(qso_log.format_freq_mhz(7110000), "7.110")
        self.assertEqual(qso_log.format_freq_mhz("14000000"), "14.000")
        self.assertEqual(qso_log.format_freq_mhz(0), "")
        self.assertEqual(qso_log.format_freq_mhz(None), "")
        self.assertEqual(qso_log.format_freq_mhz("not-a-number"), "")
        self.assertEqual(qso_log.format_rst_db(8.0), "+8.0 dB")
        self.assertEqual(qso_log.format_rst_db(-2.5), "-2.5 dB")
        self.assertEqual(qso_log.format_rst_db(None), "")
        self.assertEqual(qso_log.format_rst_db("nope"), "")

    def test_adif_record_follows_pota_conventions(self):
        fake, plugin = started(self, call="AG7EW", locator="CN85pm", app=APP)
        from pota_ragtime import qso_log
        entry, error = qso_log.add_entry(plugin, "N0CALL", now=1795905000)
        self.assertIsNone(error)
        plugin.park_id = "US-TEST1"
        entry["park_id"] = "US-TEST1"
        text = qso_log.adif_record(entry)
        self.assertIn("<MY_SIG:4>POTA", text)
        self.assertIn("<MY_SIG_INFO:8>US-TEST1", text)
        self.assertIn("<OPERATOR:5>AG7EW", text)
        self.assertIn("<CALL:6>N0CALL", text)
        self.assertIn("<STATION_CALLSIGN:5>AG7EW", text)
        self.assertIn("<MODE:3>PSK", text)
        self.assertIn("<QSO_DATE:8>20261128", text)
        self.assertIn("<TIME_ON:6>223000", text)
        self.assertTrue(text.rstrip().endswith("<EOR>"))

    def test_adif_record_omits_empty_values(self):
        fake, plugin = started(self, call="AG7EW", locator="CN85pm", app=APP)
        from pota_ragtime import qso_log
        entry, error = qso_log.add_entry(plugin, "N0CALL", now=1795905000)
        self.assertIsNone(error)
        entry["park_id"] = ""
        text = qso_log.adif_record(entry)
        self.assertNotIn("<BAND:", text)
        self.assertNotIn("<RST_SENT:", text)
        self.assertNotIn("<RST_RCVD:", text)
        self.assertNotIn("<MY_SIG_INFO:", text)

    def test_adif_text_has_header_and_one_record_per_entry(self):
        fake, plugin = started(self, call="AG7EW", locator="CN85pm", app=APP)
        from pota_ragtime import qso_log
        entry1, _ = qso_log.add_entry(plugin, "N0CALL", now=1795905000)
        entry2, _ = qso_log.add_entry(plugin, "KB1AA2", now=1795905000)
        text = qso_log.adif_text(plugin.qsos)
        self.assertIn("<ADIF_VER:5>3.1.4", text)
        self.assertIn("<PROGRAMID:12>POTA-Ragtime", text)
        self.assertIn("<EOH>", text)
        self.assertIn("<CALL:6>N0CALL", text)
        self.assertIn("<CALL:6>KB1AA2", text)
        self.assertEqual(text.count("<EOR>"), 2)

    def test_adif_record_writes_rst_sent_and_rcvd(self):
        fake, plugin = started(self, call="AG7EW", locator="CN85pm", app=APP)
        from pota_ragtime import qso_log
        entry, error = qso_log.add_entry(
            plugin, "N0CALL", now=1795905000,
            rst_sent="+8.0 dB", rst_rcvd="+6.5 dB",
        )
        self.assertIsNone(error)
        text = qso_log.adif_record(entry)
        self.assertIn("<RST_SENT:7>+8.0 dB", text)
        self.assertIn("<RST_RCVD:7>+6.5 dB", text)

    def test_adif_text_with_no_entries_is_header_only(self):
        from pota_ragtime import qso_log
        text = qso_log.adif_text([])
        self.assertIn("<ADIF_VER:5>3.1.4", text)
        self.assertIn("<EOH>", text)
        self.assertNotIn("<EOR>", text)


if __name__ == "__main__":
    unittest.main()


class ExportAdif(unittest.TestCase):
    def _tmp_export_dir(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        return tmp

    def _started_with_log(self, *calls):
        fake, plugin = started(self, call="AG7EW", locator="CN85pm", app=APP)
        export_dir = self._tmp_export_dir()
        plugin.export_dir = export_dir
        open_tab(fake)
        for call in calls:
            fake.invoke_menu("log-qso", call)
            fake.pump()
        return fake, plugin, export_dir

    def test_export_button_is_in_the_toolbar(self):
        fake, plugin = started(self, call="AG7EW", locator="CN85pm", app=APP)
        open_tab(fake)
        ids = [c.get("id") for c in fake.tabs[TAB]["toolbar"]]
        self.assertIn("export-adif", ids)

    def test_export_writes_the_adif_file_and_clears_the_log(self):
        fake, plugin, export_dir = self._started_with_log("N0CALL", "KB1AA2")
        self.assertEqual(len(plugin.qsos), 2)
        fake.control(TAB, "export-adif", None, "")
        fake.pump()
        path = os.path.join(export_dir, "20261128_US-TEST1_AG7EW.adi")
        self.assertTrue(os.path.isfile(path))
        text = read_text(path)
        self.assertIn("<ADIF_VER:5>3.1.4", text)
        self.assertIn("<PROGRAMID:12>POTA-Ragtime", text)
        self.assertIn("<EOH>", text)
        self.assertEqual(text.count("<EOR>"), 2)
        self.assertIn("<MY_SIG:4>POTA", text)
        self.assertIn("<MY_SIG_INFO:8>US-TEST1", text)
        self.assertIn("<OPERATOR:5>AG7EW", text)
        self.assertIn("<CALL:6>N0CALL", text)
        self.assertIn("<CALL:6>KB1AA2", text)
        self.assertIn("<MODE:3>PSK", text)
        self.assertIn("<QSO_DATE:8>20261128", text)
        self.assertIn("<TIME_ON:6>223000", text)
        self.assertEqual(
            fake.notes[-1][1],
            "Exported 2 contacts to 20261128_US-TEST1_AG7EW.adi",
        )
        # the log is cleared for a new park, and the tab shows it
        self.assertEqual(plugin.qsos, [])
        table = qso_table(fake.tabs[TAB])
        self.assertEqual(table["rows"], [])
        self.assertIn("POTA: Not Activated (0/10)", fake.tabs[TAB]["status"])

    def test_export_with_no_entries_writes_nothing_and_keeps_the_log(self):
        fake, plugin, export_dir = self._started_with_log()
        fake.control(TAB, "export-adif", None, "")
        fake.pump()
        self.assertEqual(fake.notes[-1][1], "Export ADIF: nothing to export")
        self.assertEqual(os.listdir(export_dir), [])
        self.assertEqual(plugin.qsos, [])
        self.assertIn("POTA: Not Activated (0/10)", fake.tabs[TAB]["status"])

    def test_export_failure_keeps_the_log(self):
        fake, plugin, _ = self._started_with_log("N0CALL")
        # a path that cannot be created (an existing file)
        blocker = os.path.join(tempfile.mkdtemp(), "blocker")
        self.addCleanup(shutil.rmtree, os.path.dirname(blocker), True)
        with open(blocker, "w", encoding="utf-8") as f:
            f.write("not a directory")
        plugin.export_dir = blocker
        fake.control(TAB, "export-adif", None, "")
        fake.pump()
        self.assertTrue(fake.notes[-1][1].startswith("Export ADIF failed: "))
        self.assertEqual(len(plugin.qsos), 1)
        self.assertEqual(plugin.qsos[0]["call"], "N0CALL")
        table = qso_table(fake.tabs[TAB])
        self.assertEqual(len(table["rows"]), 1)

    def test_multi_park_export_writes_one_file_per_park(self):
        fake, plugin = started(self, call="AG7EW", locator="CN85pm", app=APP)
        export_dir = self._tmp_export_dir()
        plugin.export_dir = export_dir
        open_tab(fake)
        fake.invoke_menu("log-qso", "N0CALL")
        fake.invoke_menu("log-qso", "KB1AA2")
        fake.pump()
        fake.control(TAB, "nearest", "US-TEST2", "pick")
        fake.pump()
        fake.invoke_menu("log-qso", "N0CALL")
        fake.pump()
        fake.control(TAB, "export-adif", None, "")
        fake.pump()
        path1 = os.path.join(export_dir, "20261128_US-TEST1_AG7EW.adi")
        path2 = os.path.join(export_dir, "20261128_US-TEST2_AG7EW.adi")
        self.assertTrue(os.path.isfile(path1))
        self.assertTrue(os.path.isfile(path2))
        text1 = read_text(path1)
        self.assertIn("<CALL:6>N0CALL", text1)
        self.assertIn("<CALL:6>KB1AA2", text1)
        self.assertEqual(text1.count("<EOR>"), 2)
        text2 = read_text(path2)
        self.assertIn("<CALL:6>N0CALL", text2)
        self.assertEqual(text2.count("<EOR>"), 1)
        self.assertEqual(
            fake.notes[-1][1],
            "Exported 3 contacts to 20261128_US-TEST1_AG7EW.adi, 20261128_US-TEST2_AG7EW.adi",
        )
        self.assertEqual(plugin.qsos, [])

    def test_thirty_contacts_export_as_three_files(self):
        fake, plugin = started(self, call="AG7EW", locator="CN85pm", app=APP)
        export_dir = self._tmp_export_dir()
        plugin.export_dir = export_dir
        open_tab(fake)
        for park in ["US-TEST1", "US-TEST2", "US-TEST3"]:
            fake.control(TAB, "nearest", park, "pick")
            fake.pump()
            for i in range(10):
                fake.invoke_menu("log-qso", "KB1AA%d" % i)
                fake.pump()
        self.assertEqual(len(plugin.qsos), 30)
        fake.control(TAB, "export-adif", None, "")
        fake.pump()
        for park in ["US-TEST1", "US-TEST2", "US-TEST3"]:
            path = os.path.join(export_dir, "20261128_%s_AG7EW.adi" % park)
            self.assertTrue(os.path.isfile(path))
            self.assertEqual(read_text(path).count("<EOR>"), 10)
        self.assertEqual(len(plugin.qsos), 0)
