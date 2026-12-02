"use strict";
/* Public home page. All wording lives in HOME below so the admissions office can replace it with
   VIIT's official text. Fees and dates are NOT written here on purpose: they come from the FAQ
   through the assistant, so there is only one place to keep them correct. */

const HOME = {
  eyebrow: "B.Tech Admissions · Visakhapatnam",
  title: "Begin your engineering journey at VIIT",
  lead: "Vignan's Institute of Information Technology welcomes students and parents to apply online, upload certificates, track every step and get answers any time of the day, in English or Telugu.",
  highlights: [
    { icon: "clock", title: "Answers 24x7", text: "Our admissions assistant answers questions on courses, fees, eligibility and dates, day or night." },
    { icon: "globe", title: "English & తెలుగు", text: "Ask in English or Telugu. If the assistant is not sure, a counsellor takes over." },
    { icon: "doc", title: "Apply online", text: "Create an account, start your application and upload your certificates from your phone." },
    { icon: "bell", title: "Track & get updates", text: "See where your application is and receive messages from the admissions office." },
  ],
  programmesNote: "Four-year B.Tech programmes. Ask the assistant about eligibility, seats and fees for any branch.",
  programmes: [
    { code: "CSE", name: "Computer Science and Engineering" },
    { code: "AI&ML", name: "Artificial Intelligence and Machine Learning" },
    { code: "IT", name: "Information Technology" },
    { code: "ECE", name: "Electronics and Communication Engineering" },
    { code: "MECH", name: "Mechanical Engineering" },
  ],
  steps: [
    { title: "Enquire", text: "Ask the assistant or talk to a counsellor." },
    { title: "Apply & upload", text: "Create an account and upload your certificates." },
    { title: "Verification", text: "Our staff check your documents." },
    { title: "Counselling", text: "Attend counselling on the date we share." },
    { title: "Fee & admission", text: "Pay the fee to confirm your seat." },
  ],
  documents: [
    "SSC (10th) marks memo", "Intermediate (12th) marks memo", "Entrance exam rank card",
    "Transfer certificate", "ID proof (Aadhaar)", "Caste certificate (if applicable)",
  ],
  questions: ["What are the fees for CSE?", "What is the eligibility for B.Tech?", "What are the important dates?", "Is hostel facility available?"],
  contact: { place: "Vignan's Institute of Information Technology, Visakhapatnam, Andhra Pradesh", hours: "Ask the assistant for office hours, or leave your number for a call back." },
};

