/* ImpactOmics Research Radar - dashboard (no build step, no dependencies).
 *
 * Two modes, detected automatically:
 *  - local:  served by `python -m radar serve`; jobs run on this machine via /api/*.
 *  - github: served by GitHub Pages; jobs run in GitHub Actions. Buttons either dispatch the
 *            workflow (if you saved a token in Settings) or open a pre-filled GitHub request
 *            issue that you submit with one tap. Only the repo owner's requests are executed.
 */
"use strict";

const S = {
  mode: null, site: {}, settings: null, papers: [], status: {}, reports: [], answers: [], jobs: [],
  run: null, poll: null, chat: [], loaded: false,
};
const TOKEN_KEY = "radar.gh_token";
const $ = (sel, el = document) => el.querySelector(sel);

/* ---------------------------------------------------------------- utils */
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const safeUrl = (u) => (/^https?:\/\//i.test(u || "") ? u : "#");
function fmtDate(iso, withTime = true) {
  if (!iso) return "—";
  const d = new Date(iso);
  if (isNaN(d)) return esc(iso);
  const opt = { day: "2-digit", month: "short", year: "numeric", timeZone: "Asia/Kolkata" };
  if (withTime) Object.assign(opt, { hour: "2-digit", minute: "2-digit" });
  return d.toLocaleString("en-IN", opt) + (withTime ? " IST" : "");
}
function ago(iso) {
  if (!iso) return "";
  const s = (Date.now() - new Date(iso).getTime()) / 1000;
  if (s < 90) return "just now";
  if (s < 5400) return `${Math.round(s / 60)} min ago`;
  if (s < 129600) return `${Math.round(s / 3600)} h ago`;
  return `${Math.round(s / 86400)} days ago`;
}
function toast(msg, ms = 4000) {
  const t = $("#toast");
  t.textContent = msg; t.hidden = false;
  clearTimeout(toast._t); toast._t = setTimeout(() => (t.hidden = true), ms);
}
function md(text) { // tiny, safe markdown: headings, bullets, bold, [n] refs, links
  const lines = esc(text || "").split(/\n/);
  let html = "", inList = false;
  for (let line of lines) {
    line = line.replace(/\*\*(.+?)\*\*/g, "<b>$1</b>").replace(/\[(.+?)\]\((https?:[^)\s]+)\)/g, '<a href="$2" target="_blank" rel="noopener">$1</a>');
    const h = line.match(/^#{1,4}\s+(.*)/), li = line.match(/^\s*(?:[-*•]|\d+\.)\s+(.*)/);
    if (li) { if (!inList) { html += "<ul>"; inList = true; } html += `<li>${li[1]}</li>`; continue; }
    if (inList) { html += "</ul>"; inList = false; }
    if (h) html += `<h4>${h[1]}</h4>`; else if (line.trim()) html += `<p>${line}</p>`;
  }
  return `<div class="md">${html}${inList ? "</ul>" : ""}</div>`;
}
async function getJSON(url, opts) {
  const r = await fetch(url, { cache: "no-store", ...opts });
  if (!r.ok) throw new Error(`${r.status} ${r.statusText}`);
  return r.json();
}
const tryJSON = (url, fallback) => getJSON(url).catch(() => fallback);

/* ---------------------------------------------------------------- data */
async function detectMode() {
  try {
    const r = await fetch("api/ping", { cache: "no-store" });
    if (r.ok && (await r.json()).mode === "local") { S.mode = "local"; return; }
  } catch (_) { /* not local */ }
  S.mode = "github";
  S.site = await tryJSON("site-config.json", {});
}
async function loadData() {
  const manifest = await tryJSON("data/papers_manifest.json", { months: [] });
  const months = await Promise.all((manifest.months || []).map((m) => tryJSON(`data/papers/${m}.json`, [])));
  S.papers = months.flat().sort((a, b) => (b.published || "").localeCompare(a.published || "") || b.relevance - a.relevance);
  [S.status, S.reports, S.answers, S.jobs, S.settings] = await Promise.all([
    S.mode === "local" ? tryJSON("api/status", {}) : tryJSON("data/status.json", {}),
    tryJSON("data/reports/index.json", []), tryJSON("data/answers/index.json", []), tryJSON("data/jobs.json", []),
    tryJSON("config/settings.json", null),
  ]);
  S.loaded = true;
}

/* ---------------------------------------------------------- GitHub mode */
const gh = {
  token: () => { try { return localStorage.getItem(TOKEN_KEY) || ""; } catch (_) { return ""; } },
  repo: () => `${S.site.owner}/${S.site.repo}`,
  async api(path, opts = {}) {
    const headers = { Accept: "application/vnd.github+json", ...(opts.headers || {}) };
    const t = gh.token(); if (t) headers.Authorization = `Bearer ${t}`;
    const r = await fetch(`https://api.github.com/repos/${gh.repo()}${path}`, { ...opts, headers, cache: "no-store" });
    if (!r.ok && r.status !== 204) throw new Error(`GitHub API ${r.status}: ${(await r.text()).slice(0, 200)}`);
    return r.status === 204 ? null : r.json();
  },
  async activeRun() {
    const runs = await gh.api(`/actions/workflows/radar.yml/runs?per_page=5`);
    return (runs.workflow_runs || []).find((r) => r.status !== "completed") || null;
  },
  async lastRun() {
    const runs = await gh.api(`/actions/workflows/radar.yml/runs?per_page=1`);
    return (runs.workflow_runs || [])[0] || null;
  },
  async runStep(run) {
    const jobs = await gh.api(`/actions/runs/${run.id}/jobs`);
    const steps = (jobs.jobs?.[0]?.steps) || [];
    const cur = steps.find((s) => s.status === "in_progress") || steps.filter((s) => s.status === "completed").pop();
    const done = steps.filter((s) => s.status === "completed").length;
    return { step: cur?.name || run.status, pct: steps.length ? Math.round((100 * done) / steps.length) : 5 };
  },
  issueUrl(kind, body) {
    const p = new URLSearchParams({ title: `[radar] ${kind}`, body: body || `Requested from the dashboard at ${new Date().toISOString()}`, labels: "radar-request" });
    return `https://github.com/${gh.repo()}/issues/new?${p}`;
  },
};

/* ---------------------------------------------------------------- jobs */
const KIND_LABEL = {
  latest: "Get latest research", refresh_all: "Refresh all sources", weekly: "Weekly report",
  monthly: "Monthly report", ask: "Research assistant", summarise: "AI summaries", scheduled: "Scheduled update",
};
async function trigger(kind, extra = {}) {
  if (S.run) { toast("A job is already running - please wait for it to finish."); return null; }
  if (S.mode === "local") {
    const r = await fetch("api/jobs", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ kind, ...extra }) });
    if (r.status === 409) { toast("A job is already running - it was not started twice."); startPolling(); return null; }
    if (!r.ok) { toast(`Could not start: ${(await r.text()).slice(0, 160)}`); return null; }
    const res = await r.json();
    S.run = { kind, pct: 1, step: "Starting", local: true };
    render(); startPolling();
    return res;
  }
  if (!S.site.owner) { toast("This site is missing site-config.json (owner/repo)."); return null; }
  if (gh.token()) {
    try {
      const active = await gh.activeRun();
      if (active) { toast("A research job is already running on GitHub - not starting a duplicate."); startPolling(); return null; }
      const answerId = kind === "ask" ? `ask-${Date.now()}` : "";
      await gh.api(`/actions/workflows/radar.yml/dispatches`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ ref: S.site.branch || "main", inputs: { kind, question: extra.question || "", answer_id: answerId, ids: (extra.ids || []).join(" ") } }),
      });
      S.run = { kind, pct: 2, step: "Queued on GitHub Actions", startedAt: Date.now(), answerId };
      render(); setTimeout(startPolling, 4000);
      return { answer_id: answerId };
    } catch (e) { toast(`GitHub dispatch failed (${e.message}). Falling back to a request issue.`, 6000); }
  }
  const body = kind === "ask" ? extra.question : kind === "summarise" ? `Paper ids: ${(extra.ids || []).join(" ")}` : undefined;
  window.open(gh.issueUrl(kind, body), "_blank", "noopener");
  toast("GitHub opened in a new tab - tap 'Submit new issue' to start. Progress appears here.", 7000);
  S.run = { kind, pct: 1, step: "Waiting for you to submit the request on GitHub", startedAt: Date.now(), viaIssue: true };
  render(); setTimeout(startPolling, 8000);
  return { viaIssue: true };
}

