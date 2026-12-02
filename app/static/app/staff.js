"use strict";
/* Staff pages (counsellor + admin). The server enforces every permission; hiding menu items
   for counsellors is only a convenience. */

const SOURCES = [["website", "Website chat"], ["whatsapp", "WhatsApp"], ["walk_in", "Walk-in"], ["call", "Phone call"],
  ["social", "Social media"], ["school_visit", "School visit"], ["other", "Other"]];
const STATUSES = [["new", "New"], ["in_progress", "In progress"], ["applied", "Applied"], ["admitted", "Admitted"], ["closed", "Closed"]];
const srcLabel = (v) => (SOURCES.find((s) => s[0] === v) || [0, label(v)])[1];

function pageHeader(title, sub, ...actions) {
  return el("div", { class: "row spread", style: "margin-bottom:14px" },
    el("div", null, el("h1", { text: title }), sub ? el("p", { class: "muted", text: sub }) : null),
    el("div", { class: "row" }, actions));
}

async function guarded(main, fn) {
  try { await fn(); } catch (e) {
    if (e.message !== "Session expired") main.append(el("div", { class: "card" }, el("p", { class: "danger", text: "Could not load this page: " + e.message })));
  }
}

function visitorCell(h) {
  const bits = [h.name, h.phone, h.email].filter(Boolean);
  return bits.length ? el("div", null, bits.map((b) => el("div", { text: b }))) : el("span", { class: "muted", text: "Anonymous visitor" });
}

/* ------------------------------------------------------------------ overview */

function barList(items, valueText) {
  const max = Math.max(1, ...items.map((i) => i.value));
  return items.length
    ? el("div", { class: "bars" }, items.map((i) => el("div", { class: "bar-row" },
        el("div", { class: "lab", title: i.label, text: i.label }),
        el("div", { class: "bar-track" }, el("div", { class: "bar-fill", style: `width:${(i.value / max) * 100}%` })),
        el("div", { class: "small muted", text: valueText ? valueText(i) : String(i.value) }))))
    : el("p", { class: "muted", text: "No data in this period." });
}

function funnelView(stages) {
  const max = Math.max(1, ...stages.map((s) => s.n));
  return el("div", { class: "funnel" }, stages.map((s) => el("div", { class: "funnel-row" },
    el("div", { class: "lab", text: s.label }),
    el("div", { class: "bar-track" }, el("div", { class: "bar-fill", style: `width:${(s.n / max) * 100}%` })),
    el("div", { class: "small" }, el("strong", { text: String(s.n) }),
      s.pct_of_previous == null ? "" : el("span", { class: "muted", text: ` · ${s.pct_of_previous}% of previous step` })))));
}

async function pageOverview(main) {
  let days = 30;
  const body = el("div");
  const draw = async () => {
    clear(body).append(el("p", { class: "muted", text: "Loading…" }));
    const d = await api(`/analytics/summary?days=${days}`);
    const t = d.totals;
    const pct = (v) => (v == null ? "n/a" : v + "%");
    clear(body).append(
      el("div", { class: "cards" },
        el("a", { class: "stat", href: "#/staff/handoffs" }, el("div", { class: "n", text: t.open_handoffs }), el("div", { class: "l", text: "Open hand-offs" })),
        el("a", { class: "stat" + (t.overdue_handoffs ? " alert" : ""), href: "#/staff/handoffs/overdue" }, el("div", { class: "n", text: t.overdue_handoffs }), el("div", { class: "l", text: "Unanswered over 24 h" })),
        el("a", { class: "stat", href: "#/staff/flags" }, el("div", { class: "n", text: t.pending_flags }), el("div", { class: "l", text: "Flags to review" })),
        el("a", { class: "stat", href: "#/staff/messages" }, el("div", { class: "n", text: t.pending_messages }), el("div", { class: "l", text: "Messages to approve" }))),
      el("div", { class: "cards" },
        el("div", { class: "stat" }, el("div", { class: "n", text: t.enquiries }), el("div", { class: "l", text: "Enquiries" })),
        el("div", { class: "stat" }, el("div", { class: "n", text: t.admitted }), el("div", { class: "l", text: `Admitted (${pct(t.conversion_pct)})` })),
        el("div", { class: "stat" }, el("div", { class: "n", text: t.chat_sessions }), el("div", { class: "l", text: "Chat sessions" })),
        el("div", { class: "stat" }, el("div", { class: "n", text: pct(t.handoff_rate_pct) }), el("div", { class: "l", text: `Chats handed to a person (${t.handoff_sessions} of ${t.chat_sessions})` }))),
      el("div", { class: "two" },
        el("div", { class: "card" }, el("h2", { text: "Conversion funnel" }), funnelView(d.conversion_funnel)),
        el("div", { class: "card" }, el("div", { class: "row spread" }, el("h2", { text: "Top unanswered questions" }),
            el("a", { class: "small", href: "#/staff/quality" }, "Chat quality →")),
          el("p", { class: "small muted", text: "Questions the FAQ could not answer. Add these to the knowledge base first." }),
          d.unanswered.length ? el("ol", { class: "qlist" }, d.unanswered.slice(0, 10).map((u) =>
            el("li", null, el("span", { text: u.question }), " ", badge(u.count + "×", u.count > 1 ? "warn" : "")))) : el("p", { class: "muted", text: "None in this period." }))),
      el("div", { class: "two" },
        el("div", { class: "card" }, el("h2", { text: "Enquiries by source" }),
          barList(d.by_source.map((x) => ({ label: srcLabel(x.label), value: x.enquiries, a: x })), (i) => `${i.value} · ${i.a.admitted} admitted (${pct(i.a.conversion_pct)})`)),
        el("div", { class: "card" }, el("h2", { text: "Enquiries by region" }),
          barList(d.by_region.map((x) => ({ label: x.label, value: x.enquiries, a: x })), (i) => `${i.value} · ${i.a.admitted} admitted`))),
      el("div", { class: "two" },
        el("div", { class: "card" }, el("h2", { text: "Course interest" }), barList(d.by_course.map((x) => ({ label: x.label, value: x.enquiries })))),
        el("div", { class: "card" }, el("h2", { text: "Enquiry funnel" }), barList(d.funnel.map((x) => ({ label: label(x.label), value: x.n }))))),
      el("div", { class: "two" },
        el("div", { class: "card" }, el("h2", { text: "Enquiries per day" }),
          d.daily.length ? el("div", { class: "spark", role: "img", "aria-label": "Enquiries per day" },
            d.daily.map((x) => el("div", { title: `${x.day}: ${x.n}`, style: `height:${Math.max(4, (x.n / Math.max(...d.daily.map((y) => y.n))) * 100)}%` })))
            : el("p", { class: "muted", text: "No data in this period." })),
        el("div", { class: "card" }, el("h2", { text: "Why chats were handed to a person" }),
          barList(d.handoff_reasons.map((x) => ({ label: REASON[x.label] || label(x.label), value: x.n }))))));
  };
  const exp = el("button", { onclick: () => downloadFile(`/analytics/export.csv?kind=summary&days=${days}`, "viit-summary.csv") }, "Export summary CSV");
  const expEnq = S.role === "admin" ? el("button", { onclick: () => downloadFile(`/analytics/export.csv?kind=enquiries&days=${days}`, "viit-enquiries.csv"),
    title: "Contains names and phone numbers. Keep the file on college systems." }, "Export enquiries CSV") : null;
  main.append(pageHeader("Overview", "All figures are counted by the system, not estimated by AI.", exp, expEnq),
    el("div", { class: "row", style: "margin-bottom:14px" }, el("label", { for: "days", text: "Period", style: "margin:0" }),
      selectEl([["7", "Last 7 days"], ["30", "Last 30 days"], ["90", "Last 90 days"], ["365", "Last year"]], "30",
        { id: "days", class: "inline-select", onchange: (e) => { days = +e.target.value; guarded(main, draw); } })),
    body);
  await guarded(main, draw);
}

