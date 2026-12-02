"use strict";
/* App shell: routing, home page, login pages (student / counsellor / admin), public chat
   (full page + floating widget), staff layout. */

const CHAT = { sid: null, msgs: [], historyLoaded: false, contactShown: false, busy: false, lang: "en", widgetOpen: false, returnTo: null };
try {
  CHAT.sid = sessionStorage.getItem("viit_sid");
  CHAT.lang = sessionStorage.getItem("viit_lang") === "te" ? "te" : "en";
  CHAT.widgetOpen = sessionStorage.getItem("viit_widget") === "1";
} catch (e) {}
if (!CHAT.sid) {
  CHAT.sid = (crypto.randomUUID ? crypto.randomUUID().replace(/-/g, "") : String(Date.now()) + Math.random().toString(36).slice(2));
  try { sessionStorage.setItem("viit_sid", CHAT.sid); } catch (e) {}
}

/* ------------------------------------------------------------------ top bar */

/* Three zones: brand (left), page links (centre), account: bell, name, log in/out (right). */
function topbar(route) {
  const nav = el("nav", { class: "top-center", "aria-label": "Main" });
  const account = el("div", { class: "top-right" });
  const link = (href, text, key) => el("a", { class: "btn nav-link", href, "aria-current": route === key ? "page" : null }, text);
  nav.append(link("#/home", "Home", "home"), link("#/chat", "Ask a question", "chat"));
  const who = (text) => el("span", { class: "who-name", title: text, text });
  if (isStaff()) {
    nav.append(link("#/staff/overview", "Dashboard", "staff"));
    account.append(who(`${S.name || ""} (${S.role})`),
      el("button", { class: "logout-btn", onclick: () => { logout(); render(); } }, "Log out"));
  } else if (S.role === "student") {
    nav.append(link("#/me/application", "My application", "application"));
    const bell = el("a", { class: "bell-btn", href: "#/me/notifications", title: "Notifications", "aria-label": "Notifications",
      "aria-current": route === "notifications" ? "page" : null }, svgIcon("bell", 22), el("span", { class: "count hidden", id: "bellcount" }));
    hooks.setUnread = (n) => {
      const c = document.getElementById("bellcount");
      if (c) { c.textContent = n > 9 ? "9+" : n; c.classList.toggle("hidden", !n); }
      bell.setAttribute("aria-label", n ? `Notifications (${n} unread)` : "Notifications");
    };
    account.append(bell, who("Hi, " + (S.name || "student")),
      el("button", { class: "logout-btn", onclick: () => { logout(); CHAT.msgs = []; CHAT.historyLoaded = false; render(); } }, "Log out"));
  } else {
    account.append(el("a", { class: "btn primary", href: "#/login" }, "Log in"));
  }
  return el("header", { class: "topbar" },
    el("a", { class: "brand", href: "#/home" }, el("span", { class: "logo", text: "V" }),
      el("span", { class: "brand-text" }, el("span", { class: "brand-name", text: "VIIT Admissions" }),
        el("span", { class: "brand-sub", text: "Vignan's Institute of Information Technology" }))), nav, account);
}

/* ------------------------------------------------------------------ login */

