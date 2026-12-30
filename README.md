# Personal Podcasts

A **personal, multi-podcast creator**: one codebase that generates many
independent AI podcasts, each defined by a single profile file. Adapted from
the [Cariboo Signals](https://podcast.cariboosignals.ca/) daily pipeline.

Every show is one JSON file. The generator ingests the show's feeds and
keyword searches, ranks stories for relevance and novelty, writes a two-host
script with Claude, renders audio with Google Chirp 3 HD TTS, and publishes a
podcast RSS feed with full source citations — on a daily or weekly schedule
via GitHub Actions.

## TRACE standard (enforced)

Every show **must** carry a valid [TRACE](https://tracestandard.org/)
assessment. This is a hard gate, not a suggestion:

- A profile without a valid `trace` block refuses to load.
- A disqualified assessment, an undeclared AI role, or a missing corrections
  contact aborts generation before anything is written.
- The RSS feed embeds a machine-readable `<trace:assessment>` block.
- Every episode's audio includes a spoken AI-generation disclosure.
- Per-episode citations are written to JSON and surfaced in show notes.
- The corrections contact is published in the feed, show notes, and spoken credits.

## Creating a show

Add `config/profiles/<name>.json` (see `config/profiles/sample.json`):

```jsonc
{
  "title": "My Podcast",
  "tagline": "One-line subtitle",
  "sources": {
    "opml": "config/feeds.opml",           // optional OPML of RSS feeds
    "rss": ["https://.../feed.xml"],        // optional explicit feeds
    "keywords": ["topic one", "topic two"], // optional web-search topics
    "kite": ["AI", "Canada"]                // optional Kagi News categories (max 8)
  },
  "scope": "regional",            // "regional" | "global"
  "region_hint": "Cariboo, BC",   // appended to searches when regional
  "cadence": "dialog",            // "news" (roundup) | "dialog" (deep-dive debate)
  "depth": "deep_dive",           // "titles" | "deep_dive"
  "length_minutes": 15,           // 5–30
  "schedule": "weekly",           // "daily" | "weekly"
  "schedule_day": "sunday",
  "search": { "brave": true, "kagi": true },
  "voices": "cariboo_signals",
  "psa": false,                   // optional community-spotlight segment
  "base_url": "https://<user>.github.io/Personal-Podcasts/shows/<name>/",
  "author": "Your Name",
  "email": "corrections@example.com",   // REQUIRED — TRACE accountability contact
  "trace": { /* REQUIRED — see sample.json for the full block */ }
}
```

### Kagi News (Kite) categories

`sources.kite` pulls Kagi News's daily clusters: each story is already merged
across outlets and summarised, so it enters as one article whose body is the
summary plus talking points, with every claim's outlets kept inline. Names must
match `kite.json` exactly; the known list is snapshotted in
`config/kite_categories.json` (refresh with
`python sources.py --refresh-kite-categories`, which only ever adds names).

- Free: one GET for the index plus one per category, no API key.
- Clusters with fewer than 2 outlets, an empty summary, or no real outlet link
  are dropped. A Kite outage just means no Kite stories that run.
- Hosts credit the original outlets; show notes, `citations_<date>.json` and the
  spoken credits add "Kagi News (CC BY-NC)" whenever a cluster is used.
- **Licence:** Kite content is CC BY-NC — keep it off any show that is monetised.
- **Timing:** Kite refreshes at 12:00 UTC. The scheduled workflow runs at
  13:00 UTC; a daily show run manually earlier gets yesterday's batch.

Then run it:

```bash
pip install -r requirements.txt   # plus ffmpeg for audio assembly
python podcast_generator.py --profile <name>
```

Outputs land in `shows/<name>/`: `feed.xml`, `index.html`, and
`podcasts/` (audio, scripts, citations, transcripts, chapters).

## Scheduling (GitHub Actions)

`.github/workflows/generate.yml` runs a matrix job over every profile in
`config/profiles/`. Each run checks the profile's `schedule`/`schedule_day`
against today and exits early when it isn't the show's day; an idempotency
guard makes re-runs safe. Generated episodes are committed back to the repo so
GitHub Pages can serve them.

**Setup:**
1. Add repository secrets: `ANTHROPIC_API_KEY`, `GEMINI_TTS_CLOUD_SA_KEY` (the
   JSON key of a Google service account whose project has the Text-to-Speech
   API enabled; same name and value as in `curated-podcast-generator`), and any of
   `BRAVE_SEARCH_API_KEY`, `KAGI_API_KEY`, `COHERE_API_KEY`,
   `AZURE_SPEECH_KEY`/`AZURE_SPEECH_REGION` you use. `OPENAI_API_KEY` is only
   the voice fallback, and stops working when OpenAI retires its speech models
   on 2027-01-06. Locally, point `GOOGLE_APPLICATION_CREDENTIALS` at the key file.
2. Enable GitHub Pages (Settings → Pages → deploy from branch, `/ (root)`).
3. Set each profile's `base_url` to your Pages URL for that show.

## Web app (multi-user)

`webapp/` is a Cloudflare Worker that serves a multi-user web UI: invited
users (no GitHub account needed) sign in with a username + PIN, create and
edit their own shows through a guided wizard (including the required TRACE
self-assessment), trigger generation, and listen to published episodes.

- The Worker holds the only GitHub token; browsers never see it. Profiles
  stay in `config/profiles/` with ownership as an `owner` field; users,
  invites, and rate limits live in Workers KV; sessions are stateless HMAC
  tokens (only the session token is kept in the browser).
- Every profile write is validated against a mirror of
  `config_loader`/`trace.py` (drift-guarded by `tests/test_admin_page.py`),
  and the pipeline's TRACE publish gate is untouched — the web app can save
  drafts, but nothing publishes without passing `trace.assert_publishable`.
- Non-admin users are limited to 4 manual generations per day (API cost
  discipline).

**Deploy** (from `webapp/`):

```bash
wrangler kv namespace create PP_KV        # paste the id into wrangler.toml
wrangler secret put GITHUB_TOKEN          # fine-grained PAT: this repo only,
                                          #   Contents RW + Actions RW
wrangler secret put SESSION_SECRET        # openssl rand -base64 32
wrangler deploy
```

**Bootstrap the admin account** — seed one admin invite by hand, then join
through the normal flow (API-created invites are always plain users):

```bash
wrangler kv key put --binding=PP_KV "invite:$(openssl rand -hex 8)" \
  '{"role":"admin","created_by":"bootstrap","created_at":"2026-01-01T00:00:00Z","expires_at":"2026-01-08T00:00:00Z"}'
# open https://<worker-url>/?invite=<that-code> and create your account
```

Fine-grained PATs expire (max ~1 year): renew with another
`wrangler secret put GITHUB_TOKEN`. Deleting a show removes its profile but
leaves already-published `shows/<name>/` artifacts; clean those up in git if
needed. `admin/index.html` remains as a break-glass admin page (PAT in
browser) until the web app is verified end-to-end.

Worker unit tests: `node --test webapp/worker.test.mjs` (Node 20+, no deps).

## Development

```bash
python -m pytest tests/ -v   # no API keys needed; SDKs are stubbed
```

See `CLAUDE.md` for architecture, the TRACE enforcement map, and the API cost
discipline rules that govern changes.
