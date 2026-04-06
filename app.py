"""
app.py
Streamlit web interface for the AI-Powered Opportunity Finder.

Run with:  streamlit run app.py
"""

import os
import re
import streamlit as st
import anthropic
from datetime import datetime

TODAY = datetime.now()
CURRENT_YEAR = TODAY.year

_DATE_FORMATS = ["%B %d, %Y", "%B %d %Y", "%d %B %Y", "%b %d, %Y", "%b %d %Y", "%d %b %Y"]

def parse_deadline(deadline_str: str):
    """Try to parse a deadline string into a datetime. Returns None if unparseable."""
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(deadline_str.strip(), fmt)
        except ValueError:
            pass
    return None
KEY_FILE = os.path.join(os.path.dirname(__file__), ".api_key")


def load_saved_key() -> str:
    if os.path.exists(KEY_FILE):
        with open(KEY_FILE, "r") as f:
            return f.read().strip()
    return os.environ.get("ANTHROPIC_API_KEY", "")


def save_key(key: str):
    with open(KEY_FILE, "w") as f:
        f.write(key)


from scraper import search_opportunities, search_opportunities_multi, scrape_all, scrape_detail, SITES
from analyzer import extract_search_query, extract_search_queries, score_opportunity

N_SITES = len(SITES)
SITE_NAMES = " · ".join(s["name"] for s in SITES)

# ── Page config ───────────────────────────────────────────────────────────────
st.set_page_config(
    page_title="AI Opportunity Finder",
    page_icon="🎓",
    layout="centered"
)

# ── Header ────────────────────────────────────────────────────────────────────
st.title("🎓 AI-Powered Opportunity Finder")
st.caption(f"Sources: {SITE_NAMES}  |  SE 3355")
st.divider()

# ── Sidebar: API Key ──────────────────────────────────────────────────────────
with st.sidebar:
    st.header("⚙️ Settings")
    api_key = st.text_input(
        "Anthropic API Key",
        type="password",
        value=load_saved_key(),
        help="Saved locally in .api_key file."
    )
    if api_key:
        save_key(api_key)
    st.caption("Get a key at console.anthropic.com")
    st.divider()
    st.markdown("**How it works:**")
    st.markdown("1. Claude generates 3 search queries from your profile")
    st.markdown("2. Scrapling fetches matching opportunities")
    st.markdown("3. Claude scores each one against your profile")

# ── Search mode selector ──────────────────────────────────────────────────────
col_mode, col_limit = st.columns([3, 1])
with col_mode:
    mode = st.radio(
        "Search Mode",
        options=["⚡ Quick Search (AI Agent)", "🔍 Full Scan (Pipeline)"],
        horizontal=True,
    )
    if mode == "⚡ Quick Search (AI Agent)":
        st.caption("AI generates 3 targeted queries — broader and more precise coverage")
    else:
        st.caption("Scrapes everything on the homepage, AI only filters — slower, comprehensive results")
with col_limit:
    limit = st.number_input(
        "Per-site limit",
        min_value=1,
        max_value=25,
        value=5,
        step=1,
        help=f"Results fetched from each of the {N_SITES} sites. Total scraped = this × {N_SITES}."
    )

st.divider()

# ── Profile form ──────────────────────────────────────────────────────────────
st.subheader("Your Profile")
with st.form("profile_form"):
    col1, col2 = st.columns(2)
    with col1:
        age         = st.text_input("Age",         placeholder="22")
        nationality = st.text_input("Nationality", placeholder="Turkish")
    with col2:
        field       = st.text_input("Field of Study",        placeholder="Computer Science")
        looking_for = st.text_input("What are you looking for?",
                                    placeholder="scholarship, fellowship, internship")

    submitted = st.form_submit_button("🔍 Find Opportunities", use_container_width=True, type="primary")

# ── Shared helper ─────────────────────────────────────────────────────────────
_SPAM_PHRASES = [
    "professional service", "counselling service", "our team of expert",
    "paid service", "apply through our consulting", "contact our team for",
    "we offer visa", "guaranteed admission",
]

def is_valid(o: dict) -> bool:
    deadline = o.get("deadline", "")
    if deadline == "Error":
        return False
    if not o.get("description"):
        return False
    if "function" in o.get("description", "")[:50]:
        return False
    # Reject spam/service pages — only check first 400 chars of description
    # (eligibility and full text often contain sidebar/footer ads from the site)
    desc_check = o.get("description", "")[:400].lower()
    if any(phrase in desc_check for phrase in _SPAM_PHRASES):
        return False
    # Allow "Not specified" through — Claude will handle it in scoring
    if deadline in ("Not specified", ""):
        return True
    # Reject if deadline is a clearly past date
    parsed = parse_deadline(deadline)
    if parsed:
        return parsed >= TODAY
    # Fallback: year-only check
    year_match = re.search(r'\b(20\d{2})\b', deadline)
    if year_match and int(year_match.group(1)) < CURRENT_YEAR:
        return False
    return True


def render_card(opp: dict):
    score = opp.get("score", 0)
    badge_color = "green" if score >= 7 else "orange" if score >= 4 else "red"
    with st.container(border=True):
        col_title, col_score = st.columns([5, 1])
        with col_title:
            st.markdown(f"**{opp['title']}**")
        with col_score:
            st.markdown(f"**:{badge_color}[{score}/10]**")
        st.caption(f"📅 Deadline: {opp.get('deadline', 'N/A')}")
        st.write(opp.get("reason", ""))
        st.link_button("Open Opportunity →", opp.get("link", "#"))


