-- Automatic alerts only. One durable row per message, one attempt per pg_net
-- request. A NULL send_state is legacy/manual and can never enter this queue.
begin;
select pg_advisory_xact_lock(61720415);
do $$ begin
  if to_regprocedure('public.bwtf_render_grouped_alert(jsonb,boolean,text,text,text,jsonb,boolean)') is null
     or exists(select from public.simulated_cso)
     or exists(select from cron.job where jobname='bwtf-send-alerts') then
    raise exception 'Require grouped renderer, no simulations and no existing send worker';
  end if;
end $$;

alter table public.alert_deliveries
  add column send_state text check (send_state in
    ('queued','sending','retrying','accepted','failed','unknown','expired','cancelled')),
  add column attempt_count integer not null default 0 check (attempt_count between 0 and 4),
  add column queued_at timestamptz,
  add column next_attempt_at timestamptz,
  add column window_due_at timestamptz,
  add column expires_at timestamptz,
  add column subscriber_id uuid,
  add column subscription_version timestamptz,
  add column station_snapshot jsonb,
  add column unsubscribe_url text;
create unique index alert_delivery_window on public.alert_deliveries(subscriber_id,window_due_at,channel)
  where window_due_at is not null;
create index alert_deliveries_ready on public.alert_deliveries(next_attempt_at,id)
  where send_state in ('queued','retrying');
create index alert_deliveries_sending on public.alert_deliveries(id) where send_state='sending';

create table public.alert_delivery_attempts (
  delivery_id bigint references public.alert_deliveries(id) on delete cascade,
  attempt integer not null,
  request_id bigint not null unique,
  started_at timestamptz not null,
  checked_at timestamptz,
  http_status integer,
  rate_limit text,
  remaining text,
  reset_after text,
  retry_after text,
  primary key(delivery_id,attempt)
);
create table public.alert_send_clock (
  singleton boolean primary key default true check (singleton),
  ready_at timestamptz not null default '-infinity'
);
insert into public.alert_send_clock default values;
alter table public.alert_send_clock enable row level security;
alter table public.alert_delivery_attempts enable row level security;
revoke all on public.alert_send_clock, public.alert_delivery_attempts from public, anon, authenticated;
grant select on public.alert_send_clock, public.alert_delivery_attempts to service_role;

-- Only run a per-second cron while there is work. The watcher, worker and
-- minute watchdog share the watcher transaction lock to prevent lost wakeups.
create function public.bwtf_send_schedule(enabled boolean) returns void
language plpgsql security definer set search_path = '' as $$
declare job bigint;
begin
  select jobid into job from cron.job where jobname='bwtf-send-alerts' and active<>enabled;
  if found then perform cron.alter_job(job,active:=enabled); end if;
end $$;
revoke all on function public.bwtf_send_schedule(boolean) from public, anon, authenticated, service_role;

-- Preserve the grouped renderer, original window's worst status and log link.
-- No exception handler here: enqueue and removing alert_pending must be atomic.
create or replace function public.bwtf_dispatch_live(
  p_transitions jsonb, p_recipients jsonb, p_simulated boolean
) returns jsonb language plpgsql security definer set search_path = public, pg_temp as $$
declare
  renderer_ver text := '20261225025430';
  r jsonb; s subscribers%rowtype; matched jsonb; still jsonb; rendered jsonb;
  snapshot jsonb; site_url text; unsub_url text; stamp text; dest record;
  del_id bigint; sends jsonb; out_all jsonb := '[]';
