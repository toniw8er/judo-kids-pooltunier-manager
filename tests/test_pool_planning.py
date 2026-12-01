"""Automatische Einteilung gegen Fachbeispiele und vollständige Kleinstsuche."""
from copy import deepcopy
from fractions import Fraction
from functools import cache
from itertools import combinations
from pathlib import Path
import random
import tempfile
import unittest
from unittest.mock import patch

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QMessageBox, QPlainTextEdit, QPushButton

from devtools.demo_data import demo
from devtools.helpers import demo_window
from stadtmeisterschaft.age_class_defaults import suggested_classes
from stadtmeisterschaft.domain import AgeClass, FightResult, Participant, RuleError, Tournament
from stadtmeisterschaft.pool_planning import plan_pool_options, plan_pools, weight_match_ids
from stadtmeisterschaft.storage import Store


def children(weights, years=None, genders=None):
    return [Participant(str(i), "Kind", str(i), "Verein", (years or [2016] * len(weights))[i],
                        (genders or ["M"] * len(weights))[i], w)
            for i, w in enumerate(weights)]


def wish_case(components=1):
    weights = [28000, 28300, 29100, 29200, 30400, 32000, 33000, 34300]
    people = children([factor * w for factor in range(1, components + 1) for w in weights],
                      [2018, 2018, 2018, 2019, 2018, 2018, 2016, 2016] * components)
    for offset in range(0, len(people), 8):
        people[offset + 4].assignment_preference = "heavier"
        people[offset + 5].assignment_preference = "lighter"
    return people, [AgeClass("U9", [2018, 2019]), AgeClass("U11", [2016, 2018])]


def score(groups, people):
    lookup = {p.id: p for p in people}
    sizes = [len(g.members) for g in groups]
    spans = []
    for group in groups:
        weights = [lookup[pid].weight_grams for pid in group.members]
        spans.append(Fraction(max(weights) - min(weights), min(weights)))
    return sizes.count(1), len(sizes), sum(n * n for n in sizes), sum(spans, Fraction(0))


def exhaustive_score(people, classes):
    """Unabhängiges Orakel: alle Partitionen, ohne Intervallabkürzung."""
    @cache
    def solve(ids):
        if not ids:
            return 0, 0, 0, Fraction(0)
        best = None
        for size in range(1, min(5, len(ids)) + 1):
            for extra in combinations(ids[1:], size - 1):
                group = (ids[0], *extra)
                ps = [people[i] for i in group]
                if not any(all(p.birth_year in c.years for p in ps)
                           and (c.mixed or len({p.gender for p in ps}) == 1) for c in classes):
                    continue
                weights = [p.weight_grams for p in ps]
                if max(weights) * 10 > min(weights) * 11:
                    continue
                rest = solve(tuple(i for i in ids if i not in group))
                local = (int(size == 1), 1, size * size,
                         Fraction(max(weights) - min(weights), min(weights)))
                candidate = tuple(a + b for a, b in zip(local, rest))
                best = candidate if best is None else min(best, candidate)
        return best
    return solve(tuple(range(len(people))))


