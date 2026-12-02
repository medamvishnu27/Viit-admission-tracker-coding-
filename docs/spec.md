# Admission Management: Spec (from Vajra.ai proposal, 23 Nov 2026)

Answers admission enquiries 24x7, checks applicant documents and flags issues, and tracks enquiries by source and region to plan outreach.

- **Main users:** Admissions office, parents, students
- **Built by:** Team 3 (one VIIT faculty lead + 2-3 students)
- **Consulting partner:** Vajra.ai (architecture, weekly clinics, reviews, debugging, quality checks)
- **Build way chosen here:** Coding way (about 12 weeks full; this repo targets a pilot build)

## Modules (coding way)
| Module | What it does | Coding way |
|---|---|---|
| Admission Enquiry Chatbot | Answers parents/students 24x7 on courses, fees, eligibility, dates; hands over to staff | LangChain RAG bot; LangGraph hand-off to counsellor |
| Admission Document Verification | Reads certificates, checks names, marks, missing papers; flags issues | OCR + validation rules in code; review queue screen |
| Admission Analytics & Outreach Planner | Tracks enquiries to admissions by source and region; plans outreach | Agent over admissions DB; dashboards and plan drafts |

## Data needed
FAQ and fee documents, enquiry records, document checklist.

## Human approval
- Staff make every admission decision.
- Messages to parents are approved before sending.
- Student data stays on VIIT-approved systems.

## Tools (coding way)
Python, LangChain, LangGraph, FastAPI, PostgreSQL + pgvector, Gemini API, LangSmith, simple web front end.

## Rule
AI never does the maths. Rules and calculations are done in code. AI reads requests, explains results and drafts messages.

## Pilot "done" criteria
- Chatbot answers from FAQ/fee docs, hands over when unsure (logged).
- Certificates uploaded -> extracted -> rule-checked -> flags in staff review queue.
- Analytics shows enquiries by source and region; outreach plan drafts need staff approval.
- Staff login, env-based secrets, Docker deploy, tests, README.
