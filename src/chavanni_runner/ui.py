"""Single-page local UI for chavanni-runner (inline, no external assets)."""

from __future__ import annotations

UI_HTML = r'''<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Chavanni Runner</title>
<style nonce="__NONCE__">
/* Chavanni design tokens copied from frontend/src/styles/theme.css. */
:root {
  color-scheme: light dark;
  --cv-surface: #f3ead8;
  --cv-rail: #efe4cf;
  --cv-surface-raised: #f8f2e4;
  --cv-surface-sunken: #eadfc8;
  --cv-ink: #1b2748;
  --cv-ink-muted: #6a6254;
  --cv-rule: #d3c3a5;
  --cv-rule-strong: #b3a07e;
  --cv-accent: #a83424;
  --cv-accent-hover: #8c291c;
  --cv-accent-ink: #fff8ec;
  --cv-accent-soft: #f0ddd3;
  --cv-gold: #8a590a;
  --cv-gold-soft: #f4e5c8;
  --cv-gain: #1f5d43;
  --cv-gain-soft: #e2ede4;
  --cv-loss: #a83424;
  --cv-loss-soft: #f4dfd8;
  --cv-loss-ink: #fff8ec;
  --cv-warning: #8a590a;
  --cv-warning-ink: #fff8ec;
  --cv-warning-soft: #f7eacd;
  --cv-error: #a83424;
  --cv-error-ink: #fff8ec;
  --cv-error-soft: #f4dfd8;
  --cv-radius: 2px;
  --cv-font-body: "Inter", system-ui, -apple-system, "Segoe UI", sans-serif;
  --cv-font-heading: "Source Serif 4", "Iowan Old Style", Georgia, serif;
  --cv-font-mono: "IBM Plex Mono", ui-monospace, SFMono-Regular, Menlo, monospace;
}
@media (prefers-color-scheme: dark) {
  :root {
    --cv-surface: #10131c;
    --cv-rail: #131724;
    --cv-surface-raised: #171c2a;
    --cv-surface-sunken: #0d1018;
    --cv-ink: #ece6d8;
    --cv-ink-muted: #9a9586;
    --cv-rule: #2b3245;
    --cv-rule-strong: #3e475c;
    --cv-accent: #e0836c;
    --cv-accent-hover: #eb9b87;
    --cv-accent-ink: #1c0f0b;
    --cv-accent-soft: #33201d;
    --cv-gold: #dfa74b;
    --cv-gold-soft: #2e2515;
    --cv-gain: #64c99a;
    --cv-gain-soft: #142b23;
    --cv-loss: #e0836c;
    --cv-loss-soft: #321d19;
    --cv-loss-ink: #1c0f0b;
    --cv-warning: #e0aa50;
    --cv-warning-ink: #161816;
    --cv-warning-soft: #2c2414;
    --cv-error: #f08d7f;
    --cv-error-ink: #161816;
    --cv-error-soft: #331d1a;
  }
}
* { box-sizing: border-box; }
[hidden] { display: none !important; }
html, body { margin: 0; background: var(--cv-surface); color: var(--cv-ink); font: 400 14px/1.5 var(--cv-font-body); font-variant-numeric: tabular-nums; -webkit-font-smoothing: antialiased; }
h1, h2, h3, h4 { font-family: var(--cv-font-heading); font-weight: 600; letter-spacing: -0.015em; margin: 0 0 6px; }
h1 { font-size: 22px; }
h2 { font-size: 20px; }
h3 { font-size: 16px; }
h4 { font-size: 14px; }
p { margin: 0 0 8px; }
code, .mono, .micro { font-family: var(--cv-font-mono); font-variant-numeric: tabular-nums; }
code { font-size: 12px; background: var(--cv-surface-sunken); border: 1px solid var(--cv-rule); border-radius: var(--cv-radius); padding: 1px 4px; }
a { color: var(--cv-accent); }
button, select, input, textarea { font: inherit; color: inherit; }
button { cursor: pointer; border: 1px solid var(--cv-rule-strong); border-radius: var(--cv-radius); background: var(--cv-surface-raised); color: var(--cv-ink); padding: 6px 11px; transition: border-color 140ms ease-out, background-color 140ms ease-out; }
button:hover:not(:disabled) { border-color: var(--cv-ink-muted); }
button.primary { background: var(--cv-accent); border-color: var(--cv-accent); color: var(--cv-accent-ink); font-weight: 600; }
button.primary:hover:not(:disabled) { background: var(--cv-accent-hover); border-color: var(--cv-accent-hover); }
button.danger { color: var(--cv-loss); border-color: var(--cv-loss); background: transparent; }
button.danger:hover:not(:disabled) { background: var(--cv-loss-soft); }
button.link-btn { border: 0; background: transparent; padding: 0; color: var(--cv-accent); text-decoration: underline; cursor: pointer; }
button:disabled { opacity: .55; cursor: not-allowed; }
input, select, textarea { width: 100%; background: var(--cv-surface-raised); border: 1px solid var(--cv-rule-strong); border-radius: var(--cv-radius); padding: 6px 8px; }
input:focus-visible, select:focus-visible, textarea:focus-visible, button:focus-visible, a:focus-visible { outline: 2px solid var(--cv-accent); outline-offset: 2px; }
input[type="checkbox"], input[type="radio"] { width: auto; accent-color: var(--cv-accent); }
label { display: block; font-size: 12px; color: var(--cv-ink-muted); margin-bottom: 10px; }
label > span:first-child { display: block; margin-bottom: 3px; font-weight: 600; color: var(--cv-ink); }
textarea { min-height: 70px; resize: vertical; }
pre { margin: 0; background: var(--cv-surface-sunken); border: 1px solid var(--cv-rule); border-radius: var(--cv-radius); padding: 9px 10px; overflow: auto; max-height: 230px; white-space: pre-wrap; word-break: break-word; font-family: var(--cv-font-mono); font-size: 12px; }
.shell { display: grid; grid-template-columns: 220px minmax(0, 1fr); min-height: 100vh; }
.rail { background: var(--cv-rail); border-right: 1px solid var(--cv-rule); padding: 18px 14px; position: sticky; top: 0; height: 100vh; display: flex; flex-direction: column; gap: 18px; }
.brand { display: flex; align-items: center; gap: 9px; }
.seal { width: 32px; height: 32px; border: 1px solid var(--cv-rule-strong); border-radius: 50%; display: inline-flex; align-items: center; justify-content: center; font-family: var(--cv-font-heading); font-size: 18px; color: var(--cv-ink); background: var(--cv-surface-raised); }
.brand-title { font-family: var(--cv-font-heading); font-size: 18px; line-height: 1.05; display: block; }
.brand-sub { display: block; font-family: var(--cv-font-mono); font-size: 10px; text-transform: uppercase; letter-spacing: .08em; color: var(--cv-ink-muted); margin-top: 2px; }
nav#tabs { display: grid; gap: 4px; }
.nav-item { display: grid; grid-template-columns: 22px minmax(0, 1fr) auto; gap: 6px; align-items: center; text-align: left; border: 0; border-left: 2px solid transparent; border-radius: 0; background: transparent; padding: 7px 8px; color: var(--cv-ink-muted); }
.nav-item:hover { color: var(--cv-ink); background: var(--cv-surface-sunken); }
.nav-item.active { color: var(--cv-ink); border-left-color: var(--cv-accent); background: var(--cv-surface-raised); font-weight: 600; }
.nav-num, .nav-count { font-family: var(--cv-font-mono); font-size: 10px; font-weight: 400; }
.nav-count { color: var(--cv-ink-muted); }
.rail-foot { margin-top: auto; font-family: var(--cv-font-mono); font-size: 10px; color: var(--cv-ink-muted); text-transform: uppercase; letter-spacing: .05em; }
.main { min-width: 0; }
.topbar { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 8px; padding: 14px 24px; border-bottom: 1px solid var(--cv-rule); background: var(--cv-surface-raised); }
.topbar .muted { margin: 0; }
.content { max-width: 980px; margin: 0 auto; padding: 20px 24px 56px; }
.muted { color: var(--cv-ink-muted); font-size: 12px; }
.micro { font-size: 11px; text-transform: uppercase; letter-spacing: .06em; color: var(--cv-ink-muted); }
.card { background: var(--cv-surface-raised); border: 1px solid var(--cv-rule); border-radius: var(--cv-radius); padding: 16px; margin-bottom: 12px; }
.card-subtle { background: var(--cv-surface-sunken); }
.row { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 8px; }
.row-start { justify-content: flex-start; }
.pill-row { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; }
.stack { display: grid; gap: 10px; }
.grid2 { display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 10px; }
.badge { display: inline-block; border: 1px solid var(--cv-rule-strong); border-radius: var(--cv-radius); padding: 2px 6px; font-family: var(--cv-font-mono); font-size: 12px; font-weight: 600; line-height: 1.35; white-space: nowrap; color: var(--cv-ink-muted); background: var(--cv-surface); }
.badge.ok { color: var(--cv-gain); background: var(--cv-gain-soft); border-color: var(--cv-gain); }
.badge.warn { color: var(--cv-warning); background: var(--cv-warning-soft); border-color: var(--cv-warning); }
.badge.err { color: var(--cv-loss); background: var(--cv-loss-soft); border-color: var(--cv-loss); }
.notice { background: var(--cv-gain-soft); color: var(--cv-gain); border: 1px solid var(--cv-gain); padding: 9px 11px; border-radius: var(--cv-radius); margin-bottom: 12px; }
.error-banner { background: var(--cv-error-soft); color: var(--cv-error); border: 1px solid var(--cv-error); padding: 9px 11px; border-radius: var(--cv-radius); margin-bottom: 12px; white-space: pre-wrap; }
.callout { background: var(--cv-surface-sunken); border: 1px solid var(--cv-rule); border-left: 3px solid var(--cv-gold); border-radius: var(--cv-radius); padding: 9px 11px; margin: 8px 0 12px; font-size: 12.5px; }
.callout.warn { border-left-color: var(--cv-warning); }
.callout.err { border-left-color: var(--cv-loss); color: var(--cv-loss); }
.connection-readonly { margin-top: 8px; }
.connection-readonly dl { display: grid; grid-template-columns: minmax(120px, auto) minmax(0, 1fr); gap: 6px 12px; margin: 6px 0 10px; font-size: 12.5px; }
.connection-readonly dt { font-family: var(--cv-font-mono); font-size: 10px; text-transform: uppercase; letter-spacing: .05em; color: var(--cv-ink-muted); }
.connection-readonly dd { margin: 0; min-width: 0; overflow-wrap: anywhere; }
button.copied { border-color: var(--cv-gain); color: var(--cv-gain); background: var(--cv-gain-soft); }
.field-error { color: var(--cv-loss); font-size: 12px; margin-top: 3px; }
.field-hint { color: var(--cv-ink-muted); font-size: 12px; margin: 4px 0 8px; }
.form-actions { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; margin-top: 12px; }
.check-row { display: flex; align-items: center; gap: 8px; font-size: 13px; color: var(--cv-ink); }
.check-row input { flex: none; }
.check-row > span:first-child { display: inline; margin: 0; font-weight: 400; color: var(--cv-ink); }
details { margin: 8px 0; }
summary { cursor: pointer; font-weight: 600; }
.login-wrap { min-height: 100vh; display: flex; align-items: center; justify-content: center; padding: 20px; }
.login-card { max-width: 440px; width: 100%; }
.login-brand { display: flex; align-items: center; gap: 10px; margin-bottom: 14px; }
.wizard-card { border-color: var(--cv-accent); }
.wizard-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 10px; }
.steps { list-style: none; padding: 0; margin: 10px 0 14px; display: flex; flex-wrap: wrap; gap: 4px; border-bottom: 1px solid var(--cv-rule); padding-bottom: 8px; }
.step-link { border: 0; background: transparent; border-bottom: 2px solid transparent; border-radius: 0; padding: 4px 7px; display: inline-flex; gap: 5px; align-items: baseline; color: var(--cv-ink-muted); font-size: 12px; }
.step-link .step-num { font-family: var(--cv-font-mono); font-size: 10px; }
.step-link[aria-current="step"] { color: var(--cv-ink); border-bottom-color: var(--cv-accent); font-weight: 600; }
.step-link.done { color: var(--cv-ink); }
.step-title { margin: 4px 0 2px; outline: none; }
.step-title:focus { outline: 2px solid var(--cv-accent); outline-offset: 3px; }
.substep { margin-top: 14px; padding-top: 12px; border-top: 1px solid var(--cv-rule); }
.substep:first-of-type { margin-top: 8px; }
.substep-title { font-family: var(--cv-font-mono); font-size: 11px; text-transform: uppercase; letter-spacing: .05em; color: var(--cv-accent); margin-bottom: 6px; }
.plugin-options { border: 0; margin: 0; padding: 0; }
.plugin-options legend { font-size: 12px; color: var(--cv-ink-muted); margin-bottom: 6px; }
.plugin-option { display: block; border: 1px solid var(--cv-rule); background: var(--cv-surface); border-radius: var(--cv-radius); padding: 10px 11px; margin-bottom: 8px; cursor: pointer; color: var(--cv-ink); font-size: 13px; }
.plugin-option:hover { border-color: var(--cv-rule-strong); }
.plugin-option.selected { border-color: var(--cv-accent); background: var(--cv-surface-raised); }
.plugin-option-inner { display: grid; grid-template-columns: auto minmax(0, 1fr); gap: 9px; align-items: start; }
.plugin-option input { margin-top: 3px; }
.plugin-option-title { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; font-weight: 600; }
.plugin-option-desc { display: block; color: var(--cv-ink-muted); font-size: 12.5px; margin-top: 3px; }
.manifest-box { border: 1px solid var(--cv-rule); border-radius: var(--cv-radius); background: var(--cv-surface-sunken); padding: 8px 10px; margin-top: 7px; }
.manifest-head { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 6px; margin-bottom: 6px; }
.manifest-box pre { border: 0; padding: 0; background: transparent; max-height: 210px; }
.approval-summary { font-size: 12.5px; margin: 6px 0; color: var(--cv-ink); }
.token-state { display: inline-flex; align-items: center; gap: 6px; font-family: var(--cv-font-mono); font-size: 12px; margin-bottom: 8px; }
.edit-card { margin-top: 12px; border-color: var(--cv-rule-strong); background: var(--cv-surface); }
.instance-card .pill-row { justify-content: flex-end; }
.instance-card .run-args { margin-top: 8px; max-width: 440px; }
.log-box { margin-top: 12px; }
.log-box pre { max-height: 280px; }
.empty-state { border-style: dashed; }
.empty-state p { max-width: 65ch; }
.section-title { margin: 20px 0 8px; }
.section-title:first-child { margin-top: 0; }
.marketplace-card .source { word-break: break-word; }
.preview-card { border-color: var(--cv-accent); }
.diff-list { list-style: none; padding: 0; margin: 4px 0 8px; display: grid; gap: 3px; font-family: var(--cv-font-mono); font-size: 12px; overflow-wrap: anywhere; }
.diff-list .add { color: var(--cv-gain); }
.diff-list .remove { color: var(--cv-loss); }
.history-list { list-style: none; padding: 0; margin: 6px 0 0; display: grid; gap: 6px; }
.history-row { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 6px; padding: 7px 8px; border: 1px solid var(--cv-rule); border-radius: var(--cv-radius); background: var(--cv-surface-sunken); }
.history-row .meta { min-width: 0; overflow-wrap: anywhere; }
.history-row .muted { margin: 2px 0 0; }
.sr-only { position: absolute; width: 1px; height: 1px; padding: 0; margin: -1px; overflow: hidden; clip: rect(0, 0, 0, 0); white-space: nowrap; border: 0; }
@media (prefers-reduced-motion: reduce) { * { transition: none !important; } }
@media (max-width: 720px) {
  .shell { grid-template-columns: 1fr; }
  .rail { position: static; height: auto; border-right: 0; border-bottom: 1px solid var(--cv-rule); padding: 10px 12px; flex-direction: row; flex-wrap: wrap; align-items: center; gap: 8px 12px; }
  .brand { flex: 1; }
  nav#tabs { display: flex; flex-wrap: wrap; gap: 2px; width: 100%; order: 3; }
  .nav-item { border-left: 0; border-bottom: 2px solid transparent; padding: 5px 7px; grid-template-columns: auto auto auto; }
  .nav-item.active { border-left-color: transparent; border-bottom-color: var(--cv-accent); }
  .rail-foot { width: 100%; margin-top: 0; order: 4; }
  .topbar { padding: 10px 12px; }
  .content { padding: 14px 12px 40px; }
  .card { padding: 12px; }
  .steps { gap: 2px; }
  .step-link { padding: 4px 4px; }
  .instance-card .pill-row { justify-content: flex-start; }
  .grid2 { grid-template-columns: 1fr; }
}
</style>
</head>
<body>
<div id="login" hidden class="login-wrap">
  <div class="card login-card stack">
    <div class="login-brand">
      <span class="seal" aria-hidden="true">¼</span>
      <div><h1>Chavanni Runner</h1><span class="micro">Local extension runner</span></div>
    </div>
    <p class="muted">Paste the runner API token from <code>~/.config/chavanni-runner/api_token</code>, or open the authorized URL printed by <code>chavanni-runner serve</code>.</p>
    <label><span>Runner token</span><input id="login-token" type="password" autocomplete="off" spellcheck="false"></label>
    <div><button type="button" class="primary" id="login-btn">Open</button></div>
    <div id="login-error" class="error-banner" role="alert" hidden></div>
  </div>
</div>
<div id="app" class="shell" hidden>
  <aside class="rail">
    <div class="brand">
      <span class="seal" aria-hidden="true">¼</span>
      <div><span class="brand-title">Chavanni</span><span class="brand-sub">Runner</span></div>
    </div>
    <nav id="tabs" aria-label="Runner sections">
      <button type="button" class="nav-item tab" data-tab="extensions"><span class="nav-num">01</span><span>Extensions</span><span class="nav-count" id="count-extensions"></span></button>
      <button type="button" class="nav-item tab" data-tab="plugins"><span class="nav-num">02</span><span>Plugins</span><span class="nav-count" id="count-plugins"></span></button>
      <button type="button" class="nav-item tab" data-tab="marketplaces"><span class="nav-num">03</span><span>Marketplaces</span><span class="nav-count" id="count-marketplaces"></span></button>
    </nav>
    <div class="rail-foot" id="conn-badge">loopback only</div>
  </aside>
  <div class="main">
    <div class="topbar">
      <div class="muted" id="summary">Local extension runner</div>
      <div class="pill-row">
        <button type="button" id="refresh-btn">Refresh</button>
        <button type="button" id="sign-out-btn">Sign out</button>
      </div>
    </div>
    <main class="content">
      <div id="error" class="error-banner" role="alert" hidden></div>
      <div id="notice" class="notice" role="status" hidden></div>
      <div id="content"></div>
    </main>
  </div>
</div>
<script nonce="__NONCE__">
(function () {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const esc = (value) => String(value ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const TOKEN_KEY = "chavanniRunnerToken";
  let token = "";
  let state = {
    tab: "extensions",
    instances: [],
    plugins: [],
    installed: [],
    marketplaces: [],
    status: null,
    editingId: null,
    editDraft: null,
    replaceToken: false,
    logId: null,
    logText: "",
    updatePreview: null,
    historyOpen: {},
    wizard: null,
    notice: "",
    error: "",
    busy: false,
    runArgs: {},
  };
  let noticeTimer = null;

  function setNotice(msg) {
    state.notice = msg || "";
    if (noticeTimer) clearTimeout(noticeTimer);
    if (msg) noticeTimer = setTimeout(() => { state.notice = ""; renderNotice(); }, 4500);
    renderNotice();
  }
  function renderNotice() {
    const n = $("notice");
    n.hidden = !state.notice;
    n.textContent = state.notice || "";
    const e = $("error");
    e.hidden = !state.error;
    e.textContent = state.error || "";
  }
  function showLogin(error) {
    $("app").hidden = true;
    $("login").hidden = false;
    $("login-error").hidden = !error;
    $("login-error").textContent = error || "";
    $("login-token").focus();
  }
  function storeToken(value) {
    token = (value || "").trim();
    if (token) sessionStorage.setItem(TOKEN_KEY, token);
    else sessionStorage.removeItem(TOKEN_KEY);
  }
  async function api(path, options) {
    const opts = Object.assign({ method: options && options.method || "GET" }, options || {});
    const headers = Object.assign({}, opts.headers || {}, { Authorization: "Bearer " + token });
    if (opts.body !== undefined) headers["Content-Type"] = "application/json";
    opts.headers = headers;
    if (opts.body !== undefined) opts.body = JSON.stringify(opts.body);
    const res = await fetch(path, opts);
    let data = null;
    try { data = await res.json(); } catch (_) { data = null; }
    if (res.status === 401) {
      storeToken("");
      clearSecrets();
      showLogin("Runner token is missing or invalid.");
      throw new Error("Unauthorized");
    }
    if (!res.ok) {
      const msg = data && (data.error || data.detail) ? (data.error || data.detail) : ("Request failed (" + res.status + ")");
      throw new Error(String(msg));
    }
    return data;
  }
  async function run(fn) {
    if (state.busy) return;
    state.busy = true;
    state.error = "";
    renderError();
    renderWizardBusy();
    try { await fn(); }
    catch (err) { if (String(err && err.message) !== "Unauthorized") { state.error = String(err && err.message || err); } }
    finally { state.busy = false; renderError(); renderWizardBusy(); }
  }
  function renderError() {
    $("error").hidden = !state.error;
    $("error").textContent = state.error || "";
  }
  function compatibilityNotice(plugin, base) {
    const warnings = (plugin && plugin.compatibility && plugin.compatibility.warnings) || [];
    return warnings.length ? base + " " + warnings.join(" ") : base;
  }
  function renderWizardBusy() {
    const el = document.getElementById("wizard-busy");
    if (!el) return;
    const w = state.wizard;
    const label = w && w.busyLabel ? w.busyLabel : (state.busy ? "Working…" : "");
    el.textContent = label;
    el.hidden = !label;
  }
  function clearSecrets() {
    if (state.wizard) state.wizard = null;
    if (state.editDraft) state.editDraft = null;
    state.editingId = null;
    state.replaceToken = false;
    state.logId = null;
    state.error = "";
    state.notice = "";
  }
  function statusBadge(status) {
    const cls = status === "running" ? "ok" : (status === "backoff" || status === "failed" || status === "crash_loop" ? "err" : (status === "exited" ? "warn" : ""));
    return '<span class="badge ' + cls + '">' + esc(status || "stopped") + '</span>';
  }
  function installedRecord(id) {
    return (state.installed || []).find((p) => p.id === id) || null;
  }
  function availableRecord(id) {
    return (state.plugins || []).find((p) => p.id === id) || null;
  }
  function mergedPlugin(id) {
    const inst = installedRecord(id);
    const avail = availableRecord(id);
    if (!inst && !avail) return null;
    const base = avail || inst;
    return {
      id: id,
      name: base.name || (inst && inst.name) || id,
      description: (avail && avail.description) || (inst && inst.description) || "",
      marketplace: (avail && avail.marketplace) || (inst && inst.marketplace) || "",
      marketplace_title: (avail && avail.marketplace_title) || (inst && inst.marketplace_title) || "",
      official: Boolean(avail ? avail.official : inst && inst.official),
      trusted: Boolean(avail ? avail.trusted : inst && inst.trusted),
      mode: (inst && inst.mode) || (avail && avail.mode) || "service",
      env: ((inst && inst.env) || (avail && avail.env) || []).slice(),
      manifest_toml: (inst && inst.manifest_toml) || (avail && avail.manifest_toml) || "",
      usage: (inst && inst.usage) || (avail && avail.usage) || "",
      available_version: avail && avail.version,
      installed_version: inst && inst.version,
      installed: Boolean(inst),
      upgrade_available: Boolean(avail && avail.upgrade_available),
      has_installed_version_in_avail: Boolean(avail && avail.installed_version),
      history: (inst && inst.history) || [],
      activation_status: inst && inst.activation_status,
      activation_error: inst && inst.activation_error,
      pending_update: inst && inst.pending_update,
      compatibility: inst && inst.compatibility,
      used_by: state.instances.filter((x) => x.plugin_id === id).length,
    };
  }
  function pluginOptions() {
    const ids = [];
    for (const p of state.plugins || []) if (!ids.includes(p.id)) ids.push(p.id);
    for (const p of state.installed || []) if (!ids.includes(p.id)) ids.push(p.id);
    return ids.map((id) => mergedPlugin(id)).filter(Boolean).sort((a, b) => {
      if (a.installed !== b.installed) return a.installed ? -1 : 1;
      return a.name.localeCompare(b.name);
    });
  }
  function chavanniConnectionsUrl(raw) {
    try {
      const url = new URL(String(raw || "").trim());
      if (url.protocol !== "http:" && url.protocol !== "https:") return "";
      return url.origin + "/#settings?tab=connections";
    } catch (_) { return ""; }
  }
  function validHttpUrl(raw) {
    try {
      const url = new URL(String(raw || "").trim());
      return url.protocol === "http:" || url.protocol === "https:";
    } catch (_) { return false; }
  }
  function manifestSummary(toml) {
    const scopes = [];
    const actions = [];
    let section = "";
    for (const raw of String(toml || "").split(/\r?\n/)) {
      const line = raw.trim();
      if (!line || line.startsWith("#")) continue;
      if (line === "[scopes]") { section = "scopes"; continue; }
      if (line === "[[actions]]") { section = "actions"; continue; }
      if (line.startsWith("[")) { section = ""; continue; }
      if (section === "scopes") {
        const m = line.match(/^([A-Za-z0-9_-]+)\s*=\s*\[(.*)\]\s*$/);
        if (m) {
          const vals = Array.from(m[2].matchAll(/["']([^"']+)["']/g)).map((x) => x[1]);
          for (const val of vals) scopes.push(m[1] + ":" + val);
        }
      } else if (section === "actions") {
        const m = line.match(/^label\s*=\s*["']([^"']+)["']/);
        if (m) actions.push(m[1]);
      }
    }
    return { scopes: scopes, actions: actions };
  }
  function parseRunnerSetup(text) {
    const out = {};
    for (const raw of String(text || "").split(/\r?\n/)) {
      let line = raw.trim();
      if (!line || line.startsWith("#")) continue;
      if (line.startsWith("export ")) line = line.slice(7).trim();
      const m = line.match(/^(CHAVANNI_URL|CHAVANNI_EXTENSION_ID|CHAVANNI_TOKEN)\s*=\s*(.*?);?\s*$/);
      if (!m) continue;
      let val = m[2].trim();
      if ((val.startsWith('"') && val.endsWith('"')) || (val.startsWith("'") && val.endsWith("'"))) val = val.slice(1, -1);
      val = val.replace(/\\"/g, '"').replace(/\\'/g, "'");
      if (val) out[m[1]] = val;
    }
    return out;
  }
  function envFieldsHtml(plugin, editMode, envSet, draftEnv, scope) {
    const keys = (plugin && plugin.env) || [];
    if (!keys.length) return '<p class="muted">This plugin declares no local secret environment variables.</p>';
    return '<div class="grid2">' + keys.map((key) => {
      const hasDraft = draftEnv && draftEnv[key];
      const hasStored = envSet && envSet[key];
      const placeholder = editMode
        ? (hasStored ? "currently set — leave blank to keep" : "not set — leave blank to keep unset")
        : (hasDraft ? "saved in memory — leave blank to keep" : key);
      return '<label><span>' + esc(key) + (editMode && hasStored ? ' <em class="muted">set</em>' : '') + '</span><input type="password" autocomplete="off" spellcheck="false" data-env-key="' + esc(key) + '" data-env-scope="' + (editMode ? "edit" : "wizard") + '" placeholder="' + esc(placeholder) + '"></label>';
    }).join("") + '</div>';
  }
  async function refreshCore() {
    const [statusRes, instRes, plugRes, mktRes] = await Promise.all([
      api("/api/status"), api("/api/instances"), api("/api/plugins"), api("/api/marketplaces"),
    ]);
    state.status = statusRes;
    state.instances = instRes.instances || [];
    state.plugins = plugRes.available || [];
    state.installed = plugRes.installed || [];
    state.marketplaces = mktRes.marketplaces || [];
  }
  async function loadAll() {
    await run(async () => { await refreshCore(); render(); });
  }
  async function poll() {
    if (!token || document.hidden) return;
    if (state.busy || state.wizard || state.editingId !== null) return;
    const activeEl = document.activeElement;
    if (activeEl && ["INPUT", "TEXTAREA", "SELECT"].includes(activeEl.tagName)) return;
    if (state.tab === "marketplaces" && state.mktDraft && (state.mktDraft.name || state.mktDraft.source)) return;
    try {
      await refreshCore();
      if (state.logId !== null) await refreshLogs(false);
      render();
    } catch (_) { /* login/error handled by api */ }
  }
  function renderLogin() {
    if (!token) { showLogin(""); return; }
    $("login").hidden = true;
    $("app").hidden = false;
  }
  function renderTabs() {
    document.querySelectorAll("#tabs .tab").forEach((btn) => {
      const active = btn.dataset.tab === state.tab;
      btn.classList.toggle("active", active);
      btn.setAttribute("aria-current", active ? "page" : "false");
    });
    $("count-extensions").textContent = String(state.instances.length || "");
    $("count-plugins").textContent = String(state.installed.length || "");
    $("count-marketplaces").textContent = String(state.marketplaces.length || "");
  }
  function renderSummary() {
    const s = state.status || {};
    $("summary").textContent = s.version
      ? ("Runner v" + s.version + " · " + state.instances.length + " extension" + (state.instances.length === 1 ? "" : "s") +
         ", " + (s.running || 0) + " running · " + (s.plugins_installed || 0) + " plugin" +
         ((s.plugins_installed || 0) === 1 ? "" : "s") + " installed")
      : "Local extension runner";
  }
  function renderExtensions() {
    const wizardHtml = state.wizard ? renderWizard() : "";
    const cards = state.instances.map((inst) => renderInstanceCard(inst)).join("");
    const empty = state.instances.length === 0 && !state.wizard
      ? '<section class="card empty-state"><h3>Set up your first extension</h3>' +
        '<p class="muted">An extension is an installed plugin connected to Chavanni with its own ID and token. One plugin can be set up more than once (for example one connection per mailbox).</p>' +
        '<ol class="muted"><li>Choose a plugin — the runner installs its snapshot if needed.</li><li>Create a connection in Chavanni Settings → Connections using the plugin manifest.</li><li>Paste the connection setup and save.</li></ol>' +
        '<button type="button" class="primary" data-action="add-extension">Add extension</button></section>'
      : "";
    return '<div class="row"><div><h2>Extensions</h2><p class="muted">Plugins set up on this computer and connected to Chavanni.</p></div>' +
      '<button type="button" class="primary" data-action="add-extension">Add extension</button></div>' +
      wizardHtml + empty + cards;
  }
  function renderInstanceCard(inst) {
    const rt = inst.runtime || {};
    const editing = state.editingId === inst.id;
    const isTool = inst.plugin_mode === "tool";
    const status = rt.status || "stopped";
    const canStart = ["stopped", "exited", "failed", "crash_loop"].includes(status);
    let runtimeLine = "";
    if (rt.pid) runtimeLine = "pid " + rt.pid + (rt.uptime_seconds != null ? " · up " + rt.uptime_seconds + "s" : "");
    if (rt.restarts) runtimeLine += (runtimeLine ? " · " : "") + rt.restarts + " restart" + (rt.restarts === 1 ? "" : "s");
    if (rt.next_restart_seconds != null) runtimeLine += " · next restart in " + rt.next_restart_seconds + "s";
    if (rt.error) runtimeLine += " · " + rt.error;
    if (!isTool && inst.desired_state === "running" && status !== "running") runtimeLine += " · desired running";
    return '<article class="card instance-card" data-instance="' + esc(inst.id) + '">' +
      '<div class="row"><div><h3>' + esc(inst.name) + ' ' + statusBadge(status) + '</h3>' +
      '<div class="muted">' + esc(inst.id) + ' · plugin ' + esc(inst.plugin_name || inst.plugin_id) + ' v' + esc(inst.plugin_version) +
      ' (' + esc(inst.plugin_mode) + ') · extension ID <code>' + esc(inst.extension_id) + '</code></div>' +
      '<div class="muted">Chavanni ' + esc(inst.chavanni_url) + (isTool ? ' · working folder ' + esc(inst.workdir || 'home') : '') + '</div>' +
      (runtimeLine ? '<div class="muted">' + esc(runtimeLine) + '</div>' : '') +
      (isTool ? '<div class="run-args"><label><span>Run arguments</span><input type="text" data-run-args-id="' + esc(inst.id) + '" placeholder="relative to working folder, or absolute" value="' + esc(state.runArgs[inst.id] || "") + '" aria-label="Run arguments for ' + esc(inst.name) + '"></label></div>' : '') +
      '</div><div class="pill-row">' +
      (canStart ? '<button type="button" data-action="start" data-id="' + esc(inst.id) + '">' + (isTool ? "Run once" : "Start") + '</button>' : '') +
      (status === "running" || status === "backoff" || status === "crash_loop" ? '<button type="button" data-action="stop" data-id="' + esc(inst.id) + '">Stop</button>' : '') +
      (!isTool ? '<button type="button" data-action="restart" data-id="' + esc(inst.id) + '">Restart</button>' : '') +
      '<button type="button" data-action="logs" data-id="' + esc(inst.id) + '">Logs</button>' +
      '<button type="button" data-action="edit" data-id="' + esc(inst.id) + '">Edit</button>' +
      '<button type="button" class="danger" data-action="remove" data-id="' + esc(inst.id) + '">Remove extension</button>' +
      '</div></div>' +
      (isTool && inst.plugin_usage ? '<div class="muted">Tool usage: <code>' + esc(inst.plugin_usage) + '</code></div>' : '') +
      (editing ? renderEditForm(inst) : '') +
      (state.logId === inst.id ? '<div class="log-box"><div class="row"><h4>Logs · ' + esc(inst.name) + '</h4><button type="button" data-action="close-logs">Close logs</button></div><pre>' + esc(state.logText) + '</pre></div>' : '') +
      '</article>';
  }
  function renderWizard() {
    const w = state.wizard;
    const plugin = w.pluginId ? mergedPlugin(w.pluginId) : null;
    const steps = ["Choose plugin", "Connect to Chavanni", "Configure & start"];
    const stepsHtml = '<ol class="steps" aria-label="Extension setup steps">' + steps.map((label, i) => {
      const n = i + 1;
      const cls = n < w.step ? "step-link done" : "step-link";
      const current = n === w.step ? ' aria-current="step"' : "";
      const disabled = n > w.step ? " disabled" : "";
      return '<li><button type="button" class="' + cls + '" data-action="wizard-step" data-step="' + n + '"' + current + disabled + '><span class="step-num">0' + n + '</span><span>' + esc(label) + '</span></button></li>';
    }).join("") + '</ol>';
    let body = "";
    if (w.step === 1) body = renderWizardStep1();
    else if (w.step === 2) body = renderWizardStep2(plugin);
    else body = renderWizardStep3(plugin);
    return '<section class="card wizard-card" id="wizard" aria-label="Add extension">' +
      '<div class="wizard-head"><div><h2>Add extension</h2><div class="micro">Step ' + w.step + ' of 3 · ' + esc(steps[w.step - 1]) + '</div></div>' +
      '<button type="button" data-action="wizard-cancel">Cancel</button></div>' + stepsHtml +
      '<div id="wizard-error" class="error-banner" role="alert" tabindex="-1"' + (w.error ? '' : ' hidden') + '>' + esc(w.error || '') + '</div>' +
      '<div id="wizard-busy" class="callout" role="status" aria-live="polite"' + (w.busyLabel ? '' : ' hidden') + '>' + esc(w.busyLabel || '') + '</div>' +
      '<h3 class="step-title" id="wizard-step-title" tabindex="-1">Step ' + w.step + ' of 3 · ' + esc(steps[w.step - 1]) + '</h3>' +
      body + '</section>';
  }
  function renderWizardStep1() {
    const w = state.wizard;
    const options = pluginOptions();
    const selected = w.pluginId ? mergedPlugin(w.pluginId) : null;
    const official = (state.marketplaces || []).find((m) => m.official) || null;
    let html = '<fieldset class="plugin-options"><legend>Choose a plugin to set up. Plugins come from your configured marketplaces; installing copies an immutable snapshot.</legend>';
    if (official && official.status !== "ready") {
      html += '<div class="callout warn"><strong>Official marketplace is ' + esc(official.status || "pending") + '.</strong> ' +
        (official.error ? 'Last error: ' + esc(official.error) + '. ' : '') +
        (official.updated_at ? 'Last updated ' + esc(official.updated_at) + '. ' : '') +
        '<button type="button" data-action="refresh-official">Refresh marketplace</button></div>';
    }
    if (!options.length) {
      html += '<div class="callout"><p>No plugins are available yet. Wait for the official marketplace to finish fetching, or refresh it / add a custom marketplace.</p>' +
        '<div class="pill-row"><button type="button" class="primary" data-action="refresh-official">Refresh marketplace</button>' +
        '<button type="button" class="link-btn" data-action="go-marketplaces">Add a custom marketplace</button></div></div>';
    } else {
      html += options.map((p) => {
        const checked = w.pluginId === p.id;
        const marks = [];
        if (p.installed) marks.push('<span class="badge ok">installed v' + esc(p.installed_version) + '</span>');
        else marks.push('<span class="badge">not installed</span>');
        if (p.trusted) marks.push('<span class="badge ok">official first-party</span>');
        else marks.push('<span class="badge warn">' + (p.official ? 'official override — trust needed' : 'third-party') + '</span>');
        marks.push('<span class="badge">' + esc(p.mode) + '</span>');
        if (p.installed && p.upgrade_available) marks.push('<span class="badge warn">v' + esc(p.available_version) + ' available in Plugins</span>');
        return '<label class="plugin-option' + (checked ? ' selected' : '') + '"><span class="plugin-option-inner">' +
          '<input type="radio" name="wizard-plugin" value="' + esc(p.id) + '" data-plugin-radio' + (checked ? ' checked' : '') + '>' +
          '<span><span class="plugin-option-title">' + esc(p.name) + ' <span class="mono muted">' + esc(p.id) + '</span></span>' +
          '<span class="plugin-option-desc">' + esc(p.description || '') + '</span>' +
          '<span class="pill-row">' + marks.join('') + '</span></span></span></label>';
      }).join("");
    }
    html += '</fieldset>';
    if (selected && !selected.installed && !selected.trusted) {
      const market = selected.marketplace_title || selected.marketplace || "this marketplace";
      html += '<label class="check-row"><input type="checkbox" data-wizard-trust' + (w.trust ? ' checked' : '') + '><span>I trust ' + esc(market) + ' to run code on this computer.</span></label>';
    }
    if (selected && selected.installed && selected.upgrade_available) {
      html += '<div class="callout">Installed v' + esc(selected.installed_version) + ' will be used. v' + esc(selected.available_version) + ' is available; upgrading from Plugins can restart running extensions.</div>';
    }
    const canContinue = Boolean(selected) && (selected.installed || selected.trusted || w.trust) && !state.busy;
    const label = selected && !selected.installed ? (state.busy ? (w.busyLabel || "Installing…") : "Install & continue") : "Continue";
    html += '<div class="form-actions"><button type="button" data-action="wizard-cancel">Cancel</button>' +
      '<button type="button" class="primary" data-action="wizard-next"' + (canContinue ? '' : ' disabled') + '>' + esc(label) + '</button></div>';
    return html;
  }
  function wizardHasConnection(w) {
    return Boolean(w && w.draft.chavanni_url && w.draft.extension_id && w.draft.token);
  }
  function renderWizardStep2(plugin) {
    const w = state.wizard;
    const d = w.draft;
    const err = w.errors || {};
    const existing = plugin ? state.instances.filter((x) => x.plugin_id === plugin.id).length : 0;
    const summary = manifestSummary(plugin ? plugin.manifest_toml : "");
    const manifest = plugin ? plugin.manifest_toml : "";
    const manifestHtml = '<div class="manifest-box"><div class="manifest-head"><span class="micro">' + esc(plugin ? plugin.id : "plugin") + ' · chavanni-extension.toml</span>' +
      '<button type="button" data-action="copy-manifest" data-scope="wizard">Copy manifest</button></div>' +
      '<pre id="wizard-manifest">' + esc(manifest) + '</pre></div>';
    let guide = "";
    if (existing > 0) {
      guide += '<div class="callout"><strong>Already connected?</strong> This plugin is used by ' + existing + ' extension' + (existing === 1 ? '' : 's') +
        '. In Chavanni <strong>Settings → Connections</strong>, open the existing <strong>' + esc(plugin ? plugin.name : '') +
        '</strong> connection (under Extensions, choose <strong>Manage</strong> if its details are closed) and choose <strong>Add instance</strong> for another copy; then click <strong>Copy runner setup</strong> in the success panel and paste it in 2.2 below. ' +
        'For a first connection, use the manifest below.</div>' +
        '<details><summary>First connection? Copy the manifest</summary>' + manifestHtml + '</details>';
    } else {
      guide += '<p class="muted">In Chavanni open <strong>Settings → Connections</strong>, choose <strong>Add connection → Extension from manifest</strong>, and paste this manifest. Approve the scopes, create the connection, then click <strong>Copy runner setup</strong> in the success panel.</p>' + manifestHtml;
    }
    const approvals = [];
    if (summary.scopes.length) approvals.push("scopes: " + summary.scopes.join(", "));
    if (summary.actions.length) approvals.push("actions: " + summary.actions.join(", "));
    const received = wizardHasConnection(w);
    let connectionBlock = "";
    if (!received) {
      connectionBlock = '<label><span>Paste runner setup from Chavanni</span><textarea id="setup-paste" data-setup-paste rows="4" aria-invalid="' + (err.setup ? 'true' : 'false') + '"' + (err.setup ? ' aria-describedby="w-setup-error"' : '') + ' placeholder=\'export CHAVANNI_URL="..."&#10;export CHAVANNI_EXTENSION_ID="..."&#10;export CHAVANNI_TOKEN="..."\'></textarea></label>' +
        '<div class="field-hint">Click <strong>Copy runner setup</strong> in Chavanni and paste the whole block here. The runner reads the URL, extension ID and token from it; the token is kept only in memory and is never shown in the page.</div>' +
        (err.setup ? '<div class="field-error" id="w-setup-error">' + esc(err.setup) + '</div>' : '');
    } else {
      const connUrl = chavanniConnectionsUrl(d.chavanni_url);
      connectionBlock = '<div class="callout"><strong>Connection details received from Chavanni.</strong> These values are read-only because they came from the pasted setup.</div>' +
        '<div class="connection-readonly"><dl>' +
        '<dt>Chavanni URL</dt><dd><code>' + esc(d.chavanni_url) + '</code></dd>' +
        '<dt>Extension ID</dt><dd><code>' + esc(d.extension_id) + '</code></dd>' +
        '<dt>Extension token</dt><dd><span class="badge ok">received · hidden</span></dd>' +
        '</dl></div>' +
        '<div class="pill-row">' +
        (connUrl ? '<a href="' + esc(connUrl) + '" target="_blank" rel="noopener noreferrer">Open Chavanni Connections</a>' : '') +
        '<button type="button" data-action="clear-setup">Replace connection setup</button></div>';
    }
    return '<div class="substep"><div class="substep-title">2.1 Add the manifest in Chavanni</div>' + guide +
      (approvals.length ? '<p class="approval-summary"><strong>Chavanni will ask you to approve:</strong> ' + esc(approvals.join(" · ")) + '</p>' : '') +
      '</div>' +
      '<div class="substep"><div class="substep-title">2.2 Paste connection setup from Chavanni</div>' +
      connectionBlock +
      '</div>' +
      '<div class="form-actions"><button type="button" data-action="wizard-cancel">Cancel</button>' +
      '<button type="button" data-action="wizard-back">Back</button>' +
      '<button type="button" class="primary" data-action="wizard-next"' + (state.busy ? ' disabled' : '') + '>Continue</button></div>';
  }
  function renderWizardStep3(plugin) {
    const w = state.wizard;
    const d = w.draft;
    const err = w.errors || {};
    const isTool = plugin && plugin.mode === "tool";
    let html = '<div class="substep"><div class="substep-title">3.1 Extension name</div>' +
      '<label><span>Name this extension</span><input id="w-name" data-wizard-field="name" value="' + esc(d.name) + '" placeholder="' + esc(plugin ? plugin.name : "e.g. Home mailbox") + '" aria-invalid="' + (err.name ? 'true' : 'false') + '"' + (err.name ? ' aria-describedby="w-name-error"' : '') + '></label>' +
      (err.name ? '<div class="field-error" id="w-name-error">' + esc(err.name) + '</div>' : '') +
      '</div>';
    html += '<div class="substep"><div class="substep-title">3.2 ' + (isTool ? "Tool settings" : "Local secrets & start") + '</div>';
    if (isTool) {
      html += '<label><span>Working folder (optional; absolute path, blank uses home)</span><input id="w-workdir" data-wizard-field="workdir" value="' + esc(d.workdir) + '" placeholder="/path/to/statements"></label>' +
        '<p class="field-hint">Tools run on demand from their card after saving.</p>';
    } else {
      html += '<label class="check-row"><input type="checkbox" data-wizard-start' + (d.start ? ' checked' : '') + '><span>Start this service after saving</span></label>';
    }
    html += envFieldsHtml(plugin, false, null, d.env, "wizard");
    html += '</div>';
    return html + '<div class="form-actions"><button type="button" data-action="wizard-cancel">Cancel</button>' +
      '<button type="button" data-action="wizard-back">Back</button>' +
      '<button type="button" class="primary" id="wizard-submit" data-action="wizard-submit"' + (state.busy ? ' disabled' : '') + '>' +
      ((!isTool && d.start) ? "Create & start" : "Create extension") + '</button></div>';
  }
  function renderEditForm(inst) {
    const draft = state.editDraft || {};
    const isTool = inst.plugin_mode === "tool";
    const envKeys = inst.declared_env || [];
    const plugin = { env: envKeys };
    const manifest = inst.manifest_toml || "";
    return '<div class="card edit-card" id="edit-card"><div class="row"><h3 id="edit-title" tabindex="-1">Edit ' + esc(inst.name) + '</h3>' +
      '<button type="button" data-action="edit-close">Close</button></div>' +
      '<div class="substep"><div class="substep-title">1 · Connect to Chavanni</div>' +
      '<label><span>Chavanni URL</span><input data-edit-field="chavanni_url" value="' + esc(draft.chavanni_url ?? inst.chavanni_url) + '"></label>' +
      '<details><summary>Manifest for Chavanni Connections · v' + esc(inst.plugin_version) + ' (copy if updating)</summary>' +
      '<div class="manifest-box"><div class="manifest-head"><span class="micro">' + esc(inst.plugin_id) + ' · chavanni-extension.toml</span>' +
      '<button type="button" data-action="copy-manifest" data-scope="edit">Copy manifest</button></div>' +
      '<pre>' + esc(manifest) + '</pre></div></details>' +
      '<div class="grid2"><label><span>Extension ID</span><input data-edit-field="extension_id" value="' + esc(draft.extension_id ?? inst.extension_id) + '"></label>' +
      '<div><div class="token-state">Token: <span class="badge ' + (inst.has_token ? 'ok' : 'warn') + '">' + (inst.has_token ? 'set' : 'not set') + '</span></div>' +
      (!state.replaceToken
        ? '<button type="button" data-action="replace-token">Replace token</button>'
        : '<label><span>New extension token</span><input type="password" data-edit-field="token" autocomplete="off" spellcheck="false" placeholder="' + (draft.token ? 'Token saved in memory — paste to replace' : 'paste new token') + '"></label>') +
      '</div></div></div>' +
      '<div class="substep"><div class="substep-title">2 · Extension settings</div>' +
      '<label><span>Name</span><input data-edit-field="name" value="' + esc(draft.name ?? inst.name) + '"></label>' +
      (isTool ? '<label><span>Working folder (optional; absolute path, blank uses home)</span><input data-edit-field="workdir" value="' + esc(draft.workdir || "") + '" placeholder="/path/to/statements"></label>' : '') +
      '<p class="muted">Secret values are never returned by the API or pre-filled. Leave a secret field blank to keep the current value.</p>' +
      envFieldsHtml(plugin, true, inst.env_set, draft.env, "edit") +
      '</div>' +
      '<div class="form-actions"><button type="button" class="primary" data-action="save-instance" data-id="' + esc(inst.id) + '">Save</button>' +
      '<button type="button" data-action="edit-close">Cancel</button></div></div>';
  }
  function renderUpdatePreview() {
    const p = state.updatePreview;
    if (!p) return "";
    const target = p.target || {};
    const current = p.current || {};
    const manifest = p.manifest || {};
    const diff = manifest.diff || {};
    const runner = p.runner || {};
    const rdiff = runner.diff || {};
    const cmd = (value) => Array.isArray(value) ? value.map((x) => JSON.stringify(x)).join(" ") : String(value ?? "");
    const versionLabel = (v) => v ? ("v" + esc(v)) : "not installed";
    let body = "";
    if (p.up_to_date) {
      body = '<p class="muted">This snapshot is already installed.</p>';
    } else {
      const lines = [];
      const pushList = (label, item) => {
        if (!item) return;
        for (const value of (item.added || [])) lines.push('<li class="add">+ ' + esc(label) + ': ' + esc(value) + '</li>');
        for (const value of (item.removed || [])) lines.push('<li class="remove">- ' + esc(label) + ': ' + esc(value) + '</li>');
        for (const key of ["type_changed", "changed"]) {
          for (const value of (item[key] || [])) lines.push('<li>' + esc(label + " " + key.replace("_", " ")) + ': ' + esc(value) + '</li>');
        }
      };
      if (diff.contract) lines.push('<li>contract: ' + esc(diff.contract.from) + ' → ' + esc(diff.contract.to) + '</li>');
      pushList("requires", diff.requires);
      pushList("scopes", diff.scopes);
      pushList("settings", diff.settings);
      pushList("actions", diff.actions);
      for (const value of ((diff.limits || {}).changed || [])) lines.push('<li>limits changed: ' + esc(value) + '</li>');
      for (const value of (diff.other_changed || [])) lines.push('<li>changed field: ' + esc(value) + '</li>');
      if (lines.length) {
        body += '<div class="substep-title">Chavanni manifest changes</div><ul class="diff-list">' + lines.join("") + '</ul>' +
          '<p class="muted">If scopes, settings, or actions changed, update the connection manifest in Chavanni Settings → Connections after or alongside this update.</p>';
      } else {
        body += '<p class="muted">Manifest content is unchanged' + (manifest.version_only ? ' (version-only bump)' : '') + '.</p>';
      }
      const rlines = [];
      if (rdiff.mode) rlines.push('<li>mode: ' + esc(rdiff.mode.from) + ' → ' + esc(rdiff.mode.to) + '</li>');
      if (rdiff.command) rlines.push('<li>command: <code>' + esc(cmd(rdiff.command.from)) + '</code> → <code>' + esc(cmd(rdiff.command.to)) + '</code></li>');
      for (const value of ((rdiff.env || {}).added || [])) rlines.push('<li class="add">+ env: ' + esc(value) + '</li>');
      for (const value of ((rdiff.env || {}).removed || [])) rlines.push('<li class="remove">- env: ' + esc(value) + '</li>');
      if (rdiff.usage) rlines.push('<li>usage: ' + esc(rdiff.usage.from) + ' → ' + esc(rdiff.usage.to) + '</li>');
      if (rdiff.schema) rlines.push('<li>schema: ' + esc(rdiff.schema.from) + ' → ' + esc(rdiff.schema.to) + '</li>');
      if ((rdiff.other_changed || []).length) rlines.push('<li>other fields changed: ' + esc(rdiff.other_changed.join(", ")) + '</li>');
      if (rlines.length) body += '<div class="substep-title">Runner metadata changes</div><ul class="diff-list">' + rlines.join("") + '</ul>';
      if (p.restart_required) {
        body += '<p class="muted">Running service instances will restart: ' + esc((p.affected_instances || []).join(", ")) + '.</p>';
      }
      const comp = p.compatibility || {};
      if (comp.status && comp.status !== "ok" && comp.status !== "not_applicable") {
        const compLines = [
          ...(comp.errors || []).map((x) => '<div class="callout err">' + esc(x) + '</div>'),
          ...(comp.warnings || []).map((x) => '<div class="callout warn">' + esc(x) + '</div>'),
        ];
        if (comp.status === "needs_manifest") {
          compLines.unshift('<div class="callout warn">Chavanni connection manifest differs; applying will stage this update until you update the manifest in Chavanni Settings → Connections.</div>');
        } else if (comp.status === "needs_scopes") {
          compLines.unshift('<div class="callout warn">New scopes need approval; applying will stage this update until you approve them in Chavanni Settings → Connections.</div>');
        }
        body += compLines.join("");
      }
      if (p.blocked_reason) body += '<div class="callout warn">' + esc(p.blocked_reason) + '</div>';
      if (p.source_changed) body += '<div class="callout warn">Plugin source changed from <code>' + esc(current.marketplace || "") + '</code>' + (current.marketplace_source ? ' (<code>' + esc(current.marketplace_source) + '</code>)' : '') + ' to <code>' + esc(target.marketplace || "") + '</code> (<code>' + esc(target.marketplace_source || "local") + '</code>).</div>';
      if (p.trust_downgrade) body += '<div class="callout warn">This update lowers trust (the new snapshot is not trusted first-party code). Confirm trust to continue.</div>';
      else if (p.trust_required) body += '<div class="callout warn">This plugin comes from an untrusted marketplace and executes third-party code.</div>';
    }
    const blocked = Boolean(p.up_to_date || p.blocked_reason || (p.compatibility && p.compatibility.status === "blocked"));
    const actions = '<button type="button" class="primary" data-action="confirm-upgrade-plugin" data-id="' + esc(p.plugin_id) + '" data-trust="' + (p.trust_required ? "1" : "0") + '"' + (blocked ? ' disabled' : '') + '>Install update</button>' +
      '<button type="button" data-action="cancel-update-preview">Cancel</button>';
    return '<section class="card preview-card"><div class="row"><div><h3>Update preview · ' + esc(target.name || p.plugin_id) + '</h3>' +
      '<div class="muted">' + versionLabel(current.version) + ' → ' + versionLabel(target.version) + ' · ' + esc(target.marketplace || "") + '</div></div></div>' +
      body + '<div class="form-actions">' + actions + '</div></section>';
  }
  function renderPendingUpdate(p) {
    const pending = p.pending_update;
    if (!pending) return "";
    const target = pending.target || {};
    const comp = pending.compatibility || {};
    const items = pending.reason === "needs_manifest" ? (comp.needs_manifest || []) : (comp.needs_scopes || []);
    const rows = items.map((item) => {
      const url = item.url || "";
      const connUrl = chavanniConnectionsUrl(url);
      let detail = "";
      if (pending.reason === "needs_manifest") {
        detail = "Update the connection manifest for this extension in Chavanni Settings → Connections.";
      } else {
        detail = "Approve new scope" + ((item.pending_scopes || []).length === 1 ? "" : "s") + ": " + esc((item.pending_scopes || []).join(", ")) + ".";
      }
      return '<li>' + esc(item.name || item.id || "extension") + ' · ' + esc(url) + '<br>' + detail +
        (connUrl ? ' <a href="' + esc(connUrl) + '" target="_blank" rel="noopener noreferrer">Open Chavanni Connections</a>' : '') +
        '</li>';
    }).join("");
    const guidance = pending.reason === "needs_manifest"
      ? 'Copy the new manifest into each listed connection, then click Check & activate.'
      : 'Approve the new scopes for each listed extension, then click Check & activate.';
    return '<div class="callout warn pending-update"><div class="row"><div><strong>Update staged: v' + esc(target.version || "") + ' — ' +
      esc(pending.reason === "needs_manifest" ? "needs Chavanni manifest update" : "needs scope approval") + '</strong>' +
      '<div class="muted">Current snapshot v' + esc(p.installed_version || "") + ' remains active. ' + esc(guidance) + '</div>' +
      (rows ? '<ul class="diff-list">' + rows + '</ul>' : '') +
      '</div>' + (pending.reason === "needs_manifest" ? '<div class="pill-row"><button type="button" data-action="copy-pending-manifest" data-id="' + esc(p.id) + '">Copy manifest</button></div>' : '') + '</div></div>';
  }
  function renderPluginHistory(p) {
    const history = p.history || [];
    if (!history.length) return "";
    const rows = history.map((entry) => {
      const status = (entry.activation_status === "failed" ? '<span class="badge err">failed</span>' : '') +
        (entry.compatibility && entry.compatibility.status === "unverified" ? ' <span class="badge warn">unverified</span>' : '');
      const source = entry.marketplace_source ? ' · ' + entry.marketplace_source : '';
      return '<li class="history-row"><div class="meta"><span class="mono">v' + esc(entry.version) + '</span> <span class="muted">' + esc(entry.marketplace || '') + esc(source) + '</span> ' + status +
        '<div class="muted">' + esc(entry.activated_at || entry.installed_at || '') + (entry.activation_error ? ' · ' + esc(entry.activation_error) : '') + '</div></div>' +
        '<button type="button" data-action="rollback-plugin" data-id="' + esc(p.id) + '" data-to="' + esc(entry.digest || '') + '" data-version="' + esc(entry.version || '') + '">Roll back</button></li>';
    }).join("");
    return '<details data-history-id="' + esc(p.id) + '"' + (state.historyOpen[p.id] ? ' open' : '') + '><summary>Snapshots & rollback (' + history.length + ' previous)</summary><ul class="history-list">' + rows + '</ul></details>';
  }
  function renderPluginCard(p, installedGroup) {
    const marks = [];
    if (installedGroup) marks.push('<span class="badge ok">installed v' + esc(p.installed_version) + '</span>');
    else marks.push('<span class="badge">not installed</span>');
    if (p.trusted) marks.push('<span class="badge ok">official first-party</span>');
    else marks.push('<span class="badge warn">' + (p.official ? 'official override — trust needed' : 'third-party') + '</span>');
    marks.push('<span class="badge">' + esc(p.mode) + '</span>');
    if (p.installed && p.upgrade_available) marks.push('<span class="badge warn">v' + esc(p.available_version) + ' available</span>');
    if (installedGroup && p.activation_status === "failed") marks.push('<span class="badge err">activation failed</span>');
    if (installedGroup && p.compatibility && p.compatibility.status === "unverified") marks.push('<span class="badge warn">compatibility unverified</span>');
    let actions = "";
    if (!installedGroup) {
      actions = '<button type="button" class="primary" data-action="install-plugin" data-id="' + esc(p.id) + '" data-trust="' + (p.trusted ? "0" : "1") + '">Install</button>';
    } else {
      if (p.pending_update) {
        actions = '<button type="button" class="primary" data-action="check-activate-plugin" data-id="' + esc(p.id) + '">Check &amp; activate</button>';
        actions += '<button type="button" data-action="setup-plugin" data-id="' + esc(p.id) + '">Set up extension</button>';
      } else {
        actions = '<button type="button" class="primary" data-action="setup-plugin" data-id="' + esc(p.id) + '">Set up extension</button>';
      }
      if (p.upgrade_available) actions += '<button type="button" data-action="preview-plugin-upgrade" data-id="' + esc(p.id) + '">Preview update</button>';
      actions += '<button type="button" class="danger" data-action="uninstall-plugin" data-id="' + esc(p.id) + '">Uninstall</button>';
    }
    return '<article class="card"><div class="row"><div><h3>' + esc(p.name) + ' <span class="mono muted">' + esc(p.id) + '</span> ' + (installedGroup ? '' : '<span class="muted">v' + esc(p.available_version || p.installed_version || '') + '</span>') + '</h3>' +
      '<div class="muted">' + esc(p.description || '') + '</div>' +
      '<div class="pill-row">' + marks.join('') + '</div>' +
      ((p.env || []).length ? '<div class="muted">local env: <code>' + esc((p.env || []).join(", ")) + '</code></div>' : '') +
      (installedGroup && p.used_by ? '<div class="muted">Used by ' + p.used_by + ' extension' + (p.used_by === 1 ? '' : 's') + '</div>' : '') +
      (p.usage ? '<div class="muted">usage: <code>' + esc(p.usage) + '</code></div>' : '') +
      (installedGroup && p.activation_status === "failed" && p.activation_error ? '<div class="callout warn">Last activation failed: ' + esc(p.activation_error) + '</div>' : '') +
      (installedGroup && p.compatibility && (p.compatibility.warnings || []).length ? '<div class="callout warn">' + (p.compatibility.warnings || []).map((w) => esc(w)).join('<br>') + '</div>' : '') +
      (installedGroup ? renderPendingUpdate(p) : '') +
      (installedGroup ? renderPluginHistory(p) : '') +
      '</div><div class="pill-row">' + actions + '</div></div></article>';
  }
  function renderPlugins() {
    const options = pluginOptions();
    const installed = options.filter((p) => p.installed);
    const available = options.filter((p) => !p.installed);
    const installedHtml = installed.length
      ? installed.map((p) => renderPluginCard(p, true)).join("")
      : '<div class="card muted">No plugins installed yet. Add an extension from the Extensions tab to install one while connecting it.</div>';
    const availableHtml = available.length
      ? available.map((p) => renderPluginCard(p, false)).join("")
      : '<div class="card muted">No other plugins available.</div>';
    return '<div class="row"><div><h2>Plugins</h2><p class="muted">Installed snapshots and plugins available from your marketplaces.</p></div></div>' +
      renderUpdatePreview() +
      '<h3 class="section-title">Installed (' + installed.length + ')</h3>' + installedHtml +
      '<h3 class="section-title">Available to install (' + available.length + ')</h3>' + availableHtml;
  }
  function renderMarketplaces() {
    const rows = state.marketplaces.map((m) => {
      const official = !!m.official;
      const status = m.status || "ready";
      const statusBadge = status === "ready" ? '<span class="badge ok">ready</span>' : (status === "pending" ? '<span class="badge warn">pending</span>' : '<span class="badge err">error</span>');
      const trust = official ? (m.trusted ? '<span class="badge ok">first-party trusted</span>' : '<span class="badge warn">trust not confirmed</span>') : '<span class="badge warn">third-party</span>';
      return '<article class="card marketplace-card"><div class="row"><div><h3>' + esc(m.title || m.name) + ' <span class="mono muted">' + esc(m.name) + '</span> ' + statusBadge + '</h3>' +
        '<div class="muted">' + esc(m.description || '') + '</div>' +
        '<div class="muted source">' + esc(m.kind) + ' · ' + esc(m.plugin_count) + ' plugin' + (m.plugin_count === 1 ? '' : 's') + ' · ' + esc(m.source) + (m.updated_at ? ' · updated ' + esc(m.updated_at) : '') + '</div>' +
        (m.error ? '<div class="muted">Last refresh error: ' + esc(m.error) + '</div>' : '') +
        '<div class="pill-row">' + trust + '</div></div>' +
        '<div class="pill-row"><button type="button" data-action="update-marketplace" data-name="' + esc(m.name) + '">' + (official ? "Refresh" : "Update") + '</button>' +
        (official ? '' : '<button type="button" class="danger" data-action="remove-marketplace" data-name="' + esc(m.name) + '">Remove</button>') +
        '</div></div></article>';
    }).join("");
    const d = state.mktDraft || (state.mktDraft = { name: "", source: "" });
    return '<div class="row"><div><h2>Marketplaces</h2><p class="muted">The official first-party marketplace plus any local or Git marketplaces you add.</p></div></div>' + rows +
      '<section class="card"><h3>Add custom marketplace</h3><p class="muted">A folder or https/ssh Git URL containing <code>chavanni-marketplace.json</code> and plugin folders.</p>' +
      '<div class="grid2"><label><span>Marketplace name</span><input data-mkt-field="name" value="' + esc(d.name) + '" placeholder="e.g. my-market"></label>' +
      '<label><span>Source (local folder or Git URL)</span><input data-mkt-field="source" value="' + esc(d.source) + '" placeholder="/path/to/market or https://example.com/market.git"></label></div>' +
      '<div class="form-actions"><button type="button" class="primary" data-action="add-marketplace">Add marketplace</button></div></section>';
  }
  function render() {
    renderLogin();
    if (!token) return;
    renderSummary();
    renderTabs();
    if (state.tab === "extensions") $("content").innerHTML = renderExtensions();
    else if (state.tab === "plugins") $("content").innerHTML = renderPlugins();
    else $("content").innerHTML = renderMarketplaces();
    renderNotice();
    renderWizardBusy();
  }

  function openWizard(pluginId, forcedStep) {
    state.editingId = null; state.editDraft = null; state.logId = null; state.error = "";
    const id = pluginId || "";
    const plugin = id ? mergedPlugin(id) : null;
    const step = forcedStep || (plugin && plugin.installed ? 2 : 1);
    state.wizard = {
      step: step, pluginId: id, trust: false, error: "", urlNotice: "", errors: {}, busyLabel: "",
      draft: {
        chavanni_url: "", extension_id: "", token: "",
        name: plugin ? plugin.name : "", workdir: "", env: {}, start: true,
      },
    };
    state.tab = "extensions";
    render();
    if (step > 1) focusStep(); else focusFirstRadio();
  }
  function focusFirstRadio() {
    const el = document.querySelector('input[name="wizard-plugin"]:checked') || document.querySelector('input[name="wizard-plugin"]');
    if (el) el.focus();
    else document.getElementById("wizard-step-title")?.focus();
  }
  function focusStep() {
    const title = document.getElementById("wizard-step-title");
    if (title) { title.focus(); title.scrollIntoView({ block: "nearest" }); }
  }
  function focusWizardError() {
    const el = document.getElementById("wizard-error");
    if (el && !el.hidden) { el.focus(); return; }
    const first = document.querySelector("#wizard [aria-invalid='true']");
    if (first) first.focus(); else document.getElementById("wizard-step-title")?.focus();
  }
  function wizardDirty() {
    const w = state.wizard;
    if (!w) return false;
    const d = w.draft;
    const plugin = w.pluginId ? mergedPlugin(w.pluginId) : null;
    const defaultName = plugin ? (plugin.installed ? plugin.name : "") : "";
    return Boolean(
      d.extension_id || d.token || d.workdir || Object.values(d.env || {}).some(Boolean) ||
      (d.name && d.name !== defaultName) || d.chavanni_url
    );
  }
  function cancelWizard() {
    if (wizardDirty() && !window.confirm("Discard this extension setup? A plugin already installed stays installed and can be uninstalled from Plugins.")) return;
    state.wizard = null;
    render();
    const btn = document.querySelector('[data-action="add-extension"]');
    if (btn) btn.focus();
  }
  function validateWizardStep() {
    const w = state.wizard;
    const d = w.draft;
    const errors = {};
    if (w.step === 2) {
      if (!wizardHasConnection(w)) {
        errors.setup = "Paste the complete runner setup from Chavanni Connections (URL, extension ID and token).";
      } else if (!validHttpUrl(d.chavanni_url)) {
        errors.setup = "The pasted Chavanni URL is not a valid http:// or https:// URL.";
      }
    } else if (w.step === 3) {
      if (!d.name.trim()) errors.name = "Give this extension a name.";
    }
    w.errors = errors;
    return Object.keys(errors).length === 0;
  }
  async function wizardNext() {
    const w = state.wizard;
    if (!w) return;
    if (w.step === 1) {
      const plugin = mergedPlugin(w.pluginId);
      if (!plugin) return;
      if (!plugin.installed) {
        if (!plugin.trusted && !w.trust) return;
        await run(async () => {
          w.busyLabel = "Installing plugin snapshot…";
          w.error = "";
          render();
          try {
            await api("/api/plugins/" + encodeURIComponent(plugin.id) + "/install", {
              method: "POST", body: { trust: Boolean(w.trust), upgrade: false },
            });
            await refreshCore();
            const installed = state.installed.find((p) => p.id === plugin.id);
            if (installed && !w.draft.name) w.draft.name = installed.name || plugin.name;
            w.busyLabel = "";
            w.step = 2;
            render();
            focusStep();
          } catch (err) {
            w.busyLabel = "";
            w.error = String(err && err.message || err);
            render();
            focusWizardError();
          }
        });
        return;
      }
      if (!w.draft.name) w.draft.name = plugin.name || plugin.id;
      w.step = 2; w.error = ""; w.errors = {};
      render(); focusStep();
      return;
    }
    if (w.step === 2) {
      w.error = "";
      if (!validateWizardStep()) { render(); focusWizardError(); return; }
      w.step = 3; render(); focusStep();
    }
  }
  async function wizardSubmit() {
    const w = state.wizard;
    if (!w || w.step !== 3) return;
    const plugin = mergedPlugin(w.pluginId);
    if (!plugin) return;
    w.error = "";
    if (!validateWizardStep()) { render(); focusWizardError(); return; }
    await run(async () => {
      const d = w.draft;
      const body = {
        name: d.name.trim(), plugin_id: plugin.id, chavanni_url: d.chavanni_url.trim(),
        extension_id: d.extension_id.trim(), token: d.token.trim(), env: d.env || {}, start: false,
      };
      if (plugin.mode === "tool" && (d.workdir || "").trim()) body.workdir = d.workdir.trim();
      let rec;
      try {
        rec = await api("/api/instances", { method: "POST", body: body });
      } catch (err) {
        w.error = String(err && err.message || err);
        render();
        focusWizardError();
        return;
      }
      let startError = "";
      if (plugin.mode === "service" && d.start) {
        try {
          await api("/api/instances/" + encodeURIComponent(rec.id) + "/start", { method: "POST", body: {} });
        } catch (err) {
          startError = String(err && err.message || err);
        }
      }
      state.wizard = null;
      await refreshCore();
      render();
      const card = document.querySelector('article[data-instance="' + (window.CSS && CSS.escape ? CSS.escape(rec.id) : rec.id) + '"]');
      if (card) { card.tabIndex = -1; card.focus(); card.scrollIntoView({ block: "nearest" }); }
      const created = state.instances.find((x) => x.id === rec.id);
      if (startError) {
        state.error = "Extension created, but starting failed: " + startError;
        renderError();
      } else if (plugin.mode === "tool") {
        setNotice("Extension created. Run it from its card.");
      } else if (d.start && created && created.runtime && created.runtime.status === "running") {
        setNotice("Extension created and started.");
      } else {
        setNotice("Extension created.");
      }
    });
  }
  async function refreshOfficialMarketplace(renderAfter) {
    await run(async () => {
      const official = (state.marketplaces || []).find((m) => m.official);
      const name = official ? official.name : "chavanni-extensions";
      try {
        await api("/api/marketplaces/" + encodeURIComponent(name) + "/update", { method: "POST", body: {} });
      } catch (err) {
        state.error = String(err && err.message || err);
      }
      await refreshCore();
      if (renderAfter !== false) render();
    });
  }
  async function refreshLogs(renderAfter) {
    if (state.logId === null) return;
    try {
      const res = await api("/api/instances/" + encodeURIComponent(state.logId) + "/logs?lines=300");
      state.logText = res.text || "";
    } catch (err) {
      state.logText = "Could not load logs: " + (err && err.message || err);
    }
    if (renderAfter !== false) render();
  }
  async function handleAction(action, el) {
    const id = el.dataset.id || "";
    if (action === "add-extension") { openWizard(""); return; }
    if (action === "setup-plugin") { openWizard(id, 2); return; }
    if (action === "wizard-cancel") { cancelWizard(); return; }
    if (action === "wizard-step") {
      const w = state.wizard;
      const n = Number(el.dataset.step || "0");
      if (!w || !(n >= 1 && n < w.step)) return;
      w.step = n; w.error = ""; w.errors = {};
      render(); focusStep();
      return;
    }
    if (action === "wizard-back") {
      const w = state.wizard;
      if (!w || w.step <= 1) return;
      w.step -= 1; w.error = ""; w.errors = {}; w.urlNotice = "";
      render(); focusStep();
      return;
    }
    if (action === "wizard-next") { await wizardNext(); return; }
    if (action === "wizard-submit") { await wizardSubmit(); return; }
    if (action === "go-marketplaces") {
      if (state.wizard && wizardDirty() && !window.confirm("Discard this extension setup and open Marketplaces?")) return;
      state.wizard = null; state.tab = "marketplaces"; render(); return;
    }
    if (action === "refresh-official") { await refreshOfficialMarketplace(true); return; }
    if (action === "start" || action === "stop" || action === "restart") {
      await run(async () => {
        const body = {};
        const inst = state.instances.find((x) => x.id === id);
        if (action === "start" && inst && inst.plugin_mode === "tool") body.arguments = state.runArgs[id] || "";
        await api("/api/instances/" + encodeURIComponent(id) + "/" + action, { method: "POST", body });
        await refreshCore(); setNotice("Extension " + action + " requested."); render();
      });
      return;
    }
    if (action === "logs") {
      state.logId = state.logId === id ? null : id;
      state.editingId = null; state.editDraft = null;
      if (state.logId !== null) await run(async () => { await refreshLogs(false); render(); });
      else render();
      return;
    }
    if (action === "close-logs") { state.logId = null; render(); return; }
    if (action === "edit") {
      const inst = state.instances.find((x) => x.id === id);
      if (!inst) return;
      state.wizard = null;
      state.editingId = state.editingId === id ? null : id;
      state.editDraft = {
        name: inst.name, chavanni_url: inst.chavanni_url, extension_id: inst.extension_id,
        env: {}, workdir: inst.workdir || "", token: "",
      };
      state.replaceToken = false; state.logId = null;
      render();
      const title = document.getElementById("edit-title");
      if (title) { title.focus(); title.scrollIntoView({ block: "nearest" }); }
      return;
    }
    if (action === "edit-close") { state.editingId = null; state.editDraft = null; state.replaceToken = false; render(); return; }
    if (action === "replace-token") {
      state.replaceToken = true; render();
      document.querySelector('[data-edit-field="token"]')?.focus();
      return;
    }
    if (action === "save-instance") {
      await run(async () => {
        const draft = state.editDraft || {};
        if (!draft.name.trim()) { state.error = "Extension name cannot be empty."; return; }
        const body = {
          name: draft.name, chavanni_url: draft.chavanni_url, extension_id: draft.extension_id,
        };
        if (state.replaceToken && draft.token && draft.token.trim()) body.token = draft.token.trim();
        if (Object.values(draft.env || {}).some((v) => v)) body.env = Object.fromEntries(Object.entries(draft.env || {}).filter(([, v]) => v));
        const inst = state.instances.find((x) => x.id === id);
        if (inst && inst.plugin_mode === "tool") body.workdir = (draft.workdir || "").trim();
        await api("/api/instances/" + encodeURIComponent(id), { method: "PATCH", body: body });
        state.editingId = null; state.editDraft = null; state.replaceToken = false;
        await refreshCore(); setNotice("Extension saved."); render();
      });
      return;
    }
    if (action === "remove") {
      if (!window.confirm("Remove this extension? Its local secrets and logs will be deleted.")) return;
      await run(async () => {
        await api("/api/instances/" + encodeURIComponent(id), { method: "DELETE" });
        await refreshCore(); setNotice("Extension removed."); render();
      });
      return;
    }
    if (action === "install-plugin") {
      const trust = el.dataset.trust === "1";
      if (trust && !window.confirm("This plugin comes from an untrusted marketplace and will execute code on this machine. Continue?")) return;
      await run(async () => {
        const res = await api("/api/plugins/" + encodeURIComponent(id) + "/install", { method: "POST", body: { trust: trust, upgrade: false } });
        await refreshCore();
        if (res.restart_errors && res.restart_errors.length) {
          state.error = "Plugin installed, but some running extensions failed to restart: " + res.restart_errors.map((e) => e.id + ": " + e.error).join("; ");
        } else setNotice("Plugin installed. Use Set up extension to connect it.");
        render();
        renderError();
      });
      return;
    }
    if (action === "preview-plugin-upgrade") {
      await run(async () => {
        const p = mergedPlugin(id);
        let path = "/api/plugins/" + encodeURIComponent(id) + "/preview";
        if (p && p.marketplace) path += "?marketplace=" + encodeURIComponent(p.marketplace);
        const preview = await api(path);
        state.updatePreview = preview;
        render();
      });
      return;
    }
    if (action === "cancel-update-preview") {
      state.updatePreview = null;
      render();
      return;
    }
    if (action === "confirm-upgrade-plugin") {
      const trust = el.dataset.trust === "1";
      const preview = state.updatePreview || {};
      const target = preview.target || {};
      if (trust && !window.confirm("This update comes from an untrusted marketplace and will execute code on this machine. Continue?")) return;
      await run(async () => {
        const current = preview.current || {};
        const body = {
          trust: trust, upgrade: true, marketplace: target.marketplace,
          expected_digest: target.digest, expected_marketplace: target.marketplace,
          expected_source: target.marketplace_source || "",
          expected_official: Boolean(target.official), expected_trusted: Boolean(target.trusted),
          expected_current_digest: current.digest || "",
          expected_current_version: current.version || "",
          expected_current_marketplace: current.marketplace || "",
          expected_current_source: current.marketplace_source || "",
        };
        const res = await api("/api/plugins/" + encodeURIComponent(id) + "/upgrade", { method: "POST", body: body });
        state.updatePreview = null;
        await refreshCore();
        if (res.restart_errors && res.restart_errors.length) {
          state.error = "Plugin updated, but some running extensions failed to restart: " + res.restart_errors.map((e) => e.id + ": " + e.error).join("; ") + " Check logs or use Snapshots & rollback.";
        } else if (res.staged) {
          setNotice("Update staged to v" + (res.staged.target && res.staged.target.version ? res.staged.target.version : "") + "; follow the Chavanni connection steps in Plugins, then click Check & activate.");
        } else if (res.changed === false) {
          setNotice("Plugin is already at this snapshot; no changes made.");
        } else setNotice(compatibilityNotice(res.plugin, "Plugin upgraded to v" + (res.plugin && res.plugin.version ? res.plugin.version : "") + "."));
        render();
        renderError();
      });
      return;
    }
    if (action === "copy-pending-manifest") {
      const inst = installedRecord(id);
      const text = inst && inst.pending_update ? inst.pending_update.target_manifest_toml : "";
      if (!text) { setNotice("No staged manifest available to copy."); return; }
      try {
        await navigator.clipboard.writeText(text);
        flashButton(el, "Copied");
        setNotice("Staged manifest copied.");
      } catch (_) {
        flashButton(el, "Copy failed");
        setNotice("Could not copy automatically; copy the manifest from the marketplace or CLI.");
      }
      return;
    }
    if (action === "check-activate-plugin") {
      const p = mergedPlugin(id);
      const pending = p && p.pending_update;
      if (!pending) return;
      const target = pending.target || {};
      const current = pending.current || {};
      const trust = !target.trusted;
      if (trust && !window.confirm("This update comes from an untrusted marketplace and will execute code on this machine. Continue?")) return;
      await run(async () => {
        const res = await api("/api/plugins/" + encodeURIComponent(id) + "/upgrade", {
          method: "POST",
          body: {
            trust: trust, upgrade: true, marketplace: target.marketplace,
            expected_digest: target.digest, expected_marketplace: target.marketplace,
            expected_source: target.marketplace_source || "",
            expected_official: Boolean(target.official), expected_trusted: Boolean(target.trusted),
            expected_current_digest: current.digest || "",
            expected_current_version: current.version || "",
            expected_current_marketplace: current.marketplace || "",
            expected_current_source: current.marketplace_source || "",
          },
        });
        await refreshCore();
        if (res.restart_errors && res.restart_errors.length) {
          state.error = "Plugin updated, but some running extensions failed to restart: " + res.restart_errors.map((e) => e.id + ": " + e.error).join("; ") + " Check logs or use Snapshots & rollback.";
        } else if (res.staged) {
          setNotice("Update is still staged; complete the Chavanni connection steps and try again.");
        } else {
          setNotice(compatibilityNotice(res.plugin, "Plugin upgraded to v" + (res.plugin && res.plugin.version ? res.plugin.version : "") + "."));
        }
        render();
        renderError();
      });
      return;
    }
    if (action === "rollback-plugin") {
      const version = el.dataset.version || "previous";
      if (!window.confirm("Roll back plugin to v" + version + "? Running service instances will restart.")) return;
      await run(async () => {
        const res = await api("/api/plugins/" + encodeURIComponent(id) + "/rollback", { method: "POST", body: { to: el.dataset.to || undefined } });
        state.updatePreview = null;
        await refreshCore();
        if (res.restart_errors && res.restart_errors.length) {
          state.error = "Plugin rolled back, but some running extensions failed to restart: " + res.restart_errors.map((e) => e.id + ": " + e.error).join("; ") + " Check logs or use Snapshots & rollback again.";
        } else setNotice(compatibilityNotice(res.plugin, "Plugin rolled back to v" + (res.plugin && res.plugin.version ? res.plugin.version : version) + "."));
        render();
        renderError();
      });
      return;
    }
    if (action === "uninstall-plugin") {
      if (!window.confirm("Uninstall plugin? Extensions using it must be removed first.")) return;
      await run(async () => {
        await api("/api/plugins/" + encodeURIComponent(id), { method: "DELETE" });
        await refreshCore(); setNotice("Plugin uninstalled."); render();
      });
      return;
    }
    if (action === "add-marketplace") {
      await run(async () => {
        const d = state.mktDraft || {};
        if (!d.name || !d.source) throw new Error("Marketplace name and source are required.");
        await api("/api/marketplaces", { method: "POST", body: { name: d.name, source: d.source } });
        state.mktDraft = { name: "", source: "" };
        await refreshCore(); setNotice("Marketplace added."); render();
      });
      return;
    }
    if (action === "update-marketplace") {
      await run(async () => {
        await api("/api/marketplaces/" + encodeURIComponent(el.dataset.name) + "/update", { method: "POST", body: {} });
        await refreshCore(); setNotice("Marketplace updated."); render();
      });
      return;
    }
    if (action === "remove-marketplace") {
      if (!window.confirm("Remove this marketplace? Installed plugins must be uninstalled first.")) return;
      await run(async () => {
        await api("/api/marketplaces/" + encodeURIComponent(el.dataset.name), { method: "DELETE" });
        await refreshCore(); setNotice("Marketplace removed."); render();
      });
      return;
    }
    if (action === "clear-setup") {
      const w = state.wizard;
      if (!w) return;
      w.draft.chavanni_url = ""; w.draft.extension_id = ""; w.draft.token = "";
      w.errors = {}; w.error = ""; w.urlNotice = "";
      render();
      const ta = document.querySelector("[data-setup-paste]");
      if (ta) ta.focus();
      return;
    }
    if (action === "copy-manifest") {
      let text = "";
      if (el.dataset.scope === "wizard") {
        const plugin = state.wizard ? mergedPlugin(state.wizard.pluginId) : null;
        text = plugin ? plugin.manifest_toml : "";
      } else {
        const inst = state.instances.find((x) => x.id === state.editingId);
        text = inst ? inst.manifest_toml : "";
      }
      if (!text) { setNotice("No manifest available to copy."); return; }
      try {
        await navigator.clipboard.writeText(text);
        flashButton(el, "Copied");
        setNotice("Manifest copied.");
      } catch (_) {
        flashButton(el, "Copy failed");
        setNotice("Could not copy automatically; select the manifest text and copy it.");
      }
      return;
    }
    if (action === "sign-out") {
      storeToken(""); clearSecrets(); $("login-token").value = ""; showLogin(""); return;
    }
  }
  function flashButton(el, label) {
    const original = el._copyOriginal || el.textContent;
    el._copyOriginal = original;
    el.textContent = label;
    el.classList.add("copied");
    if (el._copyTimer) clearTimeout(el._copyTimer);
    el._copyTimer = setTimeout(() => {
      if (el.isConnected) {
        el.textContent = original;
        el.classList.remove("copied");
      }
    }, 1600);
  }
  function onSetupPaste(textarea) {
    const w = state.wizard;
    if (!w || w.step !== 2) return;
    const parsed = parseRunnerSetup(textarea.value);
    if (!parsed.CHAVANNI_URL || !parsed.CHAVANNI_EXTENSION_ID || !parsed.CHAVANNI_TOKEN) return;
    if (!validHttpUrl(parsed.CHAVANNI_URL)) {
      w.errors = { setup: "The pasted Chavanni URL is not a valid http:// or https:// URL." };
      w.error = "";
      w.draft.chavanni_url = ""; w.draft.extension_id = ""; w.draft.token = "";
      render();
      focusWizardError();
      return;
    }
    w.draft.chavanni_url = parsed.CHAVANNI_URL.trim();
    w.draft.extension_id = parsed.CHAVANNI_EXTENSION_ID.trim();
    w.draft.token = parsed.CHAVANNI_TOKEN;
    w.errors = {}; w.error = ""; w.urlNotice = "";
    render();
    focusStep();
  }
  document.addEventListener("click", (ev) => {
    const tabBtn = ev.target.closest("#tabs [data-tab]");
    if (tabBtn) {
      const nextTab = tabBtn.dataset.tab;
      if (state.wizard && wizardDirty() && !window.confirm("Discard this extension setup and leave Extensions?")) return;
      if (nextTab !== "extensions") state.wizard = null;
      state.tab = nextTab;
      state.error = ""; state.editingId = null; state.editDraft = null; state.replaceToken = false; state.logId = null;
      render();
      run(async () => { await refreshCore(); render(); });
      return;
    }
    const actionBtn = ev.target.closest("[data-action]");
    if (actionBtn) {
      ev.preventDefault();
      void handleAction(actionBtn.dataset.action, actionBtn);
    }
  });
  document.addEventListener("toggle", (ev) => {
    const t = ev.target;
    if (t && t.matches && t.matches("details[data-history-id]")) {
      state.historyOpen[t.dataset.historyId] = Boolean(t.open);
    }
  }, true);
  document.addEventListener("input", (ev) => {
    const t = ev.target;
    if (t.dataset.wizardField && state.wizard) {
      state.wizard.draft[t.dataset.wizardField] = t.value;
      if (state.wizard.errors) delete state.wizard.errors[t.dataset.wizardField];
    }
    if (t.dataset.envScope === "wizard" && t.dataset.envKey && state.wizard) {
      state.wizard.draft.env = state.wizard.draft.env || {};
      state.wizard.draft.env[t.dataset.envKey] = t.value;
    }
    if (t.dataset.setupPaste !== undefined) onSetupPaste(t);
    if (t.dataset.editField && state.editDraft) {
      state.editDraft[t.dataset.editField] = t.value;
    }
    if (t.dataset.envScope === "edit" && t.dataset.envKey && state.editDraft) {
      state.editDraft.env = state.editDraft.env || {};
      state.editDraft.env[t.dataset.envKey] = t.value;
    }
    if (t.dataset.mktField && state.mktDraft) state.mktDraft[t.dataset.mktField] = t.value;
    if (t.dataset.runArgsId) state.runArgs[t.dataset.runArgsId] = t.value;
  });
  document.addEventListener("change", (ev) => {
    const t = ev.target;
    if (t.matches && t.matches("input[data-plugin-radio]") && state.wizard) {
      state.wizard.pluginId = t.value;
      state.wizard.trust = false;
      state.wizard.error = "";
      state.wizard.errors = {};
      state.wizard.urlNotice = "";
      state.wizard.draft.extension_id = "";
      state.wizard.draft.token = "";
      state.wizard.draft.env = {};
      state.wizard.draft.workdir = "";
      const p = mergedPlugin(t.value);
      if (p && p.installed) state.wizard.draft.name = p.name || state.wizard.draft.name;
      render();
      const radio = document.querySelector('input[name="wizard-plugin"][value="' + (window.CSS && CSS.escape ? CSS.escape(t.value) : t.value) + '"]');
      if (radio) radio.focus();
      return;
    }
    if (t.matches && t.matches("[data-wizard-trust]") && state.wizard) {
      state.wizard.trust = Boolean(t.checked);
      const next = document.querySelector('[data-action="wizard-next"]');
      if (next) {
        const p = mergedPlugin(state.wizard.pluginId);
        next.disabled = !(p && (p.installed || p.trusted || state.wizard.trust));
      }
      return;
    }
    if (t.matches && t.matches("[data-wizard-start]") && state.wizard) {
      state.wizard.draft.start = Boolean(t.checked);
      const btn = document.getElementById("wizard-submit");
      if (btn) btn.textContent = t.checked ? "Create & start" : "Create extension";
      return;
    }
  });
  document.addEventListener("keydown", (ev) => {
    if (!state.wizard) return;
    if (ev.key === "Escape") { ev.preventDefault(); cancelWizard(); return; }
    if (ev.key === "Enter" && ev.target && ev.target.matches && ev.target.matches("input, select")) {
      if (ev.target.type === "checkbox" || ev.target.type === "radio") return;
      ev.preventDefault();
      const w = state.wizard;
      if (w.step === 3) { void wizardSubmit(); }
      else { void wizardNext(); }
    }
  });
  $("refresh-btn").addEventListener("click", () => { if (token) void loadAll(); });
  $("sign-out-btn").addEventListener("click", () => {
    storeToken(""); clearSecrets(); $("login-token").value = ""; render(); showLogin("");
  });
  $("login-btn").addEventListener("click", () => {
    storeToken($("login-token").value);
    $("login-token").value = "";
    if (!token) { showLogin("Paste the runner token."); return; }
    $("login-error").hidden = true;
    void loadAll();
  });
  $("login-token").addEventListener("keydown", (ev) => { if (ev.key === "Enter") $("login-btn").click(); });
  (function initToken() {
    const hash = window.location.hash || "";
    const params = new URLSearchParams(hash.startsWith("#") ? hash.slice(1) : hash);
    const fromHash = params.get("token");
    const saved = sessionStorage.getItem(TOKEN_KEY) || "";
    storeToken(fromHash || saved);
    if (fromHash) {
      try { window.history.replaceState(null, "", window.location.pathname + window.location.search); } catch (_) {}
    }
    window.setInterval(poll, 3000);
    if (!token) { showLogin(""); return; }
    $("login").hidden = true; $("app").hidden = false;
    void loadAll();
  })();
})();
</script>
</body>
</html>'''
