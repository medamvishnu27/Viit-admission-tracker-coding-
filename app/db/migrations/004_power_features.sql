-- Run ONCE in the Supabase SQL Editor ("Run and enable RLS"). Safe to run again.
-- Adds: WhatsApp delivery, chat language + feedback, hand-off assignment, applicant status steps,
-- duplicate/multi-page document info, staff-entered rank/marks, reminder drafts, staff FAQ entries.

-- Hand-off assignment: which courses a staff member handles (empty = any course).
ALTER TABLE staff_users ADD COLUMN IF NOT EXISTS courses TEXT[] NOT NULL DEFAULT '{}';

ALTER TABLE handoffs ADD COLUMN IF NOT EXISTS assigned_to  INT REFERENCES staff_users(id) ON DELETE SET NULL;
ALTER TABLE handoffs ADD COLUMN IF NOT EXISTS assigned_at  TIMESTAMPTZ;
ALTER TABLE handoffs ADD COLUMN IF NOT EXISTS responded_at TIMESTAMPTZ;  -- first reply drafted or resolved
CREATE INDEX IF NOT EXISTS handoffs_status_idx ON handoffs (status, created_at);

-- Chat language (en | te) for quality review.
ALTER TABLE conversations ADD COLUMN IF NOT EXISTS lang TEXT;

-- Thumbs up / down on assistant answers (one vote per answer, can be changed).
CREATE TABLE IF NOT EXISTS chat_feedback (
    id              SERIAL PRIMARY KEY,
    conversation_id INT NOT NULL UNIQUE REFERENCES conversations(id) ON DELETE CASCADE,
    rating          TEXT NOT NULL CHECK (rating IN ('up','down')),
    comment         TEXT,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Applicant: values typed by staff from official lists, compared in Python with what the AI read.
ALTER TABLE applicants ADD COLUMN IF NOT EXISTS staff_rank        INT;
ALTER TABLE applicants ADD COLUMN IF NOT EXISTS staff_inter_marks NUMERIC(8,2);
ALTER TABLE applicants ADD COLUMN IF NOT EXISTS staff_ssc_marks   NUMERIC(8,2);

-- Applicant status page: Documents -> Review -> Counselling -> Fee, updated by staff only.
CREATE TABLE IF NOT EXISTS applicant_steps (
    id             SERIAL PRIMARY KEY,
    applicant_id   INT NOT NULL REFERENCES applicants(id) ON DELETE CASCADE,
    step           TEXT NOT NULL CHECK (step IN ('documents','review','counselling','fee')),
    status         TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','in_progress','done')),
    scheduled_date DATE,
    completed_date DATE,
    note           TEXT,          -- shown to the student
    updated_by     INT REFERENCES staff_users(id),
    updated_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (applicant_id, step)
);

-- Documents: content hash (duplicate check) and page count (multi-page PDFs).
ALTER TABLE documents ADD COLUMN IF NOT EXISTS sha256     TEXT;
ALTER TABLE documents ADD COLUMN IF NOT EXISTS page_count INT;
CREATE INDEX IF NOT EXISTS documents_sha256_idx ON documents (sha256);

-- Outbound messages: WhatsApp delivery + reminder drafts.
ALTER TABLE outbound_messages ADD COLUMN IF NOT EXISTS to_phone       TEXT;
ALTER TABLE outbound_messages ADD COLUMN IF NOT EXISTS wa_status      TEXT;  -- sent | failed | not_configured | simulated
ALTER TABLE outbound_messages ADD COLUMN IF NOT EXISTS wa_message_id  TEXT;
ALTER TABLE outbound_messages ADD COLUMN IF NOT EXISTS kind           TEXT NOT NULL DEFAULT 'manual';  -- manual | doc_request | reminder
ALTER TABLE outbound_messages ADD COLUMN IF NOT EXISTS reminder_key   TEXT;  -- stops duplicate reminder drafts
CREATE INDEX IF NOT EXISTS outbound_reminder_key_idx ON outbound_messages (reminder_key);

-- Short Q&A entries staff add from the chat quality page; re-ingested as one knowledge-base source.
CREATE TABLE IF NOT EXISTS kb_entries (
    id         SERIAL PRIMARY KEY,
    question   TEXT NOT NULL,
    answer     TEXT NOT NULL,
    created_by INT REFERENCES staff_users(id),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

ALTER TABLE chat_feedback   ENABLE ROW LEVEL SECURITY;
ALTER TABLE applicant_steps ENABLE ROW LEVEL SECURITY;
ALTER TABLE kb_entries      ENABLE ROW LEVEL SECURITY;
