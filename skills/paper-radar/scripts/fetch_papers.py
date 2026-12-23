#!/usr/bin/env python3
"""Fetch candidate academic/industry papers from arXiv API and OpenAlex API."""

from __future__ import annotations

import argparse
import os
import sys
import time
import urllib.parse
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from _common import (
    clean_ws,
    extract_code_urls,
    http_get_json,
    http_get_text,
    load_config,
    load_json,
    make_paper_key,
    match_topic_rules,
    normalize_doi,
    normalize_title,
    now_utc,
    parse_arxiv_id,
    restore_openalex_abstract,
    write_json,
)

ATOM_NS = {
    "atom": "http://www.w3.org/2005/Atom",
    "arxiv": "http://arxiv.org/schemas/atom",
}


def parse_iso_dt(raw: str | None) -> datetime | None:
    if not raw:
        return None
    s = raw.strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except ValueError:
        try:
            dt = datetime.strptime(s[:10], "%Y-%m-%d").replace(tzinfo=timezone.utc)
            return dt
        except ValueError:
            return None


def parse_arxiv_feed(xml_text: str) -> list[dict[str, Any]]:
    root = ET.fromstring(xml_text)
    items: list[dict[str, Any]] = []
    for entry in root.findall("atom:entry", ATOM_NS):
        raw_id = clean_ws(entry.findtext("atom:id", default="", namespaces=ATOM_NS))
        arxiv_id, arxiv_ver = parse_arxiv_id(raw_id)
        if not arxiv_id:
            continue
        title = clean_ws(entry.findtext("atom:title", default="", namespaces=ATOM_NS))
        abstract = clean_ws(entry.findtext("atom:summary", default="", namespaces=ATOM_NS))
        published_raw = clean_ws(entry.findtext("atom:published", default="", namespaces=ATOM_NS))
        updated_raw = clean_ws(entry.findtext("atom:updated", default="", namespaces=ATOM_NS))
        comment = clean_ws(entry.findtext("arxiv:comment", default="", namespaces=ATOM_NS)) or None
        journal_ref = clean_ws(entry.findtext("arxiv:journal_ref", default="", namespaces=ATOM_NS)) or None
        doi_raw = clean_ws(entry.findtext("arxiv:doi", default="", namespaces=ATOM_NS)) or None
        authors = [
            clean_ws(a.findtext("atom:name", default="", namespaces=ATOM_NS))
            for a in entry.findall("atom:author", ATOM_NS)
        ]
        authors = [a for a in authors if a]
        cats = [c.attrib.get("term", "").strip() for c in entry.findall("atom:category", ATOM_NS)]
        cats = [c for c in cats if c]
        primary_el = entry.find("arxiv:primary_category", ATOM_NS)
        primary_cat = primary_el.attrib.get("term", "").strip() if primary_el is not None else (cats[0] if cats else "")

        doi = normalize_doi(doi_raw) or f"10.48550/arxiv.{arxiv_id}"
        code_urls = extract_code_urls(abstract, comment)
        items.append(
            {
                "paper_key": make_paper_key(arxiv_id=arxiv_id, doi=doi, title=title),
                "arxiv_id": arxiv_id,
                "arxiv_version": arxiv_ver or 1,
                "doi": doi,
                "openalex_id": None,
                "title": title,
                "norm_title": normalize_title(title),
                "abstract": abstract,
                "authors": authors,
                "institutions": [],
                "published_date": published_raw[:10] if published_raw else None,
                "updated_date": updated_raw[:10] if updated_raw else None,
                "published_ts": published_raw,
                "updated_ts": updated_raw,
                "categories": cats,
                "primary_category": primary_cat,
                "venue": journal_ref,
                "comment": comment,
                "url": f"https://arxiv.org/abs/{arxiv_id}v{arxiv_ver or 1}",
                "pdf_url": f"https://arxiv.org/pdf/{arxiv_id}v{arxiv_ver or 1}",
                "code_urls": code_urls,
                "sources": ["arxiv"],
                "recall_channels": [],
                "matched_rules": [],
                "matched_direct": [],
            }
        )
    return items


def arxiv_query(params: dict[str, Any]) -> list[dict[str, Any]]:
    qs = urllib.parse.urlencode(params)
    url = f"https://export.arxiv.org/api/query?{qs}"
    xml_text = http_get_text(url, timeout=30, retries=3, backoff=3.0)
    return parse_arxiv_feed(xml_text)


