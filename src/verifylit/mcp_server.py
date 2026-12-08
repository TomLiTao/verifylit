"""MCP server exposing verifylit evidence runs over stdio."""

import json
from pathlib import Path
from typing import Literal

from mcp.server.fastmcp import FastMCP

from . import fetchers, pipeline, verifier
from .storage import SPAN_QUERY, database, digest, quote, setting


def _resolve_run_dir(run_root: Path, run_dir: str) -> Path:
    raw = run_dir.strip()
    if not raw:
        raise ValueError("run_dir must not be empty.")
    root = run_root.resolve()
    candidate = Path(raw)
    if candidate.is_absolute():
        raise ValueError("run_dir must be relative to run_root.")
    target = (root / candidate).resolve()
    if not target.is_relative_to(root):
        raise ValueError("run_dir escapes run_root.")
    return target


def _rel(root: Path, path: Path) -> str:
    return str(path.relative_to(root))


def build_server(run_root: Path, allow_network: bool = False) -> FastMCP:
    """Create a FastMCP server scoped to run_root."""
    root = run_root.resolve()
    mcp = FastMCP("verifylit")

    @mcp.tool()
    def verifylit_demo(run_dir: str = "verifylit-demo") -> dict:
        """Run the offline public-paper demo and export Markdown/JSON reports."""
        folder = _resolve_run_dir(root, run_dir)
        with database(folder, create=True) as db:
            records = pipeline.demo(db)
            pipeline.export(db, folder / "evidence.md", "markdown")
            pipeline.export(db, folder / "evidence.json", "json")
        passed = sum(1 for r in records if r["status"] == "pass")
        flagged = sum(1 for r in records if r["status"] == "flagged")
        return {
            "run_dir": _rel(root, folder),
            "total": len(records),
            "passed": passed,
            "flagged": flagged,
            "report_markdown": _rel(root, folder / "evidence.md"),
            "report_json": _rel(root, folder / "evidence.json"),
            "claims": records,
        }

    @mcp.tool()
    def verifylit_search_spans(run_dir: str, query: str, limit: int = 10) -> dict:
        """Search indexed spans in evidence.sqlite and return matching quotes."""
        if limit < 1:
            raise ValueError("limit must be at least 1.")
        folder = _resolve_run_dir(root, run_dir)
        q_norm = verifier.normalized(query).casefold().strip()
        tokens = q_norm.split()
        with database(folder) as db:
            rows = db.execute(SPAN_QUERY + " ORDER BY s.paper, s.start").fetchall()
        matches: list[tuple[tuple[int, int], dict]] = []
        for row in rows:
            text = quote(row)
            if not tokens:
                score = (0, 0)
            else:
                haystack = verifier.normalized(f"{row['section']} {text}").casefold()
                if q_norm in haystack:
                    score = (2, sum(haystack.count(t) for t in tokens))
                elif all(t in haystack for t in tokens):
                    score = (1, sum(haystack.count(t) for t in tokens))
                else:
                    continue
            matches.append(
                (
                    score,
                    {
                        "span_id": row["id"],
                        "paper_id": row["paper"],
                        "section": row["section"],
                        "start": row["start"],
                        "end": row["end"],
                        "quote": text,
                    },
                )
            )
        matches.sort(key=lambda item: item[0], reverse=True)
        results = [item[1] for item in matches[:limit]]
        return {
            "run_dir": _rel(root, folder),
            "query": query,
            "count": len(results),
            "spans": results,
        }

    @mcp.tool()
    def verifylit_submit_claim(run_dir: str, question: str, span_id: str, claim: str) -> dict:
        """Validate a span_id, store a claim, and run deterministic verification."""
        if not question.strip():
            raise ValueError("Question must contain text.")
        folder = _resolve_run_dir(root, run_dir)
        with database(folder) as db:
            allowed = {row["id"] for row in db.execute("SELECT id FROM spans")}
            ids = pipeline.accept(
                db,
                question,
                {"items": [{"span_id": span_id, "claim": claim}]},
                allowed,
            )
            claim_id = next(iter(ids))
            has_offline_refs = setting(db, "offline_references") is not None
            if allow_network and not has_offline_refs:
                with fetchers.client() as http:
                    verifier.verify(db, http, bibliography=True, numbers=True, semantic=False)
            else:
                verifier.verify(
                    db,
                    None,
                    bibliography=has_offline_refs,
                    numbers=True,
                    semantic=False,
                )
            record = next(r for r in pipeline.evidence(db) if r["id"] == claim_id)
        return record

    @mcp.tool()
    def verifylit_verify_number(
        claim: str,
        source_quote: str,
        question: str = "",
        expected_unit: str | None = None,
    ) -> dict:
        """Check lexical quantities and optional physical dimensions in a claim."""
        errors = verifier.number_errors(claim, source_quote)
        errors += verifier.dimension_errors(question, claim, expected_unit=expected_unit)
        return {"ok": not errors, "errors": errors}

    @mcp.tool()
    def verifylit_list_evidence(
        run_dir: str,
        status: Literal["all", "flagged", "pass"] = "all",
    ) -> dict:
        """List stored claims and verification results with optional status filter."""
        if status not in {"all", "flagged", "pass"}:
            raise ValueError("status must be all, flagged, or pass.")
        folder = _resolve_run_dir(root, run_dir)
        with database(folder) as db:
            records = pipeline.evidence(db)
        filtered = records if status == "all" else [r for r in records if r["status"] == status]
        return {
            "run_dir": _rel(root, folder),
            "status_filter": status,
            "total": len(records),
            "count": len(filtered),
            "evidence": filtered,
        }

    @mcp.tool()
    def verifylit_trace_claim(run_dir: str, claim_id: str) -> dict:
        """Recompute raw and canonical SHA-256 hashes and verify canonical[start:end]."""
        folder = _resolve_run_dir(root, run_dir)
        with database(folder) as db:
            row = db.execute(
                """SELECT c.id AS claim_id, s.id AS span_id, s.start, s.end,
                          p.raw, p.sha, p.canonical, p.text_sha
                   FROM claims c
                   JOIN spans s ON s.id = c.span
                   JOIN papers p ON p.id = s.paper
                   WHERE c.id = ?""",
                (claim_id,),
            ).fetchone()
            if row is None:
                raise ValueError("Unknown claim ID: " + claim_id)

        exported = None
        report_path = folder / "evidence.json"
        if report_path.is_file():
            report = json.loads(report_path.read_text(encoding="utf-8"))
            exported = next((r for r in report.get("evidence", []) if r["id"] == claim_id), None)

        actual_raw_sha = digest(row["raw"])
        expected_raw_sha = exported["raw_sha256"] if exported else row["sha"]
        source_sha_ok = (actual_raw_sha == row["sha"]) and (actual_raw_sha == expected_raw_sha)

        canonical = row["canonical"]
        actual_canonical_sha = digest(canonical) if canonical is not None else None
        expected_canonical_sha = exported["canonical_sha256"] if exported else row["text_sha"]
        canonical_sha_ok = (
            canonical is not None
            and actual_canonical_sha == row["text_sha"]
            and actual_canonical_sha == expected_canonical_sha
        )

        start, end = row["start"], row["end"]
        bounds_ok = canonical is not None and (0 <= start < end <= len(canonical))
        sliced_quote = canonical[start:end] if bounds_ok else None

        if exported is not None:
            expected_quote = exported["quote"]
            quote_ok = (
                bounds_ok
                and start == exported["start_char"]
                and end == exported["end_char"]
                and sliced_quote == expected_quote
            )
        else:
            expected_quote = sliced_quote
            quote_ok = bounds_ok and canonical_sha_ok

        checks = {
            "source_sha256": source_sha_ok,
            "canonical_sha256": canonical_sha_ok,
            "span_bounds": bounds_ok,
            "quote_match": quote_ok,
        }
        return {
            "claim_id": row["claim_id"],
            "span_id": row["span_id"],
            "start_char": start,
            "end_char": end,
            "quote": sliced_quote,
            "expected_quote": expected_quote,
            "raw_sha256": actual_raw_sha,
            "expected_raw_sha256": expected_raw_sha,
            "canonical_sha256": actual_canonical_sha,
            "expected_canonical_sha256": expected_canonical_sha,
            "checks": checks,
            "ok": all(checks.values()),
        }

    @mcp.tool()
    def verifylit_review_claim(
        run_dir: str,
        claim_id: str,
        decision: Literal["approved", "rejected"],
        note: str = "",
    ) -> dict:
        """Record an approved or rejected review decision for a claim."""
        if decision not in {"approved", "rejected"}:
            raise ValueError("Choose approved or rejected.")
        folder = _resolve_run_dir(root, run_dir)
        with database(folder) as db:
            pipeline.decide(db, claim_id, decision, note)
            record = next(r for r in pipeline.evidence(db) if r["id"] == claim_id)
        return {
            "claim_id": record["id"],
            "decision": record["decision"],
            "note": record["note"],
            "status": record["status"],
            "claim": record["claim"],
        }

    @mcp.resource("verifylit://run/{run_dir}/report.md", mime_type="text/markdown")
    def verifylit_report(run_dir: str) -> str:
        """Return the Markdown evidence report for a run."""
        folder = _resolve_run_dir(root, run_dir)
        with database(folder) as db:
            return pipeline.markdown(pipeline.evidence(db))

    return mcp
