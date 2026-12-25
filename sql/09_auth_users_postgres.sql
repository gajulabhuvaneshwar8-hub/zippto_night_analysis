-- sql/09_auth_users_postgres.sql
-- Idempotent Supabase PostgreSQL schema for Zippto Night Owl authentication.
-- Run once in the Supabase SQL Editor (or via app/auth.py init_auth_db()).

CREATE TABLE IF NOT EXISTS public.users (
    id              BIGSERIAL PRIMARY KEY,
    email           TEXT NOT NULL,
    display_name    TEXT NOT NULL,
    password_hash   TEXT NOT NULL,
    role            TEXT NOT NULL DEFAULT 'viewer'
                    CHECK (role IN ('viewer', 'analyst', 'admin')),
    failed_attempts INTEGER NOT NULL DEFAULT 0 CHECK (failed_attempts >= 0),
    locked_until    DOUBLE PRECISION NOT NULL DEFAULT 0,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    last_login_at   TIMESTAMPTZ
);

-- Enforce strict case-insensitive email uniqueness without requiring citext extension.
CREATE UNIQUE INDEX IF NOT EXISTS idx_users_email_lower
    ON public.users (LOWER(email));

-- Defense-in-depth for Supabase: enable Row Level Security with NO public policies
-- so the browser-facing anon/authenticated API keys can NEVER read password_hash.
-- Server-side connections via DATABASE_URL (postgres / backend role) bypass RLS as owner.
ALTER TABLE public.users ENABLE ROW LEVEL SECURITY;

REVOKE ALL ON TABLE public.users FROM anon, authenticated;
