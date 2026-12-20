# Database Backup, Recovery & Rollback Notes

## Managed Backups (Supabase PostgreSQL)

- **Daily automated backups:** Enabled on Supabase Pro plans (check **Project Settings -> Database
  -> Backups** for your current tier's retention policy).
- **Free tier note:** Automated daily backups are NOT included on the Supabase Free tier — run
  manual logical backups with `pg_dump` before any major schema change or hackathon demo.
- **Point-in-Time Recovery (PITR):** Available as a Supabase add-on for minute-level recovery when
  running production workloads.

## Manual Logical Backup & Restore (Windows)

If you install PostgreSQL client tools (`winget install PostgreSQL.PostgreSQL.16`), add the `bin`
directory to `PATH` and use your Session Pooler URI stored in an env var (never inline a password
into shell history):

```powershell
# Export backup (custom compressed format)
pg_dump --format=custom --no-owner --no-privileges --dbname="$env:PG_BACKUP_URI" --file="agentguard-backup-$(Get-Date -Format 'yyyyMMdd-HHmm').dump"

# Verify archive table of contents without modifying any database
pg_restore --list "agentguard-backup-YYYYMMDD-HHMM.dump"

# Restore into a clean target database
pg_restore --clean --if-exists --no-owner --no-privileges --dbname="$env:PG_RESTORE_URI" "agentguard-backup-YYYYMMDD-HHMM.dump"
```

Store backup `.dump` files outside the git repository (encrypted at rest; never commit backups).

## Schema Migration Rollback (Alembic)

From `c:\Users\saipr\Downloads\AgentGuard\backend`:

```powershell
# Check current revision
..\.venv\Scripts\alembic.exe -c alembic.ini current

# Roll back one migration (removes RLS/trigger migration only, keeps data tables)
..\.venv\Scripts\alembic.exe -c alembic.ini downgrade -1

# Re-apply latest migration
..\.venv\Scripts\alembic.exe -c alembic.ini upgrade head
```

> **Caution:** Running `alembic downgrade base` drops all 15 tables and destroys all stored data.
> Always take a backup first.

## Audit Log Recovery & Tamper Response

- `audit_logs` is protected by both a PostgreSQL `BEFORE UPDATE OR DELETE` trigger and SHA-256
  hash chaining (`prev_hash` -> `record_hash`).
- Run `POST /orgs/{org_id}/audit-logs/verify` (or click **Verify Integrity** on the **Audit Logs**
  page) regularly and before/after demos.
- If tampering is reported at `broken_sequence_number`:
  1. Freeze writes / flip `GLOBAL_KILL_SWITCH=true`.
  2. Export the current `audit_logs` rows as forensic evidence (read-only).
  3. Compare against the last known-good backup dump.
  4. Rotate database credentials and Supabase keys immediately.
  5. Record the incident outside the compromised DB before restoring service.

## Hackathon Demo Targets (Recommended)

- **RPO (Recovery Point Objective):** Manual `pg_dump` before every major migration or demo
  rehearsal (≤ 15 minutes during rehearsal window on Free tier; daily or PITR on paid tiers).
- **RTO (Recovery Time Objective):** ≤ 15 minutes to restore a clean backup into a fresh database
  and re-run `alembic upgrade head`.
