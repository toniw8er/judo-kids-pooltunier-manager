"""Eine Poolseite für Namen, Begegnungen und gespeicherte Ergebniseingaben."""
from dataclasses import replace

from PySide6.QtCore import QRegularExpression, Qt

from PySide6.QtWidgets import (
    QComboBox, QDialog, QDialogButtonBox, QFormLayout, QGridLayout, QHBoxLayout, QLabel,
    QLineEdit, QMenuBar, QMessageBox, QPushButton, QScrollArea, QVBoxLayout, QWidget,
    QAbstractItemView, QHeaderView, QTableWidget, QTableWidgetItem,
)
from PySide6.QtGui import QColor, QRegularExpressionValidator

from stadtmeisterschaft.domain import (FightResult, MAX_REPORTED_SCORE, NORMAL_SCORES, RESULT_REASONS, RuleError,
                                       SCORING_CHOICES, injury_score, walkover_score)
from .bookmarks import ParticipantSummary, install_bookmark_menu, show_bookmark_menu, update_button
from .planning_details import (FriendshipLinks, PlanningWarnings, pair_member_notes, participant_planning_text,
                               friendship_pools, pool_planning_notes, weight_comparison, weight_text)
from .window_layout import add_window_actions, resize_to_screen


class PoolPage(QDialog):
    def __init__(self, window, pool_id: str):
        super().__init__(window)
        self.main_window = window
        self.pool_id = pool_id
        self.next_pool_id = None
        install_bookmark_menu(self, window, "pool", pool_id, lambda: self.edit_bookmark("pool", pool_id))
        pool = window.state.pool(pool_id)
        self.setWindowTitle(pool.display_name)
        self.setWindowFlag(Qt.WindowType.WindowMaximizeButtonHint)
        self.setStyleSheet("QLabel { font-size: 13px; } QComboBox { min-width: 0px; } "
                          "QComboBox:disabled { color: #555555; background: #e4e4e4; }")
        dialog_layout = QVBoxLayout(self)
        menu_bar = QMenuBar(self)
        dialog_layout.setMenuBar(menu_bar)
        add_window_actions(self, menu_bar)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setAccessibleName("Poolinhalt")
        content = QWidget()
        layout = QVBoxLayout(content)
        self.scroll.setWidget(content)
        dialog_layout.addWidget(self.scroll, 1)
        self.heading = QLabel(("Freundschaftskampf · " if pool.is_friendship else "") + pool.display_name)
        self.heading.setWordWrap(True)
        self.heading.setStyleSheet("font-size: 22px; font-weight: 700;")
        heading_row = QHBoxLayout()
        heading_row.addWidget(self.heading, 1)
        self.bookmark_button = QPushButton()
        self.bookmark_button.clicked.connect(lambda: self.edit_bookmark("pool", self.pool_id))
        heading_row.addWidget(self.bookmark_button)
        layout.addLayout(heading_row)
        context = QLabel(window.event_label.text())
        context.setWordWrap(True)
        layout.addWidget(context)
        self.class_note = QLabel()
        self.class_note.setTextFormat(Qt.TextFormat.PlainText)
        self.class_note.setWordWrap(True)
        layout.addWidget(self.class_note)
        self.scoring_choice = QComboBox()
        self.scoring_choice.setObjectName("pool-scoring")
        for key, label in SCORING_CHOICES.items():
            self.scoring_choice.addItem(label, key)
        self.scoring_choice.setCurrentIndex(self.scoring_choice.findData(pool.scoring_choice))
        self.start_classes = {}
        self.scoring_settings = QWidget()
        scoring_form = QFormLayout(self.scoring_settings)
        scoring_form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        scoring_form.addRow("Wertungssystem", self.scoring_choice)
        for pid in pool.members:
            choice = QComboBox()
            choice.setObjectName(f"start-class-{pid}")
            resolved = window.state.participation_class(pool, pid)
            default = f"{resolved.name} (aus Zuordnung)" if resolved and pid not in pool.start_classes else "Aus Zuordnung"
            choice.addItem(default, "")
            for age_class in window.state.eligible_start_classes(pid):
                choice.addItem(age_class.name, age_class.name)
            selected = window.state.stored_start_class(pool, pid)
            if selected and choice.findData(selected) < 0:
                choice.addItem(f"{selected} (Zuordnung prüfen)", selected)
            choice.setCurrentIndex(choice.findData(selected))
            scoring_form.addRow(window.state.participant(pid).name, choice)
            self.start_classes[pid] = choice
        self.scoring_button = QPushButton("Startklassen und Wertung")
        self.scoring_button.setCheckable(True)
        self.scoring_button.toggled.connect(self.scoring_settings.setVisible)
        self.scoring_settings.hide()
        layout.addWidget(self.scoring_button)
        layout.addWidget(self.scoring_settings)
        self.members_context = ParticipantSummary(window, lambda pid: self.edit_bookmark("participant", pid))
        layout.addWidget(self.members_context)
        self.friendship_links = FriendshipLinks()
        self.friendship_links.activated.connect(self.open_related_pool)
        layout.addWidget(self.friendship_links)
        name_row = QHBoxLayout()
        name_row.addWidget(QLabel("Optionaler Poolname:"))
        self.pool_name = QLineEdit(pool.name)
        self.pool_name.setPlaceholderText("z. B. U11 – Gruppe A; leer lassen für die Poolnummer")
        name_row.addWidget(self.pool_name, 1)
        layout.addLayout(name_row)
        mat_row = QHBoxLayout()
        mat_row.addWidget(QLabel("Matte (optional):"))
        self.pool_mat = QLineEdit(pool.mat)
        self.pool_mat.setPlaceholderText("z. B. 1 oder Halle A; jederzeit änderbar")
        mat_row.addWidget(self.pool_mat, 1)
        layout.addLayout(mat_row)
        self.friendship_button = QPushButton("Freundschaftspartner suchen")
        self.friendship_button.setVisible(pool.is_friendship or len(pool.members) == 1)
        self.friendship_button.clicked.connect(self.search_friendship)
        layout.addWidget(self.friendship_button)
        status_row = QHBoxLayout()
        self.participant_choice = QComboBox()
        self.participant_choice.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.participant_choice.setMinimumContentsLength(18)
        for pid in pool.members:
            person = window.state.participant(pid)
            self.participant_choice.addItem(person.name, pid)
        status_row.addWidget(self.participant_choice, 1)
        self.participant_choice.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.participant_choice.customContextMenuRequested.connect(self.participant_menu)
        for label, status in [("Rückzug festlegen", "withdrawn"), ("Disqualifizieren", "disqualified")]:
            button = QPushButton(label)
            button.setEnabled(bool(pool.members))
            button.clicked.connect(lambda checked=False, current=status: self.set_status(current))
            status_row.addWidget(button)
        layout.addLayout(status_row)
        self.pool_note = QLabel()
        self.pool_note.setWordWrap(True)
        layout.addWidget(self.pool_note)
        self.warnings = PlanningWarnings()
        layout.addWidget(self.warnings)
        legend = QLabel("Ausgang 1:0 = Erstgenannte/r gewinnt · 0:1 = Zweitgenannte/r gewinnt · 0:0 = Unentschieden")
        legend.setWordWrap(True)
        layout.addWidget(legend)

        fights = QWidget()
        grid = QGridLayout(fights)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(6)
        self.score_headings = []
        for column, label in enumerate(["Nr.", "Erstgenannte/r", "", "Zweitgenannte/r",
                                        "Ausgang 1. : 2.", "UB 1.", "", "UB 2.", "Ergebnisgrund"]):
            heading = QLabel(label)
            heading.setStyleSheet("font-weight: 700;")
            grid.addWidget(heading, 0, column)
            if column in (5, 7):
                self.score_headings.append(heading)
        grid.setColumnStretch(1, 1)
        grid.setColumnStretch(3, 1)
        self.editors = []
        self.reason_editors = []
        self.name_labels = []
        for number, (first, second) in enumerate(pool.fight_order, 1):
            grid.addWidget(QLabel(str(number)), number, 0)
            for column, position, opponent in [(1, first, second), (3, second, first)]:
                pid = pool.members[position - 1]
                name = QLabel()
                name.setTextFormat(Qt.TextFormat.PlainText)
                name.setWordWrap(True)
                install_bookmark_menu(name, window, "participant", pid,
                                      lambda current=pid: self.edit_bookmark("participant", current))
                grid.addWidget(name, number, column)
                self.name_labels.append((name, pid, pool.members[opponent - 1]))
            grid.addWidget(QLabel("–"), number, 2)
            outcome = self._choice(["1:0", "0:1", "0:0"])
            outcome.setObjectName(f"outcome-{number}")
            outcome.setMinimumWidth(80)
            first_ub = self._choice(NORMAL_SCORES)
            second_ub = self._choice(NORMAL_SCORES)
            for combo in (first_ub, second_ub):
                combo.setMinimumWidth(55)
            first_ub.setObjectName(f"first-ub-{number}")
            second_ub.setObjectName(f"second-ub-{number}")
            grid.addWidget(outcome, number, 4)
            grid.addWidget(first_ub, number, 5)
            grid.addWidget(QLabel(":"), number, 6)
            grid.addWidget(second_ub, number, 7)
            grid.setRowMinimumHeight(number, 40)
            self.editors.append((outcome, first_ub, second_ub))
            reason = QComboBox()
            for key, label in RESULT_REASONS.items():
                reason.addItem(label, key)
            grid.addWidget(reason, number, 8)
            self.reason_editors.append(reason)
        if not self.editors:
            note = QLabel("Für diesen Pool ist noch keine Begegnung vorgesehen. Kinder über die Übersicht zuordnen.")
            note.setWordWrap(True)
            grid.addWidget(note, 1, 0, 1, 8)
        layout.addWidget(fights)
        self.score_warning = QLabel()
        self.score_warning.setWordWrap(True)
        self.score_warning.setStyleSheet("color: #985000;")
        layout.addWidget(self.score_warning)
        self.editing_system = "normal"

        self.evaluation_label = QLabel()
        self.evaluation_label.setWordWrap(True)
        layout.addWidget(self.evaluation_label)
        self.standings = QTableWidget(len(pool.members), 7)
        self.standings.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.standings.customContextMenuRequested.connect(self.standings_menu)
        self.standings.setStyleSheet("QTableWidget { font-size: 13px; } QHeaderView::section { font-size: 12px; }")
        self.standings.setHorizontalHeaderLabels(["Name", "Pkt.", "Siege", "UB +", "UB −", "Diff.", "Platz"])
        self.standings.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.standings.verticalHeader().hide()
        self.standings.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.standings.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.standings.setFixedHeight(30 + 28 * len(pool.members))
        layout.addWidget(self.standings)

        explanation = QLabel("Vollständige Begegnungen über „Ergebnisse speichern“ übernehmen. "
                             "Leere Felder bedeuten noch kein Ergebnis. Auswertung und Ausgabe verwenden den gespeicherten Stand.")
        explanation.setWordWrap(True)
        layout.addWidget(explanation)
        layout.addStretch()
        self.message = QLabel()
        self.message.setWordWrap(True)
        dialog_layout.addWidget(self.message)
        actions = QHBoxLayout()
        self.start_button = QPushButton()
        self.start_button.clicked.connect(self.toggle_start)
        actions.addWidget(self.start_button)
        self.delete_button = QPushButton("Pool löschen")
        self.delete_button.clicked.connect(self.delete_pool)
        self.delete_button.setEnabled(not pool.started)
        self.delete_button.setToolTip("Gestartete Pools bleiben geschützt. Teilnehmerdaten werden nicht gelöscht.")
        actions.addWidget(self.delete_button)
        self.complete_button = QPushButton("Pool abschließen")
        self.complete_button.clicked.connect(lambda: self.save(complete=True))
        actions.addWidget(self.complete_button)
        for label, callback in [("PDF exportieren", self.export_pdf), ("Druckvorschau", self.preview)]:
            button = QPushButton(label)
            button.clicked.connect(callback)
            actions.addWidget(button)
        actions.addStretch()
        dialog_layout.addLayout(actions)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Close)
        buttons.button(QDialogButtonBox.StandardButton.Save).setText("Ergebnisse speichern")
        buttons.button(QDialogButtonBox.StandardButton.Save).clicked.connect(self.save)
        buttons.button(QDialogButtonBox.StandardButton.Close).setText("Zur Übersicht")
        buttons.rejected.connect(self.reject)
        dialog_layout.addWidget(buttons)
        self._refresh_scoring()
        self._load_results()
        self.scoring_choice.currentIndexChanged.connect(self._refresh_scoring)
        for combo in self.start_classes.values():
            combo.currentIndexChanged.connect(self._refresh_scoring)
        for index, (row, reason) in enumerate(zip(self.editors, self.reason_editors)):
            row[0].currentIndexChanged.connect(lambda _, current=index: self._prefill_special_result(current))
            reason.currentIndexChanged.connect(lambda _, current=index: self._prefill_special_result(current))
            for combo in row[1:]:
                combo.currentTextChanged.connect(self._refresh_score_warning)
        self._saved_signature = self._signature()
        self._refresh_note()
        resize_to_screen(self, 1100, 850, screen=window.screen())

    def edit_bookmark(self, kind, entity_id):
        self.main_window.edit_bookmark(kind, entity_id, self)
        self._refresh_note()

    def participant_menu(self, point):
        pid = self.participant_choice.currentData()
        if pid:
            show_bookmark_menu(self.participant_choice, self.participant_choice.mapToGlobal(point),
                               self.main_window, "participant", pid,
                               lambda: self.edit_bookmark("participant", pid))

    def standings_menu(self, point):
        row = self.standings.rowAt(point.y())
        if row >= 0:
            pid = self.main_window.state.pool(self.pool_id).members[row]
            show_bookmark_menu(self.standings, self.standings.viewport().mapToGlobal(point),
                               self.main_window, "participant", pid,
                               lambda: self.edit_bookmark("participant", pid))

    @staticmethod
    def _choice(values):
        combo = QComboBox()
        combo.addItem("—", None)
        for value in values:
            combo.addItem(str(value), value)
        return combo

    @staticmethod
    def _score_value(combo):
        if not combo.isEditable():
            return combo.currentData()
        value = combo.currentText().strip()
        if not value or value == "—":
            return None
        try:
            return int(value)
        except ValueError:
            raise RuleError("Bitte eine gültige ganze Wertungszahl eingeben.") from None

    @staticmethod
    def _set_score(combo, value):
        if combo.isEditable():
            combo.setEditText("" if value is None else str(value))
        else:
            if value is not None and combo.findData(value) < 0:
                combo.addItem(str(value), value)
            combo.setCurrentIndex(combo.findData(value))

    def _scoring_selection(self):
        pool = self.main_window.state.pool(self.pool_id)
        if pool.scoring_lock and pool.started:
            return pool.scoring_choice, pool.start_classes.copy()
        return self.scoring_choice.currentData(), {
            pid: combo.currentData() for pid, combo in self.start_classes.items() if combo.currentData()
        }

    def _refresh_scoring(self):
        state = self.main_window.state
        pool = state.pool(self.pool_id)
        choice, classes = self._scoring_selection()
        candidate = replace(pool, scoring_choice=choice, start_classes=classes)
        scoring, _ = state.pool_scoring(candidate)
        self.class_note.setText(state.pool_class_note(self.pool_id, preview=candidate))
        self.class_note.setVisible(bool(self.class_note.text()))
        self.scoring_choice.setEnabled(pool.scoring_lock is None)
        for combo in self.start_classes.values():
            combo.setEnabled(not pool.started)
        system = scoring.system if scoring else "normal"
        if system != self.editing_system:
            self.editing_system = system
            for number, heading in enumerate(self.score_headings, 1):
                heading.setText(f"Wertung {number}." if system == "eight" else f"UB {number}.")
            for row in self.editors:
                for combo in row[1:]:
                    value = self._score_value(combo)
                    combo.blockSignals(True)
                    combo.clear()
                    combo.addItem("—", None)
                    combo.setEditable(system == "eight")
                    if combo.isEditable():
                        combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
                        digits = len(str(MAX_REPORTED_SCORE))
                        digits_only = QRegularExpression("[0-9]{0," + str(digits) + "}")
                        combo.setValidator(QRegularExpressionValidator(digits_only, combo))
                        combo.lineEdit().setPlaceholderText("—")
                        combo.lineEdit().setMaxLength(digits)
                    for score in range(9) if system == "eight" else NORMAL_SCORES:
                        combo.addItem(str(score), score)
                    self._set_score(combo, value)
                    combo.blockSignals(False)
        headings = ["Name", "Pkt.", "Siege", "Wertung +" if system == "eight" else "UB +",
                    "Wertung −" if system == "eight" else "UB −", "Diff.", "Platz"]
        self.standings.setHorizontalHeaderLabels(headings)
        for row, reason in zip(self.editors, self.reason_editors):
            auto_result = reason.currentData() in {"withdrawal", "both_withdrawn", "disqualification", "both_disqualified"}
            for combo in (*row, reason):
                combo.setEnabled(scoring is not None and not auto_result)
        self._refresh_score_warning()

    def _refresh_score_warning(self):
        unusual = []
        if self.editing_system == "eight":
            for number, (_, first, second) in enumerate(self.editors, 1):
                if any((self._score_value(combo) or 0) > 8 for combo in (first, second)):
                    unusual.append(str(number))
        self.score_warning.setVisible(bool(unusual))
        self.score_warning.setText("Gemeldete Wertung über 8 bitte prüfen · Kampf " + ", ".join(unusual) if unusual else "")

    def _prefill_special_result(self, index):
        outcome, first, second = self.editors[index]
        reason = self.reason_editors[index].currentData()
        if reason not in {"injury", "nonattendance"} or outcome.currentData() not in {"1:0", "0:1"}:
            return
        winner, loser = (first, second) if outcome.currentData() == "1:0" else (second, first)
        if self._score_value(winner) is None:
            value = injury_score(self.editing_system) if reason == "injury" else walkover_score(self.editing_system)
            self._set_score(winner, value)
        if reason == "nonattendance" and self._score_value(loser) is None:
            self._set_score(loser, 0)

    def _signature(self):
        return (self._scoring_selection(), self.pool_name.text(), self.pool_mat.text(),
                tuple((outcome.currentData(), self._score_value(first), self._score_value(second))
                      for outcome, first, second in self.editors),
                tuple(combo.currentData() for combo in self.reason_editors))

    def _load_results(self):
        state = self.main_window.state
        pool = state.pool(self.pool_id)
        scoring, _ = state.pool_scoring(pool)
        for number, ((a, b), editors, reason) in enumerate(zip(pool.fight_order, self.editors, self.reason_editors), 1):
            result = pool.results.get(str(number))
            locked = scoring is None or bool(result and result.automatic) or any(
                state.participant(pool.members[pos - 1]).disqualified for pos in (a, b))
            outcome, first, second = editors
            for combo in (*editors, reason):
                combo.blockSignals(True)
                combo.setEnabled(not locked)
            outcome.setCurrentIndex(outcome.findData(result.outcome if result else None))
            self._set_score(first, result.first if result else None)
            self._set_score(second, result.second if result else None)
            reason.setCurrentIndex(reason.findData(result.reason if result else "played"))
            for combo in (*editors, reason):
                combo.blockSignals(False)
            for index in range(reason.count()):
                reason.model().item(index).setEnabled(reason.itemData(index) in {"played", "injury", "nonattendance"})
        self._refresh_score_warning()

    def _refresh_participant_labels(self):
        state = self.main_window.state
        pool = state.pool(self.pool_id)
        for label, pid, opponent in self.name_labels:
            person = state.participant(pid)
            notes = pair_member_notes(state, pool.id, pid, opponent)
            text = (person.name + " · " + weight_text(person.weight_grams)
                    + (" · " + person.status_label if person.withdrawn or person.disqualified else "")
                    + (" · Hinweis" if notes else ""))
            label.setText(text)
            other = state.participant(opponent)
            label.setToolTip(f"zu {other.name}: " + weight_comparison(person.weight_grams, other.weight_grams)
                             + ("\n" + "\n".join(notes) if notes else ""))
            if person.bookmark is not None:
                label.setToolTip("Lesezeichen: " + person.bookmark + "\n" + label.toolTip())
            label.setStyleSheet("color: #985000;" if notes else "")
            if person.disqualified:
                label.setStyleSheet("color: #666666; background: #e4e4e4; padding: 4px;")

    def _refresh_note(self):
        state = self.main_window.state
        pool = state.pool(self.pool_id)
        self._refresh_participant_labels()
        update_button(self.bookmark_button, pool.bookmark)
        self.members_context.set_entries([(pid, participant_planning_text(state, pid, pool)) for pid in pool.members])
        self.friendship_links.refresh(state, self.pool_id)
        self.warnings.set_notes(pool_planning_notes(state, self.pool_id))
        self.friendship_button.setEnabled(self.main_window.state.friendship_search_available(self.pool_id))
        self.friendship_button.setToolTip("Für ungestartete Einzelpools und Freundschaftspools mit 1–4 Kindern.")
        self.delete_button.setEnabled(not pool.started)
        self.start_button.setText("Start zurücknehmen" if pool.started else "Pool starten")
        self.start_button.setEnabled(not pool.results)
        self.start_button.setToolTip(
            "Der Start lässt sich bei einem Pool ohne gespeicherte Ergebnisse zurücknehmen."
            if pool.started else "Schützt die Poolbesetzung bei der Neueinteilung."
        )
        text = ("Besetzung gesperrt: Der Pool wurde gestartet." if pool.started else
                "„Pool starten“ oder das erste gespeicherte Ergebnis sperrt die Poolbesetzung.")
        if len(pool.members) == 2:
            text += " Kampf 3 ist optional (zwei Siege derselben Person)." if pool.third_fight_optional else " Kampf 3 ist nur bei zwei Siegen derselben Person optional."
        self.pool_note.setText(text + f" · Papierstand {pool.print_revision}")
        self.complete_button.setEnabled(bool(pool.fight_order) and not pool.completed)
        evaluation_note = pool.evaluation_note
        if (not pool.is_friendship and len(pool.members) == 1
                and any(len(friend.members) >= 2 for friend in friendship_pools(state, pool.members[0]))):
            evaluation_note = "Regulärer Einzelpool · keine Platzierung"
        self.evaluation_label.setText("Auswertung · " + evaluation_note)
        rows, _ = self.main_window.state.evaluate_pool(self.pool_id)
        for index, row in enumerate(rows):
            person = self.main_window.state.participant(row.participant_id)
            values = [person.name + " · " + weight_text(person.weight_grams)
                      + (" · " + person.status_label if person.withdrawn or person.disqualified else ""),
                      row.points, row.wins, row.ub_for, row.ub_against, row.difference,
                      row.place if row.place is not None else "—"]
            for column, value in enumerate(values):
                self.standings.setItem(index, column, QTableWidgetItem(str(value)))
                if person.bookmark is not None:
                    self.standings.item(index, column).setToolTip("Lesezeichen: " + person.bookmark)
                if person.disqualified:
                    self.standings.item(index, column).setForeground(QColor("#666666"))
                    self.standings.item(index, column).setBackground(QColor("#e4e4e4"))
            self.standings.setRowHeight(index, 28)

    def toggle_start(self):
        started = not self.main_window.state.pool(self.pool_id).started
        choice, classes = self._scoring_selection()

        def apply(state):
            state.configure_pool_scoring(self.pool_id, choice, classes)
            state.set_pool_started(self.pool_id, started)

        saved = self.main_window.change(apply, "Pool gestartet." if started else "Poolstart zurückgenommen.")
        self.message.setText(self.main_window.message.text())
        if saved:
            pool = self.main_window.state.pool(self.pool_id)
            for pid, combo in self.start_classes.items():
                current = self.main_window.state.stored_start_class(pool, pid)
                index = combo.findData(current)
                if index >= 0:
                    combo.blockSignals(True)
                    combo.setCurrentIndex(index)
                    combo.blockSignals(False)
            self._refresh_scoring()
            self._saved_signature = (self._scoring_selection(), *self._saved_signature[1:])
            self._refresh_note()
        return saved

    def save(self, complete=False, *, status=None) -> bool:
        try:
            results = {}
            for number, (outcome, first, second) in enumerate(self.editors, 1):
                values = (outcome.currentData(), self._score_value(first), self._score_value(second))
                if all(value is None for value in values):
                    if self.reason_editors[number - 1].currentData() != "played":
                        raise RuleError(f"Kampf {number}: Bitte zum Ergebnisgrund auch das vollständige Ergebnis erfassen.")
                    continue
                if any(value is None for value in values):
                    raise RuleError(f"Kampf {number}: Bitte Ausgang und beide Unterbewertungen auswählen oder alle drei Felder leeren.")
                results[str(number)] = FightResult(*values, self.reason_editors[number - 1].currentData())
            def apply(state):
                pool = state.pool(self.pool_id)
                was_completed = pool.completed
                state.configure_pool_scoring(self.pool_id, *self._scoring_selection())
                state.save_pool(self.pool_id, self.pool_name.text(), results, mat=self.pool_mat.text())
                if status:
                    state.set_participant_status(*status)
                # Auch bei Statuswertungen zählt der Endzustand der gesamten Speicheraktion.
                if complete or (was_completed and pool.reopened and pool.ready_to_complete):
                    state.complete_pool(self.pool_id)

            saved = self.main_window.change(apply, "Pool abgeschlossen." if complete else "Poolname, Matte und Ergebnisse gespeichert.")
            self.message.setText(self.main_window.message.text())
            if not saved:
                return False
            pool = self.main_window.state.pool(self.pool_id)
            self.pool_name.setText(pool.name)
            self.pool_mat.setText(pool.mat)
            self.setWindowTitle(pool.display_name)
            self.heading.setText(("Freundschaftskampf · " if pool.is_friendship else "") + pool.display_name)
            self._refresh_scoring()
            self._load_results()
            self._saved_signature = self._signature()
            self._refresh_note()
            return True
        except RuleError as exc:
            self.message.setText(f"Nicht gespeichert: {exc}")
            return False

    def search_friendship(self):
        if self._signature() != self._saved_signature:
            self.message.setText("Bitte Änderungen zuerst speichern oder verwerfen, dann Freundschaftspartner suchen.")
            return
        from .friendship_search import FriendshipSearch

        dialog = FriendshipSearch(self.main_window, self.pool_id, parent=self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.next_pool_id = dialog.target_pool_id
            self.accept()

    def open_related_pool(self, pool_id):
        if self._signature() != self._saved_signature:
            self.message.setText("Bitte Änderungen zuerst speichern oder verwerfen, dann den Freundschaftspool öffnen.")
            return
        self.next_pool_id = pool_id
        self.accept()

    def set_status(self, status):
        pid = self.participant_choice.currentData()
        if pid is None or not self.main_window.confirm_participant_status(pid, status):
            return False
        return self.save(status=(pid, status))

    def _can_export(self):
        if self._signature() != self._saved_signature:
            self.message.setText("Bitte die Änderungen zuerst speichern. Die Ausgabe verwendet den gespeicherten Stand.")
            return False
        return True

    def export_pdf(self):
        if self._can_export():
            self.main_window.export_pdf(pool_id=self.pool_id)
            self.message.setText(self.main_window.message.text())

    def preview(self):
        if self._can_export():
            self.main_window.preview(pool_id=self.pool_id)

    def delete_pool(self):
        if self.main_window.delete_pool(self.pool_id):
            self.accept()
        else:
            self.message.setText(self.main_window.message.text())

    def reject(self):
        if self._signature() != self._saved_signature:
            question = QMessageBox(self)
            question.setWindowTitle("Ungespeicherte Änderungen")
            question.setText("Die Änderungen an diesem Pool sind noch nicht gespeichert.")
            question.setStandardButtons(QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Discard | QMessageBox.StandardButton.Cancel)
            question.setDefaultButton(QMessageBox.StandardButton.Cancel)
            question.button(QMessageBox.StandardButton.Save).setText("Speichern")
            question.button(QMessageBox.StandardButton.Discard).setText("Verwerfen")
            question.button(QMessageBox.StandardButton.Cancel).setText("Weiter bearbeiten")
            answer = question.exec()
            if answer not in {QMessageBox.StandardButton.Save, QMessageBox.StandardButton.Discard}:
                return
            if answer == QMessageBox.StandardButton.Save and not self.save():
                return
        super().reject()
