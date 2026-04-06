"""
scraper.py
Multi-site scraper for opportunity/scholarship websites.
Supports search mode (query-based) and full scan mode (homepage).
"""

from scrapling.fetchers import Fetcher
from html import unescape
import re
import json
from datetime import datetime
from concurrent.futures import ThreadPoolExecutor, as_completed

TODAY = datetime.now()
CURRENT_YEAR = TODAY.year

# ── Site configurations ───────────────────────────────────────────────────────
SITES = [
    {
        "name": "OpportunityDesk",
        "domain": "opportunitydesk.org",
        "search_url": "https://opportunitydesk.org/?s={query}",
        "search_page_url": "https://opportunitydesk.org/page/{page}/?s={query}",
        "home_url": "https://opportunitydesk.org",
        "home_page_url": "https://opportunitydesk.org/page/{page}/",
        "year_in_url": True,
    },
    {
        "name": "OpportunitiesCircle",
        "domain": "opportunitiescircle.com",
        "search_url": "https://opportunitiescircle.com/?s={query}",
        "search_page_url": "https://opportunitiescircle.com/page/{page}/?s={query}",
        "home_url": "https://opportunitiescircle.com",
        "home_page_url": "https://opportunitiescircle.com/page/{page}/",
        "year_in_url": True,
    },
    {
        "name": "AfterSchoolAfrica",
        "domain": "afterschoolafrica.com",
        "search_url": "https://www.afterschoolafrica.com/?s={query}",
        "search_page_url": "https://www.afterschoolafrica.com/page/{page}/?s={query}",
        "home_url": "https://www.afterschoolafrica.com",
        "home_page_url": "https://www.afterschoolafrica.com/page/{page}/",
        "year_in_url": False,
    },
    {
        "name": "Scholars4Dev",
        "domain": "scholars4dev.com",
        "search_url": "https://www.scholars4dev.com/?s={query}",
        "search_page_url": "https://www.scholars4dev.com/page/{page}/?s={query}",
        "home_url": "https://www.scholars4dev.com",
        "home_page_url": "https://www.scholars4dev.com/page/{page}/",
        "year_in_url": False,
    },
]

# Roundup/list posts to skip (e.g. "33 Scholarships Open This Month")
_ROUNDUP_PATTERN = re.compile(
    r'^\d+\+?\s+(\w+\s+){0,2}(scholarship|opportunity|opportunities|fellowships|grants|global|fully|job|internship)'  # "33 Scholarships...", "20 Hot Job...", "10 Amazing Internship Opportunities..."
    r'|^(scholarships|opportunities|fellowships|grants)\s+in\s+\w+'  # "Scholarships in Japan"
    r'|^(scholarships|fellowships|grants|opportunities)\s+for\s+'    # "Scholarships for Students from Developing Countries"
    r'|^top\s+'                                                       # "Top 75...", "Top Fully Funded..."
    r'|^best\s+'                                                      # "Best 10...", "Best Full Ride..."
    r'|^posts\s+by\s+'                                               # "Posts by Jude Ogar"
    r'|^how\s+to\s+'                                                 # "How to Write a Personal Statement..."
    r'|^tips\s+'                                                     # "Tips for applying..."
    r'|^guide\s+to\s+'                                               # "Guide to scholarships"
    r'|^links\s+to\s+'                                               # "Links to Scholarship Programs of the World's Top 100..."
    r'|^fully\s+funded\s+scholarships\b'                             # "Fully Funded Scholarships for International Students"
    r'|\bscholarships\s+for\s+international\s+students\b'            # "UK/STEM Scholarships for International Students 2026"
    r'|\bscience\s+journalism\b'                                     # "Award for Excellence in Science Journalism"
    r'|award\s+for\s+excellence\s+in'                                # "Walter Sullivan/David Perlman Award for Excellence in..."
    r'|^these\s+\d+'                                                 # "These 6 countries provide PhD programs..."
    r'|\boffering\s+over\s+\d+'                                      # "Finland Is Offering Over 900 PhD Scholarships"
    r'|\bover\s+\d+\+?\s+(scholarship|fellowship|phd|program|grant)' # "Over 100 Scholarships..."
    r'|\d+\s+countries\s+(provide|offer|giving)',                    # "6 countries provide PhD programs..."
    re.IGNORECASE
)