/* ------------------------------------------------------------------ hand-offs */

function conversationView(rows) {
  return el("div", { class: "chat-log", style: "max-height:55vh" }, rows.length ? rows.map((m) =>
    el("div", { class: "msg " + (m.role === "user" ? "me" : m.handed_off ? "handoff" : "bot") },
      m.message, el("div", { class: "small muted", text: fmtDate(m.created_at) }))) : el("p", { class: "muted", text: "No messages." }));
}

function composeMessage(target, who, prefill, onSaved) {
  const body = el("textarea", { id: "mbody", maxlength: "2000" }); body.value = prefill || "";
  const channel = selectEl([["email", "Email"], ["whatsapp", "WhatsApp"], ["sms", "SMS"]], "email", { id: "mch" });
  const save = el("button", { class: "primary" }, "Save draft for approval");
  const m = modal("Message to " + (who || "visitor"), el("div", null,
    el("div", { class: "notice", text: "Nothing is sent from here. The draft must be approved on the Messages page first." }),
    field("Channel", channel, "mch"), field("Message", body, "mbody"), save));
  save.addEventListener("click", async () => {
    if (!body.value.trim()) return toast("Write a message first", "err");
    setBusy(save, true);
    try {
      await api("/messages", { method: "POST", json: { ...target, channel: channel.value, body: body.value } });
      toast("Draft saved. Approve it on the Messages page."); hooks.refreshBadges(); m.close(); if (onSaved) onSaved();
    } catch (e) { fail(e); setBusy(save, false); }
  });
}

let STAFF_DIR = null;
async function staffDirectory() {
  if (!STAFF_DIR) STAFF_DIR = await api("/staff-directory");
  return STAFF_DIR;
}

async function pageHandoffs(main, param) {
  let status = ["open", "overdue", "claimed", "resolved"].includes(param) ? param : "open";
  let mine = false;
  const body = el("div");
  const act = async (path, msg, json) => { try { await api(path, { method: "POST", json }); toast(msg); hooks.refreshBadges(); draw(); } catch (e) { fail(e); draw(); } };
  const draw = async () => {
    const [rows, dir] = await Promise.all([api(`/handoffs?status=${status}&mine=${mine}`), staffDirectory()]);
    clear(body).append(table(["When", "Visitor", "Why", "Last question", "Assigned to", ""], rows.map((h) => [
      el("div", null, fmtDate(h.created_at), h.overdue ? el("div", null, badge(`No reply for ${h.age_hours} h`, "err")) : null),
      visitorCell(h),
      el("div", null, badge(REASON[h.reason] || label(h.reason), "warn"), h.course_interest ? el("div", { class: "small muted", text: h.course_interest }) : null),
      el("div", { style: "max-width:300px", text: h.last_question || "" }),
      h.status === "resolved" ? (h.assigned_to_name || h.assigned_to_email || "")
        : selectEl([["", "Not assigned"], ...dir.map((u) => [String(u.id), (u.full_name || u.email) + (u.courses && u.courses.length ? ` (${u.courses.join(", ")})` : "")])],
          h.assigned_to ? String(h.assigned_to) : "", { class: "inline-select", "aria-label": "Assigned to",
            onchange: (e) => e.target.value && act(`/handoffs/${h.id}/assign`, "Assigned", { staff_id: +e.target.value }) }),
      el("div", { class: "actions" },
        el("button", { class: "small", onclick: async () => { try { const c = await api(`/handoffs/${h.id}/conversation`); modal("Conversation", conversationView(c)); } catch (e) { fail(e); } } }, "View chat"),
        h.status === "open" ? el("button", { class: "small primary", onclick: () => act(`/handoffs/${h.id}/claim`, "Claimed") }, "Claim") : badge(h.claimed_by_email ? "Claimed by " + h.claimed_by_email : label(h.status), "info"),
        h.enquiry_id && h.status !== "resolved" ? el("button", { class: "small", onclick: () => composeMessage({ enquiry_id: h.enquiry_id }, h.name || "visitor", "", () => draw()) }, "Write reply") : null,
        h.status !== "resolved" ? el("button", { class: "small good", onclick: () => act(`/handoffs/${h.id}/resolve`, "Resolved") }, "Resolve") : null),
    ]), status === "overdue" ? "Nothing overdue. Every hand-off has a reply within 24 hours." : "No hand-offs here."));
  };
  const tabBar = el("div");
  const drawTabs = () => clear(tabBar).append(tabs([{ key: "open", label: "Open" }, { key: "overdue", label: "Overdue (24 h+)" }, { key: "claimed", label: "Claimed" }, { key: "resolved", label: "Resolved" }], status,
    (k) => { status = k; drawTabs(); guarded(main, draw); }));
  drawTabs();
  const mineBox = el("input", { type: "checkbox", id: "mine", style: "width:auto", onchange: (e) => { mine = e.target.checked; guarded(main, draw); } });
  main.append(pageHeader("Hand-offs", "Chats the assistant passed to a person. New ones are assigned by course and workload; a reply is due within 24 hours.",
    el("label", { for: "mine", class: "row", style: "margin:0;font-weight:500" }, mineBox, "Only mine")), tabBar, body);
  await guarded(main, draw);
}

