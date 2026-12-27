"""Arithmetic check on saved discovery snapshots. Read-only."""

import argparse
import json
from datetime import date
from pathlib import Path

import paths

DEFAULT = paths.STATE


def is_num(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def label_for(points, snapshots):
    if len(snapshots) < 2:
        return "one-off"
    if points >= 5:
        return "accelerating"
    if points >= 1:
        return "steady"
    threads = [s["threads"] for s in snapshots if is_num(s.get("threads"))]
    if threads and threads[-1] < max(threads):
        return "cooling"
    return "flat"


def momentum(snapshots):
    points = 0
    notes = []

    ratings = [s["public_ratings"] for s in snapshots if is_num(s.get("public_ratings"))]
    if len(ratings) >= 2 and ratings[0] >= 10 and ratings[-1] >= ratings[0] * 3:
        points += 3
        notes.append(f"ratings {ratings[0]} to {ratings[-1]}")

    threads = [s["threads"] for s in snapshots if is_num(s.get("threads"))]
    if len(threads) >= 2 and threads[-1] - threads[0] >= 2:
        points += 3
        notes.append(f"threads {threads[0]} to {threads[-1]}")
    elif len(threads) >= 3 and threads[-1] > threads[-2] > threads[-3]:
        points += 3
        notes.append(f"threads {threads[-3]} to {threads[-2]} to {threads[-1]}")

    averages = []
    for snapshot in snapshots:
        upvotes = [v for v in snapshot.get("rec_upvotes", []) if is_num(v)]
        if upvotes:
            averages.append(sum(upvotes) / len(upvotes))
    if len(averages) >= 2 and averages[-1] > averages[-2]:
        points += 2
        notes.append("upvotes rising")

    charts = [s["chart_countries"] for s in snapshots if is_num(s.get("chart_countries"))]
    if len(charts) >= 2 and charts[-1] >= 2 and charts[-2] >= 2:
        points += 2
        notes.append("charts persistent")

    if len(threads) >= 3 and threads[0] >= threads[-1] + 2 and threads[1] <= threads[0]:
        points -= 2
        notes.append("launch spike")

    return points, label_for(points, snapshots), notes


def rediscovered(show):
    published = show.get("first_published")
    seen = show.get("first_seen")
    if not published or not seen:
        return False
    try:
        return (date.fromisoformat(seen) - date.fromisoformat(published)).days > 730
    except ValueError:
        return False


def traction_breakdown(snapshot):
    """Return the skill's traction modifiers for one snapshot as a list."""
    snapshot = snapshot or {}
    items = []

    def number(value):
        return value if is_num(value) else 0

    if number(snapshot.get("threads")) >= 3:
        items.append({
            "label": "Independent recommendations in 3+ threads",
            "points": 4,
            "detail": f'{int(number(snapshot.get("threads")))} distinct threads',
        })
    if snapshot.get("mechanics_discussion") is True:
        items.append({
            "label": "Plot, theories or mechanics discussion",
            "points": 4,
            "detail": "listeners building timelines, theories or solving the world",
        })
    ratings = snapshot.get("public_ratings")
    if is_num(ratings) and ratings >= 50:
        items.append({
            "label": "50+ public listener ratings",
            "points": 3,
            "detail": f"{int(ratings)} verified ratings",
        })
    countries = snapshot.get("chart_countries")
    if is_num(countries) and countries >= 2:
        items.append({
            "label": "Chart appearance in multiple countries",
            "points": 3,
            "detail": f"{int(countries)} countries",
        })
    if snapshot.get("professional_review") is True:
        items.append({
            "label": "Independent professional review",
            "points": 2,
            "detail": "verified review",
        })
    if snapshot.get("release_regular") is True:
        items.append({
            "label": "Consistent release schedule",
            "points": 2,
            "detail": "regular cadence in feed",
        })
    upvotes = [v for v in snapshot.get("rec_upvotes", []) if is_num(v)]
    peak = max(upvotes) if upvotes else 0
    if peak >= 25:
        items.append({
            "label": "25+ upvotes on an independent recommendation",
            "points": 2,
            "detail": f"{int(peak)} upvotes peak",
        })
    return items


def traction_score(snapshot):
    return sum(item["points"] for item in traction_breakdown(snapshot))


def main():
    parser = argparse.ArgumentParser(description="Report audience momentum from saved snapshots.")
    parser.add_argument("--state", default=str(DEFAULT), help="path to discovery_state.json")
    parser.add_argument(
        "--audit",
        action="store_true",
        help="compare stored traction scores with the score computed from the latest snapshot",
    )
    args = parser.parse_args()

    path = Path(args.state)
    data = json.loads(path.read_text(encoding="utf-8"))
    shows = data.get("shows")
    if shows is None:
        if "seen" in data:
            print("Old seen schema. Migrate before scoring; history is insufficient.")
        else:
            print("No shows found in state file.")
        return 1

    if args.audit:
        mismatches = 0
        print(f"{'SHOW':<28}{'STORED':>7}{'COMPUTED':>9}  STATUS")
        for name, show in shows.items():
            snapshots = sorted(show.get("snapshots", []), key=lambda s: s.get("date", ""))
            latest = snapshots[-1] if snapshots else {}
            computed = traction_score(latest)
            stored = show.get("traction")
            ok = stored == computed
            if not ok:
                mismatches += 1
            print(f"{name[:27]:<28}{str(stored):>7}{computed:>9}  {'ok' if ok else 'MISMATCH'}")
        if mismatches:
            print(f"{mismatches} traction mismatch(es); synchronize via the skill scripts.")
            return 1
        print("All traction scores match their latest snapshot.")
        return 0

    print(f"{'SHOW':<28}{'LABEL':<14}{'MOM':>4}  TRACTION  NOTE")
    for name, show in shows.items():
        snapshots = sorted(show.get("snapshots", []), key=lambda s: s.get("date", ""))
        points, label, notes = momentum(snapshots)
        if rediscovered(show):
            label = "rediscovered"
            notes.append("older show, watch only")
        if not snapshots:
            notes.append("no snapshots")
        latest = snapshots[-1] if snapshots else {}
        computed = traction_score(latest)
        stored = show.get("traction")
        traction_note = str(stored) if stored == computed else f"{stored} (snapshot={computed})"
        note = ", ".join(notes) if notes else f"{len(snapshots)} snapshot(s), history insufficient"
        print(f"{name[:27]:<28}{label:<14}{points:>4}  {traction_note:<10}{note}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
