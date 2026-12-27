"""Discover direct follow links for tracked shows via platform searches.

Apple Podcasts links come from the iTunes Search API, matched by the verified
RSS feed URL when possible. Spotify links come from Spotify's public podcast
search rendered in a headless Chromium browser (Chrome or Edge), matched by
show title and publisher. Results are saved under show['links']; unverified
search URLs are never saved as direct links.
"""

from __future__ import annotations

import argparse
import html
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unicodedata
import urllib.parse
import urllib.request
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import paths

ITUNES_SEARCH = "https://itunes.apple.com/search"
SPOTIFY_SEARCH = "https://open.spotify.com/search/{query}/podcasts"
UA = "Drama-Discovery/1.0 (personal local dashboard)"


def normalize(text):
    text = html.unescape(text or "")
    text = unicodedata.normalize("NFKD", text)
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    return re.sub(r"[^a-z0-9]+", "", text.lower())


def normalize_url(url):
    parts = urllib.parse.urlsplit((url or "").strip())
    host = parts.netloc.lower()
    if host.startswith("www."):
        host = host[4:]
    return host + "/" + parts.path.rstrip("/")


def clean_url(url):
    if not url:
        return None
    parts = urllib.parse.urlsplit(url.strip())
    if not parts.scheme or not parts.netloc:
        return None
    return urllib.parse.urlunsplit((parts.scheme, parts.netloc, parts.path, "", ""))


