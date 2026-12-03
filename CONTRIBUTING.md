# Contributing to verifylit

## Setup

Create a virtual environment and install the package with dev dependencies:

```sh
python -m venv .venv
. .venv/bin/activate
python -m pip install -e '.[dev]'
```

## Checks

All tests run offline without network access or API keys. Use `httpx.MockTransport` or monkeypatched fixtures for any new HTTP or model tests.

```sh
ruff check .
ruff format --check .
pytest -q
verifylit demo --out /tmp/verifylit-demo
python examples/trace.py /tmp/verifylit-demo 041722e50617e6d3
python benchmark/score.py --out /tmp/verifylit-results.json
```

## Pull request checklist

- Keep `src/verifylit/data/` fixtures and `benchmark/outputs/` unchanged unless updating benchmark results intentionally.
- Add offline unit tests in `tests/` for any new parser, fetcher, or CLI behavior.
- Ensure `ruff check .`, `ruff format --check .`, and `pytest -q` pass cleanly.
