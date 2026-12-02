"use strict";
/* Shared helpers. Everything that shows server data uses textContent / text nodes (never innerHTML),
   so chat messages or names typed by visitors can never run as code in a staff member's browser. */

const S = { token: null, role: null, name: null };
try {
  const saved = JSON.parse(sessionStorage.getItem("viit_auth") || "null");
  if (saved) Object.assign(S, saved);
} catch (e) { /* storage blocked: login simply won't survive a reload */ }

const hooks = { refreshBadges() {}, setUnread() {} };

function saveAuth() {
  try { sessionStorage.setItem("viit_auth", JSON.stringify({ token: S.token, role: S.role, name: S.name })); } catch (e) {}
}
function setAuth(t) { S.token = t.access_token; S.role = t.role; S.name = t.full_name; saveAuth(); }
function logout(msg) {
  S.token = S.role = S.name = null;
  try { sessionStorage.removeItem("viit_auth"); } catch (e) {}
  location.hash = "#/login";
  if (msg) toast(msg, "err");
}
const isStaff = () => S.role === "counsellor" || S.role === "admin";

function el(tag, attrs, ...kids) {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v == null || v === false) continue;
    if (k === "class") n.className = v;
    else if (k === "text") n.textContent = v;
    else if (k.startsWith("on")) n.addEventListener(k.slice(2), v);
    else if (v === true) n.setAttribute(k, "");
    else n.setAttribute(k, v);
  }
  const add = (c) => {
    if (c == null || c === false) return;
    if (Array.isArray(c)) c.forEach(add);
    else n.append(c.nodeType ? c : document.createTextNode(String(c)));
  };
  kids.forEach(add);
  return n;
}
const clear = (n) => { while (n.firstChild) n.removeChild(n.firstChild); return n; };

async function api(path, opts) {
  const { method = "GET", json, form, raw } = opts || {};
  const headers = {};
  if (S.token) headers.Authorization = "Bearer " + S.token;
  let body;
  if (json !== undefined) { headers["Content-Type"] = "application/json"; body = JSON.stringify(json); }
  else if (form) body = form;
  const r = await fetch(path, { method, headers, body });
  if (r.status === 401 && S.token && !path.startsWith("/auth/") && !path.startsWith("/chat")) {
    logout("Your session expired. Please log in again.");
    throw new Error("Session expired");
  }
  if (!r.ok) {
    let msg = r.status === 429 ? "Too many requests. Please wait a minute and try again." : r.statusText || "Something went wrong";
    try {
      const d = await r.json();
      if (typeof d.detail === "string") msg = d.detail;
      else if (Array.isArray(d.detail)) msg = d.detail.map((x) => (x.loc ? x.loc.slice(-1)[0] + ": " : "") + x.msg).join("; ");
    } catch (e) {}
    throw new Error(msg);
  }
  return raw ? r : r.json();
}

function toast(msg, kind) {
  let box = document.querySelector(".toasts");
  if (!box) { box = el("div", { class: "toasts", role: "status", "aria-live": "polite" }); document.body.append(box); }
  const t = el("div", { class: "toast " + (kind === "err" ? "err" : ""), text: msg });
  box.append(t);
  setTimeout(() => t.remove(), kind === "err" ? 6000 : 3500);
}
const fail = (e) => toast(e.message || String(e), "err");

function modal(title, body, onClose) {
  const close = () => { overlay.remove(); document.removeEventListener("keydown", onKey); if (onClose) onClose(); };
  const onKey = (e) => { if (e.key === "Escape") close(); };
  const overlay = el("div", { class: "overlay", onclick: (e) => { if (e.target === overlay) close(); } },
    el("div", { class: "modal", role: "dialog", "aria-modal": "true", "aria-label": title },
      el("div", { class: "modal-head" }, el("h2", { text: title }), el("button", { class: "small", onclick: close, "aria-label": "Close" }, "Close")),
      body));
  document.addEventListener("keydown", onKey);
  document.body.append(overlay);
  return { close };
}