def sweep_arxiv_categories(
    cats: list[str],
    since_dt: datetime,
    now_dt: datetime,
    max_total: int,
    warnings: list[str],
) -> list[dict[str, Any]]:
    if not cats:
        return []
    cat_expr = " OR ".join(f"cat:{c}" for c in cats)
    start_str = since_dt.strftime("%Y%m%d0000")
    end_str = (now_dt + timedelta(days=1)).strftime("%Y%m%d2359")
    query = f"({cat_expr}) AND submittedDate:[{start_str} TO {end_str}]"
    collected: list[dict[str, Any]] = []
    page_size = min(250, max_total)
    start = 0
    while start < max_total:
        t0 = time.time()
        try:
            batch = arxiv_query(
                {
                    "search_query": query,
                    "sortBy": "submittedDate",
                    "sortOrder": "descending",
                    "start": start,
                    "max_results": min(page_size, max_total - start),
                }
            )
        except Exception as exc:
            warnings.append(f"arxiv_sweep@start={start}: {exc}")
            break
        sys.stderr.write(f"[paper-radar] arxiv sweep start={start} got={len(batch)} ({time.time() - t0:.1f}s)\n")
        sys.stderr.flush()
        if not batch:
            break
        collected.extend(batch)
        if len(batch) < page_size:
            break
        start += len(batch)
        time.sleep(3.2)
    return collected


def openalex_url(path: str, params: dict[str, str], oa_cfg: dict[str, Any]) -> str:
    q = dict(params)
    mailto = oa_cfg.get("mailto")
    if mailto:
        q["mailto"] = mailto
    key_env = oa_cfg.get("api_key_env", "OPENALEX_API_KEY")
    api_key = os.environ.get(key_env, "").strip()
    if api_key:
        q["api_key"] = api_key
    return f"https://api.openalex.org/{path}?{urllib.parse.urlencode(q)}"


def parse_openalex_work(work: dict[str, Any], channel: str) -> dict[str, Any] | None:
    title = clean_ws(work.get("display_name") or work.get("title") or "")
    if not title:
        return None
    oa_id = (work.get("id") or "").rstrip("/").split("/")[-1] or None
    doi = normalize_doi(work.get("doi"))
    ids = work.get("ids") or {}
    arxiv_id, arxiv_ver = parse_arxiv_id(doi or "")
    if not arxiv_id:
        for loc in [work.get("primary_location")] + (work.get("locations") or []):
            if not loc:
                continue
            aid, aver = parse_arxiv_id(loc.get("landing_page_url") or loc.get("pdf_url") or "")
            if aid:
                arxiv_id, arxiv_ver = aid, aver
                break

    abstract = clean_ws(restore_openalex_abstract(work.get("abstract_inverted_index")))
    authors: list[str] = []
    institutions: list[str] = []
    seen_inst: set[str] = set()
    for auth in work.get("authorships") or []:
        aname = clean_ws((auth.get("author") or {}).get("display_name"))
        if aname:
            authors.append(aname)
        for inst in auth.get("institutions") or []:
            iname = clean_ws(inst.get("display_name"))
            if iname and iname not in seen_inst:
                seen_inst.add(iname)
                institutions.append(iname)

    primary_loc = work.get("primary_location") or {}
    src = primary_loc.get("source") or {}
    venue = clean_ws(src.get("display_name")) or None
    if venue and venue.lower().startswith("arxiv"):
        venue = None

    landing_url = primary_loc.get("landing_page_url") or (f"https://doi.org/{doi}" if doi else None)
    if arxiv_id and not landing_url:
        landing_url = f"https://arxiv.org/abs/{arxiv_id}"
    pdf_url = primary_loc.get("pdf_url") or (f"https://arxiv.org/pdf/{arxiv_id}" if arxiv_id else None)
    pub_date = work.get("publication_date") or (f"{work.get('publication_year')}-01-01" if work.get("publication_year") else None)

    return {
        "paper_key": make_paper_key(arxiv_id=arxiv_id, doi=doi, openalex_id=oa_id, title=title),
        "arxiv_id": arxiv_id,
        "arxiv_version": arxiv_ver,
        "doi": doi,
        "openalex_id": oa_id,
        "title": title,
        "norm_title": normalize_title(title),
        "abstract": abstract,
        "authors": authors,
        "institutions": institutions,
        "published_date": pub_date,
        "updated_date": pub_date,
        "published_ts": pub_date,
        "updated_ts": pub_date,
        "categories": [],
        "primary_category": "",
        "venue": venue,
        "comment": None,
        "url": landing_url or (f"https://openalex.org/{oa_id}" if oa_id else ""),
        "pdf_url": pdf_url,
        "code_urls": extract_code_urls(abstract),
        "sources": ["openalex"],
        "recall_channels": [channel],
        "matched_rules": [],
        "matched_direct": [],
        "cited_by_count": work.get("cited_by_count", 0),
    }


