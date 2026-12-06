import json
from pathlib import Path
from typing import Annotated

import httpx
import typer
from rich.console import Console

from . import __version__, fetchers, indexer, pipeline, verifier
from .storage import configure, database, setting

app = typer.Typer(
    no_args_is_help=True,
    pretty_exceptions_enable=False,
    help="Trace literature claims to exact source spans.",
)
console = Console(markup=False, highlight=False)
err_console = Console(stderr=True, markup=False, highlight=False)


def _version_callback(value: bool) -> None:
    if value:
        console.print(f"verifylit {__version__}")
        raise typer.Exit()


@app.callback()
def _callback(
    version: Annotated[
        bool,
        typer.Option(
            "--version",
            "-V",
            callback=_version_callback,
            is_eager=True,
            help="Show version and exit.",
        ),
    ] = False,
) -> None:
    pass


@app.command()
def fetch(
    query: Annotated[str, typer.Argument(help="Literature search query.")],
    out: Annotated[Path, typer.Option(help="Directory for the evidence run.")],
    max_papers: Annotated[
        int, typer.Option(help="Maximum number of papers to fetch (1-100).")
    ] = 10,
):
    """Retrieve public papers and retain per-source failures."""
    with database(out, create=True) as db, fetchers.client() as http:
        if setting(db, "demo"):
            raise ValueError("Choose a different folder for live sources.")
        if setting(db, "query", query) != query:
            raise ValueError("Use a new run folder for a different search.")
        configure(db, "query", query)
        count, errors = fetchers.fetch(db, http, query, max_papers)
    console.print(f"{count} sources fetched. {len(errors)} retrieval issues.")
    for provider, detail in errors:
        console.print(f"{provider}: {detail}")
    if not count:
        raise typer.Exit(1)


@app.command()
def index(run: Annotated[Path, typer.Argument(help="Evidence run directory.")]):
    """Index sentences and table rows in canonical source text."""
    with database(run) as db:
        console.print(f"{indexer.index(db)} indexed spans.")


@app.command()
def extract(
    run: Annotated[Path, typer.Argument(help="Evidence run directory.")],
    question: Annotated[str, typer.Option(help="Question to answer from indexed spans.")],
    response: Annotated[
        Path | None, typer.Option(help="Replay a saved JSON selection file.")
    ] = None,
):
    """Select evidence with a model or replay a saved JSON response."""
    recorded = json.loads(response.read_text(encoding="utf-8")) if response else None
    with database(run) as db:
        console.print(f"{pipeline.extract(db, question, recorded)} claims selected.")


@app.command()
def verify(
    run: Annotated[Path, typer.Argument(help="Evidence run directory.")],
    check_crossref: Annotated[
        bool, typer.Option(help="Verify DOI or arXiv metadata against Crossref/arXiv.")
    ] = True,
    check_numbers: Annotated[
        bool, typer.Option(help="Check numeric values and units against the quote.")
    ] = True,
    semantic: Annotated[
        bool, typer.Option(help="Run optional blind semantic review with VERIFYLIT_REVIEW_MODEL.")
    ] = False,
):
    """Verify publication identity and numeric traceability."""
    with database(run) as db, fetchers.client() as http:
        count = verifier.verify(
            db, http, bibliography=check_crossref, numbers=check_numbers, semantic=semantic
        )
    console.print(f"{count} claims checked.")