begin
  perform pg_advisory_xact_lock(61720415);
  if (select value from watcher_config where key='mode') is distinct from 'live'
     or (select count(*) from watcher_config where key in ('brevo_api_key','alert_from_email') and value<>'')<>2
  then return null; end if;
  select rtrim(coalesce(nullif((select value from watcher_config where key='site_url'),''),
    'https://bwtf-sf.vercel.app'),'/') into site_url;
  stamp := to_char(now() at time zone 'America/Los_Angeles','Dy Mon FMDD, FMHH12:MI AM') ||
    case when (now() at time zone 'UTC') - (now() at time zone 'America/Los_Angeles') = interval '7 hours'
         then ' PDT' else ' PST' end;
  for r in select * from jsonb_array_elements(p_recipients) loop
    select * into s from subscribers where active and email=r->>'email' and phone_number=r->>'phone_number'
      and (p_simulated or id=(r->>'subscriber_id')::uuid) for share;
    if not found then continue; end if;
    select jsonb_agg(t) into matched from jsonb_array_elements(p_transitions) t
      where t->>'station_id'=any(s.station_ids);
    if matched is null then continue; end if;
    unsub_url := case when s.email<>'' then site_url || '/unsubscribe?t=' || s.unsubscribe_token end;
    select coalesce(jsonb_agg(jsonb_build_object('station_id',station_id,'station_name',station_name,'to',status)
      order by status<>'cso',station_name),'[]') into still
      from watcher_state_shadow ws where not p_simulated and status in ('posted','cso')
        and station_id=any(s.station_ids)
        and not exists(select from jsonb_array_elements(matched) t where t->>'station_id'=ws.station_id);
    rendered := bwtf_render_grouped_alert(matched,p_simulated,nullif(s.region_zone,''),unsub_url,stamp,still,
      (select count(distinct sid) from unnest(s.station_ids) sid)=20);
    select jsonb_object_agg(station_id,status) into snapshot from watcher_state_shadow
      where station_id in (select t->>'station_id' from jsonb_array_elements(matched || still) t);
    sends := '[]';
    for dest in select * from (values ('email',nullif(s.email,'')),
        ('sms',bwtf_sms_gateway(s.phone_number,s.carrier))) v(kind,address) where address is not null loop
      insert into alert_deliveries(recipient,channel,simulated,subject,text_body,html_body,sms_text,renderer,
        send_state,queued_at,next_attempt_at,window_due_at,expires_at,subscriber_id,subscription_version,station_snapshot,unsubscribe_url)
      values(dest.address,dest.kind,p_simulated,
        case when dest.kind='email' then rendered->>'subject' else ' ' end,
        case when dest.kind='email' then rendered->>'text_body' end,
        case when dest.kind='email' then rendered->>'html_body' end,
        case when dest.kind='sms' then rendered->>'sms_text' end,renderer_ver,
        'queued',now(),now(),(r->>'due_at')::timestamptz,
        coalesce((r->>'due_at')::timestamptz,now())+interval '15 minutes',s.id,s.updated_at,snapshot,case when dest.kind='email' then unsub_url end)
      returning id into del_id;
      sends := sends || jsonb_build_object('channel',dest.kind,'delivery_id',del_id);
    end loop;
    out_all := out_all || jsonb_build_object('email',s.email,'phone_number',s.phone_number,
      'station_names',r->'station_names','sends',sends);
  end loop;
  if jsonb_array_length(out_all)>0 then perform bwtf_send_schedule(true); end if;
  return out_all;
end $$;
revoke all on function public.bwtf_dispatch_live(jsonb,jsonb,boolean) from public, anon, authenticated;
grant execute on function public.bwtf_dispatch_live(jsonb,jsonb,boolean) to service_role;

-- Carry the fixed window deadline through to the outbox, including after feed outages.
create or replace function public.bwtf_flush_alerts(p_before timestamptz)
returns integer language plpgsql security definer set search_path = public, pg_temp as $$
declare q record; s subscribers%rowtype; matched jsonb; recipients jsonb; sent jsonb; n int := 0;
begin
  -- Same lock as the detector: serializes overlapping ticks and manual retries.
  perform pg_advisory_xact_lock(61720415);
  if (select value from watcher_config where key='mode') is distinct from 'live' then return 0; end if;
  for q in select * from alert_pending where due_at <= p_before for update loop
    select * into s from subscribers where id=q.subscriber_id and active for share;
    if not found then delete from alert_pending where subscriber_id=q.subscriber_id; continue; end if;
    select coalesce(jsonb_agg(t),'[]') into matched from jsonb_array_elements(q.transitions) t
      where t->>'station_id'=any(s.station_ids);
    if jsonb_array_length(matched)=0 then delete from alert_pending where subscriber_id=q.subscriber_id; continue; end if;
    recipients := jsonb_build_array(jsonb_build_object('subscriber_id',s.id,'due_at',q.due_at,
      'email',s.email,'phone_number',s.phone_number,
      'carrier',s.carrier,'station_ids',to_jsonb(s.station_ids),
      'station_names',(select jsonb_agg(t->>'station_name') from jsonb_array_elements(matched) t)));
    sent := bwtf_dispatch_live(matched, recipients, false);
    if sent is null then continue; end if; -- missing credentials: keep the batch for retry
    insert into alert_log(source,event_type,channel,recipient_count,results)
      values('pg_live_batch','batch_delivery','mixed',1,jsonb_build_object('recipients',sent,'due_at',q.due_at));
    delete from alert_pending where subscriber_id=q.subscriber_id;
    n := n+1;
  end loop;
  return n;
