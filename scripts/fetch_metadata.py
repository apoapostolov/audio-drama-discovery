"""Refresh deep discoverability metadata for tracked shows from their RSS feeds."""

import argparse
import html
import json
import re
from io import BytesIO
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from statistics import median

import paths

HOME = paths.ROOT
DEFAULT_STATE = HOME / "discovery_state.json"
ITUNES = "{http://www.itunes.com/dtds/podcast-1.0.dtd}"
DC = "{http://purl.org/dc/elements/1.1/}"
PATREON = re.compile(r"(?:https?://)?(?:www\.)?patreon\.com/[A-Za-z0-9_\-/.]+", re.I)


def clean(value, limit=700):
    text = re.sub(r"<[^>]+>", " ", value or "")
    text = html.unescape(text)
    text = re.sub(r"\s+", " ", text).strip()
    return text[:limit]


def patreon_link(text):
    for found in PATREON.findall(text or ""):
        slug = re.sub(r"^(?:https?://)?(?:www\.)?patreon\.com/", "", found, flags=re.I)
        slug = slug.rstrip("/.,")
        if slug:
            return "https://www.patreon.com/" + slug
    return None


def fetch(feed_url):
    request = urllib.request.Request(feed_url, headers={"User-Agent": "Drama-Discovery/1.0"})
    with urllib.request.urlopen(request, timeout=25) as response:
        return response.read()


def download_cover(url, name):
    if not url:
        return None
    slug = re.sub(r"[^a-z0-9]+", "-", (name or "show").lower()).strip("-") or "show"
    covers = paths.COVERS
    covers.mkdir(parents=True, exist_ok=True)
    request = urllib.request.Request(url, headers={"User-Agent": "Drama-Discovery/1.0"})
    with urllib.request.urlopen(request, timeout=25) as response:
        data = response.read()
        content_type = response.headers.get("Content-Type", "")
    try:
        from PIL import Image

        image = Image.open(BytesIO(data)).convert("RGB")
        image.thumbnail((640, 640), Image.Resampling.LANCZOS)
        buffer = BytesIO()
        image.save(buffer, format="JPEG", quality=82, optimize=True)
        data = buffer.getvalue()
    except Exception:
        pass
    path = covers / (slug + ".jpg")
    path.write_bytes(data)
    return "covers/" + path.name


TROUBLE_WORDS = (
    "hiatus", "delay", "postpon", "indefinite", "production suspended",
    "recast", "re-cast", "crowdfund", "kickstarter", "funding", "on break",
    "production trouble", "paused",
)
CONTEXT_WORDS = ("season finale", "series finale", "new season", "season starts", "format change")
CADENCE_PHRASES = (
    "every 2nd and 4th wednesday", "every thursday", "every friday", "every saturday",
    "every sunday", "every monday", "every tuesday", "every wednesday", "twice a month",
    "every two weeks", "biweekly", "weekly", "monthly", "daily",
)


def snippet(word, text, width=140):
    index = text.lower().find(word.lower())
    if index < 0:
        return ""
    start = max(0, index - 50)
    if start > 0:
        space = text.find(" ", start)
        if 0 <= space < index:
            start = space + 1
    end = min(len(text), index + len(word) + width)
    sentence_end = text.rfind(".", index, end)
    if sentence_end > index:
        end = sentence_end + 1
    else:
        space = text.rfind(" ", index + len(word), end)
        if space > index:
            end = space
    return text[start:end].strip()


