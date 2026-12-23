# Artifact Schemas

## `review.json` (Agent-Written)

Write strict JSON without Markdown fences:

```json
{
  "run_id": "20261223-120000",
  "weekly_synthesis_zh": "2-4 sentences synthesizing the week's trends across selected papers (or stating no high-signal papers this week).",
  "reviews": [
    {
      "paper_key": "arxiv:2612.20824",
      "score": 9.5,
      "tier": "S",
      "decision": "select",
      "category": "沙箱存储与虚拟化",
      "affiliation_type": "产学研合作",
      "affiliations_zh": "美团 + 清华大学（舒继武 / 陆游游组）",
      "one_liner_zh": "不修改 Guest 内核与文件系统，在 KVM/Firecracker 的 EPT 边界联合虚拟化内存与分层 rootfs，突发分叉延迟降 15.4×。",
      "problem_zh": "...",
      "method_zh": "...",
      "metrics_zh": "突发分叉延迟降 15.4×；读密集密度提 3.1×，写密集密度提 >3.4×",
      "comparison_zh": "与 Picobox 重写 8.5 kLoC 内核路线不同，Shale 保持 Guest Linux 零修改，专注解决可写分层 rootfs 的 CoW 与复用。",
      "code_url": null,
      "tags": ["microVM", "Firecracker", "EPT", "DAX", "CoW"],
      "reason_zh": "直击可分叉微虚拟机分层存储痛点，真实 KVM/Firecracker 原型且工业界+顶会系统组联合完成。"
    }
  ]
}
```

### Required Field Rules

- Every `paper_key` from `candidates.json` must appear **exactly once** in `reviews`.
- `score`: number in `[0.0, 10.0]`.
- `tier`: one of `"S"`, `"A"`, `"B"`, `"DROP"`:
  - `"S"`: score >= `s_tier_min_score` (default 8.5)
  - `"A"`: `a_tier_min_score` <= score < `s_tier_min_score` (default 6.5–8.4)
  - `"B"`: `b_tier_min_score` <= score < `a_tier_min_score` (default 5.0–6.4)
  - `"DROP"`: score < `b_tier_min_score`
- `decision`: `"select"` for `S`/`A`, `"archive_only"` for `B`, `"drop"` for `DROP`.
- `affiliation_type`: one of `"学术界"`, `"工业界"`, `"产学研合作"`, `"未知"`.
- For `"DROP"` items, `problem_zh`, `method_zh`, `metrics_zh`, and `comparison_zh` may be empty strings `""`, while `one_liner_zh` and `reason_zh` must concisely explain why it was dropped.
- Never fabricate metrics, institutions, venues, or URLs not grounded in the candidate evidence (or verified PDF page 1 when inspected for S/A papers).

## `_state/seen.jsonl`

One JSON object per line, sorted by `paper_key` when persisted:

```json
{"paper_key":"arxiv:2612.20824","arxiv_id":"2612.20824","arxiv_version":1,"doi":"10.48550/arXiv.2612.20824","title":"Shale: ...","norm_title":"shale co virtualizing memory and layered storage for forkable microvm agent sandboxes","venue":null,"comment":"12 pages","code_url":null,"tier":"S","score":9.5,"decision":"select","first_seen":"2026-12-23","last_seen":"2026-12-23","last_run_id":"20261223-120000"}
```

## `_state/tracked.json`

Sorted list of S/A-tier papers kept for cross-week comparison and version/venue update detection.
