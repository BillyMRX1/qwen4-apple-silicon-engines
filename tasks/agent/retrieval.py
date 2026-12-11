"""Agent task `retrieval` (long-context code retrieval + multi-turn repository understanding).

A ~76K-token (61 files) gateway service: a few core modules plus deterministic filler plugins and a deprecated decoy
(`gateway/legacy/retry.py`, which reads a similarly named but unused setting).
Turn 1 (new session): map the repository into ARCHITECTURE.md (how RETRY_BUDGET_MS flows to the upstream client,
and the request path). Turn 2 (same session, `--session-id`): add a per-route retry-budget override in the right
module. Hidden tests check the behaviour and the note. Deterministic: identical files on every run.
"""
from __future__ import annotations

import random

CORE = {
    "gateway/__init__.py": "",
    "gateway/settings.py": (
        "import os\n\n"
        "# Every setting can be overridden with an environment variable named GW_<NAME>.\n"
        "DEFAULTS = {\"RETRY_BUDGET_MS\": 2000, \"TIMEOUT_MS\": 5000, \"MAX_RETRIES\": 3}\n\n\n"
        "def get(name: str) -> int:\n"
        "    return int(os.environ.get(\"GW_\" + name, DEFAULTS[name]))\n"),
    "gateway/core/__init__.py": "",
    "gateway/core/backoff.py": (
        "from gateway import settings\n\n\n"
        "def delays(budget_ms: int, max_retries: int) -> list[int]:\n"
        "    \"\"\"Exponential backoff delays in ms (100, 200, 400, ...) whose sum stays within budget_ms.\"\"\"\n"
        "    out, d, total = [], 100, 0\n"
        "    for _ in range(max_retries):\n"
        "        if total + d > budget_ms:\n"
        "            break\n"
        "        out.append(d)\n"
        "        total += d\n"
        "        d *= 2\n"
        "    return out\n\n\n"
        "def plan_for(route) -> list[int]:\n"
        "    \"\"\"Retry plan (delays before each retry) for a route.\"\"\"\n"
        "    budget = settings.get(\"RETRY_BUDGET_MS\")\n"
        "    return delays(budget, settings.get(\"MAX_RETRIES\"))\n"),
    "gateway/routes.py": (
        "from dataclasses import dataclass\n\n\n"
        "@dataclass(frozen=True)\n"
        "class Route:\n"
        "    path: str\n"
        "    upstream: str\n\n\n"
        "ROUTES = [\n"
        "    Route(\"/orders\", \"orders-svc\"),\n"
        "    Route(\"/payments\", \"payments-svc\"),\n"
        "    Route(\"/search\", \"search-svc\"),\n"
        "]\n\n\n"
        "def find(path: str) -> Route:\n"
        "    for r in ROUTES:\n"
        "        if path == r.path or path.startswith(r.path + \"/\"):\n"
        "            return r\n"
        "    raise KeyError(path)\n"),
    "gateway/clients/__init__.py": "",
    "gateway/clients/upstream.py": (
        "from gateway.core.backoff import plan_for\n\n\n"
        "class UpstreamClient:\n"
        "    \"\"\"Calls an upstream service through a transport, retrying on ConnectionError per the route's plan.\"\"\"\n\n"
        "    def __init__(self, transport):\n"
        "        self.transport = transport\n\n"
        "    def call(self, route, payload):\n"
        "        last = None\n"
        "        for delay in [0] + plan_for(route):\n"
        "            if delay:\n"
        "                self.transport.sleep(delay)\n"
        "            try:\n"
        "                return self.transport.send(route.upstream, payload)\n"
        "            except ConnectionError as e:\n"
        "                last = e\n"
        "        raise last\n"),
    "gateway/storage/__init__.py": "",
    "gateway/storage/audit.py": (
        "class AuditLog:\n"
        "    def __init__(self):\n"
        "        self.entries = []\n\n"
        "    def record(self, path, status):\n"
        "        self.entries.append((path, status))\n"),
    "gateway/middleware.py": (
        "def normalize(path: str) -> str:\n"
        "    \"\"\"Collapse duplicate slashes and strip a trailing slash.\"\"\"\n"
        "    while \"//\" in path:\n"
        "        path = path.replace(\"//\", \"/\")\n"
        "    return path.rstrip(\"/\") or \"/\"\n"),
    "gateway/server.py": (
        "from gateway import middleware, routes\n"
        "from gateway.clients.upstream import UpstreamClient\n"
        "from gateway.storage.audit import AuditLog\n\n\n"
        "class Gateway:\n"
        "    \"\"\"Request path: normalize -> route lookup -> UpstreamClient.call (with retries) -> AuditLog.\"\"\"\n\n"
        "    def __init__(self, transport):\n"
        "        self.client = UpstreamClient(transport)\n"
        "        self.audit = AuditLog()\n\n"
        "    def handle(self, path, payload):\n"
        "        path = middleware.normalize(path)\n"
        "        route = routes.find(path)\n"
        "        try:\n"
        "            result = self.client.call(route, payload)\n"
        "        except ConnectionError:\n"
        "            self.audit.record(path, 502)\n"
        "            raise\n"
        "        self.audit.record(path, 200)\n"
        "        return result\n"),
    "gateway/legacy/__init__.py": "",
    "gateway/legacy/retry.py": (
        "\"\"\"DEPRECATED: the v1 retry helper. Not used by the gateway; kept for the v1 SDK only.\"\"\"\n"
        "import os\n\n"
        "RETRY_BUDGET = int(os.environ.get(\"GW_RETRY_BUDGET\", \"1000\"))\n\n\n"
        "def legacy_delays(n: int) -> list[int]:\n"
        "    return [RETRY_BUDGET // max(1, n)] * n\n"),
    "tests/__init__.py": "",
    "tests/test_backoff.py": (
        "from gateway.core.backoff import delays\n\n\n"
        "def test_delays_fit_budget():\n"
        "    assert delays(2000, 3) == [100, 200, 400]\n"
        "    assert delays(350, 5) == [100, 200]\n"
        "    assert delays(50, 3) == []\n"),
    "tests/test_server.py": (
        "import pytest\n\n"
        "from gateway.server import Gateway\n\n\n"
        "class FlakyTransport:\n"
        "    def __init__(self, failures):\n"
        "        self.failures, self.slept, self.sent = failures, [], 0\n\n"
        "    def sleep(self, ms):\n"
        "        self.slept.append(ms)\n\n"
        "    def send(self, upstream, payload):\n"
        "        self.sent += 1\n"
        "        if self.failures:\n"
        "            self.failures -= 1\n"
        "            raise ConnectionError(upstream)\n"
        "        return {\"upstream\": upstream, \"echo\": payload}\n\n\n"
        "def test_retries_then_succeeds():\n"
        "    t = FlakyTransport(2)\n"
        "    g = Gateway(t)\n"
        "    assert g.handle(\"//orders/42/\", {\"a\": 1})[\"upstream\"] == \"orders-svc\"\n"
        "    assert t.slept == [100, 200]\n"
        "    assert g.audit.entries == [(\"/orders/42\", 200)]\n\n\n"
        "def test_gives_up():\n"
        "    t = FlakyTransport(10)\n"
        "    with pytest.raises(ConnectionError):\n"
        "        Gateway(t).handle(\"/search\", {})\n"
        "    assert t.sent == 4\n"),
}

