import json
import re
import time
from pathlib import Path
from urllib.parse import quote

import requests
import xml.etree.ElementTree as ET

HISTORY_FILE = Path("topic_history.json")
OUTPUT_FILE = Path("topic.json")
HEADERS = {
    "User-Agent": "CuriousWorldShorts/3.0 (original educational video research; https://github.com/omidahmadiclassic-boop/youtube-shorts-automation)"
}
SESSION = requests.Session()
SESSION.headers.update(HEADERS)

EVERGREEN = [
    "The most mysterious unsolved places on Earth",
    "How the internet changed the way the world works",
    "The surprising origin of everyday objects",
    "The greatest engineering projects ever built",
    "Why people see patterns that are not really there",
    "The most unusual world records ever achieved",
    "How ancient civilizations built incredible cities",
    "The hidden history behind popular foods",
    "How video games became a global phenomenon",
    "The most powerful inventions that changed daily life",
    "Why some songs get stuck in your head",
    "How social media algorithms shape what people see",
    "The strangest coincidences in recorded history",
    "How the world's biggest brands became famous",
    "The science behind world-class athletic performance",
    "The most extraordinary survival stories in history",
    "How everyday technology works behind the scenes",
    "The biggest mysteries archaeologists are still solving",
    "Why people around the world celebrate unusual traditions",
    "How movies create realistic visual effects",
]
BLOCK = re.compile(
    r"\b(mass shooting|weapon tutorial|terrorist attack|suicide method|"
    r"self[- ]harm method|explicit sexual content|pornography|"
    r"gambling scheme|illegal drug use tutorial|graphic violence)\b", re.I
)
STOP = {
    "about", "after", "also", "because", "being", "between", "could", "during",
    "first", "from", "have", "into", "more", "most", "often", "other", "over",
    "some", "such", "than", "that", "their", "there", "these", "they", "this",
    "those", "through", "under", "using", "very", "were", "when", "where",
    "which", "while", "with", "would", "your", "the", "and", "for", "are",
    "was", "its", "has", "had", "not", "but", "can", "may", "one", "two",
    "how", "why", "what", "who", "you", "your", "video", "videos", "viral",
    "trending", "shorts", "youtube"
}

def words(value):
    return [w for w in re.findall(r"[a-z0-9][a-z0-9'-]{2,}", value.casefold()) if w not in STOP]

def request_json(url, params=None, attempts=3):
    last_error = None
    for attempt in range(attempts):
        try:
            response = SESSION.get(url, params=params, timeout=25)
            if response.status_code == 429 or response.status_code >= 500:
                time.sleep(min(2 ** attempt, 8))
                continue
            response.raise_for_status()
            return response.json()
        except (requests.RequestException, ValueError) as exc:
            last_error = exc
            if attempt + 1 < attempts:
                time.sleep(min(2 ** attempt, 8))
    if last_error:
        raise last_error
    raise RuntimeError("Request failed after retries.")

