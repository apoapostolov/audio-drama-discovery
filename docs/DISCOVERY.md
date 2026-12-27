# The discovery routine

The weekly scan behind Drama / Discovery. It is written for an AI agent that has read-only Reddit tools and a
browser/search tool, but a patient person can follow it by hand. Output is a short digest and an updated
`discovery_state.json`; then the renderer rebuilds the page.

The critical metric is **audience momentum**, not absolute popularity. A verified climb from 10 to 40 public ratings
over four weeks outranks an established show sitting flat at 2,000. Without history this is just a release directory,
so snapshots are mandatory.

## Taste filter

Rank candidates by fit to these themes, in this order:

1. **High competence**: an expert at a concrete job (radio operator, researcher, investigator, analyst, engineer),
   with procedural detail and decisions that matter.
2. **Mystery box**: serialized unexplained phenomena, causal puzzles, an internally consistent supernatural or sci-fi
   system, a slow reveal.
3. **Supporting tastes**: weird sci-fi, bizarro, comedy/parody, sci-fi and fantasy. Fantasy is an accepted genre. RPG
   shows are acceptable only when they are drama or solo RPG; exclude actual-play recordings.

A show with traction but no fit signal goes in a one-line watch note, not the main list. Do not pad the digest with
generic horror or romance. Swap this filter for your own if you like — the scoring does not depend on it.

The dashboard keeps the expanded genre/theme taxonomy: genres Sci-fi, Fantasy, Horror, Weird, Supernatural, Mystery,
Conspiracy, Post-apocalyptic, Bizarro, Historical, Drama, Crime, Thriller, Comedy, RPG; format/themes Procedural /
Investigation, Station / Lab / Institution, Found-audio / Epistolary / Mockumentary, Serialized, Anthology, RPG drama /
Solo RPG. Actual play is always excluded from RPG classification; zero-count categories stay visible as disabled
filter chips.

## Weekly scan

Use your agent's read-only Reddit tools (for example the `reddit_*` MCP tools). No login and no writes.

1. Top posts of the month on `r/audiodrama`, 25–50 posts.
2. New and rising posts on `r/audiodrama`, 25–50.
3. If the feed is thin, repeat the listings on `r/audiofiction` or `r/podcasts`.
4. Read the comments on recommendation threads — "unknown", "favorite of the year", "hooked you", the weekly
   discussion thread — plus any candidate post with real discussion. Trace a show name across separate threads. Count
   distinct threads, not mentions.
5. The End's weekly post in r/audiodrama new lists newly catalogued shows and binge-ready seasons. Mine it for new
   titles and release cadence.
6. For the top two or three candidates, check Podchaser, The End, Audio Drama Directory, Audio Drama Debut, Great Pods,
   or Rephonic for public rating counts and the earliest episode date.

## Historical record

Every run appends one snapshot per tracked show to `shows[key].snapshots` in `discovery_state.json`. Record these
fields:

- `date`: the run date.
- `threads`: distinct Reddit threads with an independent mention.
- `independent_recs`: independent recommendations, excluding creators and publishers.
- `rec_upvotes`: array of scores on those recommendations.
- `public_ratings`: integer only when verified from a public source, otherwise null.
- `rating_source`: source name or null.
- `chart_countries`: count only when verified, null when not checked.
- `mechanics_discussion`, `release_regular`, `professional_review`: booleans.

Store `first_published` (earliest episode or launch date) on the show, not the snapshot. Never fill an unverified field
with a guess. Record null and say unverified in the digest.

## Scoring

Compute a traction score from the latest snapshot using these weights. They are a discovery heuristic, not validated
industry benchmarks.

| Signal | Points |
| --- | --- |
| Unsolicited recommendation in three separate Reddit threads | +4 |
| Listeners discussing plot, theories, characters or the rules of the world | +4 |
| At least 50 public listener ratings | +3 |
| Chart appearance in multiple countries | +3 |
| Independent professional review | +2 |
| Consistent episode release schedule | +2 |
| At least 25 upvotes on an independent recommendation | +2 |
| Creator announcement alone | 0 |

Count a recommendation only when its author is not the creator or a publisher account. A creator's own episode
announcement earns 0 even with upvotes. Count mechanics discussion separately from recommending: building timelines,
explaining anomalies, debating character decisions, or competing interpretations earns +4 on its own and is the
strongest signal of genuine audience investment.

Traction bands: 0–3 obscure, 4–7 emerging, 8–12 emerging cult favourite, 13 or more strong candidate.

### Momentum points

Compute from snapshots, not from the latest post alone. Add only when history exists.

| Signal | Points |
| --- | --- |
| Verified public ratings grew at least 3x across two or more snapshots, baseline 10 or more | +3 |
| Independent recommendation threads rose in each of the last two comparisons, or by at least two over four weeks | +3 |
| Independent recommendation upvotes per snapshot rose across consecutive snapshots | +2 |
| Multiple-country chart presence persisted across two consecutive snapshots | +2 |
| Launch publicity: a large first snapshot spike with flat or falling independent recs in both later snapshots | -2 |

Labels: `accelerating` at 5 or more, `steady` at 1–4, `cooling` at 0 or less with the latest thread count below its
peak, `flat` at 0 or less otherwise, `one-off` with fewer than two snapshots. Say that history is insufficient for a
one-off; do not call it organic growth. An established show with 2,000 flat ratings earns no momentum points.

A show whose `first_published` is more than 24 months before `first_seen` is `rediscovered`. Put it in watch notes,
never the emerging list, whatever its score.

