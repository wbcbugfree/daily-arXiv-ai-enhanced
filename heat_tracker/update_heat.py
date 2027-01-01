"""Refresh rolling heat and topics from the data branch without calling an LLM."""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

from .extract_links import (
    LINK_EXTRACTOR_VERSION,
    parse_github_url,
    extract_links_batch,
)
from .fetchers import (
    fetch_github_repos,
    fetch_hf_assets_batch,
    fetch_hf_daily_papers,
    fetch_hf_papers_batch,
)
from .scoring import assign_category_percentiles, compute_heat_score

DATE_FILE_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})(?:_AI_enhanced_([A-Za-z]+))?\.jsonl$")


def discover_window_data_files(
    data_dir: Path,
    today: dt.date,
    window_days: int,
    preferred_lang: str = "Chinese",
) -> List[Tuple[str, Path]]:
    """Find best JSONL file for each available date within [today - window_days + 1, today]."""
    if not data_dir.exists():
        return []

    cutoff = today - dt.timedelta(days=max(1, window_days) - 1)
    by_date: Dict[str, List[Tuple[int, Path]]] = {}

    for entry in data_dir.iterdir():
        if not entry.is_file():
            continue
        m = DATE_FILE_RE.match(entry.name)
        if not m:
            continue
        date_str, lang = m.group(1), m.group(2)
        try:
            d = dt.date.fromisoformat(date_str)
        except ValueError:
            continue
        if d < cutoff or d > today:
            continue
        # Priority: preferred AI language > other AI language > raw jsonl
        if lang == preferred_lang:
            prio = 3
        elif lang:
            prio = 2
        else:
            prio = 1
        by_date.setdefault(date_str, []).append((prio, entry))

    chosen: List[Tuple[str, Path]] = []
    for date_str in sorted(by_date.keys()):
        best_path = max(by_date[date_str], key=lambda x: x[0])[1]
        chosen.append((date_str, best_path))
    return chosen


def load_jsonl_papers(path: Path, date_str: str) -> List[Dict[str, Any]]:
    papers: List[Dict[str, Any]] = []
    seen: Set[str] = set()
    with path.open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            obj = json.loads(line)
            pid = obj.get("id")
            if not pid:
                raise ValueError(f"{path}: missing arXiv identifier")
            if pid in seen:
                continue
            seen.add(pid)
            obj["_date"] = date_str
            papers.append(obj)
    return papers


def save_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, separators=(",", ":"))


def has_trackable_links(links: Dict[str, Any]) -> bool:
    return bool(
        links.get("code_repos")
        or links.get("page_repos")
        or links.get("hf_assets")
        or links.get("project_pages")
    )


def merge_links(previous: Dict[str, Any], fresh: Dict[str, Any]) -> Dict[str, Any]:
    """Prefer current metadata while retaining links missed on a partial rescan."""
    merged = {}
    keys = {
        "code_repos": lambda r: r["full_name"].lower(),
        "page_repos": lambda r: r["full_name"].lower(),
        "gh_orgs": lambda r: r["owner"].lower(),
        "hf_assets": lambda r: (r["type"], r["id"].lower()),
        "project_pages": lambda url: url.rstrip("/"),
        "venue_hints": str.lower,
    }
    for field, key in keys.items():
        unique = {}
        for item in (fresh.get(field) or []) + (previous.get(field) or []):
            unique.setdefault(key(item), item)
        merged[field] = list(unique.values())
    code = {r["full_name"].lower() for r in merged["code_repos"]}
    merged["page_repos"] = [r for r in merged["page_repos"] if r["full_name"].lower() not in code]
    has_asset = any(a["type"] in ("model", "dataset", "space", "collection") for a in merged["hf_assets"])
    merged["needs_pp_rescan"] = bool(merged["project_pages"] and not code and not has_asset)
    return merged


