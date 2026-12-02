# VIIT Admission Management Agent (pilot build)

Chatbot + document verification + analytics/outreach for Vignan's Institute of Information Technology.
Prepared under the Vajra.ai proposal. See `docs/spec.md` and `CLAUDE.md`.

## What it is
One web app (plain HTML/JS, served by the FastAPI backend) and one Postgres database (Supabase).

| Role | Login | Can do |
|---|---|---|
| Visitor / Student | optional | Ask the admissions chatbot in English or Telugu and rate answers (thumbs up/down). Logged-in students keep their chat history, upload their own documents, see their application status (Documents, Review, Counselling, Fee) and get replies in an in-app inbox. |
| Counsellor | yes | Hand-offs (auto-assigned by course and workload, flagged after 24 h without a reply), review queue, applicants (uploads, status steps, official rank/marks), enquiries, message approval and sending (email, WhatsApp, in-app), reminder drafts, analytics and CSV export, chat quality, outreach drafts |
| Admin | yes | Everything above, plus staff accounts (and the courses each handles), FAQ upload and staff-written FAQ answers, enquiry CSV export, outreach plan approval, audit log |

Safety rules: staff decide every admission; every message to a student/parent is approved by staff before it is sent; the AI never calculates marks or eligibility (plain Python does).

## First-time setup
1. `cp .env.example .env` and fill `DATABASE_URL` (Supabase session pooler), `GOOGLE_API_KEY`, `JWT_SECRET`, `ADMIN_EMAIL`, `ADMIN_PASSWORD`.
2. Create the tables: paste `app/db/schema.sql` into the Supabase SQL Editor and run it (choose "Run and enable RLS").
   **Already set up earlier?** Run the migrations you have not run yet, in order: `002_roles_and_students.sql`, `003_student_upload_and_notifications.sql`, `004_power_features.sql` (all in `app/db/migrations/`, safe to run twice).
3. `python -m venv .venv`, activate it, `pip install -r requirements.txt`
4. `python -m scripts.create_staff` (creates the first admin from `.env`)
5. `uvicorn app.main:app --reload` then open http://127.0.0.1:8000/app/
6. Log in on the **Admin** tab, open **Knowledge base**, upload the FAQ/fee documents (or `python -m scripts.ingest_kb`), then **Staff accounts** to add counsellors.

## Replies to students
Staff draft -> approve -> **Send now**. An email message goes from the official address (counsellor as Reply-To); a WhatsApp message goes through the WhatsApp Business API as an approved template. If the student has an account they also get an in-app notification. Set `EMAIL_MODE=console` / `WHATSAPP_MODE=console` to test without sending anything; see `docs/TESTING.md`.

**Reminders**: Messages -> **Draft reminders** (or `python -m scripts.draft_reminders` once a day from Task Scheduler / cron) drafts "N documents still missing" and "your counselling date is Friday" messages from fixed templates. They wait for approval like every other message.

### WhatsApp setup (Meta WhatsApp Business Platform)
1. Create a WhatsApp Business account and phone number in Meta Business Manager; note the **phone number ID** and create a **permanent access token** (system user).
2. Create a message template, category *Utility*, name `viit_admissions_update`, language English, body: `{{1}}` (one variable; you can add fixed text around it). Wait until Meta approves it.
3. In `.env`: `WHATSAPP_MODE=cloud`, `WHATSAPP_TOKEN=...`, `WHATSAPP_PHONE_NUMBER_ID=...`, `WHATSAPP_TEMPLATE=viit_admissions_update`. Restart.
Only numbers stored on the enquiry or student account are used; 10-digit numbers get `+91`. Line breaks are sent as ` | ` because WhatsApp templates do not allow them in variables.

## Telugu
The chatbot answers in the language the visitor writes in (Telugu script or romanised Telugu). Telugu questions are also searched in English, because the FAQ is in English. `data/kb/telugu_test_questions.json` holds Telugu test questions; after uploading the FAQ run `python -m scripts.eval_telugu --answers` and fix the FAQ wording for any FAIL.

## Tests
`pytest` runs the offline tests. For the full API suite use a scratch database whose name contains `test`:
`TEST_DATABASE_URL=postgresql+psycopg://user:pass@host/viit_test pytest`  (it wipes that database).

## Data and privacy
Use sample data until VIIT approves sending real student documents to the AI service. Certificates are read by Gemini;
see the data-protection notes in the project handover.

## Deploying
See `docs/DEPLOY.md` (Docker + automatic HTTPS on a small server, or a hosting service like Render).
