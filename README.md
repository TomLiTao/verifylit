# verifylit

`verifylit` extracts claims from open-access papers without letting a language model write the quotation.

## The idea

Typical LLM literature workflows ask a model to read papers and output summaries, quotes, and citations in one pass. That makes subtle errors easy to miss: a dropped unit prefix (`mS/cm` to `S/cm`), a silently rounded figure, a stripped bound (`≥` or `up to`), or an off-by-one publication year.

`verifylit` splits extraction from verification. Papers are saved as raw bytes with SHA-256 hashes and indexed into sentences and JATS table rows using character offsets `[start, end)`. The extractor model only returns a `span_id` and a claim; Python slices the quote directly from the stored canonical text. Before anything reaches the reader, code checks every number, qualifier, range, tolerance, and compound unit against that slice (keeping unfamiliar units intact so `4.8 W/mK` does not match `4.8 W`), and checks the DOI or arXiv ID, title, and year against Crossref or arXiv. A pure-Python physical-dimension guard compares recognized claim units with the question's target, so conductance cannot satisfy a conductivity question. Auxiliary conditions such as `25 °C` do not cause a mismatch when a target quantity is present, and unknown units are not assigned a guessed dimension. An optional `--semantic` pass sends only the question, sliced quote, and claim to a second model for a separate relevance and support check.

Everything stays in a single SQLite file (`evidence.sqlite`) alongside separate human review decisions, so any exported claim can be traced back to its exact bytes and character slice offline.

## Run the offline demo

In the bundled demo, “6.0 S/cm” looks plausible until the source slice shows “6.0 mS cm⁻¹”. The reviewer sees the claim, the exact source text, the unit mismatch, and the publication record together.

![Terminal output showing verifylit demo and the priority review queue.](docs/demo-review.svg)

Use Python 3.11 or later. Installation downloads dependencies unless they are already cached. After installation, the demo runs offline.

```sh
python -m venv .venv
. .venv/bin/activate
python -m pip install .
verifylit demo
verifylit review verifylit-demo --list
```

The demo writes `evidence.sqlite`, `evidence.md`, and `evidence.json` in `verifylit-demo/`. One claim passes and one is flagged. A clean install ran the demo in 0.12 seconds with network calls blocked. The two model selections and bibliography records are saved fixtures. The seeded unit swap demonstrates a failure independently of model behavior. The published excerpts, authors, and license are documented in the [fixture credits](docs/fixture-credits.md).

```sh
python examples/trace.py verifylit-demo 041722e50617e6d3
verifylit review verifylit-demo --claim-id 041722e50617e6d3 \
  --decision rejected --note "Source reports millisiemens."
verifylit export verifylit-demo --format markdown --out reviewed.md
```

The trace example reopens SQLite, checks both SHA-256 hashes, and compares the exported quotation with the canonical slice. The report stores the automatic finding and the review decision independently. [Example report](examples/evidence_report.md)

## Work with live papers

Install Poppler’s `pdftotext` executable for PDF sources. Europe PMC uses JATS XML. arXiv supplies Atom metadata and PDFs. OpenAlex supplies metadata and available open-access PDF links. Set `OPENALEX_API_KEY` if your OpenAlex access requires a key. A retrieval issue is recorded with its provider and appears in the terminal.

```sh
verifylit fetch "solid electrolyte ionic conductivity" --max-papers 10 --out run_01
verifylit index run_01
verifylit extract run_01 --question "What room-temperature ionic conductivity is reported?"
verifylit verify run_01 --check-crossref --check-numbers
verifylit review run_01
verifylit export run_01 --format json --out evidence.json
```

For live extraction set `VERIFYLIT_MODEL` to a model served by your OpenAI-compatible endpoint. Set `VERIFYLIT_BASE_URL` to its API base and `VERIFYLIT_API_KEY` to its key if required. The default base is `https://api.openai.com/v1`, which also accepts `OPENAI_API_KEY`. For OpenRouter, use `https://openrouter.ai/api/v1`. The service must support chat completions with JSON-object responses.

Use `--response selection.json` with `extract` to replay a response of the form `{"items":[{"span_id":"…","claim":"…"}]}`. For the optional blind semantic check, set `VERIFYLIT_REVIEW_MODEL` and add `--semantic` to `verify`. It receives only the question, quotation, and claim. Unsupported claims or relevance below 2 on a 0–3 scale enter the priority queue.

### CLI reference