/* ------------------------------------------------------------------ review queue */

async function pageFlags(main) {
  let status = "pending";
  const body = el("div");
  const decide = async (id, decision) => {
    try {
      const r = await api(`/flags/${id}/review`, { method: "POST", json: { decision } });
      toast(r.draft_message_id ? "Marked. A message draft is waiting on the Messages page." : "Saved");
      hooks.refreshBadges(); draw();
    } catch (e) { fail(e); }
  };
  const draw = async () => {
    const rows = await api(`/flags?review_status=${status}`);
    clear(body).append(table(["Severity", "Applicant", "Document", "Issue", ""], rows.map((f) => [
      badge(f.severity, sevKind(f.severity)),
      el("a", { href: `#/staff/applicants/${f.applicant_id}`, text: f.full_name }),
      f.doc_type ? docLabel(f.doc_type) : "",
      el("div", { style: "max-width:380px" }, el("strong", { text: flagLabel(f.code) }), el("div", { class: "small muted", text: f.detail })),
      el("div", { class: "actions" },
        f.document_id ? el("button", { class: "small", onclick: () => viewDocument(f.document_id) }, "View document") : null,
        status === "pending" ? [
          el("button", { class: "small good", onclick: () => decide(f.id, "approved"), title: "The issue is acceptable" }, "Looks fine"),
          el("button", { class: "small danger", onclick: () => decide(f.id, "rejected") }, "Reject"),
          el("button", { class: "small", onclick: () => decide(f.id, "doc_requested") }, "Request document")] : badge(label(f.review_status))),
    ]), "Nothing to review. 🎉"));
  };
  const tabBar = el("div");
  const drawTabs = () => clear(tabBar).append(tabs([{ key: "pending", label: "To review" }, { key: "approved", label: "Looks fine" },
    { key: "rejected", label: "Rejected" }, { key: "doc_requested", label: "Document requested" }], status, (k) => { status = k; drawTabs(); guarded(main, draw); }));
  drawTabs();
  main.append(pageHeader("Review queue", "The system only flags issues. Staff make every decision."), tabBar, body);
  await guarded(main, draw);
}

/* ------------------------------------------------------------------ applicants */

async function pageApplicants(main, id) {
  if (id) return applicantDetail(main, id);
  const body = el("div");
  const draw = async () => {
    const rows = await api("/applicants");
    clear(body).append(table(["Name", "Course", "Documents", "Added", ""], rows.map((a) => [
      el("span", null, a.full_name, " ", a.has_account ? badge("Student account", "info") : null),
      a.course || "", a.documents + (a.student_uploads ? ` (${a.student_uploads} by student)` : ""), fmtDate(a.created_at),
      el("a", { class: "btn small", href: `#/staff/applicants/${a.id}` }, "Open")]), "No applicants yet. Add one to start verifying documents."));
  };
  const add = el("button", { class: "primary" }, "Add applicant");
  add.addEventListener("click", () => {
    const name = el("input", { maxlength: "120", autocomplete: "off" }), course = el("input", { maxlength: "80", placeholder: "e.g. CSE" });
    const semail = el("input", { maxlength: "120", type: "email", placeholder: "optional" });
    const go = el("button", { class: "primary" }, "Create");
    const m = modal("New applicant", el("div", null, field("Full name (as on certificates)", name, "an"), field("Course", course, "ac"),
      field("Student account email (so they get in-app replies)", semail, "ase"), go));
    go.addEventListener("click", async () => {
      try { const r = await api("/applicants", { method: "POST", json: { full_name: name.value, course: course.value || null, student_email: semail.value || null } }); m.close(); location.hash = `#/staff/applicants/${r.id}`; }
      catch (e) { fail(e); }
    });
  });
  main.append(pageHeader("Applicants", "Students upload their own documents. You can also upload for them.", add), body);
  await guarded(main, draw);
}

