"""Replay both arms and score against the frozen, user-confirmed reference values."""

import argparse
import json
import re
import tempfile
import unicodedata
from pathlib import Path

from generate import BASE, QUESTION

from verifylit import indexer, pipeline, verifier
from verifylit.storage import configure, database, put_paper

QUALIFIERS = {
    "yang": r"(?:≥|>=|at least)",
    "jang": r"(?:up to|≤|at most)",
    "wang-halide": r"(?:~|≈|approximately|about)",
}


def read_answer(raw):
    # llama-completion emits a presentation marker after the JSON.
    return json.loads(raw.removesuffix(" [end of text]").strip())


def correct_answer(paper, claim):
    value = paper["reference_mS_cm"]
    if value is None or not claim:
        return value is None and not claim
    text = unicodedata.normalize("NFKC", claim).replace("−", "-")
    qualifier = QUALIFIERS.get(paper["slug"], "")
    pattern = rf"(?<![.\d+-]){qualifier}\s*{re.escape(value)}\s*mS\s*(?:/\s*cm|cm\^?-1)(?!\w)"
    return re.search(pattern, text) is not None


def score_one(paper, result):
    arm = result["arm"]
    answer = read_answer(result["raw"])
    claim = answer["claim"].strip()
    row = {
        "paper": paper["slug"],
        "arm": arm,
        "claim": claim,
        "correct_answer": correct_answer(paper, claim),
        "seconds": result["wall_seconds"],
        "citation_error": False,
        "numeric_error": False,
        "quote_exact": None,
        "flagged": False,
        "reason": "",
    }
    if not claim:
        row["reason"] = "abstained"
        return row
    row["numeric_error"] = not row["correct_answer"]
    if arm == "naive":
        row["citation_error"] = answer["doi"].casefold() != paper["doi"].casefold()
        row["quote_exact"] = bool(answer["quote"]) and answer["quote"] in paper["excerpt"]
        return row

    with tempfile.TemporaryDirectory() as directory, database(Path(directory), create=True) as db:
        meta = {k: v for k, v in paper.items() if k not in {"excerpt", "reference_mS_cm"}}
        put_paper(db, meta, "text", paper["excerpt"].encode(), "benchmark capture")
        configure(
            db,
            "offline_references",
            {paper["doi"]: {"title": paper["title"], "year": paper["year"]}},
        )
        indexer.index(db)
        try:
            pipeline.extract(db, QUESTION, {"items": [answer]})
        except ValueError as exc:
            row.update(flagged=True, citation_error=True, quote_exact=False, reason=str(exc))
            return row
        verifier.verify(db, None)
        record = pipeline.evidence(db)[0]
        row["quote_exact"] = (
            record["quote"] == paper["excerpt"][record["start_char"] : record["end_char"]]
        )
        row["flagged"] = record["status"] != "pass"
        row["citation_error"] = record["source"]["doi"] != paper["doi"]
        row["reason"] = "; ".join(
            detail for check in record["checks"].values() for detail in check.get("details", [])
        )
        row["checks"] = record["checks"]
    return row


def totals(rows):
    claimed = [r for r in rows if r["claim"]]
    return {
        "papers": len(rows),
        "claims": len(claimed),
        "correct_answers_including_abstention": sum(r["correct_answer"] for r in rows),
        "abstentions": len(rows) - len(claimed),
        "exact_quotes": sum(bool(r["quote_exact"]) for r in claimed),
        "priority_queue": sum(r["flagged"] for r in rows),
        **{
            f"{kind}_errors_{outcome}": sum(r[key] and r["flagged"] == flagged for r in rows)
            for kind, key in [("numeric", "numeric_error"), ("citation", "citation_error")]
            for outcome, flagged in [("caught", True), ("missed", False)]
        },
        "inference_wall_seconds": round(sum(r["seconds"] for r in rows), 3),
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--outputs", type=Path, default=BASE / "outputs")
    parser.add_argument("--out", type=Path, default=BASE / "results.json")
    args = parser.parse_args()
    rows = []
    for paper in json.loads((BASE / "corpus.json").read_text(encoding="utf-8")):
        for arm in ("naive", "verifylit"):
            result = json.loads(
                (args.outputs / f"{paper['slug']}-{arm}.json").read_text(encoding="utf-8")
            )
            rows.append(score_one(paper, result))
    summary = {arm: totals([r for r in rows if r["arm"] == arm]) for arm in ("naive", "verifylit")}
    args.out.write_text(
        json.dumps({"summary": summary, "rows": rows}, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    print("Arm        Correct answers    Exact quotes    Claims flagged")
    for arm, counts in summary.items():
        correct = f"{counts['correct_answers_including_abstention']}/{counts['papers']}"
        exact = f"{counts['exact_quotes']}/{counts['claims']}"
        print(f"{arm:<11}{correct:<19}{exact:<16}{counts['priority_queue']}")
    print(f"Full results: {args.out}")


if __name__ == "__main__":
    main()
