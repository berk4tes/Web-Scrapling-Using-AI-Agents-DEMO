"""
test_runner.py
Automated test runner for AI-Powered Opportunity Finder.
Tests both Quick Search and Full Scan with various profiles.
"""

import os
import sys
import json
import time
import traceback
from datetime import datetime

# Load API key
KEY_FILE = os.path.join(os.path.dirname(__file__), ".api_key")
if os.path.exists(KEY_FILE):
    with open(KEY_FILE) as f:
        os.environ["ANTHROPIC_API_KEY"] = f.read().strip()

import anthropic
from scraper import search_opportunities_multi, scrape_all, scrape_detail, SITES
from analyzer import extract_search_queries, score_opportunity

TODAY = datetime.now()

# ── Test profiles ──────────────────────────────────────────────────────────────
PROFILES = [
    {
        "id": "CS_Turkish",
        "age": "22", "nationality": "Turkish",
        "field": "Computer Science", "looking_for": "scholarship",
    },
    {
        "id": "Medicine_Nigerian",
        "age": "24", "nationality": "Nigerian",
        "field": "Medicine", "looking_for": "fellowship, internship",
    },
    {
        "id": "MusicTech_Greek",
        "age": "22", "nationality": "Greek",
        "field": "Music Technology", "looking_for": "scholarship, internship",
    },
    {
        "id": "Turkish_input",
        "age": "21", "nationality": "Türk",
        "field": "Bilgisayar Mühendisliği", "looking_for": "burs",
    },
    {
        "id": "ManyTypes_Economics",
        "age": "23", "nationality": "Brazilian",
        "field": "Economics", "looking_for": "scholarship, fellowship, internship, grant, exchange program",
    },
    {
        "id": "NicheField_CompLing",
        "age": "25", "nationality": "Indian",
        "field": "Computational Linguistics", "looking_for": "fellowship",
    },
    {
        "id": "EmptyAge_EmptyNationality",
        "age": "", "nationality": "",
        "field": "Biology", "looking_for": "scholarship",
    },
    {
        "id": "ShortField_IT",
        "age": "20", "nationality": "Pakistani",
        "field": "IT", "looking_for": "job",
    },
]

PER_SITE_LIMIT = 3  # keep tests fast

# ── Helpers ────────────────────────────────────────────────────────────────────
_DATE_FORMATS = ["%B %d, %Y", "%B %d %Y", "%d %B %Y", "%b %d, %Y", "%b %d %Y", "%d %b %Y"]
import re

def parse_deadline(s):
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(s.strip(), fmt)
        except ValueError:
            pass
    return None

_SPAM_PHRASES = [
    "professional service", "counselling service", "our team of expert",
    "paid service", "apply through our consulting", "contact our team for",
    "we offer visa", "guaranteed admission",
]

def is_valid(o):
    deadline = o.get("deadline", "")
    if deadline == "Error": return False
    if not o.get("description"): return False
    if "function" in o.get("description", "")[:50]: return False
    desc_check = o.get("description", "")[:400].lower()
    if any(p in desc_check for p in _SPAM_PHRASES): return False
    if deadline in ("Not specified", ""): return True
    parsed = parse_deadline(deadline)
    if parsed: return parsed >= TODAY
    year_match = re.search(r'\b(20\d{2})\b', deadline)
    if year_match and int(year_match.group(1)) < TODAY.year: return False
    return True


# ── Result collector ───────────────────────────────────────────────────────────
results = []

def log(msg):
    print(msg, flush=True)

