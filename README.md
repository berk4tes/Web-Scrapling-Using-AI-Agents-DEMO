# AI-Powered Opportunity Finder

A Python/Streamlit web app that helps students discover scholarships, fellowships, and internships tailored to their profile — powered by Claude AI and multi-site web scraping.

## What It Does

1. **Generates smart search queries** — Claude reads your profile and produces 3 targeted queries
2. **Scrapes 4 opportunity websites** in parallel
3. **Scores each opportunity** 1–10 with Claude, explaining why it matches (or doesn't)

**Sources scraped:**
- OpportunityDesk
- OpportunitiesCircle
- AfterSchoolAfrica
- Scholars4Dev

---

## Setup

```bash
pip install -r requirements.txt
streamlit run app.py
```

You'll need an **Anthropic API key** — enter it in the sidebar on first run. It's saved locally in `.api_key` (never committed).

---

## Search Modes

### ⚡ Quick Search (AI Agent)
Claude generates 3 different search queries from your profile. All 3 run in parallel across all 4 sites. Results are deduplicated by URL, then each detail page is scraped concurrently (up to 6 threads).

Best for: targeted, profile-specific searches.

### 🔍 Full Scan (Pipeline)
Scrapes the homepages of all 4 sites directly — no query, just whatever is currently listed. Slower but more comprehensive.

Best for: browsing what's available right now regardless of field.

---

## Scoring

Each opportunity is scored by `claude-haiku-4-5-20251001`:

| Score | Meaning |
|-------|---------|
| 9–10 | Perfect match — field, country eligibility, and type all align |
| 7–8 | Good match — mostly fits, minor gaps |
| 4–6 | Partial match — some relevant aspects |
| 1–3 | Poor match — ineligible, wrong field, or country restriction |

**Hard rules:**
- Country/gender/age restriction that excludes you → capped at 1–2
- Opportunity is for a completely different field → capped at 1–3
- Country eligibility unclear → capped at 6, with a note to check the link directly

---

## Architecture

```
app.py        — Streamlit UI, pipeline orchestration, result rendering
scraper.py    — Multi-site scraper (Scrapling), search + homepage scan, detail extraction
analyzer.py   — Claude API: query generation, opportunity scoring
opp_cache.py  — Thread-safe JSON cache (no re-scraping duplicate URLs)
```

**Data flow:**
```
User profile
  → extract_search_queries()      # Claude: 3 queries
  → search_opportunities_multi()  # 4 sites × 3 queries, parallel, deduped
  → scrape_detail()               # Deadline / description / eligibility per link
  → is_valid()                    # Filter spam, past deadlines
  → score_opportunity()           # Claude: 1-10 score + reason
  → UI (High / Medium / Low)
```

---

## Filtering

A multi-layer filter removes junk before Claude even sees results:

- **Title-based (`_ROUNDUP_PATTERN`):** Blocks roundup posts ("33 Scholarships…"), guides ("How to Apply…"), category pages ("Professional Fellowships"), course lists, etc.
- **Content-based (`_SPAM_PHRASES`):** Blocks consulting/paid-service pages based on description
- **Deadline filter:** Rejects past deadlines, including compound formats like `"15 Jan 2026 (admission) / 13 Feb 2026 (scholarship)"`

---

## Dependencies

```
scrapling==0.4.1   # pin this — scraping logic is tied to this API
anthropic
streamlit
```

> **Do not upgrade `scrapling`** without testing all 4 sites — the extraction logic depends on this specific version.

---

## Notes

- Quick Search on broad fields (CS, Engineering) can take 60–120 seconds due to parallel detail scraping
- Most scores land at 6 because the country eligibility cap triggers frequently — this is intentional
- The cache (`opportunity_cache.json`) persists scraped pages locally so repeat searches don't re-hit the same URLs
