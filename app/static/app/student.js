"use strict";
/* Student pages: my application (upload documents) and my notifications. */

const DOC_STATUS = {
  received: ["Received", "info"], under_review: ["Under review by staff", "warn"], checked: ["Checked by staff", "ok"],
  upload_again: ["Please upload again", "err"], needs_attention: ["Contact the admissions office", "err"],
};

async function viewMyDocument(docId) {
  const w = window.open("", "_blank");
  try {
    const r = await api(`/me/application/documents/${docId}/file`, { raw: true });
    const url = URL.createObjectURL(await r.blob());
    if (w) w.location = url; else toast("Allow pop-ups to view documents", "err");
  } catch (e) { if (w) w.close(); fail(e); }
}

/* Documents -> Review -> Counselling -> Fee. Staff set these; the student only reads them. */
function stepper(steps, current) {
  return el("ol", { class: "stepper", "aria-label": "Application progress" }, steps.map((s, i) => {
    const [txt, kind] = STEP_STATUS[s.status] || [label(s.status), ""];
    const when = s.status === "done" && s.completed_date ? "Done on " + fmtDay(s.completed_date)
      : s.scheduled_date ? "Date: " + fmtDay(s.scheduled_date) : "";
    return el("li", { class: "step " + s.status + (s.step === current ? " current" : ""), "aria-current": s.step === current ? "step" : null },
      el("span", { class: "dot", "aria-hidden": "true", text: s.status === "done" ? "✓" : String(i + 1) }),
      el("div", null, el("strong", { text: s.title }), " ", badge(txt, kind),
        when ? el("div", { class: "small", text: when }) : null,
        s.note ? el("div", { class: "small muted", text: s.note }) : null));
  }));
}

async function pageMyApplication(root) {
  if (S.role !== "student") { location.hash = "#/login/student"; return; }
  const body = el("div");
  root.append(el("main", { class: "container" }, el("h1", { text: "My application" }), body));
  document.title = "My application · VIIT Admissions";

  const draw = async () => {
    let v;
    try { v = await api("/me/application"); } catch (e) { clear(body).append(el("p", { class: "danger", text: e.message })); return; }
    clear(body);

    if (!v.applicant) {
      const name = el("input", { maxlength: "120", autocomplete: "name", value: S.name || "" });
      const course = el("input", { maxlength: "80", placeholder: "e.g. CSE" });
      const go = el("button", { class: "primary" }, "Start my application");
      go.addEventListener("click", async () => {
        setBusy(go, true, "Please wait…");
        try { await api("/me/application", { method: "POST", json: { full_name: name.value, course: course.value || null } }); draw(); }
        catch (e) { fail(e); setBusy(go, false, "x"); }
      });
      body.append(el("div", { class: "card" }, el("h2", { text: "Start your application" }),
        el("p", { class: "muted", text: "Enter your name exactly as it is printed on your certificates. We compare the two when we check your documents." }),
        el("div", { class: "form-grid" }, field("Full name (as on certificates)", name, "sn"), field("Course you want", course, "sc")), go));
      return;
    }

    const docType = selectEl([...v.required, ...v.optional].map((d) => [d.doc_type, d.label]), (v.missing[0] || v.required[0]).doc_type, { id: "mdt" });
    const file = el("input", { type: "file", id: "mdf", accept: "image/png,image/jpeg,application/pdf" });
    const up = el("button", { class: "primary" }, "Upload");
    up.addEventListener("click", async () => {
      if (!file.files[0]) return toast("Choose a file first", "err");
      const fd = new FormData(); fd.append("doc_type", docType.value); fd.append("file", file.files[0]);
      setBusy(up, true, "Uploading… this can take up to 30 seconds");
      try { await api("/me/application/documents", { method: "POST", form: fd }); toast("Document received. Staff will review it."); await draw(); }
      catch (e) { fail(e); setBusy(up, false, "x"); }
    });

    body.append(
      el("p", { class: "muted", text: `${v.applicant.full_name}${v.applicant.course ? " · " + v.applicant.course : ""}` }),
      el("div", { class: "card" }, el("h2", { text: "Where my application is" }), stepper(v.steps, v.current_step),
        el("p", { class: "small muted", style: "margin:10px 0 0", text: "Our admissions staff update these steps and dates. Only staff make admission decisions." })),
      el("div", { class: "card" }, el("h2", { text: "Required documents" }),
        v.missing.length ? el("div", { class: "notice warn" }, "Still to upload: " + v.missing.map((m) => m.label).join(", "))
          : el("div", { class: "notice" }, "All required documents are uploaded. Staff will contact you if anything else is needed."),
        el("ul", { class: "checklist" }, [...v.required, ...v.optional.map((o) => ({ ...o, optional: true }))].map((d) =>
          el("li", null, badge(d.uploaded ? "Uploaded" : "Not yet", d.uploaded ? "ok" : "warn"), " ", d.label, d.optional ? el("span", { class: "muted small", text: " (optional)" }) : null)))),
      el("div", { class: "card" }, el("h2", { text: "Upload a document" }),
        el("div", { class: "form-grid" }, field("Document type", docType, "mdt"), field("File (photo up to 5 MB, or PDF up to 10 MB / 10 pages)", file, "mdf")), up,
        el("p", { class: "small muted", style: "margin-top:10px", text: "Your document is read by an AI service and then checked by our staff. Only staff decide about your admission. Upload clear, full-page photos or scans. A certificate with several pages (front and back) can be one PDF." })),
      el("h2", { text: "My uploads" }),
      table(["Document", "Status", "Uploaded", ""], v.documents.map((d) => [
        d.label, badge(...(DOC_STATUS[d.status] || [label(d.status), ""])), fmtDate(d.created_at),
        el("button", { class: "small", onclick: () => viewMyDocument(d.id) }, "View")]), "You have not uploaded anything yet."));
  };
  await draw();
}

async function pageMyNotifications(root) {
  if (S.role !== "student") { location.hash = "#/login/student"; return; }
  const body = el("div");
  const markAll = el("button", { class: "small" }, "Mark all as read");
  root.append(el("main", { class: "container" }, el("div", { class: "row spread" }, el("h1", { text: "Notifications" }), markAll), body));
  document.title = "Notifications · VIIT Admissions";
  const draw = async () => {
    let r;
    try { r = await api("/me/notifications"); } catch (e) { clear(body).append(el("p", { class: "danger", text: e.message })); return; }
    clear(body);
    hooks.setUnread(r.unread);
    markAll.disabled = !r.unread;
    if (!r.items.length) return body.append(el("div", { class: "card empty", text: "No messages yet. Replies from our staff will appear here." }));
    r.items.forEach((n) => body.append(el("div", { class: "card notif" + (n.read_at ? "" : " unread") },
      el("div", { class: "row spread" }, el("strong", { text: n.title }), el("span", { class: "small muted", text: fmtDate(n.created_at) })),
      el("p", { class: "pre", text: n.body }),
      n.read_at ? null : el("button", { class: "small", onclick: async () => { try { await api(`/me/notifications/${n.id}/read`, { method: "POST" }); draw(); } catch (e) { fail(e); } } }, "Mark as read"))));
  };
  markAll.addEventListener("click", async () => { try { await api("/me/notifications/read-all", { method: "POST" }); draw(); } catch (e) { fail(e); } });
  await draw();
}
