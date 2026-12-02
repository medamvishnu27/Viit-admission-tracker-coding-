# VIIT Admission Management Agent

Read `docs/spec.md` first. This is a pilot-grade AI agent for Vignan's Institute of Information Technology (VIIT), Visakhapatnam.

## Modules
1. **Admission Enquiry Chatbot**: RAG over FAQ/fee docs, 24x7, hands over to a counsellor when unsure.
2. **Admission Document Verification**: OCR (Gemini vision) + rule checks, flags go to a staff review queue.
3. **Admission Analytics & Outreach Planner**: enquiries by source and region, drafts outreach plans.

## Stack
Python 3.11, FastAPI, LangChain, LangGraph, PostgreSQL + pgvector (SQLAlchemy + psycopg), Gemini API (`google-genai` / `langchain-google-genai`), LangSmith tracing, Docker Compose. Frontend: plain HTML/CSS/JS in `app/static/app/` (no build step, no framework), served by FastAPI at `/app/`.

## Roles and screens
- **student** (optional login; chat also works anonymously; logged-in students upload their own documents and get in-app notifications via `app/student_api.py`; students never see AI flags), **counsellor**, **admin**. Separate login tabs in the web app.
- Counsellor and admin share: overview/analytics, hand-offs, review queue, applicants + document upload, enquiries, message approval, outreach drafts.
- Sending: only `approved` messages can be sent (`POST /messages/{id}/send`): email (`app/notify.py`, one official address) or WhatsApp approved template (`app/whatsapp.py`) + in-app notification. Never send pending/rejected. Reminders (`app/reminders.py`) are only ever drafted as `pending`.
- Telugu: `app/chatbot/language.py` (detection, Telugu hand-off text); Telugu questions are also searched in English. Test set: `data/kb/telugu_test_questions.json`.
- Hand-offs: auto-assigned by course/load (`app/assignment.py`), overdue after `HANDOFF_SLA_HOURS` without a drafted reply.
- Applicant status steps (`app/steps.py`) and staff-entered rank/marks are set by staff only; comparisons live in `app/verification/rules.py`.
- Admin only: staff accounts, FAQ/knowledge-base upload, outreach plan approval, audit log.
- Role checks are enforced in the API (`app/auth.py`: `get_current_staff`, `require_admin`). The UI hiding menu items is only a convenience.
- Frontend files: `ui.js` (helpers), `staff.js` (staff pages), `app.js` (router, login, chat). Always render server data with `textContent`/text nodes, never `innerHTML`.

## Hard rules (never break)
- AI never makes admission decisions. Staff decide everything. AI only reads, flags, drafts and explains.
- Every outbound message to a parent/student must be saved as `pending` and approved by staff before sending.
- Chatbot must hand over to a human when retrieval confidence is low or the user asks for a person. Log hand-offs.
- AI never does maths on marks/ranks/eligibility: use plain Python rules in `app/verification/rules.py`.
- No real student data in git, prompts, logs or tests. Use fake data in `data/`.
- Secrets only via env vars. Never commit `.env`.
- All staff endpoints require auth. Validate all inputs with Pydantic. Rate-limit public chat endpoint.

## Working style
- Plan first, then small testable steps. Write tests with each feature (`pytest`), run them, commit after each working step.
- Keep it simple: no React, no extra services beyond Postgres.
- Run: `uvicorn app.main:app --reload`, then open http://127.0.0.1:8000/app/
- Tests: `pytest` (offline). Full API tests: set `TEST_DATABASE_URL` to a scratch database with 'test' in its name (tests drop its schema).
- Database changes: add a SQL file in `app/db/migrations/` and mirror it in `app/db/schema.sql`.

## Build order
1. DB + ingestion of FAQ into `kb_chunks` (768-dim embeddings)
2. Chat endpoint (RAG) -> LangGraph hand-off -> logging
3. Document upload + Gemini extraction + rules + flags
4. Web app (app/static/app): review queue, hand-offs, message approval
5. Analytics + outreach draft (done)
6. Auth (done), rate limit (done), tests (done), Docker deploy (left: HTTPS, backups, security review)
7. WhatsApp, Telugu, reminders, hand-off assignment/SLA, status page, PDF/duplicate/staff-value checks, funnel/unanswered/CSV, feedback + quality loop (done, migration 004)
