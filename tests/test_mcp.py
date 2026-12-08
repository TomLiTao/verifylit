import json
import socket
import sys

import anyio
import pytest
from mcp.client.session import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client
from mcp.shared.memory import create_connected_server_and_client_session
from typer.testing import CliRunner

from verifylit import indexer
from verifylit.cli import app
from verifylit.mcp_server import _resolve_run_dir, build_server
from verifylit.storage import database, put_paper


@pytest.fixture(autouse=True)
def disable_network(monkeypatch):
    def denied(*args, **kwargs):
        raise AssertionError("Offline test attempted network access")

    monkeypatch.setattr(socket.socket, "connect", denied)
    monkeypatch.setattr(socket, "getaddrinfo", denied)


def _run_with_client(run_root, coro, *, allow_network: bool = False):
    server = build_server(run_root=run_root, allow_network=allow_network)

    async def runner():
        async with create_connected_server_and_client_session(server) as session:
            return await coro(session)

    return anyio.run(runner)


async def _call_tool(session: ClientSession, name: str, arguments: dict):
    result = await session.call_tool(name, arguments)
    if result.isError:
        return result, None
    return result, json.loads(result.content[0].text)


def test_verify_number_unit_swap_and_pass(tmp_path):
    async def check(session: ClientSession):
        res_bad, bad = await _call_tool(
            session,
            "verifylit_verify_number",
            {"claim": "6.0 S/cm", "source_quote": "6.0 mS cm⁻¹"},
        )
        assert not res_bad.isError
        assert bad["ok"] is False
        assert bad["errors"]

        res_ok, ok = await _call_tool(
            session,
            "verifylit_verify_number",
            {"claim": "4.8 mS/cm", "source_quote": "4.8 mS cm⁻¹"},
        )
        assert not res_ok.isError
        assert ok == {"ok": True, "errors": []}

        dimension_res, dimension = await _call_tool(
            session,
            "verifylit_verify_number",
            {
                "claim": "418.7 mS ionic conductance at 25 °C",
                "source_quote": "418.7 mS ionic conductance at 25 °C",
                "question": "What room-temperature ionic conductivity (mS/cm) is reported?",
            },
        )
        assert not dimension_res.isError
        assert dimension["ok"] is False
        assert "conductance" in dimension["errors"][0]

        unit_res, unit = await _call_tool(
            session,
            "verifylit_verify_number",
            {
                "claim": "418.7 mS",
                "source_quote": "418.7 mS",
                "expected_unit": "mS/cm",
            },
        )
        assert not unit_res.isError
        assert unit["ok"] is False
        assert "conductance" in unit["errors"][0]

    _run_with_client(tmp_path, check)


def test_demo_and_trace_claim_intact_and_tampered(tmp_path):
    async def check(session: ClientSession):
        res, demo = await _call_tool(session, "verifylit_demo", {"run_dir": "demo-run"})
        assert not res.isError
        assert demo["run_dir"] == "demo-run"
        assert demo["total"] == 2
        assert demo["passed"] == 1
        assert demo["flagged"] == 1
        assert len(demo["claims"]) == 2
        assert (tmp_path / "demo-run" / "evidence.sqlite").is_file()
        assert (tmp_path / "demo-run" / "evidence.md").is_file()
        assert (tmp_path / "demo-run" / "evidence.json").is_file()

        claim_id = demo["claims"][0]["id"]
        trace_res, trace = await _call_tool(
            session,
            "verifylit_trace_claim",
            {"run_dir": "demo-run", "claim_id": claim_id},
        )
        assert not trace_res.isError
        assert trace["ok"] is True
        assert all(trace["checks"].values())

        with database(tmp_path / "demo-run") as db:
            db.execute("UPDATE papers SET canonical = 'tampered canonical text'")

        tampered_res, tampered = await _call_tool(
            session,
            "verifylit_trace_claim",
            {"run_dir": "demo-run", "claim_id": claim_id},
        )
        assert not tampered_res.isError
        assert tampered["ok"] is False
        assert tampered["checks"]["canonical_sha256"] is False
        assert tampered["checks"]["quote_match"] is False

        await _call_tool(session, "verifylit_demo", {"run_dir": "demo-raw"})
        with database(tmp_path / "demo-raw") as db:
            db.execute("UPDATE papers SET raw = X'00'")

        raw_res, raw_trace = await _call_tool(
            session,
            "verifylit_trace_claim",
            {"run_dir": "demo-raw", "claim_id": claim_id},
        )
        assert not raw_res.isError
        assert raw_trace["ok"] is False
        assert raw_trace["checks"]["source_sha256"] is False

    _run_with_client(tmp_path, check)


