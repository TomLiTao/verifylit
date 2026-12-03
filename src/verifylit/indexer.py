"""source_spans_v1 uses half-open Unicode character offsets in canonical text."""

import json
import re
import subprocess

from lxml import etree

from .storage import digest


def compact(text):
    return " ".join(text.split())


def node_text(node):
    return compact("".join(node.itertext()))


def xml_blocks(raw):
    root = etree.fromstring(raw, etree.XMLParser(resolve_entities=False, no_network=True))
    for el in root.iter():
        if not isinstance(el.tag, str):
            continue
        if "}" in el.tag:
            el.tag = etree.QName(el).localname
    for el in root.xpath("//abstract//p | //body//p[not(ancestor::table)] | //body//table//tr"):
        ancestors = el.xpath("ancestor::sec[1]/title | ancestor::abstract[1]")
        section = "Body"
        if ancestors:
            section = "Abstract" if ancestors[-1].tag == "abstract" else node_text(ancestors[-1])
        if el.tag == "tr":
            cells = [node_text(c) for c in el.xpath("./td | ./th")]
            yield section, "table-row", " | ".join(cells)
        else:
            yield section, "sentence", node_text(el)


def blocks(raw, fmt, meta):
    if fmt == "xml":
        yield from xml_blocks(raw)
        return
    if fmt == "pdf":
        try:
            result = subprocess.run(
                ["pdftotext", "-enc", "UTF-8", "-layout", "-", "-"],
                input=raw,
                capture_output=True,
                check=True,
                timeout=60,
            )
        except (FileNotFoundError, subprocess.SubprocessError) as exc:
            raise ValueError("PDF extraction needs Poppler pdftotext and a readable PDF.") from exc
        raw = result.stdout
    text = raw.decode("utf-8", errors="replace") if fmt == "pdf" else raw.decode("utf-8")
    for paragraph in re.split(r"\n\s*\n", text):
        yield meta.get("section", "Full text"), "sentence", compact(paragraph)


def index(db):
    for doc in db.execute("SELECT * FROM papers"):
        if digest(doc["raw"]) != doc["sha"]:
            raise ValueError("Stored source failed SHA-256 verification.")
        pieces, spans = [], []
        pos = 0
        for section, kind, paragraph in blocks(doc["raw"], doc["format"], json.loads(doc["meta"])):
            if not paragraph:
                continue
            parts = (
                re.split(r"(?<=[.!?])\s+(?=[A-Z0-9(])", paragraph)
                if kind == "sentence"
                else [paragraph]
            )
            for part in parts:
                start, end = pos, pos + len(part)
                sid = f"{doc['id']}:{start}-{end}"
                spans.append((sid, doc["id"], section, kind, start, end))
                pieces.append(part)
                pos = end + 1
        if not spans:
            raise ValueError("No selectable text in " + doc["id"])
        canonical = "\n".join(pieces)
        if doc["text_sha"] and doc["text_sha"] != digest(canonical):
            raise ValueError("Canonicalization changed. Create a fresh run.")
        db.execute(
            "UPDATE papers SET canonical=?,text_sha=? WHERE id=?",
            (canonical, digest(canonical), doc["id"]),
        )
        db.executemany("INSERT OR IGNORE INTO spans VALUES(?,?,?,?,?,?)", spans)
    return db.execute("SELECT count(*) FROM spans").fetchone()[0]
