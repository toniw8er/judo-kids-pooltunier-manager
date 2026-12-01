"""Reguläre Pools als Constraint-Modell für Google OR-Tools CP-SAT."""
from collections import Counter, defaultdict, deque
from dataclasses import dataclass
from itertools import combinations_with_replacement

from ortools.sat.python import cp_model

from .domain import AgeClass, Participant, RuleError, opponent_direction


@dataclass(frozen=True)
class PlannedPool:
    members: tuple[str, ...]
    age_class: str


def plan_pools(people: list[Participant], classes: list[AgeClass], *,
               time_limit: float = 15, event_year: int | None = None) -> tuple[list[PlannedPool], list[str]]:
    """Optimiere lexikografisch und übernimm ausschließlich nachgewiesene Optima."""
    classes = sorted(classes, key=lambda c: (c.name.casefold(), c.name))
    components, missing = planning_components(people, classes)
    return [pool for component in components
            for pool in plan_component(component, classes, time_limit, event_year)], missing


def planning_components(people, classes):
    ordered = sorted(people, key=lambda p: (p.weight_grams, p.id))
    missing = [p.id for p in ordered if not any(p.birth_year in c.years for c in classes)]
    missing_set = set(missing)
    people = [p for p in ordered if p.id not in missing_set]
    # Unabhängige Partnergruppen getrennt an denselben Solver übergeben.
    neighbours = [{j for j, q in enumerate(people)
                   if max(p.weight_grams, q.weight_grams) * 10 <= min(p.weight_grams, q.weight_grams) * 11
                   and any(p.birth_year in c.years and q.birth_year in c.years
                           and (c.mixed or p.gender == q.gender) for c in classes)}
                  for p in people]
    remaining, components = set(range(len(people))), []
    while remaining:
        component, pending = set(), {min(remaining)}
        while pending:
            component.update(pending)
            pending = set.union(*(neighbours[i] for i in pending)) - component
        remaining.difference_update(component)
        components.append([people[i] for i in sorted(component)])
    return components, missing


def plan_pool_options(people: list[Participant], classes: list[AgeClass], *,
                      time_limit: float = 15, event_year: int | None = None
                      ) -> tuple[list[PlannedPool], list[PlannedPool] | None]:
    """Plane mit derselben Einzelpoolzahl und höchstens einem zusätzlichen Pool insgesamt."""
    classes = sorted(classes, key=lambda c: (c.name.casefold(), c.name))
    components, _ = planning_components(people, classes)
    standard, compact = [], []
    compact_gain = best_extra_gain = 0
    best_extra = None
    for component in components:
        base = plan_component(component, classes, time_limit, event_year)
        standard.extend(base)
        by_id = {p.id: p for p in component}
        base_matches = len(weight_match_ids(base, by_id))
        wishes = sum(p.assignment_preference != "balanced" for p in component)
        if base_matches == wishes:
            compact.append(base)
            continue
        singles = sum(len(pool.members) == 1 for pool in base)
        paired = len(component) - singles
        # Bei ausschließlich Zweier- oder Fünferpools sind die Größen bei
        # gleicher Poolzahl fest und der Standard hat die Wünsche schon geprüft.
        at_same_count = base
        if 2 * (len(base) - singles) < paired < 5 * (len(base) - singles):
            at_same_count = plan_component(component, classes, time_limit, event_year, (singles, len(base)))
        same_matches = len(weight_match_ids(at_same_count, by_id))
        compact.append(at_same_count if same_matches > base_matches else base)
        compact_gain += same_matches - base_matches
        if same_matches == wishes or len(base) == singles + paired // 2:
            continue
        with_extra = plan_component(component, classes, time_limit, event_year, (singles, len(base) + 1))
        extra_gain = len(weight_match_ids(with_extra, by_id)) - same_matches
        # Nur ein Teilproblem darf den zusätzlichen Pool verbrauchen.
        if extra_gain > best_extra_gain:
            best_extra_gain = extra_gain
            best_extra = len(compact) - 1, with_extra
    if best_extra:
        index, replacement = best_extra
        compact[index] = replacement
    alternative = [pool for groups in compact for pool in groups] if compact_gain + best_extra_gain else None
    return standard, alternative


