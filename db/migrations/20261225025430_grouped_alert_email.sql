-- BWTF-16. Pure rendering for the live dispatcher and the existing five-argument RPC.
-- The caller filters both lists. Never query subscriptions from a renderer.
-- Apply after alerts_frequency with the watcher lock held. Abort on an older schema.
begin;
select pg_advisory_xact_lock(61720415);
do $$ begin
  if to_regclass('public.alert_pending') is null or
     to_regprocedure('public.bwtf_still_in_effect(jsonb,jsonb,text)') is null then
    raise exception 'Apply the alert frequency migration before BWTF-16';
  end if;
  if exists (select 1 from public.simulated_cso) then
    raise exception 'Clear active simulations before updating the alert renderer';
  end if;
end $$;

create or replace function public.bwtf_email_escape(v text) returns text
language sql immutable strict security invoker set search_path = '' as $$
  select replace(replace(replace(replace(replace(v,'&','&amp;'),'<','&lt;'),'>','&gt;'),'"','&quot;'),chr(39),'&#x27;')
$$;

create or replace function public.bwtf_render_grouped_alert(
  p_transitions jsonb, p_simulated boolean, p_zone text, p_unsubscribe_url text,
  p_when text, p_still jsonb, p_all_zones boolean
) returns jsonb language plpgsql immutable security invoker set search_path = public as $$
declare
  prefix text := case when p_simulated then 'TEST ' else '' end;
  unsub text := coalesce(trim(p_unsubscribe_url),'');
  manage text := replace(unsub,'/unsubscribe?t=','/manage?t=');
  site text := coalesce(nullif(split_part(unsub,'/unsubscribe?t=',1),''),'https://bwtf-sf.vercel.app');
  safe_site text := bwtf_email_escape(site);
  stamp text := coalesce(trim(p_when),'');
  zones text := case when p_all_zones then 'All Zones' else coalesce(trim(p_zone),'') end;
  n int := jsonb_array_length(p_transitions);
  ongoing int := jsonb_array_length(p_still);
  headline text := n || ' New Alert' || case when n=1 then '' else 's' end;
  subject text; sms text; brief text; heading text; preview text; html text; plain text;
  counts text[] := '{}'; lines text := ''; groups_html text := ''; still_html text := '';
  active boolean; kind text; label text; color text; border text; badge text;
  items jsonb; t jsonb; total int; i int; sid text; nm text; href text; zone_key text;
  rows_html text; links text[]; classes text; cell_size text; line text; inset text;