@app.command()
def review(
    run: Annotated[Path, typer.Argument(help="Evidence run directory.")],
    claim_id: Annotated[
        str | None, typer.Option(help="Claim ID to update non-interactively.")
    ] = None,
    decision: Annotated[
        str | None, typer.Option(help="Decision: approved, rejected, or pending.")
    ] = None,
    note: Annotated[str, typer.Option(help="Optional reviewer note.")] = "",
    list_only: Annotated[
        bool, typer.Option("--list", help="List claims without prompting for decisions.")
    ] = False,
):
    """Inspect evidence and record an approval, rejection, or note."""
    if claim_id or decision or note:
        if not claim_id or not decision:
            raise ValueError("Use --claim-id and --decision together.")
        with database(run) as db:
            pipeline.decide(db, claim_id, decision, note)
        console.print("Review saved.")
        return
    with database(run) as db:
        records = pipeline.evidence(db)
    if not records:
        console.print("No claims to review.")
        return
    choices = {"approve": "approved", "reject": "rejected"}
    for item in records:
        console.print(f"{item['id']}  {item['status'].upper()}  {item['decision']}")
        console.print("Claim: " + item["claim"])
        console.print("Quote: " + item["quote"])
        for name, check in item["checks"].items():
            if check["status"] != "pass":
                detail = (
                    ", ".join(check.get("details", []))
                    or check.get("detail")
                    or (
                        f"relevance {check['relevance']}/3, "
                        f"{'supported' if check['supported'] else 'unsupported'}"
                        if "relevance" in check and "supported" in check
                        else check["status"]
                    )
                )
                console.print(f"  {name}: {detail}")
        if item["note"]:
            console.print("Note: " + item["note"])
        if not list_only:
            while True:
                action = (
                    typer.prompt("Approve / reject / annotate / skip / quit", default="skip")
                    .strip()
                    .lower()
                )
                if action in {"quit", "skip", "approve", "reject", "annotate"}:
                    break
                console.print("Choose approve, reject, annotate, skip, or quit.")
            if action == "quit":
                break
            if action == "skip":
                continue
            target_decision = choices.get(action, item["decision"])
            annotation = typer.prompt("Note", default=item["note"], show_default=False)
            with database(run) as db:
                pipeline.decide(db, item["id"], target_decision, annotation)


@app.command()
def export(
    run: Annotated[Path, typer.Argument(help="Evidence run directory.")],
    out: Annotated[Path, typer.Option(help="Output report file path.")],
    format: Annotated[str, typer.Option(help="Output format: markdown or json.")] = "markdown",
):
    """Write a self-contained Markdown or JSON evidence report."""
    if out.resolve() == (run / "evidence.sqlite").resolve():
        raise ValueError("Choose an output filename separate from the evidence database.")
    with database(run) as db:
        pipeline.export(db, out, format)
    console.print(str(out))


@app.command()
def demo(
    out: Annotated[Path, typer.Option(help="Directory for the offline demo run.")] = Path(
        "verifylit-demo"
    ),
):
    """Run the offline public-paper example, with one seeded unit swap."""
    with database(out, create=True) as db:
        records = pipeline.demo(db)
        pipeline.export(db, out / "evidence.md", "markdown")
        pipeline.export(db, out / "evidence.json", "json")
    for item in records:
        console.print(f"{item['status'].upper():7}  {item['claim']}")
    console.print(f"Report: {out / 'evidence.md'}")
    console.print(f"Inspect: verifylit review {out} --list")


@app.command()
def mcp(
    run_root: Annotated[Path, typer.Option(help="Root directory containing evidence runs.")] = Path(
        "."
    ),
    allow_network: Annotated[
        bool, typer.Option(help="Allow live Crossref/arXiv lookup when submitting claims.")
    ] = False,
):
    """Run the verifylit MCP server over stdio."""
    try:
        from . import mcp_server
    except ModuleNotFoundError as exc:
        if exc.name and exc.name.split(".")[0] != "mcp":
            raise
        err_console.print(
            "MCP support requires the optional mcp extra. Install with: pip install 'verifylit[mcp]'"
        )
        raise typer.Exit(1) from None
    server = mcp_server.build_server(run_root=run_root, allow_network=allow_network)
    server.run(transport="stdio")


def main():
    try:
        app()
    except (ValueError, OSError, httpx.HTTPError) as exc:
        err_console.print("Error: " + str(exc))
        raise SystemExit(1) from None


if __name__ == "__main__":
    main()
