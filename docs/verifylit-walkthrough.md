# The missing milli in a literature claim

Daiwei Wang and colleagues report a solid electrolyte’s bulk ionic conductivity as 6.0 mS cm⁻¹ at 25 °C. Change that prefix and the reported value jumps by a factor of a thousand. That one-character edit is the deliberately seeded error in the Verifylit offline demo. [Source paper](https://doi.org/10.1038/s41467-023-37564-z)

## Follow the claim back to the paper

Install the project with `python -m pip install .` from the repository root, then run:

```sh
verifylit demo
verifylit review verifylit-demo --list
python examples/trace.py verifylit-demo 041722e50617e6d3
```

The first command produces a report and its evidence database. The review queue puts the seeded error first. The trace command independently checks that characters 0 through 88 of this stored excerpt reproduce the quotation. It also recomputes the SHA-256 hashes of the source and canonical text. The second paper supplies a passing claim of 4.8 mS cm⁻¹. [Source paper](https://doi.org/10.3390/molecules28083537)

Each live fetch stores the source bytes and retrieval metadata. The indexer constructs canonical text, including individual JATS table rows. Model A selects span IDs and supplies claims. Python validates the IDs and slices the quotation. Crossref or arXiv supplies bibliographic identity in a live run. An optional second model sees the question, quote, and claim to judge relevance. The offline demo replays saved selections and publication metadata.

Reviewer decisions live alongside the automatic checks. Rejecting the unit swap leaves the source and original claim intact. To retain the note in a report:

```sh
verifylit review verifylit-demo --claim-id 041722e50617e6d3 \
  --decision rejected --note "Source reports millisiemens."
verifylit export verifylit-demo --format markdown --out reviewed.md
```

## The unit parser that passed a bad comparison

An early parser treated an unrecognized unit as empty. “2 mol/L” and “2 cd” became the same token. It also accepted “4.8 W/mK” when the source said “4.8 W”. Three regression tests failed. I changed the parser to keep unfamiliar unit names and the entire denominator, then reran the same tests. All 23 cases in that run passed. The repository includes the working-file diff and recorded results in `docs/development/`.

## When a citation is off by one year

Factory Droid added a regression test for the CLI’s publication-year check. It stores a paper dated 2020 and supplies a mock Crossref response dated 2021. The DOI and title match exactly. The test runs `verify` and `review --list` and requires the reviewer to see both `FLAGGED` and `bibliography: mismatch`.

```sh
pytest -q tests/test_pipeline.py::test_cli_flags_crossref_year_mismatch
```

Droid ran the targeted test and the full suite in the developer’s signed-in terminal. The suite passed all 37 tests at the time. To check what the new test protects, it was repeated against a temporary copy with the year comparison removed. The CLI then reported `PASS`, and the test failed at the expected assertion. The repository includes Droid’s change in `docs/development/crossref-year.diff`.

## What the model did on ten excerpts

The benchmark paired naive extraction with constrained span selection on ten public electrolyte papers. The reference values and qualifiers were confirmed by the project owner. Both arms used the same local Inkling model, temperature zero, the same question and the same excerpt per paper. The corpus, raw predictions, scorer, and one row per paper and arm are in `benchmark/`.

| Metric | Naive extraction | Verified spans |
| --- | ---: | ---: |
| Answer matches human reference | 9/10 | 9/10 |
| Claims returned | 10 | 10 |
| Exact supporting quotations | 10/10 | 10/10 |
| Wrong target quantities caught / missed | 0 / 1 | 1 / 0 |
| Citation errors caught / missed | 0 / 0 | 0 / 0 |
| Claims sent to priority review | n/a | 1 |
| Inference wall time, seconds | 264.8 | 229.2 |

Both arms quoted all ten excerpts exactly and answered nine questions correctly. Both returned 418.7 mS from the conductance-only excerpt. The constrained answer still passes the lexical numeric check because the number and unit appear in the source, but the physical-dimension guard now flags it: conductance lacks the length denominator required for conductivity. The naive arm still misses that target-quantity error; the verified arm catches it and sends the claim to priority review. No fabricated citation occurred in this sample, and the optional semantic reviewer was disabled. Each excerpt offers one candidate span. This experiment measures quotation fidelity and claim checking on supplied text. Whole-paper retrieval and span selection remain separate evaluation questions. The seeded demo error is excluded from these metrics.

The reproducible scoring command is `python benchmark/score.py`. It replays saved outputs locally and invokes the same span validation, indexing, slicing and verification checks used by the CLI. Live scholarly endpoints could not be reached from the build environment. HTTP fixture tests exercised their response formats, identifier mismatches, partial retrieval and rate-limit handling.

With network access blocked in Python 3.13, the offline demo ran cleanly, all 67 tests passed, and benchmark replay reproduced `benchmark/results.json` byte for byte.
