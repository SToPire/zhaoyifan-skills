# Report Format

The renderer outputs Simplified Chinese Markdown cleanly compatible with GitHub rendering and webhook delivery (`send-webhook`):

1. H1 title: `# 学术与工业界论文周报（<topic_name>） - YYYY-MM-DD`
2. Summary blockquote:
   - Time window, source counts (arXiv / OpenAlex venues / tracked authors / citations), recalled candidates, new vs updated items, selected S/A/B counts.
   - `weekly_synthesis_zh` trend paragraph.
3. Optional section `## 已追踪论文状态更新` (shown only when tracked papers have `v1->v2`, venue acceptance, or new code links).
4. `## 本周精选总览` — concise Markdown table listing all S & A items (Tier, Score, Title, Affiliations, Category, One-liner).
5. `## S 级重点推荐` — full structured cards (One-liner, Problem, Method, Key Metrics, Comparison vs Prior Work, Authors/Affiliations, Source/Links/Tags, and `paper-reading` prompt hint).
6. `## A 级值得关注` — compact structured cards.
7. `## B 级边缘参考` — one-line bullet list for archive completeness without noise.
8. `## 数据源告警` (only if any fetch warning occurred).
