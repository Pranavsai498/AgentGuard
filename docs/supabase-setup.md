# Supabase Setup Guide (Windows, Step by Step)

> **Security rule:** Never paste your database password, `SERVICE_ROLE` key, JWT secret, or API
> keys into chat, GitHub issues, or commits. Put them ONLY in your local `.env` files (git-ignored).

## Step 1: Create a Supabase Project

1. Go to https://supabase.com/dashboard and sign in.
2. Click **New project**.
3. Pick your Organization, enter a project name (for example, `agentguard-hackathon`), pick the
   region closest to you, and generate a strong database password (save it in a password manager).
4. Wait ~1–2 minutes until the project status is **Healthy**.

## Step 2: Configure Email/Password Auth

1. Open **Authentication -> Providers -> Email** in the Supabase sidebar.
2. Keep **Enable Email provider** turned on.
3. For quick local hackathon demos, you may optionally turn **Confirm email** off while testing;
   for production or public deployments, keep email confirmation **enabled**.
4. Open **Authentication -> URL Configuration** and add:
   - Site URL: `http://localhost:5173`
   - Redirect URLs: `http://localhost:5173/**`

## Step 3: Collect Your Connection Values (Locally)

1. **Database URI (IPv4-friendly Session Pooler — recommended on Windows):**
   - Click **Connect** at the top of the Supabase dashboard.
   - Select **Connection string -> Session pooler** (port `5432`, NOT transaction pooler `6543`
     for Alembic migrations).
   - Copy the URI, replace `[YOUR-PASSWORD]` with your database password, and change the prefix
     from `postgresql://` to `postgresql+psycopg://`, appending `?sslmode=require` if absent.
   - Example shape (placeholder):
     `postgresql+psycopg://postgres.<project-ref>:<password>@aws-0-<region>.pooler.supabase.com:5432/postgres?sslmode=require`
   - If your password contains `@`, `#`, `/`, or `%`, URL-encode those characters.

2. **Project URL & API Keys:**
   - Open **Project Settings -> API** (or **Data API / API Keys**).
   - Copy:
     - **Project URL** -> `SUPABASE_URL` and `VITE_SUPABASE_URL`
     - **anon / publishable key** -> `SUPABASE_ANON_KEY` and `VITE_SUPABASE_ANON_KEY`
     - **service_role / secret key** -> `SUPABASE_SERVICE_ROLE_KEY` (**backend `.env` ONLY**)

3. **JWT Verification Mode:**
   - Modern Supabase projects sign Auth JWTs with asymmetric keys (**ES256 / RS256**) exposed at
     `{SUPABASE_URL}/auth/v1/.well-known/jwks.json`. Keep `SUPABASE_USE_JWKS=true` and leave
     `SUPABASE_JWT_SECRET` blank.
   - Older projects using legacy **HS256** signing: find **JWT Secret** under **Project Settings
     -> API -> JWT Keys**, set `SUPABASE_JWT_SECRET` in backend `.env`, and set
     `SUPABASE_USE_JWKS=false` if JWKS is not enabled.

## Step 4: Fill `.env` and `frontend/.env` Locally

Run these commands in PowerShell from `c:\Users\saipr\Downloads\AgentGuard`:

```powershell
Copy-Item .env.example .env
Copy-Item frontend\.env.example frontend\.env
notepad .env
notepad frontend\.env
```

- In `.env`: fill `DATABASE_URL`, `SUPABASE_URL`, `SUPABASE_ANON_KEY`,
  `SUPABASE_SERVICE_ROLE_KEY`, and (only if using legacy HS256) `SUPABASE_JWT_SECRET`.
- In `frontend/.env`: fill ONLY `VITE_API_BASE_URL`, `VITE_SUPABASE_URL`, and
  `VITE_SUPABASE_ANON_KEY`. **Never put `DATABASE_URL`, `SUPABASE_SERVICE_ROLE_KEY`,
  `SUPABASE_JWT_SECRET`, or LLM keys in `frontend/.env`.**

## Step 5: Apply Migrations to Supabase PostgreSQL

From `c:\Users\saipr\Downloads\AgentGuard`:

```powershell
Set-Location backend
..\.venv\Scripts\alembic.exe -c alembic.ini upgrade head
Set-Location ..
```

Verify the schema, RLS policies, and append-only trigger in Supabase:

1. In Supabase Dashboard -> **Table Editor**, confirm all 15 tables exist.
2. In **Authentication -> Policies** (or **Database -> Tables -> Policies**), confirm RLS is
   **Enabled** on all 15 tables.
3. Restart both servers and probe `http://localhost:8000/health/db` — it should return HTTP `200`
   with `{"status":"ok", ...}`.

## Migrating Later to Google Cloud SQL (Portability)

AgentGuard uses portable SQLAlchemy 2.x models, Alembic migrations, and standard PostgreSQL
`current_setting('request.jwt.claims', true)` / `current_setting('app.current_user_id', true)`
helpers (no hard dependency on Supabase's internal `auth` schema). Switching to Google Cloud SQL
only requires updating `DATABASE_URL` and running `alembic upgrade head`.
