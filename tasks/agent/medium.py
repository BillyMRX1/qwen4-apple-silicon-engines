"""Medium agentic task: a 5-module ledger package with 4 bugs spread across modules and one
unimplemented feature (statement formatting). Visible tests fail in several places; hidden tests grade."""

FILES = {
    "ledger/__init__.py": "",
    "ledger/money.py": (
        '"""Money parsing. Amounts are integer cents."""\n\n\n'
        "def parse_amount(text: str) -> int:\n"
        '    """Parse a human amount into integer cents.\n\n'
        "    Accepts an optional leading '$', thousands separators (','), an optional leading '-',\n"
        "    and accounting negatives in parentheses, e.g. '(45.00)' == -4500. At most two decimals.\n"
        '    """\n'
        "    s = text.strip().lstrip('$')\n"
        "    neg = s.startswith('-')\n"
        "    s = s.lstrip('-')\n"
        "    whole, _, frac = s.partition('.')\n"
        "    cents = int(whole) * 100 + int((frac + '00')[:2])\n"
        "    return -cents if neg else cents\n"),
    "ledger/fx.py": (
        '"""Currency conversion. `rates` maps currency -> units of that currency per 1 USD."""\n\n\n'
        "def convert(cents: int, src: str, dst: str, rates: dict[str, float]) -> int:\n"
        '    """Convert integer cents (minor units) from src to dst. Rounds half away from zero.\n\n'
        "    JPY has no minor unit: its amounts are whole yen stored as integers (1 == 1 yen).\n"
        '    """\n'
        "    if src == dst:\n        return cents\n"
        "    major = cents / (1 if src == 'JPY' else 100)\n"
        "    usd = major * rates[src]\n"
        "    out = usd / rates[dst]\n"
        "    return round(out * (1 if dst == 'JPY' else 100))\n"),
    "ledger/accounts.py": (
        "from dataclasses import dataclass, field\n\nfrom ledger.fx import convert\n\n\n"
        "class InsufficientFunds(Exception):\n    pass\n\n\n"
        "@dataclass(frozen=True)\nclass Txn:\n    id: str\n    account: str\n    day: str  # YYYY-MM-DD\n"
        "    kind: str  # 'credit' or 'debit'\n    amount: int  # minor units of `currency`\n    currency: str\n\n\n"
        "@dataclass\nclass Account:\n    id: str\n    currency: str\n    overdraft_limit: int = 0  # minor units; balance may go down to -limit\n"
        "    balance: int = 0\n    history: list = field(default_factory=list)  # (txn, balance_after)\n\n\n"
        "class Ledger:\n"
        "    def __init__(self, rates: dict[str, float]):\n        self.rates = rates\n        self.accounts: dict[str, Account] = {}\n\n"
        "    def open(self, account_id: str, currency: str, overdraft_limit: int = 0) -> Account:\n"
        "        acct = Account(account_id, currency, overdraft_limit)\n        self.accounts[account_id] = acct\n        return acct\n\n"
        "    def post(self, txn: Txn) -> int:\n"
        '        """Apply txn to its account and return the new balance.\n\n'
        "        Posting is idempotent: a txn id that was already posted is ignored (balance unchanged).\n"
        "        The amount is converted into the account currency first. A debit that would take the\n"
        "        balance below -overdraft_limit raises InsufficientFunds and changes nothing.\n"
        '        """\n'
        "        acct = self.accounts[txn.account]\n"
        "        amt = convert(txn.amount, txn.currency, acct.currency, self.rates)\n"
        "        new = acct.balance + amt if txn.kind == 'credit' else acct.balance - amt\n"
        "        if new <= -acct.overdraft_limit and txn.kind == 'debit':\n"
        "            raise InsufficientFunds(txn.id)\n"
        "        acct.balance = new\n        acct.history.append((txn, new))\n        return new\n"),
    "ledger/report.py": (
        "from ledger.accounts import Ledger\n\n\n"
        "def fmt(minor: int, currency: str) -> str:\n"
        '    """Format minor units: 2 decimals with thousands separators (JPY: no decimals), minus sign\n'
        '    for negatives. Examples: 123456 USD -> \'1,234.56\'; -5 USD -> \'-0.05\'; 1500 JPY -> \'1,500\'."""\n'
        "    raise NotImplementedError\n\n\n"
        "def statement(ledger: Ledger, account_id: str) -> list[str]:\n"
        '    """One line per posted txn, in posting order: f"{day}  {KIND:<6}  {amount:>12}  {balance:>12}"\n'
        "    where KIND is 'CREDIT'/'DEBIT', amount is the converted amount in the account currency and\n"
        "    balance is the balance after the txn, both formatted with fmt(). Then a final line\n"
        '    f"{\'CLOSING\':<20}  {balance:>12}" with the current balance.\n'
        '    """\n'
        "    raise NotImplementedError\n"),
    "tests/test_money.py": (
        "import pytest\nfrom ledger.money import parse_amount\n\n\n"
        "@pytest.mark.parametrize('text,cents', [('12.34', 1234), ('$1,234.50', 123450), ('-7.5', -750),\n"
        "                                        ('(45.00)', -4500), ('0.05', 5)])\n"
        "def test_parse(text, cents):\n    assert parse_amount(text) == cents\n"),
    "tests/test_fx.py": (
        "from ledger.fx import convert\n\nRATES = {'USD': 1.0, 'EUR': 0.92, 'JPY': 150.0}\n\n\n"
        "def test_usd_to_eur():\n    assert convert(10000, 'USD', 'EUR', RATES) == 9200\n\n\n"
        "def test_eur_to_usd():\n    assert convert(9200, 'EUR', 'USD', RATES) == 10000\n\n\n"
        "def test_usd_to_jpy():\n    assert convert(250, 'USD', 'JPY', RATES) == 375\n\n\n"
        "def test_half_away_from_zero():\n    assert convert(5, 'USD', 'JPY', {'USD': 1.0, 'JPY': 50.0}) == 3\n"),
    "tests/test_accounts.py": (
        "import pytest\nfrom ledger.accounts import InsufficientFunds, Ledger, Txn\n\nRATES = {'USD': 1.0, 'EUR': 0.92, 'JPY': 150.0}\n\n\n"
        "def test_idempotent_post():\n    lg = Ledger(RATES)\n    lg.open('a', 'USD')\n"
        "    t = Txn('t1', 'a', '2026-01-01', 'credit', 1000, 'USD')\n    lg.post(t)\n    lg.post(t)\n"
        "    assert lg.accounts['a'].balance == 1000\n\n\n"
        "def test_overdraft_limit_is_inclusive():\n    lg = Ledger(RATES)\n    lg.open('a', 'USD', overdraft_limit=500)\n"
        "    assert lg.post(Txn('t1', 'a', '2026-01-01', 'debit', 500, 'USD')) == -500\n"
        "    with pytest.raises(InsufficientFunds):\n        lg.post(Txn('t2', 'a', '2026-01-02', 'debit', 1, 'USD'))\n"
        "    assert lg.accounts['a'].balance == -500\n\n\n"
        "def test_cross_currency_credit():\n    lg = Ledger(RATES)\n    lg.open('e', 'EUR')\n"
        "    assert lg.post(Txn('t1', 'e', '2026-01-01', 'credit', 10000, 'USD')) == 9200\n"),
    "tests/test_report.py": (
        "from ledger.accounts import Ledger, Txn\nfrom ledger.report import fmt, statement\n\n\n"
        "def test_fmt():\n    assert fmt(123456, 'USD') == '1,234.56'\n    assert fmt(-5, 'USD') == '-0.05'\n"
        "    assert fmt(1500, 'JPY') == '1,500'\n\n\n"
        "def test_statement():\n    lg = Ledger({'USD': 1.0, 'EUR': 0.92, 'JPY': 150.0})\n    lg.open('a', 'USD', overdraft_limit=10000)\n"
        "    lg.post(Txn('t1', 'a', '2026-03-01', 'credit', 250000, 'USD'))\n"
        "    lg.post(Txn('t2', 'a', '2026-03-02', 'debit', 300000, 'JPY'))\n"
        "    assert statement(lg, 'a') == [\n"
        "        '2026-03-01  CREDIT      2,500.00      2,500.00',\n"
        "        '2026-03-02  DEBIT       2,000.00        500.00',\n"
        "        'CLOSING                     500.00',\n    ]\n"),
    "pytest.ini": "[pytest]\naddopts = -q\n",
}

