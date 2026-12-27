"""Render the persistent podcast discovery service from saved state."""

import argparse
import html
import json
import os
import re
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.parse import quote, urlparse

sys.path.insert(0, str(Path(__file__).parent))
import momentum as mom
import paths

HOME = paths.ROOT
DEFAULT_STATE = paths.STATE
DEFAULT_META = paths.META
DEFAULT_OUT = paths.DEFAULT_OUT

LABEL_ORDER = {
    "accelerating": 0,
    "steady": 1,
    "flat": 2,
    "cooling": 3,
    "one-off": 4,
    "rediscovered": 5,
}

GENRE_RULES = (
    (("science fiction", "sci-fi"), "rocket", "Sci-fi", "sci-fi"),
    (("fantasy", "magic", "magician", "wizard", "sorcer", "dragon", "mythical"), "spark", "Fantasy", "fantasy"),
    (("horror",), "ghost", "Horror", "horror"),
    (("weird fiction", "cosmic horror", "eldritch", "lovecraft", "surreal", "bizarre", "uncanny", "anomal", "impossible", "strange"), "spark", "Weird", "weird"),
    (("supernatural", "occult", "ghost", "haunt", "ritual", "demon", "paranormal", "curse", "witch", "magic"), "ghost", "Supernatural", "supernatural"),
    (("mystery", "murder", "investigat", "detective", "puzzle", "clue"), "search", "Mystery", "mystery"),
    (("conspiracy", "cover-up", "coverup", "secret mission", "government", "black site", "techno-thriller"), "search", "Conspiracy", "conspiracy"),
    (("post-apocalyptic", "post-apocal", "post apocal", "apocalypse", "apocalyptic", "survival", "wasteland", "end of the world"), "signal", "Post-apocalyptic", "post-apocalyptic"),
    (("bizarro", "absurdist", "absurd", "mind-bending"), "smile", "Bizarro", "bizarro"),
    (("historical", "alternate history", "alt-history", "alt history", "victorian", "world war", "wwi", "wwii", "1970s", "period piece"), "book", "Historical", "historical"),
    (("drama",), "mic", "Drama", "drama"),
    (("crime",), "search", "Crime", "crime"),
    (("thriller",), "search", "Thriller", "thriller"),
    (("comedy", "parody", "satire"), "smile", "Comedy", "comedy"),
    (("rpg", "role-playing", "roleplaying", "tabletop"), "dice", "RPG", "rpg"),
)

GENRE_CATALOG = [
    ("sci-fi", "Sci-fi"), ("fantasy", "Fantasy"), ("horror", "Horror"), ("weird", "Weird"),
    ("supernatural", "Supernatural"), ("mystery", "Mystery"), ("conspiracy", "Conspiracy"),
    ("post-apocalyptic", "Post-apocalyptic"), ("bizarro", "Bizarro"), ("historical", "Historical"),
    ("drama", "Drama"), ("crime", "Crime"), ("thriller", "Thriller"), ("comedy", "Comedy"), ("rpg", "RPG"),
]

THEME_RULES = (
    ("procedural", "Procedural / Investigation", ("procedural", "investigat", "detective", "marshal", "forensic", "analyst", "researcher", "operator", "engineer", "clue", "murder", "case file", "casework", "cold case")),
    ("station", "Station / Lab / Institution", ("station", "laboratory", "facility", "outpost", "institute", "institution", "archive", "campus", "department", "military", "base")),
    ("found-audio", "Found-audio / Epistolary / Mockumentary", ("found footage", "found-audio", "found audio", "epistolary", "mockumentary", "recording", "tapes", "logs", "broadcast", "call-in", "voicemail", "transcript", "diary", "letters")),
)

THEME_CATALOG = [
    ("procedural", "Procedural / Investigation"),
    ("station", "Station / Lab / Institution"),
    ("found-audio", "Found-audio / Epistolary / Mockumentary"),
    ("serialized", "Serialized"),
    ("anthology", "Anthology"),
    ("rpg-drama", "RPG drama / Solo RPG"),
]

THEME_SHORT = {
    "procedural": "Procedural",
    "station": "Station / Lab",
    "found-audio": "Found-audio",
    "serialized": "Serialized",
    "anthology": "Anthology",
    "rpg-drama": "RPG drama",
}

FIT_LABELS = {
    "competence": "Competence",
    "mystery box": "Mystery box",
    "both": "Both",
}


def esc(value):
    return html.escape(str(value if value is not None else "unverified"), quote=True)


def monogram(title):
    words = [w for w in re.split(r"\W+", title or "") if w]
    return "".join(w[0] for w in words[:2]).upper() or "?"


def slugify(value):
    return re.sub(r"[^a-z0-9]+", "-", (value or "show").lower()).strip("-") or "show"


def contains_key(text, key):
    if key in ("rpg", "base", "logs", "lab"):
        return re.search(r"\b" + re.escape(key) + r"\b", text) is not None
    return key in text


def genres(text):
    lowered = (text or "").lower()
    actual_play = "actual play" in lowered
    found = []
    for keys, icon_name, label, slug in GENRE_RULES:
        if slug == "rpg" and actual_play:
            continue
        if any(contains_key(lowered, key) for key in keys) and (icon_name, label, slug) not in found:
            found.append((icon_name, label, slug))
    if not found:
        found.append(("book", "Audio", "audio"))
    return found


def themes(text, info):
    lowered = (text or "").lower()
    actual_play = "actual play" in lowered
    found = []
    for slug, label, keys in THEME_RULES:
        if any(contains_key(lowered, key) for key in keys):
            found.append((label, slug))
    if (info.get("show_type") or "").lower() == "serial" or "serialized" in lowered:
        found.append(("Serialized", "serialized"))
    if "anthology" in lowered:
        found.append(("Anthology", "anthology"))
    if not actual_play and any(contains_key(lowered, key) for key in ("rpg", "role-playing", "roleplaying", "tabletop")):
        found.append(("RPG drama / Solo RPG", "rpg-drama"))
    return found


def icon(name, size=18, css_class="genre-icon"):
    return f'<svg class="{css_class}" width="{size}" height="{size}" aria-hidden="true"><use href="#g-{name}"></use></svg>'


def thread_icon(name):
    return f'<svg class="thread-icon" width="14" height="14" aria-hidden="true"><use href="#g-{name}"></use></svg>'


def parse_dt(value):
    if isinstance(value, datetime):
        dt = value
    elif not value:
        return None
    elif isinstance(value, (int, float)):
        dt = datetime.fromtimestamp(value / 1000, timezone.utc)
    else:
        text = str(value).strip()
        try:
            dt = parsedate_to_datetime(text)
        except (TypeError, ValueError, IndexError):
            try:
                dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
            except ValueError:
                try:
                    dt = datetime.strptime(text, "%Y-%m-%d %H:%M UTC").replace(tzinfo=timezone.utc)
                except ValueError:
                    return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def short_date(value, fallback="Unverified"):
    dt = parse_dt(value)
    return dt.strftime("%d %b %Y") if dt else fallback


def iso_date(value):
    dt = parse_dt(value)
    return dt.strftime("%Y-%m-%d") if dt else ""


def meta_time(value):
    dt = parse_dt(value)
    return dt.strftime("%d %b %Y · %H:%M UTC") if dt else (str(value) if value else "Unverified")


def orca_executable():
    exe = os.environ.get("ORCA_BIN") or shutil.which("orca")
    if exe:
        return exe
    candidates = []
    if sys.platform == "win32":
        candidates.append(
            Path.home() / "AppData" / "Local" / "Programs" / "orca" / "resources" / "bin" / "orca.exe"
        )
    elif sys.platform == "darwin":
        candidates.extend(
            [
                Path("/Applications/Orca.app/Contents/MacOS/orca"),
                Path.home() / "Applications" / "Orca.app" / "Contents" / "MacOS" / "orca",
            ]
        )
    for candidate in candidates:
        if candidate.exists():
            return str(candidate)
    return None