/* The student sees these four steps on their "My application" page. */
function stepsEditor(applicantId, steps, redraw) {
  const rows = steps.map((s) => {
    const st = selectEl([["pending", "Not started"], ["in_progress", "In progress"], ["done", "Done"]], s.status, { class: "inline-select", "aria-label": s.title + " status" });
    const sd = el("input", { type: "date", class: "inline-select", value: s.scheduled_date || "", "aria-label": s.title + " date" });
    const note = el("input", { class: "inline-select", maxlength: "300", value: s.note || "", placeholder: "Note for the student", "aria-label": s.title + " note", style: "width:100%" });
    const save = el("button", { class: "small" }, "Save");
    save.addEventListener("click", async () => {
      setBusy(save, true);
      try {
        await api(`/applicants/${applicantId}/steps/${s.step}`, { method: "PUT", json: { status: st.value, scheduled_date: sd.value || null, note: note.value || null } });
        toast(s.title + " saved"); await redraw();
      } catch (e) { fail(e); setBusy(save, false); }
    });
    return el("div", { class: "step-edit" }, el("div", { class: "row spread" }, el("strong", { text: s.title }),
      s.completed_date ? el("span", { class: "small muted", text: "Done " + fmtDay(s.completed_date) }) : null),
      el("div", { class: "row" }, st, sd, save), note);
  });
  return el("div", { class: "card" }, el("h2", { text: "Status shown to the student" }),
    el("p", { class: "small muted", text: "Set dates here and use “Draft reminders” on the Messages page to remind the student. Every reminder waits for approval." }), rows);
}

function staffValuesForm(applicantId, a, redraw) {
  const rank = el("input", { type: "number", min: "1", step: "1", value: a.staff_rank ?? "" });
  const inter = el("input", { type: "number", min: "0", step: "0.01", value: a.staff_inter_marks ?? "" });
  const ssc = el("input", { type: "number", min: "0", step: "0.01", value: a.staff_ssc_marks ?? "" });
  const save = el("button", { class: "primary" }, "Save and compare");
  const num = (i) => (i.value.trim() === "" ? null : Number(i.value));
  save.addEventListener("click", async () => {
    setBusy(save, true, "Comparing…");
    try {
      const r = await api(`/applicants/${applicantId}/staff-values`, { method: "PUT", json: { staff_rank: num(rank), staff_inter_marks: num(inter), staff_ssc_marks: num(ssc) } });
      toast(r.flags.length ? `${r.flags.length} difference(s) flagged for review` : "Saved. Documents match these values (or are not uploaded yet).");
      hooks.refreshBadges(); await redraw();
    } catch (e) { fail(e); setBusy(save, false, "x"); }
  });
  return el("div", { class: "card" }, el("h2", { text: "Official values (typed by staff)" }),
    el("p", { class: "small muted", text: "Copy these from the allotment order or board results. The system compares them, in code, with what was read from the rank card and marks memos and flags any difference. Leave blank if unknown." }),
    el("div", { class: "form-grid" }, field("Entrance rank", rank, "svr"), field("Intermediate total marks", inter, "svi"), field("SSC total marks", ssc, "svs")), save);
}

async function applicantDetail(main, id) {
  const body = el("div");
  const draw = async () => {
    const [v, cl] = await Promise.all([api(`/applicants/${id}/verification`), api("/checklist")]);
    const steps = await api(`/applicants/${id}/steps`);
    const docType = selectEl([...cl.required, ...cl.optional].map((k) => [k, cl.labels[k] || k]), cl.required[0], { id: "dt" });
    const file = el("input", { type: "file", id: "df", accept: "image/png,image/jpeg,application/pdf" });
    const up = el("button", { class: "primary" }, "Upload and check");
    const result = el("div");
    up.addEventListener("click", async () => {
      if (!file.files[0]) return toast("Choose a file first", "err");
      const fd = new FormData(); fd.append("doc_type", docType.value); fd.append("file", file.files[0]);
      setBusy(up, true, "Reading document…");
      try {
        const r = await api(`/applicants/${id}/documents`, { method: "POST", form: fd });
        toast("Document checked: " + (r.flags.length ? r.flags.length + " item(s) flagged" : "no issues found"));
        hooks.refreshBadges(); await draw();
      } catch (e) { fail(e); setBusy(up, false, "x"); }
    });
    const extractedSummary = (x) => x ? [x.student_name, x.year_of_passing, x.marks_obtained != null ? "total " + x.marks_obtained : null, x.rank != null ? "rank " + x.rank : null].filter(Boolean).join(" · ") : "Not read";
    clear(body).append(
      el("div", { class: "card" }, el("h2", { text: "Upload a document" }),
        v.missing_documents.length ? el("div", { class: "notice warn" }, "Still missing: " + v.missing_documents.map((m) => m.label).join(", "))
          : el("div", { class: "notice" }, "All required documents are uploaded."),
        el("div", { class: "form-grid" }, field("Document type", docType, "dt"), field("File (photo up to 5 MB, PDF up to 10 MB / 10 pages)", file, "df")), up,
        el("p", { class: "small muted", style: "margin-top:10px", text: "Use sample or consented documents only. The image is read by an AI service." }), result),
      el("h2", { text: "Documents" }),
      table(["Type", "Status", "Read from document", "Uploaded", ""], v.documents.map((d) => [
        el("span", null, docLabel(d.doc_type), d.page_count > 1 ? el("span", { class: "small muted", text: ` (${d.page_count} pages)` }) : null),
        badge(label(d.status), d.status === "flagged" ? "warn" : "ok"), extractedSummary(d.extracted), fmtDate(d.created_at),
        el("button", { class: "small", onclick: () => viewDocument(d.id) }, "View")]), "No documents uploaded yet."),
      el("h2", { style: "margin-top:20px", text: "Flags" }),
      el("div", { class: "card" }, v.flags.length ? v.flags.map((f) => el("div", { class: "flagline" },
        badge(f.severity, sevKind(f.severity)),
        el("div", { class: "grow" }, el("strong", { text: flagLabel(f.code) }), el("div", { class: "small muted", text: f.detail })),
        badge(label(f.review_status), f.review_status === "pending" ? "warn" : "ok"))) : el("p", { class: "muted", text: "No flags." })),
      el("div", { class: "two", style: "margin-top:20px" }, stepsEditor(id, steps, draw), staffValuesForm(id, v.applicant, draw)));
    document.title = "Applicant: " + v.applicant.full_name;
    const h1 = head.querySelector("h1"), sub = head.querySelector("p");
    if (h1) h1.textContent = v.applicant.full_name;
    if (sub) sub.textContent = v.applicant.course ? "Course: " + v.applicant.course : "";
  };
  const head = pageHeader("Applicant", " ", el("a", { class: "btn", href: "#/staff/applicants" }, "← All applicants"));
  main.append(head, body);
  await guarded(main, draw);
}

