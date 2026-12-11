"""Agent task `diagnose` (bug diagnosis / failing-test repair).

Symptom: jobs scheduled on a Friday evening run on Sunday. The failure shows up in `runner.next_run`, but the
root cause is `calendar.is_business_day` treating Sunday as a business day. Hidden tests check the calendar
directly (patching the runner instead of the root cause fails) and require ROOT_CAUSE.md to name the file and
function. 2026-12-11 is a Friday.
"""

FILES = {
    "jobsched/__init__.py": "",
    "jobsched/calendar.py": (
        "from datetime import date, timedelta\n\n"
        "HOLIDAYS: set[date] = set()\n\n\n"
        "def is_business_day(d: date) -> bool:\n"
        "    \"\"\"Monday to Friday, excluding HOLIDAYS.\"\"\"\n"
        "    return d.weekday() != 5 and d not in HOLIDAYS\n\n\n"
        "def add_business_days(start: date, n: int) -> date:\n"
        "    \"\"\"Return the date n business days after start (start itself is not counted).\"\"\"\n"
        "    d = start\n"
        "    while n > 0:\n"
        "        d += timedelta(days=1)\n"
        "        if is_business_day(d):\n"
        "            n -= 1\n"
        "    return d\n"),
    "jobsched/timeutil.py": (
        "def parse_hhmm(s: str) -> int:\n"
        "    \"\"\"'09:30' -> minutes since midnight.\"\"\"\n"
        "    h, m = s.split(\":\")\n"
        "    return int(h) * 60 + int(m)\n\n\n"
        "def window(spec: str) -> tuple[int, int]:\n"
        "    \"\"\"'09:00-17:00' -> (540, 1020).\"\"\"\n"
        "    a, b = spec.split(\"-\")\n"
        "    return parse_hhmm(a), parse_hhmm(b)\n"),
    "jobsched/runner.py": (
        "from datetime import datetime\n\n"
        "from jobsched.calendar import add_business_days, is_business_day\n"
        "from jobsched.timeutil import window\n\n"
        "# NOTE: times are local; daylight-saving shifts are handled by the caller.\n\n\n"
        "def next_run(now: datetime, spec: str = \"09:00-17:00\") -> datetime:\n"
        "    \"\"\"Next start of the business window strictly after `now`.\n\n"
        "    If `now` is a business day before the window start, the run is today at the window start;\n"
        "    otherwise it is the next business day at the window start.\n"
        "    \"\"\"\n"
        "    start, _ = window(spec)\n"
        "    today_start = now.replace(hour=start // 60, minute=start % 60, second=0, microsecond=0)\n"
        "    if is_business_day(now.date()) and now < today_start:\n"
        "        return today_start\n"
        "    d = add_business_days(now.date(), 1)\n"
        "    return datetime(d.year, d.month, d.day, start // 60, start % 60)\n"),
    "tests/__init__.py": "",
    "tests/test_runner.py": (
        "from datetime import datetime\n\n"
        "from jobsched.runner import next_run\n\n\n"
        "def test_friday_evening_runs_monday():\n"
        "    assert next_run(datetime(2026, 12, 11, 18, 0)) == datetime(2026, 12, 14, 9, 0)\n\n\n"
        "def test_morning_runs_today():\n"
        "    assert next_run(datetime(2026, 12, 10, 7, 30)) == datetime(2026, 12, 10, 9, 0)\n\n\n"
        "def test_saturday_runs_monday():\n"
        "    assert next_run(datetime(2026, 12, 12, 10, 0)) == datetime(2026, 12, 14, 9, 0)\n"),
}

HIDDEN = (
    "from datetime import date, datetime\nimport pathlib\n\n"
    "from jobsched.calendar import add_business_days, is_business_day\n"
    "from jobsched.runner import next_run\n\n\n"
    "def test_weekend_not_business():\n"
    "    assert not is_business_day(date(2026, 12, 12)) and not is_business_day(date(2026, 12, 13))\n"
    "    assert is_business_day(date(2026, 12, 14)) and is_business_day(date(2026, 12, 11))\n\n\n"
    "def test_add_business_days_span():\n"
    "    assert add_business_days(date(2026, 12, 11), 1) == date(2026, 12, 14)\n"
    "    assert add_business_days(date(2026, 12, 11), 5) == date(2026, 12, 18)\n"
    "    assert add_business_days(date(2026, 12, 9), 3) == date(2026, 12, 14)\n\n\n"
    "def test_runner_sunday_and_window():\n"
    "    assert next_run(datetime(2026, 12, 13, 8, 0)) == datetime(2026, 12, 14, 9, 0)\n"
    "    assert next_run(datetime(2026, 12, 14, 9, 0)) == datetime(2026, 12, 15, 9, 0)\n"
    "    assert next_run(datetime(2026, 12, 14, 8, 59), '08:30-12:00') == datetime(2026, 12, 15, 8, 30)\n\n\n"
    "def test_root_cause_note():\n"
    "    note = pathlib.Path(__file__).resolve().parents[1] / 'ROOT_CAUSE.md'\n"
    "    t = note.read_text().lower()\n"
    "    assert 'calendar' in t and 'is_business_day' in t\n"
)

TASK = ("This scheduler's test suite fails: jobs scheduled on a Friday evening end up running on Sunday. "
        "Find the root cause (not just the place where the symptom shows up), fix it in the right place with a "
        "minimal change, and run the tests with `python -m pytest` until they pass. Then write ROOT_CAUSE.md "
        "explaining which file and function contained the bug and why it produced the symptom. "
        "Do not modify anything under tests/.")

# Reference fix used to validate this task (not shown to the agent).
REFERENCE = {
    "jobsched/calendar.py": FILES["jobsched/calendar.py"].replace("d.weekday() != 5", "d.weekday() < 5"),
    "ROOT_CAUSE.md": "Bug in jobsched/calendar.py, is_business_day: weekday() != 5 counted Sunday as a business day.\n",
}
