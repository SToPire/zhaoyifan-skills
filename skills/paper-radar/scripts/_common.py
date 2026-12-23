#!/usr/bin/env python3
"""Shared utilities for paper-radar scripts."""

from __future__ import annotations

import json
import os
import re
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

ENV_RE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")
ARXIV_ID_RE = re.compile(
    r"(?:(?:arxiv\.org/(?:abs|pdf)/|10\.48550/arxiv\.|arXiv:)|^)(\d{2}(?:0[1-9]|1[0-2])\.\d{4,5})(?:v(\d+))?(?:$|[^0-9])",
    re.I,
)
NON_ALNUM_RE = re.compile(r"[^a-z0-9]+")
GITHUB_URL_RE = re.compile(r"https?://(?:www\.)?(?:github\.com|gitlab\.com)/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+")
DEFAULT_TZ = timezone(timedelta(hours=8), "UTC+08:00")


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def today_str() -> str:
    return datetime.now(DEFAULT_TZ).strftime("%Y-%m-%d")


def make_run_id() -> str:
    return datetime.now(DEFAULT_TZ).strftime("%Y%m%d-%H%M%S")


def expand_env(value: Any) -> Any:
    if isinstance(value, str):
        return ENV_RE.sub(lambda m: os.environ.get(m.group(1), m.group(0)), value)
    if isinstance(value, list):
        return [expand_env(v) for v in value]
    if isinstance(value, dict):
        return {k: expand_env(v) for k, v in value.items()}
    return value


def load_json(path: str | Path) -> Any:
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def write_json(path: str | Path, payload: Any) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
        f.write("\n")


def load_jsonl(path: str | Path) -> list[dict[str, Any]]:
    p = Path(path)
    if not p.exists():
        return []
    rows: list[dict[str, Any]] = []
    with open(p, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            rows.append(json.loads(line))
    return rows


def write_jsonl(path: str | Path, rows: list[dict[str, Any]]) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False, separators=(",", ":")))
            f.write("\n")


def load_config(path: str | Path) -> dict[str, Any]:
    cfg = expand_env(load_json(path))
    if not isinstance(cfg, dict):
        raise ValueError("topics config must be a JSON object")
    return cfg


def normalize_title(title: str) -> str:
    return NON_ALNUM_RE.sub(" ", (title or "").lower()).strip()


def parse_arxiv_id(raw: str | None) -> tuple[str | None, int | None]:
    if not raw:
        return None, None
    m = ARXIV_ID_RE.search(raw)
    if not m:
        return None, None
    ver = int(m.group(2)) if m.group(2) else None
    return m.group(1), ver


def normalize_doi(doi: str | None) -> str | None:
    if not doi:
        return None
    d = doi.strip()
    for prefix in ("https://doi.org/", "http://doi.org/", "doi:"):
        if d.lower().startswith(prefix):
            d = d[len(prefix):]
    return d.strip().lower() or None


def make_paper_key(
    arxiv_id: str | None = None,
    doi: str | None = None,
    openalex_id: str | None = None,
    title: str | None = None,
) -> str:
    if arxiv_id:
        return f"arxiv:{arxiv_id}"
    ndoi = normalize_doi(doi)
    if ndoi:
        m = re.match(r"10\.48550/arxiv\.(\d{4}\.\d{4,5})$", ndoi)
        if m:
            return f"arxiv:{m.group(1)}"
        return f"doi:{ndoi}"
    if openalex_id:
        oid = openalex_id.rstrip("/").split("/")[-1]
        return f"openalex:{oid}"
    return f"title:{normalize_title(title or '')[:80]}"


def extract_code_urls(*texts: str | None) -> list[str]:
    urls: list[str] = []
    seen: set[str] = set()
    for t in texts:
        if not t:
            continue
        for u in GITHUB_URL_RE.findall(t):
            cleaned = u.rstrip(".,;:)")
            if cleaned not in seen:
                seen.add(cleaned)
                urls.append(cleaned)
    return urls


def clean_ws(text: str | None) -> str:
    return re.sub(r"\s+", " ", (text or "")).strip()


def http_get_text(
    url: str,
    headers: dict[str, str] | None = None,
    timeout: int = 25,
    retries: int = 3,
    backoff: float = 2.0,
) -> str:
    hdrs = {"User-Agent": "paper-radar/1.0 (mailto:paper-radar@users.noreply.github.com)"}
    if headers:
        hdrs.update(headers)
    last_err: Exception | None = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers=hdrs)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read().decode("utf-8", errors="replace")
        except urllib.error.HTTPError as exc:
            last_err = exc
            if exc.code in (429, 500, 502, 503, 504) and attempt + 1 < retries:
                time.sleep(backoff * (attempt + 1))
                continue
            raise
        except Exception as exc:
            last_err = exc
            if attempt + 1 < retries:
                time.sleep(backoff * (attempt + 1))
                continue
            raise
    assert last_err is not None
    raise last_err


def http_get_json(
    url: str,
    headers: dict[str, str] | None = None,
    timeout: int = 25,
    retries: int = 3,
) -> Any:
    return json.loads(http_get_text(url, headers=headers, timeout=timeout, retries=retries))


def restore_openalex_abstract(inv_idx: dict[str, list[int]] | None) -> str:
    if not inv_idx or not isinstance(inv_idx, dict):
        return ""
    pos_map: dict[int, str] = {}
    for word, positions in inv_idx.items():
        for pos in positions:
            pos_map[pos] = word
    if not pos_map:
        return ""
    return " ".join(pos_map[i] for i in sorted(pos_map))


def compile_patterns(patterns: list[str] | None) -> list[tuple[str, re.Pattern[str]]]:
    compiled: list[tuple[str, re.Pattern[str]]] = []
    for pat in patterns or []:
        compiled.append((pat, re.compile(pat, re.I)))
    return compiled


def match_topic_rules(
    title: str,
    abstract: str,
    cross_rules: list[dict[str, Any]],
    direct_terms: list[str],
    exclude_patterns: list[str],
) -> dict[str, Any]:
    """Evaluate 2D cross-axis and direct-term regex rules against title + abstract."""
    text = f"{title}\n{abstract}"
    matched_rules: list[str] = []
    matched_direct: list[str] = []
    matched_excludes: list[str] = []

    for pat, rx in compile_patterns(direct_terms):
        if rx.search(text):
            matched_direct.append(pat)

    for rule in cross_rules or []:
        rname = rule.get("name", "unnamed")
        a_hits = [p for p, rx in compile_patterns(rule.get("axis_a")) if rx.search(text)]
        b_hits = [p for p, rx in compile_patterns(rule.get("axis_b")) if rx.search(text)]
        if a_hits and b_hits:
            matched_rules.append(f"{rname}({a_hits[0]} × {b_hits[0]})")

    for pat, rx in compile_patterns(exclude_patterns):
        if rx.search(text):
            matched_excludes.append(pat)

    recalled = bool(matched_direct or matched_rules)
    excluded = bool(matched_excludes) and not bool(matched_direct)
    return {
        "recalled": recalled and not excluded,
        "excluded": excluded,
        "matched_rules": matched_rules,
        "matched_direct": matched_direct,
        "matched_excludes": matched_excludes,
    }