/* ------------------------------------------------------------------ enquiries */

async function pageEnquiries(main) {
  const f = { status: "", source: "", q: "" };
  const body = el("div");
  const draw = async () => {
    const qs = new URLSearchParams(); Object.entries(f).forEach(([k, v]) => v && qs.set(k === "q" ? "q" : k, v));
    const rows = await api("/enquiries?" + qs);
    clear(body).append(table(["When", "Contact", "Course", "Source", "Region", "Status", ""], rows.map((e) => [
      fmtDate(e.created_at), visitorCell(e), e.course_interest || "", srcLabel(e.source), e.region || "",
      selectEl(STATUSES, e.status, { class: "inline-select", "aria-label": "Status", onchange: async (ev) => {
        try { await api(`/enquiries/${e.id}`, { method: "PATCH", json: { status: ev.target.value } }); toast("Status updated"); hooks.refreshBadges(); } catch (er) { fail(er); draw(); } } }),
      el("button", { class: "small", onclick: () => composeMessage({ enquiry_id: e.id }, e.name || "enquirer") }, "Message")]), "No enquiries match."));
  };
  const add = el("button", { class: "primary" }, "Add enquiry");
  add.addEventListener("click", () => {
    const i = {
      name: el("input", { maxlength: "100" }), phone: el("input", { maxlength: "20", inputmode: "tel" }), email: el("input", { maxlength: "120", type: "email" }),
      course: el("input", { maxlength: "80" }), region: el("input", { maxlength: "80" }), source: selectEl(SOURCES, "walk_in"), status: selectEl(STATUSES, "new"),
    };
    const go = el("button", { class: "primary" }, "Save");
    const m = modal("Record an enquiry", el("div", null, el("p", { class: "muted small", text: "For enquiries that came by phone, walk-in or school visit, so analytics cover every source." }),
      el("div", { class: "form-grid" }, field("Name", i.name, "en"), field("Phone", i.phone, "ep"), field("Email", i.email, "ee"), field("Course interest", i.course, "ec"),
        field("Region / town", i.region, "er"), field("Source", i.source, "es"), field("Status", i.status, "et")), go));
    go.addEventListener("click", async () => {
      try {
        await api("/enquiries", { method: "POST", json: { name: i.name.value || null, phone: i.phone.value || null, email: i.email.value || null,
          course_interest: i.course.value || null, region: i.region.value || null, source: i.source.value, status: i.status.value } });
        toast("Enquiry saved"); m.close(); draw();
      } catch (e) { fail(e); }
    });
  });
  const status = selectEl([["", "Any status"], ...STATUSES], "", { class: "inline-select", "aria-label": "Filter by status", onchange: (e) => { f.status = e.target.value; guarded(main, draw); } });
  const source = selectEl([["", "Any source"], ...SOURCES], "", { class: "inline-select", "aria-label": "Filter by source", onchange: (e) => { f.source = e.target.value; guarded(main, draw); } });
  let timer;
  const q = el("input", { class: "inline-select", style: "width:220px", placeholder: "Search name, phone, email", "aria-label": "Search",
    oninput: (e) => { clearTimeout(timer); timer = setTimeout(() => { f.q = e.target.value.trim(); guarded(main, draw); }, 300); } });
  main.append(pageHeader("Enquiries", "Everyone who has asked about admission.", add), el("div", { class: "row", style: "margin-bottom:14px" }, status, source, q), body);
  await guarded(main, draw);
}

/* ------------------------------------------------------------------ messages */

function deliveryHint(m) {
  if (m.channel === "sms") return "Send it yourself by SMS, then click Mark as sent by hand.";
  const parts = [];
  if (m.channel === "whatsapp" && m.phone_any) parts.push("WhatsApp to " + m.phone_any + " (approved template)");
  if (m.channel === "email" && m.email) parts.push("email to " + m.email);
  if (m.has_account) parts.push("in-app message in the student's account");
  return parts.length ? "Send now: " + parts.join(" and ") + "." : `No ${m.channel === "whatsapp" ? "mobile number" : "email"} or student account known. Copy the text and mark it sent by hand.`;
}
function deliveryResult(m) {
  const parts = [];
  if (m.email_status) parts.push("email " + ({ sent: "sent", simulated: "logged on the server (test mode)", failed: "FAILED", not_configured: "not set up", no_address: "no address" }[m.email_status] || m.email_status));
  if (m.wa_status) parts.push("WhatsApp " + ({ sent: "sent", simulated: "logged on the server (test mode)", failed: "FAILED", not_configured: "not set up", no_number: "no number" }[m.wa_status] || m.wa_status));
  if (m.in_app) parts.push("in-app delivered");
  if (m.send_error) parts.push(m.send_error);
  return parts.join(" · ");
}