def _is_roundup(title: str) -> bool:
    return bool(_ROUNDUP_PATTERN.search(title.strip()))


# ── Listing extraction (generic across sites) ─────────────────────────────────
def _extract_listings(page, domain: str, year_in_url: bool) -> list:
    """
    Extract {title, link} pairs from a search results or homepage page.
    Tries article elements first, falls back to h2/h3 headers.
    """
    results = []

    def is_valid_link(href: str, title: str) -> bool:
        if domain not in href:
            return False
        if len(title) < 20:
            return False
        if _is_roundup(title):
            return False
        # Skip navigation/category pages (no year, no institution name)
        if not re.search(r'\d{4}|university|institute|program|programme|fellowship|award|fund', title, re.IGNORECASE):
            return False
        # Skip if the most recent year in the title is already past
        title_years = re.findall(r'\b(20\d{2})\b', title)
        if title_years and max(int(y) for y in title_years) < CURRENT_YEAR:
            return False
        if year_in_url:
            year_match = re.search(r'/(\d{4})/', href)
            if year_match and int(year_match.group(1)) < CURRENT_YEAR - 1:
                return False
        return True

    # Strategy 1: article elements (WordPress standard)
    articles = page.find_all("article")
    if articles:
        for article in articles:
            for a in article.find_all("a"):
                try:
                    href = a["href"]
                    # Prefer title attribute, fall back to link text
                    try:
                        title = a["title"]
                    except Exception:
                        title = a.text.strip()
                    if is_valid_link(href, title):
                        results.append({"title": title, "link": href, "source": domain})
                        break
                except Exception:
                    pass
        return results

    # Strategy 2: h2/h3 headers with links (scholars4dev style)
    for tag in ["h2", "h3"]:
        for header in page.find_all(tag):
            a = header.find("a")
            if a:
                try:
                    href = a["href"]
                    title = a.text.strip()
                    if is_valid_link(href, title):
                        results.append({"title": title, "link": href, "source": domain})
                except Exception:
                    pass

    return results




# ── Single-site search with pagination ───────────────────────────────────────
def _search_site(site: dict, query: str, limit: int) -> list:
    encoded = query.replace(" ", "+")
    results = []
    page_num = 1

    while len(results) < limit:
        url = (
            site["search_url"].format(query=encoded)
            if page_num == 1
            else site["search_page_url"].format(page=page_num, query=encoded)
        )
        print(f"  [{site['name']}] page {page_num}: {url}")
        try:
            page = Fetcher().get(url)
            listings = _extract_listings(page, site["domain"], site["year_in_url"])
        except Exception as e:
            print(f"  [{site['name']}] fetch error: {e}")
            break

        if not listings:
            break

        before = len(results)
        for item in listings:
            if len(results) >= limit:
                break
            if item["link"] not in {r["link"] for r in results}:
                results.append(item)

        if len(results) == before:
            break  # no new results on this page

        page_num += 1

    return results


# ── Single-site homepage scan with pagination ─────────────────────────────────
def _scan_site_home(site: dict, limit: int) -> list:
    results = []
    page_num = 1

    while len(results) < limit:
        url = (
            site["home_url"]
            if page_num == 1
            else site["home_page_url"].format(page=page_num)
        )
        print(f"  [{site['name']}] home page {page_num}: {url}")
        try:
            page = Fetcher().get(url)
            listings = _extract_listings(page, site["domain"], site["year_in_url"])
        except Exception as e:
            print(f"  [{site['name']}] fetch error: {e}")
            break

        if not listings:
            break

        before = len(results)
        for item in listings:
            if len(results) >= limit:
                break
            if item["link"] not in {r["link"] for r in results}:
                results.append(item)

        if len(results) == before:
            break

        page_num += 1

    return results


