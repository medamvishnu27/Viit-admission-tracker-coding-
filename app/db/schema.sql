CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS staff_users (
    id            SERIAL PRIMARY KEY,
    email         TEXT UNIQUE NOT NULL,
    password_hash TEXT NOT NULL,
    full_name     TEXT,
    role          TEXT NOT NULL DEFAULT 'counsellor' CHECK (role IN ('counsellor','admin')),
    active        BOOLEAN NOT NULL DEFAULT TRUE,
    courses       TEXT[] NOT NULL DEFAULT '{}',   -- courses this person handles (hand-off assignment)
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Optional student accounts (the chatbot also works without login).
CREATE TABLE IF NOT EXISTS student_users (
    id            SERIAL PRIMARY KEY,
    email         TEXT UNIQUE NOT NULL,
    password_hash TEXT NOT NULL,
    full_name     TEXT NOT NULL,
    phone         TEXT,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Knowledge base for RAG (FAQ, fee docs). 768-dim embeddings.
CREATE TABLE IF NOT EXISTS kb_chunks (
    id         SERIAL PRIMARY KEY,
    source     TEXT NOT NULL,
    content    TEXT NOT NULL,
    embedding  vector(768) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS kb_chunks_embedding_idx
    ON kb_chunks USING hnsw (embedding vector_cosine_ops);

-- Enquiries: one per visitor/session, tagged for analytics.
CREATE TABLE IF NOT EXISTS enquiries (
    id          SERIAL PRIMARY KEY,
    session_id  TEXT NOT NULL,
    name        TEXT,
    phone       TEXT,
    email       TEXT,
    course_interest TEXT,
    source      TEXT NOT NULL DEFAULT 'website'
                CHECK (source IN ('website','whatsapp','walk_in','call','social','school_visit','other')),
    region      TEXT,
    student_id  INT REFERENCES student_users(id) ON DELETE SET NULL,
    status      TEXT NOT NULL DEFAULT 'new'
                CHECK (status IN ('new','in_progress','applied','admitted','closed')),
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS enquiries_source_idx ON enquiries(source);
CREATE INDEX IF NOT EXISTS enquiries_region_idx ON enquiries(region);

CREATE TABLE IF NOT EXISTS conversations (
    id          SERIAL PRIMARY KEY,
    enquiry_id  INT REFERENCES enquiries(id) ON DELETE SET NULL,
    session_id  TEXT NOT NULL,
    role        TEXT NOT NULL CHECK (role IN ('user','assistant','system')),
    message     TEXT NOT NULL,
    confidence  REAL,
    handed_off  BOOLEAN NOT NULL DEFAULT FALSE,
    lang        TEXT,                        -- en | te
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS conversations_session_idx ON conversations(session_id);

-- Thumbs up / down on assistant answers (one vote per answer, can be changed).
CREATE TABLE IF NOT EXISTS chat_feedback (
    id              SERIAL PRIMARY KEY,
    conversation_id INT NOT NULL UNIQUE REFERENCES conversations(id) ON DELETE CASCADE,
    rating          TEXT NOT NULL CHECK (rating IN ('up','down')),
    comment         TEXT,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS handoffs (
    id          SERIAL PRIMARY KEY,
    session_id  TEXT NOT NULL,
    enquiry_id  INT REFERENCES enquiries(id) ON DELETE SET NULL,
    reason      TEXT NOT NULL,
    last_question TEXT,
    status      TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open','claimed','resolved')),
    claimed_by  INT REFERENCES staff_users(id),
    assigned_to INT REFERENCES staff_users(id) ON DELETE SET NULL,
    assigned_at TIMESTAMPTZ,
    responded_at TIMESTAMPTZ,                -- first reply drafted or resolved
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS handoffs_status_idx ON handoffs (status, created_at);

-- Applicants and their documents.
CREATE TABLE IF NOT EXISTS applicants (
    id         SERIAL PRIMARY KEY,
    full_name  TEXT NOT NULL,
    course     TEXT,
    enquiry_id INT REFERENCES enquiries(id) ON DELETE SET NULL,
    student_id INT REFERENCES student_users(id) ON DELETE SET NULL,
    -- values typed by staff from official lists; Python compares them with what the AI read
    staff_rank        INT,
    staff_inter_marks NUMERIC(8,2),
    staff_ssc_marks   NUMERIC(8,2),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX IF NOT EXISTS applicants_student_uniq ON applicants(student_id) WHERE student_id IS NOT NULL;

CREATE TABLE IF NOT EXISTS documents (
    id            SERIAL PRIMARY KEY,
    applicant_id  INT NOT NULL REFERENCES applicants(id) ON DELETE CASCADE,
    doc_type      TEXT NOT NULL,             -- e.g. ssc_marks, inter_marks, tc, caste, id_proof
    file_path     TEXT NOT NULL,
    extracted     JSONB,                     -- raw fields from Gemini vision
    status        TEXT NOT NULL DEFAULT 'uploaded'
                  CHECK (status IN ('uploaded','extracted','flagged','ok','rejected')),
    uploaded_by   TEXT NOT NULL DEFAULT 'staff' CHECK (uploaded_by IN ('staff','student')),
    sha256        TEXT,                      -- duplicate upload check
    page_count    INT,                       -- PDFs only
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS documents_sha256_idx ON documents (sha256);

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

CREATE TABLE IF NOT EXISTS verification_flags (
    id           SERIAL PRIMARY KEY,
    document_id  INT REFERENCES documents(id) ON DELETE CASCADE,
    applicant_id INT NOT NULL REFERENCES applicants(id) ON DELETE CASCADE,
    code         TEXT NOT NULL,              -- NAME_MISMATCH, MISSING_DOC, MARKS_OUT_OF_RANGE ...
    severity     TEXT NOT NULL DEFAULT 'warning' CHECK (severity IN ('info','warning','error')),
    detail       TEXT NOT NULL,
    review_status TEXT NOT NULL DEFAULT 'pending'
                  CHECK (review_status IN ('pending','approved','rejected','doc_requested')),
    reviewed_by  INT REFERENCES staff_users(id),
    reviewed_at  TIMESTAMPTZ,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Every outbound message needs staff approval before sending.
CREATE TABLE IF NOT EXISTS outbound_messages (
    id           SERIAL PRIMARY KEY,
    applicant_id INT REFERENCES applicants(id) ON DELETE SET NULL,
    enquiry_id   INT REFERENCES enquiries(id) ON DELETE SET NULL,
    channel      TEXT NOT NULL DEFAULT 'email' CHECK (channel IN ('email','whatsapp','sms')),
    body         TEXT NOT NULL,
    status       TEXT NOT NULL DEFAULT 'pending'
                 CHECK (status IN ('pending','approved','rejected','sent')),
    approved_by  INT REFERENCES staff_users(id),
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    decided_at   TIMESTAMPTZ,
    to_email     TEXT,
    email_status TEXT,        -- sent | failed | not_configured | simulated | no_address
    send_error   TEXT,
    in_app       BOOLEAN NOT NULL DEFAULT FALSE,
    sent_at      TIMESTAMPTZ,
    to_phone     TEXT,
    wa_status    TEXT,        -- sent | failed | not_configured | simulated
    wa_message_id TEXT,
    kind         TEXT NOT NULL DEFAULT 'manual',  -- manual | doc_request | reminder
    reminder_key TEXT         -- stops duplicate reminder drafts
);
CREATE INDEX IF NOT EXISTS outbound_reminder_key_idx ON outbound_messages (reminder_key);

-- In-app notifications shown to a logged-in student (created when staff send a message).
CREATE TABLE IF NOT EXISTS notifications (
    id         SERIAL PRIMARY KEY,
    student_id INT NOT NULL REFERENCES student_users(id) ON DELETE CASCADE,
    message_id INT REFERENCES outbound_messages(id) ON DELETE SET NULL,
    title      TEXT NOT NULL,
    body       TEXT NOT NULL,
    read_at    TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS notifications_student_idx ON notifications (student_id, id DESC);

CREATE TABLE IF NOT EXISTS outreach_plans (
    id          SERIAL PRIMARY KEY,
    period      TEXT NOT NULL,
    summary     TEXT NOT NULL,
    plan        TEXT NOT NULL,
    status      TEXT NOT NULL DEFAULT 'draft' CHECK (status IN ('draft','approved','rejected')),
    approved_by INT REFERENCES staff_users(id),
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS audit_log (
    id         SERIAL PRIMARY KEY,
    staff_id   INT REFERENCES staff_users(id),
    student_id INT REFERENCES student_users(id) ON DELETE SET NULL,
    action     TEXT NOT NULL,
    entity     TEXT,
    entity_id  INT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Short Q&A entries staff add from the chat quality page; re-ingested as one knowledge-base source.
CREATE TABLE IF NOT EXISTS kb_entries (
    id         SERIAL PRIMARY KEY,
    question   TEXT NOT NULL,
    answer     TEXT NOT NULL,
    created_by INT REFERENCES staff_users(id),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Lock the Supabase auto API: all access goes through our FastAPI backend.
DO $$
DECLARE t text;
BEGIN
  FOR t IN SELECT tablename FROM pg_tables WHERE schemaname = 'public' LOOP
    EXECUTE format('ALTER TABLE public.%I ENABLE ROW LEVEL SECURITY', t);
  END LOOP;
END $$;
