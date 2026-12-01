"""Echter Start, reproduzierbare Demos und sichere Übernahme vorhandener Stände."""
import json
from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
import unittest

from PySide6.QtWidgets import QApplication

from devtools.demo_data import demo
from devtools.run import prepare_demo
from stadtmeisterschaft.application import TournamentSession
from stadtmeisterschaft.domain import AgeClass, FightResult, RuleError, Tournament
from stadtmeisterschaft.sheets import read_participants
from stadtmeisterschaft.storage import Store
from stadtmeisterschaft.ui.main_window import Window


class AppLifecycleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)

    def test_new_tournament_is_empty_and_stays_empty_after_restart(self):
        window = Window(self.folder)
        try:
            self.assertEqual(window.state.participants, [])
            self.assertEqual(window.state.pools, [])
            self.assertFalse(window.state.is_demo)
            self.assertNotIn("TESTDATEN", window.windowTitle())
        finally:
            window.close()
        window = Window(self.folder)
        try:
            self.assertEqual(window.state.participants, [])
        finally:
            window.close()

    def test_demo_scenarios_are_repeatable_and_explicitly_marked(self):
        for count in (10, 40, 100):
            with self.subTest(count=count):
                state = demo(count)
                self.assertEqual(state.to_dict(), demo(count).to_dict())
                self.assertEqual(len(state.participants), count)
                self.assertTrue(state.is_demo)
                self.assertEqual(state.event_date, "2026-11-18")
                state.validate()

    def test_development_start_resumes_and_fresh_start_keeps_previous_data(self):
        folder = prepare_demo(base=self.folder)
        store = Store(folder)
        state = store.load()
        state.configure("Mein bearbeiteter Test", "2026-12-01")
        store.save(state)
        self.assertEqual(prepare_demo(base=self.folder), folder)
        fresh = prepare_demo(base=self.folder, fresh=True)
        self.assertNotEqual(folder, fresh)
        self.assertEqual(Store(folder).load().name, "Mein bearbeiteter Test")
        self.assertEqual(prepare_demo(base=self.folder), fresh)

    def test_development_start_rejects_real_tournament(self):
        folder = self.folder / "kinder-40-2026"
        folder.mkdir()
        Store(folder).save(Tournament([], []))
        before = (folder / "wettkampf.sqlite3").read_bytes()
        with self.assertRaisesRegex(ValueError, "Demo-Wettkampf"):
            prepare_demo(base=self.folder)
        self.assertEqual(before, (folder / "wettkampf.sqlite3").read_bytes())

    def test_legacy_database_loads_without_renaming_and_upgrades_on_save(self):
        data = demo(10).to_dict()
        data.pop("schema_version")
        data.pop("is_demo")
        path = self.folder / "technikversuch.sqlite3"
        with closing(sqlite3.connect(path)) as connection:
            with connection:
                connection.execute("CREATE TABLE current_state (id INTEGER PRIMARY KEY, revision INTEGER, payload TEXT)")
                connection.execute("INSERT INTO current_state VALUES (1, 3, ?)", (json.dumps(data),))
        store = Store(self.folder)
        self.assertEqual(store.path, path)
        state = store.load()
        self.assertEqual(len(state.participants), 10)
        self.assertFalse(state.is_demo)  # Alte Daten werden nicht anhand ihrer Namen umklassifiziert.
        store.save(state)
        self.assertFalse((self.folder / "wettkampf.sqlite3").exists())
        self.assertEqual(Store(self.folder).load().to_dict()["schema_version"], 7)

    def test_v6_scoring_upgrade_preserves_past_results_and_is_repeatable_after_failed_save(self):
        state = demo(10)
        state.age_classes = [AgeClass("U8", sorted({p.birth_year for p in state.participants}))]
        completed = {"1": FightResult("1:0", 10, 7), "2": FightResult("1:0", 5, 5)}
        state.save_pool("Pool 03", "", completed)
        state.complete_pool("Pool 03")
        state.set_participant_status(state.pool("Pool 01").members[0], "withdrawn")
        legacy = state.to_dict() | {"schema_version": 6}
        for pool in legacy["pools"]:
            pool["age_class"] = "U8"
            pool["print_revision"] = 3
            for key in ("scoring_choice", "scoring_lock", "start_classes"):
                pool.pop(key)
        for age_class in legacy["age_classes"]:
            age_class.pop("age_limit")
        store = Store(self.folder)
        serialized = json.dumps(legacy)
        with store.connect() as con:
            con.execute("INSERT INTO current_state VALUES (1, 41, ?)", (serialized,))
            con.execute("CREATE TRIGGER reject_update BEFORE UPDATE ON current_state "
                        "BEGIN SELECT RAISE(ABORT, 'voll'); END")
        loaded = store.load()
        self.assertEqual(Store(self.folder).load(), loaded)
        self.assertEqual([pool.print_revision for pool in loaded.pools], [4, 4, 4])
        self.assertEqual(loaded.pool("Pool 03").results, completed)
        self.assertTrue(loaded.pool("Pool 03").completed)
        for pool in loaded.pools:
            old = state.pool(pool.id)
            self.assertEqual(pool.results, old.results)
            self.assertEqual(pool.completed, old.completed)
            self.assertEqual(pool.scoring_choice, "normal")
            if pool.started:
                self.assertEqual(pool.scoring_lock.system, "normal")
        session = TournamentSession(store, loaded)
        with self.assertRaises(sqlite3.IntegrityError):
            session.change(lambda candidate: candidate.configure_pool_scoring("Pool 02", "eight", {}))
        self.assertIs(session.state, loaded)
        with store.connect() as con:
            self.assertEqual(con.execute("SELECT revision, payload FROM current_state").fetchone(), (41, serialized))
            con.execute("DROP TRIGGER reject_update")
        session.change(lambda candidate: None)
        self.assertEqual(Store(self.folder).load(), loaded)
        with store.connect() as con:
            saved = json.loads(con.execute("SELECT payload FROM current_state").fetchone()[0])
        self.assertEqual(saved["schema_version"], 7)
        session.change(lambda candidate: None)
        self.assertEqual(Store(self.folder).load(), loaded)

    def test_future_data_format_is_rejected_without_overwriting(self):
        store = Store(self.folder)
        store.save(demo(10))
        with store.connect() as connection:
            data = demo(10).to_dict() | {"schema_version": 99}
            connection.execute("UPDATE current_state SET payload=?", (json.dumps(data),))
        before = store.path.read_bytes()
        with self.assertRaisesRegex(RuleError, "Programmversion"):
            store.load()
        self.assertEqual(before, store.path.read_bytes())

    def test_ambiguous_database_names_are_rejected(self):
        Store(self.folder).save(demo(10))
        (self.folder / "technikversuch.sqlite3").write_bytes((self.folder / "wettkampf.sqlite3").read_bytes())
        with self.assertRaisesRegex(RuntimeError, "zwei Wettkampfdatenbanken"):
            Store(self.folder)

    def test_checked_in_import_fixtures_still_agree(self):
        fixtures = Path(__file__).parent / "fixtures"
        for name, count in [("testmeldungen", 1), ("testmeldungen-40-kinder", 40)]:
            ods = read_participants(fixtures / f"{name}.ods")
            xlsx = read_participants(fixtures / f"{name}.xlsx")
            self.assertEqual(len(ods), count)
            self.assertEqual([vars(person) | {"id": ""} for person in ods],
                             [vars(person) | {"id": ""} for person in xlsx])