function renderLogin(root, tab) {
  tab = ["student", "counsellor", "admin"].includes(tab) ? tab : "student";
  if (isStaff()) { location.hash = "#/staff/overview"; return; }
  let registering = false;
  const card = el("div", { class: "card" });
  const draw = () => {
    clear(card);
    const email = el("input", { type: "email", autocomplete: "username", required: true, maxlength: "120" });
    const pw = el("input", { type: "password", autocomplete: registering ? "new-password" : "current-password", required: true, maxlength: "72" });
    const name = el("input", { autocomplete: "name", maxlength: "100" });
    const phone = el("input", { autocomplete: "tel", inputmode: "tel", maxlength: "20" });
    const err = el("p", { class: "danger", role: "alert" });
    const submit = el("button", { class: "primary", type: "submit" }, registering ? "Create account" : "Log in");
    const form = el("form", { novalidate: true },
      registering ? field("Full name", name, "ln") : null,
      field("Email", email, "le"),
      registering ? field("Phone (optional)", phone, "lp") : null,
      field(registering ? "Password (8+ characters)" : "Password", pw, "lw"), err, submit);
    form.addEventListener("submit", async (ev) => {
      ev.preventDefault(); err.textContent = "";
      setBusy(submit, true, "Please wait…");
      try {
        let t;
        if (tab === "student" && registering) {
          t = await api("/auth/student/register", { method: "POST", json: { email: email.value, password: pw.value, full_name: name.value, phone: phone.value || null } });
        } else {
          const path = { student: "/auth/student/login", counsellor: "/auth/counsellor/login", admin: "/auth/admin/login" }[tab];
          t = await api(path, { method: "POST", form: new URLSearchParams({ username: email.value, password: pw.value }) });
        }
        setAuth(t);
        CHAT.msgs = []; CHAT.historyLoaded = false;
        location.hash = t.role === "student" ? "#/chat" : "#/staff/overview";
      } catch (e) { err.textContent = e.message; setBusy(submit, false, "x"); }
    });
    const blurb = {
      student: "Log in to keep your chat history. You can also chat without an account.",
      counsellor: "For admissions counsellors: hand-offs, document review, enquiries and messages.",
      admin: "For administrators: everything counsellors have, plus staff accounts, the FAQ and approvals.",
    }[tab];
    card.append(el("p", { class: "muted", text: blurb }), form,
      tab === "student" ? el("p", { class: "small", style: "margin-top:12px" },
        registering ? "Already have an account? " : "New here? ",
        el("a", { href: "#/login/student", onclick: (e) => { e.preventDefault(); registering = !registering; draw(); } }, registering ? "Log in" : "Create an account")) : null);
    setTimeout(() => email.focus(), 0);
  };
  draw();
  const tabBar = tabs([{ key: "student", label: "Student" }, { key: "counsellor", label: "Counsellor" }, { key: "admin", label: "Admin" }], tab,
    (k) => { location.hash = "#/login/" + k; });
  root.append(el("main", { class: "container" }, el("div", { class: "login-wrap" }, el("h1", { text: "Log in" }), tabBar, card,
    el("p", { class: "small muted" }, "No account needed to ask questions. ", el("a", { href: "#/chat" }, "Go to the chat")))));
  document.title = "Log in · VIIT Admissions";
}

/* ------------------------------------------------------------------ public chat */

/* Chat text in English and Telugu. The bot answers in the language the visitor types;
   this switch only changes the buttons and labels around the chat. */
