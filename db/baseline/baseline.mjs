// Run from db/baseline with npm test or npm run build. No connection URL is accepted.
import assert from 'node:assert/strict'
import { readFileSync, readdirSync, writeFileSync } from 'node:fs'
import { PGlite } from '@electric-sql/pglite'
import { pgDump } from '@electric-sql/pglite-tools/pg_dump'

const migrations = new URL('../migrations/', import.meta.url)
const last = '20261125075243_aquatic_dogpatch_cso.sql'
const files = readdirSync(migrations).filter(f => f.endsWith('.sql') && f <= last).sort()
assert.equal(files.length, 30, 'Review changes to historical inputs before regenerating')
const read = file => readFileSync(new URL(file, migrations), 'utf8')
const firstRecorded = read('20261118042120_sfpuc_getcsv_observations.sql')
const target = new URL('staging_baseline.sql', import.meta.url)
const extensions = 'create extension if not exists pg_net;\ncreate extension if not exists pg_cron;'

// No HTTP implementation or job runner exists in these in-memory databases.
async function database() {
  const db = new PGlite()
  await db.exec(`
    create role anon;
    create role authenticated;
    create role service_role bypassrls;
    create schema net;
    create schema cron;
    create table cron.job (jobname text, active boolean);
    create function cron.unschedule(text) returns boolean language sql as 'select false';
    create function cron.schedule(text,text,text) returns bigint language sql as 'select 1::bigint';
  `)
  return db
}

async function dump(db) {
  const file = await pgDump({ pg: db, args: [
    '--schema-only', '--schema=public', '--no-owner', '--no-privileges'
  ] })
  // The WASM pg_dump shares this connection and leaves a read-only transaction.
  await db.exec('rollback; reset all; set search_path = public;')
  const sql = await file.text()
  // Remove session-wide dump settings, schema creation and pg_dump directives.
  const start = sql.indexOf('CREATE FUNCTION public.')
  const end = sql.indexOf('-- PostgreSQL database dump complete')
  assert(start > 0 && end > start)
  return sql.slice(start, end).trim().replace(/\n--$/, '').trim()
    .replace(/^SET default_(tablespace|table_access_method) = .*;$/gm, '')
    .replace(/^--\n-- Name: .*; Type: .*; Schema: public; Owner: -\n--\n/gm, '')
    .replace(/\n{3,}(?=(?:CREATE |ALTER TABLE |COMMENT ON ))/g, '\n\n')
}

// Explicitly undo Supabase default API grants only on objects owned by the app.
// Restore service_role permissions from the original migration chain.
async function grants(db) {
  const {rows} = await db.query(`
    select case relkind when 'S' then 'sequence' else 'table' end as kind,
           'public.' || quote_ident(relname) as object,
           (select string_agg(privilege_type, ', ' order by privilege_type)
              from aclexplode(relacl) where grantee = 'service_role'::regrole) as perms
    from pg_class where relnamespace = 'public'::regnamespace and relkind in ('r','v','S')
    union all
    select 'function', format('public.%I(%s)', proname, pg_get_function_identity_arguments(oid)),
           case when has_function_privilege('service_role', oid, 'execute') then 'EXECUTE' end
    from pg_proc where pronamespace = 'public'::regnamespace
    order by 1,2
  `)
  return ['grant usage on schema public to service_role;', ...rows.flatMap(({kind, object, perms}) => [
    `revoke all on ${kind} ${object} from public, anon, authenticated, service_role;`,
    ...(perms ? [`grant ${perms} on ${kind} ${object} to service_role;`] : [])
  ])].join('\n')
}

// The failed dashboard branch already has one table. Only skip that exact
// empty table, with its original columns, constraints, RLS, and indexes.
const observationShape = `select md5(jsonb_build_array(
    c.relkind, c.relrowsecurity, c.relhastriggers,
    (select jsonb_agg(jsonb_build_array(a.attname, a.atttypid::regtype::text, a.attnotnull,
      pg_get_expr(d.adbin, d.adrelid)) order by a.attnum)
     from pg_attribute a left join pg_attrdef d on d.adrelid=a.attrelid and d.adnum=a.attnum
     where a.attrelid=c.oid and a.attnum > 0 and not a.attisdropped),
    (select jsonb_agg(pg_get_constraintdef(oid) order by conname collate "C")
     from pg_constraint where conrelid=c.oid and contype in ('p','c','u','f')),
    (select jsonb_agg(pg_get_indexdef(indexrelid) order by pg_get_indexdef(indexrelid) collate "C")
     from pg_index where indrelid=c.oid)
  )::text) as fingerprint
  from pg_class c where c.oid = to_regclass('public.sfpuc_getcsv_observations')`