function renderHome(root) {
  const student = S.role === "student";
  const applyHref = student ? "#/me/application" : "#/login/student";
  const section = (cls, ...kids) => el("section", { class: "home-sec " + (cls || "") }, el("div", { class: "home-inner" }, kids));
  const heading = (eyebrow, title, sub) => el("div", { class: "sec-head" },
    el("div", { class: "eyebrow", text: eyebrow }), el("h2", { text: title }), sub ? el("p", { class: "muted", text: sub }) : null);

  const hero = el("section", { class: "hero" }, el("div", { class: "home-inner hero-grid" },
    el("div", null,
      el("div", { class: "eyebrow", text: HOME.eyebrow }),
      el("h1", { class: "hero-title", text: HOME.title }),
      el("p", { class: "hero-lead", text: HOME.lead }),
      el("div", { class: "row hero-cta" },
        el("a", { class: "btn primary lg", href: applyHref }, student ? "Continue my application" : "Start your application", svgIcon("arrow", 18)),
        el("button", { class: "lg outline", type: "button", onclick: () => openChat() }, svgIcon("chat", 18), "Ask the assistant")),
      student ? null : el("p", { class: "small muted", style: "margin-top:12px" }, "Already applied? ", el("a", { href: "#/login/student" }, "Log in to track your application"))),
    el("div", { class: "hero-card", "aria-hidden": "false" },
      el("div", { class: "crest", "aria-hidden": "true" }, svgIcon("cap", 40)),
      el("h3", { text: "Have a question right now?" }),
      el("p", { class: "muted small", text: "Tap a question and the assistant answers from the college's official information." }),
      el("div", { class: "hero-qs" }, HOME.questions.map((q) => el("button", { class: "q-chip", type: "button", onclick: () => openChat(q) }, q, svgIcon("arrow", 14)))))));

  const highlights = section("tint", el("div", { class: "feature-grid" }, HOME.highlights.map((h) =>
    el("div", { class: "feature" }, el("span", { class: "feature-icon" }, svgIcon(h.icon, 22)), el("h3", { text: h.title }), el("p", { class: "muted", text: h.text })))));

  const programmes = section("",
    heading("Programmes", "B.Tech branches", HOME.programmesNote),
    el("div", { class: "prog-grid" }, HOME.programmes.map((p) => el("div", { class: "prog" },
      el("div", { class: "prog-code", text: p.code }), el("div", { class: "prog-name", text: p.name }),
      el("button", { class: "link-btn", type: "button", onclick: () => openChat(`Tell me about B.Tech ${p.code}: eligibility and fees`) }, "Ask about this course", svgIcon("arrow", 14))))));

  const process = section("tint",
    heading("How admission works", "Five simple steps", "You can see each step and its date on your “My application” page."),
    el("ol", { class: "timeline" }, HOME.steps.map((s, i) => el("li", null,
      el("span", { class: "tl-num", text: String(i + 1) }), el("div", null, el("strong", { text: s.title }), el("p", { class: "muted small", text: s.text }))))));

  const docs = section("",
    el("div", { class: "two-col" },
      el("div", null, heading("Be ready", "Documents you will need", "Clear photos or scans are fine. A certificate with front and back pages can be one PDF."),
        el("ul", { class: "doc-list" }, HOME.documents.map((d) => el("li", null, el("span", { class: "tick" }, svgIcon("check", 16)), d))),
        el("a", { class: "btn primary", href: applyHref, style: "margin-top:14px" }, student ? "Upload my documents" : "Create an account to upload")),
      el("div", { class: "promise card" },
        el("div", { class: "eyebrow", text: "Our promise" }),
        el("h3", { text: "People decide, not machines" }),
        el("ul", { class: "plain-list" },
          el("li", { text: "Every admission decision is made by our admissions staff." }),
          el("li", { text: "Every message you receive is checked and approved by staff first." }),
          el("li", { text: "If the assistant is not sure, it passes your question to a counsellor." })),
        el("button", { class: "outline", type: "button", onclick: () => openChat("I want to talk to a counsellor") }, svgIcon("phone", 16), "Talk to a counsellor"))));

  const footer = el("footer", { class: "home-footer" }, el("div", { class: "home-inner footer-grid" },
    el("div", null, el("div", { class: "brand footer-brand" }, el("span", { class: "logo", text: "V" }), "VIIT Admissions"),
      el("p", { class: "small", style: "margin-top:10px" }, svgIcon("pin", 14), " ", HOME.contact.place),
      el("p", { class: "small", text: HOME.contact.hours })),
    el("div", null, el("strong", { text: "Students" }),
      el("a", { href: applyHref }, student ? "My application" : "Apply / log in"),
      el("a", { href: "#/chat" }, "Full-page assistant"), student ? el("a", { href: "#/me/notifications" }, "My messages") : null),
    el("div", null, el("strong", { text: "Staff" }),
      el("a", { href: "#/login/counsellor" }, "Counsellor login"), el("a", { href: "#/login/admin" }, "Admin login"))),
    el("div", { class: "home-inner footer-note small", text: "Admission decisions, seats and fee concessions are always decided by college staff." }));

  root.append(el("main", { class: "home" }, hero, highlights, programmes, process, docs, footer));
  document.title = "VIIT Admissions · Home";
}