function startPolling() {
  clearInterval(S.poll);
  const tick = async () => {
    try {
      if (S.mode === "local") {
        const st = await getJSON("api/status");
        S.status = st;
        if (st.running) {
          const j = st.job || {};
          S.run = { kind: j.kind || st.running.kind, pct: j.progress || 1, step: j.message || "Running", local: true };
        } else if (S.run) {
          S.run = null; clearInterval(S.poll); await loadData();
          const j = S.status.job || {};
          toast(`${KIND_LABEL[j.kind] || "Job"} finished: ${j.status}`);
        }
      } else {
        // Unauthenticated GitHub API allows 60 requests/hour, so poll gently.
        const active = await gh.activeRun();
        if (active) {
          const st = gh.token() ? await gh.runStep(active) : { step: `GitHub Actions: ${active.status}`, pct: Math.min(90, (S.run?.pct || 5) + 5) };
          S.run = { ...(S.run || {}), kind: S.run?.kind || (active.display_title || "job").replace("[radar] ", ""), pct: Math.max(3, st.pct), step: st.step, url: active.html_url };
        } else if (S.run && (!S.run.viaIssue || Date.now() - S.run.startedAt > 15 * 60e3 || S.run.url)) {
          S.run = null; clearInterval(S.poll);
          toast("GitHub job finished - loading new data (Pages may take ~1 min to update).", 6000);
          setTimeout(async () => { await loadData(); render(); }, 60000);
          await loadData();
        } else if (!S.run) { clearInterval(S.poll); }
      }
    } catch (e) { console.warn("poll", e); }
    render();
  };
  tick();
  S.poll = setInterval(tick, S.mode === "local" ? 2000 : gh.token() ? 10000 : 30000);
}

/* --------------------------------------------------------------- views */
const cats = () => (S.settings?.categories || []).map((c) => c.name);
function scoreClass(v) { const m = S.settings?.min_relevance ?? 50; return v >= m ? "hi" : v >= m * 0.7 ? "mid" : ""; }