end $$;
-- Brevo usually returns seconds. HTTP Retry-After may also be an HTTP date.
create function public.bwtf_retry_delay(header text, observed timestamptz)
returns interval language plpgsql stable set search_path = '' as $$
begin
  if header ~ '^[0-9]+$' then return make_interval(secs => header::double precision); end if;
  if header ~ ' GMT$' then return greatest(header::timestamptz-observed,interval '0'); end if;
  return interval '0';
exception when others then return interval '0';
end $$;
revoke all on function public.bwtf_retry_delay(text,timestamptz) from public, anon, authenticated, service_role;

create function public.bwtf_collect_attempts() returns void
language plpgsql security definer set search_path = public, pg_temp as $$
declare
  d record; observed timestamptz := clock_timestamp(); outcome text; detail text;
  mid text; retry_at timestamptz; pause interval; hints jsonb;
begin
  for d in
    select a.id,a.attempt_count,a.sent_at,r.status_code,r.content,r.headers,r.error_msg,r.timed_out
      from alert_deliveries a left join net._http_response r on r.id=a.request_id
     where a.send_state='sending' and (r.id is not null or a.sent_at<=observed-interval '2 minutes')
     for update of a
  loop
    mid := null; retry_at := null; detail := null;
    -- pg_net can preserve HTTP/1 header casing. HTTP field names are
    -- case-insensitive. Only collect the four rate-limit fields.
    select jsonb_object_agg(lower(key),value) into hints
      from jsonb_each_text(d.headers) where lower(key) in
        ('retry-after','x-sib-ratelimit-limit','x-sib-ratelimit-remaining','x-sib-ratelimit-reset');
    if d.timed_out or d.error_msg is not null or d.status_code is null or d.status_code>=500 then
      outcome := 'unknown'; detail := 'Unconfirmed outcome. Check Brevo before resending.';
    elsif d.status_code between 200 and 299 then
      outcome := 'accepted';
      begin mid := d.content::jsonb->>'messageId'; exception when invalid_text_representation then null; end;
    elsif d.status_code=429 then
      pause := greatest(bwtf_retry_delay(hints->>'retry-after',observed),
                        bwtf_retry_delay(hints->>'x-sib-ratelimit-reset',observed),
                        interval '1 second');
      update alert_send_clock set ready_at=greatest(ready_at,observed+pause);
      if d.attempt_count<4 then
        outcome := 'retrying'; detail := 'Brevo rate limit (HTTP 429)';
        retry_at := observed + greatest(pause,make_interval(secs => (array[5,15,60])[d.attempt_count]));
      else
        outcome := 'failed'; detail := 'Brevo rate limit after four attempts (HTTP 429)';
      end if;
    else
      outcome := 'failed'; detail := format('Brevo rejected request (HTTP %s)',d.status_code);
    end if;
    update alert_delivery_attempts set checked_at=observed,http_status=d.status_code,
      rate_limit=left(hints->>'x-sib-ratelimit-limit',64),
      remaining=left(hints->>'x-sib-ratelimit-remaining',64),
      reset_after=left(hints->>'x-sib-ratelimit-reset',64),
      retry_after=left(hints->>'retry-after',64)
      where delivery_id=d.id and attempt=d.attempt_count;
    update alert_deliveries set checked_at=observed,http_status=d.status_code,
      message_id=mid,error=detail,send_state=outcome,next_attempt_at=retry_at where id=d.id;
    if outcome in ('unknown','failed','retrying') then
      perform bwtf_log_error(case when outcome='retrying' then 'delivery_retry' else 'delivery' end,
        format('Delivery %s, attempt %s. %s',d.id,d.attempt_count,detail),d.status_code);
    end if;
  end loop;
end $$;
revoke all on function public.bwtf_collect_attempts() from public, anon, authenticated, service_role;

