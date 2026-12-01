"""Turnierdaten und Fachregeln, unabhängig von Qt."""
from dataclasses import asdict, dataclass, field, replace
from datetime import date
from decimal import Decimal, InvalidOperation
import re
from uuid import uuid4


FIGHT_ORDER = {2: [(1, 2)] * 3, 3: [(1, 2), (1, 3), (2, 3)],
               4: [(1, 2), (3, 4), (1, 3), (2, 4), (1, 4), (2, 3)],
               5: [(1, 2), (3, 4), (1, 5), (2, 3), (4, 5),
                   (1, 3), (2, 5), (1, 4), (3, 5), (2, 4)]}


class RuleError(ValueError):
    """Eine Eingabe oder Aktion ist fachlich nicht zulässig."""


ASSIGNMENT_PREFERENCES = {
    "balanced": "Ausgewogen",
    "lighter": "Eher leichtere Gegner",
    "heavier": "Eher schwerere Gegner",
}


def opponent_direction(total: int, weight: int, size: int) -> str:
    """Vergleiche das eigene Gewicht mit dem Durchschnitt aller Gegner."""
    difference = total - weight * size
    return "lighter" if difference < 0 else "heavier" if difference > 0 else "balanced"


def minimum_scheduled_fights(size: int) -> int:
    return 2 if size == 2 else len(FIGHT_ORDER.get(size, ()))


@dataclass
class Participant:
    id: str
    first_name: str
    last_name: str
    club: str
    birth_year: int
    gender: str
    weight_grams: int
    withdrawn: bool = False
    disqualified: bool = False
    bookmark: str | None = None
    assignment_preference: str = "balanced"

    @property
    def name(self) -> str:
        return f"{self.first_name} {self.last_name}"

    @property
    def status_label(self) -> str:
        return "Disqualifiziert" if self.disqualified else "Zurückgezogen" if self.withdrawn else "Aktiv"


SCORING_LABELS = {"normal": "Normales System", "eight": "Acht-Punkte-System"}
SCORING_CHOICES = {"auto": "Automatisch", **SCORING_LABELS}
NORMAL_SCORES = (0, 5, 7, 10)
MAX_REPORTED_SCORE = 9999
SCORING_VERSION = 1


def walkover_score(system: str) -> int:
    return 8 if system == "eight" else 10


def injury_score(system: str) -> int:
    return 4 if system == "eight" else 10


RESULT_REASONS = {
    "played": "Ausgetragen", "injury": "Aufgabe / Verletzung",
    "nonattendance": "Nichtantritt", "withdrawal": "Rückzug",
    "both_withdrawn": "Beide zurückgezogen · ohne Punkte",
    "disqualification": "Disqualifikation",
    "both_disqualified": "Beide disqualifiziert · ohne Punkte",
}
AUTOMATIC_REASONS = {"withdrawal", "both_withdrawn", "disqualification", "both_disqualified"}


@dataclass
class FightResult:
    outcome: str
    first: int
    second: int
    reason: str = "played"

    @property
    def automatic(self) -> bool:
        return self.reason in AUTOMATIC_REASONS

    @property
    def zero_points(self) -> bool:
        return self.reason in {"both_withdrawn", "both_disqualified"}

    def validate(self, system: str = "normal") -> None:
        if self.reason not in RESULT_REASONS:
            raise RuleError("Unbekannter Ergebnisgrund.")
        if self.outcome not in {"1:0", "0:1", "0:0"}:
            raise RuleError("Als Ausgang bitte 1:0, 0:1 oder 0:0 auswählen.")
        scores = (self.first, self.second)
        if system == "eight":
            if any(type(value) is not int or not 0 <= value <= MAX_REPORTED_SCORE for value in scores):
                raise RuleError(f"Wertungen müssen ganze Zahlen zwischen 0 und {MAX_REPORTED_SCORE} sein.")
        elif any(type(value) is not int or value not in NORMAL_SCORES for value in scores):
            raise RuleError("Unterbewertungen müssen 0, 5, 7 oder 10 sein.")
        if self.zero_points:
            if (self.outcome, self.first, self.second) != ("0:0", 0, 0):
                raise RuleError("Bei beidseitigem Rückzug oder Disqualifikation müssen sämtliche Werte null sein.")
        elif self.reason != "played":
            if self.outcome == "0:0":
                raise RuleError("Für dieses Ergebnis muss ein Sieger gewählt werden.")
            winner, loser = scores if self.outcome == "1:0" else scores[::-1]
            score = walkover_score(system)
            if self.reason != "injury" and (winner, loser) != (score, 0):
                raise RuleError(f"Kampflose Siege benötigen Unterbewertungen {score}:0.")


@dataclass
class AgeClass:
    name: str
    years: list[int]
    mixed: bool = False
    age_limit: int | None = None

    @property
    def named_age_limit(self) -> int | None:
        match = re.fullmatch(r"U\s*([1-9][0-9]?)", self.name.strip().upper())
        return int(match[1]) if match else None

    @property
    def scoring_age_limit(self) -> int | None:
        return self.named_age_limit or self.age_limit

    @property
    def scoring_system(self) -> str | None:
        limit = self.scoring_age_limit
        return None if limit is None else "eight" if limit <= 11 else "normal"

    def validate(self) -> None:
        if not isinstance(self.name, str) or not self.name.strip():
            raise RuleError("Jede Altersklasse benötigt einen Namen.")
        if not self.years or any(type(year) is not int or not 1900 <= year <= 2100 for year in self.years):
            raise RuleError(f"{self.name}: Bitte gültige Jahrgänge zwischen 1900 und 2100 festlegen.")
        if type(self.mixed) is not bool:
            raise RuleError("Die Freigabe gemischter Gruppen muss ein Ja/Nein-Wert sein.")
        if self.age_limit is not None and (type(self.age_limit) is not int or not 1 <= self.age_limit <= 99):
            raise RuleError(f"{self.name}: Die Altersgrenze muss zwischen 1 und 99 liegen.")
        if self.named_age_limit and self.age_limit not in (None, self.named_age_limit):
            raise RuleError(f"{self.name}: Die Altersgrenze ergibt sich aus dem U-Klassennamen.")