function fmtDate(iso) {
  if (!iso) return "";
  const d = new Date(iso);
  return isNaN(d) ? String(iso) : d.toLocaleString([], { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" });
}
const badge = (text, kind) => el("span", { class: "badge " + (kind || ""), text });
const sevKind = (s) => ({ error: "err", warning: "warn", info: "info" }[s] || "");
const label = (s) => String(s || "").replace(/_/g, " ").replace(/^./, (c) => c.toUpperCase());

const REASON = {
  low_confidence: "Not found in FAQ", user_requested: "Asked for a person",
  model_unsure: "Needs a person's answer", assistant_error: "Assistant unavailable",
  model_partial: "Answered, please confirm",
};
const FLAG_LABEL = {
  NAME_MISMATCH: "Name mismatch", NAME_UNREADABLE: "Name unreadable", MARKS_OUT_OF_RANGE: "Marks out of range",
  MARKS_UNREADABLE: "Marks unreadable", MARKS_TOTAL_MISMATCH: "Totals do not add up",
  BELOW_MIN_PERCENTAGE: "Below minimum %", MAX_MARKS_DERIVED: "Max marks added up",
  MAX_MARKS_MISMATCH: "Max marks differ", SUBJECT_TABLE_INCOMPLETE: "Subject table incomplete",
  YEAR_IN_FUTURE: "Year in the future", YEAR_TOO_OLD: "Old certificate", DOB_IMPLAUSIBLE: "Unusual date of birth",
  DOB_UNREADABLE: "Date of birth unreadable", DOC_TYPE_MISMATCH: "Wrong document type",
  EXTRACTION_FAILED: "Could not read document", RANK_MISMATCH: "Rank differs from staff entry",
  RANK_UNREADABLE: "Rank unreadable", MARKS_DIFFER_FROM_STAFF: "Marks differ from staff entry",
  DUPLICATE_OTHER_APPLICANT: "Same file as another applicant",
};
const flagLabel = (c) => FLAG_LABEL[c] || label(c.toLowerCase());

const DOC_LABEL = { ssc_marks: "SSC (10th) marks memo", inter_marks: "Intermediate (12th) marks memo", rank_card: "Entrance rank card",
  tc: "Transfer certificate", id_proof: "ID proof", caste_certificate: "Caste certificate" };
const docLabel = (t) => DOC_LABEL[t] || label(t);

function tabs(items, current, onChange) {
  return el("div", { class: "tabs", role: "tablist" }, items.map((it) =>
    el("button", { class: "tab", role: "tab", "aria-selected": String(it.key === current), onclick: () => onChange(it.key) }, it.label)));
}

function table(headers, rows, emptyMsg) {
  if (!rows.length) return el("div", { class: "tbl-wrap" }, el("div", { class: "empty", text: emptyMsg || "Nothing here yet." }));
  return el("div", { class: "tbl-wrap" }, el("table", null,
    el("thead", null, el("tr", null, headers.map((h) => el("th", { text: h })))),
    el("tbody", null, rows.map((r) => el("tr", null, r.map((c) => el("td", null, c)))))));
}

function selectEl(options, value, attrs) {
  const s = el("select", attrs);
  options.forEach(([v, text]) => {
    const o = el("option", { value: v, text });
    if (v === value) o.selected = true;
    s.append(o);
  });
  return s;
}

function field(labelText, input, id) {
  input.id = id;
  return el("div", { class: "field" }, el("label", { for: id, text: labelText }), input);
}

async function viewDocument(docId) {
  const w = window.open("", "_blank");  // open synchronously so popup blockers allow it
  try {
    const r = await api(`/documents/${docId}/file`, { raw: true });
    const url = URL.createObjectURL(await r.blob());
    if (w) w.location = url; else toast("Allow pop-ups to view documents", "err");
  } catch (e) { if (w) w.close(); fail(e); }
}

/* Small line icons, drawn with DOM calls (no innerHTML). */
const ICONS = {
  chat: ["M21 12a8.5 8.5 0 0 1-12.3 7.6L3 21l1.5-5.2A8.5 8.5 0 1 1 21 12z", "M8 10.5h8", "M8 14h5"],
  maximize: ["M14 4h6v6", "M10 20H4v-6", "M20 4l-7 7", "M4 20l7-7"],
  minimize: ["M4 14h6v6", "M20 10h-6V4", "M14 10l7-7", "M3 21l7-7"],
  close: ["M6 6l12 12", "M18 6L6 18"],
  send: ["M4 12l16-8-6 16-2.5-6.5z", "M11.5 13.5L20 4"],
  cap: ["M2 9l10-5 10 5-10 5z", "M6 11v5c0 1.5 3 3 6 3s6-1.5 6-3v-5", "M22 9v6"],
  doc: ["M7 3h7l5 5v13H7z", "M14 3v5h5", "M10 13h6", "M10 17h6"],
  check: ["M4 12.5l5 5L20 6.5"],
  clock: ["M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18z", "M12 7v5l3 2"],
  globe: ["M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18z", "M3 12h18", "M12 3c2.5 2.6 3.8 5.6 3.8 9s-1.3 6.4-3.8 9c-2.5-2.6-3.8-5.6-3.8-9S9.5 5.6 12 3z"],
  bell: ["M6 16V11a6 6 0 1 1 12 0v5l2 2H4z", "M10 20a2 2 0 0 0 4 0"],
  arrow: ["M5 12h14", "M13 6l6 6-6 6"],
  phone: ["M5 4h4l2 5-2.5 1.5a11 11 0 0 0 5 5L15 13l5 2v4a2 2 0 0 1-2 2A16 16 0 0 1 3 6a2 2 0 0 1 2-2z"],
  pin: ["M12 21s-7-6.2-7-11.5a7 7 0 1 1 14 0C19 14.8 12 21 12 21z", "M12 12a2.5 2.5 0 1 0 0-5 2.5 2.5 0 0 0 0 5z"],
};
function svgIcon(name, size) {
  const NS = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(NS, "svg");
  svg.setAttribute("viewBox", "0 0 24 24"); svg.setAttribute("width", size || 20); svg.setAttribute("height", size || 20);
  svg.setAttribute("fill", "none"); svg.setAttribute("stroke", "currentColor"); svg.setAttribute("stroke-width", "1.8");
  svg.setAttribute("stroke-linecap", "round"); svg.setAttribute("stroke-linejoin", "round"); svg.setAttribute("aria-hidden", "true");
  (ICONS[name] || []).forEach((d) => { const p = document.createElementNS(NS, "path"); p.setAttribute("d", d); svg.append(p); });
  return svg;
}

/* Download a file from an authenticated endpoint (a plain link cannot send the login token). */
async function downloadFile(path, fallbackName) {
  try {
    const r = await api(path, { raw: true });
    const cd = r.headers.get("Content-Disposition") || "";
    const m = cd.match(/filename="([^"]+)"/);
    const url = URL.createObjectURL(await r.blob());
    const a = el("a", { href: url, download: m ? m[1] : fallbackName });
    document.body.append(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 2000);
  } catch (e) { fail(e); }
}

const STEP_STATUS = { pending: ["Not started", ""], in_progress: ["In progress", "warn"], done: ["Done", "ok"] };
function fmtDay(iso) {
  if (!iso) return "";
  const d = new Date(iso + "T00:00:00");
  return isNaN(d) ? String(iso) : d.toLocaleDateString([], { weekday: "short", day: "numeric", month: "short", year: "numeric" });
}

function setBusy(btn, busy, text) {
  btn.disabled = busy;
  if (text) { btn.dataset.t = btn.dataset.t || btn.textContent; btn.textContent = busy ? text : btn.dataset.t; }
}
