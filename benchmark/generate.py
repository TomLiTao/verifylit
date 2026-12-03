"""Run a paired, one-excerpt-per-paper benchmark with llama.cpp, offline."""

import argparse
import json
import os
import subprocess
import time
from pathlib import Path

from verifylit.storage import digest, encode

QUESTION = (
    "What room-temperature (including 25 °C) ionic conductivity does the supplied "
    "excerpt report? Keep the printed value, unit and qualifier. Abstain if absent."
)
FIELDS = {
    "naive": {
        "claim": "brief answer with units, or empty",
        "doi": "source DOI",
        "quote": "exact support or empty",
    },
    "verifylit": {
        "claim": "brief answer with units, or empty",
        "span_id": "supplied span ID or empty",
    },
}
BASE = Path(__file__).resolve().parent


def prompt_for(paper, arm):
    excerpt = paper["excerpt"]
    paper_id = digest(encode([paper["doi"], digest(excerpt)]))[:20]
    sid = f"{paper_id}:0-{len(excerpt)}"
    text = f"{QUESTION}\nDOI: {paper['doi']}\nTitle: {paper['title']}\nExcerpt: {excerpt}\n"
    if arm == "verifylit":
        text += f"Span ID: {sid}\n"
    return text + f"Return one JSON object with these fields: {json.dumps(FIELDS[arm])}."


def run(args):
    papers = json.loads((BASE / "corpus.json").read_text(encoding="utf-8"))
    args.out.mkdir(parents=True, exist_ok=True)
    for i, paper in enumerate(papers):
        for arm in list(FIELDS) if i % 2 == 0 else list(reversed(FIELDS)):
            path = args.out / f"{paper['slug']}-{arm}.json"
            if path.exists():
                continue
            prompt = prompt_for(paper, arm)
            chat = (
                "<|message_system|><|content_text|>Thinking effort level: 0<|end_message|>"
                "<|message_user|><|content_text|>"
                + prompt
                + "<|end_message|><|message_model|><|content_text|>"
            )
            schema = {
                "type": "object",
                "properties": {k: {"type": "string"} for k in FIELDS[arm]},
                "required": list(FIELDS[arm]),
                "additionalProperties": False,
            }
            command = [
                str(args.binary),
                "-m",
                str(args.model),
                "-ngl",
                "0",
                "-t",
                str(args.threads),
                "-c",
                "1536",
                "-n",
                "200",
                "--seed",
                "42",
                "--temp",
                "0",
                "--no-warmup",
                "--no-display-prompt",
                "--color",
                "off",
                "-no-cnv",
                "-j",
                json.dumps(schema),
                "-p",
                chat,
            ]
            start = time.monotonic()
            proc = subprocess.run(
                command,
                check=False,
                capture_output=True,
                text=True,
                timeout=300,
                env={**os.environ, "LD_LIBRARY_PATH": str(args.binary.parent)},
            )
            if proc.returncode:
                raise RuntimeError(proc.stderr[-1000:])
            record = {
                "arm": arm,
                "paper": paper["slug"],
                "model": args.model.name,
                "prompt": prompt,
                "raw": proc.stdout.strip(),
                "wall_seconds": round(time.monotonic() - start, 3),
            }
            temp = path.with_suffix(".tmp")
            temp.write_text(
                json.dumps(record, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
            )
            temp.replace(path)
            print(path.name, record["wall_seconds"], flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--binary", type=Path, required=True)
    parser.add_argument("--model", type=Path, required=True)
    parser.add_argument("--threads", type=int, default=12)
    parser.add_argument("--out", type=Path, default=BASE / "outputs")
    run(parser.parse_args())