async function generate(db) {
  for (const name of files) {
    const sql = read(name).replace(extensions, '').replace(/^select public\.bwtf_shadow_tick\(\);$/gm, '')
    await db.exec(sql)
  }
  // Match production. Migration 018 revoked client grants but omitted RLS.
  await db.exec('alter table public.feed_sample_dates enable row level security;')
  const shape = (await db.query(observationShape)).rows[0].fingerprint
  const schema = await dump(db)
  // All statements for an already-applied observation table are skipped together.
  let wrapped = 0
  const ddl = schema.replace(/^(CREATE TABLE public\.sfpuc_getcsv_observations \([\s\S]*?^\);|ALTER TABLE ONLY public\.sfpuc_getcsv_observations\n +ADD CONSTRAINT [^;]+;|CREATE INDEX sfpuc_getcsv_observations_observed_idx [^;]+;)/gm, sql => {
    wrapped++
    return sql.replace('CREATE TABLE public.', 'CREATE TABLE IF NOT EXISTS public.')
      .replace('CREATE INDEX sfpuc_', 'CREATE INDEX IF NOT EXISTS sfpuc_')
      .replace(/^ALTER TABLE ONLY[\s\S]*$/, stmt => `do $pk$
begin
  if not exists (select from pg_constraint where conrelid='public.sfpuc_getcsv_observations'::regclass and contype='p') then
    ${stmt}
  end if;
end $pk$;`)
  })
  assert.equal(wrapped, 3)
  return `-- Generated by db/baseline/baseline.mjs through ${last}.
-- STAGING ONLY. Review README.md first. No production rows, secrets or scheduled jobs.
begin;
set local lock_timeout = '5s';
set local search_path = public;

do $guard$
begin
  if exists (select from pg_class where relnamespace='public'::regnamespace
             and relkind in ('r','p','v','m','f') and relname <> 'sfpuc_getcsv_observations') then
    raise exception 'Expected a fresh staging schema or only the initial getCSV table';
  end if;
  if to_regclass('public.sfpuc_getcsv_observations') is not null then
    lock table public.sfpuc_getcsv_observations in access exclusive mode;
    if (${observationShape}) is distinct from '${shape}' then
      raise exception 'Unexpected getCSV schema';
    end if;
    if exists (select from public.sfpuc_getcsv_observations) then
      raise exception 'Staging must have no observations';
    end if;
  end if;
end $guard$;

${extensions}
do $jobs$
begin
  if exists (select from cron.job where active and jobname like 'bwtf-%') then
    raise exception 'Active BWTF jobs in staging';
  end if;
end $jobs$;

-- pg_dump orders some functions before their tables.
set local check_function_bodies = off;
${ddl}

-- Restrict access even on projects with automatic Data API grants.
${await grants(db)}

-- Seed only the empty runtime slots and non-delivering configuration.
insert into public.forecast_predictions (id) values (1);
insert into public.watcher_runtime (id) values (1);
insert into public.sfpuc_getcsv_runtime (id, enabled) values (1, false);
insert into public.watcher_config (key, value) values
  ('mode','off'), ('brevo_api_key',''), ('alert_from_email',''),
  ('forecast_refresh_url',''), ('healthchecks_ping_url',''), ('keepalive_url',''),
  ('site_url','https://staging.invalid');
commit;
`
}