def run_quick_search(profile, client):
    t0 = time.time()
    r = {"profile_id": profile["id"], "mode": "quick_search", "errors": [], "warnings": []}
    try:
        queries = extract_search_queries(profile, client)
        r["queries"] = queries
        if len(queries) == 0:
            r["warnings"].append("No queries generated")
        elif len(queries) < 3:
            r["warnings"].append(f"Only {len(queries)} queries generated (expected 3)")

        raw = search_opportunities_multi(queries, per_site=PER_SITE_LIMIT)
        r["raw_count"] = len(raw)

        scraped = []
        for opp in raw:
            try:
                deadline, description, eligibility = scrape_detail(opp["link"])
                opp["deadline"] = deadline
                opp["description"] = description
                opp["eligibility"] = eligibility
            except Exception as e:
                opp["deadline"] = "Error"
                opp["description"] = str(e)
                opp["eligibility"] = ""
                r["errors"].append(f"scrape_detail failed for {opp['link']}: {e}")
            scraped.append(opp)

        valid = []
        filtered_out = []
        for o in scraped:
            if is_valid(o):
                valid.append(o)
            else:
                reason = "deadline=Error" if o.get("deadline") == "Error" else \
                         "no description" if not o.get("description") else \
                         "js artifact" if "function" in o.get("description","")[:50] else \
                         "spam phrase" if any(p in (o.get("description","") + o.get("eligibility","")).lower() for p in _SPAM_PHRASES) else \
                         f"past deadline ({o.get('deadline')})"
                filtered_out.append(f"{o['title'][:55]} -> {reason}")
        r["valid_count"] = len(valid)
        if filtered_out:
            r["filtered_out"] = filtered_out

        scored = []
        for opp in valid:
            try:
                res = score_opportunity(opp, profile, client)
                opp["score"] = res.get("score", 0)
                opp["reason"] = res.get("reason", "")
            except Exception as e:
                opp["score"] = 0
                opp["reason"] = f"scoring error: {e}"
                r["errors"].append(f"score_opportunity failed: {e}")
            scored.append(opp)

        scored.sort(key=lambda x: x.get("score", 0), reverse=True)
        r["scored_count"] = len(scored)
        r["high"] = sum(1 for o in scored if o.get("score", 0) >= 7)
        r["medium"] = sum(1 for o in scored if 4 <= o.get("score", 0) < 7)
        r["low"] = sum(1 for o in scored if o.get("score", 0) < 4)
        r["top_result"] = scored[0]["title"] if scored else None
        r["top_score"] = scored[0].get("score") if scored else None

        if r["raw_count"] == 0:
            r["warnings"].append("0 raw results — queries too niche or sites have no content")
        if r["valid_count"] == 0 and r["raw_count"] > 0:
            r["warnings"].append("All results filtered by is_valid — possible scraping issue")

    except Exception as e:
        r["errors"].append(f"FATAL: {traceback.format_exc()}")

    r["duration_sec"] = round(time.time() - t0, 1)
    return r


def run_full_scan(profile, client):
    t0 = time.time()
    r = {"profile_id": profile["id"], "mode": "full_scan", "errors": [], "warnings": []}
    try:
        scraped = scrape_all(per_site=PER_SITE_LIMIT)
        r["raw_count"] = len(scraped)

        valid = [o for o in scraped if is_valid(o)]
        r["valid_count"] = len(valid)

        scored = []
        for opp in valid:
            try:
                res = score_opportunity(opp, profile, client)
                opp["score"] = res.get("score", 0)
                opp["reason"] = res.get("reason", "")
            except Exception as e:
                opp["score"] = 0
                opp["reason"] = f"scoring error: {e}"
                r["errors"].append(f"score_opportunity failed: {e}")
            scored.append(opp)

        scored.sort(key=lambda x: x.get("score", 0), reverse=True)
        r["scored_count"] = len(scored)
        r["high"] = sum(1 for o in scored if o.get("score", 0) >= 7)
        r["medium"] = sum(1 for o in scored if 4 <= o.get("score", 0) < 7)
        r["low"] = sum(1 for o in scored if o.get("score", 0) < 4)
        r["top_result"] = scored[0]["title"] if scored else None
        r["top_score"] = scored[0].get("score") if scored else None

        if r["raw_count"] == 0:
            r["warnings"].append("0 results from homepage — possible scraping issue")
        if r["valid_count"] == 0 and r["raw_count"] > 0:
            r["warnings"].append("All results filtered by is_valid")

    except Exception as e:
        r["errors"].append(f"FATAL: {traceback.format_exc()}")

    r["duration_sec"] = round(time.time() - t0, 1)
    return r


