-- Run ONCE in the Supabase SQL Editor ("Run and enable RLS"). Safe to run again.
-- Adds: counsellor/admin roles, active flag, student accounts, student link on enquiries.

ALTER TABLE staff_users DROP CONSTRAINT IF EXISTS staff_users_role_check;
UPDATE staff_users SET role = 'counsellor' WHERE role = 'staff';
ALTER TABLE staff_users ADD CONSTRAINT staff_users_role_check CHECK (role IN ('counsellor','admin'));
ALTER TABLE staff_users ALTER COLUMN role SET DEFAULT 'counsellor';
ALTER TABLE staff_users ADD COLUMN IF NOT EXISTS active BOOLEAN NOT NULL DEFAULT TRUE;
ALTER TABLE staff_users ADD COLUMN IF NOT EXISTS full_name TEXT;

CREATE TABLE IF NOT EXISTS student_users (
    id            SERIAL PRIMARY KEY,
    email         TEXT UNIQUE NOT NULL,
    password_hash TEXT NOT NULL,
    full_name     TEXT NOT NULL,
    phone         TEXT,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);

ALTER TABLE enquiries ADD COLUMN IF NOT EXISTS student_id INT REFERENCES student_users(id) ON DELETE SET NULL;

ALTER TABLE student_users ENABLE ROW LEVEL SECURITY;