# ── Public API ────────────────────────────────────────────────────────────────
def search_opportunities(query: str, per_site: int = 5) -> list:
    """
    Search all sites for the query.
    Fetches `per_site` results from each site independently.
    Returns combined list of {title, link, source} dicts.
    """
    all_results = []
    for site in SITES:
        results = _search_site(site, query, per_site)
        all_results.extend(results)
        print(f"  [{site['name']}] {len(results)} results\n")
    return all_results


def search_opportunities_multi(queries: list, per_site: int = 5) -> list:
    """
    Search all sites for multiple queries in parallel, deduplicating by URL.
    Returns combined list of {title, link, source} dicts.
    """
    all_results_per_query = {}

    with ThreadPoolExecutor(max_workers=len(queries)) as executor:
        future_to_query = {
            executor.submit(search_opportunities, query, per_site): query
            for query in queries
        }
        for future in as_completed(future_to_query):
            query = future_to_query[future]
            print(f"\n── Query: \"{query}\" ──")
            try:
                results = future.result()
                all_results_per_query[query] = results
                for site_name in {r["source"] for r in results}:
                    count = sum(1 for r in results if r["source"] == site_name)
                    print(f"  [{site_name}] {count} results")
            except Exception as e:
                print(f"  Query failed: {e}")
                all_results_per_query[query] = []

    seen_links = set()
    all_results = []
    for query in queries:
        for item in all_results_per_query.get(query, []):
            if item["link"] not in seen_links:
                seen_links.add(item["link"])
                all_results.append(item)

    return all_results


def scrape_all(per_site: int = 5) -> list:
    """
    Full Scan: scrape homepages of all sites.
    Fetches `per_site` results from each site independently.
    Returns list of fully populated opportunity dicts.
    """
    opportunities = []
    for site in SITES:
        results = _scan_site_home(site, per_site)
        opportunities.extend(results)
        print(f"  [{site['name']}] {len(results)} found\n")

    print(f"Total: {len(opportunities)} opportunities found\n")

    final = []
    for i, opp in enumerate(opportunities):
        print(f"[{i+1}/{len(opportunities)}] {opp['title'][:65]}")
        try:
            deadline, description, eligibility = scrape_detail(opp["link"])
            opp["deadline"] = deadline
            opp["description"] = description
            opp["eligibility"] = eligibility
            print(f"  Deadline: {deadline}")
        except Exception as e:
            opp["deadline"] = "Error"
            opp["description"] = str(e)
            opp["eligibility"] = ""
            print(f"  ERROR: {e}")
        print()
        final.append(opp)

    return final