def history():
    try:
        data = json.loads(HISTORY_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {"used": []}
    except (OSError, json.JSONDecodeError):
        return {"used": []}

def youtube_high_view_candidates():
    """Use official YouTube Data API; do not scrape YouTube pages."""
    import os
    api_key = os.environ.get("YOUTUBE_API_KEY", "").strip()
    if not api_key:
        print("YOUTUBE_API_KEY missing; skipping official YouTube discovery.")
        return []
    queries = ["interesting facts science history technology nature", "amazing engineering discoveries animals space history", "why how things work surprising facts"]
    found = {}
    for query in queries:
        try:
            data = request_json("https://www.googleapis.com/youtube/v3/search", params={"key": api_key, "part": "snippet", "type": "video", "q": query, "order": "viewCount", "maxResults": 25, "regionCode": "US", "relevanceLanguage": "en", "safeSearch": "strict", "videoDuration": "short"}, attempts=2)
            ids = [x.get("id", {}).get("videoId") for x in data.get("items", []) if x.get("id", {}).get("videoId")]
            if not ids: continue
            stats = request_json("https://www.googleapis.com/youtube/v3/videos", params={"key": api_key, "part": "snippet,statistics", "id": ",".join(ids)}, attempts=2)
            for video in stats.get("items", []):
                title = (video.get("snippet", {}).get("title") or "").strip()
                views = int(video.get("statistics", {}).get("viewCount") or 0)
                vid = video.get("id")
                if not title or not vid or views < 1000000 or BLOCK.search(title): continue
                published = video.get("snippet", {}).get("publishedAt", "")
                age = None
                if published:
                    try:
                        from datetime import datetime, timezone
                        age = (datetime.now(timezone.utc) - datetime.fromisoformat(published.replace("Z", "+00:00"))).days
                    except ValueError: pass
                found[vid] = {"topic": title, "source": "YouTube Data API high-view video inspiration", "traffic": views, "video_url": "https://www.youtube.com/watch?v=" + vid, "views": views, "age_days": age}
            print("YouTube API query %r: %d eligible videos." % (query, len(found)))
        except Exception as exc:
            print("Official YouTube API unavailable for %r: %s" % (query, exc))
            break
    return sorted(found.values(), key=lambda x: (x.get("age_days") is not None and x["age_days"] <= 90, x["views"]), reverse=True)[:30]
def trends_candidates():
    urls = [
        "https://trends.google.com/trending/rss?geo=US",
        "https://trends.google.com/trends/trendingsearches/daily/rss?geo=US",
    ]
    for url in urls:
        try:
            response = SESSION.get(url, timeout=20)
            response.raise_for_status()
            root = ET.fromstring(response.content)
            items = []
            for item in root.findall(".//item"):
                title = (item.findtext("title") or "").strip()
                if title and not BLOCK.search(title):
                    items.append({"topic": title, "source": "Google Trends US", "traffic": ""})
            if items:
                return items
        except Exception as exc:
            print(f"Google Trends RSS unavailable ({url}): {exc}")
    print("Google Trends unavailable; using YouTube and evergreen discovery.")
    return []

def wikipedia_summary(topic):
    search_data = request_json(
        "https://en.wikipedia.org/w/api.php",
        params={
            "action": "query", "list": "search", "srsearch": topic,
            "format": "json", "srlimit": 8, "utf8": 1,
        },
    )
    results = search_data.get("query", {}).get("search", [])
    topic_words = set(words(topic))
    ranked = []
    for result in results:
        title = (result.get("title") or "").strip()
        if not title:
            continue
        title_words = set(words(title))
        score = len(topic_words & title_words)
        ranked.append((score, result))
    ranked.sort(key=lambda x: (x[0], x[1].get("size", 0)), reverse=True)

    for score, result in ranked:
        page_title = result["title"]
        try:
            data = request_json(
                "https://en.wikipedia.org/api/rest_v1/page/summary/" +
                quote(page_title.replace(" ", "_"))
            )
            extract = re.sub(r"\s+", " ", data.get("extract", "")).strip()
            if len(extract) < 160 or data.get("type") == "disambiguation":
                continue
            extract_words = set(words(extract))
            # Require at least one meaningful topic match, but do not reject broad
            # topic ideas merely because the full phrase is not a page title.
            if score == 0 and not (topic_words & extract_words):
                continue
            page_url = (
                data.get("content_urls", {}).get("desktop", {}).get("page")
                or "https://en.wikipedia.org/wiki/" + quote(page_title.replace(" ", "_"))
            )
            return extract, page_url, page_title
        except Exception as exc:
            print(f"Wikipedia summary unavailable for {page_title!r}: {exc}")
    return "", "", ""

def make_narration(topic, extract):
    sentences = re.split(r"(?<=[.!?])\s+", extract)
    facts = " ".join(sentences[:4]).strip()
    if len(facts) > 480:
        facts = facts[:480].rsplit(" ", 1)[0].rstrip(" ,;:") + "."
    # This is a new short-form script based on factual research, not a transcript
    # or a reuse of the source creator's footage/audio/script.
    return (
        f"Millions have watched videos about {topic}. But here's the detail worth knowing. "
        f"{facts} "
        "So the next time you see this, you'll know what's really going on. "
        "Follow Curious World for more."
    )

def main():
    used = {str(x).casefold() for x in history().get("used", [])}
    candidates = []
    candidates.extend((item, "youtube_inspired") for item in youtube_high_view_candidates())
    try:
        trends = trends_candidates()
        candidates.extend((item, "trending") for item in trends)
        print(f"Google Trends supplied {len(trends)} candidates.")
    except Exception as exc:
        print(f"Trend discovery skipped safely: {exc}")

    # Rotate through evergreen research topics even when all live feeds fail.
    candidates.extend(
        ({
            "topic": topic,
            "source": "Curious World evergreen research list",
            "traffic": "",
        }, "evergreen")
        for topic in EVERGREEN
    )

    seen = set()
    ordered = []
    for item, kind in candidates:
        topic = item["topic"].strip()
        key = topic.casefold()
        if not topic or key in used or key in seen or BLOCK.search(topic):
            continue
        seen.add(key)
        ordered.append((item, kind))

    selected = None
    for item, kind in ordered:
        topic = item["topic"]
        try:
            extract, source_url, canonical_title = wikipedia_summary(topic)
        except Exception as exc:
            print(f"Research lookup failed for {topic!r}: {exc}")
            continue
        intro = extract[:260].casefold()
        person_bio = re.search(r"\b(actor|actress|singer|rapper|model|politician|athlete|footballer|basketball player|television personality|socialite)\b", intro)
        if person_bio and kind == "trending":
            print(f"Skipping person/celebrity trend without broad educational angle: {topic}")
            continue
        if extract:
            selected = {
                **item, "topic": topic, "research_title": canonical_title,
                "extract": extract, "source_url": source_url, "kind": kind,
            }
            break
        print(f"No sufficiently relevant research article found for: {topic}")

    if selected is None:
        raise SystemExit(
            "No topic passed factual research checks. YouTube/Trends are optional; "
            "check Wikipedia connectivity and try again. No unverified video was generated."
        )

    topic = selected["topic"]
    # Build a fresh title from the verified subject, not the source video's title.
    subject_title = selected["research_title"]
    proposed_title = f"The truth about {subject_title}"
    title = proposed_title if len(proposed_title) <= 58 else subject_title[:58].rstrip()
    sentences = re.split(r"(?<=[.!?])\s+", selected["extract"])
    def visual_terms(value, limit=5):
        result = []
        for word in words(value):
            if word not in result:
                result.append(word)
            if len(result) >= limit:
                break
        return result

    topic_terms = visual_terms(selected["research_title"] + " " + topic, 4)
    scene_captions = [title.upper(), "THE DETAIL MOST PEOPLE MISS", "HERE'S WHY IT MATTERS"]
    scenes = []
    for index in range(3):
        sentence = sentences[min(index, len(sentences) - 1)] if sentences else topic
        detail_terms = visual_terms(sentence, 4)
        query = " ".join(list(dict.fromkeys(topic_terms + detail_terms))[:7]) or selected["research_title"]
        scenes.append({
            "query": query,
            "caption": scene_captions[index],
            "visual_focus": sentence[:220],
        })

    payload = {
        "topic": topic,
        "title": title,
        "kind": selected["kind"],
        "research_source": selected["source"],
        "research_title": selected["research_title"],
        "reference_url": selected["source_url"],
        "inspiration_video_url": selected.get("video_url", ""),
        "inspiration_video_views": selected.get("views", 0),
        "narration": make_narration(topic, selected["extract"]),
        "scenes": scenes,
        "selected_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    OUTPUT_FILE.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    record = history()
    record.setdefault("used", []).append(topic)
    record["used"] = record["used"][-180:]
    HISTORY_FILE.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Selected {selected['kind']} topic: {topic}")
    if selected.get("views"):
        print(f"Inspiration video views: {selected['views']:,} | {selected.get('video_url')}")
    print(f"Verified factual research: {selected['source_url']}")

if __name__ == "__main__":
    main()