def weight_match_ids(groups, by_id):
    matches = set()
    for group in groups:
        people = [by_id[pid] for pid in group.members]
        total = sum(p.weight_grams for p in people)
        matches.update(p.id for p in people if p.assignment_preference != "balanced"
                       and p.assignment_preference == opponent_direction(total, p.weight_grams, len(people)))
    return matches


def plan_component(people, classes, time_limit, event_year, pool_budget=None):
    common_class = any(all(p.birth_year in c.years for p in people)
                       and (c.mixed or len({p.gender for p in people}) == 1) for c in classes)
    with_preferences = any(p.assignment_preference != "balanced" for p in people)
    class_ages = class_age_limits(classes, event_year) if with_preferences else []
    if pool_budget is None and with_preferences and len(people) % 5 == 0 and (
            people[-1].weight_grams * 10 <= people[0].weight_grams * 11):
        eligible = [k for k, c in enumerate(classes) if any(p.birth_year in c.years for p in people)]
        genders = {p.gender for p in people}
        if (len({p.weight_grams for p in people}) <= 11
                and all(all(p.birth_year in classes[k].years for p in people)
                        and (classes[k].mixed or len(genders) == 1) for k in eligible)):
            eligible_classes = [classes[k] for k in eligible]
            eligible_ages = [class_ages[k] for k in eligible]
            return plan_dense_fives(people, eligible_classes, eligible_ages, time_limit)
    model = cp_model.CpModel()
    assignments = {}
    singles, active, squares, spans = [], [], [], []
    weight_matches, class_matches = [], []
    for i, first in enumerate(people):
        used = model.new_bool_var(f"pool_{i}")
        active.append(used)
        choices = {}
        for k, c in enumerate(classes):
            if first.birth_year in c.years:
                choices[k] = model.new_bool_var(f"class_{i}_{k}")
        model.add(sum(choices.values()) == used)
        members, weighted = [], []
        possible_classes = {k: [] for k in choices}
        requests = []
        for j in range(i, len(people)):
            child = people[j]
            if child.weight_grams * 10 > first.weight_grams * 11:
                break
            allowed = [k for k in choices
                       if child.birth_year in classes[k].years
                       and (classes[k].mixed or child.gender == first.gender)]
            if not allowed:
                continue
            member = used if j == i else model.new_bool_var(f"member_{i}_{j}")
            assignments[i, j] = member
            model.add(member <= sum(choices[k] for k in allowed))
            if with_preferences:
                for k, excluded_members in possible_classes.items():
                    if k not in allowed:
                        excluded_members.append(member)
                if child.assignment_preference != "balanced":
                    requests.append((child, member))
            # Ohne Klassenkonflikte lassen sich überkreuzte Gruppen ohne
            # schlechtere Größen/Gewichtsspannen zu Intervallen entflechten.
            if common_class and not with_preferences and j > i:
                model.add(member <= assignments[i, j - 1])
            members.append(member)
            weighted.append(child.weight_grams * member)
        size = model.new_int_var(0, 5, f"size_{i}")
        model.add(size == sum(members))
        model.add(size <= 5 * used)
        single = model.new_bool_var(f"single_{i}")
        model.add(size == 1).only_enforce_if(single)
        model.add(size != 1).only_enforce_if(single.Not())
        singles.append(single)
        square = model.new_int_var(0, 25, f"square_{i}")
        model.add_element(size, [0, 1, 4, 9, 16, 25], square)
        squares.append(square)
        maximum = model.new_int_var(0, first.weight_grams * 11 // 10, f"max_{i}")
        model.add_max_equality(maximum, weighted)
        spans.append((maximum - first.weight_grams * used) * (1_000_000 / first.weight_grams))
        if requests:
            add_weight_matches(model, size, weighted, requests, weight_matches)
            add_class_matches(model, used, choices, possible_classes, class_ages, requests, class_matches)
    for j in range(len(people)):
        model.add_exactly_one(member for (i, child), member in assignments.items() if child == j)
    if pool_budget is None:
        objectives = [sum(singles), sum(active), sum(squares)]
        if weight_matches:
            objectives.append(-sum(weight_matches))
    else:
        single_count, pool_limit = pool_budget
        model.add(sum(singles) == single_count)
        model.add(sum(active) <= pool_limit)
        objectives = [-sum(weight_matches), sum(active), sum(squares)]
    if class_matches:
        objectives.append(-sum(class_matches))
    solver = optimize(model, objectives, sum(spans), time_limit)
    result = []
    for i, used in enumerate(active):
        if solver.boolean_value(used):
            members = [people[j] for (pool, j), member in assignments.items()
                       if pool == i and solver.boolean_value(member)]
            genders = {p.gender for p in members}
            eligible = [k for k, c in enumerate(classes) if all(p.birth_year in c.years for p in members)
                        and (c.mixed or len(genders) == 1)]
            selected = preferred_class(eligible, class_ages, members) if with_preferences else eligible[0]
            result.append(PlannedPool(tuple(p.id for p in members), classes[selected].name))
    return result


def class_age_limits(classes, event_year):
    # Für freie Klassen ohne Altersgrenze den ältesten zulässigen Jahrgang
    # mit dem Veranstaltungsjahr auf eine vergleichbare Altersgrenze abbilden.
    reference_year = event_year or max((min(c.years) + c.scoring_age_limit - 1
                          for c in classes if c.scoring_age_limit is not None),
                         default=max(max(c.years) for c in classes))
    return [c.scoring_age_limit or reference_year - min(c.years) + 1 for c in classes]


def preferred_class(eligible, class_ages, members):
    lowest = min(class_ages[k] for k in eligible)
    highest = max(class_ages[k] for k in eligible)
    if lowest == highest:
        return eligible[0]
    requests = Counter(p.assignment_preference for p in members)
    return max(eligible, key=lambda k: (
        requests["lighter"] * (class_ages[k] == lowest)
        + requests["heavier"] * (class_ages[k] == highest)
    ))


def add_weight_matches(model, size, weighted, requests, matches):
    total = sum(weighted)
    for child, member in requests:
        # Vergleich mit dem Mittel der übrigen Kinder, exakt in Gramm.
        difference = total - child.weight_grams * size
        match = model.new_bool_var("")
        model.add_implication(match, member)
        model.add(difference < 0 if child.assignment_preference == "lighter" else difference > 0).only_enforce_if(match)
        matches.append(match)


def add_class_matches(model, used, choices, possible_classes, class_ages, requests, matches):
    if len({class_ages[k] for k in choices}) < 2:
        return
    available = {}
    for k, excluded in possible_classes.items():
        if excluded:
            available[k] = model.new_bool_var("")
            model.add(sum(excluded) == 0).only_enforce_if(available[k])
            model.add(sum(excluded) > 0).only_enforce_if(available[k].Not())
        else:
            available[k] = used
    for k, choice in choices.items():
        lower = [var for j, var in available.items() if class_ages[j] < class_ages[k]]
        higher = [var for j, var in available.items() if class_ages[j] > class_ages[k]]
        for direction, alternatives, preferred in (("lighter", higher, lower), ("heavier", lower, higher)):
            if not alternatives:
                continue
            for child, member in requests:
                if child.assignment_preference != direction:
                    continue
                match = model.new_bool_var("")
                model.add_bool_and([choice, member, *(var.Not() for var in preferred)]).only_enforce_if(match)
                model.add_bool_or(alternatives).only_enforce_if(match)
                matches.append(match)


def plan_dense_fives(people, classes, class_ages, time_limit):
    # Alle Fünfergruppen sind zulässig und nach den ersten drei Zielen optimal.
    # Bei mehreren Altersstufen können nur die jüngste und älteste Klasse
    # Wünsche erfüllen. Welche Klasse bei Gleichstand gilt, folgt aus der Besetzung.
    age_options = ("balanced",) if min(class_ages) == max(class_ages) else ("lighter", "heavier")
    model = cp_model.CpModel()
    children = defaultdict(deque)
    by_id = {child.id: child for child in people}
    for child in people:
        children[child.weight_grams, child.assignment_preference].append(child.id)
    weight_counts = Counter(p.weight_grams for p in people)
    assignments, spans = [], []
    slots = defaultdict(list)
    for weights in combinations_with_replacement(weight_counts, 5):
        counts = Counter(weights)
        bound = min(weight_counts[w] // count for w, count in counts.items())
        if not bound:
            continue
        total = sum(weights)
        for age in age_options:
            pools = model.new_int_var(0, bound, "")
            assignments.append((weights, age, pools))
            for weight, count in counts.items():
                direction = opponent_direction(total, weight, 5)
                slots[weight, direction, age].append(count * pools)
            spans.append((weights[-1] - weights[0]) * (1_000_000 / weights[0]) * pools)
    for weight, count in weight_counts.items():
        model.add(sum(slot for (w, _, _), entries in slots.items() if w == weight for slot in entries) == count)

    if len(age_options) == 1:
        assigned, objectives = dense_weight_matches(model, slots, children)
    else:
        assigned, objectives = dense_joint_matches(model, slots, children)
    solver = optimize(model, objectives, sum(spans), time_limit)
    queues = defaultdict(deque)
    for slot, matches in assigned.items():
        for preference, matched in matches.items():
            weight = slot[0]
            queues[slot].extend(children[weight, preference].popleft() for _ in range(solver.value(matched)))
    remaining = defaultdict(deque)
    for (weight, _), ids in children.items():
        remaining[weight].extend(ids)
    eligible = range(len(classes))
    result = []
    for weights, age, pools in assignments:
        for _ in range(solver.value(pools)):
            total = sum(weights)
            group = []
            for weight in weights:
                slot = weight, opponent_direction(total, weight, 5), age
                group.append((queues[slot] or remaining[weight]).popleft())
            selected = preferred_class(eligible, class_ages, [by_id[pid] for pid in group])
            result.append(PlannedPool(tuple(group), classes[selected].name))
    return result


def dense_weight_matches(model, slots, children):
    assigned, matches = {}, []
    for slot, places in slots.items():
        weight, direction, _ = slot
        count = len(children[weight, direction])
        if direction != "balanced" and count:
            matched = model.new_int_var(0, count, "")
            model.add(matched <= sum(places))
            assigned[slot] = {direction: matched}
            matches.append(matched)
    return assigned, [-sum(matches)]


def dense_joint_matches(model, slots, children):
    assigned, weight_matches, class_matches = {}, [], []
    used = defaultdict(list)
    for slot, places in slots.items():
        weight, direction, age = slot
        matches = {}
        # Ein Kind belegt genau einen Platz. Für Plätze, die keinen Wunsch
        # erfüllen, bleibt die Zuordnung bis nach der Optimierung frei.
        for preference in sorted({direction, age} - {"balanced"}):
            count = len(children[weight, preference])
            if not count:
                continue
            matched = model.new_int_var(0, count, "")
            matches[preference] = matched
            used[weight, preference].append(matched)
            if preference == direction:
                weight_matches.append(matched)
            if preference == age:
                class_matches.append(matched)
        if matches:
            model.add(sum(matches.values()) <= sum(places))
            assigned[slot] = matches
    for request, matches in used.items():
        model.add(sum(matches) <= len(children[request]))
    return assigned, [-sum(weight_matches), -sum(class_matches)]


def optimize(model, objectives, final_objective, time_limit):
    solver = cp_model.CpSolver()
    solver.parameters.num_search_workers = 1
    solver.parameters.random_seed = 0
    solver.parameters.max_deterministic_time = time_limit
    # Vorherige Optima festschreiben: kein nachrangiger Vorteil wiegt sie auf.
    for stage, objective in enumerate([*objectives, final_objective]):
        model.minimize(objective)
        status = solver.solve(model)
        if status != cp_model.OPTIMAL:
            raise RuleError("Die automatische Einteilung konnte innerhalb des Rechenlimits nicht "
                            "vollständig optimiert werden. Bitte die betroffenen Gruppen manuell "
                            "einteilen oder die Altersklassen enger festlegen. Es wurde nichts neu verteilt.")
        if stage < len(objectives):
            model.add(objective == solver.value(objective))
            model.clear_hints()
            for index in range(len(model.proto.variables)):
                variable = model.get_int_var_from_proto_index(index)
                model.add_hint(variable, solver.value(variable))
    return solver
