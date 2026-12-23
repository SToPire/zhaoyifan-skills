# Default Scoring Rubric

Use `<archive>/_config/rubric.md` when present; otherwise apply this rubric.

Score each candidate paper from `0.0` to `10.0` for a systems researcher/engineer working on **AI agent sandboxes, serverless/microVM virtualization, memory management (compression, tiering, CXL pooling), and snapshot/fork storage**.

## Tiers

| Score | Tier | Action | Meaning |
| --- | --- | --- | --- |
| 8.5–10.0 | **S** | Headline + Recommend Deep Read | Direct hit on core domain with strong systems depth, real prototype/hardware evaluation, or major industry/top-lab contribution. |
| 6.5–8.4 | **A** | Full Card in Digest | Solid, relevant systems/architecture paper with clear mechanism and evaluation; worthwhile weekly reading. |
| 5.0–6.4 | **B** | Brief Reference Line Only | Adjacent systems work, incremental optimization, or early workshop/position paper worth indexing without cluttering main cards. |
| 0.0–4.9 | **DROP** | Exclude from Report (Record in `seen.jsonl`) | Off-topic or false positive triggered by overlapping keywords. |

## Positive Signals
- Concrete OS/hypervisor/VMM/kernel/memory-subsystem/CXL/storage mechanism and prototype.
- Quantitative evaluation on real hardware, microVMs, or production-scale sandbox/serverless traces.
- Direct relevance to fast startup, CoW forking/branching, deterministic replay, cross-sandbox memory compression, memory tiering/CXL pooling, or layered rootfs virtualization.
- Notable systems labs or industry infra teams (e.g., Meta, AWS, Microsoft, Google, ByteDance, Alibaba, Meituan, SK hynix, leading OS/arch groups).
- State transitions on previously tracked papers (newly accepted at OSDI/SOSP/ASPLOS/EuroSys/NSDI/ISCA/MICRO/HPCA/ATC, or newly open-sourced).

## Negative Signals (Drop / Heavy Penalty)
- Pure LLM inference KV-cache offloading/compression without sandbox/OS/VM focus (unless explicitly about general OS/CXL memory tiering usable for sandboxes).
- Pure AI safety/prompt-injection/guardrail "sandbox" benchmarks with no OS/virtualization mechanism.
- Pure agent prompt/workflow orchestration, multi-agent planning, or coding benchmark papers that merely run inside Docker.
- Thin surveys or position notes without system design or empirical evaluation.