begin
  -- Stable order within each status. Only the first five new spots enter the subject.
  select prefix || 'Beach Alert: ' || coalesce(string_agg(
    case when name like 'Ocean Beach at %' then regexp_replace(substr(name,16),' (Street|Way|Boulevard)$','')
         else regexp_replace(name,'^Baker Beach at ','') end, ', ' order by pos),'')
    || case when n>5 then ' + ' || (n-5) || ' more' else '' end into subject
  from (
    select regexp_replace(t0->>'station_name', E'[\\r\\n]+',' ','g') as name,
           row_number() over(order by t0->>'to'<>'cso',ord) as pos
    from jsonb_array_elements(p_transitions) with ordinality as x(t0,ord)
  ) names where pos<=5;

  -- Keep SMS wording, order, truncation and all-zone behaviour independent of the email.
  select left(prefix || 'Beach alert: ' || coalesce(string_agg(
    item->>'station_name' || ' — ' || case when item->>'to'='cso' then 'sewage discharge' else 'posted' end,
    '; ' order by ord),'') || '. Live status: ' || site || '/today',320) into sms
  from jsonb_array_elements(p_transitions) with ordinality as x(item,ord);
  if ongoing>0 then
    heading := 'Still in effect' || case when not p_all_zones and coalesce(p_zone,'')<>'' then ' — ' || p_zone else '' end;
    select string_agg(item->>'station_name' || case when item->>'to'='cso' then ' (discharge)' else ' (posted)' end,
                      '; ' order by ord) into brief
      from jsonb_array_elements(p_still) with ordinality as x(item,ord);
    sms := left(replace(sms,'. Live status:','. ' || heading || ': ' || brief || '. Live status:'),320);
  end if;

  foreach active in array array[false,true] loop
    if active then
      lines := lines || E'\n\nLive Status: ' || site || '/today';
      if ongoing>0 then
        lines := lines || E'\n\nAlerts Still in Effect';
        still_html := $mail$<div style="font:bold 17px/24px Arial;margin-bottom:6px">Alerts Still in Effect</div>$mail$;
      end if;
    end if;
    foreach kind in array array['cso','posted'] loop
      select jsonb_agg(item order by ord) into items
      from jsonb_array_elements(case when active then p_still else p_transitions end)
        with ordinality as x(item,ord) where item->>'to'=kind;
      continue when items is null;
      total := jsonb_array_length(items);
      label := case when kind='cso' then 'Sewage Discharge' else 'Posted' end;
      color := case when kind='cso' then '#c3092c' else '#b85800' end;
      border := case when kind='cso' then '#d21132' else '#ff8100' end;
      badge := format($mail$<span style="display:inline-block;vertical-align:middle;background:%1$s;background-image:linear-gradient(%1$s,%1$s);border-radius:6px;overflow:hidden;isolation:isolate;padding:4px 8px;color:#ffffff;font:bold 12px/16px Arial,sans-serif"><span style="display:block;background:#000000;mix-blend-mode:screen"><span style="display:block;background:#000000;mix-blend-mode:difference;color:#ffffff">%2$s</span></span></span>$mail$,
          color, label);
      rows_html := '';
      links := '{}';
      for i in 0..total-1 loop
        t := items->i;
        sid := coalesce(t->>'station_id','');
        nm := coalesce(t->>'station_name','');
        -- SFPUC station IDs, checked against shared.zones for all 20 sites.
        zone_key := case
          when sid in ('4601','4602','4603','4604','4605','4606') then 'ocean'
          when sid in ('4607','4608','4609','4610') then 'baker_china'
          when sid in ('4611','4612','4613','4614') then 'north'
          when sid in ('4615','4616','4617','4618','4619','4620') then 'east' end;
        href := site || '/today' || coalesce('?zone=' || zone_key,'');
        lines := lines || E'\n- ' || nm || ': ' || label || ' ' || href;
        if active then
          links := array_append(links, format($mail$<a href="%1$s" style="text-decoration:none;color:#203447">%2$s</a>$mail$,
          bwtf_email_escape(href), bwtf_email_escape(nm)));
        else
          if i%2=0 then rows_html := rows_html || '<tr>'; end if;
          classes := case when i%2=1 then ' right' else '' end || case when i>0 then ' later' else '' end;
          cell_size := case when i%2=0 and i=total-1 then 'colspan="2"' else 'width="50%"' end;
          line := case when i>=2 then 'border-top:1px solid #dbe3eb;' else '' end;
          inset := case when i%2=1 then 'padding-left:12px;border-left:1px solid #dbe3eb;' else 'padding-left:4px;' end;
          rows_html := rows_html || format($mail$<td class="cell%1$s" %2$s style="%3$spadding:9px 0"><a href="%4$s" style="display:block;font-size:0;line-height:0;text-decoration:none;color:#203447;%5$s"><img src="%6$s/static/emailmaps/%7$s.jpg" width="68" height="52" alt="" style="vertical-align:middle;border-radius:6px"><span style="display:inline-block;vertical-align:middle;padding-left:10px;width:63%%;width:calc(100%% - 85px);font:bold 15px/19px Arial,sans-serif">%8$s</span></a></td>$mail$,
          classes, cell_size, line, bwtf_email_escape(href), inset, safe_site, bwtf_email_escape(sid), bwtf_email_escape(nm));
          if i%2=1 or i=total-1 then rows_html := rows_html || '</tr>'; end if;
        end if;
      end loop;
      if active then
        still_html := still_html || format($mail$<div style="padding:10px 0;border-top:1px solid #dbe3eb;font:14px/22px Arial">%1$s &nbsp;%2$s</div>$mail$,
          badge, array_to_string(links,', '));
      else
        counts := array_append(counts,total || case when kind='cso' then ' sewage discharge' else ' posting' end
                                        || case when total=1 then '' else 's' end);
        groups_html := groups_html || format($mail$<div style="border-radius:10px;padding:2px;margin:8px 0;background:%1$s;background-image:linear-gradient(%1$s,%1$s)">
<div style="border-radius:8px;background:#fff;padding:8px">%2$s
<table width="100%%" role="presentation" cellspacing="0" cellpadding="0">%3$s</table></div></div>$mail$,
          border, badge, rows_html);
      end if;
    end loop;
  end loop;
  preview := lower(headline) || ' · ' || array_to_string(counts,' and ') || '.'
             || case when ongoing>0 then ' ' || ongoing || ' still in effect.' else '' end;
  html := format($mail$<!doctype html><html lang="en"><head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<style>@media only screen and (max-width:599px){.desktop{display:none!important}.mobile{display:block!important}.cell{display:block!important;width:auto!important}.right a{border-left:0!important;padding-left:4px!important}.later{border-top:1px solid #dbe3eb!important}.sheet{padding:14px 10px!important}.wrap{padding:12px 8px!important}}</style></head><body style="margin:0">
<div style="background:#e6eff5;color:#203447;font-family:Arial,sans-serif;margin:0">
<div style="display:none;max-height:0;overflow:hidden;opacity:0">%1$s %2$s</div>
<div class="wrap" style="max-width:640px;margin:auto;padding:18px 12px">
<table role="presentation" cellpadding="0" cellspacing="0" width="100%%">
<tr>
<td width="50" style="padding:0 0 14px">
<a href="%3$s/" style="text-decoration:none;color:#203447;">
<img src="%3$s/static/brand/bwtf_144x144.png" alt="BWTF" width="39" height="39" style="border:0;display:block"></a></td>
<td style="padding-bottom:14px;font:bold 16px/21px Arial">%4$sSF Beach Water Quality Alert<br>
<span style="font:bold 11px/16px Arial;color:#48637b">Surfrider SF · Blue Water Task Force</span></td></tr></table>
<div class="sheet" style="background:#fff;border-radius:15px;padding:18px">
<div style="font:bold 12px/18px Arial;color:#48637b">%5$sSource: SFPUC</div>
<table width="100%%" role="presentation" cellspacing="0" cellpadding="0">
<tr>
<td>
<div style="margin:8px 0 10px;font:bold 22px/29px Arial">%6$s%7$s</div></td>
<td class="desktop" width="128" align="right">
<a href="%3$s/today" style="text-decoration:none;color:#203447;display:block;text-align:center;background-color:#006fab;color:#ffffff;border-radius:25px;margin:4px 0 10px;padding:10px 14px;font:bold 16px/20px Arial">Live Status</a></td></tr></table>$mail$,
          preview, repeat('&zwnj;&nbsp;',80), safe_site, prefix, case when stamp<>'' then bwtf_email_escape(stamp) || ' &nbsp;·&nbsp; ' else '' end, headline, case when ongoing>0 then format($mail$ <span style="font:14px Arial;color:#48637b;white-space:nowrap;border-left:1px solid #b6cad8;padding-left:9px">%1$s Still in Effect</span>$mail$,
          ongoing) else '' end)
          || groups_html || format($mail$<a class="mobile" href="%1$s/today" style="text-decoration:none;color:#203447;display:none;text-align:center;background-color:#006fab;color:#ffffff;border-radius:25px;margin:14px 0 20px;padding:13px;font:bold 16px/20px Arial">Live Status</a>$mail$,
          safe_site) || still_html || format($mail$<div style="margin-top:16px;padding:14px;border-radius:10px;background:#edf3f7;font:14px/20px Arial;color:#31495f">
<strong style="font-size:15px">What the Alerts Mean</strong>
<div style="margin:8px 0"><b>Sewage Discharge</b> — Sewage mixed with stormwater was released.</div>
<div><b>Posted</b> — SFPUC issued a warning because of high bacteria levels or as a precaution.</div>
<div style="border-top:1px solid #cbd9e2;padding-top:9px;font:13px/19px Arial;margin-top:10px;color:#43586c">Bacteria levels may rise during and after rainfall, even without a discharge.</div></div></div>
<div style="padding:14px 6px;color:#43586c;font:13px/19px Arial">Surfrider SF shares water quality updates from SFPUC. Follow official notices and posted signs.
<div style="margin:9px 0">%1$s%2$s</div></div></div></div></body></html>$mail$,
          case when zones<>'' then '<b>Your Alert Zones</b> · ' || bwtf_email_escape(zones) || ' &nbsp; ' else '' end, case when unsub<>'' then format($mail$<span style="white-space:nowrap"><a href="%1$s" style="color:#026298;font-weight:bold">Change Your Zones</a> &nbsp; <a href="%2$s" style="color:#026298;font-weight:bold">Unsubscribe</a></span>$mail$,
          bwtf_email_escape(manage), bwtf_email_escape(unsub)) else $mail$Reply to this email with &quot;unsubscribe&quot; to stop them.$mail$ end);
  plain := subject || case when stamp<>'' then E'\n' || stamp else '' end || E'\n\n' || preview || lines
           || E'\n\n' || $mail$What the Alerts Mean
Sewage Discharge — Sewage mixed with stormwater was released.
Posted — SFPUC issued a warning because of high bacteria levels or as a precaution.
Bacteria levels may rise during and after rainfall, even without a discharge.

Surfrider SF shares water quality updates from SFPUC. Follow official notices and posted signs.$mail$ || E'\n'
           || case when zones<>'' then 'Your Alert Zones · ' || zones || E'\n' else '' end
           || case when unsub<>'' then 'Change Your Zones: ' || manage || E'\nUnsubscribe: ' || unsub
                   else 'Reply to this email with "unsubscribe" to stop alerts.' end;
  return jsonb_build_object('subject',subject,'html_body',html,'text_body',plain,'sms_text',sms);
end $$;

create or replace function public.bwtf_render_alert(
  p_transitions jsonb, p_simulated boolean, p_zone text, p_unsubscribe_url text, p_when text
) returns jsonb language sql stable security invoker set search_path = public as $$
  select public.bwtf_render_grouped_alert($1,$2,$3,$4,$5,'[]'::jsonb,false)
$$;

revoke all on function public.bwtf_email_escape(text) from public, anon, authenticated;
grant execute on function public.bwtf_email_escape(text) to service_role;
revoke all on function public.bwtf_render_grouped_alert(jsonb,boolean,text,text,text,jsonb,boolean) from public, anon, authenticated;
grant execute on function public.bwtf_render_grouped_alert(jsonb,boolean,text,text,text,jsonb,boolean) to service_role;
revoke all on function public.bwtf_render_alert(jsonb,boolean,text,text,text) from public, anon, authenticated;
grant execute on function public.bwtf_render_alert(jsonb,boolean,text,text,text) to service_role;

-- Restated from alerts_frequency. Only rendering and its version change.
create or replace function public.bwtf_dispatch_live(
  p_transitions jsonb, p_recipients jsonb, p_simulated boolean
) returns jsonb
language plpgsql security definer set search_path = public as $$
declare
  api_key    text;
  from_email text;
  from_name  text;
  r          jsonb;
  matched    jsonb;
  zone       text;
  rendered   jsonb;
  still      jsonb;
  gateway    text;
  req_id     bigint;
  sends      jsonb;
  out_all    jsonb := '[]'::jsonb;
  -- 015: the delivery row for the message about to be sent
  del_id       bigint;
  renderer_ver text := '20261225025430';   -- bwtf_render_alert's migration; bump when the renderer changes
  -- /015
  -- 017: this recipient's unsubscribe link
  site_url   text;
  tok        uuid;
  unsub_url  text;
  -- /017
  -- 020: the moment of this alert, Pacific, read once for every recipient
  stamp      text;
  tz_saved   text;
  -- /020
begin
  select value into api_key    from watcher_config where key = 'brevo_api_key';
  select value into from_email from watcher_config where key = 'alert_from_email';
  select value into from_name  from watcher_config where key = 'alert_from_name';
  from_name := coalesce(from_name, 'SF BWTF Alerts');
  if coalesce(api_key, '') = '' or coalesce(from_email, '') = '' then
    return null;  -- caller logs channel='config_missing'
  end if;
  -- 017
  select value into site_url from watcher_config where key = 'site_url';
  site_url := rtrim(coalesce(nullif(site_url, ''), 'https://bwtf-sf.vercel.app'), '/');
  -- /017
  -- 020: "Tue Sep 30, 7:12 AM PDT" — TZ needs the session zone, so switch it for one line and put it back
  tz_saved := current_setting('timezone');
  perform set_config('timezone', 'America/Los_Angeles', true);
  stamp := to_char(now(), 'Dy Mon FMDD, FMHH12:MI AM TZ');
  perform set_config('timezone', tz_saved, true);
  -- /020

  for r in select * from jsonb_array_elements(p_recipients)
  loop
    -- this recipient's transitions (their stations only)
    select coalesce(jsonb_agg(t), '[]'::jsonb) into matched
      from jsonb_array_elements(p_transitions) t
     where t->>'station_id' in (select jsonb_array_elements_text(r->'station_ids'));
    if jsonb_array_length(matched) = 0 then
      continue;
    end if;

    zone := null;
    if coalesce(r->>'email', '') <> '' then
      select region_zone into zone from subscribers
       where email = r->>'email' limit 1;
    end if;
    -- 017: the token lives on the subscriber row; no token (phone-only) → no link
    tok := null;
    unsub_url := null;
    if coalesce(r->>'email', '') <> '' then
      select unsubscribe_token into tok from subscribers
       where email = r->>'email' limit 1;
      if tok is not null then
        unsub_url := site_url || '/unsubscribe?t=' || tok;
      end if;
    end if;
    -- /017

    still := '[]'::jsonb;

    if not p_simulated then
      select coalesce(jsonb_agg(jsonb_build_object('station_id',ws.station_id,'station_name',ws.station_name,'to',ws.status)
        order by ws.status <> 'cso',ws.station_name),'[]') into still
      from watcher_state_shadow ws
      where ws.status in ('posted','cso')
        and ws.station_id in (select jsonb_array_elements_text(r->'station_ids'))
        and not exists(select 1 from jsonb_array_elements(matched) t where t->>'station_id'=ws.station_id);
    end if;
    rendered := bwtf_render_grouped_alert(matched, p_simulated, zone, unsub_url, stamp, still,
      (select count(distinct x) from jsonb_array_elements_text(r->'station_ids') x)=20);

    sends := '[]'::jsonb;

    if coalesce(r->>'email', '') <> '' then
      -- 015: the delivery row first, so the request can carry its id as a tag
      del_id := null;
      begin
        insert into alert_deliveries (recipient, channel, simulated, subject, text_body, html_body, renderer)
        values (r->>'email', 'email', p_simulated, rendered->>'subject',
                rendered->>'text_body', rendered->>'html_body', renderer_ver)
        returning id into del_id;
      exception when others then
        del_id := null;   -- the email still goes out; the row is just missing
      end;
      -- /015
      select net.http_post(
        'https://api.brevo.com/v3/smtp/email',
        body := jsonb_build_object(
          'sender', jsonb_build_object('name', from_name, 'email', from_email),
          'to', jsonb_build_array(jsonb_build_object('email', r->>'email')),
          'subject', rendered->>'subject',
          'textContent', rendered->>'text_body',
          'htmlContent', rendered->>'html_body',
          -- 015: Brevo echoes tags on every event, a second key back to this row
          'tags', case when del_id is null then jsonb_build_array('bwtf-alert')
                       else jsonb_build_array('bwtf-alert', 'bwtf-delivery-' || del_id) end
          -- /015
          -- 017: one-click unsubscribe (RFC 8058) — mail clients show their own button
          , 'headers', case when unsub_url is null then '{}'::jsonb
                            else jsonb_build_object('List-Unsubscribe', '<' || unsub_url || '>',
                                                    'List-Unsubscribe-Post', 'List-Unsubscribe=One-Click') end
          -- /017
        ),
        headers := jsonb_build_object('api-key', api_key, 'accept', 'application/json',
                                      'content-type', 'application/json'),
        timeout_milliseconds := 15000
      ) into req_id;
      -- 015: remember which pg_net request carries this message
      begin
        update alert_deliveries set request_id = req_id where id = del_id;
      exception when others then
        null;
      end;
      -- /015
      sends := sends || jsonb_build_object('channel', 'email', 'request_id', req_id, 'delivery_id', del_id);
    end if;

    gateway := bwtf_sms_gateway(r->>'phone_number', r->>'carrier');
    if gateway is not null then
      -- 015: same for the SMS-by-email-gateway message
      del_id := null;
      begin
        insert into alert_deliveries (recipient, channel, simulated, subject, sms_text, renderer)
        values (gateway, 'sms', p_simulated, ' ', rendered->>'sms_text', renderer_ver)
        returning id into del_id;
      exception when others then
        del_id := null;
      end;
      -- /015
      select net.http_post(
        'https://api.brevo.com/v3/smtp/email',
        body := jsonb_build_object(
          'sender', jsonb_build_object('name', from_name, 'email', from_email),
          'to', jsonb_build_array(jsonb_build_object('email', gateway)),
          'subject', ' ',
          'textContent', rendered->>'sms_text',
          -- 015
          'tags', case when del_id is null then jsonb_build_array('bwtf-alert')
                       else jsonb_build_array('bwtf-alert', 'bwtf-delivery-' || del_id) end
          -- /015
        ),
        headers := jsonb_build_object('api-key', api_key, 'accept', 'application/json',
                                      'content-type', 'application/json'),
        timeout_milliseconds := 15000
      ) into req_id;
      -- 015
      begin
        update alert_deliveries set request_id = req_id where id = del_id;
      exception when others then
        null;
      end;
      -- /015
      sends := sends || jsonb_build_object('channel', 'sms', 'request_id', req_id, 'delivery_id', del_id);
    end if;

    out_all := out_all || jsonb_build_object(
      'email', r->>'email', 'phone_number', r->>'phone_number',
      'station_names', r->'station_names', 'sends', sends);
  end loop;

  return out_all;
end $$;

revoke all on function public.bwtf_dispatch_live(jsonb, jsonb, boolean) from public, anon, authenticated;
grant execute on function public.bwtf_dispatch_live(jsonb, jsonb, boolean) to service_role;

commit;
