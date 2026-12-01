"""Vorschau der automatischen Einteilung mit stärker gewichteten Wünschen."""
from PySide6.QtWidgets import QDialog, QDialogButtonBox, QLabel, QPlainTextEdit, QVBoxLayout

from stadtmeisterschaft.domain import minimum_scheduled_fights
from stadtmeisterschaft.pool_planning import weight_match_ids


class PoolPlanPreview(QDialog):
    def __init__(self, parent, participants, standard, alternative):
        super().__init__(parent)
        self.setWindowTitle("Vorschau der Wunscheinteilung")
        self.resize(680, 460)
        self.selected_plan = None
        layout = QVBoxLayout(self)
        people = {person.id: person for person in participants}
        total_wishes = sum(people[pid].assignment_preference != "balanced"
                           for pool in standard for pid in pool.members)

        def summary(groups, matched):
            sizes = [len(pool.members) for pool in groups]
            fights = sum(map(minimum_scheduled_fights, sizes))
            return (f"{len(groups)} Pools · {sizes.count(1)} Einzelpools · "
                    f"{len(matched)} von {total_wishes} Gewichtswünschen erfüllt · mindestens {fights} Kämpfe")

        standard_matches = weight_match_ids(standard, people)
        standard_text = summary(standard, standard_matches)
        if alternative is None:
            label = QLabel("Mit höchstens einem zusätzlichen Pool lassen sich keine weiteren Gewichtswünsche erfüllen.\n\n"
                           f"Standardeinteilung\n{standard_text}")
        else:
            alternative_matches = weight_match_ids(alternative, people)
            label = QLabel(f"Standardeinteilung\n{standard_text}\n\n"
                           f"Wunschvariante\n{summary(alternative, alternative_matches)}")
        label.setWordWrap(True)
        layout.addWidget(label)
        scope = QLabel("Die Zahlen gelten für neu planbare Kinder. Im Zweierpool kann ein dritter Kampf dazukommen.")
        scope.setWordWrap(True)
        layout.addWidget(scope)
        if alternative is not None:
            changes = QPlainTextEdit()
            changes.setAccessibleName("Geänderte Gruppen")
            changes.setReadOnly(True)

            def changed_groups(plan, other):
                other_groups = {(pool.age_class, frozenset(pool.members)) for pool in other}
                return "\n".join(f"{pool.age_class} · " + ", ".join(people[pid].name for pid in pool.members)
                                 for pool in plan if (pool.age_class, frozenset(pool.members)) not in other_groups)

            def names(ids):
                return ", ".join(sorted(people[pid].name for pid in ids))

            new_open = standard_matches - alternative_matches
            wish_changes = "Zusätzlich erfüllt · " + names(alternative_matches - standard_matches)
            if new_open:
                wish_changes += "\nJetzt offen · " + names(new_open)
            changes.setPlainText(
                f"{wish_changes}\n\n"
                f"Geänderte Gruppen in der Standardeinteilung\n{changed_groups(standard, alternative)}\n\n"
                f"Geänderte Gruppen in der Wunschvariante\n{changed_groups(alternative, standard)}")
            layout.addWidget(changes)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("Abbrechen")
        buttons.rejected.connect(self.reject)
        self.add_plan_button(buttons, "Standardeinteilung übernehmen", standard)
        if alternative is not None:
            self.add_plan_button(buttons, "Wunschvariante übernehmen", alternative)
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setDefault(True)
        layout.addWidget(buttons)

    def add_plan_button(self, buttons, text, plan):
        button = buttons.addButton(text, QDialogButtonBox.ButtonRole.ActionRole)
        button.clicked.connect(lambda: self.use_plan(plan))

    def use_plan(self, plan):
        self.selected_plan = plan
        self.accept()