def pacing(channel_text, items):
    dates = []
    for item in items:
        if item.findtext(ITUNES + "episodeType") in ("bonus", "trailer"):
            continue
        raw = item.findtext("pubDate")
        if not raw:
            continue
        try:
            value = parsedate_to_datetime(raw)
        except Exception:
            continue
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        dates.append(value)
    if not dates:
        return {
            "status": "unknown", "cadence": None, "median_gap": None,
            "recent_gap": None, "days_since": None, "latest_full": None, "signals": [],
        }

    dates.sort(reverse=True)
    gaps = [(a - b).days for a, b in zip(dates, dates[1:]) if (a - b).days >= 0]
    typical = round(median(gaps), 1) if gaps else None
    recent = gaps[0] if gaps else None
    since = (datetime.now(timezone.utc) - dates[0]).days
    lowered = channel_text.lower()
    cadence = next((phrase for phrase in CADENCE_PHRASES if phrase in lowered), None)

    if since > (max(75, typical * 3) if typical else 90):
        status = "lapsed"
    elif since > (typical * 2 if typical else 21) or (
        typical and recent > typical * 1.6 and since > typical
    ):
        status = "slipping"
    else:
        status = "steady"

    raw_blob = channel_text + " " + " ".join(
        clean(item.findtext("description"), 1200) for item in items[:12]
    )
    blob = raw_blob.lower()
    signals = []
    for kind, words in (("production", TROUBLE_WORDS), ("context", CONTEXT_WORDS)):
        for word in words:
            if word in blob:
                signals.append({"kind": kind, "word": word, "quote": snippet(word, raw_blob)})
                break
    return {
        "status": status,
        "cadence": cadence,
        "median_gap": typical,
        "recent_gap": recent,
        "days_since": since,
        "latest_full": dates[0].strftime("%Y-%m-%d"),
        "signals": signals[:4],
    }


def extract(data):
    channel = ET.fromstring(data).find("channel")
    if channel is None:
        raise ValueError("no channel element")

    categories = []
    for node in channel.findall(ITUNES + "category"):
        if node.get("text"):
            categories.append(node.get("text"))
        for child in node.findall(ITUNES + "category"):
            if child.get("text"):
                categories.append(child.get("text"))

    image_node = channel.find(ITUNES + "image")
    owner = channel.find(ITUNES + "owner")
    items = channel.findall("item")
    full = 0
    bonus = 0
    for item in items:
        kind = item.findtext(ITUNES + "episodeType")
        if kind in ("bonus", "trailer"):
            bonus += 1
        else:
            full += 1

    latest = {}
    if items:
        item = items[0]
        latest = {
            "title": clean(item.findtext("title"), 120),
            "published": item.findtext("pubDate"),
            "type": item.findtext(ITUNES + "episodeType") or "full",
            "season": item.findtext(ITUNES + "season"),
            "number": item.findtext(ITUNES + "episode"),
        }

    channel_text = clean(channel.findtext("description") or channel.findtext(ITUNES + "summary"), 4000)
    all_text = channel_text
    for item in items[:12]:
        all_text += " " + clean(item.findtext("description"), 1200)

    return {
        "title": clean(channel.findtext("title"), 120),
        "site": channel.findtext("link"),
        "author": channel.findtext(ITUNES + "author") or channel.findtext(DC + "creator") or channel.findtext("managingEditor"),
        "owner": clean(owner.findtext(ITUNES + "name"), 80) if owner is not None else None,
        "genre": " / ".join(dict.fromkeys(categories)) or None,
        "show_type": channel.findtext(ITUNES + "type"),
        "language": channel.findtext("language"),
        "keywords": clean(channel.findtext(ITUNES + "keywords"), 200),
        "image": image_node.get("href") if image_node is not None else None,
        "summary": channel_text,
        "episodes": full,
        "bonus_items": bonus,
        "latest_episode": latest,
        "pacing": pacing(channel_text, items),
        "patreon": patreon_link(all_text),
        "fetched_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
    }


def main():
    parser = argparse.ArgumentParser(description="Refresh show metadata from RSS feeds.")
    parser.add_argument("--state", default=str(DEFAULT_STATE))
    args = parser.parse_args()

    path = Path(args.state)
    state = json.loads(path.read_text(encoding="utf-8"))
    for name, show in state.get("shows", {}).items():
        feed = show.get("feed_url")
        if not feed:
            print(f"{name}: no verified feed URL, skipped")
            continue
        try:
            meta = extract(fetch(feed))
        except Exception as error:
            print(f"{name}: feed refresh failed: {type(error).__name__}: {error}")
            continue
        try:
            meta["cover_local"] = download_cover(meta.get("image"), name)
        except Exception as error:
            meta["cover_local"] = None
            print(f"{name}: cover not localized: {type(error).__name__}: {error}")
        show["metadata"] = meta
        print(
            f"{name}: {meta['episodes']} episodes, genre={meta['genre']}, "
            f"cover={meta['cover_local'] or 'placeholder'}, patreon={meta['patreon'] or 'none'}"
        )
    paths.write_text(path, json.dumps(state, ensure_ascii=False, indent=2) + "\n")


if __name__ == "__main__":
    main()
