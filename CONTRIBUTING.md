# Contributing to Mnemosyne

Thanks for your interest! Mnemosyne is local-first agent-native memory infrastructure. The project is in **alpha** (v0.x) — breaking changes are common between internal milestones; the public API stabilizes at v1.0.

## Development setup

```bash
git clone <repo-url>
cd mnemosyne
uv sync --all-extras
.venv/bin/python -m pip install pytest ruff pyright
.venv/bin/python -m pytest
```

## Running tests

```bash
.venv/bin/python -m pytest                              # unit + integration tests
.venv/bin/python -m tests.retrieval_eval.bench          # eval harness — recall@K table
.venv/bin/python -m pytest -m live                      # tests that hit real LLM APIs (skipped by default)
.venv/bin/python -m pytest -m mac                       # mac-source tests (macOS only, future)
```

## Code style

- `ruff format .` before committing
- `pyright src/` for type checking
- Test-driven: write the failing test first, then the implementation
- Commit prefixes: `feat:` / `fix:` / `docs:` / `refactor:` / `test:` / `chore:`
- Memory-store commits (made by `mnemosyne git commit`) use a different prefix family: `memory: add` / `memory: supersede` / `memory: compact` / `memory: source` / `memory: batch`

## Architecture references

- `SPEC.md` — original architectural spec
- `docs/superpowers/specs/` — design docs for major versions
- `docs/superpowers/plans/` — implementation plans

## Filing issues

Include: Mnemosyne version, Python version, OS, minimal reproduction, expected vs actual behavior.