-- A cron invocation is one transaction. Do not loop over time or sleep here:
-- pg_net starts its requests only after commit. Wait for the preceding group
-- to be accounted for before releasing more work, even after a worker restart.
create function public.bwtf_send_alerts() returns integer
language plpgsql security definer set search_path = public, pg_temp as $$
declare
  d alert_deliveries%rowtype; s subscribers%rowtype; posted bigint; n integer := 0;
  stamp timestamptz; api_key text; sender text; sender_name text; payload jsonb;
begin
  if not pg_try_advisory_xact_lock(61720415) then return 0; end if;
  perform bwtf_collect_attempts();
  stamp := clock_timestamp();
  update alert_deliveries set send_state='expired',error='Alert window expired',
    next_attempt_at=null,checked_at=stamp
    where send_state in ('queued','retrying') and expires_at<=stamp;
  if exists(select from alert_deliveries where send_state='sending') then return 0; end if;
  select value into api_key from watcher_config where key='brevo_api_key';
  select value into sender from watcher_config where key='alert_from_email';
  select value into sender_name from watcher_config where key='alert_from_name';
  if (select value from watcher_config where key='mode') is distinct from 'live'
     or coalesce(api_key,'')='' or coalesce(sender,'')=''
     or not exists(select from alert_deliveries where send_state in ('queued','retrying')) then
    perform bwtf_send_schedule(false);
    return 0;
  end if;
  if (select ready_at from alert_send_clock)>stamp then return 0; end if;
  for d in select * from alert_deliveries where send_state in ('queued','retrying')
    and next_attempt_at<=stamp order by next_attempt_at,id limit 5 for update
  loop
    select * into s from subscribers where id=d.subscriber_id and active for share;
    if not found or s.updated_at is distinct from d.subscription_version
       or d.recipient is distinct from (case when d.channel='email' then s.email
                                       else bwtf_sms_gateway(s.phone_number,s.carrier) end)
       or (not d.simulated and (d.station_snapshot is null or exists(
          select from jsonb_each_text(d.station_snapshot) x
          left join watcher_state_shadow ws on ws.station_id=x.key
          where ws.status is distinct from x.value or not (x.key=any(s.station_ids)))))
       or (d.simulated and not exists(select from simulated_cso sc
          where sc.station_id=any(s.station_ids) and (sc.recipients is null
          or lower(s.email)=any(sc.recipients) or nullif(s.phone_number,'')=any(sc.recipients)))) then
      update alert_deliveries set send_state='cancelled',error='Subscription or beach conditions changed',
        next_attempt_at=null,checked_at=stamp where id=d.id;
      continue;
    end if;
    payload := jsonb_build_object(
      'sender',jsonb_build_object('name',coalesce(sender_name,'SF BWTF Alerts'),'email',sender),
      'to',jsonb_build_array(jsonb_build_object('email',d.recipient)),
      'subject',d.subject,'textContent',coalesce(d.text_body,d.sms_text),
      'tags',jsonb_build_array('bwtf-alert','bwtf-delivery-' || d.id));
    if d.channel='email' then
      payload := payload || jsonb_build_object('htmlContent',d.html_body);
      if d.unsubscribe_url is not null then
        payload := payload || jsonb_build_object('headers',jsonb_build_object(
          'List-Unsubscribe','<' || d.unsubscribe_url || '>',
          'List-Unsubscribe-Post','List-Unsubscribe=One-Click'));
      end if;
    end if;
    select net.http_post('https://api.brevo.com/v3/smtp/email',
      body:=payload,headers:=jsonb_build_object('api-key',api_key,'accept','application/json',
      'content-type','application/json'),timeout_milliseconds:=15000) into posted;
    insert into alert_delivery_attempts(delivery_id,attempt,request_id,started_at)
      values(d.id,d.attempt_count+1,posted,stamp);
    update alert_deliveries set send_state='sending',attempt_count=attempt_count+1,
      request_id=posted,sent_at=stamp,next_attempt_at=null,checked_at=null,http_status=null,error=null
      where id=d.id;
    n := n+1;
  end loop;
  if n>0 then update alert_send_clock set ready_at=clock_timestamp()+interval '1 second'; end if;
  return n;
end $$;
revoke all on function public.bwtf_send_alerts() from public, anon, authenticated, service_role;

create or replace function public.bwtf_check_deliveries()
returns void
language plpgsql security definer set search_path = public, pg_temp as $$
declare
  d    record;
  body jsonb;
  msg  text;
