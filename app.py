from flask import Flask, request, jsonify
from flask_cors import CORS
import anthropic
import requests
from bs4 import BeautifulSoup
import os
import json

app = Flask(__name__)
CORS(app)

api_key = os.environ.get("ANTHROPIC_API_KEY", "")
client = anthropic.Anthropic(api_key=api_key)
def scrape_google_transparency(competitor):
    """Search Google Ads Transparency Centre for a competitor"""
    try:
        url = f"https://adstransparency.google.com/advertiser?query={competitor.replace(' ', '+')}&region=GB"
        headers = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"}
        res = requests.get(url, headers=headers, timeout=8)
        return {"url": url, "status": res.status_code, "found": res.status_code == 200}
    except Exception as e:
        return {"url": url, "error": str(e), "found": False}

def scrape_linkedin_ad_library(competitor):
    """Search LinkedIn Ad Library for a competitor"""
    try:
        url = f"https://www.linkedin.com/ad-library/search?q={competitor.replace(' ', '%20')}"
        headers = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"}
        res = requests.get(url, headers=headers, timeout=8)
        return {"url": url, "status": res.status_code, "found": res.status_code == 200}
    except Exception as e:
        return {"url": url, "error": str(e), "found": False}

def scrape_website(competitor):
    """Scrape a competitor's homepage for messaging signals"""
    try:
        # Try to construct a likely URL
        slug = competitor.lower().replace(" ", "").replace("&", "and").replace(",", "")
        url = f"https://www.{slug}.com"
        headers = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"}
        res = requests.get(url, headers=headers, timeout=8)
        soup = BeautifulSoup(res.text, "html.parser")
        
        # Extract key text signals
        title = soup.title.string if soup.title else ""
        meta_desc = ""
        meta = soup.find("meta", attrs={"name": "description"})
        if meta:
            meta_desc = meta.get("content", "")
        
        # Get hero/headline text
        headlines = []
        for tag in soup.find_all(["h1", "h2"])[:5]:
            text = tag.get_text(strip=True)
            if text and len(text) > 10:
                headlines.append(text)
        
        return {
            "url": url,
            "found": True,
            "title": title,
            "meta_description": meta_desc,
            "headlines": headlines[:3]
        }
    except Exception as e:
        return {"url": url if 'url' in locals() else "unknown", "found": False, "error": str(e)}

def search_web_for_competitor(competitor, sector):
    """Use DuckDuckGo to find recent news/activity about competitor"""
    try:
        query = f"{competitor} {sector} marketing campaign 2024 2025"
        url = f"https://html.duckduckgo.com/html/?q={query.replace(' ', '+')}"
        headers = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"}
        res = requests.get(url, headers=headers, timeout=8)
        soup = BeautifulSoup(res.text, "html.parser")
        
        results = []
        for result in soup.find_all("div", class_="result")[:4]:
            title_el = result.find("a", class_="result__a")
            snippet_el = result.find("a", class_="result__snippet")
            url_el = result.find("a", class_="result__url")
            if title_el:
                results.append({
                    "title": title_el.get_text(strip=True),
                    "snippet": snippet_el.get_text(strip=True) if snippet_el else "",
                    "url": "https://" + url_el.get_text(strip=True) if url_el else ""
                })
        return results
    except Exception as e:
        return []

@app.route("/api/audit", methods=["POST"])
def run_audit():
    data = request.json
    client_name = data.get("client", "")
    competitors = data.get("competitors", [])
    channels = data.get("channels", [])
    sector = data.get("sector", "B2B professional services")
    watch_for = data.get("watchFor", "")

    if not client_name or not competitors:
        return jsonify({"error": "Missing client or competitors"}), 400

    # Gather real data for each competitor
    gathered_data = []
    all_sources = []

    for comp in competitors:
        comp_data = {"name": comp, "signals": {}}

        # Scrape website
        if any(ch in channels for ch in ["LinkedIn Organic", "Paid Search"]):
            website = scrape_website(comp)
            comp_data["signals"]["website"] = website
            if website.get("found"):
                all_sources.append({"competitor": comp, "type": "Website", "url": website["url"]})

        # LinkedIn Ad Library link
        if "LinkedIn Ads" in channels:
            li = scrape_linkedin_ad_library(comp)
            comp_data["signals"]["linkedin_ads"] = li
            all_sources.append({"competitor": comp, "type": "LinkedIn Ad Library", "url": li["url"]})

        # Google Transparency link
        if "Paid Search" in channels:
            gt = scrape_google_transparency(comp)
            comp_data["signals"]["google_ads"] = gt
            all_sources.append({"competitor": comp, "type": "Google Ads Transparency", "url": gt["url"]})

        # Web search for recent activity
        web_results = search_web_for_competitor(comp, sector)
        comp_data["signals"]["web_search"] = web_results
        for r in web_results[:2]:
            if r.get("url"):
                all_sources.append({"competitor": comp, "type": "Web", "url": r["url"], "title": r.get("title", "")})

        gathered_data.append(comp_data)

    # Build context string for Claude
    data_context = json.dumps(gathered_data, indent=2)

    prompt = f"""You are a senior competitive intelligence analyst at a digital advertising agency.

CLIENT: {client_name}
SECTOR: {sector}
CHANNELS IN SCOPE: {', '.join(channels)}
{f'WATCH BRIEF: {watch_for}' if watch_for else ''}

Here is real scraped data gathered about each competitor:
{data_context}

Based on this real data (website headlines, meta descriptions, search results), produce a concrete competitive intelligence briefing. 
- Reference actual copy or headlines where they exist in the data
- Be specific about what the data shows
- Where data is limited, say so honestly rather than inventing
- Flag which competitors have the most digital activity based on what was found

Return ONLY valid JSON, no markdown, no explanation:
{{
  "competitors": [
    {{
      "name": "string",
      "signalLevel": "high|medium|low",
      "channels": [
        {{ "channel": "string", "finding": "Specific finding referencing real data where available. Be concrete." }}
      ]
    }}
  ],
  "strategicRead": "3-4 sentences synthesising the real signals found. Reference actual headlines or copy where available. Be direct and opinionated.",
  "recommendedAction": "One specific action based on the real data. Start with a verb. 2-3 sentences.",
  "competitiveTheme": "5-7 words capturing the dominant dynamic"
}}"""

    try:
        message = client.messages.create(
            model="claude-sonnet-4-20250514",
            max_tokens=1200,
            messages=[{"role": "user", "content": prompt}]
        )
        
        text = message.content[0].text
        clean = text.replace("```json", "").replace("```", "").strip()
        parsed = json.loads(clean)
        parsed["sources"] = all_sources
        
        return jsonify(parsed)

    except Exception as e:
        return jsonify({"error": str(e)}), 500

@app.route("/health", methods=["GET"])
def health():
    key = os.environ.get("ANTHROPIC_API_KEY", "NOT FOUND")
    return jsonify({"status": "ok", "key_found": bool(key), "key_prefix": key[:10] if key else "none"})

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port)
