"""Wertung, vollständige Gleichstände, Abschluss und Korrekturen."""
from copy import deepcopy
from itertools import product
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from PySide6.QtGui import QPainter
from PySide6.QtWidgets import QApplication

from devtools.helpers import demo_window
from stadtmeisterschaft.domain import AgeClass, FightResult, Participant, Pool, PoolScoring, RuleError, Tournament
from stadtmeisterschaft.output import write_pdf
from stadtmeisterschaft.scoring import Standing, assign_places, evaluate_pool
from stadtmeisterschaft.storage import Store
from stadtmeisterschaft.ui.main_window import Window
from stadtmeisterschaft.ui.pool_page import PoolPage


def pair():
    return Pool("Pool 01", ["a", "b"], started=True, scoring_choice="normal", scoring_lock=PoolScoring("normal", "", {}),
                results={"1": FightResult("1:0", 10, 7), "2": FightResult("1:0", 5, 5)})


class ScoringTests(unittest.TestCase):
    def test_round_robin_sizes_and_friendship_share_the_same_non_mutating_calculation(self):
        for n, points, ub, places in [
            (3, [4, 2, 0], [20, 17, 14], [1, 2, 3]),
            (4, [6, 4, 2, 0], [30, 27, 24, 21], [1, 2, 3, 3]),
            (5, [8, 6, 4, 2, 0], [40, 37, 34, 31, 28], [1, 2, 3, 3, 5]),
        ]:
            pool = Pool("Test", [str(i) for i in range(n)], started=True)
            pool.results = {str(i): FightResult("1:0", 10, 7) for i in range(1, len(pool.fight_order) + 1)}
            before = deepcopy(pool)
            rows, matrix = evaluate_pool(pool)
            self.assertEqual([r.points for r in rows], points)
            self.assertEqual([r.ub_for for r in rows], ub)
            self.assertEqual([r.place for r in rows], places)
            self.assertEqual(pool, before)
            pool.kind = "friendship"
            self.assertEqual(evaluate_pool(pool), (rows, matrix))

    def test_confirmed_placements_including_all_tie_partitions_up_to_five(self):
        examples = [([3, 2, 1], [1, 2, 3]), ([4, 3, 2, 1], [1, 2, 3, 3]),
                    ([5, 4, 3, 2, 1], [1, 2, 3, 3, 5]), ([3, 3, 2, 1], [1, 1, 3, 3]),
                    ([3, 2, 2, 1], [1, 2, 2, 3]), ([3, 2, 1, 1, 1], [1, 2, 3, 3, 3]),
                    ([2, 2, 2, 1], [1, 1, 1, 3]), ([3, 3, 3, 2, 1], [1, 1, 1, 3, 5]),
                    ([2, 2, 2, 1, 1], [1, 1, 1, 3, 3]), ([2, 2, 2, 2, 1], [1, 1, 1, 1, 5]),
                    ([2, 2, 1, 1, 1], [1, 1, 3, 3, 3]), ([1] * 5, [1] * 5)]
        for keys, places in examples:
            rows = [Standing(str(i), points=p) for i, p in enumerate(keys)]
            assign_places(rows)
            self.assertEqual([r.place for r in rows], places)
        # Jede mögliche Anordnung von Gleichstandsgruppen; keine Gruppe teilen.
        for n in range(2, 6):
            for keys in product(range(n), repeat=n):
                rows = [Standing(str(i), points=p) for i, p in enumerate(keys)]
                assign_places(rows)
                for i in range(n):
                    for j in range(i):
                        if keys[i] == keys[j]:
                            self.assertEqual(rows[i].place, rows[j].place)

    def test_each_criterion_breaks_ties_in_the_confirmed_order(self):
        for stronger, weaker in [((4, 1, 5, 5), (3, 3, 30, 0)),
                                 ((4, 2, 5, 5), (4, 1, 30, 0)),
                                 ((4, 2, 10, 10), (4, 2, 7, 0)),
                                 ((4, 2, 10, 0), (4, 2, 10, 5))]:
            rows = [Standing("a", *stronger), Standing("b", *weaker)]
            assign_places(rows)
            self.assertEqual([r.place for r in rows], [1, 2])

    def test_actual_results_include_losers_ub_and_optional_third(self):
        pool = pair()
        rows, matrix = evaluate_pool(pool)
        self.assertEqual([(r.points, r.wins, r.ub_for, r.ub_against, r.place) for r in rows],
                         [(4, 2, 15, 12, 1), (0, 0, 12, 15, 2)])
        self.assertEqual(matrix["a", "b"], (4, 15))
        pool.results["3"] = FightResult("0:1", 7, 10)
        rows, matrix = evaluate_pool(pool)
        self.assertEqual([(r.points, r.ub_for, r.place) for r in rows], [(4, 22, 1), (2, 22, 2)])
        self.assertEqual(matrix["b", "a"], (2, 22))

    def test_pair_completeness_for_every_first_two_outcomes(self):
        for first, second in product(["1:0", "0:1", "0:0"], repeat=2):
            pool = pair()
            pool.results = {"1": FightResult(first, 5, 5), "2": FightResult(second, 5, 5)}
            optional = first == second and first != "0:0"
            self.assertEqual(pool.third_fight_optional, optional)
            self.assertEqual(pool.ready_to_complete, optional)
            self.assertEqual(pool.missing_required_fights, [] if optional else [3])
            if not optional:
                self.assertTrue(all(r.place is None for r in evaluate_pool(pool)[0]))
            pool.results["3"] = FightResult("0:0", 5, 5)
            self.assertTrue(pool.ready_to_complete)

    def test_pair_draw_examples_and_incomplete_or_single_pool(self):
        pool = pair()
        pool.results = {str(i): FightResult("0:0", 5, 5) for i in range(1, 4)}
        rows, _ = evaluate_pool(pool)
        self.assertEqual([(r.points, r.place) for r in rows], [(3, 1), (3, 1)])
        pool.results["3"] = FightResult("1:0", 10, 5)
        self.assertEqual([r.points for r in evaluate_pool(pool)[0]], [4, 2])
        pool.results["2"] = FightResult("0:1", 7, 10)
        self.assertEqual([r.points for r in evaluate_pool(pool)[0]], [3, 3])
        self.assertEqual([r.place for r in evaluate_pool(pool)[0]], [1, 2])
        for pool in [Pool("Leer"), Pool("Einzel", ["a"]), Pool("Offen", ["a", "b", "c"])]:
            self.assertFalse(pool.ready_to_complete)
            self.assertTrue(all(r.place is None for r in evaluate_pool(pool)[0]))

    def test_completion_reopen_reclose_and_existing_third_result(self):
        pool = pair()
        state = Tournament([], [pool])
        state.complete_pool(pool.id)
        self.assertTrue(pool.completed)
        revised = dict(pool.results) | {"2": FightResult("0:1", 5, 10)}
        state.save_pool(pool.id, "Korrigiert", revised)
        self.assertFalse(pool.completed)
        self.assertTrue(pool.started and pool.reopened)
        self.assertIn("Kampf 3 wieder verpflichtend", pool.evaluation_note)
        with self.assertRaises(RuleError):
            state.complete_pool(pool.id)
        revised["3"] = FightResult("0:0", 5, 5)
        state.save_pool(pool.id, "Korrigiert", revised)
        self.assertFalse(pool.completed)
        self.assertIn("Vollständig · Vorläufige Platzierungen", pool.evaluation_note)
        self.assertIn("erneut abschließen", pool.evaluation_note)
        state.complete_pool(pool.id)
        state.save_pool(pool.id, "Weiter korrigiert", revised | {"1": FightResult("0:0", 7, 7)})
        self.assertTrue(pool.completed)
        self.assertEqual(pool.results["3"], revised["3"])
        self.assertFalse(pool.reopened)
        state.save_pool(pool.id, "", {})
        self.assertFalse(pool.completed)
        self.assertTrue(pool.started)
        self.assertIn("Fehlende Pflichtkämpfe: 1, 2, 3", pool.evaluation_note)

    def test_v2_migration_does_not_infer_completion(self):
        from devtools.demo_data import demo
        state = demo(10)
        state.save_pool("Pool 03", "", {"1": FightResult("1:0", 10, 0), "2": FightResult("1:0", 10, 0)})
        payload = state.to_dict() | {"schema_version": 2}
        for pool in payload["pools"]:
            pool.pop("completed")
            pool.pop("reopened")
        migrated = Tournament.from_dict(payload)
        self.assertTrue(migrated.pool("Pool 03").ready_to_complete)
        self.assertFalse(migrated.pool("Pool 03").completed)
        migrated.complete_pool("Pool 03")
        self.assertEqual(Tournament.from_dict(migrated.to_dict()), migrated)
        broken = deepcopy(migrated.to_dict())
        broken["pools"][2]["results"] = {}
        with self.assertRaises(RuleError):
            Tournament.from_dict(broken)


