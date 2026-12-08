# Using verifylit over MCP

`verifylit mcp` exposes `verifylit` over the Model Context Protocol (`stdio` transport) so coding and research agents can search indexed spans, submit claims, run deterministic numeric/unit checks, trace SHA-256 provenance, and record human review decisions without writing their own quotations.

## Installation

Install the optional `mcp` extra:

```sh
pip install 'verifylit[mcp]'
```

Start the server scoped to a runs directory (offline-safe by default):

```sh
verifylit mcp --run-root /path/to/runs
```

Pass `--allow-network` only if you want `verifylit_submit_claim` to perform live Crossref or arXiv bibliography lookups for runs that do not use bundled `offline_references`.

## Client configuration

### Factory Droid

Add `verifylit` to your MCP server configuration (for example `.factory/mcp.json` or `~/.factory/mcp.json`):

```json
{
  "mcpServers": {
    "verifylit": {
      "command": "verifylit",
      "args": ["mcp", "--run-root", "/path/to/runs"]
    }
  }
}
```

### Claude Code

Add to `.mcp.json` in your project or `~/.claude.json`:

```json
{
  "mcpServers": {
    "verifylit": {
      "command": "verifylit",
      "args": ["mcp", "--run-root", "/path/to/runs"]
    }
  }
}
```

### Cursor

Add to `.cursor/mcp.json`:

```json
{
  "mcpServers": {
    "verifylit": {
      "command": "verifylit",
      "args": ["mcp", "--run-root", "/path/to/runs"]
    }
  }
}
```

> If `verifylit` is installed inside a virtual environment, set `"command"` to the full path of `.venv/bin/verifylit`.

## Tools and resources

All `run_dir` arguments are resolved relative to `--run-root`; path traversal outside `--run-root` is rejected.

| Tool | Purpose |
| --- | --- |
| `verifylit_demo(run_dir="verifylit-demo")` | Run the offline public-paper demo and export Markdown/JSON reports |
| `verifylit_search_spans(run_dir, query, limit=10)` | Search indexed spans in `evidence.sqlite` and return `span_id`, `paper_id`, `section`, `start`, `end`, and `quote` |
| `verifylit_submit_claim(run_dir, question, span_id, claim)` | Validate `span_id`, store the claim, slice the exact quote, and run deterministic verification |
| `verifylit_verify_number(claim, source_quote, question="", expected_unit=None)` | Stateless check of numbers, qualifiers, ranges, units, and optional target physical dimensions |
| `verifylit_list_evidence(run_dir, status="all")` | List stored claims filtered by `"all"`, `"flagged"`, or `"pass"` |
| `verifylit_trace_claim(run_dir, claim_id)` | Recompute raw and canonical SHA-256 hashes and verify `canonical[start:end]` |
| `verifylit_review_claim(run_dir, claim_id, decision, note="")` | Record `"approved"` or `"rejected"` with an optional reviewer note |

Read-only resource:

- `verifylit://run/{run_dir}/report.md` — returns the Markdown evidence report (`pipeline.markdown(pipeline.evidence(db))`).

## Example agent session

1. Create an offline demo run:
   - Call `verifylit_demo(run_dir="demo-run")` -> returns `total: 2`, `passed: 1`, `flagged: 1`, and both claim records.
2. Search indexed spans in that run:
   - Call `verifylit_search_spans(run_dir="demo-run", query="4.8 mS", limit=5)` -> returns `span_id` (`054a73ae1b22ef6ac2bd:0-94`) and exact `quote`.
3. Submit a grounded claim for a new question:
   - Call `verifylit_submit_claim(run_dir="demo-run", question="What room-temperature ionic conductivity is reported?", span_id="054a73ae1b22ef6ac2bd:0-94", claim="Ionic conductivity is 4.8 mS/cm at room temperature.")` -> slices the quote in Python and returns `status: "pass"`.
4. Trace a flagged claim back to raw bytes and canonical offsets:
   - Call `verifylit_trace_claim(run_dir="demo-run", claim_id="041722e50617e6d3")` -> confirms `ok: true` and all four SHA-256 / bounds / quote checks match.
5. Record the reviewer decision and read the report:
   - Call `verifylit_review_claim(run_dir="demo-run", claim_id="041722e50617e6d3", decision="rejected", note="Source reports millisiemens.")`.
   - Read resource `verifylit://run/demo-run/report.md`.
