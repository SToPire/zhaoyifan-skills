#!/usr/bin/env python3
"""Deduplicate fetched papers against seen.jsonl, detect state transitions, and pack review batches."""

from __future__ import annotations

import argparse
import re
from pathlib import Path
from typing import Any

from _common import load_json, load_jsonl, normalize_title, write_json

ACCEPT_RE = re.compile(r"\b(accepted|to appear|published|proceedings|osdi|sosp|asplos|eurosys|nsdi|isca|micro|hpca|atc)\b", re.I)


def detect_updates(prev: dict[str, Any], cur: dict[str, Any]) -> list[str]:
    reasons: list[str] = []
    prev_ver = prev.get("arxiv_version") or 0
    cur_ver = cur.get("arxiv_version") or 0
    prev_venue = (prev.get("venue") or "").strip()
    cur_venue = (cur.get("venue") or "").strip()
    prev_comment = (prev.get("comment") or "").strip()
    cur_comment = (cur.get("comment") or "").strip()
    prev_code = prev.get("code_url") or ""
    cur_codes = cur.get("code_urls") or []

    if cur_venue and not prev_venue:
        reasons.append(f"新增发表会议/期刊: {cur_venue}")
    if cur_comment and cur_comment != prev_comment and ACCEPT_RE.search(cur_comment):
        reasons.append(f"arXiv 备注更新(疑似录用): {cur_comment}")
    if cur_codes and not prev_code:
        reasons.append(f"新增开源代码链接: {cur_codes[0]}")
    # Only surface plain version bump if paper was previously S/A tier
    if cur_ver > prev_ver and prev.get("tier") in ("S", "A") and not reasons:
        reasons.append(f"已追踪高分论文版本更新: v{prev_ver} -> v{cur_ver}")
    return reasons


def find_related_tracked(paper: dict[str, Any], tracked_list: list[dict[str, Any]], limit: int = 3) -> list[dict[str, Any]]:
    if not tracked_list:
        return []
    tokens = set(re.findall(r"[a-z0-9]{3,}", f"{paper.get('title', '')} {paper.get('abstract', '')}".lower()))
    stop = {"the", "and", "for", "with", "that", "from", "this", "are", "using", "based", "system", "systems", "paper"}
    tokens -= stop
    scored: list[tuple[int, dict[str, Any]]] = []
    for t in tracked_list:
        if t.get("paper_key") == paper.get("paper_key"):
            continue
        t_text = " ".join(
            [
                t.get("title") or "",
                " ".join(t.get("tags") or []),
                t.get("one_liner_zh") or "",
            ]
        ).lower()
        t_tokens = set(re.findall(r"[a-z0-9]{3,}", t_text)) - stop
        overlap = len(tokens & t_tokens)
        if overlap >= 2:
            scored.append((overlap, t))
    scored.sort(key=lambda x: x[0], reverse=True)
    return [
        {
            "paper_key": t.get("paper_key"),
            "title": t.get("title"),
            "tier": t.get("tier"),
            "affiliations_zh": t.get("affiliations_zh"),
            "one_liner_zh": t.get("one_liner_zh"),
        }
        for _, t in scored[:limit]
    ]


def main() -> int:
    parser = argparse.ArgumentParser(description="Dedup fetched papers and pack review batches.")
    parser.add_argument("--fetched", required=True, help="Input fetched.json from fetch_papers.py")
    parser.add_argument("--seen", help="Optional path to _state/seen.jsonl")
    parser.add_argument("--tracked", help="Optional path to _state/tracked.json")
    parser.add_argument("--batch-size", type=int, default=12, help="Candidates per review batch")
    parser.add_argument("--out-dir", required=True, help="Output directory for candidates.json and batches/")
    args = parser.parse_args()

    fetched = load_json(args.fetched)
    seen_rows = load_jsonl(args.seen) if args.seen and Path(args.seen).exists() else []
    tracked_raw = load_json(args.tracked) if args.tracked and Path(args.tracked).exists() else {}
    tracked_list = tracked_raw.get("papers", []) if isinstance(tracked_raw, dict) else (tracked_raw or [])

    seen_by_key = {r["paper_key"]: r for r in seen_rows if r.get("paper_key")}
    seen_by_title = {r.get("norm_title"): r for r in seen_rows if r.get("norm_title")}

    candidates: list[dict[str, Any]] = []
    skipped_seen = 0
    update_count = 0

    for paper in fetched.get("papers") or []:
        key = paper["paper_key"]
        nt = paper.get("norm_title") or normalize_title(paper.get("title", ""))
        prev = seen_by_key.get(key) or seen_by_title.get(nt)

        if prev is not None:
            updates = detect_updates(prev, paper)
            if not updates:
                skipped_seen += 1
                continue
            item = dict(paper)
            item["status"] = "updated"
            item["update_reasons"] = updates
            item["previous_tier"] = prev.get("tier")
            item["previous_score"] = prev.get("score")
            update_count += 1
        else:
            # Skip tracked_watch-only papers that weren't recalled by anything else and have no prev
            if paper.get("recall_channels") == ["tracked_watch"]:
                skipped_seen += 1
                continue
            item = dict(paper)
            item["status"] = "new"
            item["update_reasons"] = []

        item["related_tracked"] = find_related_tracked(item, tracked_list)
        candidates.append(item)

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    batches_dir = out_dir / "batches"
    batches_dir.mkdir(parents=True, exist_ok=True)

    batch_files: list[str] = []
    for idx in range(0, len(candidates), args.batch_size):
        chunk = candidates[idx : idx + args.batch_size]
        bpath = batches_dir / f"batch_{idx // args.batch_size + 1:03d}.json"
        write_json(bpath, {"batch_index": idx // args.batch_size + 1, "count": len(chunk), "candidates": chunk})
        batch_files.append(str(bpath))

    packed = {
        "fetched_at": fetched.get("fetched_at"),
        "topic_name": fetched.get("topic_name"),
        "stats": {
            **(fetched.get("stats") or {}),
            "skipped_already_seen": skipped_seen,
            "new_candidates": len(candidates) - update_count,
            "updated_candidates": update_count,
            "total_candidates": len(candidates),
            "batch_count": len(batch_files),
        },
        "warnings": fetched.get("warnings") or [],
        "excluded_samples": fetched.get("excluded_samples") or [],
        "batch_files": batch_files,
        "candidates": candidates,
    }
    write_json(out_dir / "candidates.json", packed)
    print(
        f"Packed {len(candidates)} candidates "
        f"(new={len(candidates) - update_count}, updated={update_count}, skipped_seen={skipped_seen}, "
        f"batches={len(batch_files)}) -> {out_dir / 'candidates.json'}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