def live_cron(meta):
    exe = orca_executable()
    if not exe or not meta.get("automation_id"):
        return meta
    try:
        result = subprocess.run(
            [exe, "automations", "show", str(meta["automation_id"]), "--json"],
            capture_output=True,
            text=True,
            timeout=20,
        )
        automation = json.loads(result.stdout).get("result", {}).get("automation", {})
    except Exception:
        return meta
    updated = dict(meta)
    for key, source in (("next_run_at", "nextRunAt"), ("last_run_at", "lastRunAt")):
        value = automation.get(source)
        if value:
            updated[key] = datetime.fromtimestamp(value / 1000, timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    updated["enabled"] = automation.get("enabled")
    return updated


def source_label(url):
    try:
        host = (urlparse(url or "").netloc or "").lower().replace("www.", "")
    except Exception:
        host = ""
    if "reddit.com" in host:
        match = re.search(r"/r/([^/]+)", url or "")
        return "reddit.com/r/" + match.group(1) if match else "reddit.com"
    return host or "source"


def fit_label(show):
    return FIT_LABELS.get((show.get("fit") or "").lower(), (show.get("fit") or "Unrated").title())


def fit_slug(show):
    return re.sub(r"[^a-z0-9]+", "-", (show.get("fit") or "").lower()).strip("-") or "unknown"


def status_info(row):
    if row["label"] == "rediscovered":
        return "rediscovered", "Rediscovered", "rediscovered"
    if row["show"].get("status") == "surfaced":
        return "surfaced", "Surfaced", "surfaced"
    return "watch", "Watchlist", "watch"


def momentum_badge(row):
    label = row["label"]
    if label == "one-off":
        count = min(len(row.get("snapshots") or []), 2)
        return (
            f"History {count}/2",
            "pending",
            "Momentum needs a second weekly snapshot before it can be scored.",
        )
    if label == "rediscovered":
        return (
            "Rediscovered",
            "old",
            "First published more than 24 months before first seen; watch notes only.",
        )
    points = row["points"]
    title = f"Momentum {label} ({points:+d} points)."
    if row["notes"]:
        title += " " + ", ".join(row["notes"])
    return (label.title() + (f" {points:+d}" if points else ""), label, title)


def why_signal(row):
    latest = row["latest"]
    if latest.get("mechanics_discussion") is True:
        return "Mechanics discussion +4"
    threads = latest.get("threads") if isinstance(latest.get("threads"), int) else 0
    if threads >= 3:
        return f"{threads} independent threads +4"
    ratings = latest.get("public_ratings")
    if isinstance(ratings, int) and ratings >= 50:
        return f"{ratings} listener ratings +3"
    countries = latest.get("chart_countries")
    if isinstance(countries, int) and countries >= 2:
        return f"Charts in {countries} countries +3"
    if latest.get("professional_review") is True:
        return "Professional review +2"
    if latest.get("release_regular") is True:
        return "Regular release cadence +2"
    upvotes = [v for v in latest.get("rec_upvotes", []) if isinstance(v, (int, float)) and not isinstance(v, bool)]
    if upvotes and max(upvotes) >= 25:
        return f"{int(max(upvotes))} upvotes on a rec +2"
    return "Signals still unverified"


def momentum_detail(row):
    label = row["label"]
    count = len(row.get("snapshots") or [])
    if label == "rediscovered":
        return (
            "Rediscovered older show",
            f"First published {short_date(row['show'].get('first_published'))}; more than 24 months "
            "before first seen, so it belongs in watch notes rather than the emerging list.",
        )
    if label == "one-off":
        return (
            "History insufficient",
            f"{count} snapshot saved. Momentum labels unlock after a second weekly snapshot; "
            "do not treat one snapshot as organic growth.",
        )
    notes = "; ".join(row.get("notes") or [])
    text = f"{label.title()} ({row['points']:+d} momentum points)"
    if notes:
        text += f": {notes}"
    return (text, f"{count} snapshots compared.")


def traction_bar(score):
    width = max(0, min(100, round((score / 13) * 100)))
    return (
        f'<span class="traction-meter" aria-hidden="true"><span style="width:{width}%"></span></span>'
    )


def evidence_html(items, notes_id="notes-title"):
    items = items or []
    parts = []
    for item in items:
        if isinstance(item, dict):
            url = item.get("url") or ""
            score = item.get("score")
            if isinstance(score, int):
                score_html = (
                    f'<div class="thread-score" aria-label="{esc(score)} upvotes">'
                    f'{thread_icon("up")}'
                    f'<span class="thread-score-value tabs">{esc(score)}</span>'
                    '<span class="thread-score-unit">pts</span></div>'
                )
            else:
                score_html = '<div class="thread-score"></div>'
            parts.append(
                '<li class="thread-item">'
                + score_html
                + '<div class="thread-main">'
                + f'<p class="thread-source">{thread_icon("source")}<span>{esc(source_label(url))}</span></p>'
                + f'<h5 class="thread-title"><a href="{esc(url)}" target="_blank" rel="noopener noreferrer"><span class="thread-title-text">{esc(item.get("title"))}</span></a></h5>'
                + f'<p class="thread-signal">{thread_icon("signal")}<span>{esc(item.get("signal"))}</span></p>'
                + '</div></li>'
            )
        else:
            parts.append(
                '<li class="thread-item"><div class="thread-score"></div><div class="thread-main">'
                + f'<h5 class="thread-title"><a href="{esc(item)}" target="_blank" rel="noopener noreferrer"><span class="thread-title-text">{esc(item)}</span></a></h5>'
                + '</div></li>'
            )
    if not parts:
        parts.append('<li class="thread-empty">No discussion threads logged yet.</li>')
    return (
        f'<section class="notes" aria-labelledby="{esc(notes_id)}">'
        '<div class="notes-head">'
        f'<h4 id="{esc(notes_id)}" class="notes-title">Discussion threads behind the score</h4>'
        f'<span class="notes-count tabs">{len(items)} threads</span></div>'
        f'<ol class="thread-list">{"".join(parts)}</ol>'
        '</section>'
    )


def follow_links(feed, encoded, site=None, patreon=None, title="", links=None):
    links = links or {}
    buttons = []

    def disabled(icon_name, label, reason):
        return (
            f'<span class="btn is-disabled" role="button" aria-disabled="true" '
            f'title="{esc(reason)}">{icon(icon_name, 16)} {esc(label)}</span>'
        )

    if site:
        buttons.append(
            f'<a class="btn" href="{esc(site)}" target="_blank" rel="noopener noreferrer">{icon("globe", 16)} Website</a>'
        )
    else:
        buttons.append(disabled("globe", "Website", "Website not listed in the feed"))
    if patreon:
        buttons.append(
            f'<a class="btn" href="{esc(patreon)}" target="_blank" rel="noopener noreferrer">{icon("patreon", 16)} Patreon</a>'
        )
    else:
        buttons.append(disabled("patreon", "Patreon", "Patreon link not listed in the feed"))
    apple_direct = links.get("apple_podcasts")
    spotify_direct = links.get("spotify")
    if apple_direct:
        buttons.append(
            f'<a class="btn" href="{esc(apple_direct)}" target="_blank" rel="noopener noreferrer" title="Open {esc(title)} in Apple Podcasts">{icon("apple", 16)} Apple Podcasts</a>'
        )
    elif title:
        buttons.append(
            f'<a class="btn" href="https://podcasts.apple.com/us/search?term={quote(title, safe="")}" target="_blank" rel="noopener noreferrer" title="Search Apple Podcasts for {esc(title)}">{icon("apple", 16)} Apple Podcasts</a>'
        )
    if spotify_direct:
        buttons.append(
            f'<a class="btn" href="{esc(spotify_direct)}" target="_blank" rel="noopener noreferrer" title="Open {esc(title)} on Spotify">{icon("spotify", 16)} Spotify</a>'
        )
    elif title:
        buttons.append(
            f'<a class="btn" href="https://open.spotify.com/search/{quote(title, safe="")}" target="_blank" rel="noopener noreferrer" title="Search Spotify for {esc(title)}">{icon("spotify", 16)} Spotify</a>'
        )
    if feed:
        buttons.extend([
            f'<a class="btn" href="pocketcasts://podcasts/feed?url={esc(encoded)}">{icon("headphones", 16)} Pocket Casts</a>',
            f'<a class="btn" href="https://feedly.com/i/subscription/feed/{esc(encoded)}" target="_blank" rel="noopener noreferrer">{icon("rss", 16)} Feedly</a>',
            f'<a class="btn" href="https://www.inoreader.com/feed/{esc(encoded)}" target="_blank" rel="noopener noreferrer">{icon("rss", 16)} Inoreader</a>',
            f'<button class="btn copy-btn" type="button" data-copy="{esc(feed)}">{icon("copy", 16)} Copy RSS</button>',
            f'<a class="btn quiet" href="{esc(feed)}" target="_blank" rel="noopener noreferrer">{icon("rss", 16)} RSS feed</a>',
        ])
    else:
        buttons.append(disabled("headphones", "Pocket Casts", "RSS feed not verified yet"))
        buttons.append(disabled("rss", "Feedly", "RSS feed not verified yet"))
        buttons.append(disabled("rss", "Inoreader", "RSS feed not verified yet"))
        buttons.append(disabled("copy", "Copy RSS", "RSS feed not verified yet"))
        buttons.append(disabled("rss", "RSS feed", "RSS feed not verified yet"))
    return f'<div class="follow-row">{"".join(buttons)}</div>'


def pace_value(value):
    if value is None:
        return "n/a"
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def pacing_html(info):
    pace = info.get("pacing") or {}
    status = pace.get("status") or "unknown"
    stated = (pace.get("cadence") or "").strip()
    typical = pace.get("median_gap")
    recent = pace.get("recent_gap")
    since = pace.get("days_since")
    latest = pace.get("latest_full")
    episodes = info.get("episodes")
    signals = pace.get("signals") or []

    prose = [f'<strong class="state">{esc(status.title())}</strong>']
    if episodes is not None:
        prose.append(f"{esc(episodes)} full episodes logged")
    if stated:
        prose.append(f"the feed promises {esc(stated)}")
    if latest:
        prose.append(f"last full episode {short_date(latest)}")
    if status == "lapsed":
        limit = max(75, typical * 3) if typical else 90
        prose.append(f"that clears the {pace_value(limit)}-day lapse line, so the run looks stopped or finished")
        if typical and since and since > typical:
            prose.append(f"{round(since / typical, 1)} times its usual gap")
    elif status == "slipping":
        limit = (typical * 2) if typical else 21
        prose.append(f"that passes the {pace_value(limit)}-day slipping line, so the rhythm is drifting")
    elif status == "steady":
        prose.append("the latest gap and time since release sit inside the expected window")
    else:
        prose.append("the feed does not give enough episode dates to judge the rhythm")

    if signals:
        words = ", ".join(s.get("word", "") for s in signals)
        quote = signals[0].get("quote", "")
        prose.append(f'the feed mentions {esc(words)}: “{esc(quote)}”')
    else:
        prose.append("no hiatus or delay language appeared in the feed")
    sentences = [prose[0]] + [part[:1].upper() + part[1:] for part in prose[1:]]

    return f"""
      <div class="pacing {esc(status)}">
        <div class="pacing-head">
          <h4>Cadence &amp; pacing</h4>
          <span class="pace-pill {esc(status)}">{esc(status.title())}</span>
        </div>
        <div class="pace-metrics">
          <div class="pace-metric"><span>Median gap</span><strong class="tabs">{esc(pace_value(typical))}{'d' if typical is not None else ''}</strong></div>
          <div class="pace-metric"><span>Latest gap</span><strong class="tabs">{esc(pace_value(recent))}{'d' if recent is not None else ''}</strong></div>
          <div class="pace-metric"><span>Silent for</span><strong class="tabs">{esc(pace_value(since))}{'d' if since is not None else ''}</strong></div>
        </div>
        <p>{'. '.join(sentences)}.</p>
      </div>"""


def score_breakdown_html(row):
    items = row["breakdown"]
    score = row["score"]
    computed = row["score_computed"]
    if items:
        item_html = "".join(
            f'<li><span class="score-points tabs">+{esc(item["points"])}</span>'
            f'<div><strong>{esc(item["label"])}</strong><span>{esc(item["detail"])}</span></div></li>'
            for item in items
        )
        list_html = f'<ul class="score-list">{item_html}</ul>'
    else:
        list_html = (
            '<p class="score-empty">No scoring signals verified yet. Ratings, charts and reviews '
            'stay unverified until checked.</p>'
        )
    mismatch = ""
    if score != computed:
        mismatch = (
            f'<p class="score-warning">Audit note: stored score is {esc(score)}, while the latest '
            f'snapshot computes {esc(computed)}.</p>'
        )
    return f"""
      <section class="score-card" aria-label="Traction score breakdown">
        <div class="score-head">
          <div>
            <h4>Traction score</h4>
            <p class="score-total"><strong class="tabs">{esc(score)}</strong><span>{esc(row["band"])}</span></p>
          </div>
          <span class="score-band">{esc(row["band"])}</span>
        </div>
        {list_html}
        {mismatch}
        <p class="score-formula">Signals can total 13+; traction is a discovery heuristic, not an audience count.</p>
      </section>"""


def detail_html(row, show_id):
    show = row["show"]
    info = show.get("metadata") or {}
    feed = show.get("feed_url")
    encoded = quote(feed, safe="") if feed else ""
    latest = row["latest"]
    ep = info.get("latest_episode") or {}
    ep_title = ep.get("title") or "No episode listed"
    ep_date = short_date(ep.get("published") or (info.get("pacing") or {}).get("latest_full"))
    site = info.get("site")
    patreon = info.get("patreon")
    links = show.get("links") if isinstance(show.get("links"), dict) else {}
    title = row["title"]

    ratings = latest.get("public_ratings")
    rating_text = "Unverified"
    if isinstance(ratings, int):
        source = latest.get("rating_source")
        rating_text = f"{ratings}" + (f" · {source}" if source else "")
    charts = latest.get("chart_countries")
    chart_text = "Unverified" if not isinstance(charts, int) else f"{charts} countr{'y' if charts == 1 else 'ies'}"

    momentum_title, momentum_text = momentum_detail(row)
    momentum_change, label, _ = momentum_badge(row)
    group, status_text, _ = status_info(row)

    facts = [
        ("Author", esc(info.get("author") or "Unverified")),
        ("Genre", esc(info.get("genre") or "Unverified")),
        ("Language", esc(info.get("language") or "Unverified")),
        ("Show type", esc(info.get("show_type") or "Unverified")),
        ("Episodes", esc(info.get("episodes") if info.get("episodes") is not None else "n/a")),
        ("Bonus items", esc(info.get("bonus_items") if info.get("bonus_items") is not None else "n/a")),
        ("Latest episode", f'{esc(ep_title)}<span class="fact-sub">{esc(ep_date)}</span>'),
        ("First seen", esc(short_date(show.get("first_seen"), str(show.get("first_seen") or "Unverified")))),
        ("First published", esc(short_date(show.get("first_published"), str(show.get("first_published") or "Unverified")))),
        ("Status", esc(status_text)),
        ("Fit", esc(fit_label(show))),
        ("Themes / format", esc(" · ".join(label for label, _ in row["themes"]) or "None")),
        ("Discussion threads", esc(latest.get("threads", 0))),
        ("Independent recs", esc(latest.get("independent_recs", 0))),
        ("Public ratings", esc(rating_text)),
        ("Chart presence", esc(chart_text)),
        ("Momentum history", esc(f"{len(row.get('snapshots') or [])} snapshot(s)")),
    ]
    facts_html = "".join(f'<div><dt>{esc(k)}</dt><dd>{v}</dd></div>' for k, v in facts)

    return f"""
      <div class="detail-inner">
        <p class="full-summary">{esc(info.get("summary") or "No feed summary available.")}</p>
        {score_breakdown_html(row)}
        <div class="history-note">
          <span class="history-icon">{icon("signal", 16)}</span>
          <div><strong>{esc(momentum_title)}</strong><p>{esc(momentum_text)}</p></div>
        </div>
        {pacing_html(info)}
        {evidence_html(show.get("evidence"), "notes-title-" + show_id)}
        <section class="metadata-section" aria-label="Show metadata">
          <h4>Metadata</h4>
          <dl class="facts">{facts_html}</dl>
        </section>
        <h4>Follow</h4>
        {follow_links(feed, encoded, site, patreon, title, links)}
      </div>"""


def card_html(row, show_keys):
    show = row["show"]
    info = show.get("metadata") or {}
    title = row["title"]
    show_id = row["show_id"]
    feed = show.get("feed_url")
    cover = info.get("cover_local") or ""
    all_tags = row["genres"]
    tags = all_tags[:3]
    tag_html = "".join(
        f'<span class="meta-genre">{icon(k, 16)} {esc(label)}</span>' for k, label, _ in tags
    )
    genre_slugs = " ".join(slug for _, _, slug in all_tags)
    visible_themes = row["themes"][:3]
    theme_html = "".join(
        f'<span class="theme-tag">{esc(THEME_SHORT.get(slug, label))}</span>' for label, slug in visible_themes
    )
    if len(row["themes"]) > len(visible_themes):
        theme_html += f'<span class="theme-tag">+{len(row["themes"]) - len(visible_themes)}</span>'
    theme_slugs = " ".join(slug for _, slug in row["themes"])
    ep = info.get("latest_episode") or {}
    ep_title = ep.get("title") or row["hook"] or "No episode listed"
    ep_date = short_date(ep.get("published") or (info.get("pacing") or {}).get("latest_full"))
    latest_iso = iso_date(ep.get("published") or (info.get("pacing") or {}).get("latest_full"))
    group, status_text, status_icon = status_info(row)
    m_text, m_class, m_title = momentum_badge(row)
    score = row["score"]
    band = row["band"]
    fit_slug_value = fit_slug(show)
    loading = "eager" if row["rank"] <= 3 else "lazy"
    kicker = f"{status_text} · {band} · Traction {score}"

    cover_html = (
        f'<img class="cover" src="{esc(cover)}" alt="Cover art for {esc(title)}" '
        f'width="640" height="640" loading="{loading}" decoding="async">'
        if cover
        else f'<div class="cover placeholder" role="img" aria-label="Cover placeholder for {esc(title)}">{esc(monogram(title))}</div>'
    )
    show_keys[show_id] = feed or info.get("site") or title

    tag_rows = []
    alias_text = " ".join(row.get("aliases") or [])
    evidence_titles = " ".join(
        e.get("title", "") for e in (show.get("evidence") or []) if isinstance(e, dict)
    )
    search_blob = " ".join(
        filter(
            None,
            [
                title,
                row["name"],
                alias_text,
                info.get("genre") or "",
                info.get("keywords") or "",
                info.get("summary") or "",
                ep_title,
                show.get("hook") or "",
                fit_label(show),
                " ".join(label for _, label, _ in all_tags),
                " ".join(label for label, _ in row["themes"]),
                evidence_titles,
            ],
        )
    ).lower()

    return f"""
    <article class="show-card" data-show-id="{esc(show_id)}" data-rank="{esc(row['rank'])}" data-group="{esc(group)}" data-status="{esc(show.get('status'))}" data-label="{esc(row['label'])}" data-title="{esc(title)}" data-kicker="{esc(kicker)}" data-genres="{esc(genre_slugs)}" data-themes="{esc(theme_slugs)}" data-fit="{esc(fit_slug_value)}" data-latest="{esc(latest_iso)}" data-score="{esc(score)}" data-momentum="{esc(row['points'])}" data-search="{esc(search_blob)}">
      <div class="cover-wrap">
        {cover_html}
        <span class="rank-badge tabs" aria-label="Discovery rank {esc(row['rank'])}">#{esc(row['rank'])}</span>
        <span class="cover-badge status-{esc(group)}" title="{esc(status_text)}">{icon(status_icon, 15)}<span>{esc(status_text)}</span></span>
      </div>
      <div class="body">
        <div class="meta-row">{tag_html}<span class="tabs episodes">{esc(info.get('episodes', 0))} eps</span></div>
        <h2>{esc(title)}</h2>
        <p class="latest" title="{esc(ep_title)}"><span class="latest-label">Latest</span><span class="latest-title">{esc(ep_title)}</span><span class="latest-date tabs">{esc(ep_date)}</span></p>
        <p class="summary">{esc(info.get('summary') or show.get('hook') or 'No feed summary available.')}</p>
        <div class="theme-row">{theme_html}</div>
        <div class="signal-row">
          <span class="pill momentum-{esc(m_class)}" title="{esc(m_title)}">{esc(m_text)}</span>
          <span class="traction" title="Traction {esc(score)} · {esc(band)}"><strong class="tabs">{esc(score)}</strong>{traction_bar(score)}<span class="traction-band">{esc(band)}</span></span>
        </div>
        <p class="why-line">{icon('signal', 14, 'why-icon')}<span>{esc(why_signal(row))}</span></p>
        <div class="actions">
          <button class="btn follow" type="button" aria-pressed="false">Follow</button>
          <button class="btn detail-open" type="button" data-detail="{esc(show_id)}" aria-haspopup="dialog">Details</button>
          <span class="fit-chip" title="Taste fit">{esc(fit_label(show))}</span>
        </div>
      </div>
      <template id="detail-{esc(show_id)}">{detail_html(row, show_id)}</template>
    </article>"""


def show_rows(state):
    rows = []
    for name, show in state.get("shows", {}).items():
        snapshots = sorted(show.get("snapshots", []), key=lambda s: s.get("date", ""))
        points, label, notes = mom.momentum(snapshots)
        if mom.rediscovered(show):
            label = "rediscovered"
            notes.append("older show, watch only")
        latest = snapshots[-1] if snapshots else {}
        stored_score = show.get("traction", 0)
        computed_score = mom.traction_score(latest)
        row = {
            "name": name,
            "title": (show.get("title_aliases") or [name])[0],
            "aliases": show.get("title_aliases") or [],
            "show": show,
            "latest": latest,
            "points": points,
            "label": label,
            "notes": notes,
            "snapshots": snapshots,
            "breakdown": mom.traction_breakdown(latest),
            "score": stored_score if isinstance(stored_score, int) else computed_score,
            "score_computed": computed_score,
            "band": show.get("band") or "unrated",
            "hook": show.get("hook") or "",
            "genres": [],
            "themes": [],
        }
        info = show.get("metadata") or {}
        classification_text = " ".join(
            filter(
                None,
                [
                    info.get("genre"),
                    info.get("keywords"),
                    show.get("hook"),
                    info.get("summary"),
                ],
            )
        )
        row["genres"] = genres(classification_text)
        row["themes"] = themes(classification_text, info)
        rows.append(row)
    rows.sort(
        key=lambda r: (
            0 if r["show"].get("status") == "surfaced" else 1,
            LABEL_ORDER.get(r["label"], 6),
            -r["score"],
        )
    )
    for rank, row in enumerate(rows, start=1):
        row["rank"] = rank
        row["group"] = status_info(row)[0]
        row["show_id"] = slugify(row["name"])
    return rows


def weekly_stats(state, rows):
    last_run = parse_dt(state.get("last_run"))
    new_count = 0
    score_changes = 0
    thread_changes = 0
    pending = 0
    threads_total = 0
    for row in rows:
        first_seen = parse_dt(row["show"].get("first_seen"))
        if last_run and first_seen:
            days = (last_run.date() - first_seen.date()).days
            if 0 <= days <= 6:
                new_count += 1
        snaps = row["snapshots"]
        if len(snaps) >= 2:
            prev, latest = snaps[-2], snaps[-1]
            if mom.traction_score(prev) != mom.traction_score(latest):
                score_changes += 1
            if (latest.get("threads") or 0) != (prev.get("threads") or 0):
                thread_changes += 1
        else:
            pending += 1
        threads = row["latest"].get("threads")
        if isinstance(threads, int):
            threads_total += threads
    counts = {"surfaced": 0, "watch": 0, "rediscovered": 0}
    for row in rows:
        counts[row["group"]] = counts.get(row["group"], 0) + 1
    return {
        "new": new_count,
        "score_changes": score_changes,
        "thread_changes": thread_changes,
        "pending": pending,
        "threads": threads_total,
        "counts": counts,
    }


def week_strip_html(stats, rows):
    diff = (
        f"{stats['new']} new show{'s' if stats['new'] != 1 else ''} · "
        f"{stats['score_changes']} score change{'s' if stats['score_changes'] != 1 else ''} · "
        f"{stats['thread_changes']} evidence-thread change{'s' if stats['thread_changes'] != 1 else ''}"
    )
    pending_note = (
        f"{stats['pending']} of {len(rows)} shows need one more snapshot before momentum is scored."
        if stats["pending"]
        else "All shows have enough history for momentum scoring."
    )
    return f"""
    <section class="week-strip" aria-label="This scan">
      <div class="week-diff">
        <span class="eyebrow">This scan</span>
        <p><strong>{esc(diff)}</strong></p>
        <p class="week-sub">{esc(pending_note)}</p>
      </div>
      <div class="week-stats">
        <div><strong class="tabs">{len(rows)}</strong><span>tracked</span></div>
        <div><strong class="tabs">{stats['counts']['surfaced']}</strong><span>surfaced</span></div>
        <div><strong class="tabs">{stats['counts']['watch']}</strong><span>watchlist</span></div>
        <div><strong class="tabs">{stats['counts']['rediscovered']}</strong><span>rediscovered</span></div>
        <div><strong class="tabs">{stats['threads']}</strong><span>threads</span></div>
      </div>
    </section>"""


def health_strip_html(meta):
    automation = meta.get("automation_name") or "Audio drama discovery weekly"
    results_to = meta.get("results_to")
    if results_to:
        automation += f" → {results_to}"
    schedule = " · ".join(
        part for part in (meta.get("schedule"), meta.get("timezone")) if part
    ) or "Unverified"
    status = meta.get("last_run_status") or "Unknown"
    if meta.get("enabled") is False:
        status = "Paused"
    last_scan = meta.get("last_scan") or "No scan recorded"
    next_run = meta_time(meta.get("next_run_at"))
    last_run = meta_time(meta.get("last_run_at"))
    return f"""
    <section class="health-strip" aria-label="Automation status">
      <div class="health-item health-wide"><span class="health-label">Automation</span><span class="health-value">{esc(automation)}</span></div>
      <div class="health-item"><span class="health-label">Schedule</span><span class="health-value">{esc(schedule)}</span></div>
      <div class="health-item"><span class="health-label">Last scan</span><span class="health-value">{esc(last_scan)}</span></div>
      <div class="health-item"><span class="health-label">Next run</span><span class="health-value tabs">{esc(next_run)}</span></div>
      <div class="health-item"><span class="health-label">Last run</span><span class="health-value"><span class="status-dot"></span>{esc(status)} <span class="muted">· {esc(last_run)}</span></span></div>
    </section>"""


def manifest_payload():
    return {
        "name": "Drama / Discovery",
        "short_name": "Drama",
        "description": "A local listening catalogue of emerging audio fiction ranked by audience momentum.",
        "start_url": "./index.html",
        "scope": "./",
        "display": "standalone",
        "background_color": "#12110F",
        "theme_color": "#12110F",
        "icons": [
            {
                "src": "drama-icon.svg",
                "sizes": "any",
                "type": "image/svg+xml",
                "purpose": "any maskable",
            }
        ],
    }


ICON_SVG = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 512 512" role="img" aria-label="Drama / Discovery">
  <defs>
    <radialGradient id="icon-bg" cx="28%" cy="18%" r="96%">
      <stop offset="0" stop-color="#2C2115"/>
      <stop offset="1" stop-color="#12110F"/>
    </radialGradient>
  </defs>
  <rect width="512" height="512" rx="112" fill="url(#icon-bg)"/>
  <circle cx="232" cy="232" r="104" fill="none" stroke="#E3A857" stroke-width="26"/>
  <path d="M316 316 L404 404" stroke="#E3A857" stroke-width="34" stroke-linecap="round"/>
  <path d="M200 168 L294 232 L200 296 Z" fill="#F4F0E8" stroke="#F4F0E8" stroke-width="10" stroke-linejoin="round"/>
</svg>
"""

SW_JS = """const CACHE = 'drama-dashboard-v3';
const ASSETS = ['./', './index.html', './podcast-discovery.html', './manifest.json', './drama-icon.svg'];

self.addEventListener('install', (event) => {
  event.waitUntil(
    caches.open(CACHE)
      .then((cache) => cache.addAll(ASSETS))
      .then(() => self.skipWaiting())
  );
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(keys.filter((key) => key !== CACHE).map((key) => caches.delete(key))))
      .then(() => self.clients.claim())
  );
});