const T = {
  en: {
    title: "Ask about admission", intro: "Answers come from the college's official information. If I am not sure, I will pass your question to a counsellor.",
    head: "Admissions Assistant", online: "Online 24x7", placeholder: "Ask about courses, fees, eligibility, dates…", send: "Send",
    hello: "Hello! I can help with courses, fees, eligibility, documents and dates. You can also ask in Telugu. What would you like to know?",
    typing: "Typing…", error: "Sorry, I could not answer just now. Please try again in a moment.",
    suggestions: ["What courses do you offer?", "What are the fees?", "What documents are needed for admission?", "What are the important dates?", "I want to talk to a counsellor"],
    note: "Admission decisions, seats and fee concessions are always decided by college staff, never by this assistant.",
    keep: " to keep your chat history.", login: "Log in",
    contactTitle: "Want a counsellor to call or write to you?", name: "Your name", phone: "Phone number", email: "Email (optional)", course: "Course you want (e.g. CSE)",
    share: "Share contact details", needContact: "Please enter a phone number or email.", thanks: "Thank you. A counsellor will contact you.",
    helpful: "Was this helpful?", yes: "Yes", no: "No", what: "What was missing? (optional)", thanksFb: "Thanks for the feedback.", sendFb: "Send",
    earlier: "Earlier conversations", today: "Today", fab: "Ask us",
  },
  te: {
    title: "అడ్మిషన్ గురించి అడగండి", intro: "సమాధానాలు కాలేజీ అధికారిక సమాచారం నుండి వస్తాయి. నాకు ఖచ్చితంగా తెలియకపోతే, మీ ప్రశ్నను కౌన్సెలర్‌కు పంపుతాను.",
    head: "అడ్మిషన్స్ అసిస్టెంట్", online: "24x7 అందుబాటులో", placeholder: "కోర్సులు, ఫీజులు, అర్హత, తేదీల గురించి అడగండి…", send: "పంపండి",
    hello: "నమస్కారం! కోర్సులు, ఫీజులు, అర్హత, డాక్యుమెంట్లు, తేదీల గురించి సహాయం చేస్తాను. తెలుగులో లేదా ఇంగ్లీషులో అడగవచ్చు. మీకు ఏమి తెలుసుకోవాలి?",
    typing: "టైప్ చేస్తోంది…", error: "క్షమించండి, ఇప్పుడు సమాధానం ఇవ్వలేకపోయాను. కొద్దిసేపటి తర్వాత మళ్లీ ప్రయత్నించండి.",
    suggestions: ["మీ కాలేజీలో ఏ కోర్సులు ఉన్నాయి?", "CSE ఫీజు ఎంత?", "అడ్మిషన్‌కు ఏ సర్టిఫికెట్లు కావాలి?", "ముఖ్యమైన తేదీలు ఏమిటి?", "నేను కౌన్సెలర్‌తో మాట్లాడాలి"],
    note: "అడ్మిషన్, సీట్లు, ఫీజు రాయితీల నిర్ణయాలు ఎప్పుడూ కాలేజీ సిబ్బందివే, ఈ అసిస్టెంట్‌వి కావు.",
    keep: " చేస్తే మీ చాట్ చరిత్ర భద్రంగా ఉంటుంది.", login: "లాగిన్",
    contactTitle: "కౌన్సెలర్ మీకు ఫోన్ లేదా మెసేజ్ చేయాలా?", name: "మీ పేరు", phone: "ఫోన్ నంబర్", email: "ఈమెయిల్ (ఐచ్ఛికం)", course: "మీకు కావాల్సిన కోర్సు (ఉదా. CSE)",
    share: "వివరాలు పంపండి", needContact: "దయచేసి ఫోన్ నంబర్ లేదా ఈమెయిల్ ఇవ్వండి.", thanks: "ధన్యవాదాలు. కౌన్సెలర్ మిమ్మల్ని సంప్రదిస్తారు.",
    helpful: "ఇది ఉపయోగపడిందా?", yes: "అవును", no: "లేదు", what: "ఏమి లేదు? (ఐచ్ఛికం)", thanksFb: "మీ అభిప్రాయానికి ధన్యవాదాలు.", sendFb: "పంపండి",
    earlier: "గత సంభాషణలు", today: "ఈరోజు", fab: "అడగండి",
  },
};
const t = (k) => (T[CHAT.lang] || T.en)[k];

/* One chat panel, used two ways: full page (#/chat) and the floating widget on other pages.
   Both share the same conversation (CHAT), so maximising or minimising never loses messages. */
