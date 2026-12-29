// Run with PGLITE_MODULE as in test_alerts_frequency.mjs. --staging-sql
// only prints a rollback-only rehearsal for the isolated, data-less branch.
// Neither path has any transport to Brevo or uses real credentials.
import fs from 'node:fs';
import assert from 'node:assert/strict';
const read = name => fs.readFileSync('db/migrations/' + name, 'utf8');
const hosted = process.argv.includes('--staging-sql');
const slice = (name, start, end) => {
  const s = read(name);
  assert(s.indexOf(start) >= 0 && s.indexOf(end) > s.indexOf(start));
  return s.slice(s.indexOf(start),s.indexOf(end));
};
const base = name => read(name).replace(/^begin;|^commit;/gm,'');
const grouped = base('20261225025430_grouped_alert_email.sql');
const migration = base('20261229004734_alert_delivery_queue.sql');
assert.equal((migration.match(/net\.http_post\(/g)||[]).length,1);
const sql = `
begin;
set local lock_timeout='2s';
set local plpgsql.check_asserts=on;
do $$ begin
  if not exists(select from public.watcher_config where key='mode' and value='off')
    or exists(select from public.watcher_config where key='brevo_api_key' and value<>'')
    or exists(select from public.subscribers) or exists(select from public.alert_deliveries)
    or exists(select from public.alert_pending) or exists(select from public.watcher_state_shadow)
    or exists(select from public.simulated_cso)
    or exists(select from cron.job where active and jobname in ('bwtf-check-deliveries','bwtf-shadow-tick','bwtf-send-alerts'))
  then raise exception 'Use only the empty staging branch with no sender credentials'; end if;
end $$;
create temporary table requests(id bigserial primary key, body jsonb, posted_at timestamptz);
create temporary table replies(id bigint primary key,status_code integer,content text,headers jsonb,
  error_msg text,timed_out boolean default false);
create temporary table ticks(t timestamptz);
insert into ticks values(now());
create function pg_temp.test_time() returns timestamptz language sql as 'select t from pg_temp.ticks';
create function pg_temp.fake_post(url text,body jsonb,headers jsonb,timeout_milliseconds int)
returns bigint language plpgsql as $$
declare req bigint;
begin
  assert url='mock://disabled';
  assert headers->>'api-key'='synthetic' and body#>>'{to,0,email}' like '%@example.invalid';
  assert jsonb_array_length(body->'to')=1 and timeout_milliseconds=15000;
  insert into pg_temp.requests(body,posted_at) values($2,pg_temp.test_time()) returning id into req;
  return req;
end $$;
${grouped}
${migration.replaceAll('clock_timestamp()', 'pg_temp.test_time()')}
insert into watcher_config(key,value) values('brevo_api_key','synthetic'),('alert_from_email','sender@example.invalid')
  on conflict(key) do update set value=excluded.value;
update watcher_config set value='live' where key='mode';
create function pg_temp.advance(seconds int) returns void language sql as $$
  update pg_temp.ticks set t=t+make_interval(secs=>$1)
$$;
create function pg_temp.respond(code int, extra jsonb default '{}') returns void language sql as $$
  insert into pg_temp.replies(id,status_code,content,headers)
    select id,$1,case when $1=201 then jsonb_build_object('messageId','test-'||id)::text end,
    '{"x-sib-ratelimit-limit":"10","x-sib-ratelimit-remaining":"0","x-sib-ratelimit-reset":"1"}'::jsonb || $2
    from pg_temp.requests on conflict do nothing
$$;
create function pg_temp.fixture(n int) returns void language plpgsql as $$
begin
  delete from alert_deliveries;
  delete from subscribers;
  delete from watcher_state_shadow;
  delete from alert_status_day;
  delete from pg_temp.requests;
  delete from pg_temp.replies;
  update pg_temp.ticks set t=now();
  update alert_send_clock set ready_at='-infinity';
  insert into subscribers(email,station_ids) select 'test-'||i||'@example.invalid',array['4608']
    from generate_series(1,n) i;
  perform bwtf_process_payload('[{"stationid":"4608","stationname":"Test","s_color":"G"}]','live');
  perform bwtf_process_payload('[{"stationid":"4608","stationname":"Test","s_color":"R"}]','live');
  assert (select count(*)=n from alert_pending),'window count';
  update alert_pending set due_at=now()-interval '1 second';
  perform bwtf_process_payload('[{"stationid":"4608","stationname":"Test","s_color":"R"}]','live');
  perform bwtf_flush_alerts(now());
  assert not exists(select from alert_pending);
  assert not exists(select from pg_temp.requests),'dispatch must only enqueue';
  assert (select count(*)=n from alert_deliveries where send_state='queued' and alert_log_id is not null);
  assert (select active from cron.job where jobname='bwtf-send-alerts');
end $$;
do $test$
declare n int; i int; remaining int;
begin
  assert not has_function_privilege('anon','public.bwtf_send_alerts()','execute');
  assert not has_function_privilege('authenticated','public.bwtf_collect_attempts()','execute');
  assert not has_table_privilege('anon','public.alert_delivery_health','select');
  assert not has_table_privilege('authenticated','public.alert_delivery_attempts','select');
  assert (select not active from cron.job where jobname='bwtf-send-alerts');
  foreach n in array array[19,50,100,500] loop
    perform pg_temp.fixture(n);
    remaining := n;
    while remaining>0 loop
      assert bwtf_send_alerts()=least(remaining,5),'paced batch';
      assert bwtf_send_alerts()=0,'overlap before response';
      perform pg_temp.respond(201);
      assert bwtf_send_alerts()=0,'too soon';
      perform pg_temp.advance(1);
      remaining := remaining-5;
    end loop;
    assert (select count(*)=n and count(distinct body#>>'{to,0,email}')=n from pg_temp.requests);
    assert not exists(select from pg_temp.requests group by posted_at having count(*)>5);
    assert not exists(select from pg_temp.requests where body#>>'{headers,List-Unsubscribe-Post}'
      is distinct from 'List-Unsubscribe=One-Click' or body->>'htmlContent' is null);
    assert (select intended=n and accepted=n and delivered=0 and outstanding=0 from alert_delivery_health);
    assert (select not active from cron.job where jobname='bwtf-send-alerts');
    assert (select count(distinct message_id)=n from alert_deliveries where attempt_count=1);
  end loop;

  -- Exactly nine explicit rejections across a 19-message run.
  perform pg_temp.fixture(19);
  for i in 1..4 loop
    assert bwtf_send_alerts()=least(5,19-5*(i-1));
    insert into pg_temp.replies(id,status_code,headers)
      select id,429,'{"x-sib-ratelimit-limit":"10","x-sib-ratelimit-reset":"1"}' from pg_temp.requests
      where posted_at=pg_temp.test_time() limit (case when i=1 then 5 when i=2 then 4 else 0 end);
    perform pg_temp.respond(201);
    assert bwtf_send_alerts()=0;
    perform pg_temp.advance(1);
  end loop;
  assert (select accepted=10 and retrying=9 and throttled_24h=9 from alert_delivery_health);
  assert bwtf_send_alerts()=0;
  perform pg_temp.advance(1);
  assert bwtf_send_alerts()=5;
  perform pg_temp.respond(201);
  perform pg_temp.advance(1);
  assert bwtf_send_alerts()=4;
  perform pg_temp.respond(201);
  assert bwtf_send_alerts()=0;
  assert (select count(*)=28 from pg_temp.requests);
  assert not exists(select from pg_temp.requests group by posted_at having count(*)>5);
  assert not exists(select from pg_temp.requests group by body#>>'{tags,1}' having count(distinct body)>1);
  assert (select count(distinct body#>>'{to,0,email}')=19 from pg_temp.requests join pg_temp.replies using(id) where status_code=201);
  assert (select count(distinct body#>>'{tags,1}')=19 from pg_temp.requests join pg_temp.replies using(id) where status_code=201);
  assert (select accepted=19 and retried=9 and failed=0 from alert_delivery_health);
  assert (select count(*)=9 from alert_delivery_attempts where http_status=429 and rate_limit='10');
  update alert_deliveries set delivery_state='delivered';
  assert (select delivered=19 and accepted=0 from alert_delivery_health);

  perform pg_temp.fixture(1);
  for i in 1..4 loop
    assert bwtf_send_alerts()=1;
    perform pg_temp.respond(429,case when i=1 then '{"Retry-After":"12"}'::jsonb else '{}' end);
    assert bwtf_send_alerts()=0;
    perform pg_temp.advance((array[12,15,60,100])[i]-1);
    assert bwtf_send_alerts()=0;
    perform pg_temp.advance(1);
  end loop;
  assert bwtf_send_alerts()=0;
  assert (select failed=1 and review_24h=1 from alert_delivery_health);
  assert (select count(*)=4 from pg_temp.requests);
  assert (select retry_after='12' from alert_delivery_attempts where attempt=1);
  assert bwtf_retry_delay('Fri, 01 Jan 2027 00:00:30 GMT','2027-01-01 00:00Z')=interval '30 seconds';

  perform pg_temp.fixture(5);
  assert bwtf_send_alerts()=5;
  insert into pg_temp.replies(id,status_code,timed_out) select id,
    (array[400,503,null,201])[rn],rn=3 from
    (select id,row_number() over(order by id) rn from pg_temp.requests) t where rn<=4;
  perform pg_temp.advance(121);
  assert bwtf_send_alerts()=0;
  assert (select failed=1 and uncertain=3 and accepted=1 from alert_delivery_health);
  assert (select count(*)=5 from pg_temp.requests);
  -- A delayed provider response cannot release a duplicate. A transaction
  -- aborted mid-batch leaves no phantom requests or attempts.
  perform pg_temp.fixture(6);
  begin
    assert bwtf_send_alerts()=5;
    raise exception 'simulate aborted worker' using errcode='P0199';
  exception when sqlstate 'P0199' then null;
  end;
  assert not exists(select from pg_temp.requests);
  assert not exists(select from alert_delivery_attempts);
  assert bwtf_send_alerts()=5;
  perform pg_temp.advance(90);
  assert bwtf_send_alerts()=0;
  perform pg_temp.respond(201);
  assert bwtf_send_alerts()=1;
  perform pg_temp.respond(201);
  assert bwtf_send_alerts()=0;
  assert (select accepted=6 and retried=0 from alert_delivery_health);

  -- Pre-migration failures must never be replayed. No credentials means
  -- no requests. Recheck station preferences before the next attempt.
  perform pg_temp.fixture(1);
  insert into alert_deliveries(recipient,channel,http_status,checked_at)
    values('legacy@example.invalid','email',429,now());
  update watcher_config set value='' where key='brevo_api_key';
  assert bwtf_send_alerts()=0;
  assert not exists(select from pg_temp.requests);
  update watcher_config set value='synthetic' where key='brevo_api_key';
  perform bwtf_check_deliveries();
  assert bwtf_send_alerts()=1;
  perform pg_temp.respond(429,'{"x-sib-ratelimit-reset":"14"}');
  assert bwtf_send_alerts()=0;
  perform pg_temp.advance(13);
  assert bwtf_send_alerts()=0;
  update subscribers set station_ids=array['4609'];
  perform pg_temp.advance(1);
  assert bwtf_send_alerts()=0;
  assert (select intended=1 and skipped=1 from alert_delivery_health);
  assert (select count(*)=1 from pg_temp.requests);
  assert (select attempt_count=0 from alert_deliveries where send_state is null);
  perform pg_temp.fixture(6);
  assert bwtf_send_alerts()=5;
  perform pg_temp.respond(429,'{"retry-after":"30"}');
  assert bwtf_send_alerts()=0;
  perform pg_temp.advance(29);
  assert bwtf_send_alerts()=0,'pause must cover new mail too';
  update subscribers set active=false;
  perform pg_temp.advance(1);
  assert bwtf_send_alerts()=0;
  assert bwtf_send_alerts()=0;
  assert (select skipped=6 from alert_delivery_health);
  perform pg_temp.fixture(1);
  assert bwtf_send_alerts()=1;
  perform pg_temp.respond(429);
  assert bwtf_send_alerts()=0;
  update watcher_state_shadow set status='ok';
  perform pg_temp.advance(5);
  assert bwtf_send_alerts()=0;
  assert (select skipped=1 from alert_delivery_health);
  perform pg_temp.fixture(1);
  update watcher_config set value='off' where key='mode';
  assert bwtf_send_alerts()=0;
  update watcher_config set value='live' where key='mode';
  perform bwtf_check_deliveries();
  assert (select active from cron.job where jobname='bwtf-send-alerts');
  perform pg_temp.advance(901);
  assert bwtf_send_alerts()=0;
  assert (select send_state='expired' from alert_deliveries);
  assert not exists(select from pg_temp.requests);
end $test$;
select 'queue assertions passed' as result;
rollback;
`.replaceAll('net.http_post(', 'pg_temp.fake_post(')
  .replaceAll('net._http_response','pg_temp.replies')
  .replaceAll('https://api.brevo.com/v3/smtp/email','mock://disabled');
assert(!/\bnet\.|https:\/\/api\.brevo|^commit;/mi.test(sql));
// Use only session-local copies of the schema on hosted staging. No table
// data is copied. No scheduler, real credentials, pg_net or public DDL.
function isolated(script) {
  const tables = ['watcher_config','subscribers','alert_deliveries','alert_log','alert_pending',
    'alert_status_day','watcher_state_shadow','simulated_cso'];
  const copies = tables.map(t => `create temporary table ${t} (like public.${t}
    including defaults including identity including indexes);`).join('\n');
  const freq = '20261118051745_alerts_frequency.sql';
  const prefix = `
    create temporary table job(jobid bigserial,jobname text,active boolean default true);
    create function pg_temp.schedule(text,text,text) returns bigint language sql as $$
      insert into pg_temp.job(jobname) values($1) returning jobid $$;
    create function pg_temp.alter_job(bigint,active boolean) returns void language sql as $$
      update pg_temp.job set active=$2 where jobid=$1 $$;
    create function pg_temp.bwtf_log_error(text,text,integer) returns void language plpgsql as $$
      begin return; end $$;
    insert into pg_temp.watcher_config(key,value) values('mode','off');
    ${slice('004_pg_live_dispatch.sql','create or replace function public.bwtf_sms_gateway','-- ── live dispatch')}
    ${slice('009_simulation_provenance.sql','create or replace function public.bwtf_log_downgrades','create or replace function public.bwtf_process_payload')}
    ${slice('015_alert_deliveries.sql','create or replace function public.bwtf_link_deliveries','-- ── read Brevo')}
    ${slice(freq,'create or replace function public.bwtf_queue_alerts','create or replace function public.bwtf_process_payload')}
    ${slice(freq,'create or replace function public.bwtf_still_in_effect','create or replace function public.bwtf_dispatch_live')}
    ${read('20261121171413_sfpuc_posted_precedence.sql')}
    ${read('20261125075243_aquatic_dogpatch_cso.sql')}
  `;
  const body = (prefix+script.slice(script.indexOf('do $$ begin')))
    .replaceAll('public.', 'pg_temp.').replaceAll('cron.', 'pg_temp.')
    .replace(/(?<![.\w])bwtf_(\w+)\(/g, 'pg_temp.bwtf_$1(')
    .replace(/set search_path = public(, pg_temp)?/gi,'set search_path = pg_temp, pg_catalog')
    .replaceAll('61720415','-80426113')
    .replaceAll('create table pg_temp.', 'create temporary table pg_temp.')
    .replaceAll('create view pg_temp.', 'create temporary view pg_temp.')
    .replaceAll('security definer','security invoker');
  assert(!/\b(public|net|cron)\.|^commit;|^begin;|https:\/\/api\.brevo|\bextension\b/im.test(body));
  assert(body.trim().endsWith('rollback;'));
  assert(!/^\s*create (?:or replace )?function (?!pg_temp\.)|^\s*create (?:table|view|schema) |^\s*commit\s*;|security definer/im.test(body));
  return `begin;
    set local search_path = pg_temp, pg_catalog;
    set local lock_timeout='2s';
    set local plpgsql.check_asserts=on;
    ${copies}
    ${body}`;
}
if(hosted) {
  process.stdout.write(isolated(sql));
} else {
  const {PGlite}=await import(process.env.PGLITE_MODULE || '@electric-sql/pglite');
  const db=new PGlite();
  try {
    await db.exec(`
      create role anon; create role authenticated; create role service_role bypassrls;
      create schema cron;
      create table cron.job(jobid bigserial,jobname text,active boolean default true);
      create function cron.schedule(text,text,text) returns bigint language sql as $$
        insert into cron.job(jobname) values($1) returning jobid $$;
      create function cron.alter_job(bigint,active boolean) returns void language sql as $$
        update cron.job set active=$2 where jobid=$1 $$;
      ${read('001_phase1_subscribers_state_log.sql')}
      ${slice('002_phase2_shadow_watcher.sql','create table public.watcher_config','-- ── the testable core')}
      alter table subscribers add unsubscribe_token uuid default gen_random_uuid();
      alter table watcher_state_shadow add sim_active boolean default false, add sim_kind text;
      alter table simulated_cso add kind text default 'cso', add recipients text[];
      ${slice('004_pg_live_dispatch.sql','create or replace function public.bwtf_sms_gateway','-- ── live dispatch')}
      ${slice('009_simulation_provenance.sql','create or replace function public.bwtf_log_downgrades','create or replace function public.bwtf_process_payload')}
      ${slice('013_forecast_cadence_and_error_log.sql','create table if not exists public.watcher_errors','-- ── forecast refresh')}
      ${slice('015_alert_deliveries.sql','create table if not exists public.alert_deliveries','create or replace function public.bwtf_dispatch_live')}
      ${slice('015_alert_deliveries.sql','create or replace function public.bwtf_link_deliveries','-- ── read Brevo')}
      ${read('021_live_status_to_today.sql')}
      ${read('20261118051745_alerts_frequency.sql')}
      ${read('20261121171413_sfpuc_posted_precedence.sql')}
      ${read('20261125075243_aquatic_dogpatch_cso.sql')}
      update watcher_config set value='off' where key='mode';`);
    await db.exec(sql);
    await db.exec(isolated(sql));
    console.log('Queue assertions passed, including 500 recipients. No outbound requests.');
  } catch(e) {
    console.error(e.message,e.where,e.detail,e.position,e.internalQuery);
    process.exitCode=1;
  } finally {await db.close();}
}