# ── Run pipeline on submit ────────────────────────────────────────────────────
if submitted:
    if not api_key:
        st.error("Please enter your Anthropic API key in the sidebar.")
        st.stop()
    if not field or not looking_for:
        st.error("Please fill in at least Field of Study and What are you looking for.")
        st.stop()

    os.environ["ANTHROPIC_API_KEY"] = api_key
    client = anthropic.Anthropic(api_key=api_key)
    profile = {
        "age":          age,
        "nationality":  nationality,
        "field":        field,
        "looking_for":  looking_for,
    }

    st.divider()
    scraped_results = []

    # ── Step 1: differs by mode ───────────────────────────────────────────────
    if mode == "⚡ Quick Search (AI Agent)":
        with st.status("Step 1/3 — Claude is generating search queries...", expanded=True) as step1:
            try:
                queries = extract_search_queries(profile, client)
                for q in queries:
                    st.write(f"• **{q}**")
                step1.update(label=f"Step 1/3 — {len(queries)} search queries generated", state="complete")
            except Exception as e:
                step1.update(label="Step 1/3 — Failed", state="error")
                st.error(f"Could not generate search queries: {e}")
                st.stop()

        with st.status("Step 2/3 — Scraping opportunities...", expanded=True) as step2:
            try:
                opportunities = search_opportunities_multi(queries, per_site=limit)
                if not opportunities:
                    step2.update(label="Step 2/3 — No results found", state="error")
                    st.warning("No opportunities found. Try different keywords.")
                    st.stop()
                st.write(f"Found **{len(opportunities)}** unique opportunities across all queries")
                for i, opp in enumerate(opportunities):
                    st.write(f"  [{i+1}/{len(opportunities)}] {opp['title'][:70]}...")
                    try:
                        deadline, description, eligibility = scrape_detail(opp["link"])
                        opp["deadline"]    = deadline
                        opp["description"] = description
                        opp["eligibility"] = eligibility
                    except Exception as e:
                        opp["deadline"]    = "Error"
                        opp["description"] = str(e)
                        opp["eligibility"] = ""
                    scraped_results.append(opp)
                step2.update(label=f"Step 2/3 — Scraped {len(scraped_results)} opportunities", state="complete")
            except Exception as e:
                step2.update(label="Step 2/3 — Scraping failed", state="error")
                st.error(f"Scraping error: {e}")
                st.stop()

    else:  # Full Scan
        with st.status("Step 1/3 — Scraping all opportunities from homepage...", expanded=True) as step1:
            try:
                opportunities = []
                page_results = scrape_all(per_site=limit)
                for opp in page_results:
                    st.write(f"  Found: {opp['title'][:70]}...")
                    scraped_results.append(opp)
                step1.update(label=f"Step 1/3 — Found {len(scraped_results)} opportunities on homepage", state="complete")
            except Exception as e:
                step1.update(label="Step 1/3 — Failed", state="error")
                st.error(f"Homepage scraping error: {e}")
                st.stop()

        with st.status("Step 2/3 — Details already scraped in Step 1", expanded=False) as step2:
            step2.update(label="Step 2/3 — Detail pages scraped", state="complete")

    # ── Step 3: Score with Claude ─────────────────────────────────────────────
    valid = [o for o in scraped_results if is_valid(o)]

    scored_results = []
    with st.status(f"Step 3/3 — Claude is scoring {len(valid)} opportunities...", expanded=True) as step3:
        for i, opp in enumerate(valid):
            st.write(f"  [{i+1}/{len(valid)}] {opp['title'][:65]}...")
            try:
                result = score_opportunity(opp, profile, client)
                opp["score"]  = result.get("score", 0)
                opp["reason"] = result.get("reason", "")
                st.write(f"    → Score: **{opp['score']}/10**")
            except Exception as e:
                opp["score"]  = 0
                opp["reason"] = f"Scoring error: {e}"
            scored_results.append(opp)

        scored_results.sort(key=lambda x: x.get("score", 0), reverse=True)
        step3.update(label="Step 3/3 — Analysis complete!", state="complete")

    # ── Results ───────────────────────────────────────────────────────────────
    st.divider()
    high   = [o for o in scored_results if o.get("score", 0) >= 7]
    medium = [o for o in scored_results if 4 <= o.get("score", 0) < 7]
    low    = [o for o in scored_results if o.get("score", 0) < 4]

    st.subheader(f"Results — {len(scored_results)} opportunities analyzed")
    st.caption(f"Profile: {age} yrs | {nationality} | {field} | looking for: {looking_for}")
    st.caption(f"High match (7-10): {len(high)}  |  Medium (4-6): {len(medium)}  |  Low (1-3): {len(low)}")

    if high:
        st.markdown("### ✅ High Match (7–10)")
        for opp in high:
            render_card(opp)

    if medium:
        st.markdown("### 🟡 Medium Match (4–6)")
        for opp in medium:
            render_card(opp)

    if low:
        st.markdown("### 🔴 Low Match (1–3)")
        for opp in low:
            render_card(opp)

    if not scored_results:
        st.info("No opportunities could be scored. The search may have returned only blog posts.")