def merge_paper(existing: dict[str, Any], incoming: dict[str, Any]) -> dict[str, Any]:
    out = dict(existing)
    if not out.get("arxiv_id") and incoming.get("arxiv_id"):
        out["arxiv_id"] = incoming["arxiv_id"]
    if (incoming.get("arxiv_version") or 0) > (out.get("arxiv_version") or 0):
        out["arxiv_version"] = incoming["arxiv_version"]
    if not out.get("openalex_id") and incoming.get("openalex_id"):
        out["openalex_id"] = incoming["openalex_id"]
    if not out.get("doi") and incoming.get("doi"):
        out["doi"] = incoming["doi"]
    if len(incoming.get("abstract") or "") > len(out.get("abstract") or ""):
        out["abstract"] = incoming["abstract"]
    if not out.get("authors") and incoming.get("authors"):
        out["authors"] = incoming["authors"]
    for inst in incoming.get("institutions") or []:
        if inst not in out["institutions"]:
            out["institutions"].append(inst)
    if not out.get("venue") and incoming.get("venue"):
        out["venue"] = incoming["venue"]
    if not out.get("comment") and incoming.get("comment"):
        out["comment"] = incoming["comment"]
    if not out.get("pdf_url") and incoming.get("pdf_url"):
        out["pdf_url"] = incoming["pdf_url"]
    if not out.get("primary_category") and incoming.get("primary_category"):
        out["primary_category"] = incoming["primary_category"]
    for field in ("categories", "code_urls", "sources", "recall_channels", "matched_rules", "matched_direct"):
        cur = list(out.get(field) or [])
        for v in incoming.get(field) or []:
            if v not in cur:
                cur.append(v)
        out[field] = cur
    if incoming.get("updated_date") and (not out.get("updated_date") or incoming["updated_date"] > out["updated_date"]):
        out["updated_date"] = incoming["updated_date"]
    return out


def upsert_record(
    by_key: dict[str, dict[str, Any]],
    by_title: dict[str, str],
    rec: dict[str, Any],
) -> None:
    key = rec["paper_key"]
    nt = rec.get("norm_title") or ""
    if key in by_key:
        by_key[key] = merge_paper(by_key[key], rec)
        if nt:
            by_title[nt] = key
        return
    if nt and nt in by_title:
        old_key = by_title[nt]
        merged = merge_paper(by_key[old_key], rec)
        # Prefer arxiv:* over openalex:* or doi:* as canonical key when merging
        canonical = key if key.startswith("arxiv:") and not old_key.startswith("arxiv:") else old_key
        merged["paper_key"] = canonical
        if canonical != old_key:
            del by_key[old_key]
        by_key[canonical] = merged
        by_title[nt] = canonical
        return
    by_key[key] = rec
    if nt:
        by_title[nt] = key