function paperCard(p, { open = false } = {}) {
  const s = p.summary;
  const authors = (p.authors || []).slice(0, 4).join(", ") + ((p.authors || []).length > 4 ? " et al." : "");
  return `<article class="paper">
    <div class="score ${scoreClass(p.relevance)}" title="Relevance score (0-100)">${p.relevance ?? "–"}</div>
    <div>
      <h3><a href="${esc(safeUrl(p.url))}" target="_blank" rel="noopener">${esc(p.title)}</a></h3>
      <div class="meta">${esc(p.journal || "")}${p.journal ? " · " : ""}${esc(p.published || "")}${authors ? " · " + esc(authors) : ""}</div>
      <div>${p.is_preprint ? '<span class="pill pre">Preprint</span>' : ""}${(p.categories || []).map((c) => `<span class="pill cat">${esc(c)}</span>`).join("")}${(p.competitors || []).map((c) => `<span class="pill comp">${esc(c)}</span>`).join("")}${(p.sources || []).map((c) => `<span class="pill">${esc(c)}</span>`).join("")}</div>
      ${s && s.text ? `<div class="summary"><div class="tag">AI summary · ${esc(s.model || "")} · verify against the paper</div>
          <div>${esc(s.text)}</div>
          ${(s.key_findings || []).length ? `<ul>${s.key_findings.map((k) => `<li>${esc(k)}</li>`).join("")}</ul>` : ""}
          ${s.why_it_matters ? `<div><b>Why it may matter for ImpactOmics (AI opinion):</b> ${esc(s.why_it_matters)}</div>` : ""}</div>` : ""}
      ${p.abstract ? `<details class="abstract" ${open ? "open" : ""}><summary>Abstract</summary><p>${esc(p.abstract)}</p></details>` : ""}
      ${!s ? `<div class="row" style="margin-top:6px"><button class="small-btn" data-summarise="${esc(p.id)}">✦ Summarise with AI</button></div>` : ""}
    </div></article>`;
}

function jobPanel() {
  const r = S.run;
  if (r) {
    return `<div class="card jobbox"><div class="row between"><b>⏳ ${esc(KIND_LABEL[r.kind] || r.kind)} in progress</b>
      ${r.url ? `<a href="${esc(r.url)}" target="_blank" rel="noopener" class="small">View on GitHub</a>` : ""}</div>
      <div class="progress"><div style="width:${Math.min(100, r.pct || 1)}%"></div></div>
      <div class="small muted">${esc(r.step || "")}</div></div>`;
  }
  const j = S.status.job;
  if (!j) return "";
  const cls = j.status === "failed" ? "failed" : j.status === "partial" ? "partial" : "";
  const errs = (j.errors || []).slice(0, 6);
  return `<div class="card jobbox ${cls}"><div class="row between"><b>Last job: ${esc(KIND_LABEL[j.kind] || j.kind)} — ${esc(j.status)}</b>
      <span class="small muted">${fmtDate(j.finished)} (${ago(j.finished)})</span></div>
      ${errs.length ? `<div class="small" style="margin-top:6px"><b>Failures (previous research was kept):</b><ul>${errs.map((e) => `<li>${esc(e)}</li>`).join("")}</ul></div>` : ""}
      ${j.stats?.summary_note ? `<div class="small muted">${esc(j.stats.summary_note)}</div>` : ""}</div>`;
}

function viewDashboard() {
  const st = S.status || {}, lr = st.last_run || {};
  const since = Date.now() - 7 * 864e5;
  const recent = S.papers.filter((p) => new Date(p.discovered || 0).getTime() >= since).sort((a, b) => b.relevance - a.relevance).slice(0, 8);
  const busy = !!S.run;
  const btn = (kind, title, sub, primary) => `<button class="action-btn ${primary ? "primary" : ""}" data-run="${kind}" ${busy ? "disabled" : ""}>${title}<small>${sub}</small></button>`;
  const viaIssue = S.mode === "github" && !gh.token();
  return `<h1>Research dashboard</h1>
    <p class="muted small">${S.papers.length} papers in the database · ${S.mode === "local" ? "running on this computer" : "hosted on GitHub Pages, updated by GitHub Actions"}</p>
    <div class="grid stats">
      <div class="card stat"><div class="label">Last successful update</div><div class="value">${st.last_success ? ago(st.last_success) : "never"}</div><div class="sub">${fmtDate(st.last_success)}</div></div>
      <div class="card stat"><div class="label">Next scheduled update</div><div class="value">${st.next_run ? fmtDate(st.next_run).replace(/ \d{4},?/, "") : "manual"}</div><div class="sub">${esc(st.schedule?.frequency || S.settings?.schedule?.frequency || "")}</div></div>
      <div class="card stat"><div class="label">New papers (last run)</div><div class="value">${lr.new_papers ?? "—"}</div><div class="sub">${esc(KIND_LABEL[lr.kind] || "")}</div></div>
      <div class="card stat"><div class="label">Summarised (last run)</div><div class="value">${lr.summarised ?? "—"}</div><div class="sub">${st.summarised_total ?? 0} total</div></div>
      <div class="card stat"><div class="label">Failed API requests</div><div class="value" style="color:${lr.failed_requests ? "var(--bad)" : "inherit"}">${lr.failed_requests ?? "—"}</div><div class="sub">${lr.failed_queries ? lr.failed_queries + " queries failed" : "last run"}</div></div>
      <div class="card stat"><div class="label">Background job</div><div class="value">${busy ? "Running" : esc(st.job?.status || "Idle")}</div><div class="sub">${busy ? esc(S.run.step || "").slice(0, 40) : st.job ? ago(st.job.finished) : ""}</div></div>
    </div>
    <div class="actions">
      ${btn("latest", "⟳ Get latest research", "New papers since last update + AI summaries", true)}
      ${btn("refresh_all", "⇅ Refresh all sources", "PubMed, Europe PMC, bioRxiv, medRxiv, Crossref, OpenAlex, competitors")}
      ${btn("weekly", "▦ Generate weekly report", "Innovations + product opportunities")}
      ${btn("monthly", "▦ Generate monthly report", "Trends, emerging tech, roadmap ideas")}
      <a class="btn action-btn" href="#/assistant">✦ Ask research assistant<small>Questions answered from the database</small></a>
    </div>
    ${viaIssue ? `<p class="notice info small">Buttons open a pre-filled request on GitHub - tap <b>Submit new issue</b> to start it (you must be signed in to GitHub). For one-tap buttons, add a token in <a href="#/settings">Settings</a>.</p>` : ""}
    ${jobPanel()}
    <h2>Top new papers this week</h2>
    <div class="card">${recent.length ? recent.map((p) => paperCard(p)).join("") : `<div class="empty">No papers yet. Press <b>Get latest research</b> to start.</div>`}</div>
    <p><a href="#/papers">Browse all ${S.papers.length} papers →</a></p>`;
}