_VERBS = ["validate", "render", "collect", "normalize", "score", "merge", "filter", "summarize", "encode", "decode"]
_NOUNS = ["header", "token", "quota", "label", "metric", "span", "tenant", "region", "shard", "cursor", "policy", "batch"]


def _plugin(i: int, rng: random.Random) -> str:
    noun = _NOUNS[i % len(_NOUNS)]
    lines = [f'"""Plugin {i:02d}: {noun} processing for the gateway pipeline (hooks are registered at import)."""',
             "from __future__ import annotations", "", "import re", "from dataclasses import dataclass, field", "", "",
             "@dataclass", f"class {noun.capitalize()}Stats{i:02d}:", "    seen: int = 0", "    rejected: int = 0",
             "    notes: list[str] = field(default_factory=list)", "", ""]
    for j in range(9):
        verb = _VERBS[(i + j) % len(_VERBS)]
        k = rng.randint(2, 9)
        lines += [f"def {verb}_{noun}_{j}(values: list[str], stats: {noun.capitalize()}Stats{i:02d} | None = None) -> list[str]:",
                  f'    """{verb.capitalize()} {noun} values: drop blanks, cap length at {k * 8}, record rejections."""',
                  "    out = []",
                  "    for v in values:",
                  "        v = v.strip()",
                  f"        if not v or len(v) > {k * 8}:",
                  "            if stats is not None:",
                  "                stats.rejected += 1",
                  "            continue",
                  f"        if re.search(r'[^A-Za-z0-9_.:-]', v) and {j % 2 == 0}:",
                  f"            v = re.sub(r'[^A-Za-z0-9_.:-]', '_', v)",
                  "        out.append(v.lower() if " + str(j % 3 == 0) + " else v)",
                  "    if stats is not None:",
                  "        stats.seen += len(values)",
                  "    return out", "", ""]
    lines += [f"HOOKS = [{', '.join(f'{_VERBS[(i + j) % len(_VERBS)]}_{noun}_{j}' for j in range(9))}]", ""]
    return "\n".join(lines)