# ── Main ───────────────────────────────────────────────────────────────────────
if __name__ == "__main__":
    client = anthropic.Anthropic()

    total = len(PROFILES)
    log(f"\n{'='*60}")
    log(f"TEST RUNNER — {total} profiles × 2 modes = {total*2} tests")
    log(f"Per-site limit: {PER_SITE_LIMIT}")
    log(f"{'='*60}\n")

    # Full Scan is profile-independent (same scrape, different scoring)
    # Run scrape once, score for each profile to save time
    log(">>> PRE-SCRAPING for Full Scan (shared across all profiles)...")
    t0 = time.time()
    try:
        full_scan_raw = scrape_all(per_site=PER_SITE_LIMIT)
        full_scan_valid = [o for o in full_scan_raw if is_valid(o)]
        log(f"    Full Scan: {len(full_scan_raw)} raw → {len(full_scan_valid)} valid ({round(time.time()-t0,1)}s)\n")
    except Exception as e:
        log(f"    Full Scan scrape FAILED: {e}")
        full_scan_raw = []
        full_scan_valid = []

    for i, profile in enumerate(PROFILES):
        log(f"\n[{i+1}/{total}] Profile: {profile['id']}")
        log(f"  Age={profile['age']} | Nationality={profile['nationality']} | Field={profile['field']} | LookingFor={profile['looking_for']}")

        # Quick Search
        log(f"  -> Quick Search...")
        qs = run_quick_search(profile, client)
        results.append(qs)
        log(f"     queries={qs.get('queries')} | raw={qs.get('raw_count',0)} valid={qs.get('valid_count',0)} scored={qs.get('scored_count',0)} | H={qs.get('high',0)} M={qs.get('medium',0)} L={qs.get('low',0)} | {qs['duration_sec']}s")
        if qs["errors"]:
            for e in qs["errors"]: log(f"     ERROR: {e}")
        if qs["warnings"]:
            for w in qs["warnings"]: log(f"     WARN: {w}")

        # Full Scan (reuse scraped data, just re-score)
        log(f"  -> Full Scan (scoring only)...")
        t0 = time.time()
        fs = {"profile_id": profile["id"], "mode": "full_scan", "errors": [], "warnings": [],
              "raw_count": len(full_scan_raw), "valid_count": len(full_scan_valid)}
        import copy
        valid_copy = copy.deepcopy(full_scan_valid)
        scored = []
        for opp in valid_copy:
            try:
                res = score_opportunity(opp, profile, client)
                opp["score"] = res.get("score", 0)
                opp["reason"] = res.get("reason", "")
            except Exception as e:
                opp["score"] = 0
                fs["errors"].append(f"scoring error: {e}")
            scored.append(opp)
        scored.sort(key=lambda x: x.get("score", 0), reverse=True)
        fs["scored_count"] = len(scored)
        fs["high"] = sum(1 for o in scored if o.get("score", 0) >= 7)
        fs["medium"] = sum(1 for o in scored if 4 <= o.get("score", 0) < 7)
        fs["low"] = sum(1 for o in scored if o.get("score", 0) < 4)
        fs["top_result"] = scored[0]["title"] if scored else None
        fs["top_score"] = scored[0].get("score") if scored else None
        fs["duration_sec"] = round(time.time() - t0, 1)
        results.append(fs)
        log(f"     raw={fs['raw_count']} valid={fs['valid_count']} scored={fs['scored_count']} | H={fs['high']} M={fs['medium']} L={fs['low']} | {fs['duration_sec']}s")
        if fs["errors"]:
            for e in fs["errors"]: log(f"     ERROR: {e}")

    # ── Summary ────────────────────────────────────────────────────────────────
    log(f"\n{'='*60}")
    log("SUMMARY")
    log(f"{'='*60}")
    log(f"{'Profile':<30} {'Mode':<12} {'Raw':>4} {'Valid':>5} {'H':>3} {'M':>3} {'L':>3} {'Sec':>5} {'Issues'}")
    log("-"*90)
    for r in results:
        issues = len(r.get("errors", [])) + len(r.get("warnings", []))
        issue_str = f"{'⚠ ' + str(issues) + ' issue(s)' if issues else 'OK'}"
        log(f"{r['profile_id']:<30} {r['mode']:<12} {r.get('raw_count','-'):>4} {r.get('valid_count','-'):>5} {r.get('high','-'):>3} {r.get('medium','-'):>3} {r.get('low','-'):>3} {r.get('duration_sec','-'):>5} {issue_str}")

    all_errors = [(r["profile_id"], r["mode"], e) for r in results for e in r.get("errors", [])]
    all_warnings = [(r["profile_id"], r["mode"], w) for r in results for w in r.get("warnings", [])]

    if all_errors:
        log(f"\n{'='*60}")
        log(f"ERRORS ({len(all_errors)})")
        log(f"{'='*60}")
        for pid, mode, e in all_errors:
            log(f"  [{pid} / {mode}] {e}")

    if all_warnings:
        log(f"\n{'='*60}")
        log(f"WARNINGS ({len(all_warnings)})")
        log(f"{'='*60}")
        for pid, mode, w in all_warnings:
            log(f"  [{pid} / {mode}] {w}")

    # Save full results
    out_file = os.path.join(os.path.dirname(__file__), "test_results.json")
    with open(out_file, "w", encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False, indent=2)
    log(f"\nFull results saved to: {out_file}")
    log("DONE.\n")