def enrich_via_openalex(
    records: list[dict[str, Any]],
    oa_cfg: dict[str, Any],
    warnings: list[str],
) -> int:
    """Batch-enrich affiliations/venue/openalex_id for arXiv papers using OpenAlex DOI filter."""
    targets = [r for r in records if not r.get("institutions") and r.get("doi")]
    if not targets:
        return 0
    enriched = 0
    chunk_size = 25
    for i in range(0, len(targets), chunk_size):
        chunk = targets[i : i + chunk_size]
        doi_map = {r["doi"].lower(): r for r in chunk if r.get("doi")}
        filt = "doi:" + "|".join(f"https://doi.org/{d}" for d in doi_map.keys())
        url = openalex_url(
            "works",
            {
                "filter": filt,
                "per-page": str(len(chunk)),
                "select": "id,doi,display_name,authorships,primary_location,cited_by_count",
            },
            oa_cfg,
        )
        try:
            data = http_get_json(url, timeout=25)
        except Exception as exc:
            warnings.append(f"openalex_enrich_batch_{i}: {exc}")
            continue
        for w in data.get("results") or []:
            ndoi = normalize_doi(w.get("doi"))
            if not ndoi or ndoi not in doi_map:
                continue
            target = doi_map[ndoi]
            oa_id = (w.get("id") or "").rstrip("/").split("/")[-1]
            if oa_id and not target.get("openalex_id"):
                target["openalex_id"] = oa_id
            for auth in w.get("authorships") or []:
                for inst in auth.get("institutions") or []:
                    iname = clean_ws(inst.get("display_name"))
                    if iname and iname not in target["institutions"]:
                        target["institutions"].append(iname)
            loc = w.get("primary_location") or {}
            vname = clean_ws((loc.get("source") or {}).get("display_name"))
            if vname and not vname.lower().startswith("arxiv") and not target.get("venue"):
                target["venue"] = vname
            if target["institutions"]:
                enriched += 1
        time.sleep(0.3)
    return enriched