// Compare a full replay and both supported restore states, including permissions.
async function verify(schema, expected, partial) {
  const db = await database()
  try {
    await db.exec(`alter default privileges in schema public grant all on tables to anon, authenticated, service_role;
      alter default privileges in schema public grant execute on functions to anon, authenticated, service_role;
      alter default privileges in schema public grant all on sequences to anon, authenticated, service_role;`)
    if (partial) await db.exec(firstRecorded)
    const sql = schema.replace(extensions, '')
    await db.exec(sql)
    const actual = await dump(db)
    if (actual !== expected) {
      const i = [...actual].findIndex((ch,i) => ch !== expected[i])
      throw Error(`Schema mismatch at ${i}: ${actual.slice(i,i+85)} vs ${expected.slice(i,i+85)}`)
    }
    const unprotected = await db.query(`select relname from pg_class
      where relnamespace='public'::regnamespace and relkind in ('r','p') and not relrowsecurity`)
    assert.deepEqual(unprotected.rows, [], 'Every staging application table must have RLS enabled')
    assert.equal((await db.query('select count(*) from public.subscribers')).rows[0].count, 0)
    assert.equal((await db.query('select count(*) from cron.job')).rows[0].count, 0)
    const config = Object.fromEntries((await db.query('select key, value from watcher_config')).rows.map(r => [r.key,r.value]))
    assert.equal(config.mode, 'off')
    for (const key of ['brevo_api_key','forecast_refresh_url','healthchecks_ping_url','keepalive_url']) assert.equal(config[key], '')
    assert.equal((await db.query('select snapshot from public.forecast_predictions where id=1')).rows[0].snapshot,null)
    assert.equal((await db.query("select enabled from sfpuc_getcsv_runtime where id=1")).rows[0].enabled,false)
    for (const role of ['anon','authenticated']) {
      const result = await db.query(`select
        exists (select from pg_class where relnamespace='public'::regnamespace
          and relkind in ('r','v') and has_table_privilege($1, oid, 'SELECT,INSERT,UPDATE,DELETE')) as exposed,
        exists (select from pg_proc where pronamespace='public'::regnamespace
          and has_function_privilege($1, oid, 'execute')) as callable`, [role])
      assert.deepEqual(result.rows[0], {exposed:false,callable:false})
    }
    assert.equal((await db.query("select has_table_privilege('service_role','public.forecast_predictions','UPDATE') as ok")).rows[0].ok, true)
    // The official writer still picks the first Pacific checkpoint in a slot.
    // pg_net has no HTTP functions here, so a real request cannot be sent.
    await db.exec(`
      select public.bwtf_shadow_tick();
      select public.bwtf_getcsv_tick();
      set role service_role;
      select public.bwtf_forecast_refresh();
      select public.bwtf_record_forecast('2026-12-16', '{"run":1}', '2026-12-16T08:05:00Z');
      select public.bwtf_record_forecast('2026-12-16', '{"run":2}', '2026-12-16T08:35:00Z');
      reset role;
    `)
    assert.deepEqual((await db.query('select slot_hour, snapshot from forecast_checkpoints')).rows,
      [{slot_hour: 0, snapshot: {run: 1}}])
    assert.equal((await db.query('select count(*) from watcher_errors')).rows[0].count, 0)
    await assert.rejects(db.exec(sql), /Expected a fresh staging schema/)
    console.log('PASS', partial ? 'partial' : 'empty', 'schema, grants, safe defaults and replay guard')
  } finally {
    await db.close()
  }
}

async function verifyGuards(schema) {
  const db = await database()
  const sql = schema.replace(extensions, '')
  try {
    // Any refusal must roll back without installing application objects.
    for (const [setup, reason] of [
      ["insert into cron.job values ('bwtf-forecast-refresh', true)", /Active BWTF jobs/],
      ["delete from cron.job; " + firstRecorded + `
        insert into public.sfpuc_getcsv_observations
          (source_code,sample_date,analyte,observed_at,value_raw,observation_kind,recording_source)
        values ('example', current_date, 'test', now(), '0', 'baseline', 'collector')`, /must have no observations/],
      ['alter table sfpuc_getcsv_observations add column unexpected text', /Unexpected getCSV schema/],
      ['create table public.subscribers (id uuid)', /Expected a fresh staging schema/],
    ]) {
      await db.exec(setup)
      await assert.rejects(db.exec(sql), reason)
      await db.exec('rollback')
      assert.equal((await db.query("select to_regclass('public.forecast_predictions') as t")).rows[0].t, null)
    }
    console.log('PASS active jobs, nonempty data, schema drift, existing application and rollback guards')
  } finally {
    await db.close()
  }
}

async function main() {
  const source = await database()
  let sql, expected
  try {
    sql = await generate(source)
    expected = await dump(source)
  } finally {
    await source.close()
  }
  await verify(sql, expected, false)
  await verify(sql, expected, true)
  await verifyGuards(sql)
  if (process.argv.includes('--write')) writeFileSync(target,sql)
  else assert(readFileSync(target,'utf8') === sql, 'Rebuild the baseline with npm run build')
}

main().catch(err => {
  console.error(err.message, err.position, err.where)
  process.exitCode=1
})
