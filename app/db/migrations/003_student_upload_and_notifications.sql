-- Run ONCE in the Supabase SQL Editor ("Run and enable RLS"). Safe to run again.
-- Adds: student self-upload (applicant linked to student account), email delivery tracking,
-- in-app notifications for students.

ALTER TABLE applicants ADD COLUMN IF NOT EXISTS student_id INT REFERENCES student_users(id) ON DELETE SET NULL;
CREATE UNIQUE INDEX IF NOT EXISTS applicants_student_uniq ON applicants(student_id) WHERE student_id IS NOT NULL;

ALTER TABLE documents ADD COLUMN IF NOT EXISTS uploaded_by TEXT NOT NULL DEFAULT 'staff'
    CHECK (uploaded_by IN ('staff','student'));

ALTER TABLE audit_log ADD COLUMN IF NOT EXISTS student_id INT REFERENCES student_users(id) ON DELETE SET NULL;

ALTER TABLE outbound_messages ADD COLUMN IF NOT EXISTS to_email    TEXT;
ALTER TABLE outbound_messages ADD COLUMN IF NOT EXISTS email_status TEXT;   -- sent | failed | not_configured | simulated | no_address
ALTER TABLE outbound_messages ADD COLUMN IF NOT EXISTS send_error  TEXT;
ALTER TABLE outbound_messages ADD COLUMN IF NOT EXISTS in_app      BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE outbound_messages ADD COLUMN IF NOT EXISTS sent_at     TIMESTAMPTZ;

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
ALTER TABLE notifications ENABLE ROW LEVEL SECURITY;