def parse_years(value: str) -> list[int]:
    """Explizite Jahrgänge, z. B. 2016-2018 oder 2014, 2016; keine Regelableitung."""
    years = set()
    for token in re.split(r"[,;]", value.replace("–", "-").replace("—", "-")):
        match = re.fullmatch(r"\s*(\d{4})(?:\s*-\s*(\d{4}))?\s*", token)
        if not match:
            raise RuleError("Jahrgänge z. B. als 2016-2018 oder 2014, 2016 eingeben.")
        first, last = int(match[1]), int(match[2] or match[1])
        if not 1900 <= first <= last <= 2100:
            raise RuleError("Jahrgangsbereiche müssen aufsteigend zwischen 1900 und 2100 liegen.")
        years.update(range(first, last + 1))
    return sorted(years)


def format_years(years: list[int]) -> str:
    groups = []
    for year in sorted(set(years)):
        if groups and year == groups[-1][-1] + 1:
            groups[-1].append(year)
        else:
            groups.append([year])
    return ", ".join(str(group[0]) if len(group) == 1 else f"{group[0]}–{group[-1]}" for group in groups)


@dataclass(frozen=True)
class PoolScoring:
    system: str
    youngest_class: str
    start_classes: dict[str, str]
    version: int = SCORING_VERSION


@dataclass
class Pool:
    id: str
    members: list[str] = field(default_factory=list)
    started: bool = False
    name: str = ""
    results: dict[str, FightResult] = field(default_factory=dict)
    kind: str = "regular"
    age_class: str = ""
    completed: bool = False
    reopened: bool = False
    reopen_reason: str = ""
    mat: str = ""
    print_revision: int = 1
    bookmark: str | None = None
    scoring_choice: str = "auto"
    start_classes: dict[str, str] = field(default_factory=dict)
    scoring_lock: PoolScoring | None = None

    @property
    def is_friendship(self) -> bool:
        return self.kind == "friendship"

    @property
    def display_name(self) -> str:
        return f"{self.id} · {self.name}" if self.name else self.id

    @property
    def fight_order(self) -> list[tuple[int, int]]:
        return FIGHT_ORDER.get(len(self.members), [])

    @property
    def third_fight_optional(self) -> bool:
        first, second = self.results.get("1"), self.results.get("2")
        return bool(len(self.members) == 2 and first and second
                    and first.outcome == second.outcome and first.outcome != "0:0")

    @property
    def missing_required_fights(self) -> list[int]:
        return [n for n in range(1, len(self.fight_order) + 1)
                if str(n) not in self.results and not (n == 3 and self.third_fight_optional)]

    @property
    def ready_to_complete(self) -> bool:
        return bool(self.fight_order) and not self.missing_required_fights

    @property
    def evaluation_note(self) -> str:
        if self.completed:
            return "Abgeschlossen"
        if not self.fight_order:
            return "Noch kein Partner – keine Platzierung"
        if self.ready_to_complete:
            note = "Vollständig · Vorläufige Platzierungen"
            if self.reopened:
                note += " · Bitte den Pool erneut abschließen."
                if self.reopen_reason:
                    note += " " + self.reopen_reason
            return note
        if self.reopened:
            if not self.reopen_reason and len(self.members) == 2 and self.missing_required_fights == [3]:
                return "Durch Ergebniskorrektur ist Kampf 3 wieder verpflichtend. Pool wieder offen."
            missing = ", ".join(map(str, self.missing_required_fights))
            cause = self.reopen_reason or "Durch Ergebniskorrektur fehlen Pflichtkämpfe."
            return f"{cause} Pool wieder offen. Fehlende Pflichtkämpfe: {missing}."
        return "Zwischenstand · Pflichtkämpfe fehlen · noch keine Platzierungen"

    def reopen_if_incomplete(self, reason: str = "") -> None:
        if self.completed and not self.ready_to_complete:
            self.completed, self.reopened = False, True
            self.reopen_reason = reason

