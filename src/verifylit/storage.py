"""A single evidence run. Each public stage commits its changes together."""

import hashlib
import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS papers(
 id TEXT PRIMARY KEY, meta TEXT NOT NULL, format TEXT NOT NULL, raw BLOB NOT NULL,
 sha TEXT NOT NULL, retrieved TEXT NOT NULL, canonical TEXT, text_sha TEXT);
CREATE TABLE IF NOT EXISTS spans(id TEXT PRIMARY KEY, paper TEXT REFERENCES papers,
 section TEXT, kind TEXT, start INTEGER NOT NULL, end INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS claims(id TEXT PRIMARY KEY, question TEXT NOT NULL,
 span TEXT REFERENCES spans, claim TEXT NOT NULL, checks TEXT, decision TEXT, note TEXT);
CREATE TABLE IF NOT EXISTS fetch_errors(provider TEXT, detail TEXT);
"""


def digest(value):
    if isinstance(value, str):
        value = value.encode()
    return hashlib.sha256(value).hexdigest()


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


@contextmanager
def database(folder: Path, *, create=False):
    path = folder / "evidence.sqlite"
    if not create and not path.is_file():
        raise ValueError("Run fetch or demo first.")
    if create:
        folder.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path, timeout=30)
    connection.row_factory = sqlite3.Row
    try:
        connection.execute("PRAGMA foreign_keys=ON")
        if create:
            connection.executescript(SCHEMA)
        connection.execute("BEGIN IMMEDIATE")
        yield connection
        connection.commit()
    except BaseException:
        connection.rollback()
        raise
    finally:
        connection.close()


def put_paper(db, meta, fmt, raw, retrieved):
    sha = digest(raw)
    paper = digest(encode([meta.get("doi") or meta["url"], sha]))[:20]
    db.execute(
        "INSERT OR IGNORE INTO papers VALUES(?,?,?,?,?,?,NULL,NULL)",
        (paper, encode(meta), fmt, raw, sha, retrieved),
    )
    return paper


def setting(db, key, default=None):
    row = db.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    return json.loads(row[0]) if row else default


def configure(db, key, value):
    db.execute("INSERT OR REPLACE INTO settings VALUES(?,?)", (key, encode(value)))


def quote(row):
    text, start, end = row["canonical"], row["start"], row["end"]
    if not (0 <= start < end <= len(text)) or digest(text) != row["text_sha"]:
        raise ValueError("Canonical source or span bounds changed. Re-index the run.")
    return text[start:end]


SPAN_QUERY = """SELECT s.*,p.canonical,p.text_sha,p.meta,p.sha,p.retrieved
 FROM spans s JOIN papers p ON p.id=s.paper"""