const F = { q: "", cat: "", min: 0, src: "", type: "", sort: "date" };
function viewPapers() {
  const sources = [...new Set(S.papers.flatMap((p) => p.sources || []))].sort();
  return `<h1>Papers</h1>
    <div class="filters">
      <input id="f-q" type="search" placeholder="Search title, abstract, summary…" value="${esc(F.q)}">
      <select id="f-cat"><option value="">All categories</option>${cats().map((c) => `<option ${F.cat === c ? "selected" : ""}>${esc(c)}</option>`).join("")}</select>
      <select id="f-src"><option value="">All sources</option>${sources.map((c) => `<option ${F.src === c ? "selected" : ""}>${esc(c)}</option>`).join("")}</select>
      <select id="f-min">${[0, 30, 50, 70].map((v) => `<option value="${v}" ${+F.min === v ? "selected" : ""}>Score ≥ ${v}</option>`).join("")}</select>
      <select id="f-sort"><option value="date" ${F.sort === "date" ? "selected" : ""}>Newest first</option><option value="score" ${F.sort === "score" ? "selected" : ""}>Highest score</option><option value="found" ${F.sort === "found" ? "selected" : ""}>Recently found</option></select>
    </div>
    <div class="row small" style="margin-bottom:8px">
      <label class="row" style="margin:0;font-weight:500"><input type="checkbox" id="f-pre" style="width:auto;min-height:0" ${F.type === "pre" ? "checked" : ""}> Preprints only</label>
      <label class="row" style="margin:0;font-weight:500"><input type="checkbox" id="f-sum" style="width:auto;min-height:0" ${F.type === "sum" ? "checked" : ""}> With AI summary</label>
    </div>
    <div id="paper-list"></div>`;
}
function renderPaperList() {
  const q = F.q.toLowerCase().trim();
  let rows = S.papers.filter((p) => (!F.cat || (p.categories || []).includes(F.cat)) && (p.relevance || 0) >= +F.min
    && (!F.src || (p.sources || []).includes(F.src)) && (F.type !== "pre" || p.is_preprint) && (F.type !== "sum" || p.summary)
    && (!q || `${p.title} ${p.abstract} ${p.summary?.text || ""} ${(p.authors || []).join(" ")}`.toLowerCase().includes(q)));
  if (F.sort === "score") rows.sort((a, b) => b.relevance - a.relevance);
  if (F.sort === "found") rows.sort((a, b) => (b.discovered || "").localeCompare(a.discovered || ""));
  const shown = rows.slice(0, 150);
  $("#paper-list").innerHTML = `<p class="small muted">${rows.length} matching papers${rows.length > 150 ? " (showing first 150)" : ""}</p>
    <div class="card">${shown.length ? shown.map((p) => paperCard(p)).join("") : '<div class="empty">No papers match these filters.</div>'}</div>`;
}

