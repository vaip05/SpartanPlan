"""Schedule search with Google OR-Tools CP-SAT.

Bundles are already filtered for closed sections, labs, and preference windows.
The solver picks a conflict-free set whose unit total is as close as possible
to the request, then a few different alternatives.
"""

from ortools.sat.python import cp_model

from spartanplan.config import UNIT_CAP
from spartanplan.scheduler import _materialize, _units_allowed, intervals, meetings_conflict

DAY_ORDER = ["Mon", "Tue", "Wed", "Thu", "Fri"]


def _bundle_units(meetings: list[dict]) -> int:
    return int(round(sum(meeting.get("units") or 0 for meeting in meetings)))


def _bundle_days(meetings: list[dict]) -> set[str]:
    found = set()
    for meeting in meetings:
        if meeting.get("mode") != "in_person":
            continue
        for days, _start, _end in intervals(meeting):
            found.update(day for day in days if day in DAY_ORDER)
    return found


def solve_bundles(groups: list[tuple[dict, list[list[dict]]]], prefs: dict, limit: int = 12) -> list[dict]:
    flat: list[dict] = []
    for course, bundles in groups:
        for meetings in bundles:
            flat.append({"course": course, "meetings": meetings, "units": _bundle_units(meetings)})
    if not flat:
        return []

    model = cp_model.CpModel()
    chosen = [model.NewBoolVar(f"b{index}") for index in range(len(flat))]
    for course, bundles in groups:
        indexes = [index for index, item in enumerate(flat) if item["course"]["course_id"] == course["course_id"]]
        if indexes:
            model.Add(sum(chosen[index] for index in indexes) <= 1)

    for left in range(len(flat)):
        for right in range(left + 1, len(flat)):
            if flat[left]["course"]["course_id"] == flat[right]["course"]["course_id"]:
                continue
            if any(meetings_conflict(a, b) for a in flat[left]["meetings"] for b in flat[right]["meetings"]):
                model.Add(chosen[left] + chosen[right] <= 1)

    units = sum(chosen[index] * flat[index]["units"] for index in range(len(flat)))
    allowed = sorted(int(value) for value in _units_allowed(prefs))
    if not allowed:
        return []
    unit_total = model.NewIntVar(0, UNIT_CAP, "units")
    model.Add(unit_total == units)
    model.AddAllowedAssignments([unit_total], [(value,) for value in allowed])

    users = {day: [] for day in DAY_ORDER}
    for index, item in enumerate(flat):
        for day in _bundle_days(item["meetings"]):
            users[day].append(index)
    day_vars = {}
    for day, indexes in users.items():
        if not indexes:
            continue
        day_vars[day] = model.NewBoolVar(day)
        model.Add(day_vars[day] <= sum(chosen[index] for index in indexes))
        for index in indexes:
            model.Add(day_vars[day] >= chosen[index])
    cap = prefs.get("max_campus_days")
    if isinstance(cap, int) and day_vars:
        model.Add(sum(day_vars.values()) <= cap)

    target = int(prefs.get("units") or 0)
    deviation = model.NewIntVar(0, UNIT_CAP, "deviation")
    model.Add(deviation >= units - target)
    model.Add(deviation >= target - units)
    objective = []
    for index, item in enumerate(flat):
        seats = sum(int(meeting.get("seats_open") or 0) for meeting in item["meetings"])
        open_meetings = sum(1 for meeting in item["meetings"] if meeting.get("status") == "open" and (meeting.get("seats_open") or 0) > 0)
        priority = int(item["course"].get("priority") or 3)
        # An open section outranks any full section. Full sections fill a course only when nothing open fits.
        objective.append(chosen[index] * (open_meetings * 100000 + seats + max(0, 6 - priority) * 40))
    model.Maximize(sum(objective) - deviation * 1000000)

    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = 2.0
    solver.parameters.num_search_workers = 1
    solver.parameters.random_seed = 1
    found: list[dict] = []
    seen: set[tuple] = set()
    for _ in range(limit):
        status = solver.Solve(model)
        if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            break
        picked = [index for index, var in enumerate(chosen) if solver.Value(var)]
        if not picked:
            break
        meetings = [meeting for index in picked for meeting in flat[index]["meetings"]]
        schedule = _materialize(meetings, prefs)
        if schedule is not None:
            key = tuple(schedule["class_numbers"])
            if key not in seen:
                seen.add(key)
                schedule["solver"] = "ortools"
                found.append(schedule)
        model.Add(sum(chosen[index] for index in picked) <= len(picked) - 1)
    return found