function chatPanel(mode, opts) {
  opts = opts || {};
  const log = el("div", { class: "chat-log", id: "chatlog", role: "log", "aria-live": "polite", "aria-label": "Conversation" });
  const input = el("input", { id: "chatq", placeholder: t("placeholder"), maxlength: "1000", autocomplete: "off", "aria-label": "Your question", required: true });
  const send = el("button", { class: "primary", type: "submit", "aria-label": t("send") }, mode === "float" ? svgIcon("send") : t("send"));

  /* Thumbs up / down under an answer. Only answers saved on the server (with an id) can be rated. */
  const feedbackBar = (m) => {
    if (!m.id || m.who !== "bot") return null;
    const bar = el("div", { class: "fb" });
    const vote = async (rating, comment) => {
      try {
        await api("/chat/feedback", { method: "POST", json: { session_id: CHAT.sid, message_id: m.id, rating, comment: comment || null } });
        m.rating = rating; return true;
      } catch (e) { toast(e.message, "err"); return false; }
    };
    const draw = () => {
      clear(bar);
      const up = el("button", { class: "fb-btn", type: "button", "aria-pressed": String(m.rating === "up"), title: t("yes"), "aria-label": t("yes") }, "👍");
      const down = el("button", { class: "fb-btn", type: "button", "aria-pressed": String(m.rating === "down"), title: t("no"), "aria-label": t("no") }, "👎");
      up.addEventListener("click", async () => { if (await vote("up")) draw(); });
      down.addEventListener("click", async () => {
        if (!(await vote("down"))) return;
        draw();
        const c = el("input", { maxlength: "300", placeholder: t("what"), "aria-label": t("what"), class: "fb-comment" });
        const go = el("button", { class: "small", type: "submit" }, t("sendFb"));
        const f = el("form", { class: "fb-form" }, c, go);
        f.addEventListener("submit", async (ev) => { ev.preventDefault(); if (c.value.trim() && (await vote("down", c.value.trim()))) f.replaceWith(el("span", { class: "small muted", text: t("thanksFb") })); });
        bar.append(f); c.focus();
      });
      bar.append(el("span", { class: "small muted", text: t("helpful") }), up, down);
    };
    draw();
    return bar;
  };

  const paintOne = (m) => {
    const node = el("div", { class: "msg " + m.who, text: m.text, lang: m.lang === "te" ? "te" : null });
    const fb = feedbackBar(m);
    log.append(fb ? el("div", { class: "msg-wrap" }, node, fb) : node);
  };
  const quick = el("div", { class: "chips chips-inline" });
  const drawQuick = () => {  // starter questions inside the small window, until the visitor asks something
    clear(quick);
    if (mode === "float" && !CHAT.msgs.some((m) => m.who === "me")) t("suggestions").forEach((s) => quick.append(el("button", { class: "chip", type: "button", onclick: () => ask(s) }, s)));
  };
  const addMsg = (who, text, extra) => { CHAT.msgs.push({ who, text, ...extra }); paintOne(CHAT.msgs[CHAT.msgs.length - 1]); log.scrollTop = log.scrollHeight; };
  const paintAll = () => { clear(log); CHAT.msgs.forEach(paintOne); if (CHAT.contactShown && CHAT.contactNode) log.append(CHAT.contactNode); log.scrollTop = log.scrollHeight; drawQuick(); };

  const showContactCard = () => {
    if (CHAT.contactShown) return;
    CHAT.contactShown = true;
    const n = el("input", { maxlength: "100", placeholder: t("name"), "aria-label": t("name") });
    const p = el("input", { maxlength: "20", placeholder: t("phone"), inputmode: "tel", "aria-label": t("phone") });
    const e = el("input", { maxlength: "120", placeholder: t("email"), type: "email", "aria-label": t("email") });
    const c = el("input", { maxlength: "80", placeholder: t("course"), "aria-label": t("course") });
    const go = el("button", { class: "primary small", type: "submit" }, t("share"));
    const note = el("p", { class: "small danger", role: "alert" });
    const card = el("form", { class: "contact-card", novalidate: true }, el("strong", { text: t("contactTitle") }),
      el("div", { class: "form-grid", style: "margin-top:8px" }, n, p, e, c), note, go);
    card.addEventListener("submit", async (ev) => {
      ev.preventDefault(); note.textContent = "";
      if (!p.value.trim() && !e.value.trim()) { note.textContent = t("needContact"); return; }
      setBusy(go, true);
      try {
        await api("/chat/contact", { method: "POST", json: { session_id: CHAT.sid, name: n.value || null, phone: p.value || null, email: e.value || null, course_interest: c.value || null } });
        card.replaceWith(el("div", { class: "msg sys", text: t("thanks") })); CHAT.contactNode = null;
      } catch (er) { note.textContent = er.message; setBusy(go, false); }
    });
    CHAT.contactNode = card; log.append(card); log.scrollTop = log.scrollHeight;
  };

  const ask = async (text) => {
    text = text.trim();
    if (!text || CHAT.busy) return;
    CHAT.busy = true; input.value = ""; send.disabled = true;
    addMsg("me", text); drawQuick();
    const typing = el("div", { class: "msg sys typing", text: t("typing") }); log.append(typing); log.scrollTop = log.scrollHeight;
    try {
      const r = await api("/chat", { method: "POST", json: { session_id: CHAT.sid, message: text, source: "website", lang: CHAT.lang } });
      typing.remove();
      addMsg(r.handed_off ? "handoff" : "bot", r.answer, { id: r.message_id, lang: r.lang });
      if (r.handed_off) showContactCard();
    } catch (e) {
      typing.remove();
      addMsg("sys", e.message && e.message.includes("Too many") ? e.message : t("error"));
    }
    CHAT.busy = false; send.disabled = false; input.focus();
  };

  const setLang = (lang) => {
    CHAT.lang = lang;
    try { sessionStorage.setItem("viit_lang", lang); } catch (e) {}
    if (CHAT.msgs.length === 1 && CHAT.msgs[0].greeting) CHAT.msgs = [];  // re-greet in the new language
    render();
  };
  const langSwitch = el("div", { class: "lang-switch", role: "group", "aria-label": "Language / భాష" },
    [["en", "English"], ["te", "తెలుగు"]].map(([k, l]) => el("button", { type: "button", class: "small", "aria-pressed": String(CHAT.lang === k), lang: k, onclick: () => setLang(k) }, l)));

  // Window buttons: the small window can be maximised to the full page; the full page can go back to the small window.
  const iconBtn = (icon, title, onclick) => el("button", { type: "button", class: "icon-btn", title, "aria-label": title, onclick }, svgIcon(icon));
  const buttons = mode === "float"
    ? [iconBtn("maximize", "Open full-page chat", () => { CHAT.returnTo = location.hash || "#/home"; location.hash = "#/chat"; }),
       iconBtn("close", "Close chat", () => setWidgetOpen(false))]
    : [iconBtn("minimize", "Back to the page (small chat window)", () => { setWidgetOpen(true, false); location.hash = CHAT.returnTo && CHAT.returnTo !== "#/chat" ? CHAT.returnTo : "#/home"; })];

  const head = el("div", { class: "chat-head" },
    el("div", { class: "chat-title" }, el("span", { class: "avatar", "aria-hidden": "true" }, svgIcon("chat")),
      el("div", null, el("strong", { text: t("head") }), el("div", { class: "online small", text: t("online") }))),
    el("div", { class: "row head-actions" }, mode === "float" ? langSwitch : null, buttons));
  const form = el("form", { class: "chat-form", onsubmit: (e) => { e.preventDefault(); ask(input.value); } }, input, send);
  const panel = el("div", { class: mode === "full" ? "card chat" : "chat chat-float", lang: CHAT.lang }, head, log, quick, form);

  if (!CHAT.msgs.length) CHAT.msgs.push({ who: "bot", text: t("hello"), greeting: true });
  paintAll();

  if (S.role === "student" && !CHAT.historyLoaded) {
    CHAT.historyLoaded = true;
    api("/student/history").then((rows) => {
      if (!rows.length) return;
      const old = rows.map((m) => ({ who: m.role === "user" ? "me" : m.handed_off ? "handoff" : "bot", text: m.message }));  // older sessions: no rating buttons
      CHAT.msgs = [{ who: "sys", text: t("earlier") }, ...old, { who: "sys", text: t("today") }, ...CHAT.msgs];
      paintAll();
    }).catch(() => {});
  }
  if (opts.focus) setTimeout(() => input.focus(), 0);
  return { panel, ask, langSwitch };
}