/* --- assistant: instant retrieval in the browser + full (live search + AI) job */
const STOP = new Set("what which who how why are is the a an of in on for to and or with latest recent new can could would should about from compare comparison developments impactomics learn improve best between does do tell me give list show papers paper research studies study".split(" "));
function localSearch(question, n = 8) {
  const terms = [...new Set((question.toLowerCase().match(/[a-z0-9][a-z0-9-]+/g) || []).filter((w) => !STOP.has(w) && w.length > 1))];
  if (!terms.length) return [];
  return S.papers.map((p) => {
    const t = `${p.title} ${p.title} ${p.abstract || ""} ${p.summary?.text || ""}`.toLowerCase();
    let s = 0; for (const term of terms) { const c = t.split(term).length - 1; if (c) s += 1 + Math.log(c); }
    return [s * (1 + (p.relevance || 0) / 200), p];
  }).filter(([s]) => s > 0).sort((a, b) => b[0] - a[0]).slice(0, n).map(([, p]) => p);
}
function answerBlock(a) {
  const papers = a.papers || [];
  return `<div class="bubble a">
    <div class="facts-block"><div class="small"><b>Papers from the research database</b> (published / preprint records)</div>
      ${papers.length ? `<ol class="small">${papers.map((p) => `<li><a href="${esc(safeUrl(p.url))}" target="_blank" rel="noopener">${esc(p.title)}</a> — ${esc(p.journal || "")} ${esc(p.published || "")}${p.is_preprint ? ' <span class="pill pre">Preprint</span>' : ""}</li>`).join("")}</ol>` : '<p class="small muted">No matching papers.</p>'}
      ${a.fetched_new_papers ? `<p class="small muted">${a.fetched_new_papers} additional papers were retrieved live for this question.</p>` : ""}</div>
    ${a.ai_analysis ? `<div class="ai-block"><div class="ai-label">AI-generated analysis · ${esc(a.ai_model || "")} · not peer-reviewed, verify with the papers</div>${md(a.ai_analysis)}</div>`
      : a.pending ? `<div class="ai-block"><div class="ai-label">AI analysis</div><p class="small muted">${esc(a.pending)}</p></div>`
      : a.ai_note ? `<p class="small muted">${esc(a.ai_note)}</p>` : ""}
  </div>`;
}
function viewAssistant() {
  const history = S.answers.slice(0, 15);
  return `<h1>Research assistant</h1>
    <p class="muted small">Answers come from the stored research database. <b>Deep answer</b> also searches Europe PMC + PubMed live and asks the local AI model (Ollama) for an analysis - clearly labelled as AI-generated.</p>
    <div class="chat" id="chat">${S.chat.map((m) => (m.q ? `<div class="bubble q">${esc(m.q)}</div>` : answerBlock(m.a))).join("")}</div>
    <form id="ask-form" class="card" style="margin-top:12px">
      <textarea id="ask-q" placeholder="e.g. What are the latest developments in variant prioritisation?" required></textarea>
      <div class="row" style="margin-top:8px">
        <button type="submit" class="primary">Quick answer (instant)</button>
        <button type="button" id="ask-deep" ${S.run ? "disabled" : ""}>✦ Deep answer: live search + AI</button>
      </div>
      <div class="row small muted" style="margin-top:8px">Try:
        ${["What are the latest developments in variant prioritisation?", "What new AI models can improve CNV interpretation?", "Compare the latest variant ranking algorithms.", "What can ImpactOmics learn from recent WGS research?"]
          .map((q) => `<button type="button" class="small-btn" data-example="${esc(q)}">${esc(q)}</button>`).join("")}</div>
    </form>
    ${jobPanel()}
    <h2>Previous deep answers</h2>
    <div class="card">${history.length ? history.map((a) => `<div class="row between" style="padding:6px 0;border-bottom:1px solid var(--border)"><a href="#/assistant/${esc(a.id)}">${esc(a.question)}</a><span class="small muted">${ago(a.created)}</span></div>`).join("") : '<div class="empty">None yet.</div>'}</div>`;
}
async function viewAnswer(id) {
  const a = await tryJSON(`data/answers/${encodeURIComponent(id)}.json`, null);
  if (!a) return `<p><a href="#/assistant">← Assistant</a></p><div class="empty">This answer is not available yet. If you just asked, it appears after the GitHub job finishes (a few minutes).</div>`;
  return `<p><a href="#/assistant">← Assistant</a></p><div class="chat"><div class="bubble q">${esc(a.question)}</div>${answerBlock(a)}</div><p class="small muted">Answered ${fmtDate(a.created)}</p>`;
}

function viewReports() {
  return `<h1>Reports</h1>
    <div class="actions">
      <button class="action-btn primary" data-run="weekly" ${S.run ? "disabled" : ""}>▦ Generate weekly report<small>Last 7 days</small></button>
      <button class="action-btn" data-run="monthly" ${S.run ? "disabled" : ""}>▦ Generate monthly report<small>Last 30 days vs previous 30</small></button>
    </div>${jobPanel()}
    <div class="card">${S.reports.length ? S.reports.map((r) => `<div class="row between" style="padding:8px 0;border-bottom:1px solid var(--border)"><a href="#/reports/${esc(r.id)}">${esc(r.title)}</a><span class="small muted">${esc(r.period_start)} → ${esc(r.period_end)}</span></div>`).join("") : '<div class="empty">No reports yet.</div>'}</div>`;
}
async function viewReport(id) {
  const r = await tryJSON(`data/reports/${encodeURIComponent(id)}.json`, null);
  if (!r) return `<p><a href="#/reports">← Reports</a></p><div class="empty">Report not found.</div>`;
  const max = Math.max(1, ...r.categories.map((c) => Math.max(c.count, c.previous)));
  return `<p><a href="#/reports">← Reports</a></p><h1>${esc(r.title)}</h1><p class="muted small">${esc(r.period_start)} → ${esc(r.period_end)}</p>
    <div class="grid stats">
      <div class="card stat"><div class="label">Papers</div><div class="value">${r.stats.papers}</div><div class="sub">previous period ${r.stats.previous_period_papers}</div></div>
      <div class="card stat"><div class="label">High relevance</div><div class="value">${r.stats.high_relevance}</div></div>
      <div class="card stat"><div class="label">Preprints</div><div class="value">${r.stats.preprints}</div></div>
      <div class="card stat"><div class="label">AI-summarised</div><div class="value">${r.stats.summarised}</div></div>
    </div>
    <h2>Research by category <span class="small muted">(this period vs previous)</span></h2>
    <div class="card">${r.categories.map((c) => `<div class="bar"><span>${esc(c.name)}</span><div class="track"><div class="fill" style="width:${(100 * c.count) / max}%"></div></div><b>${c.count}</b></div>`).join("")}</div>
    ${r.emerging_terms.length ? `<h2>Emerging terms in titles</h2><div class="card">${r.emerging_terms.map((t) => `<span class="pill cat">${esc(t.term)} · ${t.count} (prev ${t.previous})</span>`).join("")}</div>` : ""}
    ${r.competitor_mentions.length ? `<h2>Competitor mentions</h2><div class="card">${r.competitor_mentions.map((c) => `<span class="pill comp">${esc(c.name)} · ${c.count}</span>`).join("")}</div>` : ""}
    <h2>AI analysis: innovations &amp; ImpactOmics opportunities</h2>
    <div class="card">${r.ai_analysis ? `<div class="ai-label">AI-generated (${esc(r.ai_model)}) · recommendations are opinions - check the cited papers</div>${md(r.ai_analysis)}
      ${(r.ai_refs || []).length ? `<h4>References</h4><ol class="small">${r.ai_refs.map((x) => `<li><a href="${esc(safeUrl(x.url))}" target="_blank" rel="noopener">${esc(x.title)}</a></li>`).join("")}</ol>` : ""}` : `<p class="muted">${esc(r.ai_note || "No AI analysis.")}</p>`}</div>
    <h2>Most relevant papers (published findings)</h2>
    <div class="card">${r.top_papers.map((p) => paperCard(S.papers.find((x) => x.id === p.id) || p)).join("") || '<div class="empty">No papers in this period.</div>'}</div>`;
}

