# Staging schema baseline

`staging_baseline.sql` is a **manual, one-time staging bootstrap**. It is outside
the migration directory. It does not modify Supabase migration history, fix
automatic branch provisioning, or apply the registry changes in PR #42.

## Why this exists

The project history recorded by Supabase starts with the getCSV observations
table. The next migration tries to schedule a collector before the earlier
watcher schema and `pg_cron` exist. The original SQL files on main contain those
dependencies. This baseline consolidates the 30 repository migrations through
`20261125075243_aquatic_dogpatch_cso.sql` into their final structure, including
20 application tables, two views, 27 functions, three triggers, indexes, row
security and service-role access. It includes no production data or credentials.

All 20 application tables have row-level security enabled. The generator
adds the production RLS setting omitted by migration 018. For a staging
branch already initialized from the earlier baseline, the entire correction
is the following statement. Apply it only to that branch after approval.

```sql
alter table public.feed_sample_dates enable row level security;
```

## Before using it

1. Verify the target is a disposable, data-less **staging branch** by its
   project reference. Do not use the parent project. Ensure automated migration
   replay is stopped. The script cannot determine whether the connection is
   staging or recall previously queued requests.
2. Confirm the public schema is empty or has only the empty, original
   `sfpuc_getcsv_observations` table left by the failed replay. The script
   checks the table shape, rejects other app tables, and aborts if it finds
   active BWTF cron jobs. Investigate any failed check before retrying.
3. After approval, use the branch SQL editor as its database owner to run
   `staging_baseline.sql` as one transaction. It expects PostgreSQL 17,
   Supabase roles and support for `pg_net` and `pg_cron`. It creates the
   extensions if missing. It never schedules jobs or calls the watcher.
4. Verify `watcher_config.mode` is `off`, refresh and delivery settings are
   blank, `sfpuc_getcsv_runtime.enabled` is false, and the only row in
   `forecast_predictions` is ID 1 with a null snapshot. Confirm zero subscribers,
   no active BWTF jobs and no queued HTTP requests before proceeding.

The only seed rows are these disabled settings and empty runtime slots. The
schema preserves the existing function definitions, including provider URLs
inside their bodies. Keep real service credentials and production URLs out of
the staging app. No outbound requests are needed to load the baseline.

For the separate forecast work, follow PR #42's `db/staging.sql` instructions
before and immediately after its separately approved registry migration. That
migration installs a scheduled job. Keep the preview origin null until a
branch-only preview is ready. Never replay the 30 historical files over this
snapshot. A reset or another automated branch build can discard the manual
setup. Coordinating the production migration ledger with a future baseline is
a separate operation.

## Reproduce and test offline

From this directory with Node.js and npm installed, run

```sh
npm ci --ignore-scripts
npm test
```

The generator uses disposable in-memory PostgreSQL 17 databases via PGlite.
It accepts no database connection string. It replays the original SQL with
inert cron functions, no HTTP implementation and the original one-off watcher
call removed. A schema-only dump supplies the DDL. The generator restores
service-role grants, explicitly revokes client access, and adds the staging
guards and safe seed values. The tests compare both restore paths to the
full replay, exercise the original checkpoint writer, check the permissions
and verify rollback on unsafe inputs. Actual Supabase extension installation
and hosted role behavior still require a staging check.

Use `npm run build` to regenerate the SQL after reviewing the migration cutoff
and file count in `baseline.mjs`. Review the generated diff and run `npm test`
again. The pinned cutoff keeps later feature migrations separate.
