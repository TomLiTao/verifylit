import httpx
import pytest

from verifylit import fetchers, indexer, pipeline, verifier
from verifylit.storage import configure, database, put_paper

ATOM = """<feed xmlns="http://www.w3.org/2005/Atom"><entry>
<id>http://arxiv.org/abs/2401.01234v1</id><title>Example preprint</title>
<published>2024-01-02T00:00:00Z</published></entry></feed>"""
JATS = (
    b"<article><body><sec><title>Results</title><p>Frequency was 5 Hz.</p></sec></body></article>"
)


def test_three_sources_and_partial_outage(tmp_path):
    def serve(req):
        url = str(req.url)
        if req.url.path.endswith("/search"):
            return httpx.Response(
                200,
                json={
                    "resultList": {
                        "result": [
                            {
                                "pmcid": "PMC123",
                                "pubYear": "2021",
                                "title": "Example.",
                                "doi": "10.1234/test",
                            }
                        ]
                    }
                },
            )
        if "fullTextXML" in url:
            return httpx.Response(200, content=JATS)
        if "export.arxiv" in url:
            return httpx.Response(503)
        if "openalex" in url:
            return httpx.Response(
                200,
                json={
                    "results": [
                        {
                            "display_name": "Public paper",
                            "publication_year": 2024,
                            "doi": "https://doi.org/10.1234/pdf",
                            "best_oa_location": {"pdf_url": "https://example.org/pdf"},
                        }
                    ]
                },
            )
        return httpx.Response(200, content=b"%PDF-1.4 test")

    with (
        httpx.Client(transport=httpx.MockTransport(serve)) as http,
        database(tmp_path, create=True) as db,
    ):
        count, errors = fetchers.fetch(db, http, "conductivity", 5)
        assert count == 2 and errors == [("arxiv", "HTTP 503")]
        assert {r[0] for r in db.execute("SELECT format FROM papers")} == {"pdf", "xml"}


def test_arxiv_identity():
    http = httpx.Client(transport=httpx.MockTransport(lambda _: httpx.Response(200, text=ATOM)))
    paper = next(fetchers.arxiv(http, "topic", 1))
    assert fetchers.lookup(http, paper) == ("Example preprint", {2024}, True)


@pytest.mark.parametrize(
    "code,title,expected",
    [
        (200, "Correct", "pass"),
        (200, "Wrong", "mismatch"),
        (404, "", "mismatch"),
        (429, "", "unavailable"),
    ],
)
def test_crossref(code, title, expected, tmp_path):
    http = httpx.Client(
        transport=httpx.MockTransport(
            lambda _: httpx.Response(
                code,
                json={
                    "message": {
                        "DOI": "10.1234/test",
                        "title": [title],
                        "published": {"date-parts": [[2020]]},
                    }
                },
            )
        )
    )
    with database(tmp_path, create=True) as db:
        put_paper(
            db,
            {"doi": "10.1234/test", "url": "https://example.org", "title": "Correct", "year": 2020},
            "xml",
            JATS,
            "fixture",
        )
        indexer.index(db)
        sid = db.execute("SELECT id FROM spans").fetchone()[0]
        pipeline.extract(db, "What rate?", {"items": [{"span_id": sid, "claim": "5 Hz"}]})
        verifier.verify(db, http)
        assert pipeline.evidence(db)[0]["checks"]["bibliography"]["status"] == expected
        configure(db, "offline_references", {})
        verifier.verify(db, None)
        assert pipeline.evidence(db)[0]["checks"]["bibliography"]["status"] == "mismatch"


def test_incomplete_upstream_records_skipped(tmp_path):
    def serve(req):
        url = str(req.url)
        if req.url.path.endswith("/search"):
            return httpx.Response(
                200,
                json={
                    "resultList": {
                        "result": [
                            {"pmcid": "PMC1", "title": "Missing year"},
                            {
                                "pmcid": "PMC2",
                                "pubYear": "2023",
                                "title": "Valid XML.",
                                "doi": "10.1234/ok",
                            },
                        ]
                    }
                },
            )
        if "fullTextXML" in url:
            return httpx.Response(200, content=JATS)
        if "export.arxiv" in url:
            return httpx.Response(
                200, text=ATOM.replace("<published>2024-01-02T00:00:00Z</published>", "")
            )
        if "openalex" in url:
            return httpx.Response(
                200,
                json={
                    "results": [
                        {
                            "display_name": "No year",
                            "best_oa_location": {"pdf_url": "https://example.org/skip.pdf"},
                        }
                    ]
                },
            )
        if "api.crossref.org" in url:
            return httpx.Response(
                200,
                json={
                    "message": {
                        "DOI": "10.1234/ok",
                        "title": ["Valid XML"],
                        "published": {"date-parts": [[None]]},
                    }
                },
            )
        return httpx.Response(404)

    with (
        httpx.Client(transport=httpx.MockTransport(serve)) as http,
        database(tmp_path, create=True) as db,
    ):
        count, errors = fetchers.fetch(db, http, "conductivity", 5)
        assert count == 1 and errors == []
        assert fetchers.lookup(http, {"doi": "10.1234/ok"}) == ("Valid XML", set(), True)