Check the arithmetic:

```bash
python3 scripts/momentum.py
python3 scripts/momentum.py --audit
```

The helper is an arithmetic check on saved snapshots. `--audit` compares each stored traction score with the score
computed from its latest snapshot using the weights above and exits non-zero on a mismatch. It does not replace
reading the threads or judging fit.

## Dedupe

Key by RSS feed URL when available, with normalized title as fallback. Store `title_aliases` when one feed appears
under more than one name; update the alias instead of creating a new show. Track `first_seen` from the first snapshot.

Load state before scoring. Skip a show already surfaced unless its momentum label improved or its traction score
crossed into a higher band. After the digest, write back `last_run` and each show's `feed_url`, `first_seen`,
`first_published`, `status`, and append this week's snapshot. Prune snapshots and shows older than eight weeks, but
keep each show's first snapshot so growth stays measurable.

If the state file has the old `seen` shape, convert each entry into `shows`, create one snapshot from its stored
score, set momentum to `one-off`, and state that history is insufficient. Do not invent past values.

## Dashboard and deep metadata

Everything lives in this repo and resolves relative to it through `scripts/paths.py`, so the same checkout runs on
Windows, macOS and Linux.

The dashboard is served at `http://127.0.0.1:10000/` by the hidden loopback server `scripts/dashboard_hidden.pyw`.
Manage it with:

```bash
python3 scripts/dashboard_ctl.py start|stop|restart|status|serve|logs|install|uninstall
```

`install` registers login persistence for the current checkout: on macOS a LaunchAgent
(`~/Library/LaunchAgents/com.drama.discovery-dashboard.plist`) with `KeepAlive`; on Windows a Startup entry plus a
per-minute Scheduled Task that runs `scripts/dashboard_watchdog.py`. The watchdog re-checks port 10000 and restarts the
server through the same controller, so a silent process exit heals within a minute. The renderer writes both
`dashboard/podcast-discovery.html` and `dashboard/index.html`, plus the PWA files `dashboard/manifest.json`,
`dashboard/sw.js` and `dashboard/drama-icon.svg`.

The page is a listening catalogue: cards grouped into Surfaced, Watchlist and Rediscovered, with live search, faceted
Genre/Fit/Format filter rows, sorting (Discovery rank by default), momentum and traction badges, follow state in local
storage, a health strip driven by `dashboard_meta.json`, and a weekly diff strip. Clicking a card opens a dialog with
the full summary, the traction breakdown, momentum history, pacing, the discussion evidence ledger, metadata, follow
links and deep links (`#show=<slug>`). Nothing is fetched from external origins at page load; covers are downloaded
into `dashboard/covers/` at metadata refresh time.

The log is `%LOCALAPPDATA%\drama-discovery-dashboard.log` on Windows, `~/Library/Logs/drama-discovery-dashboard.log`
on macOS, and `~/.local/state/drama-discovery/drama-discovery-dashboard.log` on Linux; set `ORBIT_DASHBOARD_LOG` to
override. After writing state, run:

```bash
python3 scripts/momentum.py --audit
python3 scripts/fetch_metadata.py
python3 scripts/discover_links.py
python3 scripts/render_dashboard.py
```

`fetch_metadata.py` reads each verified `feed_url` and records the show's site, author, genre, show type, language,
keywords, artwork, summary, episode count, bonus item count, latest episode, and a Patreon link when the feed mentions
one. It never guesses a feed URL. A show with no verified feed gets no follow buttons.

### Follow-link discovery

`discover_links.py` fills the direct follow links used by the dashboard:

```bash
python3 scripts/discover_links.py
python3 scripts/discover_links.py --refresh   # re-search all tracked shows
python3 scripts/discover_links.py --dry-run   # print without writing state
```

- **Apple Podcasts** is searched through the iTunes Search API and matched by the verified `feed_url` first; only
  when that differs (for example a CDN host alias) does it accept an exact normalized title + author match.
- **Spotify** is searched on Spotify's public podcast search rendered in headless Chrome or Edge, matched by
  normalized show title and publisher. Set `ORBIT_BROWSER` / `CHROME_BIN` when the browser is not in a standard
  install location. If no browser is available, Spotify discovery is skipped with a warning; it never saves an
  unverified guess.
- Verified results are stored on each show as `links.apple_podcasts` and `links.spotify`, with `links.sources`
  recording the match method and `links.discovered_at` the discovery date. A missing or ambiguous result leaves the
  field untouched so the renderer keeps its search fallback.

Website, Patreon and RSS/Pocket Casts actions come from the feed metadata, not search guesses.

For feed discovery, search the show, then confirm the feed with your fetch tool in raw mode or the Apple lookup
endpoint at `https://itunes.apple.com/lookup?id=<apple id>&entity=podcast`. A URL counts as verified only when it
returns RSS XML. Store it on the show as `feed_url` and use it as the dedupe key.

`dashboard_meta.json` holds the schedule card: automation name, schedule, timezone, next run, last run status, last
scan window. Update it when your refresh schedule changes.

Each show needs `evidence`: the actual discussion threads behind the score, each with title, URL, post score, and the
signal it produced. Creator promotion is labelled as such and earns zero. The dashboard renders these under
"Discussion threads behind the score".

Follow buttons combine Website, Patreon, Apple Podcasts, Spotify, Pocket Casts, Feedly, Inoreader, Copy RSS and RSS
feed. Unavailable options render dimmed and disabled rather than as dead links. Keep the dashboard on loopback only —
don't publish it publicly.