@dataclass
class Tournament:
    participants: list[Participant]
    pools: list[Pool]
    name: str = "Stadtmeisterschaft"
    event_date: str = field(default_factory=lambda: date.today().isoformat())
    age_classes: list[AgeClass] = field(default_factory=list)
    next_pool_number: int = 1
    is_demo: bool = False

    def to_dict(self) -> dict:
        return {"schema_version": 8, **asdict(self)}

    @classmethod
    def from_dict(cls, data: dict) -> "Tournament":
        version = data.get("schema_version", 0)
        if type(version) is not int or version not in range(9):
            raise RuleError("Dieser Wettkampfstand benötigt eine andere Programmversion.")
        pools = []
        for entry in data["pools"]:
            values = dict(entry)
            # Version 0/1 hatte keine tatsächliche Startklasse. Keine erraten.
            if version < 2:
                values["age_class"] = ""
            if version < 3:
                values.update(completed=False, reopened=False)
            if version < 4:
                values["reopen_reason"] = ""
            if version < 5:
                values.update(mat="", print_revision=1)
            if version < 6:
                values["bookmark"] = None
            legacy = values.pop("test_result", None)
            values["results"] = {number: FightResult(**(result if version >= 4 else dict(result, reason="played")))
                                 for number, result in values.get("results", {}).items()}
            if legacy and not values["results"]:
                if legacy["participants"] != values["members"][:2]:
                    raise RuleError("Das alte Testergebnis passt nicht zur Poolbesetzung.")
                outcome = {"Erstes Kind": "1:0", "Zweites Kind": "0:1", "Unentschieden": "0:0"}
                values["results"]["1"] = FightResult(outcome[legacy["winner"]], legacy["first"], legacy["second"])
            if version < 7:
                values["scoring_choice"] = "normal"
                assigned = {pid: values["age_class"] for pid in values["members"] if values["age_class"]}
                values["start_classes"] = assigned
                if values.get("started") or values["results"]:
                    values["scoring_lock"] = PoolScoring("normal", values["age_class"], assigned.copy())
                # Bereits nummerierte Listen erhalten eine neue Nummer für den Wertungshinweis.
                if (version >= 5 and values["members"]
                        and type(values["print_revision"]) is int and values["print_revision"] >= 1):
                    values["print_revision"] += 1
            elif values.get("scoring_lock") is not None:
                values["scoring_lock"] = PoolScoring(**values["scoring_lock"])
            pools.append(Pool(**values))
        participants = []
        for entry in data["participants"]:
            values = dict(entry)
            if version < 4:
                values.update(withdrawn=False, disqualified=False)
            if version < 6:
                values["bookmark"] = None
            if version < 8:
                values["assignment_preference"] = "balanced"
            participants.append(Participant(**values))
        state = cls(participants,
                    pools,
                    name=data.get("name", "Stadtmeisterschaft"),
                    event_date=data.get("event_date", ""),
                    age_classes=[AgeClass(**entry) for entry in data.get("age_classes", [])],
                    next_pool_number=data.get("next_pool_number", 1),
                    is_demo=data.get("is_demo", False))
        if "next_pool_number" not in data:
            numbers = [int(pool.id.split()[-1]) for pool in pools if pool.id.split()[-1].isdigit()]
            state.next_pool_number = max(numbers, default=0) + 1
        state.validate()
        return state

    def validate(self) -> None:
        if type(self.is_demo) is not bool:
            raise RuleError("Ungültige Kennzeichnung der Entwicklungsdaten.")
        if not isinstance(self.name, str) or not self.name.strip():
            raise RuleError("Bitte einen Wettkampfnamen eintragen.")
        if not isinstance(self.event_date, str):
            raise RuleError("Bitte ein gültiges Wettkampfdatum auswählen.")
        if self.event_date:
            self._check_date(self.event_date)
        self._validate_age_classes(self.age_classes)
        if type(self.next_pool_number) is not int or self.next_pool_number < 1:
            raise RuleError("Ungültiger Zähler für neue Pools.")
        for entity in [*self.participants, *self.pools]:
            if entity.bookmark is not None and not isinstance(entity.bookmark, str):
                raise RuleError("Eine Lesezeichennotiz muss ein Text sein.")
        ids = [p.id for p in self.participants]
        if any(type(p.withdrawn) is not bool or type(p.disqualified) is not bool for p in self.participants):
            raise RuleError("Ungültiger Teilnehmerstatus.")
        if any(not isinstance(p.assignment_preference, str) or p.assignment_preference not in ASSIGNMENT_PREFERENCES
               for p in self.participants):
            raise RuleError("Ungültiger Zuordnungswunsch.")
        if len(ids) != len(set(ids)):
            raise RuleError("Doppelte Teilnehmer-ID im gespeicherten Stand.")
        pool_ids = [p.id for p in self.pools]
        if len(pool_ids) != len(set(pool_ids)):
            raise RuleError("Doppelte Pool-ID.")
        assigned = []
        for pool in self.pools:
            if not isinstance(pool.reopen_reason, str) or (pool.reopen_reason and not pool.reopened):
                raise RuleError("Ungültiger Wiederöffnungsgrund.")
            if pool.kind not in {"regular", "friendship"}:
                raise RuleError("Unbekannte Poolart.")
            self._validate_scoring(pool)
            if pool.results:
                self._validate_pool_results(pool, pool.results, pool.scoring_lock.system)
            if type(pool.completed) is not bool or type(pool.reopened) is not bool:
                raise RuleError("Ungültiger Poolabschlussstatus.")
            if pool.completed and (not pool.started or not pool.ready_to_complete or pool.reopened):
                raise RuleError("Ein abgeschlossener Pool benötigt vollständige Pflichtkämpfe und eine gesperrte Besetzung.")
            if pool.reopened and not pool.started:
                raise RuleError("Ein wieder geöffneter Pool muss in seiner Besetzung gesperrt bleiben.")
            if not isinstance(pool.name, str):
                raise RuleError("Der Poolname muss ein Text sein.")
            if not isinstance(pool.mat, str):
                raise RuleError("Die Mattenangabe muss ein Text sein.")
            if type(pool.print_revision) is not int or pool.print_revision < 1:
                raise RuleError("Ungültige Standnummer der Poolliste.")
            if not isinstance(pool.age_class, str):
                raise RuleError("Die Startklasse muss ein Text sein.")
            if pool.results and not pool.started:
                raise RuleError("Ein Pool mit Ergebnissen muss als gestartet gespeichert sein.")
            if len(pool.members) > 5:
                raise RuleError("Ein Pool darf höchstens fünf Kinder enthalten.")
            if len(pool.members) != len(set(pool.members)):
                raise RuleError("Ein Kind darf innerhalb eines Pools nur einmal vorkommen.")
            if not set(pool.members).issubset(ids):
                raise RuleError("Ein Pool verweist auf unbekannte Kinder.")
            for number, (a, b) in enumerate(pool.fight_order, 1):
                first, second = self.participant(pool.members[a - 1]), self.participant(pool.members[b - 1])
                result = pool.results.get(str(number))
                score = walkover_score(pool.scoring_lock.system) if pool.scoring_lock else 10
                expected = self._status_result(first, second, score)
                optional = len(pool.members) == 2 and number == 3 and pool.third_fight_optional
                if expected and result is None and not optional:
                    raise RuleError("Eine verpflichtende Statuswertung fehlt.")
                if (first.disqualified or second.disqualified) and result is not None and result != expected:
                    raise RuleError("Eine Disqualifikationswertung passt nicht zum Teilnehmerstatus.")
                if result and result.automatic and not (first.disqualified or second.disqualified):
                    valid = ((result.reason == "withdrawal" and (first.withdrawn or second.withdrawn)) or
                             (result.reason == "both_withdrawn" and first.withdrawn and second.withdrawn))
                    if not valid:
                        raise RuleError("Eine automatische Wertung passt nicht zum Teilnehmerstatus.")
            if not pool.is_friendship:
                assigned.extend(pool.members)
        if len(assigned) != len(set(assigned)):
            raise RuleError("Ein Kind darf nur einem regulären Pool angehören.")

    @staticmethod
    def _check_date(value: str) -> None:
        try:
            if date.fromisoformat(value).isoformat() != value:
                raise ValueError
        except (TypeError, ValueError):
            raise RuleError("Bitte ein gültiges Wettkampfdatum auswählen.") from None

    @staticmethod
    def _validate_age_classes(classes: list[AgeClass]) -> None:
        names = []
        for age_class in classes:
            age_class.validate()
            names.append(age_class.name.strip().casefold())
        if len(names) != len(set(names)):
            raise RuleError("Altersklassen müssen unterschiedliche Namen haben.")

    def configure(self, name: str, event_date: str, age_classes: list[AgeClass] | None = None) -> None:
        name = name.strip()
        if not name:
            raise RuleError("Bitte einen Wettkampfnamen eintragen.")
        self._check_date(event_date)
        if age_classes is not None:
            self._validate_age_classes(age_classes)
        self.name, self.event_date = name, event_date
        if age_classes is not None:
            # Namen dienen als Referenz. Entfernte Klassen bleiben als offene Zuordnung erkennbar.
            self.age_classes = [replace(c, name=c.name.strip(), years=sorted(set(c.years))) for c in age_classes]

    def create_pool(self, kind: str = "regular", name: str = "") -> str:
        if kind not in {"regular", "friendship"}:
            raise RuleError("Bitte einen regulären Pool oder Freundschaftspool anlegen.")
        if not isinstance(name, str):
            raise RuleError("Der Poolname muss ein Text sein.")
        # Bestehende Kennungen erhalten, Lücken auch aus älteren Ständen nutzen.
        number = 1
        used_ids = {pool.id for pool in self.pools}
        while f"Pool {number:02}" in used_ids:
            number += 1
        pool_id = f"Pool {number:02}"
        self.pools.append(Pool(pool_id, name=name.strip(), kind=kind))
        self.next_pool_number = max(self.next_pool_number, number + 1)
        return pool_id

    def set_pool_started(self, pool_id: str, started: bool) -> None:
        pool = self.pool(pool_id)
        if not started:
            if pool.results:
                raise RuleError("Der Start kann nur bei einem Pool ohne Ergebnisse zurückgenommen werden.")
            pool.reopened = False
            pool.reopen_reason = ""
            if pool.scoring_lock and pool.started:
                pool.start_classes = {pid: name for pid, name in pool.scoring_lock.start_classes.items()
                                      if pid in pool.members}
                pool.scoring_lock = replace(pool.scoring_lock, youngest_class="", start_classes={})
        else:
            pool.scoring_lock = self._require_pool_scoring(pool)
        pool.started = started

    def delete_pool(self, pool_id: str) -> None:
        pool = self.pool(pool_id)
        if pool.started:
            raise RuleError("Gestartete Pools dürfen nicht gelöscht werden.")
        self.pools.remove(pool)

    def common_age_classes(self, pool_id: str) -> list[AgeClass]:
        pool = self.pool(pool_id)
        if not pool.members:
            return []
        return [c for c in self.age_classes
                if all(self.participant(pid).birth_year in c.years for pid in pool.members)]

    @staticmethod
    def _validate_scoring(pool: Pool) -> None:
        if not isinstance(pool.scoring_choice, str) or pool.scoring_choice not in SCORING_CHOICES:
            raise RuleError("Unbekannte Wahl des Wertungssystems.")
        if (not isinstance(pool.start_classes, dict) or not set(pool.start_classes).issubset(pool.members)
                or any(not isinstance(name, str) or not name for name in pool.start_classes.values())):
            raise RuleError("Ungültige Startklassenzuordnung.")
        scoring = pool.scoring_lock
        if scoring is None:
            if pool.started or pool.results:
                raise RuleError("Ein gestarteter oder gewerteter Pool braucht ein festes Wertungssystem.")
            return
        if (type(scoring.version) is not int or scoring.version != SCORING_VERSION
                or not isinstance(scoring.system, str) or scoring.system not in SCORING_LABELS
                or not isinstance(scoring.youngest_class, str)
                or not isinstance(scoring.start_classes, dict)
                or any(not isinstance(pid, str) or not isinstance(name, str) or not name
                       for pid, name in scoring.start_classes.items())
                or (scoring.youngest_class and scoring.youngest_class not in scoring.start_classes.values())
                or pool.scoring_choice not in ("auto", scoring.system)
                or not set(scoring.start_classes).issubset(pool.members)
                or (not pool.started and (scoring.start_classes or scoring.youngest_class))
                or (pool.started and pool.scoring_choice == "auto"
                    and (not scoring.youngest_class or set(scoring.start_classes) != set(pool.members)))):
            raise RuleError("Ungültiges festes Wertungssystem.")

    def eligible_start_classes(self, participant_id: str) -> list[AgeClass]:
        year = self.participant(participant_id).birth_year
        return [age_class for age_class in self.age_classes if year in age_class.years]

    @staticmethod
    def stored_start_class(pool: Pool, participant_id: str) -> str:
        if pool.scoring_lock and pool.started:
            return pool.scoring_lock.start_classes.get(participant_id, "")
        return pool.start_classes.get(participant_id, "")

    def regular_start_class(self, participant_id: str) -> str:
        regular = next((pool for pool in self.pools
                        if not pool.is_friendship and participant_id in pool.members), None)
        return self.stored_start_class(regular, participant_id) if regular else ""

    def _participation_options(self, pool: Pool, participant_id: str) -> list[AgeClass]:
        stored = self.stored_start_class(pool, participant_id)
        if not stored and pool.is_friendship and not pool.started:
            stored = self.regular_start_class(participant_id)
        eligible = self.eligible_start_classes(participant_id)
        return [age_class for age_class in eligible if age_class.name == stored] if stored else eligible

    def participation_class(self, pool: Pool, participant_id: str) -> AgeClass | None:
        options = self._participation_options(pool, participant_id)
        return options[0] if len(options) == 1 else None

    def pool_scoring(self, pool: Pool) -> tuple[PoolScoring | None, list[str]]:
        if pool.scoring_lock and pool.started:
            return pool.scoring_lock, []
        assigned, ordered, unresolved = {}, [], []
        for pid in pool.members:
            age_class = self.participation_class(pool, pid)
            if age_class:
                assigned[pid] = age_class.name
                if age_class.scoring_age_limit is not None:
                    ordered.append(age_class)
                    continue
            unresolved.append(pid)
        youngest = min(ordered, key=lambda age: (age.scoring_age_limit, age.name.casefold()), default=None)
        if pool.scoring_choice == "auto" and (unresolved or youngest is None):
            return None, unresolved
        if pool.scoring_lock:
            system = pool.scoring_lock.system
        else:
            system = youngest.scoring_system if pool.scoring_choice == "auto" else pool.scoring_choice
        return PoolScoring(system, youngest.name if youngest and not unresolved else "", assigned), unresolved

    def _require_pool_scoring(self, pool: Pool) -> PoolScoring:
        scoring, unresolved = self.pool_scoring(pool)
        if scoring is None:
            names = ", ".join(self.participant(pid).name for pid in unresolved)
            reason = f"Startklasse oder Altersgrenze offen für {names}." if names else "Keine Startklasse vorhanden."
            action = "Startklassen klären." if pool.scoring_lock else "Startklassen klären oder das Wertungssystem bewusst wählen."
            raise RuleError(f"{pool.display_name}: {reason} {action}")
        return scoring

    def configure_pool_scoring(self, pool_id: str, choice: str, start_classes: dict[str, str]) -> None:
        pool = self.pool(pool_id)
        if pool.scoring_lock and choice != pool.scoring_choice:
            raise RuleError("Das Wertungssystem ist seit der ersten Wertung oder dem ersten Start fest.")
        if pool.scoring_lock and pool.started:
            if start_classes != pool.start_classes:
                raise RuleError("Die Startklassen sind bei gestarteter Besetzung fest.")
            return
        if (not isinstance(choice, str) or choice not in SCORING_CHOICES
                or not isinstance(start_classes, dict) or not set(start_classes).issubset(pool.members)):
            raise RuleError("Ungültige Wertungswahl oder Startklassenzuordnung.")
        for pid, name in start_classes.items():
            # Bereits gespeicherte, inzwischen entfernte Zuordnungen bleiben sichtbar.
            if name != pool.start_classes.get(pid) and name not in {age.name for age in self.eligible_start_classes(pid)}:
                raise RuleError(f"{self.participant(pid).name}: Die gewählte Startklasse ist für den Jahrgang nicht zugelassen.")
        pool.scoring_choice, pool.start_classes = choice, dict(start_classes)

    def friendship_search_available(self, pool_id: str) -> bool:
        pool = self.pool(pool_id)
        return (not pool.started and 1 <= len(pool.members) < 5
                and (pool.is_friendship or len(pool.members) == 1))

    def add_friendship_partners(self, pool_id: str, partners: list[str]) -> str:
        """Gruppe vollständig prüfen, bevor eine zusätzliche Teilnahme entsteht."""
        pool = self.pool(pool_id)
        if not self.friendship_search_available(pool_id):
            raise RuleError("Partnersuche braucht einen ungestarteten Einzelpool oder einen Freundschaftspool mit 1–4 Kindern.")
        if not partners or len(set(partners)) != len(partners):
            raise RuleError("Bitte mindestens einen Partner ohne doppelte Auswahl wählen.")
        members = pool.members + list(partners)
        if len(members) > 5 or len(set(members)) != len(members):
            raise RuleError("Höchstens fünf verschiedene Kinder je Freundschaftspool.")
        known = {p.id: p for p in self.participants}
        if any(pid not in known for pid in members):
            raise RuleError("Ein ausgewähltes Kind ist nicht mehr vorhanden.")
        if any(known[pid].withdrawn or known[pid].disqualified for pid in members):
            raise RuleError("Zurückgezogene oder disqualifizierte Kinder können nicht für neue Freundschaftskämpfe gewählt werden.")
        target = pool if pool.is_friendship else self.pool(self.create_pool("friendship"))
        target.members = members
        return target.id

    def _regular_pool_planning_inputs(self):
        if not self.age_classes:
            raise RuleError("Bitte zuerst Altersklassen konfigurieren.")
        self.validate()
        protected = [p for p in self.pools if p.started or p.is_friendship]
        fixed = {pid for pool in protected if not pool.is_friendship for pid in pool.members}
        event_year = date.fromisoformat(self.event_date).year if self.event_date else None
        return protected, [p for p in self.participants if p.id not in fixed], event_year

    def preview_regular_pool_plans(self):
        from .pool_planning import plan_pool_options

        _, people, event_year = self._regular_pool_planning_inputs()
        return plan_pool_options(people, self.age_classes, event_year=event_year)

    def recreate_regular_pools(self, planned=None) -> None:
        from .pool_planning import plan_pools

        protected, people, event_year = self._regular_pool_planning_inputs()
        if planned is None:
            planned, _ = plan_pools(people, self.age_classes, event_year=event_year)
        # Erst nach vollständiger Berechnung bestehende Pools ersetzen.
        candidate = replace(self, pools=protected.copy())
        for entry in planned:
            pool = candidate.pool(candidate.create_pool())
            pool.members = list(entry.members)
            pool.age_class = entry.age_class
            pool.start_classes = dict.fromkeys(pool.members, entry.age_class)
            candidate._apply_status_results(pool)
        self.pools, self.next_pool_number = candidate.pools, candidate.next_pool_number

    def participant_planning_note(self, participant_id: str) -> str:
        child = self.participant(participant_id)
        if not any(child.birth_year in c.years for c in self.age_classes):
            return "Keine passende Altersklasse konfiguriert"
        return ""

    def pool_class_note(self, pool_id: str, *, preview: Pool | None = None) -> str:
        pool = self.pool(pool_id) if preview is None else preview
        if not pool.members:
            return ""
        scoring, _ = self.pool_scoring(pool)
        if scoring is None:
            return "Wertung offen · Startklasse oder Altersgrenze klären"
        if scoring.youngest_class:
            label = "Niedrigste Startklasse" if pool.scoring_choice != "auto" or pool.scoring_lock else "Wertung nach"
            note = f"{label} {scoring.youngest_class} · "
        else:
            note = "Startklasse offen · "
        choice = " (manuell)" if pool.scoring_choice != "auto" else ""
        if pool.scoring_lock:
            choice += " · fest"
        return note + SCORING_LABELS[scoring.system] + choice

    def other_friendship_note(self, participant_id: str, pool_id: str) -> str:
        others = [p.display_name for p in self.pools
                  if p.is_friendship and p.id != pool_id and participant_id in p.members]
        return "Bereits in anderem Freundschaftspool: " + ", ".join(others) if others else ""

    def pool_member_warnings(self, pool_id: str, participant_id: str) -> list[str]:
        pool = self.pool(pool_id)
        child = self.participant(participant_id)
        people = [self.participant(pid) for pid in pool.members]
        note = self.participant_planning_note(participant_id)
        warnings = [note] if note else []
        if pool.is_friendship:
            friendship_note = self.other_friendship_note(participant_id, pool_id)
            if friendship_note:
                warnings.append(friendship_note)
        classes = self._participation_options(pool, participant_id)
        stored = self.stored_start_class(pool, participant_id)
        if stored and not classes:
            warnings.append(f"Startklasse {stored}: Jahrgang prüfen oder Klasse wieder konfigurieren.")
        elif classes:
            eligible = [p for p in people if not self.participant_planning_note(p.id)]
            if not any(all(c in self._participation_options(pool, p.id) for p in eligible) for c in classes):
                warnings.append("Kinder im Pool haben keine gemeinsame Altersklasse.")
        for other in people:
            if other.id == child.id:
                continue
            shared = [c for c in classes if c in self._participation_options(pool, other.id)]
            if child.gender != other.gender and shared and not any(c.mixed for c in shared):
                warnings.append(f"Geschlechtermischung mit {other.name} nicht freigegeben.")
            if max(child.weight_grams, other.weight_grams) * 10 > min(child.weight_grams, other.weight_grams) * 11:
                warnings.append(f"Gewicht: mehr als 10 % Abstand zu {other.name}.")
        return warnings

    def sorted_pools(self) -> list[Pool]:
        def key(pool):
            people = [self.participant(pid) for pid in pool.members]
            classes = [c for c in self.age_classes if c.name == pool.age_class] if pool.age_class else [
                c for c in self.age_classes if any(p.birth_year in c.years for p in people)]
            # Manuelle Pools ohne feste Klasse nach der am besten passenden,
            # bei Gleichstand jüngsten Klasse einordnen.
            age_class = min(classes, key=lambda c: (
                -sum(p.birth_year in c.years for p in people), -max(c.years), -min(c.years), c.name.casefold()
            ), default=None)
            weights = [p.weight_grams for p in people]
            return (not bool(people), age_class is None,
                    -max(age_class.years) if age_class else 0,
                    -min(age_class.years) if age_class else 0,
                    age_class.name.casefold() if age_class else pool.age_class.casefold(),
                    min(weights, default=0), max(weights, default=0), pool.id)
        return sorted(self.pools, key=key)

    def pool_weight_note(self, pool_id: str) -> str:
        weights = [self.participant(pid).weight_grams for pid in self.pool(pool_id).members]
        return (f"{min(weights) / 1000:.1f}–{max(weights) / 1000:.1f} kg".replace(".", ",")
                if weights else "")

    def pool_warnings(self, pool_id: str) -> list[str]:
        pool = self.pool(pool_id)
        if not pool.members:
            return []
        people = [self.participant(pid) for pid in pool.members]
        warnings = []
        options = [self._participation_options(pool, pid) for pid in pool.members]
        classes = [c for c in options[0] if all(c in choices for choices in options[1:])]
        if pool.reopened:
            warnings.append(pool.evaluation_note)
        if not pool.is_friendship and len(people) == 1:
            warnings.append("Einzelpool: noch kein regelkonformer Partner zugeordnet.")
        for name in dict.fromkeys(self.stored_start_class(pool, pid) for pid in pool.members):
            if name and any(self.stored_start_class(pool, pid) == name and not choices
                            for pid, choices in zip(pool.members, options)):
                warnings.append(f"Startklasse {name}: nach aktuellen Jahrgängen nicht passend oder nicht mehr konfiguriert.")
        if self.age_classes:
            if not classes:
                warnings.append("Keine gemeinsame konfigurierte Altersklasse.")
            elif len({p.gender for p in people}) > 1 and not any(c.mixed for c in classes):
                warnings.append("Mädchen/Jungen gemeinsam: in keiner passenden Altersklasse freigegeben.")
        weights = [p.weight_grams for p in people]
        if max(weights) * 10 > min(weights) * 11:
            warnings.append("Gewichtsspanne überschreitet die 10-Prozent-Grenze.")
        return warnings

    def participant(self, participant_id: str) -> Participant:
        return next(p for p in self.participants if p.id == participant_id)

    def pool(self, pool_id: str) -> Pool:
        return next(p for p in self.pools if p.id == pool_id)

    def move(self, participant_id: str, target_id: str, source_id: str | None = None) -> None:
        self.participant(participant_id)
        target = self.pool(target_id) if target_id else None
        regular_source = next((p for p in self.pools if not p.is_friendship and participant_id in p.members), None)
        if source_id is None:
            source = regular_source
        else:
            source = self.pool(source_id) if source_id else None
        if source and participant_id not in source.members:
            raise RuleError("Das Kind ist dem Ausgangspool nicht zugeordnet.")
        if target and target.is_friendship:
            if participant_id in target.members:
                if source is target:
                    return
                raise RuleError("Das Kind nimmt an diesem Freundschaftspool bereits teil.")
            if target.started:
                raise RuleError("Gestartete Pools sind gesperrt.")
            if len(target.members) >= 5:
                raise RuleError("Der Zielpool ist voll: höchstens fünf Kinder pro Pool.")
            self._add_pool_member(target, participant_id)
            return
        if target:
            source = regular_source
        if source is target:
            return
        if (target and target.started) or (source and source.started):
            raise RuleError("Gestartete Pools sind gesperrt. Das Kind bleibt an seinem Platz.")
        if target and len(target.members) >= 5:
            raise RuleError("Der Zielpool ist voll: höchstens fünf Kinder pro Pool.")
        if target:
            self._add_pool_member(target, participant_id)
        if source:
            source.members.remove(participant_id)
            source.start_classes.pop(participant_id, None)

    def _add_pool_member(self, pool: Pool, participant_id: str) -> None:
        candidate = replace(pool, members=[*pool.members, participant_id])
        self._apply_status_results(candidate)
        pool.members = candidate.members
        pool.results, pool.started, pool.scoring_lock = candidate.results, candidate.started, candidate.scoring_lock

    def evaluate_pool(self, pool_id: str):
        from .scoring import evaluate_pool
        return evaluate_pool(self.pool(pool_id), disqualified={p.id for p in self.participants if p.disqualified})

    def set_participant_status(self, participant_id: str, status: str) -> None:
        if status not in {"withdrawn", "disqualified"}:
            raise RuleError("Rückzug und Disqualifikation sind endgültig und können nicht zurückgenommen werden.")
        person = self.participant(participant_id)
        if getattr(person, status):
            return
        changed = replace(person, **{status: True})
        candidates, errors = [], []
        for pool in self.pools:
            if participant_id in pool.members:
                candidate = replace(pool)
                try:
                    self._apply_status_results(candidate, changed)
                except RuleError as error:
                    errors.append(str(error))
                candidates.append((pool, candidate))
        if errors:
            raise RuleError("\n".join(errors))
        setattr(person, status, True)
        cause = "eine Disqualifikation" if status == "disqualified" else "einen Rückzug"
        for pool, candidate in candidates:
            pool.results, pool.started, pool.scoring_lock = candidate.results, candidate.started, candidate.scoring_lock
            pool.reopen_if_incomplete(f"Durch {cause} wurde die Wertung geändert.")

    def _apply_status_results(self, pool: Pool, changed: Participant | None = None) -> None:
        results = dict(pool.results)
        for number, (a, b) in enumerate(pool.fight_order, 1):
            key = str(number)
            old = results.get(key)
            if (number == 3 and len(pool.members) == 2 and old is None
                    and replace(pool, results=results).third_fight_optional):
                continue
            first, second = (changed if changed and changed.id == pid else self.participant(pid)
                             for pid in (pool.members[a - 1], pool.members[b - 1]))
            if old is not None and not (first.disqualified or second.disqualified):
                continue
            if first.disqualified or second.disqualified or first.withdrawn or second.withdrawn:
                pool.scoring_lock = self._require_pool_scoring(pool)
                results[key] = self._status_result(first, second, walkover_score(pool.scoring_lock.system))
        pool.results = results
        pool.started = pool.started or bool(results)

    @staticmethod
    def _status_result(first: Participant, second: Participant, score: int) -> FightResult | None:
        if first.disqualified and second.disqualified:
            return FightResult("0:0", 0, 0, "both_disqualified")
        if first.disqualified or second.disqualified:
            return (FightResult("0:1", 0, score, "disqualification") if first.disqualified
                    else FightResult("1:0", score, 0, "disqualification"))
        if first.withdrawn and second.withdrawn:
            return FightResult("0:0", 0, 0, "both_withdrawn")
        if first.withdrawn or second.withdrawn:
            return (FightResult("0:1", 0, score, "withdrawal") if first.withdrawn
                    else FightResult("1:0", score, 0, "withdrawal"))
        return None

    @staticmethod
    def _validate_pool_results(pool: Pool, results: dict[str, FightResult], system: str) -> None:
        allowed = {str(number) for number in range(1, len(pool.fight_order) + 1)}
        if not set(results).issubset(allowed):
            raise RuleError("Ein Ergebnis verweist auf eine nicht vorgesehene Begegnung.")
        for result in results.values():
            result.validate(system)

    def pool_print_content(self, pool_id: str) -> tuple:
        """Gedruckte Inhalte ohne Erstellzeit und Standnummer zum Standvergleich.

        Bei zusätzlichen Druckinhalten diesen Vertrag mit output.draw_pool pflegen.
        Einzelgewichte und Regelwarnungen erscheinen nicht auf der Poolliste.
        """
        pool = self.pool(pool_id)
        people = [self.participant(pid) for pid in pool.members]
        weights = [p.weight_grams for p in people]
        return (self.name, self.event_date, self.is_demo, pool.id, pool.name, pool.kind,
                self.pool_class_note(pool_id), pool.mat, pool.completed,
                tuple((p.id, p.name, p.club, p.withdrawn, p.disqualified) for p in people),
                (min(weights), max(weights)) if weights else (), pool.results)

    def save_pool(self, pool_id: str, name: str, results: dict[str, FightResult], *, mat: str | None = None) -> None:
        pool = self.pool(pool_id)
        scoring = self._require_pool_scoring(pool) if results else pool.scoring_lock
        if results:
            self._validate_pool_results(pool, results, scoring.system)
        if not isinstance(name, str):
            raise RuleError("Der Poolname muss ein Text sein.")
        if mat is not None and not isinstance(mat, str):
            raise RuleError("Die Mattenangabe muss ein Text sein.")
        for number, (a, b) in enumerate(pool.fight_order, 1):
            key = str(number)
            old, new = pool.results.get(key), results.get(key)
            disqualified = any(self.participant(pool.members[pos - 1]).disqualified
                              for pos in (a, b)) if self.participants else False
            if (disqualified or (old and old.automatic) or (new and new.automatic)) and new != old:
                raise RuleError(f"Kampf {number}: Automatische Statuswertung oder Disqualifikation ist für Korrekturen gesperrt.")
        candidate = replace(pool, results=dict(results), scoring_lock=scoring)
        if self.participants:
            self._apply_status_results(candidate)
        pool.name = name.strip()
        if mat is not None:
            pool.mat = mat.strip()
        pool.results, pool.scoring_lock = candidate.results, candidate.scoring_lock
        # Das Leeren eines Ergebnisses gibt eine einmal gestartete Besetzung nicht frei.
        pool.started = candidate.started or bool(results)
        pool.reopen_if_incomplete()

    def complete_pool(self, pool_id: str) -> None:
        pool = self.pool(pool_id)
        if not pool.fight_order:
            raise RuleError("Zum Abschließen braucht der Pool mindestens zwei Kinder.")
        if pool.missing_required_fights:
            raise RuleError("Pflichtkämpfe ohne Ergebnis: " + ", ".join(map(str, pool.missing_required_fights)) + ".")
        pool.completed, pool.reopened, pool.started = True, False, True
        pool.reopen_reason = ""

    def add_participants(self, incoming: list[Participant], *, weights: dict[str, int] | None = None):
        from .participant_import import merge_participants

        return merge_participants(self, incoming, weights)

    def remove_precompetition_participants(self, participant_ids: set[str]) -> None:
        for pid in participant_ids:
            if self.participant(pid).disqualified:
                raise RuleError("Disqualifizierte Kinder können nicht vor Wettkampfstart abgemeldet werden.")
        affected = [pool for pool in self.pools if participant_ids.intersection(pool.members)]
        for pool in affected:
            if (pool.completed or pool.reopened or (pool.started and not pool.results)
                    or any(result.reason not in {"withdrawal", "both_withdrawn"} for result in pool.results.values())):
                raise RuleError(f"{pool.display_name}: Der Pool ist gestartet oder enthält andere Wertungen als automatische Rückzugswertungen.")
        for pool in affected:
            pool.results.clear()
            self.set_pool_started(pool.id, False)
            pool.members = [pid for pid in pool.members if pid not in participant_ids]
            pool.start_classes = {pid: name for pid, name in pool.start_classes.items() if pid in pool.members}
        self.participants = [person for person in self.participants if person.id not in participant_ids]

    def replace_participants(self, incoming: list[Participant]) -> None:
        """Gemeinsame Datei vollständig prüfen, danach IDs und Zuordnungen übernehmen."""
        known = {p.id: p for p in self.participants}
        known_signatures = {signature(p) for p in self.participants}
        frozen = {pid for pool in self.pools if pool.started for pid in pool.members}
        seen, signatures, people = set(), set(), []
        for person in incoming:
            if person.id:
                if person.id not in known or person.id in seen:
                    raise RuleError(f"{person.name}: unbekannte oder doppelte Teilnehmer-ID. Gesamtes Neueinlesen abgelehnt.")
                old = known[person.id]
                if person.id in frozen and (old.birth_year, old.gender, old.weight_grams) != (
                        person.birth_year, person.gender, person.weight_grams):
                    raise RuleError(f"{person.name}: Jahrgang, Geschlecht und Gewicht sind nach Poolstart gesperrt.")
            elif signature(person) in known_signatures:
                raise RuleError(f"Doppelte Meldung ohne ID: {person.name}.")
            if signature(person) in signatures:
                raise RuleError(f"Doppelte Meldung: {person.name}.")
            signatures.add(signature(person))
            participant_id = person.id or str(uuid4())
            old = known.get(participant_id)
            seen.add(participant_id)
            people.append(Participant(participant_id, person.first_name, person.last_name, person.club,
                                      person.birth_year, person.gender, person.weight_grams,
                                      old.withdrawn if old else False, old.disqualified if old else False,
                                      old.bookmark if old else None,
                                      old.assignment_preference if old else "balanced"))
        if frozen - seen:
            person = known[sorted(frozen - seen)[0]]
            raise RuleError(f"{person.name}: Löschen nach Start eines regulären oder Freundschaftspools ist gesperrt.")
        self.participants = people
        for pool in self.pools:
            pool.members = [pid for pid in pool.members if pid in seen]
            pool.start_classes = {pid: name for pid, name in pool.start_classes.items() if pid in seen}
        self.validate()


def signature(p: Participant) -> tuple:
    return (p.first_name, p.last_name, p.club, p.birth_year, p.gender, p.weight_grams)


def parse_weight(value) -> int:
    try:
        number = re.sub(r"\s*(?:kg|kilo)\s*$", "", str(value).strip(), flags=re.IGNORECASE)
        grams = Decimal(number.replace(",", ".")) * 1000
        if not grams.is_finite() or grams <= 0 or grams % 100 != 0:
            raise ValueError
        return int(grams)
    except (InvalidOperation, ValueError):
        raise RuleError("Gewicht muss positiv sein und in 100-Gramm-Schritten vorliegen.") from None