def update_history(
    history: List[Dict[str, Any]],
    snap_date: str,
    heat: Dict[str, Any],
    max_points: int = 16,
) -> List[Dict[str, Any]]:
    """Append or update today's snapshot in-place (one point per date)."""
    hf_total = int(heat.get("hf_upvotes", 0)) + int(heat.get("hf_asset_likes", 0))
    point = {
        "d": snap_date,
        "score": float(heat.get("score", 0.0)),
        "stars": int(heat.get("stars", 0)),
        "hf": hf_total,
        "d_score": float(heat.get("delta_score", 0.0)),
        "d_stars": int(heat.get("delta_stars", 0)),
        "d_hf": int(heat.get("delta_hf", 0)),
    }
    cleaned = [h for h in history if h.get("d") != snap_date]
    cleaned.append(point)
    cleaned.sort(key=lambda x: x["d"])
    return cleaned[-max_points:]



CATALOG = json.loads(Path(__file__).with_name("topics.json").read_text(encoding="utf-8"))["topics"]
PATTERNS = {
    topic["id"]: (re.compile(topic["title_pattern"], re.I), re.compile(topic["body_pattern"], re.I))
    for topic in CATALOG
}


def classify(paper):
    """Use known topic IDs when supplied, then title matches, then abstract matches."""
    ai = paper.get("AI") or {}
    supplied = ai.get("topics")
    if isinstance(supplied, list):
        valid = [t for t in supplied if isinstance(t, str) and t in PATTERNS]
        if valid:
            return list(dict.fromkeys(valid))[:3]
    title = paper.get("title") or ""
    body = (paper.get("summary") or "") + " " + (ai.get("tldr") or "")
    titles, mentions = {}, []
    for key, (title_re, body_re) in PATTERNS.items():
        hits = len(title_re.findall(title))
        in_body = bool(body_re.search(body))
        if hits:
            titles[key] = 2 * min(hits, 2) + in_body
        elif in_body:
            mentions.append(key)
    return sorted(titles, key=titles.get, reverse=True)[:3] if titles else mentions[:2]


