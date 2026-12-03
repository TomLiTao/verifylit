"""Show the canonical character slice behind one exported claim."""

import argparse
import hashlib
import json
import sqlite3
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("run", type=Path)
    parser.add_argument("claim_id")
    args = parser.parse_args()

    report = json.loads((args.run / "evidence.json").read_text(encoding="utf-8"))
    record = next((r for r in report["evidence"] if r["id"] == args.claim_id), None)
    if record is None:
        parser.error("unknown claim ID")

    with sqlite3.connect(
        (args.run / "evidence.sqlite").resolve().as_uri() + "?mode=ro", uri=True
    ) as db:
        raw, canonical = db.execute(
            "SELECT p.raw,p.canonical FROM papers p JOIN spans s ON s.paper=p.id WHERE s.id=?",
            (record["span_id"],),
        ).fetchone()
    start, end = record["start_char"], record["end_char"]
    print(f"Canonical characters [{start}, {end})")
    print(canonical[start:end])
    checks = {
        "Source SHA-256": hashlib.sha256(raw).hexdigest() == record["raw_sha256"],
        "Canonical SHA-256": hashlib.sha256(canonical.encode()).hexdigest()
        == record["canonical_sha256"],
        "Exported quotation": canonical[start:end] == record["quote"],
    }
    for name, ok in checks.items():
        print(f"{name}: {'MATCH' if ok else 'MISMATCH'}")
    raise SystemExit(0 if all(checks.values()) else 1)


if __name__ == "__main__":
    main()
