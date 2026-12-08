# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.2.0] - 2026-12-08

### Added
- `verifylit mcp` stdio server with offline demo, span search, claim submission, deterministic number verification, evidence listing, provenance tracing, and review tools.
- Pure-Python physical-dimension unit guard with SI prefixes, compound units, question-target inference, and optional `question` / `expected_unit` MCP arguments.
- Dimension regressions and benchmark coverage for the conductance-versus-conductivity mismatch.

### Changed
- The verified benchmark arm now deterministically flags the `tang` conductance answer: one numeric error caught, none missed, and one priority-review item.

## [0.1.0] - 2026-12-03

### Added
- `verifylit` CLI with `fetch`, `index`, `extract`, `verify`, `review`, `export`, and `demo` commands plus `--version` (`-V`).
- Multi-source open-access retrieval (`fetchers.py`) for Europe PMC (JATS XML), arXiv (Atom + PDF), and OpenAlex (OA PDFs).
- Deterministic `source_spans_v1` character-offset indexer (`indexer.py`) for JATS prose/table rows and Poppler `pdftotext` PDFs.
- Constrained span selection and SQLite evidence store (`pipeline.py`, `storage.py`) with SHA-256 source and canonical text integrity checks.
- Bibliographic verification against Crossref/arXiv, lexical quantity/unit traceability, and optional blind semantic review (`verifier.py`).
- Interactive and non-interactive terminal review queue and Markdown/JSON report export.
- Paired 10-paper electrolyte benchmark (`benchmark/`), trace verification script (`examples/trace.py`), and offline test suite (`tests/`).