def run_update(
    *,
    data_dir: Path,
    heat_dir: Path,
    window_days: int = 14,
    today_str: Optional[str] = None,
    preferred_lang: str = "Chinese",
    max_unauth_gh_rest: int = 50,
    skip_hf_individual: bool = False,
) -> Dict[str, Any]:
    if not 1 <= window_days <= 30:
        raise ValueError("window_days must be between 1 and 30")
    t0 = time.time()
    today = dt.date.fromisoformat(today_str) if today_str else dt.datetime.now(dt.timezone.utc).date()
    today_iso = today.isoformat()
    cutoff_iso = (today - dt.timedelta(days=max(1, window_days) - 1)).isoformat()

    print(f"[heat] Starting rolling update: today={today_iso}, window={window_days}d (cutoff={cutoff_iso})")

    # Load local arXiv papers within the 14-day window
    date_files = discover_window_data_files(data_dir, today, window_days, preferred_lang)
    if not date_files:
        print(f"[heat] No JSONL data files found in {data_dir} within {window_days} days.", file=sys.stderr)
        raise ValueError("No current data, keeping the previous heat snapshot")

    window_dates = [d for d, _ in date_files]
    papers_by_id: Dict[str, Dict[str, Any]] = {}
    for date_str, fpath in reversed(date_files):
        for p in load_jsonl_papers(fpath, date_str):
            papers_by_id.setdefault(p["id"], p)
    print(f"[heat] Loaded {len(papers_by_id)} unique papers across {len(date_files)} date files ({window_dates[0]}..{window_dates[-1]}).")


    if not papers_by_id:
        raise ValueError("No papers to index")
    # A broken registry must not silently erase the last good history.
    registry_path = heat_dir / "registry.json"
    old = json.loads(registry_path.read_text(encoding="utf-8")) if registry_path.exists() else {}
    entries = {pid: rec for pid, rec in old.get("entries", {}).items() if pid in papers_by_id}
    scanned = set(old.get("scanned_ids", [])) if old.get("extractor_version") == LINK_EXTRACTOR_VERSION else set()
    dates = [(today - dt.timedelta(days=n)).isoformat() for n in range(window_days)]
    hf_daily = fetch_hf_daily_papers(dates)
    candidates = []
    for pid, paper in papers_by_id.items():
        rec = entries.get(pid, {})
        links = rec.get("links", {})
        pending = links.get("needs_pp_rescan") and rec.get("last_pp_rescan") != today_iso
        hf = hf_daily.get(pid, {})
        extra = [url for url in (hf.get("github_repo"), hf.get("project_page")) if url]
        if pid not in scanned or pending or (extra and rec.get("hf_urls") != extra):
            # HF can reveal a repository for a paper with no links in the abstract.
            urls = extra or rec.get("hf_urls", [])
            candidates.append({**paper, "comment": " ".join([paper.get("comment") or "", *urls])})
            if extra:
                entries.setdefault(pid, {})["hf_urls"] = extra

    extracted = extract_links_batch(candidates, max_workers=8)
    for pid, links in extracted.items():
        if has_trackable_links(links) or pid in entries or pid in hf_daily:
            rec = entries.setdefault(pid, {})
            rec.update(links=merge_links(rec.get("links", {}), links), last_pp_rescan=today_iso)
    for pid, hf in hf_daily.items():
        if pid in papers_by_id:
            entries.setdefault(pid, {"links": {}})["last_hf_paper"] = hf
    for pid, rec in entries.items():
        rec["date"] = papers_by_id[pid]["_date"]

    # Determine which entries need live refresh (cold-paper throttling after Day 7)
    active_refresh_ids: Set[str] = set()
    for pid, rec in entries.items():
        age = (today - dt.date.fromisoformat(rec["date"])).days
        prev_hist = rec.get("history") or []
        prev_score = float(prev_hist[-1].get("score", 0.0)) if prev_hist else 0.0
        last_ref = rec.get("last_refreshed") or ""
        days_since_ref = (today - dt.date.fromisoformat(last_ref)).days if last_ref else 99

        if age <= 7 or prev_score >= 12.0 or pid in hf_daily or days_since_ref >= 3:
            active_refresh_ids.add(pid)

    print(f"[heat] Total tracked in window: {len(entries)} | Active refresh this run: {len(active_refresh_ids)}")

    # Fetch HF Hub asset metrics FIRST (high signal, ~100-180 unique assets, avoids 429)
    t_hf_as = time.time()
    all_assets: List[Dict[str, str]] = []
    for pid in active_refresh_ids:
        all_assets.extend((entries[pid].get("links") or {}).get("hf_assets") or [])
    hf_assets_metrics_map = fetch_hf_assets_batch(all_assets, max_workers=5)
    print(f"[heat] HF assets fetched ({len(hf_assets_metrics_map)} unique) in {time.time() - t_hf_as:.2f}s.")

    # Fetch individual HF paper pages ONLY for fresh papers (age <= 3d) not yet on Daily Papers
    t_hf_ind = time.time()
    hf_individual_ids = [
        pid
        for pid in active_refresh_ids
        if pid not in hf_daily and (today - dt.date.fromisoformat(entries[pid]["date"])).days <= 3
    ]
    hf_individual: Dict[str, Dict[str, Any]] = {}
    if hf_individual_ids and not skip_hf_individual:
        hf_individual = fetch_hf_papers_batch(hf_individual_ids, max_workers=6)
        for pid, detail in hf_individual.items():
            rec = entries[pid]
            rec["last_hf_paper"] = detail
            gh = parse_github_url(detail.get("github_repo") or "")
            if gh and gh["type"] == "code_repo":
                repos = rec["links"].setdefault("code_repos", [])
                if not any(r["full_name"].lower() == gh["full_name"].lower() for r in repos):
                    repos.append(gh)

    # Fetch GitHub repo metrics (GraphQL batch with token, or prioritized REST locally)
    t_gh = time.time()
    # Prioritize repos of HF-daily / high-signal / newest papers first (helps if unauth REST cap applies)
    prioritized_ids = sorted(
        active_refresh_ids,
        key=lambda pid: (
            1 if pid in hf_daily else 0,
            int((entries[pid].get("last_hf_paper") or {}).get("upvotes") or 0),
            entries[pid].get("date", ""), pid,
        ),
        reverse=True,
    )
    repos_to_fetch: List[str] = []
    for pid in prioritized_ids:
        links = entries[pid].get("links") or {}
        for r in links.get("code_repos") or []:
            repos_to_fetch.append(r["full_name"])
        for r in links.get("page_repos") or []:
            repos_to_fetch.append(r["full_name"])

    gh_metrics_map, gh_mode = fetch_github_repos(repos_to_fetch, max_unauth_rest=max_unauth_gh_rest)
    successful = sum(m.get("status") == 200 for m in gh_metrics_map.values())
    print(
        f"[heat] GitHub metrics ({successful}/{len(set(r.lower() for r in repos_to_fetch))} repos, mode={gh_mode}) "
        f"fetched in {time.time() - t_gh:.2f}s."
    )

    # Compute scores, update daily snapshot history, and assemble outputs
    tracked_items: List[Dict[str, Any]] = []

    for pid in sorted(entries):
        rec = entries[pid]
        paper = papers_by_id[pid]
        links = rec.get("links") or {}
        age_days = max(0, (today - dt.date.fromisoformat(rec["date"])).days)

        # Update cached metrics if refreshed this run
        if pid in active_refresh_ids:
            rec["last_refreshed"] = today_iso
            cached_gh = rec.get("last_gh_metrics") or {}
            for r in links.get("code_repos") or []:
                k = r["full_name"].lower()
                if k in gh_metrics_map and gh_metrics_map[k].get("status") == 200:
                    cached_gh[k] = {**gh_metrics_map[k], "is_page_repo": False}
            for r in links.get("page_repos") or []:
                k = r["full_name"].lower()
                if k in gh_metrics_map and gh_metrics_map[k].get("status") == 200:
                    cached_gh[k] = {**gh_metrics_map[k], "is_page_repo": True}
            rec["last_gh_metrics"] = cached_gh

            cached_hf_assets = rec.get("last_hf_assets") or {}
            for a in links.get("hf_assets") or []:
                k = f"{a['type']}:{a['id'].lower()}"
                if k in hf_assets_metrics_map and hf_assets_metrics_map[k].get("status") == 200:
                    cached_hf_assets[k] = hf_assets_metrics_map[k]
            rec["last_hf_assets"] = cached_hf_assets

        valid_gh_keys = {
            r["full_name"].lower()
            for r in (links.get("code_repos") or []) + (links.get("page_repos") or [])
        }
        valid_hf_keys = {f"{a['type']}:{a['id'].lower()}" for a in (links.get("hf_assets") or [])}
        gh_list = [v for k, v in (rec.get("last_gh_metrics") or {}).items() if k in valid_gh_keys]
        hf_paper = hf_daily.get(pid) or rec.get("last_hf_paper")
        hf_asset_list = [v for k, v in (rec.get("last_hf_assets") or {}).items() if k in valid_hf_keys]

        # Exclude today's previous run when computing day-over-day delta
        prev_history = [h for h in (rec.get("history") or []) if h.get("d") < today_iso]
        heat = compute_heat_score(
            gh_metrics=gh_list,
            hf_paper=hf_paper,
            hf_assets_metrics=hf_asset_list,
            links=links,
            history=prev_history,
            age_days=age_days,
        )
        if gh_list or hf_paper or hf_asset_list:
            rec["history"] = update_history(prev_history, today_iso, heat, max_points=window_days + 2)
        else:
            rec["history"] = []

        compact_links = {
            "code_repos": [r["url"] for r in (links.get("code_repos") or [])],
            "page_repos": [r["url"] for r in (links.get("page_repos") or [])],
            "hf_paper": f"https://huggingface.co/papers/{pid}" if hf_paper else "",
            "hf_assets": [
                {"type": a["type"], "id": a["id"], "url": a["url"]}
                for a in (links.get("hf_assets") or [])
                if a.get("type") in ("model", "dataset", "space", "collection")
            ],
            "project_pages": links.get("project_pages") or [],
            "venue_hints": links.get("venue_hints") or [],
        }

        tracked_items.append(
            {
                "id": pid,
                "date": rec["date"],
                "categories": paper.get("categories", []),
                "links": compact_links,
                "heat": heat,
                "history": rec["history"],
            }
        )

    assign_category_percentiles(tracked_items)

    # Index every paper for topic tracking, even if it has no public signals.
    index = {pid: {"topics": classify(p)} for pid, p in papers_by_id.items()}
    daily = {date: {"all": 0} for date in window_dates}
    for pid, record in index.items():
        counts = daily[papers_by_id[pid]["_date"]]
        counts["all"] += 1
        for key in record["topics"]:
            counts[key] = counts.get(key, 0) + 1
    for item in tracked_items:
        pid = item["id"]
        history = [{"d": h["d"], "score": h["score"]} for h in item["history"]]
        index[pid].update(heat=item["heat"], links=item["links"], history=history)
        item["topics"] = index[pid]["topics"]
        item["paper"] = papers_by_id[pid]
    updated_at = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    # Refresh active dates only. Once a date leaves the window its last index stays frozen.
    by_date = {date: {} for date in window_dates}
    for pid, record in index.items():
        by_date[papers_by_id[pid]["_date"]][pid] = record
    archive = heat_dir / "by-date"
    for date, records in by_date.items():
        if records:
            save_json(archive / f"{date}.json", {"date": date, "as_of": today_iso, "papers": records})
    summary = {
        "updated_at": updated_at, "today": today_iso, "window_days": window_days, "dates": window_dates,
        "total": len(index), "tracked": len(tracked_items), "daily": daily,
    }
    archived_dates = sorted(p.stem for p in archive.glob("????-??-??.json") if p.stem < cutoff_iso)
    save_json(heat_dir / "latest.json", {**summary, "archived_dates": archived_dates, "papers": index})
    save_json(heat_dir / "trending.json", {**summary, "papers": tracked_items})
    save_json(registry_path, {
        "extractor_version": LINK_EXTRACTOR_VERSION, "entries": entries,
        "scanned_ids": sorted(papers_by_id),
    })
    print(f"[heat] Indexed {len(index)} papers, {len(tracked_items)} tracked in {time.time() - t0:.1f}s")
    return summary


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Update rolling arXiv paper heat data (HF + GitHub)")
    parser.add_argument("--data-dir", type=Path, default=Path("data"), help="Directory containing daily JSONL files")
    parser.add_argument("--heat-dir", type=Path, default=Path("heat"), help="Output directory for heat JSON files")
    parser.add_argument("--window-days", type=int, default=14, help="Rolling active heat window in days (default: 14)")
    parser.add_argument("--today", type=str, default=None, help="Override UTC date YYYY-MM-DD (for testing)")
    parser.add_argument("--language", type=str, default=os.environ.get("LANGUAGE", "Chinese"), help="Preferred AI summary language")
    parser.add_argument("--max-unauth-gh-rest", type=int, default=50, help="Max GitHub REST calls when no token is set")
    parser.add_argument("--skip-hf-individual", action="store_true", help="Skip per-paper HF API lookup (faster offline/local preview)")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    run_update(
        data_dir=args.data_dir,
        heat_dir=args.heat_dir,
        window_days=args.window_days,
        today_str=args.today,
        preferred_lang=args.language,
        max_unauth_gh_rest=args.max_unauth_gh_rest,
        skip_hf_individual=args.skip_hf_individual,
    )


if __name__ == "__main__":
    main()
