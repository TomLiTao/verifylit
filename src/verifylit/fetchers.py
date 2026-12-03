"""Public metadata and open-access full text. All requests use the injected client."""

import itertools
import os
import re
from datetime import UTC, datetime
from urllib.parse import quote, urlsplit

import httpx
from lxml import etree

from . import __version__
from .storage import put_paper

EPMC = "https://www.ebi.ac.uk/europepmc/webservices/rest"
ARXIV = "https://export.arxiv.org/api/query"
OPENALEX = "https://api.openalex.org/works"
ATOM = {"a": "http://www.w3.org/2005/Atom", "x": "http://arxiv.org/schemas/atom"}
MAX_BYTES = 35_000_000


def client():
    return httpx.Client(
        timeout=25,
        follow_redirects=True,
        headers={"User-Agent": f"verifylit/{__version__} (open literature evidence CLI)"},
    )


def xml(raw):
    return etree.fromstring(raw, etree.XMLParser(resolve_entities=False, no_network=True))


def epmc(client, query, limit):
    res = client.get(
        EPMC + "/search",
        params={"query": f"({query}) AND OPEN_ACCESS:Y", "format": "json", "pageSize": limit},
    )
    res.raise_for_status()
    for item in res.json()["resultList"]["result"]:
        pmcid = item.get("pmcid", "")
        title = item.get("title")
        pub_year = str(item.get("pubYear", ""))
        if not re.fullmatch(r"PMC\d+", pmcid) or not title or not pub_year.isdigit():
            continue
        yield {
            "title": title.rstrip("."),
            "year": int(pub_year),
            "doi": item.get("doi"),
            "url": f"https://europepmc.org/articles/{pmcid}",
            "authors": item.get("authorString", ""),
            "provider": "Europe PMC",
            "fulltext_url": f"{EPMC}/{pmcid}/fullTextXML",
        }


def arxiv_records(raw):
    for entry in xml(raw).xpath("//a:entry", namespaces=ATOM):

        def field(tag, entry=entry):
            return " ".join(entry.findtext(tag, "", ATOM).split())

        aid = field("a:id").split("/abs/")[-1]
        title = field("a:title")
        published_year = field("a:published")[:4]
        if (
            not re.fullmatch(r"(?:[\w.-]+/\d{7}|\d{4}\.\d{4,5})(?:v\d+)?", aid)
            or not title
            or not published_year.isdigit()
        ):
            continue
        yield {
            "title": title,
            "year": int(published_year),
            "doi": field("x:doi") or None,
            "arxiv": aid,
            "url": "https://arxiv.org/abs/" + aid,
            "provider": "arXiv",
            "fulltext_url": "https://arxiv.org/pdf/" + aid,
        }


def arxiv(client, query, limit):
    res = client.get(
        ARXIV, params={"search_query": 'all:"' + query.replace('"', "") + '"', "max_results": limit}
    )
    res.raise_for_status()
    yield from arxiv_records(res.content)


def openalex(client, query, limit):
    params = {"search": query, "filter": "is_oa:true", "per_page": limit}
    if key := os.getenv("OPENALEX_API_KEY"):
        params["api_key"] = key
    res = client.get(OPENALEX, params=params)
    res.raise_for_status()
    for item in res.json()["results"]:
        loc = item.get("best_oa_location") or {}
        if (
            urlsplit(loc.get("pdf_url") or "").scheme != "https"
            or not item.get("display_name")
            or item.get("publication_year") is None
        ):
            continue
        doi = (item.get("doi") or "").removeprefix("https://doi.org/") or None
        yield {
            "title": item["display_name"],
            "year": item["publication_year"],
            "doi": doi,
            "url": item.get("doi") or item["id"],
            "fulltext_url": loc["pdf_url"],
            "license": loc.get("license"),
            "provider": "OpenAlex",
        }


def source_bytes(client, url):
    with client.stream("GET", url) as res:
        res.raise_for_status()
        data = bytearray()
        for block in res.iter_bytes():
            data.extend(block)
            if len(data) > MAX_BYTES:
                raise ValueError("source exceeds 35 MB")
    raw = bytes(data)
    if raw.startswith(b"%PDF-"):
        return "pdf", raw
    root = xml(raw)
    if etree.QName(root).localname != "article":
        raise ValueError("expected a JATS article or PDF")
    return "xml", raw


def public_error(exc):
    if isinstance(exc, httpx.HTTPStatusError):
        return f"HTTP {exc.response.status_code}"
    if isinstance(exc, httpx.RequestError):
        return type(exc).__name__
    return str(exc)[:240]


def fetch(db, http, query, limit):
    if not 1 <= limit <= 100:
        raise ValueError("max-papers must be between 1 and 100")
    streams = []
    errors = []
    for provider in (epmc, arxiv, openalex):
        try:
            streams.append(list(provider(http, query, limit)))
        except (httpx.HTTPError, ValueError, KeyError, etree.XMLSyntaxError) as exc:
            errors.append((provider.__name__, public_error(exc)))
    count = 0
    known = set()
    for candidates in itertools.zip_longest(*streams):
        for meta in filter(None, candidates):
            key = (meta.get("doi") or meta["url"]).casefold()
            if key in known:
                continue
            try:
                fmt, raw = source_bytes(http, meta["fulltext_url"])
            except (httpx.HTTPError, ValueError, etree.XMLSyntaxError) as exc:
                errors.append((meta["provider"], f"{meta['url']}: {public_error(exc)}"))
                continue
            put_paper(db, meta, fmt, raw, datetime.now(UTC).isoformat())
            known.add(key)
            count += 1
            if count == limit:
                break
        if count == limit:
            break
    db.execute("DELETE FROM fetch_errors")
    db.executemany("INSERT INTO fetch_errors VALUES(?,?)", errors)
    return count, errors


def lookup(client, meta):
    """Return authoritative title, years and identifier, or a definite miss."""
    if aid := meta.get("arxiv"):
        res = client.get(ARXIV, params={"id_list": aid})
        res.raise_for_status()
        for entry in arxiv_records(res.content):
            if re.sub(r"v\d+$", "", entry["arxiv"]) == re.sub(r"v\d+$", "", aid):
                return entry["title"], {entry["year"]}, True
        return None
    doi = meta.get("doi")
    if not doi:
        raise ValueError("missing DOI or arXiv ID")
    res = client.get("https://api.crossref.org/works/" + quote(doi, safe="/"))
    if res.status_code == 404:
        return None
    res.raise_for_status()
    msg = res.json()["message"]
    years = {
        v["date-parts"][0][0]
        for k, v in msg.items()
        if k in {"published", "published-print", "published-online", "issued"}
        and v.get("date-parts")
        and v["date-parts"][0]
        and v["date-parts"][0][0] is not None
    }
    titles = msg.get("title") or []
    if not titles:
        raise ValueError("Crossref record missing title")
    title = re.sub(r"<[^>]+>", "", titles[0])
    return title, years, msg["DOI"].casefold() == doi.casefold()