def main() -> int:
    parser = argparse.ArgumentParser(description="Fetch papers from arXiv and OpenAlex.")
    parser.add_argument("--config", required=True, help="Path to topics.json")
    parser.add_argument("--tracked", help="Optional path to _state/tracked.json for update checks")
    parser.add_argument("--days", type=int, help="Override lookback window in days")
    parser.add_argument("--max-sweep", type=int, help="Override max total arXiv papers to sweep")
    parser.add_argument("--out", required=True, help="Output JSON path for fetched candidates")
    args = parser.parse_args()

    cfg = load_config(args.config)
    window_days = args.days or int(cfg.get("window_days", 10))
    now = now_utc()
    since_dt = now - timedelta(days=window_days)
    since_str = since_dt.strftime("%Y-%m-%d")

    arxiv_cfg = cfg.get("arxiv") or {}
    oa_cfg = cfg.get("openalex") or {}
    cross_rules = arxiv_cfg.get("cross_rules") or []
    direct_terms = arxiv_cfg.get("direct_terms") or []
    exclude_patterns = arxiv_cfg.get("exclude_patterns") or []

    warnings: list[str] = []
    stats: dict[str, Any] = {
        "window_days": window_days,
        "since_date": since_str,
        "arxiv_scanned": 0,
        "arxiv_recalled": 0,
        "arxiv_excluded_noise": 0,
        "arxiv_tracked_checked": 0,
        "openalex_venue_scanned": 0,
        "openalex_venue_recalled": 0,
        "openalex_author_recalled": 0,
        "openalex_citation_recalled": 0,
        "openalex_enriched": 0,
    }

    by_key: dict[str, dict[str, Any]] = {}
    by_title: dict[str, str] = {}
    excluded_samples: list[dict[str, Any]] = []

    # 1. arXiv combined category sweep + local 2D regex matcher
    if arxiv_cfg.get("enabled", True):
        seen_raw_arxiv: dict[str, dict[str, Any]] = {}
        sweep_cats = arxiv_cfg.get("sweep_categories") or []
        max_total = args.max_sweep or int(arxiv_cfg.get("sweep_max_total", 600))
        swept = sweep_arxiv_categories(sweep_cats, since_dt, now, max_total, warnings)
        for item in swept:
            aid = item["arxiv_id"]
            if aid not in seen_raw_arxiv:
                seen_raw_arxiv[aid] = item
            else:
                seen_raw_arxiv[aid] = merge_paper(seen_raw_arxiv[aid], item)
        if swept:
            time.sleep(3.2)

        # 2. Targeted cross-category arXiv queries (e.g., cs.AI / cs.SE / cs.CR)
        start_str = since_dt.strftime("%Y%m%d0000")
        end_str = (now + timedelta(days=1)).strftime("%Y%m%d2359")
        for tq in arxiv_cfg.get("targeted_queries") or []:
            tname = tq.get("name", "targeted")
            qstr = tq.get("query", "")
            if not qstr:
                continue
            full_q = f"({qstr}) AND submittedDate:[{start_str} TO {end_str}]"
            t0 = time.time()
            try:
                batch = arxiv_query(
                    {
                        "search_query": full_q,
                        "sortBy": "submittedDate",
                        "sortOrder": "descending",
                        "start": 0,
                        "max_results": int(tq.get("max_results", 80)),
                    }
                )
            except Exception as exc:
                warnings.append(f"arxiv_targeted:{tname}: {exc}")
                continue
            sys.stderr.write(f"[paper-radar] arxiv targeted:{tname} got={len(batch)} ({time.time() - t0:.1f}s)\n")
            sys.stderr.flush()
            for item in batch:
                aid = item["arxiv_id"]
                item["recall_channels"].append(f"arxiv_targeted:{tname}")
                if aid not in seen_raw_arxiv:
                    seen_raw_arxiv[aid] = item
                else:
                    seen_raw_arxiv[aid] = merge_paper(seen_raw_arxiv[aid], item)
            time.sleep(3.2)

        stats["arxiv_scanned"] = len(seen_raw_arxiv)
        for item in seen_raw_arxiv.values():
            m = match_topic_rules(item["title"], item["abstract"], cross_rules, direct_terms, exclude_patterns)
            if m["recalled"]:
                item["matched_rules"] = m["matched_rules"]
                item["matched_direct"] = m["matched_direct"]
                if not item["recall_channels"]:
                    item["recall_channels"].append(f"arxiv_sweep:{item.get('primary_category') or 'unknown'}")
                upsert_record(by_key, by_title, item)
                stats["arxiv_recalled"] += 1
            elif m["excluded"] and (m["matched_rules"] or m["matched_direct"]):
                stats["arxiv_excluded_noise"] += 1
                if len(excluded_samples) < 25:
                    excluded_samples.append(
                        {
                            "arxiv_id": item["arxiv_id"],
                            "title": item["title"],
                            "matched_excludes": m["matched_excludes"],
                        }
                    )

        # 3. Check previously tracked arXiv papers for v1->v2 / acceptance comments
        if args.tracked and Path(args.tracked).exists():
            tracked_data = load_json(args.tracked)
            tracked_list = tracked_data.get("papers", []) if isinstance(tracked_data, dict) else tracked_data
            tracked_aids = [p["arxiv_id"] for p in tracked_list if p.get("arxiv_id")]
            for i in range(0, len(tracked_aids), 40):
                chunk = tracked_aids[i : i + 40]
                try:
                    batch = arxiv_query({"id_list": ",".join(chunk), "max_results": len(chunk)})
                    stats["arxiv_tracked_checked"] += len(batch)
                    for item in batch:
                        item["recall_channels"].append("tracked_watch")
                        upsert_record(by_key, by_title, item)
                except Exception as exc:
                    warnings.append(f"arxiv_tracked_watch_{i}: {exc}")
                time.sleep(1.0)

    # 4. OpenAlex top CS venues, tracked authors, seed citations
    if oa_cfg.get("enabled", True):
        # 4a. Top CS venues (paginated so multi-conference bursts are never truncated)
        venues = oa_cfg.get("venues") or []
        venue_days = int(oa_cfg.get("venue_window_days", max(window_days, 90)))
        venue_max_pages = int(oa_cfg.get("venue_max_pages", 5))
        venue_since = (now - timedelta(days=venue_days)).strftime("%Y-%m-%d")
        source_ids = [v["source_id"] for v in venues if v.get("source_id")]
        if source_ids:
            filt = f"primary_location.source.id:{'|'.join(source_ids)},from_publication_date:{venue_since}"
            for page in range(1, venue_max_pages + 1):
                url = openalex_url(
                    "works",
                    {
                        "filter": filt,
                        "per-page": "100",
                        "page": str(page),
                        "sort": "publication_date:desc",
                        "select": "id,doi,display_name,abstract_inverted_index,authorships,primary_location,locations,publication_date,publication_year,cited_by_count",
                    },
                    oa_cfg,
                )
                try:
                    data = http_get_json(url, timeout=30)
                except Exception as exc:
                    warnings.append(f"openalex_venues_p{page}: {exc}")
                    break
                results = data.get("results") or []
                stats["openalex_venue_scanned"] += len(results)
                for w in results:
                    rec = parse_openalex_work(w, "openalex_venue")
                    if not rec:
                        continue
                    m = match_topic_rules(rec["title"], rec["abstract"], cross_rules, direct_terms, exclude_patterns)
                    if m["recalled"]:
                        rec["matched_rules"] = m["matched_rules"]
                        rec["matched_direct"] = m["matched_direct"]
                        upsert_record(by_key, by_title, rec)
                        stats["openalex_venue_recalled"] += 1
                if len(results) < 100:
                    break
                time.sleep(0.3)

        # 4b. Tracked authors / core labs
        authors = oa_cfg.get("tracked_authors") or []
        author_ids = [a["author_id"] for a in authors if a.get("author_id")]
        author_window_days = int(oa_cfg.get("author_window_days", max(window_days, 30)))
        author_since = (now - timedelta(days=author_window_days)).strftime("%Y-%m-%d")
        if author_ids:
            filt = f"authorships.author.id:{'|'.join(author_ids)},from_publication_date:{author_since}"
            url = openalex_url(
                "works",
                {
                    "filter": filt,
                    "per-page": "50",
                    "sort": "publication_date:desc",
                    "select": "id,doi,display_name,abstract_inverted_index,authorships,primary_location,locations,publication_date,publication_year,cited_by_count",
                },
                oa_cfg,
            )
            try:
                data = http_get_json(url, timeout=30)
                for w in data.get("results") or []:
                    rec = parse_openalex_work(w, "openalex_tracked_author")
                    if not rec:
                        continue
                    upsert_record(by_key, by_title, rec)
                    stats["openalex_author_recalled"] += 1
            except Exception as exc:
                warnings.append(f"openalex_authors: {exc}")

        # 4c. Seed paper citation watch
        seeds = oa_cfg.get("seed_papers") or []
        seed_oids = [s["openalex_id"] for s in seeds if s.get("openalex_id")]
        cite_window_days = int(oa_cfg.get("citation_window_days", max(window_days, 30)))
        cite_since = (now - timedelta(days=cite_window_days)).strftime("%Y-%m-%d")
        if seed_oids:
            filt = f"cites:{'|'.join(seed_oids)},from_publication_date:{cite_since}"
            url = openalex_url(
                "works",
                {
                    "filter": filt,
                    "per-page": "50",
                    "sort": "publication_date:desc",
                    "select": "id,doi,display_name,abstract_inverted_index,authorships,primary_location,locations,publication_date,publication_year,cited_by_count",
                },
                oa_cfg,
            )
            try:
                data = http_get_json(url, timeout=30)
                for w in data.get("results") or []:
                    rec = parse_openalex_work(w, "openalex_seed_citation")
                    if not rec:
                        continue
                    # Filter low-signal repositories (e.g. Zenodo) unless matching topic rules
                    doi_l = (rec.get("doi") or "").lower()
                    m = match_topic_rules(rec["title"], rec["abstract"], cross_rules, direct_terms, exclude_patterns)
                    if m["excluded"]:
                        continue
                    if "zenodo" in doi_l and not m["recalled"]:
                        continue
                    if m["matched_rules"]:
                        rec["matched_rules"] = m["matched_rules"]
                    if m["matched_direct"]:
                        rec["matched_direct"] = m["matched_direct"]
                    upsert_record(by_key, by_title, rec)
                    stats["openalex_citation_recalled"] += 1
            except Exception as exc:
                warnings.append(f"openalex_citations: {exc}")

        # 4d. Affiliation enrichment for arXiv records
        if oa_cfg.get("enrich_affiliations", True):
            stats["openalex_enriched"] = enrich_via_openalex(list(by_key.values()), oa_cfg, warnings)

    records = sorted(
        by_key.values(),
        key=lambda r: (r.get("updated_date") or r.get("published_date") or "", r["paper_key"]),
        reverse=True,
    )
    payload = {
        "fetched_at": now.isoformat(),
        "topic_name": cfg.get("topic_name", "Paper Radar"),
        "stats": stats,
        "warnings": warnings,
        "excluded_samples": excluded_samples,
        "papers": records,
    }
    write_json(args.out, payload)
    print(
        f"Fetched {len(records)} unique recalled papers "
        f"(arxiv scanned={stats['arxiv_scanned']}, recalled={stats['arxiv_recalled']}, "
        f"venue recalled={stats['openalex_venue_recalled']}, "
        f"author recalled={stats['openalex_author_recalled']}, "
        f"citation recalled={stats['openalex_citation_recalled']}, "
        f"warnings={len(warnings)}) -> {args.out}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
