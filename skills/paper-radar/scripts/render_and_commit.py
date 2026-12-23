#!/usr/bin/env python3
"""Validate review, render Chinese weekly Markdown digest, and write updated state files."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any

from _common import load_config, load_json, load_jsonl, today_str, write_json, write_jsonl
from validate_review import validate


def format_authors(authors: list[str], limit: int = 5) -> str:
    if not authors:
        return "未知"
    if len(authors) <= limit:
        return ", ".join(authors)
    return ", ".join(authors[:limit]) + f" 等 ({len(authors)} 位作者)"


def format_links(cand: dict[str, Any], rev: dict[str, Any]) -> str:
    parts: list[str] = []
    if cand.get("url"):
        label = f"arXiv:{cand['arxiv_id']}v{cand.get('arxiv_version') or 1}" if cand.get("arxiv_id") else "论文链接"
        parts.append(f"[{label}]({cand['url']})")
    if cand.get("pdf_url"):
        parts.append(f"[PDF]({cand['pdf_url']})")
    code = rev.get("code_url") or ((cand.get("code_urls") or [None])[0])
    if code:
        parts.append(f"[Code]({code})")
    return " · ".join(parts) if parts else "—"


def render_markdown(
    cfg: dict[str, Any],
    packed: dict[str, Any],
    review: dict[str, Any],
    report_date: str,
    run_id: str,
) -> str:
    topic_name = cfg.get("topic_name") or packed.get("topic_name") or "学术与工业界论文雷达"
    stats = packed.get("stats") or {}
    cand_map = {c["paper_key"]: c for c in (packed.get("candidates") or [])}
    rev_list = review.get("reviews") or []

    enriched = []
    for r in rev_list:
        c = cand_map[r["paper_key"]]
        enriched.append((c, r))

    enriched.sort(key=lambda pair: (-float(pair[1]["score"]), pair[0].get("updated_date") or "", pair[0]["paper_key"]))

    s_items = [p for p in enriched if p[1]["tier"] == "S"]
    a_items = [p for p in enriched if p[1]["tier"] == "A"]
    b_items = [p for p in enriched if p[1]["tier"] == "B"]
    updated_items = [p for p in enriched if p[0].get("status") == "updated" and p[1]["tier"] != "DROP"]

    max_items = int((cfg.get("filtering") or {}).get("max_report_items", 20))
    selected_sa = (s_items + a_items)[:max_items]

    lines: list[str] = []
    lines.append(f"# {topic_name}周报 - {report_date}")
    lines.append("")
    lines.append(
        f"> **覆盖窗口**：近 {stats.get('window_days', '?')} 天（自 {stats.get('since_date', '?')} 起） | "
        f"**扫描**：arXiv {stats.get('arxiv_scanned', 0)} 篇 · 顶会 {stats.get('openalex_venue_scanned', 0)} 篇 | "
        f"**初筛召回**：{stats.get('total_candidates', 0)} 篇（新增 {stats.get('new_candidates', 0)} / 更新 {stats.get('updated_candidates', 0)}） | "
        f"**入选**：S 级 **{len(s_items)}** · A 级 **{len(a_items)}** · B 级 **{len(b_items)}**  "
    )
    lines.append(f"> **Run ID**：`{run_id}`")
    lines.append("")
    lines.append("### 本期趋势综述")
    lines.append("")
    lines.append(review["weekly_synthesis_zh"].strip())
    lines.append("")

    if updated_items:
        lines.append("## 已追踪论文状态更新")
        lines.append("")
        for c, r in updated_items:
            reasons = "；".join(c.get("update_reasons") or [])
            lines.append(
                f"- **[{c['title']}]({c.get('url', '')})**（`{r['tier']}` / {r['score']:.1f}）— {reasons}"
            )
        lines.append("")

    if selected_sa:
        lines.append("## 本期精选总览（S / A 级）")
        lines.append("")
        lines.append("| 档位 | 分数 | 论文 | 机构 / 属性 | 方向 | 一句话要点 |")
        lines.append("| :--- | :---: | :--- | :--- | :--- | :--- |")
        for c, r in selected_sa:
            title_cell = f"[{c['title']}]({c.get('url', '')})" if c.get("url") else c["title"]
            aff_cell = f"{r.get('affiliations_zh', '未知')}（{r.get('affiliation_type', '未知')}）"
            lines.append(
                f"| **{r['tier']}** | {float(r['score']):.1f} | {title_cell} | {aff_cell} | {r['category']} | {r['one_liner_zh']} |"
            )
        lines.append("")
    else:
        lines.append("## 本期精选总览")
        lines.append("")
        lines.append("本期窗口内暂无达到 S/A 级阈值的新增高相关论文。")
        lines.append("")

    if s_items:
        lines.append("## S 级重点推荐（建议精读）")
        lines.append("")
        for c, r in s_items:
            lines.append(f"### [{c['title']}]({c.get('url', '')})（`S` · {float(r['score']):.1f} 分）")
            lines.append("")
            lines.append(f"- **一句话总结**：{r['one_liner_zh']}")
            lines.append(f"- **机构与作者**：{r['affiliations_zh']}（{r['affiliation_type']}）｜{format_authors(c.get('authors') or [])}")
            venue_str = c.get("venue") or (f"arXiv 预印本（{c.get('primary_category', '')}）" if c.get("arxiv_id") else "未知")
            if c.get("comment"):
                venue_str += f" · 备注：{c['comment']}"
            lines.append(f"- **出处与日期**：{venue_str}｜{c.get('updated_date') or c.get('published_date') or '未知'}")
            lines.append(f"- **核心痛点**：{r['problem_zh']}")
            lines.append(f"- **关键方案**：{r['method_zh']}")
            lines.append(f"- **核心指标**：{r['metrics_zh']}")
            if r.get("comparison_zh"):
                lines.append(f"- **与已有工作对比**：{r['comparison_zh']}")
            lines.append(f"- **链接与标签**：{format_links(c, r)}｜标签：`{'`, `'.join(r.get('tags') or [])}`")
            lines.append("")

    if a_items:
        lines.append("## A 级值得关注")
        lines.append("")
        for c, r in a_items:
            lines.append(f"### [{c['title']}]({c.get('url', '')})（`A` · {float(r['score']):.1f} 分）")
            lines.append("")
            lines.append(f"- **一句话总结**：{r['one_liner_zh']}")
            lines.append(f"- **机构与出处**：{r['affiliations_zh']}（{r['affiliation_type']}）｜{c.get('venue') or c.get('primary_category') or 'arXiv'}｜{c.get('updated_date') or c.get('published_date') or ''}")
            lines.append(f"- **问题与方法**：{r['problem_zh']} {r['method_zh']}")
            lines.append(f"- **关键数据**：{r['metrics_zh']}")
            if r.get("comparison_zh"):
                lines.append(f"- **对比脉络**：{r['comparison_zh']}")
            lines.append(f"- **链接**：{format_links(c, r)}｜标签：`{'`, `'.join(r.get('tags') or [])}`")
            lines.append("")

    if b_items:
        lines.append("## B 级边缘参考（仅归档备查）")
        lines.append("")
        for c, r in b_items:
            lines.append(
                f"- **[{c['title']}]({c.get('url', '')})**（{float(r['score']):.1f} 分，{r.get('affiliations_zh') or '未知'}）：{r['one_liner_zh']}"
            )
        lines.append("")

    warnings = packed.get("warnings") or []
    if warnings:
        lines.append("## 数据源告警")
        lines.append("")
        for w in warnings:
            lines.append(f"- `{w}`")
        lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def update_state(
    seen_path: Path,
    tracked_path: Path,
    packed: dict[str, Any],
    review: dict[str, Any],
    report_date: str,
    run_id: str,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    seen_rows = load_jsonl(seen_path) if seen_path.exists() else []
    seen_map = {r["paper_key"]: r for r in seen_rows if r.get("paper_key")}

    tracked_raw = load_json(tracked_path) if tracked_path.exists() else {}
    tracked_list = tracked_raw.get("papers", []) if isinstance(tracked_raw, dict) else (tracked_raw or [])
    tracked_map = {p["paper_key"]: p for p in tracked_list if p.get("paper_key")}

    cand_map = {c["paper_key"]: c for c in (packed.get("candidates") or [])}

    for r in review.get("reviews") or []:
        key = r["paper_key"]
        c = cand_map[key]
        prev = seen_map.get(key) or {}
        code_url = r.get("code_url") or ((c.get("code_urls") or [None])[0]) or prev.get("code_url")
        seen_entry = {
            "paper_key": key,
            "arxiv_id": c.get("arxiv_id") or prev.get("arxiv_id"),
            "arxiv_version": max(c.get("arxiv_version") or 0, prev.get("arxiv_version") or 0) or None,
            "doi": c.get("doi") or prev.get("doi"),
            "openalex_id": c.get("openalex_id") or prev.get("openalex_id"),
            "title": c.get("title") or prev.get("title"),
            "norm_title": c.get("norm_title") or prev.get("norm_title"),
            "venue": c.get("venue") or prev.get("venue"),
            "comment": c.get("comment") or prev.get("comment"),
            "code_url": code_url,
            "tier": r["tier"],
            "score": round(float(r["score"]), 2),
            "decision": r["decision"],
            "first_seen": prev.get("first_seen") or report_date,
            "last_seen": report_date,
            "last_run_id": run_id,
        }
        seen_map[key] = seen_entry

        if r["tier"] in ("S", "A"):
            prev_t = tracked_map.get(key) or {}
            tracked_map[key] = {
                "paper_key": key,
                "arxiv_id": seen_entry["arxiv_id"],
                "arxiv_version": seen_entry["arxiv_version"],
                "doi": seen_entry["doi"],
                "openalex_id": seen_entry["openalex_id"],
                "title": seen_entry["title"],
                "url": c.get("url") or prev_t.get("url"),
                "code_url": code_url,
                "venue": seen_entry["venue"],
                "comment": seen_entry["comment"],
                "published_date": c.get("published_date") or prev_t.get("published_date"),
                "tier": r["tier"],
                "score": seen_entry["score"],
                "category": r["category"],
                "affiliation_type": r["affiliation_type"],
                "affiliations_zh": r["affiliations_zh"],
                "one_liner_zh": r["one_liner_zh"],
                "metrics_zh": r["metrics_zh"],
                "tags": r.get("tags") or [],
                "first_seen": seen_entry["first_seen"],
                "last_updated": report_date,
            }

    sorted_seen = [seen_map[k] for k in sorted(seen_map.keys())]
    sorted_tracked = sorted(
        tracked_map.values(),
        key=lambda p: (p.get("published_date") or p.get("first_seen") or "", p["paper_key"]),
        reverse=True,
    )
    tracked_obj = {
        "version": "1.0",
        "updated_at": report_date,
        "last_run_id": run_id,
        "count": len(sorted_tracked),
        "papers": sorted_tracked,
    }
    return sorted_seen, tracked_obj


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate review, render report, and write state.")
    parser.add_argument("--config", required=True)
    parser.add_argument("--packed", required=True)
    parser.add_argument("--review", required=True)
    parser.add_argument("--seen", required=True, help="Existing (or target) _state/seen.jsonl")
    parser.add_argument("--tracked", required=True, help="Existing (or target) _state/tracked.json")
    parser.add_argument("--report-out", required=True, help="Output Markdown file path")
    parser.add_argument("--state-out-dir", help="Optional separate output dir for updated state (for dry-run)")
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--date", default=today_str())
    parser.add_argument("--overwrite", action="store_true", help="Allow overwriting report-out if it exists")
    args = parser.parse_args()

    cfg = load_config(args.config)
    packed = load_json(args.packed)
    review = load_json(args.review)

    errors = validate(cfg, packed, review)
    if errors:
        for e in errors:
            sys.stderr.write(f"VALIDATION ERROR: {e}\n")
        return 1

    report_path = Path(args.report_out)
    if report_path.exists() and not args.overwrite:
        sys.stderr.write(f"ERROR: report already exists: {report_path}\n")
        return 1

    md = render_markdown(cfg, packed, review, args.date, args.run_id)
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(md, encoding="utf-8")

    seen_in = Path(args.seen)
    tracked_in = Path(args.tracked)
    sorted_seen, tracked_obj = update_state(seen_in, tracked_in, packed, review, args.date, args.run_id)

    if args.state_out_dir:
        sdir = Path(args.state_out_dir)
        seen_out = sdir / "seen.jsonl"
        tracked_out = sdir / "tracked.json"
    else:
        seen_out = seen_in
        tracked_out = tracked_in

    write_jsonl(seen_out, sorted_seen)
    write_json(tracked_out, tracked_obj)
    print(f"Rendered report -> {report_path} | seen={len(sorted_seen)} | tracked={tracked_obj['count']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