async function pageMessages(main) {
  let status = "pending";
  const body = el("div");
  const sendNow = async (m, btn) => {
    setBusy(btn, true, "Sending…");
    try {
      const r = await api(`/messages/${m.id}/send`, { method: "POST" });
      const ext = r.email || r.whatsapp, what = r.whatsapp ? "WhatsApp" : "email", err = r.email_error || r.whatsapp_error;
      toast("Sent" + (r.in_app ? ": in-app" : "") + (ext === "sent" ? " + " + what : ext === "simulated" ? ` + ${what} (test mode: see server log)` : ext === "failed" ? `. ${what} failed: ${err}` : ""));
      hooks.refreshBadges();
    } catch (e) { fail(e); }
    draw();
  };
  const act = async (id, decision) => {
    try { await api(`/messages/${id}/decision`, { method: "POST", json: { decision } }); toast("Saved"); hooks.refreshBadges(); draw(); } catch (e) { fail(e); draw(); }
  };
  const draw = async () => {
    const rows = await api(`/messages?status=${status}`);
    clear(body);
    if (!rows.length) return body.append(el("div", { class: "card empty", text: "No messages here." }));
    rows.forEach((m) => {
      const ta = el("textarea", { "aria-label": "Message text", maxlength: "2000", ...(m.status !== "pending" ? { readonly: true } : {}) }); ta.value = m.body;
      body.append(el("div", { class: "card" },
        el("div", { class: "row spread" }, el("div", null, el("strong", { text: m.recipient || "Recipient" }), " ", el("span", { class: "muted small", text: [m.phone, m.email].filter(Boolean).join(" · ") })),
          el("div", { class: "row" }, m.kind && m.kind !== "manual" ? badge(m.kind === "reminder" ? "Reminder" : "Document request", "info") : null,
            badge(m.channel === "whatsapp" ? "WhatsApp" : m.channel), badge(label(m.status), m.status === "pending" ? "warn" : "ok"))),
        ta,
        el("div", { class: "row", style: "margin-top:10px" },
          m.status === "pending" ? [
            el("button", { class: "small", onclick: async () => { try { await api(`/messages/${m.id}`, { method: "PUT", json: { body: ta.value } }); toast("Text saved"); } catch (e) { fail(e); } } }, "Save edits"),
            el("button", { class: "small good", onclick: async () => { try { await api(`/messages/${m.id}`, { method: "PUT", json: { body: ta.value } }); act(m.id, "approved"); } catch (e) { fail(e); } } }, "Approve"),
            el("button", { class: "small danger", onclick: () => act(m.id, "rejected") }, "Reject")] : null,
          m.status === "approved" ? [
            el("button", { class: "small primary", onclick: (ev) => sendNow(m, ev.target) }, "Send now"),
            el("button", { class: "small", onclick: async () => { try { await navigator.clipboard.writeText(m.body); toast("Copied"); } catch (e) { toast("Select the text and copy it", "err"); } } }, "Copy text"),
            el("button", { class: "small", onclick: () => act(m.id, "sent") }, "Mark as sent by hand"),
            el("span", { class: "small muted", text: deliveryHint(m) })] : null,
          m.status === "sent" || m.send_error ? el("span", { class: "small muted", text: deliveryResult(m) }) : null,
          m.decided_by_email ? el("span", { class: "small muted", text: "by " + m.decided_by_email + (m.decided_at ? ", " + fmtDate(m.decided_at) : "") }) : null)));
    });
  };
  const tabBar = el("div");
  const drawTabs = () => clear(tabBar).append(tabs([{ key: "pending", label: "To approve" }, { key: "approved", label: "Approved" }, { key: "sent", label: "Sent" }, { key: "rejected", label: "Rejected" }], status,
    (k) => { status = k; drawTabs(); guarded(main, draw); }));
  drawTabs();
  const rem = el("button", { title: "Missing documents and dates in the next 7 days. Drafts only: you approve each one." }, "Draft reminders");
  rem.addEventListener("click", async () => {
    setBusy(rem, true, "Drafting…");
    try {
      const r = await api("/reminders/draft", { method: "POST" });
      toast(`${r.created} reminder draft(s) to approve` + (r.skipped_recent ? `, ${r.skipped_recent} already drafted recently` : "") + (r.skipped_no_contact ? `, ${r.skipped_no_contact} without contact details` : ""));
      hooks.refreshBadges(); status = "pending"; drawTabs(); await draw();
    } catch (e) { fail(e); }
    setBusy(rem, false, "x");
  });
  main.append(pageHeader("Messages", "Every message to a student or parent is approved by staff before it goes out (email, WhatsApp and in-app).", rem), tabBar, body);
  await guarded(main, draw);
}

/* ------------------------------------------------------------------ outreach plans */

async function pageOutreach(main) {
  const body = el("div");
  const draw = async () => {
    const plans = await api("/analytics/outreach-plans");
    clear(body);
    if (!plans.length) return body.append(el("div", { class: "card empty", text: "No plans yet. Generate a draft from the latest numbers." }));
    plans.forEach((p) => body.append(el("div", { class: "card" },
      el("div", { class: "row spread" }, el("strong", { text: p.period + " · " + fmtDate(p.created_at) }),
        badge(label(p.status), p.status === "approved" ? "ok" : p.status === "rejected" ? "err" : "warn")),
      el("p", { class: "pre", style: "margin-top:10px", text: p.plan }),
      p.status === "draft" ? (S.role === "admin" ? el("div", { class: "row" },
        el("button", { class: "good", onclick: async () => { try { await api(`/analytics/outreach-plans/${p.id}/decision?decision=approved`, { method: "POST" }); toast("Approved"); draw(); } catch (e) { fail(e); } } }, "Approve plan"),
        el("button", { class: "danger", onclick: async () => { try { await api(`/analytics/outreach-plans/${p.id}/decision?decision=rejected`, { method: "POST" }); toast("Rejected"); draw(); } catch (e) { fail(e); } } }, "Reject"))
        : el("p", { class: "small muted", text: "Waiting for an admin to approve." })) : p.approved_by_email ? el("p", { class: "small muted", text: "Decided by " + p.approved_by_email }) : null)));
  };
  const days = selectEl([["7", "last 7 days"], ["30", "last 30 days"], ["90", "last 90 days"]], "30", { class: "inline-select", "aria-label": "Period" });
  const gen = el("button", { class: "primary" }, "Generate draft plan");
  gen.addEventListener("click", async () => {
    setBusy(gen, true, "Drafting…");
    try { await api(`/analytics/outreach-plans/generate?days=${days.value}`, { method: "POST" }); toast("Draft ready"); await draw(); } catch (e) { fail(e); }
    setBusy(gen, false, "x");
  });
  main.append(pageHeader("Outreach plans", "Drafted by AI from aggregate numbers only (no personal data). An admin approves each plan."),
    el("div", { class: "row", style: "margin-bottom:14px" }, days, gen), body);
  await guarded(main, draw);
}

