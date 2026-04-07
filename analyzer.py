"""
analyzer.py
Uses Claude AI to:
  1. Generate an optimal search query from the user's profile (AI Agent step)
  2. Score each opportunity against the user's profile (1-10)
"""

import anthropic
import json
import os
import re
from datetime import datetime

TODAY = datetime.now()
CURRENT_YEAR = TODAY.year

_DATE_FORMATS = ["%B %d, %Y", "%B %d %Y", "%d %B %Y", "%b %d, %Y", "%b %d %Y", "%d %b %Y"]

def _parse_deadline(deadline_str: str):
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(deadline_str.strip(), fmt)
        except ValueError:
            pass
    return None


def build_client() -> anthropic.Anthropic:
    api_key = os.environ.get("ANTHROPIC_API_KEY", "")
    if not api_key:
        raise ValueError("ANTHROPIC_API_KEY environment variable is not set.")
    return anthropic.Anthropic(api_key=api_key)


def extract_search_query(profile: dict, client: anthropic.Anthropic) -> str:
    """
    AI Agent step: ask Claude to generate the best search query
    for opportunitydesk.org based on the user's profile.
    """
    prompt = f"""Generate a short search query (3-5 words) to find relevant opportunities
on opportunitydesk.org for this student profile:

- Field: {profile['field']}
- Looking for: {profile['looking_for']}

Rules:
- Focus only on field and opportunity type
- Do NOT include nationality or country name (eligibility is checked separately)
- Use general terms that would appear in opportunity titles

Respond with ONLY the search query, no extra text."""

    response = client.messages.create(
        model="claude-haiku-4-5-20251001",
        max_tokens=30,
        temperature=0,
        messages=[{"role": "user", "content": prompt}]
    )
    return response.content[0].text.strip()


def extract_search_queries(profile: dict, client: anthropic.Anthropic) -> list:
    """
    AI Agent step: ask Claude to generate 3 diverse search queries
    for opportunity sites based on the user's profile.
    Returns a list of 3 query strings.
    """
    prompt = f"""Generate 3 different short search queries (3-5 words each) to search on scholarship/fellowship/grant websites for this student profile:

- Field: {profile['field']}
- Looking for: {profile['looking_for']}

IMPORTANT CONTEXT: These websites only contain scholarships, fellowships, internships, and grants — NOT regular jobs or general employment. Translate the student's intent accordingly:
- "job" or "work" → internship, graduate program, or career fellowship
- Non-English terms (e.g. "burs") → their English equivalents (e.g. "scholarship")
- Niche/uncommon fields → also include 1 broader umbrella query (e.g. "arts", "engineering", "science") to maximize coverage

Rules:
- Each query must be different — vary the angle: field-focused, type-focused (scholarship/fellowship/internship), and one broad/umbrella
- Do NOT include nationality or country name (eligibility is checked separately)
- Use terms that would appear in opportunity titles on scholarship sites

Respond with ONLY 3 lines, one query per line, no numbering or extra text."""

    response = client.messages.create(
        model="claude-haiku-4-5-20251001",
        max_tokens=80,
        temperature=0,
        messages=[{"role": "user", "content": prompt}]
    )
    lines = [l.strip() for l in response.content[0].text.strip().splitlines() if l.strip()]
    return lines[:3]


def generate_fallback_query(profile: dict) -> str:
    """
    Returns a simple broad fallback query when initial Quick Search yields too few results.
    Used when niche fields return < 6 raw results.
    """
    field = profile.get("field", "").strip()
    looking_for = profile.get("looking_for", "scholarship").strip()
    first_type = looking_for.split(",")[0].strip().split()[0].lower()
    type_map = {
        "job": "internship", "work": "internship", "işi": "internship",
        "burs": "scholarship", "staj": "internship", "fellowship": "fellowship",
        "grant": "grant", "residency": "grant fellowship",
    }
    opp_type = type_map.get(first_type, first_type if first_type else "scholarship")
    if field:
        return f"{field} {opp_type}"
    return f"international {opp_type}"