begin
  if not pg_try_advisory_xact_lock(61720415) then return; end if;
  if exists(select from alert_deliveries where send_state in ('queued','retrying','sending')) then
    perform bwtf_send_schedule(true);
  end if;
  -- Retain migration 015 for pre-cutover requests. Never replay legacy rows.
  for d in
    select ad.id, ad.recipient, ad.channel, ad.request_id, ad.sent_at,
           r.status_code, r.content, r.error_msg, r.timed_out
      from alert_deliveries ad
      left join net._http_response r on r.id = ad.request_id
     where ad.checked_at is null and ad.send_state is null
     order by ad.id
     limit 200
  loop
    if d.status_code is not null or d.error_msg is not null or coalesce(d.timed_out, false) then
      body := null;
      begin
        body := d.content::jsonb;
      exception when others then
        body := null;
      end;
      if d.status_code between 200 and 299 then
        update alert_deliveries
           set checked_at = now(), http_status = d.status_code,
               message_id = body->>'messageId', error = null
         where id = d.id;
      else
        msg := case when coalesce(d.timed_out, false) then 'timed out'
                    else coalesce(d.error_msg, body->>'message', body->>'code', left(d.content, 300), 'no detail') end;
        update alert_deliveries
           set checked_at = now(), http_status = d.status_code, error = msg
         where id = d.id;
        perform bwtf_log_error('delivery',
                               format('%s to %s: %s', d.channel, d.recipient, msg), d.status_code);
      end if;
    elsif d.request_id is null and d.sent_at < now() - interval '10 minutes' then
      update alert_deliveries
         set checked_at = now(), error = 'request id not recorded at dispatch'
       where id = d.id;
    elsif d.sent_at < now() - interval '6 hours' then   -- pg_net.ttl: the reply is gone
      update alert_deliveries
         set checked_at = now(), error = 'no reply recorded before pg_net purged it'
       where id = d.id;
    end if;
  end loop;
exception when others then
  perform bwtf_log_error('deliveries', sqlerrm, null);
end $$;
revoke all on function public.bwtf_check_deliveries() from public, anon, authenticated;
grant execute on function public.bwtf_check_deliveries() to service_role;

do $$
declare job bigint;
begin
  job := cron.schedule('bwtf-send-alerts','1 second','select public.bwtf_send_alerts()');
  perform cron.alter_job(job,active:=false);
end $$;

-- Group by watcher transaction, not alert_log_id (one log per subscriber).
-- Aggregate inside Postgres so the REST row limit cannot truncate the batch.
create view public.alert_delivery_health with (security_invoker=true) as
with latest as (
  select max(queued_at) as batch_at from public.alert_deliveries
  where not simulated and source='pg' and channel='email'
)
select batch_at,count(d.id) as intended,
  count(*) filter(where send_state='queued') as queued,
  count(*) filter(where send_state='sending') as sending,
  count(*) filter(where send_state='retrying') as retrying,
  count(*) filter(where send_state='accepted' and delivery_state is null) as accepted,
  count(*) filter(where delivery_state='delivered') as delivered,
  count(*) filter(where delivery_state in ('deferred','soft_bounce')) as deferred,
  count(*) filter(where send_state='failed' or delivery_state in ('hard_bounce','blocked','spam','invalid','error')) as failed,
  count(*) filter(where send_state='unknown' and delivery_state is null) as uncertain,
  count(*) filter(where send_state in ('expired','cancelled')) as skipped,
  count(*) filter(where attempt_count>1) as retried,
  (select count(*) from public.alert_deliveries where not simulated and channel='email'
    and send_state in ('queued','sending','retrying')) as outstanding,
  (select min(queued_at) from public.alert_deliveries where not simulated and channel='email'
    and send_state in ('queued','sending','retrying')) as oldest,
  (select count(*) from public.alert_delivery_attempts a join public.alert_deliveries e on e.id=a.delivery_id
    where not e.simulated and e.channel='email' and a.http_status=429 and a.checked_at>=now()-interval '24 hours') as throttled_24h,
  (select count(*) from public.alert_deliveries where not simulated and channel='email'
    and queued_at>=now()-interval '24 hours' and send_state in ('failed','unknown','expired')
    and delivery_state is null) as review_24h
from latest left join public.alert_deliveries d on d.queued_at=batch_at
  and not d.simulated and d.channel='email' and d.source='pg'
group by batch_at;
revoke all on public.alert_delivery_health from public, anon, authenticated;
grant select on public.alert_delivery_health to service_role;
commit;
