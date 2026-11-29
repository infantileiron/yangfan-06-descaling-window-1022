"""Shared patrol and work-order vocabulary for the calendar and estimate."""

FIXTURES = ("壁挂式", "台面式", "落地式")
HARDNESS_BANDS = ("低", "中", "高")
PRIORITIES = ("高", "中", "常规")
ACCESS_TYPES = ("直接进场", "前台登记")
GRADES = (0, 1, 2, 3, 4)
CREW_SIZES = (1, 2)


def crew_value(row: dict) -> int | None:
    """Read the actual on-site headcount, returning None for a blank or invalid value."""
    value = row.get("crew_size")
    if value is None or value == "":
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if number != int(number) or int(number) not in CREW_SIZES:
        return None
    return int(number)


def completed_crew(row: dict) -> int | None:
    """Crew size for a completed visit. Unknown stays None so it joins neither comparison group."""
    if "crew_size" not in row:
        return None
    return crew_value(row)