/* ------------------------------------------------------------------ chat quality */

function addFaqEntry(question, onDone) {
  const q = el("input", { maxlength: "300", value: question || "" });
  const a = el("textarea", { maxlength: "2000", placeholder: "The official answer, in plain words. No personal data." });
  const go = el("button", { class: "primary" }, "Add to the chatbot's knowledge");
  const m = modal("Add an answer to the FAQ", el("div", null,
    el("div", { class: "notice", text: "Written by staff, not AI. The chatbot will answer this question from your text from now on." }),
    field("Question", q, "kq"), field("Answer", a, "ka"), go));
  go.addEventListener("click", async () => {
    setBusy(go, true, "Saving…");
    try { await api("/admin/kb/entries", { method: "POST", json: { question: q.value, answer: a.value } }); toast("Added to the knowledge base"); m.close(); if (onDone) onDone(); }
    catch (e) { fail(e); setBusy(go, false, "x"); }
  });
}

async function pageQuality(main) {
  let week = null;
  const body = el("div");
  const draw = async () => {
    const d = await api("/analytics/quality?weeks=8" + (week ? "&week=" + week : ""));
    week = d.week;
    const pct = (v) => (v == null ? "n/a" : v + "%");
    clear(body).append(
      table(["Week of", "Answers", "Low confidence", "Handed to a person", "👍", "👎", "Satisfied", "Telugu", ""], d.weeks.map((w) => [
        fmtDay(w.week), String(w.answers), `${w.low_confidence} (${pct(w.low_confidence_pct)})`, String(w.handed_off),
        String(w.thumbs_up), String(w.thumbs_down), pct(w.satisfaction_pct), String(w.telugu),
        w.week === week ? badge("Showing", "info") : el("button", { class: "small", onclick: () => { week = w.week; guarded(main, draw); } }, "Show questions")]),
        "No chats in the last 8 weeks."),
      el("h2", { style: "margin-top:20px", text: week ? "Questions to look at, week of " + fmtDay(week) : "Questions to look at" }),
      el("p", { class: "small muted", text: "Low-confidence answers, questions handed off because the FAQ had no answer, and answers rated 👎. Add a good answer to the knowledge base so the bot can answer next time." }),
      d.items.length ? el("div", null, d.items.map((i) => el("div", { class: "card qitem" },
        el("div", { class: "row spread" }, el("strong", { text: i.question || "(question not found)" }),
          el("div", { class: "row" }, i.rating === "down" ? badge("👎 rated unhelpful", "err") : null, i.handed_off ? badge("Handed to a person", "warn") : null,
            i.confidence != null ? badge("confidence " + Math.round(i.confidence * 100) + "%", i.confidence < 0.55 ? "err" : "warn") : null, i.lang === "te" ? badge("Telugu", "info") : null)),
        i.comment ? el("p", { class: "small" }, el("em", { text: "Visitor: “" + i.comment + "”" })) : null,
        el("details", null, el("summary", { class: "small muted", text: "Bot's answer" }), el("p", { class: "pre small", text: i.answer })),
        S.role === "admin" ? el("button", { class: "small primary", onclick: () => addFaqEntry(i.question) }, "Add answer to FAQ")
          : el("span", { class: "small muted", text: "Ask an admin to add an answer for this to the knowledge base." }))))
        : el("div", { class: "card empty", text: "Nothing to improve this week." }));
  };
  main.append(pageHeader("Chat quality", "Weekly view of how well the chatbot answers. Counted by the system, not by AI.",
    S.role === "admin" ? el("button", { onclick: () => addFaqEntry("") }, "Add FAQ answer") : null), body);
  await guarded(main, draw);
}

/* ------------------------------------------------------------------ admin: users, knowledge base, audit */