def score_opportunity(opportunity: dict, profile: dict, client: anthropic.Anthropic) -> dict:
    """
    Ask Claude to score a single opportunity against the student profile.
    Returns {"score": int (1-10), "reason": str}.
    """
    gender_str = profile.get('gender', '')
    gender_line = f"\n- Gender: {gender_str}" if gender_str and gender_str != 'Not specified' else ""

    prompt = f"""Score this opportunity for the student below (1-10).

STUDENT PROFILE:
- Age: {profile['age']}
- Nationality: {profile['nationality']}{gender_line}
- Field: {profile['field']}
- Looking for: {profile['looking_for']}

OPPORTUNITY:
Title: {opportunity['title']}
Deadline: {opportunity.get('deadline', 'Not specified')}
Description: {opportunity.get('description', '')}
Eligibility: {opportunity.get('eligibility', '')}

Scoring guide:
  9-10 = Perfect match (field, country eligibility, and type all align)
  7-8  = Good match (mostly fits, minor gaps)
  4-6  = Partial match (some relevant aspects)
  1-3  = Poor match (different field, ineligible, or country restriction blocks this student)

IMPORTANT eligibility rules — score must be 1-2 if ANY of these apply:
- Country restriction explicitly excludes {profile['nationality']}
- Gender restriction (e.g. women only, men only) that excludes this student{f" (student gender: {profile['gender']})" if profile.get('gender') and profile['gender'] != 'Not specified' else " (student gender not specified - if opportunity is gender-restricted, cap at 4)"}
- Age restriction that excludes age {profile['age']}
- Degree/status requirement the student clearly doesn't meet
Always check eligibility carefully before scoring.

IMPORTANT field rules — score must be 1-3 if:
- The opportunity explicitly lists eligible fields or programs AND {profile['field']} is not among them
- The opportunity is for a completely different profession (e.g. journalism award for a CS student, finance scholarship for a medicine student)

COUNTRY ELIGIBILITY rules:
- "Open to all international students" or "open to students worldwide" with no restriction → treat as eligible, score freely up to 10.
- Opportunity is at a European/Western university with no country restrictions mentioned → treat as eligible, score freely.
- Eligibility references an external list, specific program country list, or vague terms like "selected developing countries", "World Bank member countries", "OECD DAC list", "see website for eligible countries" → cap score at 6, end reason with: "-> Check the opportunity link directly to verify country eligibility."
- No eligibility info at all → cap score at 6, end reason with: "-> Check the opportunity link directly to verify country eligibility."

Respond ONLY with valid JSON, no extra text:
{{"score": <integer 1-10>, "reason": "<max 2 sentences explaining the score>"}}"""

    response = client.messages.create(
        model="claude-haiku-4-5-20251001",
        max_tokens=200,
        temperature=0,
        messages=[{"role": "user", "content": prompt}]
    )

    text = response.content[0].text.strip()
    match = re.search(r'\{.*\}', text, re.DOTALL)
    if match:
        return json.loads(match.group())
    return {"score": 5, "reason": text}


def analyze(
    profile: dict,
    opportunities: list = None,
    input_file: str = "opportunities.json",
    output_file: str = "results.json"
) -> list:
    """
    Score all opportunities against the user profile.
    Accepts either a list directly or reads from input_file.
    Saves sorted results to output_file and returns them.
    """
    client = build_client()

    if opportunities is None:
        with open(input_file, encoding="utf-8") as f:
            opportunities = json.load(f)

    def is_valid(o: dict) -> bool:
        deadline = o.get("deadline", "")
        if deadline == "Error":
            return False
        if not o.get("description"):
            return False
        if "function" in o.get("description", "")[:50]:
            return False
        if deadline in ("Not specified", ""):
            return True
        parsed = _parse_deadline(deadline)
        if parsed:
            return parsed >= TODAY
        year_match = re.search(r'\b(20\d{2})\b', deadline)
        if year_match and int(year_match.group(1)) < CURRENT_YEAR:
            return False
        return True

    valid = [o for o in opportunities if is_valid(o)]

    print(f"\nAnalyzing {len(valid)} opportunities with Claude AI...\n")

    scored = []
    for i, opp in enumerate(valid):
        print(f"  [{i+1}/{len(valid)}] {opp['title'][:65]}...")
        try:
            result = score_opportunity(opp, profile, client)
            opp["score"] = result.get("score", 0)
            opp["reason"] = result.get("reason", "")
            print(f"    Score: {opp['score']}/10")
        except Exception as e:
            print(f"    ERROR: {e}")
            opp["score"] = 0
            opp["reason"] = f"Analysis error: {e}"
        scored.append(opp)

    scored.sort(key=lambda x: x.get("score", 0), reverse=True)

    with open(output_file, "w", encoding="utf-8") as f:
        json.dump(scored, f, ensure_ascii=False, indent=2)

    print(f"\nSaved {len(scored)} scored results to {output_file}")
    return scored


if __name__ == "__main__":
    test_profile = {
        "age": "22",
        "nationality": "Turkish",
        "field": "Computer Science",
        "looking_for": "scholarship, fellowship, internship"
    }
    client = build_client()
    query = extract_search_query(test_profile, client)
    print(f"Generated search query: '{query}'")