def build_files() -> dict:
    rng = random.Random(4242)
    files = dict(CORE)
    files["gateway/plugins/__init__.py"] = ""
    for i in range(44):
        files[f"gateway/plugins/p{i:02d}_{_NOUNS[i % len(_NOUNS)]}.py"] = _plugin(i, rng)
    return files


FILES = build_files()

TURNS = [
    ("Read this repository and write ARCHITECTURE.md. It must explain (1) exactly which module reads the "
     "RETRY_BUDGET_MS setting and how that value flows into the retries performed by the upstream HTTP client, "
     "naming the functions involved, and (2) the request path from gateway/server.py to the audit log. "
     "Be precise: ignore code that is not actually used by the gateway. Do not modify any code in this turn."),
    ("Now implement a per-route retry budget override. Add an optional field `retry_budget_ms: int | None = None` "
     "to `Route`. When a route sets it, that value must be used instead of the global RETRY_BUDGET_MS setting when "
     "the retry plan is computed; when it is None, behaviour must stay exactly as before. Make the change where "
     "the budget is actually resolved, keep the existing tests passing (`python -m pytest`), and do not modify "
     "anything under tests/."),
]
TASK = TURNS[0]

HIDDEN = (
    "import pathlib\n\n"
    "from gateway.core.backoff import plan_for\n"
    "from gateway.routes import Route\n"
    "from gateway.server import Gateway\n\n\n"
    "def test_route_override():\n"
    "    assert plan_for(Route('/x', 'svc', retry_budget_ms=350)) == [100, 200]\n"
    "    assert plan_for(Route('/x', 'svc', retry_budget_ms=50)) == []\n"
    "    assert plan_for(Route('/y', 'svc')) == [100, 200, 400]\n\n\n"
    "def test_override_used_by_client():\n"
    "    from gateway import routes\n"
    "    class T:\n"
    "        def __init__(self): self.slept, self.n = [], 0\n"
    "        def sleep(self, ms): self.slept.append(ms)\n"
    "        def send(self, u, p):\n"
    "            self.n += 1\n"
    "            raise ConnectionError(u)\n"
    "    old = routes.ROUTES[:]\n"
    "    routes.ROUTES[:] = [Route('/orders', 'orders-svc', retry_budget_ms=150)]\n"
    "    try:\n"
    "        t = T()\n"
    "        try:\n"
    "            Gateway(t).handle('/orders', {})\n"
    "        except ConnectionError:\n"
    "            pass\n"
    "        assert t.slept == [100] and t.n == 2\n"
    "    finally:\n"
    "        routes.ROUTES[:] = old\n\n\n"
    "def test_architecture_note():\n"
    "    t = (pathlib.Path(__file__).resolve().parents[1] / 'ARCHITECTURE.md').read_text().lower()\n"
    "    assert 'backoff' in t and 'plan_for' in t and 'retry_budget_ms' in t and 'upstream' in t\n"
    "    assert 'audit' in t\n"
)

REFERENCE = {
    "gateway/routes.py": CORE["gateway/routes.py"].replace(
        "    upstream: str\n\n\n", "    upstream: str\n    retry_budget_ms: int | None = None\n\n\n"),
    "gateway/core/backoff.py": CORE["gateway/core/backoff.py"].replace(
        '    budget = settings.get("RETRY_BUDGET_MS")\n',
        '    budget = getattr(route, "retry_budget_ms", None)\n    if budget is None:\n'
        '        budget = settings.get("RETRY_BUDGET_MS")\n'),
    "ARCHITECTURE.md": ("gateway/core/backoff.py plan_for reads RETRY_BUDGET_MS via settings.get and computes delays; "
                        "UpstreamClient.call in clients/upstream.py retries per plan_for. Path: server -> middleware -> "
                        "routes.find -> upstream -> audit.\n"),
}
