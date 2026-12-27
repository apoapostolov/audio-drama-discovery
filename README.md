# Drama / Discovery

![Drama / Discovery — find your next audio drama](assets/hero.png)

**Find your next audio drama.** A small self-hosted dashboard that keeps a shelf of emerging audio fiction and ranks it by *audience momentum* (independent listeners talking about a show in real threads, how that talk is trending) instead of whatever the algorithm is pushing. No accounts, no cloud, no API keys: it runs on `http://127.0.0.1:10000/` on your own machine.

[![Python 3.9+](https://img.shields.io/badge/Python-3.9%2B-3776AB?logo=python&logoColor=white)](#install)
[![Dependencies: none](https://img.shields.io/badge/dependencies-none-2f855a)](#install)
[![Platforms](https://img.shields.io/badge/macOS%20%C2%B7%20Windows%20%C2%B7%20Linux-555)](#install)
[![License: MIT](https://img.shields.io/badge/license-MIT-E3A857)](LICENSE)

## What you get

- **One card per show.** Cover art, discovery rank, status (**Surfaced** / **Watchlist** / **Rediscovered**), traction score, momentum badge, episode count and a one-line reason it's here.

  ![Dashboard: filter rows, status tabs and show cards](assets/screenshot-dashboard.png)

- **Filters that add up.** Genre, Fit and Format are single-line rows you scroll sideways. Pick several pills in a row and every counter recalculates against the rest of your selection.
- **Live search and sorting**, follow flags saved in your browser, dark and light theme and a detail dialog per show: traction breakdown, momentum history, pacing, the actual discussion threads behind the score and follow links (Apple Podcasts, Spotify, RSS, Pocket Casts, Feedly, Inoreader…).

  ![Show detail: traction breakdown, momentum history, pacing and evidence threads](assets/screenshot-show-detail.png)
- **Installable web app.** Add it to your dock or home screen; the service worker keeps the last render available offline on loopback.
- **Ships with 11 real shows**, tracked in December 2026.

## Install

You need **Python 3.9 or newer** and nothing else (the whole thing is the Python standard library plus one HTML page).

**macOS / Linux**

```bash
git clone https://github.com/apoapostolov/audio-drama-discovery.git
cd audio-drama-discovery
python3 scripts/dashboard_ctl.py install
```

**Windows (PowerShell)**

```powershell
git clone https://github.com/apoapostolov/audio-drama-discovery.git
cd audio-drama-discovery
py -3 scripts\dashboard_ctl.py install
```

Now open **http://127.0.0.1:10000/**.

`install` starts the hidden loopback server now and at every login (a macOS LaunchAgent or a Windows Startup entry + one-minute watchdog). If you don't want autostart, use `start`:

```bash
python3 scripts/dashboard_ctl.py start      # until you stop it
python3 scripts/dashboard_ctl.py status     # is it running? where is the log?
python3 scripts/dashboard_ctl.py logs -n 40 # tail the log
python3 scripts/dashboard_ctl.py stop
python3 scripts/dashboard_ctl.py uninstall  # remove autostart
```

On Linux use `start` / `serve` or your own supervisor; `serve` runs the server in the foreground for debugging.

## Keeping the shelf fresh

The shipped `discovery_state.json` is a snapshot. To pull new episodes, ratings and follow links for the shows you already track, then rebuild the page:

```bash
python3 scripts/fetch_metadata.py    # RSS metadata, episodes, local cover art
python3 scripts/discover_links.py    # Apple Podcasts and Spotify links (optional, uses Chrome/Edge)
python3 scripts/render_dashboard.py  # regenerate dashboard/index.html and PWA files
python3 scripts/momentum.py --audit  # sanity-check the scores
```

**Where new shows come from.** Finding and judging new titles is the part an AI agent does well. [`docs/DISCOVERY.md`](docs/DISCOVERY.md) is the weekly routine: which public subreddits to skim (read-only), how to count independent listener recommendations versus creator posts, how momentum is scored over time and what to write back into `discovery_state.json`. Hand an agent (Claude, Codex, Pi, anything) that file and this folder and it can refresh the shelf for you — or edit `discovery_state.json` by hand and re-render.

## What's in the box

| Path | What it is |
| --- | --- |
| `discovery_state.json` | The shelf: all the tracked shows, their snapshots, scores, evidence threads and links. The one file you can edit. |
| `dashboard_meta.json` | The schedule card shown in the dashboard's health strip. |
| `dashboard/` | Generated site: `index.html`, `podcast-discovery.html`, manifest, service worker, icon, `covers/`. Don't edit — `render_dashboard.py` owns it. |
| `scripts/` | Metadata fetcher, link discovery, renderer, momentum checker and the service controller. |
| `docs/DISCOVERY.md` | The weekly discovery and scoring routine. |
| `assets/` | Hero image, icon. |

## Privacy

Loopback-only static page: server binds `127.0.0.1:10000`, no external requests on load and nothing but the links you click leaves your machine. The fetchers only talk to public podcast feeds, the public iTunes Search API and Reddit reads.

## License

MIT — see [LICENSE](LICENSE).