# ── Detail page scraper (generic) ─────────────────────────────────────────────
def scrape_detail(url: str) -> tuple:
    """
    Scrape deadline, description, and eligibility from an opportunity detail page.
    Returns (deadline, description, eligibility) as strings.
    """
    page = Fetcher().get(url)
    deadline = "Not specified"
    description = ""
    eligibility = ""

    try:
        DATE_PATTERN = (
            r'((?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*'
            r'\s+\d{1,2},?\s+\d{4}'
            r'|\d{1,2}\s+(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\s+\d{4})'
        )

        found_dates = []

        # Strategy 1: date inside <strong> tag
        for strong in page.find_all("strong"):
            if "deadline" in strong.text.lower():
                m = re.search(DATE_PATTERN, strong.text, re.IGNORECASE)
                if m:
                    found_dates.append(m.group(1).strip())

        # Strategy 2: date near "Deadline:" in raw HTML
        if not found_dates:
            for snippet in re.finditer(r'[Dd]eadline[^<]{0,150}', page.html_content):
                clean = unescape(re.sub(r'<[^>]+>', '', snippet.group()))
                m = re.search(DATE_PATTERN, clean, re.IGNORECASE)
                if m:
                    found_dates.append(m.group(1).strip())
                    break

        if found_dates:
            deadline = found_dates[-1]

        # Locate content start in raw HTML
        html = page.html_content
        start = html.find("Deadline:")
        if start < 0:
            start = html.find("entry-content")
        if start < 0:
            start = 0

        # Extract text from <p> and <li> tags
        section = html[start:start + 20000]
        raw_parts = re.findall(r'<(?:p|li)[^>]*>(.*?)</(?:p|li)>', section, re.DOTALL)

        paragraphs = []
        for part in raw_parts:
            text = unescape(re.sub(r'<[^>]+>', '', part)).strip()
            if text and len(text) > 5 and "deadline" not in text.lower() and "function" not in text[:40]:
                paragraphs.append(text)

        # Fallback for sites that store content as plain text without <p>/<li> tags
        if not paragraphs:
            plain = unescape(re.sub(r'<[^>]+>', ' ', section))
            chunks = [c.strip() for c in re.split(r'\s{3,}', plain)]
            paragraphs = [
                c for c in chunks
                if len(c) > 20
                and "deadline" not in c.lower()
                and "function" not in c[:40]
            ][:20]

        full_content = "\n".join(paragraphs)
        description = " ".join(paragraphs[:5])[:800]

        # Strategy 1: find eligibility section by header (h1-h5)
        _ELIG_HEADER = re.compile(
            r'<h[1-5][^>]*>[^<]*(?:eligib|who\s+can\s+apply|requirements?|criteria)[^<]*</h[1-5]>',
            re.IGNORECASE
        )
        header_match = _ELIG_HEADER.search(section)
        if header_match:
            after_header = section[header_match.end():]
            next_header = re.search(r'<h[1-5][\s>]', after_header)
            elig_html = after_header[:next_header.start()] if next_header else after_header[:3000]
            elig_parts = re.findall(r'<(?:p|li)[^>]*>(.*?)</(?:p|li)>', elig_html, re.DOTALL)
            elig_texts = [unescape(re.sub(r'<[^>]+>', '', p)).strip() for p in elig_parts]
            eligibility = "\n".join(t for t in elig_texts if len(t) > 5)[:1500]

        # Strategy 2: find paragraph containing eligibility keyword
        if not eligibility:
            eligibility_keywords = [
                "eligibility", "who can apply", "requirements", "eligible",
                "criteria", "eligible countries", "open to", "nationality",
                "citizens of", "nationals of", "country", "countries"
            ]
            for i, para in enumerate(paragraphs):
                if any(kw in para.lower() for kw in eligibility_keywords):
                    eligibility = "\n".join(paragraphs[i:i + 15])[:1500]
                    break

        if not eligibility:
            eligibility = full_content[:1500]

        # Append Program Countries section if found separately
        countries_keywords = ["program countries", "eligible countries", "open to nationals", "open to citizens"]
        countries_text = ""
        for i, para in enumerate(paragraphs):
            if any(kw in para.lower() for kw in countries_keywords):
                countries_text = "\n".join(paragraphs[i:i + 5])[:500]
                break

        if not countries_text:
            raw_match = re.search(
                r'Program Countries[:\s]+(.*?)(?=<(?:h[1-6]|div|section)|$)',
                html, re.IGNORECASE | re.DOTALL
            )
            if raw_match:
                countries_text = unescape(re.sub(r'<[^>]+>', '', raw_match.group(1))).strip()[:500]

        if countries_text and countries_text not in eligibility:
            eligibility = eligibility.rstrip() + "\n\nProgram Countries:\n" + countries_text

    except Exception as e:
        print(f"  Parse error: {e}")

    return deadline, description, eligibility


if __name__ == "__main__":
    results = search_opportunities("computer science scholarship", limit=8)
    print(f"\nTotal found: {len(results)}")
    for r in results:
        print(f"  [{r['source']}] {r['title'][:60]}")
