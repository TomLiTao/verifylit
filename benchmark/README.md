# Paired excerpt benchmark

One question, one local model, ten attributed excerpts about solid electrolytes. The corpus includes a conductance-only excerpt for which the correct answer is an abstention. Each paper supplies one candidate span. This design measures extraction and quotation on preselected text. Retrieval recall, full-paper span selection, and general scientific reasoning require separate experiments.

The question, output fields, input order and reference values were set before scoring. The project owner confirmed the ten reference values, including the bound and approximation qualifiers, after reviewing the proposed labels. The paper metadata and exact text inputs are in `corpus.json`. Source links and license information accompany every excerpt. Scientific typography and spacing were normalized for plain text.

## Protocol

Both arms receive the same title, DOI, excerpt, and question. The naive arm generates a claim, citation and supporting quotation. The constrained arm receives the corresponding span ID and returns a claim and ID. Both use JSON syntax constraints. Model input excludes the reference answer. The two arms alternate order across papers.

The runner used Inkling-2-Mini-IQ4_NL.gguf with llama.cpp b12602 on CPU, 12 threads, greedy decoding, seed 42, a 1,536-token context and a 200-token output limit. Timing includes process startup and model loading. Inference used no paid service. Full prompt and raw response text, including the executable's end marker, are in `outputs/`.

A correct answer contains the human-confirmed value, unit and qualifier, or an empty claim for the conductance-only case. The scorer tests the benchmark question independently of the CLI quantity parser. For a baseline claim, the quoted text must be a nonempty, contiguous substring of the source and the DOI must match. For the constrained arm, replay calls the production indexer, selection validator and verifier. The citation check uses offline publication metadata. It measures association with the supplied paper. Live registry availability and recall of fabricated citations are outside this experiment.

“Caught” means a claim with the relevant error was routed to the priority queue. “Missed” means it remained unflagged. A baseline claim goes directly to its reader without an automatic verification gate. Priority queue size counts claims needing automated follow-up. Every claim remains available for human review. See the individual rows in `results.json` for exactness, scores, and gate details.

## Reproduce

From the repository root after installation, replay the stored predictions with:

```sh
python benchmark/score.py --out /tmp/verifylit-results.json
```

Regenerate predictions with a local copy of the named GGUF model and the llama.cpp executable. A fresh output directory preserves the shipped predictions.

```sh
python benchmark/generate.py --binary /path/to/llama-completion \
  --model /path/to/Inkling-2-Mini-IQ4_NL.gguf --out /tmp/verifylit-predictions
python benchmark/score.py --outputs /tmp/verifylit-predictions --out /tmp/verifylit-results.json
```