self.addEventListener('fetch', (event) => {
  if (event.request.method !== 'GET') return;
  const url = new URL(event.request.url);
  if (url.origin !== self.location.origin) return;

  if (event.request.mode === 'navigate') {
    event.respondWith(
      fetch(event.request)
        .then((response) => {
          const copy = response.clone();
          caches.open(CACHE).then((cache) => cache.put(event.request, copy));
          return response;
        })
        .catch(() => caches.match(event.request).then((hit) => hit || caches.match('./index.html')))
    );
    return;
  }

  event.respondWith(
    caches.match(event.request).then((cached) => {
      const network = fetch(event.request)
        .then((response) => {
          if (response && response.ok) {
            const copy = response.clone();
            caches.open(CACHE).then((cache) => cache.put(event.request, copy));
          }
          return response;
        })
        .catch(() => cached);
      return cached || network;
    })
  );
});
"""


SPRITE = """
<svg aria-hidden="true" style="position:absolute;width:0;height:0;overflow:hidden">
  <symbol id="g-rocket" viewBox="0 0 24 24"><path d="M12 2c3 2 5 6 5 10l-5 3-5-3c0-4 2-8 5-10z"/><circle cx="12" cy="9" r="2"/><path d="m9 15-2 5 5-2 5 2-2-5"/></symbol>
  <symbol id="g-ghost" viewBox="0 0 24 24"><path d="M5 20V10a7 7 0 0 1 14 0v10l-3-2-2 2-2-2-2 2-3-2z"/><circle cx="10" cy="10" r="1"/><circle cx="14" cy="10" r="1"/></symbol>
  <symbol id="g-search" viewBox="0 0 24 24"><circle cx="11" cy="11" r="7"/><path d="M16.5 16.5 21 21"/></symbol>
  <symbol id="g-smile" viewBox="0 0 24 24"><circle cx="12" cy="12" r="9"/><path d="M8 14s1.5 2 4 2 4-2 4-2"/><circle cx="9" cy="9" r="1"/><circle cx="15" cy="9" r="1"/></symbol>
  <symbol id="g-mic" viewBox="0 0 24 24"><rect x="9" y="3" width="6" height="11" rx="3"/><path d="M5 11a7 7 0 0 0 14 0M12 18v3"/></symbol>
  <symbol id="g-spark" viewBox="0 0 24 24"><path d="m12 2 2 6 6 2-6 2-2 6-2-6-6-2 6-2z"/></symbol>
  <symbol id="g-book" viewBox="0 0 24 24"><path d="M4 5h6a2 2 0 0 1 2 2v12a2 2 0 0 0-2-2H4zM20 5h-6a2 2 0 0 0-2 2v12a2 2 0 0 1 2-2h6z"/></symbol>
  <symbol id="g-rss" viewBox="0 0 24 24"><path d="M5 12a7 7 0 0 1 7 7M5 5a14 14 0 0 1 14 14"/><circle cx="6" cy="18" r="1"/></symbol>
  <symbol id="g-surfaced" viewBox="0 0 24 24"><path d="m12 3 2.6 5.6 6.1.8-4.5 4.2 1.2 6-5.4-3-5.4 3 1.2-6L3.3 9.4l6.1-.8z"/></symbol>
  <symbol id="g-watch" viewBox="0 0 24 24"><path d="M2 12s3.5-6 10-6 10 6 10 6-3.5 6-10 6-10-6-10-6z"/><circle cx="12" cy="12" r="3"/></symbol>
  <symbol id="g-rediscovered" viewBox="0 0 24 24"><path d="M3 12a9 9 0 1 0 3-6.7M3 4v5h5"/><path d="M12 7v5l3 2"/></symbol>
  <symbol id="g-up" viewBox="0 0 24 24"><path d="M12 19V5m-6 6 6-6 6 6"/></symbol>
  <symbol id="g-source" viewBox="0 0 24 24"><path d="M9 15 15 9 M10 9h5v5"/></symbol>
  <symbol id="g-signal" viewBox="0 0 24 24"><path d="M4 12h3l2-5 3 10 3-7 2 2h3"/></symbol>
  <symbol id="g-sun" viewBox="0 0 24 24"><circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/></symbol>
  <symbol id="g-moon" viewBox="0 0 24 24"><path d="M20 15.5A8.5 8.5 0 0 1 8.5 4 8.5 8.5 0 1 0 20 15.5z"/></symbol>
  <symbol id="g-globe" viewBox="0 0 24 24"><circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3c3 3 3 15 0 18M12 3c-3 3-3 15 0 18"/></symbol>
  <symbol id="g-patreon" viewBox="0 0 24 24"><path d="M8 4v16M15.5 4.5a5.5 5.5 0 1 0 0 11 5.5 5.5 0 0 0 0-11z"/></symbol>
  <symbol id="g-apple" viewBox="0 0 24 24"><path d="M15.5 7.5c-1.2 0-2.2.8-3 .8-.8 0-1.8-.8-3-.8-2.2 0-4.5 1.8-4.5 5.5 0 2.5 1.3 5.8 3.2 5.8 1.3 0 1.9-.9 3.3-.9 1.4 0 1.9.9 3.3.9 2 0 3.2-3.1 3.2-4.2-2.1-.9-2.5-4.1-.4-5.4-.7-1.1-1.5-1.7-2.1-1.7zM12 7.4c.1-1.7 1.3-3.1 2.9-3.4.1 1.8-1.2 3.3-2.9 3.4z"/></symbol>
  <symbol id="g-spotify" viewBox="0 0 24 24"><circle cx="12" cy="12" r="9"/><path d="M7.8 9.3c2.8-.8 6-.5 8.6 1M8.3 12.3c2.3-.6 4.9-.3 7 .8M8.9 15.1c1.7-.4 3.5-.2 5.1.7"/></symbol>
  <symbol id="g-headphones" viewBox="0 0 24 24"><path d="M4 14v-2a8 8 0 0 1 16 0v2"/><rect x="4" y="13" width="3.5" height="6" rx="1.5"/><rect x="16.5" y="13" width="3.5" height="6" rx="1.5"/></symbol>
  <symbol id="g-copy" viewBox="0 0 24 24"><rect x="8" y="8" width="11" height="12" rx="2"/><path d="M16 8V6a2 2 0 0 0-2-2H6a2 2 0 0 0-2 2v9a2 2 0 0 0 2 2h2"/></symbol>
  <symbol id="g-dice" viewBox="0 0 24 24"><path d="m12 2 8.5 5v10L12 22l-8.5-5V7z"/><path d="M12 2v20M3.5 7 12 12l8.5-5M3.5 17 12 12l8.5 5"/></symbol>
