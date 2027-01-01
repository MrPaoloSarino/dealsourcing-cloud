"""Full listing texts, kept out of the main data files so the deal screen stays quick to load.

docs/data/text/<source>-<0..31>.json = {path: entry}. Entry keys (empty ones left out):
  d date read, t text (cut at TEXT_MAX), f flags (read from the uncut text), b broker, c industry,
  s stage, p / r / cf price / revenue / cash flow, x 1 = the page was gone (404), e 1 = the page gave an error.
Sources with texts: bfs (from fetch_details.py), fcbb, bizben, vaid, ibex, synergy, viking (their scrapers read the full text).
"""

from __future__ import annotations

import json
import os

SHARDS = 32
TEXT_MAX = 1500


def shard_of(path: str) -> int:
    """Same sum as textShard() in docs/app.html and text_shard() in ds_api.py."""
    return sum(ord(ch) for ch in path) % SHARDS


def shard_file(source: str, n: int, text_dir: str) -> str:
    return os.path.join(text_dir, f"{source}-{n}.json")


def cut(text: str) -> str:
    return text if len(text) <= TEXT_MAX else text[:TEXT_MAX].rsplit(" ", 1)[0] + "…"


def load_texts(source: str, text_dir: str) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for n in range(SHARDS):
        p = shard_file(source, n, text_dir)
        if os.path.exists(p):
            with open(p, encoding="utf-8") as f:
                out.update(json.load(f))
    return out


def save_texts(source: str, texts: dict[str, dict], text_dir: str) -> None:
    os.makedirs(text_dir, exist_ok=True)
    groups: list[dict] = [{} for _ in range(SHARDS)]
    for path in sorted(texts):
        groups[shard_of(path)][path] = texts[path]
    for n, g in enumerate(groups):
        with open(shard_file(source, n, text_dir), "w", encoding="utf-8") as f:
            json.dump(g, f, separators=(",", ":"), ensure_ascii=False)