class PoolPlanningTests(unittest.TestCase):
    def test_wish_variant_can_use_only_one_extra_pool_across_components(self):
        people, classes = wish_case(2)
        standard, alternative = plan_pool_options(people, classes)
        self.assertEqual(standard, plan_pools(people, classes)[0])
        self.assertEqual((len(standard), len(alternative)), (4, 5))
        self.assertTrue(all(len(pool.members) > 1 for pool in alternative))
        by_id = {p.id: p for p in people}
        self.assertEqual(len(weight_match_ids(standard, by_id)), 0)
        self.assertEqual(len(weight_match_ids(alternative, by_id)), 2)
        self.assertEqual(plan_pool_options(list(reversed(people)), list(reversed(classes))), (standard, alternative))

    def test_wish_variant_without_improvement_is_omitted(self):
        people = children([20000, 22000])
        people[0].assignment_preference = "lighter"
        standard, alternative = plan_pool_options(people, [AgeClass("U11", [2016])])
        self.assertEqual(len(standard), 1)
        self.assertIsNone(alternative)

    def test_sizes_and_partner_priority(self):
        for n, expected in [(6, [3, 3]), (7, [3, 4]), (8, [4, 4]), (10, [5, 5]), (11, [3, 4, 4])]:
            with self.subTest(n=n):
                groups, missing = plan_pools(children([20000] * n), [AgeClass("U11", [2016])])
                self.assertEqual(sorted(len(g.members) for g in groups), expected)
                self.assertEqual(missing, [])
        # Vier nahe + zwei Randkinder: beide Randkinder brauchen jeweils Partner.
        people = children([19000, 20000, 20000, 20000, 20000, 22000])
        groups, _ = plan_pools(people, [AgeClass("U11", [2016])])
        self.assertEqual(sorted(len(g.members) for g in groups), [3, 3])

    def test_exact_weight_limits_and_no_neighbour_chaining(self):
        for weights, sizes in [([20000, 21000, 22000], [3]),
                               ([20000, 22000, 24200], [1, 2]),
                               ([22500, 25000, 27500], [1, 2]),
                               ([18000, 19000, 19800], [3]),
                               ([18000, 20000], [1, 1]),
                               ([18200, 20000], [2]), ([18100, 20000], [1, 1])]:
            with self.subTest(weights=weights):
                groups, _ = plan_pools(children(weights), [AgeClass("U11", [2016])])
                self.assertEqual(sorted(len(g.members) for g in groups), sizes)

    def test_overlapping_years_are_global_alternatives(self):
        people = children([20000] * 4, [2017, 2016, 2016, 2015])
        classes = [AgeClass("U11", [2016, 2017]), AgeClass("U13", [2015, 2016])]
        groups, _ = plan_pools(people, classes)
        self.assertEqual(sorted(len(g.members) for g in groups), [2, 2])
        self.assertEqual({g.age_class for g in groups}, {"U11", "U13"})

    def test_mixing_is_checked_for_actual_class(self):
        people = children([20000, 20000], [2016, 2016], ["M", "F"])
        groups, _ = plan_pools(people, [AgeClass("U11", [2016]), AgeClass("U13", [2016], True)])
        self.assertEqual(len(groups), 1)
        self.assertEqual(groups[0].age_class, "U13")
        groups, _ = plan_pools(people, [AgeClass("U11", [2016])])
        self.assertEqual(len(groups), 2)

    def test_crossed_pairs_satisfy_wishes_before_minimizing_span(self):
        people = children([28000, 29000, 30000, 31000])
        classes = [AgeClass("U11", [2016])]
        before, _ = plan_pools(people, classes)
        self.assertEqual([g.members for g in before], [("0", "1"), ("2", "3")])
        for child, preference in zip(people, ("lighter", "heavier", "lighter", "heavier")):
            child.assignment_preference = preference
        groups, _ = plan_pools(people, classes)
        self.assertEqual([g.members for g in groups], [("0", "2"), ("1", "3")])
        self.assertEqual(plan_pools(list(reversed(people)), classes)[0], groups)

    def test_conflicting_wishes_and_hard_limits(self):
        people = children([18000, 20000, 20000, 20100], [2016, 2016, 2016, 2015], ["M", "M", "M", "F"])
        for child in people:
            child.assignment_preference = "heavier"
        groups, _ = plan_pools(people, [AgeClass("U11", [2016]), AgeClass("U13", [2015])])
        self.assertEqual([g.members for g in groups], [("0",), ("1", "2"), ("3",)])

    def test_wishes_cannot_worsen_pool_sizes(self):
        people = children([28000, 28500, 29000, 29500, 30000, 30500])
        for child, preference in zip(people, ("heavier", "lighter", "lighter", "lighter", "heavier", "heavier")):
            child.assignment_preference = preference
        groups, _ = plan_pools(people, [AgeClass("U11", [2016])])
        self.assertEqual([len(g.members) for g in groups], [3, 3])

    def test_class_preference_requires_common_alternatives_and_resolves_conflicts(self):
        people = children([29000, 29000], [2018, 2018])
        classes = [AgeClass("U9", [2016, 2018]), AgeClass("U11", [2017, 2018]),
                   AgeClass("U13", [2015, 2016])]
        people[0].assignment_preference = "heavier"
        self.assertEqual(plan_pools(people, classes)[0][0].age_class, "U11")
        people[0].assignment_preference = "lighter"
        self.assertEqual(plan_pools(people, classes)[0][0].age_class, "U9")
        people[1].assignment_preference = "heavier"
        self.assertEqual(plan_pools(people, classes)[0][0].age_class, "U11")
        people[1].birth_year = 2017
        self.assertEqual(plan_pools(people, classes)[0][0].age_class, "U11")

    def test_actual_class_and_scoring_system_use_the_heavier_preference(self):
        people = children([29000, 29000])
        people[0].assignment_preference = "heavier"
        state = Tournament(people, [], age_classes=[AgeClass("U11", [2016, 2017]), AgeClass("U13", [2015, 2016])])
        state.recreate_regular_pools()
        pool = state.pools[0]
        self.assertEqual(pool.age_class, "U13")
        self.assertEqual(pool.start_classes, {"0": "U13", "1": "U13"})
        self.assertEqual(state.pool_scoring(pool)[0].system, "normal")

    def test_missing_age_class_is_not_assigned_and_singletons_are_marked(self):
        state = Tournament(children([20000, 30000, 40000], [2016, 2016, 2020]), [],
                           age_classes=[AgeClass("U11", [2016])])
        state.recreate_regular_pools()
        self.assertEqual(len(state.pools), 2)
        self.assertIn("Keine passende Altersklasse", state.participant_planning_note("2"))
        self.assertTrue(all("Einzelpool" in state.pool_warnings(p.id)[0] for p in state.pools))
        self.assertEqual({pid for p in state.pools for pid in p.members}, {"0", "1"})

    def test_all_unmatched_with_configured_classes_clears_only_unstarted_regular(self):
        state = demo(10)
        state.age_classes = [AgeClass("Andere", [1900])]
        friend = state.create_pool("friendship")
        state.move(state.participants[0].id, friend)
        before = deepcopy(state.pool(friend))
        state.recreate_regular_pools()
        self.assertEqual(state.pools, [before])

    def test_protected_pools_and_ids_and_reload(self):
        state = demo(10)
        state.age_classes = [AgeClass("Alle", list(range(2000, 2030)), True)]
        state.save_pool("Pool 01", "Gestartet", {"1": FightResult("1:0", 10, 0)})
        state.save_pool("Pool 01", "Gestartet", {})
        friend = state.create_pool("friendship")
        state.move(state.participants[0].id, friend)
        state.move(state.participants[3].id, friend)
        state.configure_pool_scoring(friend, "normal", {})
        state.save_pool(friend, "Gestartete Freunde", {"1": FightResult("0:1", 0, 10)})
        before = deepcopy([state.pool("Pool 01"), state.pool(friend)])
        state.recreate_regular_pools()
        self.assertEqual(state.pools[:2], before)
        self.assertEqual(state.pools[2].id, "Pool 02")
        assigned = [pid for p in state.pools if not p.is_friendship for pid in p.members]
        self.assertEqual(len(assigned), len(set(assigned)))
        self.assertEqual(set(assigned), {p.id for p in state.participants})
        self.assertEqual(Tournament.from_dict(state.to_dict()), state)

    def test_repeated_replanning_reuses_numbers(self):
        state = demo(10)
        state.age_classes = [AgeClass("Alle", list(range(2000, 2030)), True)]
        state.next_pool_number = 900
        state.recreate_regular_pools()
        expected = [pool.id for pool in state.pools]
        self.assertEqual(expected, [f"Pool {number:02}" for number in range(1, len(expected) + 1)])
        state.recreate_regular_pools()
        self.assertEqual([pool.id for pool in state.pools], expected)

    def test_start_class_warnings_follow_current_configuration(self):
        state = Tournament(children([20000, 20000], genders=["M", "F"]), [],
                           age_classes=[AgeClass("U11", [2016], True), AgeClass("U13", [2016], True)])
        state.recreate_regular_pools()
        pool = state.pools[0]
        self.assertEqual(pool.age_class, "U11")
        state.age_classes[0].mixed = False
        self.assertTrue(any("Mädchen/Jungen" in s for s in state.pool_warnings(pool.id)))
        state.age_classes.pop(0)
        self.assertTrue(any("Startklasse U11" in s for s in state.pool_warnings(pool.id)))
        self.assertEqual(pool.age_class, "U11")

    def test_v1_migration_does_not_guess_class_and_unknown_versions_fail(self):
        state = demo(10)
        payload = state.to_dict()
        payload["schema_version"] = 1
        for pool in payload["pools"]:
            del pool["age_class"]
        migrated = Tournament.from_dict(payload)
        self.assertTrue(all(not p.age_class for p in migrated.pools))
        self.assertEqual(migrated.to_dict()["schema_version"], 8)
        with self.assertRaises(RuleError):
            Tournament.from_dict(payload | {"schema_version": 9})

    def test_v7_migration_defaults_to_balanced_without_changing_paper_stand(self):
        state = demo(10)
        state.participants[0].assignment_preference = "heavier"
        payload = state.to_dict()
        self.assertEqual(Tournament.from_dict(payload), state)
        for child in payload["participants"]:
            child.pop("assignment_preference")
        migrated = Tournament.from_dict(payload | {"schema_version": 7})
        self.assertTrue(all(child.assignment_preference == "balanced" for child in migrated.participants))
        self.assertEqual(migrated.pools, state.pools)

    def test_deterministic_after_input_reordering(self):
        people = children([20000] * 8, [2017, 2016, 2016, 2015] * 2)
        classes = [AgeClass("U11", [2016, 2017]), AgeClass("U13", [2015, 2016])]
        expected = plan_pools(people, classes)
        self.assertEqual(plan_pools(list(reversed(people)), list(reversed(classes))), expected)

    def test_random_small_cases_match_independent_partition_oracle(self):
        rng = random.Random(2718)
        for case in range(160):
            n = rng.randrange(2, 9)
            people = children([rng.randrange(180, 241) * 100 for _ in range(n)],
                              [rng.choice([2015, 2016, 2017]) for _ in range(n)],
                              [rng.choice(["M", "F"]) for _ in range(n)])
            classes = ([AgeClass("Alle", [2015, 2016, 2017], True)] if case % 2 else
                       [AgeClass("U11", [2016, 2017], bool(case % 3)),
                        AgeClass("U13", [2015, 2016], bool(case % 5))])
            groups, _ = plan_pools(people, classes)
            with self.subTest(case=case):
                self.assertEqual(score(groups, people), exhaustive_score(people, classes))

    def test_solver_limit_and_missing_configuration_do_not_mutate_state(self):
        state = demo(10)
        before = state.to_dict()
        with self.assertRaises(RuleError):
            state.recreate_regular_pools()
        self.assertEqual(state.to_dict(), before)
        state.age_classes = suggested_classes(2026)
        state.participants[0].assignment_preference = "heavier"
        before = state.to_dict()
        def limited_plan(people, classes, *, time_limit=None, **options):
            return plan_pools(people, classes, time_limit=0, **options)

        with patch("stadtmeisterschaft.pool_planning.plan_pools", side_effect=limited_plan):
            with self.assertRaises(RuleError):
                state.recreate_regular_pools()
        self.assertEqual(state.to_dict(), before)
        with self.assertRaises(RuleError):
            plan_pools(children([20000, 20000]), [AgeClass("U11", [2016])], time_limit=0)

    def test_development_sizes_and_dense_hundred(self):
        for count in [10, 40, 100]:
            state = demo(count)
            state.age_classes = suggested_classes(2026)
            state.recreate_regular_pools()
            state.validate()
            for pool in state.pools:
                self.assertTrue(pool.age_class)
                self.assertFalse([w for w in state.pool_warnings(pool.id) if "Einzelpool" not in w])
        groups, _ = plan_pools(children([20000 + (i % 10) * 100 for i in range(100)]), [AgeClass("U11", [2016])])
        self.assertEqual(len(groups), 20)
        self.assertTrue(all(len(g.members) == 5 for g in groups))

    def test_dense_hundred_with_mixed_preferences(self):
        people = children([20000 + (i % 10) * 100 for i in range(100)])
        for i, child in enumerate(people):
            child.assignment_preference = ("balanced", "lighter", "heavier")[i % 3]
        groups, missing = plan_pools(people, [AgeClass("U11", [2016]), AgeClass("U13", [2016])])
        self.assertEqual(missing, [])
        self.assertEqual(len(groups), 20)
        self.assertTrue(all(len(g.members) == 5 for g in groups))
        self.assertCountEqual([pid for g in groups for pid in g.members], [p.id for p in people])
        fulfilled = 0
        preferred_class_count = 0
        for group in groups:
            members = [people[int(pid)] for pid in group.members]
            for person in members:
                others = [p.weight_grams for p in members if person.id != p.id]
                mean = Fraction(sum(others), len(others))
                fulfilled += (person.assignment_preference == "lighter" and mean < person.weight_grams
                              or person.assignment_preference == "heavier" and mean > person.weight_grams)
                preferred_class_count += (person.assignment_preference == "lighter" and group.age_class == "U11"
                                          or person.assignment_preference == "heavier" and group.age_class == "U13")
        # Alle Wünsche außer den unmöglichen Richtungen an den Gewichtsgrenzen.
        self.assertEqual(fulfilled, 60)
        self.assertEqual(preferred_class_count, 66)

    def test_many_distinct_weights_skip_dense_pattern_enumeration(self):
        people = children([100000 + i * 100 for i in range(100)])
        people[0].assignment_preference = "heavier"
        with patch("stadtmeisterschaft.pool_planning.combinations_with_replacement",
                   side_effect=AssertionError("too many patterns")):
            with self.assertRaises(RuleError):
                plan_pools(people, [AgeClass("U11", [2016])], time_limit=0)


class PlanningUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_wish_preview_can_be_cancelled_or_applied_and_updates_indicators(self):
        root = Path(__file__).resolve().parents[1] / "tmp" / "tests"
        root.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=root) as folder:
            people, classes = wish_case()
            state = Tournament(people, [], age_classes=classes)
            state.recreate_regular_pools()
            Store(Path(folder)).save(state)
            window = demo_window(Path(folder))
            try:
                before = Store(Path(folder)).load()
                seen = []

                def row_text(pid):
                    return next(items.item(index).text() for pool in window.state.pools if pid in pool.members
                                for items in [window.lists[pool.id]]
                                for index in range(items.count())
                                if items.item(index).text().startswith(f"Kind {pid}"))

                def choose_preview(accept):
                    dialog = self.app.activeModalWidget()
                    buttons = {button.text(): button for button in dialog.findChildren(QPushButton)}
                    panel = dialog.findChild(QPlainTextEdit)
                    seen.append(panel.toPlainText() if panel else "")
                    buttons["Wunschvariante übernehmen" if accept else "Abbrechen"].click()

                def open_preview(accept):
                    dialog = self.app.activeModalWidget()
                    button = next(b for b in dialog.findChildren(QPushButton) if b.text() == "Wunschvariante prüfen")
                    QTimer.singleShot(0, lambda: choose_preview(accept))
                    button.click()

                self.assertIn("−", row_text("5"))
                self.assertIn("+", row_text("4"))
                self.assertIn("Wunsch offen", row_text("5"))
                QTimer.singleShot(0, lambda: open_preview(False))
                self.assertFalse(window.recreate_regular_pools())
                self.assertEqual(Store(Path(folder)).load(), before)
                self.assertIn("Geänderte Gruppen in der Wunschvariante", seen[-1])
                QTimer.singleShot(0, lambda: open_preview(True))
                self.assertTrue(window.recreate_regular_pools())
                self.assertEqual(len(window.state.pools), 3)
                self.assertNotIn("Wunsch offen", row_text("5"))
                self.assertNotIn("Wunsch offen", row_text("4"))
                self.assertEqual(Store(Path(folder)).load(), window.state)
            finally:
                window.close()

    def test_assignment_preference_edit_cancel_restart_and_paper_stand(self):
        root = Path(__file__).resolve().parents[1] / "tmp" / "tests"
        root.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=root) as folder:
            window = demo_window(Path(folder), 10)
            try:
                items = window.lists["Pool 01"]
                pid = window.state.pool("Pool 01").members[0]
                paper_content = window.state.pool_print_content("Pool 01")
                revision = window.state.pool("Pool 01").print_revision
                button = next(b for b in window.findChildren(QPushButton) if b.text() == "Zuordnungswunsch ändern")
                items.setCurrentRow(0)
                def choose_preference(label, accept):
                    dialog = self.app.activeModalWidget()
                    dialog.setTextValue(label)
                    (dialog.accept if accept else dialog.reject)()

                QTimer.singleShot(0, lambda: choose_preference("Eher schwerere Gegner", False))
                button.click()
                self.assertEqual(window.state.participant(pid).assignment_preference, "balanced")
                QTimer.singleShot(0, lambda: choose_preference("Eher leichtere Gegner", True))
                button.click()
                self.assertEqual(window.state.participant(pid).assignment_preference, "lighter")
                self.assertIn("Eher leichtere Gegner", items.item(0).toolTip())
                self.assertEqual(window.state.pool_print_content("Pool 01"), paper_content)
                self.assertEqual(window.state.pool("Pool 01").print_revision, revision)
                self.assertEqual(Store(Path(folder)).load().participant(pid).assignment_preference, "lighter")
            finally:
                window.close()

    def test_cancel_failure_success_and_restart(self):
        root = Path(__file__).resolve().parents[1] / "tmp" / "tests"
        root.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=root) as folder:
            window = demo_window(Path(folder), 10)
            self.addCleanup(window.close)
            self.assertFalse(window.recreate_regular_pools())
            window.change(lambda s: s.configure(s.name, s.event_date, suggested_classes(2026)), "Klassen")
            before = window.state.to_dict()
            with patch.object(QMessageBox, "exec", return_value=QMessageBox.StandardButton.No):
                self.assertFalse(window.recreate_regular_pools())
            self.assertEqual(window.state.to_dict(), before)
            with patch.object(QMessageBox, "exec", return_value=QMessageBox.StandardButton.Yes):
                with patch.object(window.store, "save", side_effect=OSError("Datenträger voll")):
                    self.assertFalse(window.recreate_regular_pools())
                self.assertEqual(window.state.to_dict(), before)
                self.assertEqual(Store(Path(folder)).load().to_dict(), before)
                window.recreate_button.click()
            self.assertTrue(window.recreate_button.isEnabled())
            self.assertIsNone(QApplication.overrideCursor())
            saved = Store(Path(folder)).load()
            self.assertEqual(saved, window.state)
            self.assertTrue(any("Wertung nach" in label.text() for label in window.pool_details.values()))
            self.assertTrue(any("Keine passende Altersklasse" in window.lists[""].item(i).text()
                                for i in range(window.lists[""].count())))
            window.close()


if __name__ == "__main__":
    unittest.main()