HIDDEN = (
    "import pytest\nfrom ledger.accounts import InsufficientFunds, Ledger, Txn\nfrom ledger.fx import convert\n"
    "from ledger.money import parse_amount\nfrom ledger.report import fmt, statement\n\n\n"
    "def test_h_parse_more():\n    assert parse_amount('(1,000.10)') == -100010\n"
    "    assert parse_amount(' 3 ') == 300\n\n\n"
    "def test_h_fx_round_negative():\n    assert convert(-5, 'USD', 'JPY', {'USD': 1.0, 'JPY': 50.0}) == -3\n"
    "    assert convert(1000, 'JPY', 'USD', {'USD': 1.0, 'JPY': 150.0}) == 667\n\n\n"
    "def test_h_failed_debit_not_recorded():\n    lg = Ledger({'USD': 1.0})\n    lg.open('a', 'USD')\n"
    "    with pytest.raises(InsufficientFunds):\n        lg.post(Txn('x', 'a', '2026-01-01', 'debit', 1, 'USD'))\n"
    "    assert lg.accounts['a'].history == [] and lg.accounts['a'].balance == 0\n"
    "    assert lg.post(Txn('x', 'a', '2026-01-02', 'credit', 5, 'USD')) == 5  # rejected id may be retried\n\n\n"
    "def test_h_fmt_edges():\n    assert fmt(0, 'USD') == '0.00'\n    assert fmt(-123456789, 'USD') == '-1,234,567.89'\n"
    "    assert fmt(-1500, 'JPY') == '-1,500'\n\n\n"
    "def test_h_statement_jpy_account():\n    lg = Ledger({'USD': 1.0, 'JPY': 150.0})\n    lg.open('j', 'JPY')\n"
    "    lg.post(Txn('t1', 'j', '2026-05-01', 'credit', 1000, 'USD'))\n"
    "    lg.post(Txn('t1', 'j', '2026-05-02', 'credit', 1000, 'USD'))\n"
    "    assert statement(lg, 'j') == ['2026-05-01  CREDIT         1,500         1,500', "
    "'CLOSING                      1,500']\n"
)

TASK = ("This Python repository (package `ledger/`) has a failing test suite. Read the code, fix the bugs in the "
        "library and implement the unimplemented functions in ledger/report.py exactly as their docstrings "
        "specify, so that every test passes. Run the tests with `python -m pytest` and keep iterating until "
        "they all pass. Do not modify anything under tests/. Finish with a short summary of each change.")
