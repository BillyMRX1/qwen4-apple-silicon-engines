"""Agent task `small` (single-file implementation + two library bugs): invlib.

The parser skips the header line incorrectly and truncates float prices to cents; summarize() is unimplemented.
Visible tests fail at start; hidden tests grade the result with the original test files restored.
Identical to the historical 2026-12-11 task."""

FILES = {
    "invlib/__init__.py": "",
    "invlib/models.py": (
        "from dataclasses import dataclass\n\n\n@dataclass(frozen=True)\nclass Record:\n    sku: str\n    qty: int\n"
        "    unit_cents: int\n    category: str\n\n    @property\n    def total_cents(self) -> int:\n"
        "        return self.qty * self.unit_cents\n"),
    "invlib/parser.py": (
        '"""Parse inventory CSV text: `sku,qty,price,category` with an optional header line."""\n'
        "from invlib.models import Record\n\n\ndef parse_line(line: str) -> Record:\n"
        "    sku, qty, price, category = [p.strip() for p in line.split(',')]\n"
        "    return Record(sku, int(qty), int(float(price) * 100), category)\n\n\n"
        "def parse(text: str) -> list[Record]:\n    records = []\n    for line in text.splitlines():\n"
        "        if not line.strip() or line.lstrip().startswith('#'):\n            continue\n"
        "        records.append(parse_line(line))\n    return records\n"),
    "invlib/report.py": (
        "from invlib.models import Record\n\n\n"
        "def summarize(records: list[Record], bulk_threshold: int = 10, bulk_discount_pct: int = 5) -> dict:\n"
        '    """Summarize records per category.\n\n'
        "    Returns a dict keyed by category name (insertion order sorted alphabetically). Each value is\n"
        '    {"items": total quantity, "gross_cents": sum of total_cents, "net_cents": gross after discounts}.\n'
        "    A record whose qty >= bulk_threshold gets bulk_discount_pct percent off its own total; the\n"
        "    discount in cents is rounded down (floor) per record. Categories are case-insensitive and\n"
        "    reported in lowercase.\n"
        '    """\n    raise NotImplementedError\n'),
    "tests/test_parser.py": (
        "from invlib.parser import parse\n\n\ndef test_header_is_skipped():\n"
        "    recs = parse('sku,qty,price,category\\nA1,2,3.50,Tools\\n')\n    assert len(recs) == 1\n"
        "    assert recs[0].unit_cents == 350\n\n\ndef test_cents_exact():\n"
        "    recs = parse('B2,1,19.99,toys\\nC3,3,0.29,Toys\\n')\n"
        "    assert [r.unit_cents for r in recs] == [1999, 29]\n"),
    "tests/test_report.py": (
        "from invlib.parser import parse\nfrom invlib.report import summarize\n\n\ndef test_summary_basic():\n"
        "    recs = parse('A1,2,3.50,Tools\\nB2,1,19.99,toys\\nC3,10,1.00,Toys\\n')\n    s = summarize(recs)\n"
        "    assert list(s) == ['tools', 'toys']\n"
        "    assert s['tools'] == {'items': 2, 'gross_cents': 700, 'net_cents': 700}\n"
        "    assert s['toys'] == {'items': 11, 'gross_cents': 2999, 'net_cents': 2949}\n"),
    "pytest.ini": "[pytest]\naddopts = -q\n",
}

HIDDEN = (
    "from invlib.parser import parse\nfrom invlib.report import summarize\n\n\n"
    "def test_hidden_threshold_and_floor():\n"
    "    s = summarize(parse('X,9,1.11,a\\nY,10,1.11,A\\n'), bulk_threshold=10, bulk_discount_pct=7)\n"
    "    assert s == {'a': {'items': 19, 'gross_cents': 2109, 'net_cents': 2109 - (1110 * 7 // 100)}}\n\n\n"
    "def test_hidden_empty():\n    assert summarize([]) == {}\n\n\n"
    "def test_hidden_order_and_comments():\n"
    "    s = summarize(parse('# c\\nsku,qty,price,category\\n\\nZ,1,0.10,zeta\\nB,1,0.20,Beta\\n'))\n"
    "    assert list(s) == ['beta', 'zeta']\n\n\n"
    "def test_hidden_cents_many():\n"
    "    assert [r.unit_cents for r in parse('a,1,0.57,x\\nb,1,4.35,x\\nc,1,1.15,x\\n')] == [57, 435, 115]\n"
)

TASK = ("The test suite of this Python repository fails. Inspect the code, implement `summarize` in "
        "invlib/report.py exactly as its docstring specifies, and fix any bugs in the library so that every "
        "test passes. Run the tests with `python -m pytest` and keep iterating until they all pass. "
        "Do not modify anything under tests/. Finish with a one-paragraph summary of what you changed.")