def fetch_json(url, timeout=25):
    request = urllib.request.Request(
        url,
        headers={"User-Agent": UA, "Accept": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8", "replace"))


def title_variants(show, title):
    values = [title] + list(show.get("title_aliases") or [])
    meta_title = (show.get("metadata") or {}).get("title")
    if meta_title:
        values.append(meta_title)
    seen = []
    for value in values:
        if value and value not in seen:
            seen.append(value)
    return seen


def author_variants(show):
    info = show.get("metadata") or {}
    values = [info.get("author"), info.get("owner")]
    seen = []
    for value in values:
        if value and value not in seen:
            seen.append(value)
    return seen


def discover_apple(show, title, titles):
    info = show.get("metadata") or {}
    authors = author_variants(show)
    feed_url = show.get("feed_url") or ""
    queries = []
    for author in authors[:1] or [""]:
        queries.append(f"{title} {author}".strip())
    queries.append(title)
    seen = set()
    for query in queries:
        if not query or query in seen:
            continue
        seen.add(query)
        params = urllib.parse.urlencode({"term": query, "entity": "podcast", "limit": 10})
        try:
            data = fetch_json(f"{ITUNES_SEARCH}?{params}")
        except Exception as error:
            print(f"  apple search error: {type(error).__name__}: {error}")
            continue
        results = data.get("results", [])
        for result in results:
            url = clean_url(result.get("collectionViewUrl"))
            if not url:
                continue
            if feed_url and result.get("feedUrl") and normalize_url(result.get("feedUrl")) == normalize_url(feed_url):
                return url, "iTunes Search API (feed URL match)"
        variants = {normalize(value) for value in titles if value}
        for result in results:
            url = clean_url(result.get("collectionViewUrl"))
            if not url:
                continue
            artist = normalize(result.get("artistName"))
            if normalize(result.get("trackName")) not in variants:
                continue
            norm_authors = [normalize(value) for value in authors if value]
            if not norm_authors or any(a and (a in artist or artist in a) for a in norm_authors):
                return url, "iTunes Search API (title + author match)"
        time.sleep(0.25)
    return None, None


def browser_executable():
    configured = os.environ.get("ORBIT_BROWSER") or os.environ.get("CHROME_BIN")
    if configured:
        resolved = shutil.which(configured) or configured
        if Path(resolved).exists():
            return resolved
    candidates = []
    if sys.platform == "darwin":
        for app in ("Google Chrome", "Microsoft Edge", "Chromium"):
            candidates.append(f"/Applications/{app}.app/Contents/MacOS/{app}")
            candidates.append(str(Path.home() / "Applications" / f"{app}.app" / "Contents" / "MacOS" / app))
    elif sys.platform == "win32":
        roots = [
            os.environ.get("PROGRAMFILES"),
            os.environ.get("PROGRAMFILES(X86)"),
            os.environ.get("LOCALAPPDATA"),
        ]
        for root in filter(None, roots):
            candidates.extend([
                str(Path(root) / "Google/Chrome/Application/chrome.exe"),
                str(Path(root) / "Microsoft/Edge/Application/msedge.exe"),
            ])
    else:
        for name in ("google-chrome", "chromium", "chromium-browser", "microsoft-edge", "microsoft-edge-stable"):
            found = shutil.which(name)
            if found:
                candidates.append(found)
    for candidate in candidates:
        if Path(candidate).exists():
            return candidate
    return None


def parse_spotify_dom(document):
    results = []
    seen = set()
    pattern = re.compile(r'href="(?:https?://open\.spotify\.com)?/show/([A-Za-z0-9]+)"')
    for match in pattern.finditer(document or ""):
        show_id = match.group(1)
        if show_id in seen:
            continue
        window = document[max(0, match.start() - 1200): match.start() + 1200]
        title_match = re.search(r'id="card-title-[^"]*"[^>]*title="([^"]*)"', window)
        if not title_match:
            title_match = re.search(r'data-testid="card-title"[^>]*title="([^"]*)"', window)
        sub_match = re.search(r'id="card-subtitle-[^"]*"[^>]*>(.*?)</div>', window, re.S)
        title = html.unescape(title_match.group(1)) if title_match else ""
        subtitle = " ".join(html.unescape(re.sub(r"<[^>]+>", " ", sub_match.group(1))).split()) if sub_match else ""
        if not title:
            continue
        seen.add(show_id)
        results.append({
            "id": show_id,
            "title": title,
            "publisher": subtitle,
            "url": f"https://open.spotify.com/show/{show_id}",
        })
    return results


def discover_spotify(show, title, titles, browser, profile_dir):
    if not browser:
        print("  spotify search skipped: no Chrome/Edge browser found (set ORBIT_BROWSER)")
        return None, None
    url = SPOTIFY_SEARCH.format(query=urllib.parse.quote(title, safe=""))
    command = [
        browser,
        "--headless=new",
        "--disable-gpu",
        "--disable-extensions",
        "--no-first-run",
        "--no-sandbox",
        f"--user-data-dir={profile_dir}",
        "--virtual-time-budget=8000",
        "--dump-dom",
        url,
    ]
    try:
        process = subprocess.run(command, capture_output=True, text=True, timeout=45)
    except Exception as error:
        print(f"  spotify search failed: {type(error).__name__}: {error}")
        return None, None
    results = parse_spotify_dom(process.stdout)
    variants = {normalize(value) for value in titles if value}
    authors = [normalize(value) for value in author_variants(show) if value]
    for item in results:
        if normalize(item["title"]) not in variants:
            continue
        publisher = normalize(item["publisher"])
        if authors and not any(a and (a in publisher or publisher in a) for a in authors):
            continue
        return item["url"], "Spotify search (title + publisher match)"
    return None, None


def main():
    parser = argparse.ArgumentParser(description="Discover direct follow links via Apple and Spotify searches.")
    parser.add_argument("--state", default=str(paths.STATE), help="path to discovery_state.json")
    parser.add_argument("--refresh", action="store_true", help="re-search shows that already have direct links")
    parser.add_argument("--dry-run", action="store_true", help="print findings without writing state")
    args = parser.parse_args()

    path = Path(args.state)
    data = json.loads(path.read_text(encoding="utf-8"))
    shows = data.get("shows") or {}
    browser = browser_executable()
    profile_dir = tempfile.mkdtemp(prefix="orbit-spotify-search-")
    changed = 0
    try:
        for name, show in shows.items():
            meta = show.get("metadata") or {}
            title = (show.get("title_aliases") or [name])[0]
            titles = title_variants(show, title)
            links = dict(show.get("links") or {}) if isinstance(show.get("links"), dict) else {}
            sources = dict(links.get("sources") or {}) if isinstance(links.get("sources"), dict) else {}
            updated = False
            if args.refresh or not links.get("apple_podcasts"):
                try:
                    url, source = discover_apple(show, title, titles)
                except Exception as error:
                    print(f"{name}: apple discovery failed: {type(error).__name__}: {error}")
                    url, source = None, None
                if url:
                    links["apple_podcasts"] = url
                    sources["apple_podcasts"] = source
                    updated = True
                    print(f"{name}: apple_podcasts -> {url} [{source}]")
                else:
                    print(f"{name}: apple_podcasts not found")
            else:
                print(f"{name}: apple_podcasts already set")
            if args.refresh or not links.get("spotify"):
                url, source = discover_spotify(show, title, titles, browser, profile_dir)
                if url:
                    links["spotify"] = url
                    sources["spotify"] = source
                    updated = True
                    print(f"{name}: spotify -> {url} [{source}]")
                else:
                    print(f"{name}: spotify not found")
            else:
                print(f"{name}: spotify already set")
            if updated:
                links["sources"] = sources
                links["discovered_at"] = date.today().isoformat()
                show["links"] = links
                changed += 1
    finally:
        shutil.rmtree(profile_dir, ignore_errors=True)
    if changed and not args.dry_run:
        paths.write_text(path, json.dumps(data, ensure_ascii=False, indent=2) + "\n")
        print(f"updated {changed} show(s) in {path}")
    elif changed:
        print(f"dry run: {changed} show(s) would be updated")
    else:
        print("no link changes")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
