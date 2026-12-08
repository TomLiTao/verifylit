import json
import socket

import httpx
import pytest
from typer.testing import CliRunner

from verifylit import fetchers, indexer, pipeline, verifier
from verifylit.cli import app
from verifylit.storage import SPAN_QUERY, database, put_paper, quote


@pytest.fixture(autouse=True)
def disable_network(monkeypatch):
    def denied(*args, **kwargs):
        raise AssertionError("Offline test attempted network access")

    monkeypatch.setattr(socket.socket, "connect", denied)
    monkeypatch.setattr(socket, "getaddrinfo", denied)


def test_demo_cli_review_round_trip(tmp_path):
    runner = CliRunner()
    path = str(tmp_path)
    assert runner.invoke(app, ["demo", "--out", path]).exit_code == 0
    report = json.loads((tmp_path / "evidence.json").read_text())["evidence"]
    assert [x["status"] for x in report] == ["flagged", "pass"]
    assert all(x["checks"]["dimensions"]["status"] == "pass" for x in report)
    key = report[0]["id"]
    cmd = ["review", path, "--claim-id", key, "--decision", "rejected", "--note", "Unit swap."]
    assert runner.invoke(app, cmd).exit_code == 0
    assert runner.invoke(app, ["demo", "--out", path]).exit_code == 0
    assert "Review rejected" in (tmp_path / "evidence.md").read_text()
    assert "Unit swap." in (tmp_path / "evidence.md").read_text()
    result = json.loads((tmp_path / "evidence.json").read_text())["evidence"][0]
    assert result["decision"] == "rejected" and result["status"] == "flagged"
    assert "rejected" in runner.invoke(app, ["review", path, "--list"]).output
    assert runner.invoke(app, ["index", path]).exit_code == 0


def test_cli_flags_crossref_year_mismatch(tmp_path, monkeypatch):
    http = httpx.Client(
        transport=httpx.MockTransport(
            lambda _: httpx.Response(
                200,
                json={
                    "message": {
                        "DOI": "10.1234/test",
                        "title": ["Correct"],
                        "published": {"date-parts": [[2021]]},
                    }
                },
            )
        )
    )
    monkeypatch.setattr(fetchers, "client", lambda: http)
    raw = b"<article><body><p>Frequency was 5 Hz.</p></body></article>"
    with database(tmp_path, create=True) as db:
        put_paper(
            db,
            {"doi": "10.1234/test", "url": "https://example.org", "title": "Correct", "year": 2020},
            "xml",
            raw,
            "fixture",
        )
        indexer.index(db)
        sid = db.execute("SELECT id FROM spans").fetchone()[0]
        pipeline.extract(db, "What rate?", {"items": [{"span_id": sid, "claim": "5 Hz"}]})

    runner = CliRunner()
    assert runner.invoke(app, ["verify", str(tmp_path)]).exit_code == 0
    result = runner.invoke(app, ["review", str(tmp_path), "--list"])
    assert result.exit_code == 0
    assert "FLAGGED" in result.output
    assert "bibliography: mismatch" in result.output


def test_unicode_tables_and_bounds(tmp_path):
    raw = """<article><abstract><p>Étude α. Next sentence.</p></abstract>
    <body><sec><title>Results</title><p>At 25 °C.</p><table-wrap>
    <table><tr><td><p>β</p></td><td>4.8 mS/cm</td></tr></table>
    </table-wrap></sec></body></article>""".encode()
    with database(tmp_path, create=True) as db:
        put_paper(db, {"url": "https://example.org/test"}, "xml", raw, "fixture")
        assert indexer.index(db) == 4
        assert indexer.index(db) == 4
        rows = db.execute(SPAN_QUERY + " ORDER BY s.start").fetchall()
        assert [quote(r) for r in rows] == [
            "Étude α.",
            "Next sentence.",
            "At 25 °C.",
            "β | 4.8 mS/cm",
        ]
        assert rows[-1]["kind"] == "table-row" and rows[-1]["section"] == "Results"
        assert rows[1]["start"] == len("Étude α.\n")
        db.execute("UPDATE spans SET end=9999 WHERE id=?", (rows[-1]["id"],))
        with pytest.raises(ValueError, match="bounds"):
            quote(db.execute(SPAN_QUERY + " WHERE s.id=?", (rows[-1]["id"],)).fetchone())


