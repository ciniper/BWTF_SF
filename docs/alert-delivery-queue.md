# Automatic alert delivery

The migration `20261229004734_alert_delivery_queue.sql` requires the grouped
renderer and the existing alert watcher and delivery checker. No historical
delivery enters the queue. The existing 15-minute grouping window remains in
place. Manual Python sends use their existing transport.

## What the worker does

- Each subscription window has at most one delivery per channel. The watcher
  stores the rendered message and removes the pending window in one transaction.
  The stored delivery ID is the stable Brevo tag across attempts.
- The worker releases at most five requests together, waits at least one second
  between groups, and waits for the preceding responses. Actual throughput can
  be lower. Email and carrier gateways share this budget. The scheduler sleeps
  when idle. The minute checker can wake it if necessary.
- Only a confirmed HTTP 429 is retried. The three delays are 5, 15 and 60
  seconds, extended by provider hints. A 429 also pauses new submissions.
  Attempts retain the response code and rate-limit headers.
- A changed subscription, inactive recipient or changed beach status can
  cancel a queued message. The cutoff is 15 minutes after the original window
  was due. The selected worst status during the grouping window is preserved.
- For a timeout, missing reply after two minutes, or 5xx, the outcome is
  unconfirmed. Verify the delivery tag in Brevo before considering any resend.
  A successful submission is separate from a delivery event.

## Rehearsal without email

Run from the repository root with the same PGlite 0.5.16 dependency as
`test_alerts_frequency.mjs`. Set `PGLITE_MODULE` to its absolute
`dist/index.js` path if installed outside the repository.

```sh
node db/scripts/test_alert_delivery_queue.mjs
node db/scripts/test_alert_delivery_queue.mjs --staging-sql
```

The second command prints SQL only. For an isolated staging rehearsal, review
the generated SQL and run it as one transaction on the data-less staging
branch. It copies table definitions with LIKE, creates temporary functions
and a temporary view, substitutes a local scheduler and HTTP recorder, and
ends with ROLLBACK. The clock advances synthetically. No real network, cron
jobs or subscriber data are needed. Verify the shared subscriber, delivery,
pending and alert log counts and the watcher setting and job list before
and after. Do not run the migration itself as a test.

The hosted rehearsal covered groups of 19, 50, 100 and 500, nine rejections
and recoveries in a group of 19, rate-limit exhaustion, provider delays,
transaction aborts, repeated worker calls, missing credentials, opt-outs,
changed selections and conditions, stale alerts and legacy failures.
The Admin summary was checked against synthetic responses. Local tests in
`tests/test_alert_delivery_health.py` cover the rendered panel and archive
status handling. Real cron permissions and cadence, competing database
sessions, pg_net transport and actual Brevo delivery remain unverified.