</svg>
"""

CSS = r"""
:root {
  color-scheme: dark;
  --bg:#12110F; --surface:#1A1917; --surface-2:#22201D; --surface-3:#2A2723;
  --line:rgba(244,240,232,.12); --line-strong:rgba(244,240,232,.22);
  --text:#F4F0E8; --muted:#B3AAA0; --faint:#897F74;
  --accent:#E3A857; --accent-soft:rgba(227,168,87,.14); --on-accent:#14120F;
  --focus:#F0C687; --good:#9BC48B; --warn:#E3A857; --old:#C2B7A8;
  --overlay:rgba(18,17,15,.88); --overlay-text:#F4F0E8;
  --radius-card:16px; --radius-control:10px; --radius-panel:20px;
  --space:4px; --gap:20px;
  font-family:ui-sans-serif,system-ui,-apple-system,"Segoe UI",sans-serif;
}
html[data-theme="light"] {
  color-scheme: light;
  --bg:#F6F1E7; --surface:#FFFDF8; --surface-2:#F0E8DA; --surface-3:#E8DDCA;
  --line:rgba(48,35,18,.14); --line-strong:rgba(48,35,18,.25);
  --text:#211C15; --muted:#6B6256; --faint:#8A7F70;
  --accent:#9A5D16; --accent-soft:rgba(154,93,22,.12); --on-accent:#FFF9EE;
  --focus:#8A4F0E; --good:#4C7A3E; --warn:#9A5D16; --old:#6D6357;
  --overlay:rgba(18,17,15,.86); --overlay-text:#F4F0E8;
}
*,*::before,*::after { box-sizing:border-box; }
[hidden] { display:none !important; }
body { margin:0; background:var(--bg); color:var(--text); }
img { display:block; max-width:100%; }
button,input,select { font:inherit; }
button { cursor:pointer; }
a { color:inherit; }
kbd { font:inherit; font-size:11px; line-height:1; padding:3px 6px; border:1px solid var(--line-strong); border-radius:5px; color:var(--muted); background:var(--surface-2); }
.genre-icon,.thread-icon,.why-icon,.theme-icon { stroke:currentColor; fill:none; stroke-width:1.6; stroke-linecap:round; stroke-linejoin:round; flex:none; }
.shell { max-width:1440px; margin:0 auto; padding:0 32px 72px; }
.topbar { position:sticky; top:0; z-index:20; display:flex; align-items:center; gap:14px; min-height:64px; padding:10px 0; background:var(--bg); background:color-mix(in srgb, var(--bg) 94%, transparent); border-bottom:1px solid var(--line); backdrop-filter:blur(10px); }
.wordmark { display:flex; align-items:center; gap:10px; margin:0; font-size:16px; font-weight:650; letter-spacing:.01em; white-space:nowrap; }
.wordmark .dot { color:var(--accent); }
.brand-mark { width:24px; height:24px; border:1px solid var(--accent); border-radius:50%; display:grid; place-items:center; color:var(--accent); font-size:11px; }
.search { flex:1; max-width:560px; display:flex; align-items:center; gap:9px; background:var(--surface); border:1px solid var(--line); border-radius:var(--radius-control); padding:0 12px; min-height:44px; color:var(--muted); }
.search:focus-within { border-color:var(--accent); }
.search input { flex:1; min-width:0; background:none; border:0; outline:0; color:var(--text); }
.search input::placeholder { color:var(--faint); }
.top-controls { display:flex; align-items:center; gap:10px; margin-left:auto; }
.sort-select { display:flex; align-items:center; gap:8px; color:var(--muted); font-size:13px; }
select { height:44px; min-height:44px; background:var(--surface); color:var(--text); border:1px solid var(--line); border-radius:var(--radius-control); padding:0 12px; line-height:1.2; }
.sort-select select { height:44px; min-height:44px; }
.icon-btn { width:44px; height:44px; display:grid; place-items:center; border:1px solid var(--line); border-radius:var(--radius-control); background:var(--surface); color:var(--muted); }
.icon-btn:hover { color:var(--text); border-color:var(--accent); }
.theme-icon { display:none; width:18px; height:18px; }
html[data-theme="dark"] .theme-sun, html:not([data-theme]) .theme-sun { display:block; }
html[data-theme="light"] .theme-moon { display:block; }
.eyebrow { display:inline-block; color:var(--accent); font-size:11px; font-weight:700; letter-spacing:.12em; text-transform:uppercase; }
.health-strip { display:grid; grid-template-columns:minmax(220px,1.5fr) repeat(4,minmax(0,1fr)); gap:1px; background:var(--line); border:1px solid var(--line); border-radius:var(--radius-card); overflow:hidden; margin:34px 0 14px; }
.health-item { background:var(--surface); padding:11px 14px; display:flex; flex-direction:column; gap:3px; min-width:0; }
.health-label { color:var(--faint); font-size:11px; font-weight:650; letter-spacing:.08em; text-transform:uppercase; }
.health-value { font-size:13px; line-height:1.4; overflow-wrap:anywhere; }
.status-dot { display:inline-block; width:7px; height:7px; border-radius:50%; background:var(--good); margin-right:6px; vertical-align:1px; box-shadow:0 0 0 3px color-mix(in srgb, var(--good) 18%, transparent); }
.muted { color:var(--muted); }
.week-strip { display:flex; align-items:center; gap:24px; flex-wrap:wrap; background:var(--surface); border:1px solid var(--line); border-radius:var(--radius-card); padding:16px 18px; margin-bottom:0; }
.week-diff { flex:1; min-width:250px; }
.week-diff p { margin:4px 0 0; font-size:14px; }
.week-sub { color:var(--muted); font-size:12.5px !important; }
.week-stats { display:flex; flex-wrap:wrap; gap:22px; }
.week-stats div { display:flex; flex-direction:column; gap:1px; min-width:58px; }
.week-stats strong { font-size:24px; line-height:1.1; font-variant-numeric:tabular-nums; }
.week-stats span { color:var(--muted); font-size:11.5px; text-transform:uppercase; letter-spacing:.07em; }
.filters { display:flex; flex-direction:column; gap:14px; margin:24px 0; }
.filter-line { display:flex; flex-direction:column; gap:10px; min-width:0; }
.chip-row { display:flex; align-items:center; gap:10px; min-width:0; }
.chip-group { flex:1 1 auto; min-width:0; display:flex; flex-wrap:nowrap; align-items:center; gap:7px; overflow-x:auto; overscroll-behavior-x:contain; scrollbar-width:none; -ms-overflow-style:none; padding:2px 0; }
.chip-group::-webkit-scrollbar { display:none; }
.chip-group.fade-left { -webkit-mask-image:linear-gradient(to right,transparent 0,#000 26px,#000 100%); mask-image:linear-gradient(to right,transparent 0,#000 26px,#000 100%); }
.chip-group.fade-right { -webkit-mask-image:linear-gradient(to right,#000 0,#000 calc(100% - 26px),transparent 100%); mask-image:linear-gradient(to right,#000 0,#000 calc(100% - 26px),transparent 100%); }
.chip-group.fade-left.fade-right { -webkit-mask-image:linear-gradient(to right,transparent 0,#000 26px,#000 calc(100% - 26px),transparent 100%); mask-image:linear-gradient(to right,transparent 0,#000 26px,#000 calc(100% - 26px),transparent 100%); }
.chip-label { flex:none; width:46px; color:var(--faint); font-size:11px; font-weight:700; letter-spacing:.1em; text-transform:uppercase; }
.chip,.tab-chip { flex:none; white-space:nowrap; min-height:36px; padding:6px 12px; background:var(--surface); border:1px solid var(--line); border-radius:var(--radius-control); color:var(--muted); font-size:13px; display:inline-flex; align-items:center; gap:6px; }
.chip:hover,.tab-chip:hover { color:var(--text); border-color:var(--line-strong); }
.chip[aria-pressed="true"] { background:var(--accent); border-color:var(--accent); color:var(--on-accent); font-weight:650; }
.chip:disabled,.tab-chip:disabled { opacity:.38; cursor:not-allowed; }
.chip:disabled:hover,.tab-chip:disabled:hover { color:var(--muted); border-color:var(--line); }
.chip .count,.tab-chip .count { opacity:.75; font-variant-numeric:tabular-nums; }
.toolbar-row { display:flex; align-items:center; justify-content:space-between; gap:14px; flex-wrap:wrap; border-top:1px solid var(--line); padding-top:14px; }
.status-tabs { display:flex; flex-wrap:wrap; gap:7px; }
.tab-chip { border-radius:999px; min-height:38px; padding:7px 14px; }
.tab-chip[aria-pressed="true"] { background:var(--surface-2); border-color:var(--accent); color:var(--text); font-weight:650; box-shadow:inset 0 0 0 1px var(--accent); }
.toolbar-meta { display:flex; align-items:center; gap:10px; flex-wrap:wrap; margin-left:auto; }
.result-count { color:var(--muted); font-size:13px; font-variant-numeric:tabular-nums; }
.active-summary { color:var(--muted); font-size:12.5px; }
.text-btn { border:0; background:none; color:var(--accent); font-size:13px; padding:5px 2px; text-decoration:underline; text-underline-offset:3px; }
.text-btn:hover { color:var(--text); }
.show-section { margin-top:26px; }
.show-section[hidden] { display:none; }
.section-head { display:flex; align-items:flex-end; justify-content:space-between; gap:16px; margin-bottom:14px; padding-bottom:10px; border-bottom:1px solid var(--line); }
.section-head h2 { margin:0; font-size:22px; letter-spacing:-.02em; }
.section-head p { margin:4px 0 0; color:var(--muted); font-size:13px; }
.section-count { color:var(--muted); font-size:13px; font-variant-numeric:tabular-nums; white-space:nowrap; }
.grid { display:grid; grid-template-columns:repeat(auto-fill,minmax(min(100%,18rem),1fr)); gap:var(--gap); align-items:stretch; }
.show-card { container-type:inline-size; height:100%; display:flex; flex-direction:column; background:var(--surface); border:1px solid var(--line); border-radius:var(--radius-card); overflow:hidden; cursor:pointer; }
.show-card[hidden] { display:none; }
.cover-wrap { position:relative; aspect-ratio:1; width:100%; background:var(--surface-2); overflow:hidden; }
.cover-wrap::after { content:""; position:absolute; inset:0; border:2px solid transparent; border-top-color:var(--accent); opacity:0; pointer-events:none; }
.show-card[data-followed="true"] .cover-wrap::after { opacity:1; }
.cover { width:100%; height:100%; object-fit:cover; }
.cover.placeholder { display:grid; place-items:center; color:var(--muted); font-size:40px; font-weight:750; letter-spacing:.06em; }
.rank-badge { position:absolute; top:10px; left:10px; min-width:34px; height:28px; padding:0 8px; display:inline-flex; align-items:center; justify-content:center; border-radius:999px; background:var(--overlay); color:var(--overlay-text); font-size:12px; font-weight:700; border:1px solid rgba(244,240,232,.22); }
.cover-badge { position:absolute; top:10px; right:10px; height:28px; padding:0 9px; display:inline-flex; align-items:center; gap:5px; border-radius:999px; background:var(--overlay); color:var(--overlay-text); font-size:11px; font-weight:650; letter-spacing:.02em; border:1px solid rgba(244,240,232,.22); }
.cover-badge .genre-icon { width:14px; height:14px; }
.cover-badge.status-surfaced { color:#F0C687; }
.cover-badge.status-rediscovered { color:#D7CEC2; }
.body { padding:18px 20px 20px; display:flex; flex-direction:column; gap:8px; flex:1; }
.meta-row { display:flex; align-items:center; gap:8px; flex-wrap:nowrap; overflow:hidden; color:var(--muted); font-size:12.5px; height:20px; }
.meta-genre { display:inline-flex; align-items:center; gap:6px; flex:none; }
.episodes { margin-left:auto; flex:none; }
.tabs { font-variant-numeric:tabular-nums; }
.show-card h2 { font-size:21px; line-height:1.2; height:1.2em; margin:2px 0 0; letter-spacing:-.02em; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
.latest { display:flex; align-items:baseline; gap:7px; margin:0; color:var(--muted); font-size:12.5px; min-width:0; }
.latest-label { color:var(--faint); font-size:10px; font-weight:700; text-transform:uppercase; letter-spacing:.08em; flex:none; }
.latest-title { overflow:hidden; text-overflow:ellipsis; white-space:nowrap; min-width:0; }
.latest-date { margin-left:auto; color:var(--faint); white-space:nowrap; font-size:11.5px; }
.summary { color:var(--muted); font-size:14px; line-height:1.5; height:4.5em; margin:0; display:-webkit-box; -webkit-line-clamp:3; -webkit-box-orient:vertical; overflow:hidden; }
.signal-row { display:flex; align-items:center; gap:8px; flex-wrap:nowrap; overflow:hidden; height:26px; margin-top:2px; }
.pill { display:inline-flex; align-items:center; min-height:24px; padding:2px 8px; border-radius:999px; font-size:11px; font-weight:650; border:1px solid var(--line); background:var(--surface-2); color:var(--muted); white-space:nowrap; flex:none; }
.pill.momentum-accelerating { color:var(--good); border-color:color-mix(in srgb, var(--good) 45%, var(--line)); }
.pill.momentum-steady { color:var(--accent); border-color:color-mix(in srgb, var(--accent) 45%, var(--line)); }
.pill.momentum-pending { color:var(--faint); }
.pill.momentum-old { color:var(--old); }
.traction { display:inline-flex; align-items:center; gap:6px; color:var(--muted); font-size:11px; min-width:0; flex:1; overflow:hidden; }
.traction strong { color:var(--text); font-size:13px; }
.traction-meter { width:44px; height:5px; border-radius:999px; background:var(--surface-3); overflow:hidden; flex:none; }
.traction-meter > span { display:block; height:100%; background:var(--accent); border-radius:inherit; }
.traction-band { overflow:hidden; text-overflow:ellipsis; white-space:nowrap; min-width:0; }
.theme-row { display:flex; flex-wrap:nowrap; gap:5px; height:22px; overflow:hidden; }
.theme-tag { display:inline-flex; align-items:center; flex:none; font-size:10.5px; color:var(--muted); border:1px solid var(--line); border-radius:999px; padding:2px 7px; background:var(--surface-2); white-space:nowrap; }
.why-line { display:flex; align-items:center; gap:6px; margin:0; color:var(--faint); font-size:12px; height:18px; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
.why-line > span { overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
.why-icon { width:14px; height:14px; color:var(--accent); }
.actions { margin-top:auto; display:flex; align-items:center; gap:8px; padding-top:8px; flex-wrap:wrap; }
.btn { min-height:42px; display:inline-flex; align-items:center; gap:8px; border:1px solid var(--line); border-radius:var(--radius-control); background:var(--surface-2); color:var(--text); padding:8px 13px; font-size:13.5px; text-decoration:none; }
.btn:hover { border-color:var(--accent); }
.btn.follow[aria-pressed="true"] { background:var(--accent); border-color:var(--accent); color:var(--on-accent); font-weight:650; }
.btn.quiet { color:var(--muted); }
.btn.is-disabled,.btn[aria-disabled="true"],.btn:disabled { opacity:.42; cursor:not-allowed; background:var(--surface-2); border-color:var(--line); color:var(--muted); }
.btn.is-disabled:hover,.btn[aria-disabled="true"]:hover { border-color:var(--line); }
.fit-chip { margin-left:auto; color:var(--faint); font-size:11px; border-top:1px dashed var(--line); padding-top:2px; }
.detail-dialog { width:min(800px,calc(100% - 28px)); max-height:88vh; padding:0; border:1px solid var(--line); border-radius:var(--radius-panel); background:var(--surface); color:var(--text); }
.detail-dialog::backdrop { background:rgba(8,8,7,.74); }
.detail-dialog[open] { display:flex; flex-direction:column; }
.dialog-head { position:sticky; top:0; z-index:2; display:flex; align-items:flex-start; justify-content:space-between; gap:14px; padding:16px 22px; background:var(--surface); border-bottom:1px solid var(--line); }
.dialog-head h2 { margin:0; font-size:24px; letter-spacing:-.02em; }
.dialog-kicker { margin:3px 0 0; color:var(--muted); font-size:12px; min-height:16px; }
.dialog-body { padding:22px; overflow:auto; }
.detail-inner { font-size:14px; }
.full-summary { margin:0 0 14px; color:var(--text); line-height:1.6; }
.score-card { border:1px solid var(--line); border-radius:var(--radius-control); background:var(--surface-2); padding:14px 16px; margin:0 0 14px; }
.score-head { display:flex; justify-content:space-between; gap:12px; align-items:flex-start; }
.score-head h4 { margin:0 0 4px; font-size:12px; text-transform:uppercase; letter-spacing:.08em; color:var(--faint); }
.score-total { margin:0; display:flex; align-items:baseline; gap:10px; flex-wrap:wrap; }
.score-total strong { width:38px; flex:none; text-align:center; font-size:28px; line-height:1; }
.score-total span { color:var(--text); font-size:13px; }
.score-band { color:var(--accent); border:1px solid color-mix(in srgb, var(--accent) 40%, var(--line)); border-radius:999px; padding:4px 9px; font-size:11px; text-align:right; }
.score-list { list-style:none; padding:0; margin:12px 0 0; display:grid; gap:8px; }
.score-list li { display:grid; grid-template-columns:38px minmax(0,1fr); gap:10px; align-items:start; padding-top:8px; border-top:1px solid var(--line); }
.score-points { color:var(--good); font-weight:750; font-size:14px; text-align:center; }
.score-list strong { display:block; font-size:13px; }
.score-list span:not(.score-points) { display:block; color:var(--muted); font-size:12px; margin-top:2px; }
.score-empty { margin:12px 0 0; padding-top:10px; border-top:1px solid var(--line); color:var(--muted); font-size:13px; }
.score-warning { margin:10px 0 0; padding:8px 10px; border-radius:8px; background:var(--accent-soft); color:var(--accent); font-size:12px; }
.score-formula { margin:10px 0 0; color:var(--faint); font-size:11.5px; }
.history-note { display:grid; grid-template-columns:38px minmax(0,1fr); gap:10px; align-items:start; padding:11px 16px; border:1px dashed var(--line-strong); border-radius:var(--radius-control); margin:0 0 14px; color:var(--muted); }
.history-note strong { display:block; color:var(--text); font-size:13px; }
.history-note p { margin:3px 0 0; font-size:12.5px; line-height:1.45; }
.history-icon { display:flex; align-items:center; justify-content:center; color:var(--accent); min-height:20px; }
.pacing { border:1px solid var(--line); border-radius:var(--radius-control); background:var(--surface-2); padding:14px 16px; margin:14px 0; }
.pacing-head { display:flex; justify-content:space-between; align-items:center; gap:10px; margin:0 0 10px; }
.pacing h4 { margin:0; font-size:13px; }
.pace-pill { font-size:11px; font-weight:650; border-radius:999px; padding:3px 8px; border:1px solid var(--line); color:var(--muted); }
.pace-pill.steady { color:var(--good); border-color:color-mix(in srgb, var(--good) 40%, var(--line)); }
.pace-pill.slipping { color:var(--warn); border-color:color-mix(in srgb, var(--warn) 40%, var(--line)); }
.pace-pill.lapsed { color:var(--old); }
.pace-metrics { display:grid; grid-template-columns:repeat(3,minmax(0,1fr)); gap:8px; margin-bottom:10px; }
.pace-metric { display:flex; flex-direction:column; gap:2px; padding:8px 10px; background:var(--surface); border:1px solid var(--line); border-radius:8px; }
.pace-metric span { color:var(--faint); font-size:11px; }
.pace-metric strong { font-size:15px; }
.pacing p { margin:0; font-size:13px; line-height:1.6; color:var(--muted); }
.pacing .state { color:var(--text); }
.pacing.slipping .state { color:var(--accent); }
.pacing.lapsed .state { color:var(--muted); }
.metadata-section { margin-top:22px; }
.metadata-section h4 { margin:0 0 8px; font-size:13px; }
.facts { display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); gap:8px 14px; margin:0; }
.facts div { border-top:1px solid var(--line); padding-top:6px; min-width:0; }
.facts dt { color:var(--faint); font-size:11.5px; }
.facts dd { margin:2px 0 0; font-size:13px; overflow-wrap:anywhere; }
.fact-sub { display:block; color:var(--muted); font-size:11.5px; margin-top:2px; }
.sources { display:flex; flex-wrap:wrap; gap:12px; margin:16px 0 0; font-size:13px; }
.sources a { color:var(--accent); }
.detail-inner > h4 { margin:16px 0 8px; font-size:13px; }
.notes { margin-top:24px; }
.notes-head { display:flex; align-items:baseline; justify-content:space-between; gap:12px; margin:0 0 4px; }
.notes-title { margin:0; font-size:13px; line-height:20px; font-weight:650; }
.notes-count { color:var(--muted); font-size:12px; line-height:20px; }
.thread-list { list-style:none; margin:0; padding:0; }
.thread-item { display:grid; grid-template-columns:56px minmax(0,1fr); gap:16px; align-items:center; padding:14px 0; border-top:1px solid var(--line); position:relative; isolation:isolate; }
.thread-item:first-child { padding-top:8px; }
.thread-empty { padding:14px 0; border-top:1px solid var(--line); color:var(--muted); font-size:13px; }
.thread-item:hover,.thread-item:focus-within { background:var(--surface-2); }
.thread-score { display:flex; flex-direction:column; align-items:center; justify-content:center; gap:1px; color:var(--accent); }
.thread-score-value { font-size:18px; font-weight:600; line-height:24px; }
.thread-score-unit { color:var(--muted); font-size:11px; font-weight:500; line-height:16px; }
.thread-main { display:grid; row-gap:4px; align-content:center; min-width:0; }
.thread-source { display:flex; align-items:center; gap:8px; margin:0; color:var(--muted); font-size:12px; font-weight:500; line-height:16px; }
.thread-title { margin:0; font-size:16px; font-weight:600; line-height:24px; display:block; overflow:visible; }
.thread-title a { display:block; color:var(--text); text-decoration:none; }
.thread-title-text { display:-webkit-box; -webkit-line-clamp:2; -webkit-box-orient:vertical; overflow:hidden; }
.thread-title a:hover { color:var(--accent); text-decoration:underline; text-underline-offset:3px; }
.thread-title a:focus-visible { outline:2px solid var(--focus); outline-offset:3px; border-radius:2px; }
.thread-signal { display:flex; align-items:center; gap:8px; margin:0; color:var(--muted); font-size:12.5px; font-weight:400; line-height:20px; }
.follow-row { display:flex; flex-wrap:wrap; gap:8px; }
.follow-row .btn { min-height:38px; padding:6px 10px; font-size:12.5px; }
.follow-row .genre-icon { width:16px; height:16px; }
.follow-note { margin:8px 0 0; font-size:12.5px; }
.empty { display:block; padding:44px; text-align:center; color:var(--muted); border:1px dashed var(--line); border-radius:var(--radius-panel); margin-top:24px; }
.empty .btn { margin-top:12px; }
.footer { color:var(--faint); font-size:12.5px; line-height:1.6; margin-top:36px; border-top:1px solid var(--line); padding-top:18px; }
.toast { position:fixed; left:50%; bottom:22px; transform:translateX(-50%) translateY(12px); max-width:calc(100% - 32px); padding:10px 14px; border-radius:999px; background:var(--text); color:var(--bg); font-size:13px; font-weight:600; opacity:0; pointer-events:none; transition:opacity 160ms ease,transform 160ms ease; z-index:50; }
.toast.show { opacity:1; transform:translateX(-50%) translateY(0); }
.noscript { margin:16px 0; padding:12px 14px; border:1px solid var(--line); border-radius:var(--radius-control); color:var(--muted); font-size:13px; }
:focus-visible { outline:2px solid var(--focus); outline-offset:2px; }
@media (max-width:900px) {
  .health-strip { grid-template-columns:repeat(2,minmax(0,1fr)); }
  .health-wide { grid-column:1 / -1; }
  .week-strip { align-items:flex-start; }
}
@media (max-width:720px) {
  .shell { padding:0 18px 56px; }
  .topbar { flex-wrap:wrap; gap:10px; }
  .search { max-width:none; order:3; flex-basis:100%; }
  .top-controls { margin-left:auto; }
  .filter-line { gap:12px; }
  .grid { gap:14px; }
  .section-head { align-items:flex-start; flex-direction:column; gap:4px; }
  .dialog-body { padding:16px; }
  .dialog-head { padding:14px 16px; }
  .facts { grid-template-columns:1fr; }
  .pace-metrics { grid-template-columns:1fr; }
}
@media (max-width:420px) {
  .shell { padding:0 12px 48px; }
  .brand-text { display:none; }
  .chip,.tab-chip { min-height:34px; padding:5px 9px; font-size:12px; }
  .week-stats { gap:14px; }
  .dialog-head h2 { font-size:20px; }
}
@container (max-width:320px) {
  .traction-band { max-width:90px; }
}
@media (prefers-reduced-motion:no-preference) {
  .show-card { transition:transform 180ms ease-out,border-color 180ms ease-out; }
  .show-card:hover { transform:translateY(-2px); border-color:rgba(227,168,87,.45); }
  .cover { transition:transform 180ms ease-out; }
  .show-card:hover .cover { transform:scale(1.015); }
  .chip,.tab-chip { transition:background-color 140ms ease-out,color 140ms ease-out,border-color 140ms ease-out; }
  .thread-item { transition:background-color 140ms ease-out; }
}
@media (prefers-reduced-motion:reduce) { .show-card,.cover,.chip,.tab-chip,.thread-item,.toast { transition:none; transform:none; } }
"""

JS_TEMPLATE = r"""
(function () {
  var KEY = 'drama-discovery:followed:v1';
  var THEME_KEY = 'orbit:theme';
  var SHOWS = __SHOWS__;
  var cards = Array.prototype.slice.call(document.querySelectorAll('.show-card'));
  var sections = Array.prototype.slice.call(document.querySelectorAll('.show-section'));
  var search = document.getElementById('search');
  var sort = document.getElementById('sort');
  var empty = document.getElementById('empty');
  var followedCount = document.getElementById('followed-count');
  var followedChip = document.getElementById('followed-chip');
  var resultCount = document.getElementById('result-count');
  var activeSummary = document.getElementById('active-summary');
  var clearButton = document.getElementById('clear-filters');
  var toastEl = document.getElementById('toast');
  var cardById = {};
  cards.forEach(function (card) { cardById[card.dataset.showId] = card; });
  var selection = { genre: new Set(), theme: new Set(), fit: new Set() };
  var status = 'all', followedOnly = false, query = '';
  var genreChips = Array.prototype.slice.call(document.querySelectorAll('[data-genre-filter]'));
  var themeChips = Array.prototype.slice.call(document.querySelectorAll('[data-theme-filter]'));
  var fitChips = Array.prototype.slice.call(document.querySelectorAll('[data-fit-filter]'));
  var statusChips = Array.prototype.slice.call(document.querySelectorAll('[data-status-filter]'));
  function fitPills(value) {
    if (value === 'both') return ['competence', 'mystery-box', 'both'];
    if (value === 'competence' || value === 'mystery-box') return [value];
    return [];
  }
  cards.forEach(function (card) {
    card._genres = (card.dataset.genres || '').split(' ').filter(Boolean);
    card._themes = (card.dataset.themes || '').split(' ').filter(Boolean);
    card._fits = fitPills(card.dataset.fit);
    card._hay = card.dataset.search + ' ' + card.textContent.toLowerCase();
  });
  var followed;
  try { followed = new Set(JSON.parse(localStorage.getItem(KEY) || '[]')); }
  catch (e) { followed = new Set(); }

  function persist() { try { localStorage.setItem(KEY, JSON.stringify(Array.from(followed))); } catch (e) {} }
  var toastTimer = null;
  function showToast(message) {
    if (!toastEl) return;
    toastEl.textContent = message;
    toastEl.classList.add('show');
    clearTimeout(toastTimer);
    toastTimer = setTimeout(function () { toastEl.classList.remove('show'); }, 1600);
  }

  function paintFollows() {
    cards.forEach(function (card) {
      var on = followed.has(SHOWS[card.dataset.showId]);
      card.dataset.followed = String(on);
      var btn = card.querySelector('.follow');
      btn.setAttribute('aria-pressed', on ? 'true' : 'false');
      btn.textContent = on ? 'Following' : 'Follow';
    });
    followedCount.textContent = String(followed.size);
    followedChip.setAttribute('aria-pressed', followedOnly ? 'true' : 'false');
  }
  cards.forEach(function (card) {
    card.querySelector('.follow').addEventListener('click', function (e) {
      e.stopPropagation();
      var key = SHOWS[card.dataset.showId];
      var adding = !followed.has(key);
      if (adding) { followed.add(key); } else { followed.delete(key); }
      persist(); paintFollows(); apply();
      showToast(card.dataset.title + (adding ? ' followed' : ' removed from follows'));
    });
  });

  document.addEventListener('click', function (e) {
    var btn = e.target.closest ? e.target.closest('[data-copy]') : null;
    if (!btn) return;
    var feed = btn.getAttribute('data-copy');
    var done = function () {
      var original = btn.textContent;
      btn.textContent = 'Copied';
      showToast('RSS feed copied');
      setTimeout(function () { btn.textContent = original; }, 1500);
    };
    var fallback = function (text, cb) {
      var t = document.createElement('textarea');
      t.value = text; document.body.appendChild(t); t.select();
      try { document.execCommand('copy'); cb(); } catch (err) {}
      document.body.removeChild(t);
    };
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(feed).then(done, function () { fallback(feed, done); });
    } else { fallback(feed, done); }
  });

  function passes(card, skip) {
    if (skip !== 'status' && status !== 'all' && card.dataset.group !== status) return false;
    if (skip !== 'genre' && selection.genre.size && !card._genres.some(function (g) { return selection.genre.has(g); })) return false;
    if (skip !== 'theme' && selection.theme.size && !card._themes.some(function (t) { return selection.theme.has(t); })) return false;
    if (skip !== 'fit' && selection.fit.size && !card._fits.some(function (f) { return selection.fit.has(f); })) return false;
    if (followedOnly && card.dataset.followed !== 'true') return false;
    if (query && card._hay.indexOf(query) < 0) return false;
    return true;
  }
  function labelsFor(chips, attr, set) {
    var labels = [];
    chips.forEach(function (chip) {
      if (set.has(chip.getAttribute(attr))) labels.push(chip.getAttribute('data-label') || chip.textContent.trim());
    });
    return labels;
  }
  function activeParts() {
    var parts = [];
    if (status !== 'all') parts.push(status === 'watch' ? 'Watchlist' : status.charAt(0).toUpperCase() + status.slice(1));
    labelsFor(genreChips, 'data-genre-filter', selection.genre).forEach(function (l) { parts.push(l); });
    labelsFor(themeChips, 'data-theme-filter', selection.theme).forEach(function (l) { parts.push(l); });
    labelsFor(fitChips, 'data-fit-filter', selection.fit).forEach(function (l) { parts.push(l); });
    if (followedOnly) parts.push('Following');
    var typed = (search.value || '').trim();
    if (typed) parts.push('“' + typed + '”');
    return parts;
  }
  function recount(skip, chips, attr, rowKey, hit) {
    var set = rowKey ? selection[rowKey] : null;
    var counts = {};
    var base = 0;
    cards.forEach(function (card) {
      if (!passes(card, skip)) return;
      base++;
      hit(card).forEach(function (value) { counts[value] = (counts[value] || 0) + 1; });
    });
    chips.forEach(function (chip) {
      var value = chip.getAttribute(attr);
      var n = value === 'all' ? base : (counts[value] || 0);
      var selected = set
        ? (value === 'all' ? set.size === 0 : set.has(value))
        : (value === 'all' ? status === 'all' : status === value);
      var count = chip.querySelector('.count');
      if (count) count.textContent = String(n);
      chip.setAttribute('aria-pressed', selected ? 'true' : 'false');
      chip.classList.toggle('is-empty', n === 0);
      chip.disabled = set ? (n === 0 && !selected) : false;
    });
  }
  function recountChips() {
    recount('genre', genreChips, 'data-genre-filter', 'genre', function (card) { return card._genres; });
    recount('theme', themeChips, 'data-theme-filter', 'theme', function (card) { return card._themes; });
    recount('fit', fitChips, 'data-fit-filter', 'fit', function (card) { return card._fits; });
    recount('status', statusChips, 'data-status-filter', null, function (card) { return [card.dataset.group]; });
  }
  function apply() {
    query = (search.value || '').toLowerCase().trim();
    var visibleTotal = 0;
    var visibleByGroup = {};
    cards.forEach(function (card) {
      var show = passes(card, null);
      card.hidden = !show;
      if (show) {
        visibleTotal++;
        var group = card.dataset.group;
        visibleByGroup[group] = (visibleByGroup[group] || 0) + 1;
      }
    });
    sections.forEach(function (section) {
      var group = section.dataset.section;
      var visible = visibleByGroup[group] || 0;
      section.hidden = !(status === 'all' || status === group) || visible === 0;
      var count = section.querySelector('[data-section-count]');
      if (count) count.textContent = String(visible) + (visible === 1 ? ' show' : ' shows');
    });
    empty.hidden = visibleTotal !== 0;
    resultCount.textContent = visibleTotal === cards.length
      ? cards.length + ' shows'
      : visibleTotal + ' of ' + cards.length + ' shows';
    recountChips();
    var parts = activeParts();
    activeSummary.hidden = parts.length === 0;
    activeSummary.textContent = parts.length ? 'Showing ' + parts.join(' · ') : '';
    clearButton.hidden = parts.length === 0;
    paintAllFades();
  }

  function compareCards(mode) {
    return function (a, b) {
      var rankA = Number(a.dataset.rank), rankB = Number(b.dataset.rank);
      if (mode === 'title') return a.dataset.title.localeCompare(b.dataset.title) || rankA - rankB;
      if (mode === 'score') return Number(b.dataset.score) - Number(a.dataset.score) || rankA - rankB;
      if (mode === 'momentum') return Number(b.dataset.momentum) - Number(a.dataset.momentum) || Number(b.dataset.score) - Number(a.dataset.score) || rankA - rankB;
      if (mode === 'latest') {
        var db = b.dataset.latest || '', da = a.dataset.latest || '';
        return (db < da ? -1 : db > da ? 1 : 0) || rankA - rankB;
      }
      return rankA - rankB;
    };
  }
  function sortCards() {
    var mode = sort.value;
    Array.prototype.slice.call(document.querySelectorAll('[data-grid]')).forEach(function (grid) {
      var sorted = Array.prototype.slice.call(grid.querySelectorAll('.show-card')).sort(compareCards(mode));
      sorted.forEach(function (card) { grid.appendChild(card); });
    });
  }
  function wireToggle(chips, attr, rowKey) {
    chips.forEach(function (chip) {
      chip.addEventListener('click', function () {
        var value = chip.getAttribute(attr);
        var set = selection[rowKey];
        if (value === 'all') set.clear();
        else if (set.has(value)) set.delete(value);
        else set.add(value);
        apply();
      });
    });
  }
  wireToggle(genreChips, 'data-genre-filter', 'genre');
  wireToggle(themeChips, 'data-theme-filter', 'theme');
  wireToggle(fitChips, 'data-fit-filter', 'fit');
  statusChips.forEach(function (chip) {
    chip.addEventListener('click', function () {
      status = chip.getAttribute('data-status-filter');
      apply();
    });
  });
  followedChip.addEventListener('click', function () { followedOnly = !followedOnly; paintFollows(); apply(); });
  search.addEventListener('input', apply);
  sort.addEventListener('change', function () { sortCards(); apply(); });
  function clearFilters() {
    search.value = '';
    selection.genre.clear(); selection.theme.clear(); selection.fit.clear();
    status = 'all'; followedOnly = false;
    paintFollows(); apply();
  }
  var scrollers = Array.prototype.slice.call(document.querySelectorAll('.filters .chip-group'));
  function paintFade(el) {
    var left = el.scrollLeft > 1;
    var right = el.scrollLeft + el.clientWidth < el.scrollWidth - 1;
    el.classList.toggle('fade-left', left);
    el.classList.toggle('fade-right', right);
  }
  function paintAllFades() { scrollers.forEach(paintFade); }
  scrollers.forEach(function (el) {
    el.addEventListener('scroll', function () { paintFade(el); }, { passive: true });
    el.addEventListener('wheel', function (e) {
      if (el.scrollWidth <= el.clientWidth) return;
      var delta = Math.abs(e.deltaY) >= Math.abs(e.deltaX) ? e.deltaY : e.deltaX;
      if (delta === 0) return;
      var atStart = el.scrollLeft <= 0;
      var atEnd = el.scrollLeft + el.clientWidth >= el.scrollWidth - 1;
      if ((delta < 0 && atStart) || (delta > 0 && atEnd)) return;
      el.scrollLeft += delta;
      e.preventDefault();
    }, { passive: false });
  });
  window.addEventListener('resize', paintAllFades);
  if (window.ResizeObserver) new ResizeObserver(paintAllFades).observe(document.querySelector('.filters'));
  clearButton.addEventListener('click', clearFilters);
  var emptyClear = document.getElementById('empty-clear');
  if (emptyClear) emptyClear.addEventListener('click', clearFilters);
  document.addEventListener('keydown', function (e) {
    if (e.key === '/' && !/INPUT|TEXTAREA|SELECT/.test(document.activeElement.tagName)) { e.preventDefault(); search.focus(); }
    if (e.key === 'Escape' && document.activeElement === search) { search.value = ''; apply(); search.blur(); }
  });

  var dialog = document.getElementById('detail-dialog');
  var dialogTitle = document.getElementById('dialog-title');
  var dialogKicker = document.getElementById('dialog-kicker');
  var dialogBody = document.getElementById('dialog-body');
  var lastOpener = null;
  function idFromHash() {
    var match = (location.hash || '').match(/^#show=(.+)$/);
    if (!match) return null;
    try { return decodeURIComponent(match[1]); } catch (e) { return match[1]; }
  }
  function setHash(id) {
    if (!id || !history.replaceState) return;
    try { history.replaceState(null, '', '#show=' + encodeURIComponent(id)); }
    catch (e) { location.hash = 'show=' + encodeURIComponent(id); }
  }
  function clearHash() {
    if (!location.hash || !history.replaceState) return;
    try { history.replaceState(null, '', location.pathname + location.search); } catch (e) {}
  }
  function openDetail(id, holder, fromHash) {
    var tpl = document.getElementById('detail-' + id);
    var card = cardById[id];
    if (!tpl || !card) return;
    if (dialog.open) { try { dialog.close(); } catch (e) {} }
    dialogTitle.textContent = card.dataset.title;
    dialogKicker.textContent = card.dataset.kicker || '';
    dialogBody.textContent = '';
    dialogBody.appendChild(tpl.content.cloneNode(true));
    dialogBody.scrollTop = 0;
    lastOpener = holder || card.querySelector('.detail-open') || card;
    if (typeof dialog.showModal === 'function') { dialog.showModal(); }
    else { dialog.setAttribute('open', ''); }
    if (!fromHash) setHash(id);
  }
  function closeDetail() {
    if (dialog.open) {
      if (typeof dialog.close === 'function') dialog.close();
      else { dialog.removeAttribute('open'); dialog.dispatchEvent(new Event('close')); }
    }
  }
  document.querySelectorAll('.detail-open').forEach(function (btn) {
    btn.addEventListener('click', function (e) {
      e.stopPropagation();
      openDetail(btn.getAttribute('data-detail'), btn, false);
    });
  });
  cards.forEach(function (card) {
    card.addEventListener('click', function (e) {
      if (e.target.closest('button, a, input, select, textarea')) return;
      openDetail(card.dataset.showId, card.querySelector('.detail-open') || card, false);
    });
    card.addEventListener('keydown', function (e) {
      if (e.key === 'Enter' && e.target === card) {
        openDetail(card.dataset.showId, card.querySelector('.detail-open') || card, false);
      }
    });
  });
  document.getElementById('dialog-close').addEventListener('click', closeDetail);
  dialog.addEventListener('click', function (e) {
    if (e.target === dialog) closeDetail();
  });
  dialog.addEventListener('close', function () {
    clearHash();
    if (lastOpener && typeof lastOpener.focus === 'function') lastOpener.focus();
    lastOpener = null;
  });
  window.addEventListener('hashchange', function () {
    var id = idFromHash();
    if (id) {
      if (!dialog.open) openDetail(id, null, true);
    } else if (dialog.open) {
      closeDetail();
    }
  });

  var root = document.documentElement;
  var themeBtn = document.getElementById('theme-toggle');
  function systemTheme() {
    return (window.matchMedia && window.matchMedia('(prefers-color-scheme: light)').matches) ? 'light' : 'dark';
  }
  function effectiveTheme() { return root.dataset.theme || systemTheme(); }
  function paintTheme() {
    var theme = effectiveTheme();
    root.dataset.theme = theme;
    var label = theme === 'light' ? 'Switch to dark theme' : 'Switch to light theme';
    themeBtn.setAttribute('aria-label', label);
    themeBtn.setAttribute('title', label);
  }
  themeBtn.addEventListener('click', function () {
    var next = effectiveTheme() === 'dark' ? 'light' : 'dark';
    root.dataset.theme = next;
    try { localStorage.setItem(THEME_KEY, next); } catch (e) {}
    paintTheme();
  });
  paintTheme();

  if ('serviceWorker' in navigator && location.protocol !== 'file:') {
    window.addEventListener('load', function () {
      navigator.serviceWorker.register('./sw.js').catch(function () {});
    });
  }

  sortCards(); paintFollows(); apply();
  var initialId = idFromHash();
  if (initialId) openDetail(initialId, null, true);
})();
"""


PAGE_TEMPLATE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Drama / Discovery</title>
<meta name="description" content="Emerging audio fiction ranked by audience momentum.">
<meta name="theme-color" content="#12110F">
<link rel="manifest" href="manifest.json">
<link rel="icon" href="drama-icon.svg" type="image/svg+xml">
<script>(function(){try{var t=localStorage.getItem('orbit:theme');if(t==='light'||t==='dark')document.documentElement.dataset.theme=t;}catch(e){}})();</script>
<style>__CSS__</style>
</head>
<body>
__SPRITE__
<div class="shell">
  <header class="topbar">
    <h1 class="wordmark"><span class="brand-mark">D</span><span class="brand-text">Drama <span class="dot">/</span> Discovery</span></h1>
    <label class="search">__SEARCH_ICON__<input id="search" type="search" aria-label="Search shows" placeholder="Search title, alias, topic, episode…" autocomplete="off"><kbd>/</kbd></label>
    <div class="top-controls">
      <div class="sort-select"><label for="sort">Sort</label><select id="sort"><option value="rank">Discovery rank</option><option value="momentum">Momentum</option><option value="score">Traction</option><option value="latest">Latest episode</option><option value="title">Title A to Z</option></select></div>
      <button class="icon-btn" id="theme-toggle" type="button" aria-label="Switch to light theme" title="Switch theme"><svg class="theme-icon theme-sun" width="18" height="18" aria-hidden="true"><use href="#g-sun"></use></svg><svg class="theme-icon theme-moon" width="18" height="18" aria-hidden="true"><use href="#g-moon"></use></svg></button>
    </div>
  </header>
  <div class="filters">
    <div class="filter-line">
      <div class="chip-row"><span class="chip-label">Genre</span><div class="chip-group" role="group" aria-label="Filter by genre">__GENRE_CHIPS__</div></div>
      <div class="chip-row"><span class="chip-label">Fit</span><div class="chip-group" role="group" aria-label="Filter by taste fit">__FIT_CHIPS__</div></div>
      <div class="chip-row"><span class="chip-label">Format</span><div class="chip-group" role="group" aria-label="Filter by theme or format">__THEME_CHIPS__</div></div>
    </div>
    <div class="toolbar-row">
      <div class="status-tabs" role="group" aria-label="Filter by status">__STATUS_TABS__</div>
      <div class="toolbar-meta">
        <span class="result-count" id="result-count">__TOTAL__ shows</span>
        <span class="active-summary" id="active-summary" hidden></span>
        <button class="text-btn" id="clear-filters" type="button" hidden>Clear filters</button>
        <button class="chip" id="followed-chip" type="button" aria-pressed="false">Following <span class="count tabs" id="followed-count">0</span></button>
      </div>
    </div>
  </div>
  <noscript><p class="noscript">JavaScript adds live search, filters, sorting, theme, offline caching and detail dialogs. The full catalogue below still reads without it.</p></noscript>
  <main id="catalog">__SECTIONS__</main>
  <div class="empty" id="empty" hidden><p>No shows match those filters yet. Try another genre, fit or search term.</p><button class="btn" id="empty-clear" type="button">Clear all filters</button></div>
  __HEALTH__
  __WEEK__
  <dialog class="detail-dialog" id="detail-dialog" aria-labelledby="dialog-title">
    <div class="dialog-head">
      <div><p class="dialog-kicker" id="dialog-kicker"></p><h2 id="dialog-title">Details</h2></div>
      <button class="btn" id="dialog-close" type="button" aria-label="Close details">Close</button>
    </div>
    <div class="dialog-body" id="dialog-body"></div>
  </dialog>
  <footer class="footer">Drama / Discovery is your personal listening shelf. Follows and theme stay in this browser. Evidence snapshots stay local; nothing is published, and the service listens only on loopback.</footer>
</div>
<div class="toast" id="toast" role="status" aria-live="polite"></div>
<script>__SCRIPT__</script>
</body>
</html>
"""


def render(state, meta, output):
    rows = show_rows(state)
    show_keys = {}
    cards_by_group = {"surfaced": [], "watch": [], "rediscovered": []}
    for row in rows:
        cards_by_group[row["group"]].append(card_html(row, show_keys))

    stats = weekly_stats(state, rows)

    genre_counts = {slug: 0 for slug, _ in GENRE_CATALOG}
    for row in rows:
        for _, _, slug in row["genres"]:
            if slug in genre_counts:
                genre_counts[slug] += 1
    genre_chips = f'<button class="chip" type="button" data-genre-filter="all" data-label="All genres" aria-pressed="true">All genres <span class="count tabs">{len(rows)}</span></button>'
    for slug, label in GENRE_CATALOG:
        count = genre_counts.get(slug, 0)
        disabled = " disabled" if count == 0 else ""
        genre_chips += (
            f'<button class="chip{" is-empty" if count == 0 else ""}" type="button" data-genre-filter="{esc(slug)}" data-label="{esc(label)}" '
            f'aria-pressed="false"{disabled}>{esc(label)} <span class="count tabs">{count}</span></button>'
        )

    theme_counts = {slug: 0 for slug, _ in THEME_CATALOG}
    for row in rows:
        for _, slug in row["themes"]:
            if slug in theme_counts:
                theme_counts[slug] += 1
    theme_chips = f'<button class="chip" type="button" data-theme-filter="all" data-label="Any format" aria-pressed="true">Any format <span class="count tabs">{len(rows)}</span></button>'
    for slug, label in THEME_CATALOG:
        count = theme_counts.get(slug, 0)
        disabled = " disabled" if count == 0 else ""
        theme_chips += (
            f'<button class="chip{" is-empty" if count == 0 else ""}" type="button" data-theme-filter="{esc(slug)}" data-label="{esc(label)}" '
            f'aria-pressed="false"{disabled}>{esc(label)} <span class="count tabs">{count}</span></button>'
        )

    fit_values = [fit_slug(row["show"]) for row in rows]
    comp_count = sum(1 for v in fit_values if v in ("competence", "both"))
    mystery_count = sum(1 for v in fit_values if v in ("mystery-box", "both"))
    both_count = sum(1 for v in fit_values if v == "both")
    fit_chips = (
        f'<button class="chip" type="button" data-fit-filter="all" data-label="Any fit" aria-pressed="true">Any fit <span class="count tabs">{len(rows)}</span></button>'
        f'<button class="chip" type="button" data-fit-filter="competence" data-label="Competence" aria-pressed="false">Competence <span class="count tabs">{comp_count}</span></button>'
        f'<button class="chip" type="button" data-fit-filter="mystery-box" data-label="Mystery box" aria-pressed="false">Mystery box <span class="count tabs">{mystery_count}</span></button>'
        f'<button class="chip" type="button" data-fit-filter="both" data-label="Both" aria-pressed="false">Both <span class="count tabs">{both_count}</span></button>'
    )

    counts = stats["counts"]
    status_tabs = (
        f'<button class="tab-chip" type="button" data-status-filter="all" aria-pressed="true">All shows <span class="count tabs">{len(rows)}</span></button>'
        f'<button class="tab-chip" type="button" data-status-filter="surfaced" aria-pressed="false">Surfaced <span class="count tabs">{counts["surfaced"]}</span></button>'
        f'<button class="tab-chip" type="button" data-status-filter="watch" aria-pressed="false">Watchlist <span class="count tabs">{counts["watch"]}</span></button>'
        f'<button class="tab-chip" type="button" data-status-filter="rediscovered" aria-pressed="false">Rediscovered <span class="count tabs">{counts["rediscovered"]}</span></button>'
    )

    def section(group, title, subtitle):
        cards = cards_by_group[group]
        if not cards:
            return ""
        return f'''
    <section class="show-section" data-section="{group}">
      <div class="section-head">
        <div><h2>{esc(title)}</h2><p>{esc(subtitle)}</p></div>
        <span class="section-count" data-section-count>{len(cards)} show{'s' if len(cards) != 1 else ''}</span>
      </div>
      <div class="grid" data-grid="{group}">{''.join(cards)}</div>
    </section>'''

    sections = (
        section("surfaced", "Surfaced", "Evidence cleared the bar — start here.")
        + section("watch", "Watchlist", "Fits the taste; traction or history is still building.")
        + section("rediscovered", "Rediscovered", "Older shows that surfaced again — watch notes only.")
    )

    script = JS_TEMPLATE.replace("__SHOWS__", json.dumps(show_keys, ensure_ascii=False))
    page = PAGE_TEMPLATE
    replacements = {
        "__CSS__": CSS,
        "__SPRITE__": SPRITE,
        "__SEARCH_ICON__": icon("search", 18),
        "__HEALTH__": health_strip_html(meta),
        "__WEEK__": week_strip_html(stats, rows),
        "__GENRE_CHIPS__": genre_chips,
        "__THEME_CHIPS__": theme_chips,
        "__FIT_CHIPS__": fit_chips,
        "__STATUS_TABS__": status_tabs,
        "__TOTAL__": str(len(rows)),
        "__SECTIONS__": sections,
        "__SCRIPT__": script,
    }
    for key, value in replacements.items():
        page = page.replace(key, value)
    page = "\n".join(line.rstrip() for line in page.splitlines()) + "\n"

    paths.write_text(output, page)
    paths.write_text(output.parent / "index.html", page)
    paths.write_text(output.parent / "manifest.json", json.dumps(manifest_payload(), ensure_ascii=False, indent=2) + "\n")
    paths.write_text(output.parent / "drama-icon.svg", ICON_SVG)
    stale_icon = output.parent / "orbit-icon.svg"
    if stale_icon.exists():
        stale_icon.unlink()
    paths.write_text(output.parent / "sw.js", SW_JS)
    return output


def main():
    parser = argparse.ArgumentParser(description="Render the podcast discovery service.")
    parser.add_argument("--state", default=str(DEFAULT_STATE))
    parser.add_argument("--meta", default=str(DEFAULT_META))
    parser.add_argument("--out", default=str(DEFAULT_OUT))
    args = parser.parse_args()

    state = json.loads(Path(args.state).read_text(encoding="utf-8"))
    meta = live_cron(json.loads(Path(args.meta).read_text(encoding="utf-8")))
    path = render(state, meta, Path(args.out))
    print(path)


if __name__ == "__main__":
    main()