function renderChat(root) {
  const p = chatPanel("full", { focus: true });
  const side = el("aside", null,
    el("div", { class: "card" }, el("div", { class: "row spread" }, el("h2", { text: t("title"), style: "margin:0" }), p.langSwitch),
      el("p", { class: "muted", style: "margin-top:10px", text: t("intro") }),
      el("div", { class: "chips" }, t("suggestions").map((s) => el("button", { class: "chip", type: "button", onclick: () => p.ask(s) }, s)))),
    el("div", { class: "card small muted" }, t("note"),
      S.role !== "student" ? el("p", { style: "margin:10px 0 0" }, el("a", { href: "#/login/student" }, t("login")), t("keep")) : null));
  root.append(el("main", { class: "container", lang: CHAT.lang }, el("div", { class: "chat-layout" }, side, p.panel)));
  document.title = "Admissions Assistant · VIIT";
}

/* ------------------------------------------------------------------ floating chat widget */

const WIDGET = { node: null, ask: null };
function setWidgetOpen(open, redraw = true) {
  CHAT.widgetOpen = open;
  try { sessionStorage.setItem("viit_widget", open ? "1" : "0"); } catch (e) {}
  if (redraw) drawWidget(open);
}

/* Open the small chat window, optionally asking a question straight away (used by the home page). */
function openChat(question) {
  if (!WIDGET.node) { location.hash = "#/chat"; return; }
  if (!CHAT.widgetOpen) setWidgetOpen(true);
  if (question && WIDGET.ask) WIDGET.ask(question);
}