function viewSettings() {
  const s = S.settings;
  if (!s) return `<h1>Settings</h1><div class="empty">Settings could not be loaded.</div>`;
  const sch = s.schedule;
  return `<h1>Settings</h1>
    <form id="settings-form">
      <div class="card"><h3>Schedule (IST)</h3>
        <div class="grid" style="grid-template-columns:repeat(auto-fill,minmax(180px,1fr))">
          <div><label>Update frequency</label><select name="frequency">${["daily", "weekdays", "twice_daily", "weekly", "manual"].map((f) => `<option ${sch.frequency === f ? "selected" : ""}>${f}</option>`).join("")}</select></div>
          <div><label>Time (IST)</label><input type="time" name="time_ist" value="${esc(sch.time_ist)}" step="1800"></div>
          <div><label>Weekly day</label><select name="weekly_day">${["mon", "tue", "wed", "thu", "fri", "sat", "sun"].map((d) => `<option ${sch.weekly_day === d ? "selected" : ""}>${d}</option>`).join("")}</select></div>
        </div>
        ${S.mode === "github" ? '<p class="small muted">GitHub checks the schedule every hour on the hour (IST), so pick a whole or half hour; GitHub can delay scheduled runs by 5-30 minutes at busy times.</p>' : '<p class="small muted">Local mode: runs while this computer is awake and the app is running. Missed runs are caught up when it wakes.</p>'}
      </div>
      <div class="card" style="margin-top:12px"><h3>Filtering &amp; AI</h3>
        <div class="grid" style="grid-template-columns:repeat(auto-fill,minmax(180px,1fr))">
          <div><label>Publication window (days)</label><input type="number" min="1" max="365" name="lookback_days" value="${s.lookback_days}"></div>
          <div><label>Minimum relevance for summary/highlight</label><input type="number" min="0" max="100" name="min_relevance" value="${s.min_relevance}"></div>
          <div><label>Discard papers scoring below</label><input type="number" min="0" max="100" name="keep_threshold" value="${s.keep_threshold}"></div>
          <div><label>Max AI summaries per run</label><input type="number" min="0" max="200" name="max_summaries_per_run" value="${s.max_summaries_per_run}"></div>
          <div><label>Summarisation</label><select name="auto_summarise"><option value="true" ${s.auto_summarise ? "selected" : ""}>Automatic</option><option value="false" ${!s.auto_summarise ? "selected" : ""}>Manual (button per paper)</option></select></div>
          <div><label>Ollama model</label><input name="ollama_model" value="${esc(s.ollama_model)}"></div>
        </div>
        <label>Sources</label><div class="row">${Object.keys(s.sources).map((k) => `<label class="row" style="margin:0;font-weight:500"><input type="checkbox" name="src_${k}" style="width:auto;min-height:0" ${s.sources[k] ? "checked" : ""}> ${k}</label>`).join("")}</div>
      </div>
      <div class="card" style="margin-top:12px"><h3>Research categories</h3>
        <p class="small muted">Keywords drive scoring (title matches count 3×). The query is sent to PubMed / Europe PMC / OpenAlex (boolean OR/AND allowed).</p>
        <div id="cat-list">${s.categories.map((c, i) => catRow(c, i)).join("")}</div>
        <button type="button" id="add-cat" class="small-btn">+ Add category</button>
      </div>
      <div class="card" style="margin-top:12px"><h3>Competitor watch</h3>
        <p class="small muted">One per line: <code>Name | search query</code></p>
        <textarea name="competitors" rows="6">${esc(s.competitors.map((c) => `${c.name} | ${c.query}`).join("\n"))}</textarea>
        <label>Extra RSS/Atom feeds (one per line: <code>Name | https://feed-url</code>)</label>
        <textarea name="rss_feeds" rows="3">${esc((s.rss_feeds || []).map((c) => `${c.name} | ${c.url}`).join("\n"))}</textarea>
      </div>
      <div class="row" style="margin-top:12px"><button class="primary" type="submit">Save settings</button><span class="small muted" id="save-note"></span></div>
    </form>
    ${S.mode === "github" ? `<div class="card" style="margin-top:16px"><h3>One-tap buttons (optional GitHub token)</h3>
      <p class="small muted">Without a token, buttons open a pre-filled GitHub request you submit. With a fine-grained token (repository <b>${esc(gh.repo())}</b> only; permissions <b>Actions: Read and write</b>, <b>Contents: Read and write</b>) buttons start jobs directly. The token is stored only in this browser.</p>
      <div class="row"><input id="gh-token" type="password" autocomplete="off" placeholder="${gh.token() ? "Token saved in this browser" : "github_pat_…"}" style="flex:1;min-width:200px">
      <button type="button" id="save-token" class="small-btn">Save token</button><button type="button" id="clear-token" class="small-btn">Remove</button></div></div>` : ""}
    <h2>Recent jobs</h2>
    <div class="card table-wrap">${S.jobs.length ? `<table><tr><th>When</th><th>Job</th><th>Status</th><th>New</th><th>Summ.</th><th>Failed req.</th><th>By</th></tr>${S.jobs.slice(0, 15).map((j) => `<tr><td>${fmtDate(j.started)}</td><td>${esc(KIND_LABEL[j.kind] || j.kind)}</td><td><span class="pill ${j.status === "succeeded" ? "ok" : j.status === "failed" ? "bad" : ""}">${esc(j.status)}</span></td><td>${j.stats?.new_papers ?? ""}</td><td>${j.stats?.summarised ?? ""}</td><td>${j.failed_requests ?? ""}</td><td class="small">${esc(j.triggered_by || "")}</td></tr>`).join("")}</table>` : '<div class="empty">No jobs yet.</div>'}</div>`;
}
function catRow(c, i) {
  return `<div class="cat-row" data-cat="${i}">
    <div class="row between"><input name="cat_name" value="${esc(c.name)}" placeholder="Category name" style="flex:1"><button type="button" class="small-btn" data-del-cat="${i}">Remove</button></div>
    <label>Keywords (comma separated)</label><input name="cat_keywords" value="${esc((c.keywords || []).join(", "))}">
    <label>Search query</label><input name="cat_query" value="${esc(c.query || "")}"></div>`;
}
function readSettingsForm() {
  const f = $("#settings-form"), s = structuredClone(S.settings);
  s.schedule = { frequency: f.frequency.value, time_ist: f.time_ist.value || "07:00", weekly_day: f.weekly_day.value };
  for (const k of ["lookback_days", "min_relevance", "keep_threshold", "max_summaries_per_run"]) s[k] = +f[k].value;
  s.auto_summarise = f.auto_summarise.value === "true";
  s.ollama_model = f.ollama_model.value.trim() || "llama3.2:3b";
  for (const k of Object.keys(s.sources)) s.sources[k] = f[`src_${k}`].checked;
  s.categories = [...f.querySelectorAll(".cat-row")].map((row) => ({
    name: row.querySelector("[name=cat_name]").value.trim(),
    keywords: row.querySelector("[name=cat_keywords]").value.split(",").map((x) => x.trim()).filter(Boolean),
    query: row.querySelector("[name=cat_query]").value.trim(),
  })).filter((c) => c.name && c.keywords.length);
  const pairs = (txt, key) => txt.split("\n").map((l) => l.split("|").map((x) => x.trim())).filter((p) => p[0] && p[1]).map(([name, v]) => ({ name, [key]: v }));
  s.competitors = pairs(f.competitors.value, "query");
  s.rss_feeds = pairs(f.rss_feeds.value, "url");
  return s;
}
async function saveSettings(s) {
  if (S.mode === "local") {
    const r = await fetch("api/settings", { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(s) });
    if (!r.ok) throw new Error(await r.text());
    S.settings = await r.json();
    return "Saved.";
  }
  const json = JSON.stringify(s, null, 2) + "\n";
  if (gh.token()) {
    const cur = await gh.api(`/contents/config/settings.json?ref=${S.site.branch || "main"}`);
    await gh.api(`/contents/config/settings.json`, {
      method: "PUT", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ message: "Update radar settings from dashboard", content: btoa(unescape(encodeURIComponent(json))), sha: cur.sha, branch: S.site.branch || "main" }),
    });
    S.settings = s;
    return "Saved to GitHub. Applies from the next run (the site refreshes in ~1-2 min).";
  }
  const compact = JSON.stringify(s);
  const url = gh.issueUrl("settings", "```json\n" + compact + "\n```");
  if (url.length < 7800) { window.open(url, "_blank", "noopener"); return "GitHub opened - tap 'Submit new issue' to apply."; }
  await navigator.clipboard.writeText(json).catch(() => {});
  window.open(`https://github.com/${gh.repo()}/edit/${S.site.branch || "main"}/config/settings.json`, "_blank", "noopener");
  return "Settings copied to clipboard - paste them over the file on GitHub and commit.";
}

