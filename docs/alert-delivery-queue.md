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
- Before each attempt the worker checks the active subscription, its
  version and destination. Real alerts keep their original worst transitions
  separate from the ongoing beach list. If a beach changes after enqueue,
  the worker removes only the affected entries and renders the remaining
  alert again. If no trigger remains, it cancels the message. The cutoff is
  15 minutes after the original window was due.
- Test sends require the same simulation rows, kinds and recipient eligibility
  for every beach on each attempt. Stopping, replacing or retargeting a
  simulation cancels its queued message. Neither cancelling a simulation nor
  changing a subscription can retract a request already handed to pg_net.
- A request waiting in pg_net blocks further releases. After two minutes
  Admin flags it as delayed. If a request disappears without a reply for
  15 minutes from submission, the worker marks it unconfirmed and the minute
  checker watches for late replies for up to six hours from submission.
  A late success can settle the message. An expired alert cannot retry.
- The delivery ID and attempt number identify the attempt. The pg_net request
  number can repeat after recovery. The collector checks the server start,
  WAL replay position and reply timestamp before matching a response. A
  restart leaves unresolved attempts unconfirmed. A timeout, 5xx or unexpected
  success response without a valid 201 and message ID also requires review.
  No ambiguous response causes an automatic resend.

## Admin review

The **Needs attention** list includes recent automatic email failures,
unconfirmed outcomes, expired messages and overdue requests independently
of the twelve recent log entries. Follow a message link to the archive and
check the delivery tag in Brevo before considering a resend. A queued request
can still be sent by pg_net. Never manually resend a pending request.

The event monitor reads candidates in pages of 500 by delivery ID. It
processes unresolved delivery outcomes before open tracking. Provider
acceptance and a confirmed delivery event are separate counts.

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
and temporary views, substitutes a local scheduler and HTTP recorder, and
ends with ROLLBACK. The clock advances synthetically. No real network, cron
jobs or subscriber data are needed. Verify the shared subscriber, delivery,
pending and alert log counts and the watcher setting and job list before
and after. Do not run the migration itself as a test.

The hosted rehearsal covered groups of 19, 50, 100 and 500, nine rejections
and recoveries in a group of 19, rate-limit exhaustion, provider delays,
transaction aborts, repeated worker calls, missing credentials, opt-outs,
changed selections and conditions, stale alerts and legacy failures. Additional
cases cover pruning individual beaches, replaced simulations, delayed replies,
request number reuse and an unconfirmed row outside the 12 recent logs.
The 501-row monitoring fixture tests the cursor and review counts. Local tests
in `tests/test_alert_delivery_health.py` check the rendered panel, archive
status, pagination and update order with mocked provider events.

## Native scheduler and HTTP regression test

Use a local, non-root account and a PostgreSQL installation with pg_cron
and pg_net already available. The test was run with PostgreSQL 17.6,
pg_cron from tag v1.6.4 and pg_net 0.20.4.

```sh
python3 -I -u db/scripts/test_alert_delivery_native.py "$(pg_config --bindir)"
```

The script starts a fresh database with a private Unix socket and its own
loopback HTTP recorder. It does not use an existing database, an environment
file or a provider credential. A queue constraint permits only the recorder
URL with a dummy credential and synthetic recipient. It applies the worker
SQL with the HTTP URL replaced and waits for real cron ticks. Allow several
minutes for bounded retries. The database is stopped and discarded on exit.

The test checks worker lock contention, at most five requests released per
group, at least one second between releases, and the actual HTTP arrival
times. It checks mixed-case rate-limit headers, a provider-wide pause, nine
429s in a group of 19, unsubscribe during backoff, an ambiguous 503, retry
exhaustion and the worker stopping when idle. The wall-clock intervals include
the response collection and scheduler delays.

The separate [Brevo sandbox check](https://developers.brevo.com/docs/using-sandbox-mode)
validated a single synthetic grouped email request with `X-Sib-Sandbox` set
to `drop` in the JSON headers. This check is deliberately outside the
automated tests. Sandbox acceptance cannot establish inbox delivery, live
throttling behavior or the hosted scheduler's permissions.