function drawWidget(focus) {
  const wrap = WIDGET.node;
  if (!wrap) return;
  clear(wrap);
  WIDGET.ask = null;
  if (CHAT.widgetOpen) {
    const p = chatPanel("float", { focus });
    WIDGET.ask = p.ask;
    const pop = el("section", { class: "chat-pop", role: "dialog", "aria-label": t("head"),
      onkeydown: (e) => { if (e.key === "Escape") setWidgetOpen(false); } }, p.panel);
    wrap.append(pop);
  }
  wrap.append(el("button", { class: "chat-fab" + (CHAT.widgetOpen ? " open" : ""), type: "button",
    "aria-label": CHAT.widgetOpen ? "Close chat" : "Chat with the admissions assistant", "aria-expanded": String(!!CHAT.widgetOpen),
    onclick: () => setWidgetOpen(!CHAT.widgetOpen) },
    svgIcon(CHAT.widgetOpen ? "close" : "chat"),
    CHAT.widgetOpen ? null : el("span", { class: "fab-label", text: t("fab") })));
}

function chatWidget() {
  WIDGET.node = el("div", { class: "chat-widget" });
  drawWidget(false);
  return WIDGET.node;
}

/* ------------------------------------------------------------------ staff shell */

function renderStaff(root, key, param) {
  if (!isStaff()) { location.hash = "#/login/counsellor"; return; }
  const page = STAFF_PAGES.find((p) => p.key === (key || "overview")) || STAFF_PAGES[0];
  const links = {};
  const item = (p) => {
    const count = el("span", { class: "count hidden" });
    if (p.badge) links[p.badge] = count;
    return el("a", { href: "#/staff/" + p.key, "aria-current": p.key === page.key ? "page" : null }, el("span", { text: p.title }), p.badge ? count : null);
  };
  const side = el("nav", { class: "side", "aria-label": "Staff menu" },
    el("div", { class: "who" }, el("strong", { text: S.name || "Staff" }), el("div", { class: "small muted", text: S.role === "admin" ? "Administrator" : "Counsellor" })),
    STAFF_PAGES.filter((p) => !p.admin).map(item),
    S.role === "admin" ? [el("div", { class: "sec", text: "Admin" }), STAFF_PAGES.filter((p) => p.admin).map(item)] : null);
  const main = el("main", { class: "main", id: "main" });
  root.append(el("div", { class: "shell" }, side, main));
  document.title = page.title + " · VIIT Admissions";

  hooks.refreshBadges = async () => {
    try {
      const t = (await api("/analytics/summary?days=1")).totals;
      Object.entries(links).forEach(([k, n]) => { n.textContent = t[k]; n.classList.toggle("hidden", !t[k]); });
    } catch (e) {}
  };
  hooks.refreshBadges();

  if (page.admin && S.role !== "admin") {
    main.append(el("div", { class: "card" }, el("h2", { text: "Admin only" }), el("p", { class: "muted", text: "Please ask an administrator." })));
    return;
  }
  page.fn(main, param);
}

/* ------------------------------------------------------------------ router */

function render() {
  const root = clear(document.getElementById("root"));
  document.querySelectorAll(".overlay").forEach((o) => o.remove());
  WIDGET.node = null;
  const [a, b, c] = (location.hash.replace(/^#\/?/, "") || "home").split("/");
  const route = a === "me" ? b : a;
  root.append(topbar(route));
  if (a === "login") renderLogin(root, b);
  else if (a === "staff") renderStaff(root, b, c);
  else if (a === "me" && b === "application") pageMyApplication(root);
  else if (a === "me" && b === "notifications") pageMyNotifications(root);
  else if (a === "chat") renderChat(root);
  else renderHome(root);
  // The floating chat sits on every public and student page (not on the full chat page or staff pages).
  if (a !== "chat" && a !== "staff") root.append(chatWidget());
  refreshUnread();
}

/* Student bell: check for new replies now and then once a minute. */
async function refreshUnread() {
  if (S.role !== "student") return;
  try { hooks.setUnread((await api("/me/notifications/unread-count")).unread); } catch (e) {}
}
setInterval(refreshUnread, 60000);

window.addEventListener("hashchange", () => { render(); window.scrollTo(0, 0); });
window.addEventListener("DOMContentLoaded", render);