def test_invalid_replay_rolls_back(tmp_path):
    with database(tmp_path, create=True) as db:
        pipeline.demo(db)
        sid = db.execute("SELECT id FROM spans").fetchone()[0]
    bad = {"items": [{"span_id": sid, "claim": "5 V"}, {"span_id": "invented", "claim": "7 V"}]}
    with pytest.raises(ValueError, match="span ID"), database(tmp_path) as db:
        pipeline.extract(db, "New question", bad)
    with database(tmp_path) as db:
        assert len(pipeline.evidence(db)) == 2
        with pytest.raises(ValueError):
            pipeline.extract(
                db, "New", {"items": [{"span_id": sid, "claim": "1 V", "quote": "invented"}]}
            )


def test_semantic_inputs_are_blind(tmp_path, monkeypatch):
    seen = []

    def judge(task, instruction, payload):
        seen.append(payload)
        return {"relevance": 1, "supported": False}

    monkeypatch.setattr(verifier, "completion", judge)
    with database(tmp_path, create=True) as db:
        pipeline.demo(db)
        verifier.verify(db, None, semantic=True)
        assert all(r["status"] == "flagged" for r in pipeline.evidence(db))
    assert len(seen) == 2 and all(set(p) == {"question", "quote", "claim"} for p in seen)


def test_live_batches_and_source_digest(tmp_path, monkeypatch):
    with database(tmp_path, create=True) as db:
        put_paper(db, {"url": "https://example.org/p", "year": 2020}, "text", b"5 Hz.", "fixture")
        indexer.index(db)

        def select(task, instructions, payload):
            return {"items": [{"span_id": payload["spans"][0]["span_id"], "claim": "5 Hz"}]}

        monkeypatch.setattr(pipeline, "completion", select)
        assert pipeline.extract(db, "Rate?") == 1
        db.execute("UPDATE papers SET raw=X'00'")
        with pytest.raises(ValueError, match="SHA-256"):
            indexer.index(db)


def test_custom_model_endpoint_keeps_hosted_credentials_separate(monkeypatch):
    from verifylit import models

    sent = {}

    class Reply:
        def raise_for_status(self):
            pass

        def json(self):
            return {"choices": [{"message": {"content": '{"items":[]}'}}]}

    def post(url, **kwargs):
        sent.update(url=url, **kwargs)
        return Reply()

    monkeypatch.setenv("VERIFYLIT_BASE_URL", "http://localhost:1234/v1")
    monkeypatch.setenv("VERIFYLIT_MODEL", "local-test")
    monkeypatch.setenv("OPENAI_API_KEY", "test-placeholder")
    monkeypatch.delenv("VERIFYLIT_API_KEY", raising=False)
    monkeypatch.setattr(models.httpx, "post", post)
    assert models.completion("extract", "Select spans", {}) == {"items": []}
    assert "Authorization" not in sent["headers"]
    assert sent["json"]["model"] == "local-test"


def test_cli_version():
    runner = CliRunner()
    result = runner.invoke(app, ["--version"])
    assert result.exit_code == 0
    assert result.output.strip() == "verifylit 0.2.0"


def test_review_empty_and_note_only(tmp_path):
    with database(tmp_path, create=True) as db:
        put_paper(db, {"url": "https://example.org/p", "year": 2024}, "text", b"5 Hz.", "fixture")
        indexer.index(db)

    runner = CliRunner()
    empty = runner.invoke(app, ["review", str(tmp_path), "--list"])
    assert empty.exit_code == 0
    assert "No claims to review." in empty.output

    with pytest.raises(ValueError, match="Use --claim-id and --decision together"):
        runner.invoke(app, ["review", str(tmp_path), "--note", "Only note"], catch_exceptions=False)


def test_semantic_output_in_review_and_markdown(tmp_path, monkeypatch):
    monkeypatch.setattr(
        verifier,
        "completion",
        lambda task, instruction, payload: {"relevance": 1, "supported": False},
    )
    with database(tmp_path, create=True) as db:
        pipeline.demo(db)
        verifier.verify(db, None, semantic=True)
        md = pipeline.markdown(pipeline.evidence(db))
        assert "semantic: flag — relevance 1/3, unsupported" in md

    runner = CliRunner()
    listed = runner.invoke(app, ["review", str(tmp_path), "--list"])
    assert listed.exit_code == 0
    assert "semantic: relevance 1/3, unsupported" in listed.output


def test_export_guards(tmp_path):
    with database(tmp_path, create=True) as db:
        pipeline.demo(db)

    runner = CliRunner()
    with pytest.raises(ValueError, match="separate from the evidence database"):
        runner.invoke(
            app,
            ["export", str(tmp_path), "--out", str(tmp_path / "evidence.sqlite")],
            catch_exceptions=False,
        )
    with pytest.raises(ValueError, match="markdown or json"):
        runner.invoke(
            app,
            ["export", str(tmp_path), "--format", "csv", "--out", str(tmp_path / "out.csv")],
            catch_exceptions=False,
        )