| Command | Purpose |
| --- | --- |
| `verifylit demo [--out DIR]` | Run the offline public-paper example with one seeded unit swap |
| `verifylit fetch QUERY --out DIR [--max-papers N]` | Fetch open-access papers from Europe PMC, arXiv, and OpenAlex |
| `verifylit index RUN` | Index sentences and table rows with half-open character offsets |
| `verifylit extract RUN --question Q [--response FILE]` | Select supporting span IDs with a model or replay saved JSON |
| `verifylit verify RUN [--check-crossref] [--check-numbers] [--semantic]` | Check bibliography identity, numeric traceability, physical dimensions, and optional semantics |
| `verifylit review RUN [--list \| --claim-id ID --decision D --note TEXT]` | Inspect flagged and passing claims or record review decisions |
| `verifylit export RUN --out FILE [--format markdown \| json]` | Export a self-contained Markdown or JSON evidence report |
| `verifylit mcp [--run-root DIR] [--allow-network]` | Run the `verifylit` MCP server over `stdio` |

### Environment variables

| Variable | Purpose |
| --- | --- |
| `VERIFYLIT_MODEL` | Model name for `extract` chat-completions requests |
| `VERIFYLIT_REVIEW_MODEL` | Model name for optional `verify --semantic` checks |
| `VERIFYLIT_BASE_URL` | OpenAI-compatible API base (default `https://api.openai.com/v1`) |
| `VERIFYLIT_API_KEY` | Bearer token for `VERIFYLIT_BASE_URL` (falls back to `OPENAI_API_KEY` on default base) |
| `OPENALEX_API_KEY` | Optional API key for OpenAlex `fetch` requests |

## Evidence model

| Stage | Persisted evidence |
| --- | --- |
| Fetch | Original source bytes, SHA-256, retrieval time, publication identifiers and source URL |
| Index | Canonical text and its hash, section, span kind, and half-open Unicode character offsets |
| Extract | Question, validated span ID, claim and stable claim ID |
| Verify | DOI or arXiv identity, publication title and year, numeric tokens, physical dimensions, optional semantic result |
| Review and export | Exact quotation, individual gate outcomes, reviewer decision, annotation and source provenance |

Offsets count characters in the stored canonical text. JATS preserves sentence and table-row boundaries. PDF indexing uses Poppler’s extracted prose and depends on the document’s text layer and reading order. An unavailable registry lookup goes to review. A passing numeric check establishes lexical support and can still miss an answer to the wrong scientific question.

## Use with AI Agents (MCP)

Install the optional MCP server extra and start `verifylit mcp` over `stdio` scoped to your runs directory (offline-safe by default):

```sh
python -m pip install 'verifylit[mcp]'
verifylit mcp --run-root .
```

The MCP server exposes 7 tools (`verifylit_demo`, `verifylit_search_spans`, `verifylit_submit_claim`, `verifylit_verify_number`, `verifylit_list_evidence`, `verifylit_trace_claim`, and `verifylit_review_claim`) plus the `verifylit://run/{run_dir}/report.md` resource. See the [MCP guide](docs/mcp.md) for Factory Droid, Claude Code, and Cursor configurations and an example agent session.

## Paired benchmark

Ten short, preselected open-access excerpts, one human-confirmed reference answer per excerpt, one local model, and the same question in both arms. The baseline copies its own quotation. The constrained arm selects a span and runs the verification gates.

| Metric | Naive extraction | Verified spans |
| --- | ---: | ---: |
| Answer matches human reference | 9/10 | 9/10 |
| Claims returned | 10 | 10 |
| Exact supporting quotations | 10/10 | 10/10 |
| Wrong target quantities caught / missed | 0 / 1 | 1 / 0 |
| Citation errors caught / missed | 0 / 0 | 0 / 0 |
| Claims sent to priority review | n/a | 1 |
| Inference wall time, seconds | 264.8 | 229.2 |

Both arms quoted all ten excerpts exactly and answered nine questions correctly. Both returned 418.7 mS from the conductance-only excerpt. The constrained answer still passes the lexical numeric check because the number and unit appear in the source, but the physical-dimension guard now flags it: conductance lacks the length denominator required for conductivity. The naive arm still misses that target-quantity error; the verified arm catches it and sends the claim to priority review. No fabricated citation occurred in this sample, and the optional semantic reviewer was disabled. Timing includes CPU model loading for each prediction. The offline demo is a separate measurement. [Protocol and reproduction commands](benchmark/README.md) · [Per-paper results](benchmark/results.json)

## Development

```sh
python -m pip install '.[dev]'
ruff check .
ruff format --check .
pytest -q
python benchmark/score.py --out /tmp/verifylit-results.json
```

The CI workflow runs lint, formatting, tests, the demo, the trace check, and benchmark replay on Python 3.11, 3.12, and 3.13. The software is MIT-licensed. Research excerpts retain their source licenses. [Walkthrough](docs/verifylit-walkthrough.md) · [Contributing](CONTRIBUTING.md) · [Changelog](CHANGELOG.md)