class ScoringSystemsTests(unittest.TestCase):
    def setUp(self):
        children = [
            Participant("a", "Ada", "A", "JC", 2019, "F", 20000),
            Participant("b", "Bea", "B", "JC", 2018, "F", 20300),
            Participant("c", "Cem", "C", "JC", 2016, "M", 20800),
        ]
        self.pool = Pool("Pool 01", ["a", "b", "c"])
        self.state = Tournament(children, [self.pool], age_classes=[
            AgeClass("U13", [2016]), AgeClass("U11", [2016, 2018]), AgeClass("U8", [2018, 2019]),
        ])

    def test_confirmed_youngest_class_and_result_survive_reconfiguration_and_reload(self):
        with self.assertRaisesRegex(RuleError, "Bea B, Cem C"):
            self.state.set_pool_started(self.pool.id, True)
        with self.assertRaisesRegex(RuleError, "Bea B"):
            self.state.save_pool(self.pool.id, "Ungespeichert", {"1": FightResult("1:0", 8, 2)})
        self.assertFalse(self.pool.started)
        self.assertEqual(self.pool.name, "")
        with self.assertRaisesRegex(RuleError, "Jahrgang"):
            self.state.configure_pool_scoring(self.pool.id, "auto", {"a": "U13"})
        self.state.configure_pool_scoring(self.pool.id, "auto", {"b": "U11", "c": "U13"})
        results = {"1": FightResult("1:0", 4, 4), "2": FightResult("0:0", 4, 4),
                   "3": FightResult("1:0", 8, 2)}
        self.state.save_pool(self.pool.id, "", results)
        self.assertEqual(self.pool.scoring_lock, PoolScoring("eight", "U8", {"a": "U8", "b": "U11", "c": "U13"}))
        self.state.complete_pool(self.pool.id)
        self.state.configure("Neue Klassen", self.state.event_date, [AgeClass("U18", [2016, 2018, 2019])])
        persisted = Tournament.from_dict(self.state.to_dict())
        pool = persisted.pool(self.pool.id)
        self.assertEqual(pool.results, results)
        self.assertEqual(pool.scoring_lock, self.pool.scoring_lock)
        with self.assertRaisesRegex(RuleError, "fest"):
            persisted.configure_pool_scoring(pool.id, "normal", pool.start_classes)
        rows, matrix = persisted.evaluate_pool(pool.id)
        self.assertEqual([(r.points, r.wins, r.ub_for, r.ub_against, r.place) for r in rows],
                         [(3, 1, 8, 8, 1), (2, 1, 12, 6, 2), (1, 0, 6, 12, 3)])
        self.assertEqual([matrix["a", "b"], matrix["b", "a"], matrix["a", "c"], matrix["c", "a"]],
                         [(2, 4), (0, 4), (1, 4), (1, 4)])

    def test_new_planned_u8_u11_and_normal_pools_use_their_selected_class(self):
        for name, system, first, second in [("U8", "eight", 8, 2), ("U11", "eight", 6, 2), ("U13", "normal", 10, 7)]:
            with self.subTest(name=name):
                children = deepcopy(self.state.participants[:2])
                for child in children:
                    child.birth_year = 2018
                state = Tournament(children, [], age_classes=[AgeClass(name, [2018])])
                state.recreate_regular_pools()
                pool = state.pools[0]
                self.assertEqual(pool.start_classes, {"a": name, "b": name})
                self.assertIsNone(pool.scoring_lock)
                state.set_pool_started(pool.id, True)
                self.assertEqual(pool.scoring_lock.system, system)
                state.set_pool_started(pool.id, False)
                self.assertEqual(pool.scoring_lock.system, system)
                state.save_pool(pool.id, "", {"1": FightResult("1:0", first, second)})
                self.assertEqual(pool.scoring_lock.youngest_class, name)

    def test_after_undo_class_assignment_tracks_a_new_roster_while_system_stays_fixed(self):
        self.pool.members = ["a", "b"]
        self.state.configure_pool_scoring(self.pool.id, "auto", {"b": "U8"})
        self.state.set_pool_started(self.pool.id, True)
        self.state.set_pool_started(self.pool.id, False)
        self.state.move("a", "")
        self.state.move("b", "")
        self.state.move("c", self.pool.id)
        self.assertEqual(self.pool.scoring_lock.system, "eight")
        self.assertEqual(self.pool.scoring_lock.start_classes, {})
        with self.assertRaisesRegex(RuleError, "Cem C"):
            self.state.set_pool_started(self.pool.id, True)
        with self.assertRaisesRegex(RuleError, "fest"):
            self.state.configure_pool_scoring(self.pool.id, "normal", {"c": "U13"})
        self.state.configure_pool_scoring(self.pool.id, "auto", {"c": "U13"})
        self.state.set_pool_started(self.pool.id, True)
        self.assertEqual(self.pool.scoring_lock, PoolScoring("eight", "U13", {"c": "U13"}))
        self.state.validate()

    def test_custom_age_and_explicit_system_choice(self):
        self.state.age_classes = [AgeClass("Minis", [2018, 2019]), AgeClass("Jugend", [2016], age_limit=13)]
        with self.assertRaisesRegex(RuleError, "Ada A, Bea B"):
            self.state.set_pool_started(self.pool.id, True)
        self.state.configure_pool_scoring(self.pool.id, "normal", {})
        self.state.set_pool_started(self.pool.id, True)
        self.assertEqual(self.pool.scoring_lock.system, "normal")
        self.assertEqual(self.pool.scoring_lock.youngest_class, "")
        self.assertEqual(self.pool.scoring_lock.start_classes, {"a": "Minis", "b": "Minis", "c": "Jugend"})
        with self.assertRaises(RuleError):
            self.state.save_pool(self.pool.id, "", {"1": FightResult("1:0", 6, 2)})
        self.state.save_pool(self.pool.id, "", {"1": FightResult("1:0", 7, 5, "injury")})

    def test_eight_point_injury_nonattendance_and_unusual_reported_values(self):
        self.state.configure_pool_scoring(self.pool.id, "eight", {})
        for invalid in [FightResult("1:0", -1, 2), FightResult("1:0", True, 2),
                        FightResult("1:0", 6.0, 2), FightResult("1:0", 10000, 2), FightResult("1:0", 4, 0, "nonattendance"),
                        FightResult("0:0", 4, 4, "injury")]:
            with self.subTest(result=invalid), self.assertRaises(RuleError):
                self.state.save_pool(self.pool.id, "", {"1": invalid})
        self.assertIsNone(self.pool.scoring_lock)
        special = {"1": FightResult("0:1", 2, 4, "injury"), "2": FightResult("1:0", 8, 0, "nonattendance"),
                   "3": FightResult("1:0", 9999, 7)}
        self.state.save_pool(self.pool.id, "", special)
        self.assertEqual(self.pool.results, special)
        self.assertEqual([row.points for row in self.state.evaluate_pool(self.pool.id)[0]], [2, 4, 0])

    def test_friendship_uses_confirmed_regular_placements_and_freezes_its_own_snapshot(self):
        self.pool.members = ["a", "b"]
        self.state.configure_pool_scoring(self.pool.id, "auto", {"b": "U11"})
        friend = self.state.create_pool("friendship")
        self.state.move("b", friend)
        self.state.move("c", friend)
        with self.assertRaisesRegex(RuleError, "Cem C"):
            self.state.set_pool_started(friend, True)
        self.state.configure_pool_scoring(friend, "auto", {"c": "U13"})
        self.state.set_pool_started(friend, True)
        frozen = self.state.pool(friend).scoring_lock
        self.assertEqual(frozen, PoolScoring("eight", "U11", {"b": "U11", "c": "U13"}))
        self.state.configure_pool_scoring(self.pool.id, "auto", {"b": "U8"})
        self.state.delete_pool(self.pool.id)
        self.state.configure("Nur U15", self.state.event_date, [AgeClass("U15", [2016, 2018, 2019])])
        self.state.set_participant_status("b", "disqualified")
        self.assertEqual(self.state.pool(friend).scoring_lock, frozen)
        self.assertEqual(self.state.pool(friend).results,
                         {"1": FightResult("0:1", 0, 8, "disqualification"),
                          "2": FightResult("0:1", 0, 8, "disqualification")})
        self.state.validate()


class ScoringUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_eight_point_entry_matches_standings_card_and_pdf(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            people = [Participant("a", "Ada", "A", "JC", 2019, "F", 20000),
                      Participant("b", "Bea", "B", "JC", 2018, "F", 20300),
                      Participant("c", "Cem", "C", "JC", 2016, "M", 20800)]
            state = Tournament(people, [Pool("Pool 01", ["a", "b", "c"])], age_classes=[
                AgeClass("U8", [2018, 2019], True), AgeClass("U11", [2016, 2018], True),
                AgeClass("U13", [2016], True),
            ])
            Store(folder).save(state)
            window = Window(folder)
            page = PoolPage(window, "Pool 01")
            try:
                self.assertIn("Wertung offen", window.pool_details["Pool 01"].text())
                self.assertFalse(page.editors[0][0].isEnabled())
                self.assertFalse(page.toggle_start())
                self.assertIn("Bea B", page.message.text())
                for pid, name in {"b": "U11", "c": "U13"}.items():
                    choice = page.start_classes[pid]
                    choice.setCurrentIndex(choice.findData(name))
                self.assertIn("Acht-Punkte-System", page.class_note.text())
                outcome, first, second = page.editors[0]
                self.assertTrue(first.isEditable())
                outcome.setCurrentIndex(outcome.findData("1:0"))
                reason = page.reason_editors[0]
                reason.setCurrentIndex(reason.findData("injury"))
                self.assertEqual(first.currentText(), "4")
                first.setEditText("9")
                second.setEditText("2")
                self.assertIn("Wertung über 8", page.score_warning.text())
                for (outcome, first, second), result in zip(page.editors[1:], ["1:0", "0:0"]):
                    outcome.setCurrentIndex(outcome.findData(result))
                    first.setEditText("4")
                    second.setEditText("4")
                with patch.object(window.store, "save", side_effect=OSError("voll")):
                    self.assertFalse(page.save(complete=True))
                self.assertEqual(window.state, state)
                self.assertTrue(page.save(complete=True))
                self.assertIn("Startklasse U8", window.pool_details["Pool 01"].text())
                self.assertIn("Acht-Punkte-System", window.pool_details["Pool 01"].text())
                self.assertFalse(page.scoring_choice.isEnabled())
                self.assertFalse(page.start_classes["b"].isEnabled())
                self.assertEqual([page.standings.item(i, 6).text() for i in range(3)], ["1", "3", "2"])
                self.assertEqual([page.standings.item(i, 3).text() for i in range(3)], ["13", "6", "8"])
                pdf = folder / "wertung.pdf"
                drawn_text = []

                class RecordingPainter(QPainter):
                    def drawText(self, rect, flags, value):
                        drawn_text.append(value)
                        return super().drawText(rect, flags, value)

                with patch("stadtmeisterschaft.output.QPainter", RecordingPainter):
                    write_pdf(pdf, window.state, window.state.pools)
                self.assertTrue(pdf.read_bytes().startswith(b"%PDF-"))
                content = "\n".join(drawn_text)
                for fragment in ("Startklasse U8", "Acht-Punkte-System", "9 : 2", "4 : 4",
                                 "Aufgabe / Verletzung", "2/9", "0/2", "1/4"):
                    self.assertIn(fragment, content)
            finally:
                page.done(0)
                window.close()

    def test_atomic_finish_failure_reopen_and_reload(self):
        root = Path(__file__).resolve().parents[1] / "tmp" / "tests"
        root.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=root) as directory:
            window = demo_window(Path(directory), 10)
            self.addCleanup(window.close)
            page = PoolPage(window, "Pool 03")
            self.addCleanup(page.close)
            for row in page.editors[:2]:
                for combo, value in zip(row, ["1:0", 10, 5]):
                    combo.setCurrentIndex(combo.findData(value))
            before = deepcopy(window.state.to_dict())
            with patch.object(window.store, "save", side_effect=OSError("Datenträger voll")):
                self.assertFalse(page.save(complete=True))
            self.assertEqual(window.state.to_dict(), before)
            self.assertEqual(Store(Path(directory)).load().to_dict(), before)
            self.assertEqual(page.editors[0][0].currentData(), "1:0")
            page.complete_button.click()
            self.assertTrue(window.state.pool("Pool 03").completed)
            self.assertIn("Abgeschlossen", page.evaluation_label.text())
            self.assertEqual(page.standings.item(0, 6).text(), "1")
            for combo, value in zip(page.editors[1], ["0:1", 5, 10]):
                combo.setCurrentIndex(combo.findData(value))
            self.assertTrue(page.save())
            self.assertFalse(window.state.pool("Pool 03").completed)
            self.assertIn("Kampf 3 wieder verpflichtend", page.evaluation_label.text())
            self.assertEqual(page.standings.item(0, 6).text(), "—")
            self.assertTrue(page.complete_button.isEnabled())
            self.assertFalse(page.save(complete=True))
            self.assertIn("Pflichtkämpfe", page.message.text())
            pool = Store(Path(directory)).load().pool("Pool 03")
            self.assertTrue(pool.reopened and pool.started)
            for combo, value in zip(page.editors[2], ["0:0", 5, 5]):
                combo.setCurrentIndex(combo.findData(value))
            self.assertTrue(page.save())
            self.assertFalse(window.state.pool("Pool 03").completed)
            self.assertIn("Vollständig · Vorläufige Platzierungen", page.evaluation_label.text())
            self.assertIn("erneut abschließen", page.evaluation_label.text())
            self.assertEqual([page.standings.item(i, 6).text() for i in range(2)], ["1", "1"])
            page.complete_button.click()
            self.assertTrue(Store(Path(directory)).load().pool("Pool 03").completed)
            self.assertFalse(page.delete_button.isEnabled())
            self.assertIn("Abgeschlossen", window.pool_details["Pool 03"].text())
            page.close()
            window.close()


if __name__ == "__main__":
    unittest.main()