def test_search_spans_and_submit_claim_valid_and_unknown_span(tmp_path):
    custom_dir = tmp_path / "custom-run"
    with database(custom_dir, create=True) as db:
        put_paper(
            db,
            {"url": "https://example.org/p", "title": "Offline Paper", "year": 2024},
            "text",
            b"Measured ionic conductivity was 7.2 mS cm^-1 at 25 C.",
            "fixture",
        )
        indexer.index(db)

    async def check(session: ClientSession):
        await _call_tool(session, "verifylit_demo", {"run_dir": "demo-run"})

        search_res, found = await _call_tool(
            session,
            "verifylit_search_spans",
            {"run_dir": "demo-run", "query": "4.8 mS", "limit": 5},
        )
        assert not search_res.isError
        assert found["count"] >= 1
        span = found["spans"][0]
        assert {"span_id", "paper_id", "section", "start", "end", "quote"} <= set(span)
        assert "4.8 mS" in span["quote"]

        submit_res, submitted = await _call_tool(
            session,
            "verifylit_submit_claim",
            {
                "run_dir": "demo-run",
                "question": "What is the conductivity?",
                "span_id": span["span_id"],
                "claim": "Ionic conductivity is 4.8 mS/cm.",
            },
        )
        assert not submit_res.isError
        assert submitted["status"] == "pass"
        assert submitted["quote"] == span["quote"]
        assert submitted["checks"]["numbers"]["status"] == "pass"
        assert submitted["checks"]["bibliography"]["status"] == "pass"

        bad_res, _ = await _call_tool(
            session,
            "verifylit_submit_claim",
            {
                "run_dir": "demo-run",
                "question": "What is the conductivity?",
                "span_id": "invented:0-10",
                "claim": "Ionic conductivity is 4.8 mS/cm.",
            },
        )
        assert bad_res.isError

        custom_search_res, custom_found = await _call_tool(
            session,
            "verifylit_search_spans",
            {"run_dir": "custom-run", "query": "7.2 mS", "limit": 5},
        )
        assert not custom_search_res.isError
        custom_span = custom_found["spans"][0]
        custom_submit_res, custom_submitted = await _call_tool(
            session,
            "verifylit_submit_claim",
            {
                "run_dir": "custom-run",
                "question": "What is the conductivity?",
                "span_id": custom_span["span_id"],
                "claim": "Ionic conductivity was 7.2 mS/cm.",
            },
        )
        assert not custom_submit_res.isError
        assert custom_submitted["status"] == "pass"
        assert custom_submitted["checks"]["numbers"]["status"] == "pass"
        assert "bibliography" not in custom_submitted["checks"]

    _run_with_client(tmp_path, check)


def test_list_evidence_and_review_claim_and_report_resource(tmp_path):
    async def check(session: ClientSession):
        _, demo = await _call_tool(session, "verifylit_demo", {"run_dir": "demo-run"})
        flagged_id = next(c["id"] for c in demo["claims"] if c["status"] == "flagged")

        _, all_ev = await _call_tool(
            session, "verifylit_list_evidence", {"run_dir": "demo-run", "status": "all"}
        )
        _, flagged_ev = await _call_tool(
            session, "verifylit_list_evidence", {"run_dir": "demo-run", "status": "flagged"}
        )
        _, pass_ev = await _call_tool(
            session, "verifylit_list_evidence", {"run_dir": "demo-run", "status": "pass"}
        )
        assert all_ev["count"] == 2
        assert flagged_ev["count"] == 1
        assert pass_ev["count"] == 1

        rev_res, reviewed = await _call_tool(
            session,
            "verifylit_review_claim",
            {
                "run_dir": "demo-run",
                "claim_id": flagged_id,
                "decision": "rejected",
                "note": "Source reports millisiemens.",
            },
        )
        assert not rev_res.isError
        assert reviewed["decision"] == "rejected"
        assert reviewed["note"] == "Source reports millisiemens."

        _, updated = await _call_tool(
            session, "verifylit_list_evidence", {"run_dir": "demo-run", "status": "flagged"}
        )
        assert updated["evidence"][0]["decision"] == "rejected"
        assert updated["evidence"][0]["note"] == "Source reports millisiemens."

        report = await session.read_resource("verifylit://run/demo-run/report.md")
        markdown_text = report.contents[0].text
        assert "Review rejected" in markdown_text
        assert "Source reports millisiemens." in markdown_text

    _run_with_client(tmp_path, check)


def test_path_traversal_rejected(tmp_path):
    for bad in ("../escape", "sub/../../escape", "/etc/passwd", ""):
        with pytest.raises(ValueError):
            _resolve_run_dir(tmp_path, bad)

    async def check(session: ClientSession):
        res, _ = await _call_tool(session, "verifylit_demo", {"run_dir": "../escape"})
        assert res.isError

    _run_with_client(tmp_path, check)
    assert not (tmp_path.parent / "escape").exists()


def test_cli_mcp_missing_dependency_hint(monkeypatch):
    import verifylit

    for mod in ("mcp", "mcp.server", "mcp.server.fastmcp"):
        monkeypatch.setitem(sys.modules, mod, None)
    monkeypatch.delitem(sys.modules, "verifylit.mcp_server", raising=False)
    monkeypatch.delattr(verifylit, "mcp_server", raising=False)
    runner = CliRunner()
    result = runner.invoke(app, ["mcp"])
    assert result.exit_code == 1
    assert "verifylit[mcp]" in result.output


def test_stdio_round_trip(tmp_path):
    async def check():
        params = StdioServerParameters(
            command=sys.executable,
            args=["-m", "verifylit.cli", "mcp", "--run-root", str(tmp_path)],
        )
        async with stdio_client(params) as (read_stream, write_stream):
            async with ClientSession(read_stream, write_stream) as session:
                await session.initialize()
                tools_result = await session.list_tools()
                names = {tool.name for tool in tools_result.tools}
                assert names == {
                    "verifylit_demo",
                    "verifylit_search_spans",
                    "verifylit_submit_claim",
                    "verifylit_verify_number",
                    "verifylit_list_evidence",
                    "verifylit_trace_claim",
                    "verifylit_review_claim",
                }

                num_res = await session.call_tool(
                    "verifylit_verify_number",
                    {"claim": "6.0 S/cm", "source_quote": "6.0 mS cm⁻¹"},
                )
                assert not num_res.isError
                num_data = json.loads(num_res.content[0].text)
                assert num_data["ok"] is False
                assert num_data["errors"]

                demo_res = await session.call_tool("verifylit_demo", {})
                assert not demo_res.isError
                demo_data = json.loads(demo_res.content[0].text)
                assert demo_data["total"] == 2

                report = await session.read_resource("verifylit://run/verifylit-demo/report.md")
                assert "# Verbatim evidence report" in report.contents[0].text

    anyio.run(check)