/* -------------------------------------------------------------- router */
async function render() {
  if (!S.loaded) return;
  const hash = location.hash.replace(/^#\/?/, "");
  const [view, id] = hash.split("/");
  document.querySelectorAll("#nav a").forEach((a) => a.classList.toggle("active", a.dataset.view === (view || "dashboard")));
  const app = $("#app");
  const active = document.activeElement;
  if (view === "papers" && $("#paper-list") && active && active.id?.startsWith("f-")) return; // don't clobber typing
  if (view === "assistant" && active && (active.id === "ask-q")) return;
  if (view === "settings" && $("#settings-form") && S._settingsRendered) return;
  S._settingsRendered = false;
  if (view === "papers") { app.innerHTML = viewPapers(); renderPaperList(); }
  else if (view === "assistant") app.innerHTML = id ? await viewAnswer(id) : viewAssistant();
  else if (view === "reports") app.innerHTML = id ? await viewReport(id) : viewReports();
  else if (view === "settings") { app.innerHTML = viewSettings(); S._settingsRendered = true; }
  else app.innerHTML = viewDashboard();
}

document.addEventListener("click", async (e) => {
  const t = e.target.closest("button, a");
  if (!t) return;
  if (t.dataset.run) { e.preventDefault(); await trigger(t.dataset.run); }
  else if (t.dataset.summarise) { e.preventDefault(); await trigger("summarise", { ids: [t.dataset.summarise] }); }
  else if (t.dataset.example) { $("#ask-q").value = t.dataset.example; $("#ask-q").focus(); }
  else if (t.id === "ask-deep") {
    const q = $("#ask-q").value.trim(); if (!q) { toast("Type a question first."); return; }
    S.chat.push({ q });
    const res = await trigger("ask", { question: q });
    const quick = localSearch(q).map((p, i) => ({ n: i + 1, ...p }));
    S.chat.push({ a: { papers: quick, pending: res ? (res.answer_id && S.mode === "local" ? "Searching live sources and writing the AI analysis… this answer will appear in 'Previous deep answers' when done." : res.viaIssue ? "Submit the GitHub request; the full answer is posted as a comment on it and appears under 'Previous deep answers' in a few minutes." : "Running on GitHub Actions; the full answer appears under 'Previous deep answers' in a few minutes.") : "Could not start the deep answer." } });
    S._settingsRendered = false; $("#ask-q").value = ""; $("#ask-q").blur(); render();
  }
  else if (t.id === "save-token") { try { localStorage.setItem(TOKEN_KEY, $("#gh-token").value.trim()); toast("Token saved in this browser."); } catch (_) { toast("This browser blocked storage."); } S._settingsRendered = false; render(); }
  else if (t.id === "clear-token") { try { localStorage.removeItem(TOKEN_KEY); } catch (_) {} toast("Token removed."); S._settingsRendered = false; render(); }
  else if (t.id === "add-cat") { $("#cat-list").insertAdjacentHTML("beforeend", catRow({ name: "", keywords: [], query: "" }, Date.now())); }
  else if (t.dataset.delCat) { t.closest(".cat-row").remove(); }
});
document.addEventListener("submit", async (e) => {
  e.preventDefault();
  if (e.target.id === "ask-form") {
    const q = $("#ask-q").value.trim(); if (!q) return;
    const papers = localSearch(q).map((p, i) => ({ n: i + 1, ...p }));
    S.chat.push({ q }, { a: { papers, ai_note: papers.length ? "Instant answer from the stored database only. Use 'Deep answer' for live search + AI analysis." : "Nothing in the database matches yet - try 'Deep answer' to search live sources." } });
    $("#ask-q").value = ""; $("#ask-q").blur(); render();
  } else if (e.target.id === "settings-form") {
    const note = $("#save-note");
    try { const s = readSettingsForm(); note.textContent = "Saving…"; note.textContent = await saveSettings(s); S._settingsRendered = true; }
    catch (err) { note.textContent = `Not saved: ${err.message}`; }
  }
});
document.addEventListener("input", (e) => {
  const id = e.target.id;
  if (!id?.startsWith("f-")) return;
  if (id === "f-q") F.q = e.target.value; if (id === "f-cat") F.cat = e.target.value; if (id === "f-src") F.src = e.target.value;
  if (id === "f-min") F.min = e.target.value; if (id === "f-sort") F.sort = e.target.value;
  if (id === "f-pre") { F.type = e.target.checked ? "pre" : ""; } if (id === "f-sum") { F.type = e.target.checked ? "sum" : ""; }
  renderPaperList();
});
window.addEventListener("hashchange", () => { S._settingsRendered = false; render(); window.scrollTo(0, 0); });

(async function init() {
  await detectMode();
  $("#mode-badge").textContent = S.mode === "local" ? "Local" : "GitHub Pages";
  await loadData();
  await render();
  if (S.mode === "local" && S.status.running) startPolling();
  if (S.mode === "github" && S.site.owner) { // pick up a run that is already in progress (one API call)
    gh.activeRun().then((run) => { if (run) { S.run = { kind: (run.display_title || "job").replace("[radar] ", ""), pct: 5, step: "Running on GitHub Actions", url: run.html_url }; render(); startPolling(); } }).catch(() => {});
  }
  if ("serviceWorker" in navigator && (location.protocol === "https:" || location.hostname === "localhost")) {
    navigator.serviceWorker.register("sw.js").catch(() => {});
  }
})();
