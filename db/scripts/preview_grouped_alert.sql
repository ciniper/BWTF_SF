-- BWTF-16. Safe to run with the watcher off. No subscriber lookup or dispatch.
-- Use the HTML result in a sandboxed preview. Links use a dummy token.
with sample as (
  select public.bwtf_render_grouped_alert(
    '[
      {"station_id":"4619","station_name":"Islais Creek","to":"cso"},
      {"station_id":"4618","station_name":"Mission Creek","to":"cso"},
      {"station_id":"4610","station_name":"Baker Beach at Lobos Creek","to":"cso"},
      {"station_id":"4620","station_name":"Crane Cove Park","to":"posted"},
      {"station_id":"4616","station_name":"Windsurfer Circle","to":"posted"},
      {"station_id":"4617","station_name":"Sunnydale Cove","to":"posted"},
      {"station_id":"4605","station_name":"Ocean Beach at Lincoln Way","to":"posted"},
      {"station_id":"4602","station_name":"Ocean Beach at Sloat Boulevard","to":"posted"}
    ]'::jsonb, false, null,
    'https://bwtf-sf.vercel.app/unsubscribe?t=00000000-0000-0000-0000-000000000000',
    'Wed Nov 25, 5:44 AM PST',
    '[
      {"station_id":"4615","station_name":"Jackrabbit Beach","to":"cso"},
      {"station_id":"4613","station_name":"Aquatic Park","to":"cso"},
      {"station_id":"4614","station_name":"Hyde Street Pier","to":"posted"},
      {"station_id":"4601","station_name":"Fort Funston","to":"posted"},
      {"station_id":"4603","station_name":"Ocean Beach at Vicente Street","to":"posted"}
    ]'::jsonb, true
  ) as msg
)
select msg->>'subject' as subject, msg->>'html_body' as html_body,
       msg->>'text_body' as text_body, msg->>'sms_text' as sms_text
from sample;
