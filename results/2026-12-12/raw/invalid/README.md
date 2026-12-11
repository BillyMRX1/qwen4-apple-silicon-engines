# Invalid raw files (kept, never aggregated)

- `agent_splash-incoai_015614.jsonl`: all 12 Pi runs ended in 0.1-0.3 s with 0 tokens and HTTP 401. Pi 1.9.1
  reads an environment variable in `models.json` `apiKey` only as `$NAME`; the profile passed the bare name, which
  Pi sent as a literal key. Fixed in `harness/agent.py` (2026-12-12 02:1x); the Track C run was repeated.
