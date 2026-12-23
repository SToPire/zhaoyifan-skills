# Config & Archive Schema

## Archive Directory Layout

Inside the Git archive repository (under `subdir`, e.g., `paper-radar`):

```text
paper-radar/
├── 20261228-090000.md      # Rendered digest report (one per run)
├── _config/
│   ├── topics.json         # Retrieval queries, venues, tracked authors, seed works
│   └── rubric.md           # Domain-specific scoring and summary rubric
└── _state/
    ├── seen.jsonl          # Append/update JSONL of all evaluated papers (cross-run dedup)
    └── tracked.json        # Curated index of S/A-tier papers for lineage comparison & update watch
```

## `topics.json` Contract

String values may reference environment variables as `${VAR_NAME}`. Never store secrets in `topics.json`.

```json
{
  "version": "1.0",
  "topic_name": "Agent Sandbox & Systems Memory Radar",
  "window_days": 10,
  "arxiv": {
    "enabled": true,
    "sweep_categories": ["cs.OS", "cs.DC", "cs.AR"],
    "sweep_max_total": 600,
    "targeted_queries": [
      {
        "name": "ai_sandbox_systems",
        "query": "(cat:cs.AI OR cat:cs.SE OR cat:cs.CR) AND (ti:sandbox OR abs:sandbox OR ti:microvm OR abs:microvm) AND (abs:memory OR abs:snapshot OR abs:hypervisor OR abs:kernel OR abs:compression OR abs:cxl OR abs:fork)",
        "max_results": 60
      }
    ],
    "cross_rules": [
      {
        "name": "carrier_x_mechanism",
        "axis_a": ["\\bsandbox(es|ed|ing)?\\b", "\\bmicro[- ]?vms?\\b"],
        "axis_b": ["\\bmemory\\s+(compress|tier|manag|reclaim|pool)", "\\bcxl\\b"]
      }
    ],
    "direct_terms": ["\\bfirecracker\\b", "\\bpicovm\\b"],
    "exclude_patterns": ["\\bjailbreak\\b"]
  },
  "openalex": {
    "enabled": true,
    "mailto": "paper-radar@users.noreply.github.com",
    "api_key_env": "OPENALEX_API_KEY",
    "venues": [
      { "name": "ASPLOS", "source_id": "S7407086669" }
    ],
    "venue_window_days": 90,
    "tracked_authors": [
      { "name": "Remzi H. Arpaci-Dusseau", "author_id": "A5035064257", "group": "UW-Madison" }
    ],
    "seed_papers": [
      { "title": "Firecracker", "arxiv_id": null, "openalex_id": "W3016415176" }
    ],
    "enrich_affiliations": true
  },
  "filtering": {
    "s_tier_min_score": 8.5,
    "a_tier_min_score": 6.5,
    "b_tier_min_score": 5.0,
    "max_report_items": 20
  }
}
```

## Key Matching Semantics

- For `sweep_categories`, `fetch_papers.py` pulls recent submissions/updates from arXiv and applies local case-insensitive regex matching (`cross_rules` OR `direct_terms`), avoiding Lucene phrase-tokenization quirks.
- If a paper matches `exclude_patterns` AND does **not** match any `direct_terms` AND does **not** come from a tracked author/seed citation, it is dropped as noise before packing.
- OpenAlex venue papers pass through the same `cross_rules` / `direct_terms` matcher; tracked-author papers and seed-paper citations are recalled directly (subject to the window) so novel terminology is never missed.
