# ImpactOmics Research Radar

Research intelligence for clinical genomics. The app collects new papers on variant
prioritisation, CNV/SV interpretation, WGS/WES pipelines, ACMG classification, rare disease
and genomic AI. It removes duplicates, sorts papers into categories, gives each one a 0–100
relevance score and writes **free AI summaries** with a local model (Ollama). It also
produces weekly and monthly reports and has a research assistant you can ask questions.

**It costs ₹0 to run.** Everything uses free services: GitHub Pages hosts the dashboard,
GitHub Actions runs the scheduled and on-demand jobs, Ollama provides the AI, and the
research APIs are public.

```
 Phone / laptop browser
          │  HTTPS
          ▼
 GitHub Pages ─ static dashboard (PWA) + data/*.json
          ▲ deploy                       │ buttons: workflow_dispatch (token) or "[radar] …" issue
          │                              ▼
 GitHub Actions (radar.yml) ── hourly tick / on request
   1. search PubMed, Europe PMC, bioRxiv, medRxiv, Crossref, OpenAlex, competitor watch, RSS
   2. dedupe (DOI → PMID → normalised title) · categorise · relevance score
   3. AI summaries with Ollama (llama3.2:3b, runs inside the job, free)
   4. commit data/ to the repo → redeploy Pages
```

The same code also runs **entirely on your laptop** (`./run.sh`). The dashboard
detects which mode it's in automatically.

## Folder structure

| Path | What it is |
|---|---|
| `radar/` | Python package: pipeline, sources, scoring, jobs, scheduler, reports, assistant, local server |
| `radar/sources/` | One connector per research API, with shared retry and throttling (`http.py`) |
| `radar/migrations.py` | Numbered schema migrations for the JSON research database |
| `web/` | Dashboard: HTML/CSS/JS with no build step, PWA manifest and service worker |
| `data/` | The research database (JSON, committed by the bot). Public papers only |
| `config/settings.json` | Schedule, categories, competitors, thresholds. Editable from the dashboard |
| `.github/workflows/` | `radar.yml` (jobs + deploy), `pages.yml` (redeploy on code change), `ci.yml` (tests) |
| `scripts/` | `build_site.py` (assembles Pages site), `make_icons.py` |
| `tests/` | pytest suite (network calls are mocked) |

## Using it

On the **Dashboard** you'll find these buttons:

- **Get latest research**: searches for papers published since the last update, then dedupes, scores and summarises them.
- **Refresh all sources**: covers the whole publication window and adds Crossref, competitor watch and RSS feeds.
- **Generate weekly report** / **Generate monthly report**: produce counts, category trends, emerging title terms, competitor mentions and the top papers, plus an *AI analysis* of innovations and ImpactOmics opportunities. The AI analysis is clearly labelled as AI-generated.
- **Ask research assistant**: *Quick answer* searches the stored papers instantly. *Deep answer* also searches Europe PMC and PubMed live and asks the AI for an analysis. Answers list paper titles with links ("published findings") separately from the "AI-generated analysis".

On GitHub Pages, a button opens a pre-filled GitHub issue such as `[radar] latest`. Tap
**Submit new issue** and the job starts. The result is posted back on the issue and the
dashboard updates a few minutes later. Only issues opened by the repo **owner** are
executed. If you want buttons that start jobs with one tap, save a fine-grained token in
**Settings** (see HANDOVER.md).

Status shown on the dashboard: last successful update, next scheduled update, new papers,
papers summarised, failed API requests, and the current job with a progress bar. A second
click while a job is running is refused locally, and on GitHub it queues in the
`radar-data` concurrency group instead of running twice. If one API fails, the other
sources still run, the failure is shown, and existing papers are never deleted.

## Local mode (optional)

```bash
./run.sh            # http://localhost:8000 (this computer only)
./run.sh --lan      # also reachable from phones on the same Wi-Fi; set RADAR_PASSWORD in .env first
```

You need Python 3.10+ and, for AI summaries, [Ollama](https://ollama.com) with the model downloaded:

```bash
brew install ollama && brew services start ollama && ollama pull llama3.2:3b
```

In local mode the built-in scheduler checks every minute. Runs are missed while the laptop
is asleep or the app is closed, and the most recent missed run is done when it comes back
(within 20 h).

## Command line

```bash
.venv/bin/python -m radar run latest        # or refresh_all | weekly | monthly | summarise
.venv/bin/python -m radar ask "What new AI models can improve CNV interpretation?"
.venv/bin/python -m radar tick              # run the scheduled job if due
.venv/bin/python -m pytest -q               # tests
```

## Installation and deployment (GitHub Pages + Actions)

1. Push this repo to GitHub as a **public** repository. Free Pages requires a public repo.
2. Go to *Settings → Pages → Build and deployment → Source: **GitHub Actions***.
3. Go to *Settings → Actions → General → Workflow permissions: **Read and write***.
4. Run the **pages** workflow once (*Actions → pages → Run workflow*). The site will be at
   `https://<user>.github.io/impactomics-research-radar/`.
5. Optionally, under *Settings → Secrets and variables → Actions*, add the variable
   `CONTACT_EMAIL`, the variable `OLLAMA_MODEL` and the secret `NCBI_API_KEY`.

No paid service, API key or database server is needed.

## Environment variables

See `.env.example`. All of them are optional: `OLLAMA_URL`, `OLLAMA_MODEL`, `OLLAMA_TIMEOUT`,
`CONTACT_EMAIL`, `NCBI_API_KEY`, `RADAR_PASSWORD` (local `--lan` mode), `RADAR_DATA_DIR`,
`RADAR_CONFIG_DIR`. In GitHub Actions, sensitive values go in **Secrets** and are never
written to the repo.

## Limitations to be aware of

- **The site is public.** Anyone with the URL can *read* the collected (public) paper
  metadata and reports. Running jobs and changing settings needs the repo owner's GitHub
  account. Don't put confidential notes or patient data in this repo. Making the site
  private needs a paid GitHub plan or a different host.
- GitHub can delay scheduled runs by 5–30 minutes at busy times. It also pauses scheduled
  workflows in repos with no activity for 60 days, but the daily data commits count as
  activity.
- The free `llama3.2:3b` model is small. Its summaries are useful but not as sharp as large
  commercial models. You can change `ollama_model` in Settings to a bigger model such as
  `qwen2.5:7b`, which is slower.
- Relevance scores are keyword-based, which makes them transparent and deterministic. The
  matched terms are stored with each paper.