async function pageUsers(main) {
  const body = el("div");
  const draw = async () => {
    const d = await api("/admin/users");
    clear(body).append(el("p", { class: "muted", text: `${d.student_accounts} student account(s) registered.` }),
      table(["Name", "Email", "Role", "Courses (hand-offs)", "Open hand-offs", "Active", ""], d.staff.map((u) => [
        u.full_name || "", u.email, badge(u.role, u.role === "admin" ? "info" : ""),
        u.courses && u.courses.length ? u.courses.join(", ") : el("span", { class: "muted", text: "Any course" }), String(u.open_handoffs),
        u.active ? badge("Active", "ok") : badge("Disabled", "err"),
        el("div", { class: "actions" },
          el("button", { class: "small", onclick: () => {
            const c = el("input", { maxlength: "200", value: (u.courses || []).join(", "), placeholder: "e.g. CSE, IT (empty = any course)" });
            const go = el("button", { class: "primary" }, "Save courses");
            const m = modal("Courses for " + u.email, el("div", null, el("p", { class: "small muted", text: "New hand-offs for these courses go to this person first (fewest open hand-offs wins)." }), field("Courses, separated by commas", c, "uc"), go));
            go.addEventListener("click", async () => { try { await api(`/admin/users/${u.id}`, { method: "PATCH", json: { courses: c.value.split(",").map((x) => x.trim()).filter(Boolean) } }); toast("Courses saved"); STAFF_DIR = null; m.close(); draw(); } catch (e) { fail(e); } });
          } }, "Courses"),
          el("button", { class: "small", onclick: async () => { try { await api(`/admin/users/${u.id}`, { method: "PATCH", json: { active: !u.active } }); draw(); } catch (e) { fail(e); } } }, u.active ? "Disable" : "Enable"),
          el("button", { class: "small", onclick: () => {
            const pw = el("input", { type: "password", autocomplete: "new-password", minlength: "10" }); const go = el("button", { class: "primary" }, "Set password");
            const m = modal("New password for " + u.email, el("div", null, field("Password (10+ characters)", pw, "np"), go));
            go.addEventListener("click", async () => { try { await api(`/admin/users/${u.id}`, { method: "PATCH", json: { password: pw.value } }); toast("Password changed"); m.close(); } catch (e) { fail(e); } });
          } }, "Reset password"))])));
  };
  const add = el("button", { class: "primary" }, "Add staff account");
  add.addEventListener("click", () => {
    const i = { name: el("input", { maxlength: "100" }), email: el("input", { type: "email", maxlength: "120" }), pw: el("input", { type: "password", autocomplete: "new-password" }), role: selectEl([["counsellor", "Counsellor"], ["admin", "Admin"]], "counsellor"), courses: el("input", { maxlength: "200", placeholder: "e.g. CSE, IT (empty = any)" }) };
    const go = el("button", { class: "primary" }, "Create account");
    const m = modal("New staff account", el("div", null, field("Full name", i.name, "un"), field("Email", i.email, "ue"), field("Temporary password (10+ characters)", i.pw, "up"), field("Role", i.role, "ur"), field("Courses for hand-offs", i.courses, "uco"), go));
    go.addEventListener("click", async () => {
      try { await api("/admin/users", { method: "POST", json: { full_name: i.name.value, email: i.email.value, password: i.pw.value, role: i.role.value, courses: i.courses.value.split(",").map((x) => x.trim()).filter(Boolean) } }); toast("Account created"); STAFF_DIR = null; m.close(); draw(); } catch (e) { fail(e); }
    });
  });
  main.append(pageHeader("Staff accounts", "Counsellors and admins who can sign in.", add), body);
  await guarded(main, draw);
}

async function pageKb(main) {
  const body = el("div");
  const entries = el("div");
  const drawEntries = async () => {
    const rows = await api("/admin/kb/entries");
    clear(entries).append(el("h2", { style: "margin-top:20px", text: "Answers added by staff" }),
      el("p", { class: "small muted", text: "Added from the Chat quality page. The chatbot uses them right away (as the source staff_faq_entries.md)." }),
      table(["Question", "Answer", "Added", ""], rows.map((k) => [el("div", { style: "max-width:260px", text: k.question }), el("div", { class: "pre", style: "max-width:380px", text: k.answer }),
        el("div", { class: "small" }, fmtDate(k.created_at), el("div", { class: "muted", text: k.created_by_email || "" })),
        el("button", { class: "small danger", onclick: async () => { if (!confirm("Remove this answer from the chatbot?")) return; try { await api(`/admin/kb/entries/${k.id}`, { method: "DELETE" }); toast("Removed"); draw(); } catch (e) { fail(e); } } }, "Remove")]),
        "No staff answers yet."));
  };
  const draw = async () => {
    await drawEntries();
    const rows = await api("/admin/kb");
    clear(body).append(table(["Document", "Chunks", "Updated", ""], rows.map((k) => [k.source, k.chunks, fmtDate(k.updated),
      el("button", { class: "small danger", onclick: async () => { if (!confirm("Remove " + k.source + " from the chatbot's knowledge?")) return; try { await api("/admin/kb/" + encodeURIComponent(k.source), { method: "DELETE" }); toast("Removed"); draw(); } catch (e) { fail(e); } } }, "Remove")]),
      "The chatbot has no knowledge yet. Upload the FAQ and fee documents."));
  };
  const file = el("input", { type: "file", id: "kbf", accept: ".md,.txt,text/plain,text/markdown" });
  const up = el("button", { class: "primary" }, "Upload");
  up.addEventListener("click", async () => {
    if (!file.files[0]) return toast("Choose a .md or .txt file", "err");
    const fd = new FormData(); fd.append("file", file.files[0]);
    setBusy(up, true, "Processing…");
    try { const r = await api("/admin/kb", { method: "POST", form: fd }); toast(`${r.source}: ${r.chunks} sections added`); file.value = ""; await draw(); } catch (e) { fail(e); }
    setBusy(up, false, "x");
  });
  main.append(pageHeader("Knowledge base", "The chatbot answers only from these documents."),
    el("div", { class: "card" }, el("p", { class: "small muted", text: "Upload text (.md or .txt) with the FAQ, fees, dates and eligibility. Uploading a file with the same name replaces the old version. Do not include personal data." }),
      field("File", file, "kbf"), up), body, entries);
  await guarded(main, draw);
}

async function pageAudit(main) {
  const rows = await api("/admin/audit");
  main.append(pageHeader("Audit log", "Who did what, most recent first."),
    table(["When", "Staff", "Action", "Item"], rows.map((a) => [fmtDate(a.created_at), a.staff_email || "", a.action, a.entity ? `${a.entity} #${a.entity_id ?? ""}` : ""])));
}

const STAFF_PAGES = [
  { key: "overview", title: "Overview", fn: pageOverview },
  { key: "handoffs", title: "Hand-offs", fn: pageHandoffs, badge: "open_handoffs" },
  { key: "flags", title: "Review queue", fn: pageFlags, badge: "pending_flags" },
  { key: "applicants", title: "Applicants", fn: pageApplicants },
  { key: "enquiries", title: "Enquiries", fn: pageEnquiries },
  { key: "messages", title: "Messages", fn: pageMessages, badge: "pending_messages" },
  { key: "outreach", title: "Outreach plans", fn: pageOutreach },
  { key: "quality", title: "Chat quality", fn: pageQuality },
  { key: "users", title: "Staff accounts", fn: pageUsers, admin: true },
  { key: "kb", title: "Knowledge base", fn: pageKb, admin: true },
  { key: "audit", title: "Audit log", fn: pageAudit, admin: true },
];
