"""Disposable native PostgreSQL test, no remote connection options or mail credentials."""

import json
import subprocess
import sys
import tempfile
import threading
import time
from collections import Counter, defaultdict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def configure(directory, pg_bin):
    global lab, pg, data, sock, env
    lab = directory
    pg = pg_bin
    data = lab / "data"
    sock = lab / "sock"
    sock.mkdir(mode=0o700)
    env = {
        "PATH": str(pg) + ":/usr/bin:/bin",
        "HOME": str(lab),
        "PGUSER": "postgres",
        "PGHOST": str(sock),
        "PGDATABASE": "postgres",
        "PGPORT": "55482",
        "LC_ALL": "C",
        "no_proxy": "*",
        "NO_PROXY": "*",
    }


def cmd(*args, **kwargs):
    return subprocess.run([str(pg / args[0]), *args[1:]], env=env, check=True, text=True, **kwargs)


def query(sql):
    return cmd(
        "psql", "-XAtq", "-v", "ON_ERROR_STOP=1", input=sql, stdout=subprocess.PIPE
    ).stdout.strip()


def migration(name, start=None, end=None):
    s = (ROOT / "db/migrations" / name).read_text()
    if start:
        s = s[s.index(start) :]
    if end:
        s = s[: s.index(end)]
    return s.replace("https://api.brevo.com/v3/smtp/email", endpoint)


events = []
lock = threading.Lock()
phase = "closed"


class Sink(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        assert self.path == "/mock/alerts" and self.headers.get("api-key") == "dummy-only"
        assert len(body["to"]) == 1 and body["to"][0]["email"].endswith("@example.invalid")
        assert not {"cc", "bcc", "messageVersions"}.intersection(body)
        assert body["headers"]["List-Unsubscribe-Post"] == "List-Unsubscribe=One-Click"
        assert body["sender"]["email"] == "sender@example.invalid"
        with lock:
            scenario = phase
            tag = body["tags"][1]
            prev = [e for e in events if e[0] == scenario]
            rejected = (
                (scenario == "incident" and len(prev) < 9)
                or scenario == "exhaust"
                or (scenario == "withdraw" and len(prev) == 0)
            )
            status = 429 if rejected else (503 if scenario == "uncertain" else 201)
            events.append((scenario, tag, time.monotonic(), status, body))
        result = json.dumps({"messageId": "mock-" + tag}).encode() if status == 201 else b""
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("X-Sib-Ratelimit-Limit", "10")
        self.send_header("X-Sib-Ratelimit-Remaining", "0" if rejected else "5")
        self.send_header("X-Sib-Ratelimit-Reset", "1")
        if scenario == "incident" and rejected:
            self.send_header("Retry-After", "3")
        self.send_header("Content-Length", str(len(result)))
        self.end_headers()
        self.wfile.write(result)


def setup():
    q = f"""
    create extension pg_cron;
    create extension pg_net;
    -- Reject all queue entries outside this test server, including any accidental
    -- use of live endpoints or credentials. Fail closed before the worker sees them.
    alter table net.http_request_queue add constraint local_http_only check
       (url='{endpoint}' and method='POST'
        and (headers->>'api-key') is not distinct from 'dummy-only'
        and coalesce((convert_from(body,'UTF8')::jsonb#>>'{{to,0,email}}') like '%@example.invalid',false));
    create role anon; create role authenticated; create role service_role bypassrls;
    {migration("001_phase1_subscribers_state_log.sql")}
    {migration("002_phase2_shadow_watcher.sql", "create table public.watcher_config", "-- ── the testable core")}
    alter table subscribers add unsubscribe_token uuid default gen_random_uuid();
    alter table watcher_state_shadow add sim_active boolean default false, add sim_kind text;
    alter table simulated_cso add kind text default 'cso', add recipients text[];
    {migration("004_pg_live_dispatch.sql", "create or replace function public.bwtf_sms_gateway", "-- ── live dispatch")}
    {migration("009_simulation_provenance.sql", "create or replace function public.bwtf_log_downgrades", "create or replace function public.bwtf_process_payload")}
    {migration("013_forecast_cadence_and_error_log.sql", "create table if not exists public.watcher_errors", "-- ── forecast refresh")}
    {migration("015_alert_deliveries.sql", "create table if not exists public.alert_deliveries", "create or replace function public.bwtf_dispatch_live")}
    {migration("015_alert_deliveries.sql", "create or replace function public.bwtf_link_deliveries", "-- ── read Brevo")}
    {migration("016_alert_deliveries_opened.sql")}
    {migration("021_live_status_to_today.sql")}
    {migration("20261118051745_alerts_frequency.sql")}
    {migration("20261121171413_sfpuc_posted_precedence.sql")}
    {migration("20261125075243_aquatic_dogpatch_cso.sql")}
    {migration("20261225025430_grouped_alert_email.sql")}
    {migration("20261229004734_alert_delivery_queue.sql")}
    insert into watcher_config(key,value) values('brevo_api_key','dummy-only'),
      ('alert_from_email','sender@example.invalid'),('site_url','https://example.invalid');
    update watcher_config set value='live' where key='mode';
    """
    assert "api.brevo.com" not in q and "net.http_get(" not in q
    query(q)
    print(
        query(
            "select version(); select extname,extversion from pg_extension; select jobname,schedule,active from cron.job"
        )
    )
    assert query("select count(*) from cron.job where active") == "0"


def start_batch(name, n):
    global phase
    phase = name
    sql = f"""
    begin;
    delete from subscribers;
    delete from watcher_state_shadow;
    delete from alert_status_day;
    insert into subscribers(email,station_ids)
       select 'case-'||i||'@example.invalid',array['4608'] from generate_series(1,{n}) i;
    select bwtf_process_payload('[{{"stationid":"4608","stationname":"Test","s_color":"G"}}]','live');
    select bwtf_process_payload('[{{"stationid":"4608","stationname":"Test","s_color":"R"}}]','live');
    update alert_pending set due_at=now()-interval '1 second';
    select bwtf_process_payload('[{{"stationid":"4608","stationname":"Test","s_color":"R"}}]','live');
    do $$ begin
      assert (select count(*)={n} from alert_deliveries where send_state='queued');
      assert (select count(*)=0 from net.http_request_queue);
      assert (select active from cron.job where jobname='bwtf-send-alerts');
    end $$;
    commit;
    """
    query(sql)
    print(name, "queued", n, flush=True)


def batch_status():
    return json.loads(
        query("""select row_to_json(t) from (select intended,queued,sending,retrying,accepted,
     delivered,failed,uncertain,skipped,retried,outstanding, (select active from cron.job where jobname='bwtf-send-alerts') active
     from alert_delivery_health) t""")
    )


def wait_idle(timeout):
    deadline = time.monotonic() + timeout
    last = None
    while time.monotonic() < deadline:
        status = batch_status()
        if status != last:
            print(phase, " ".join(f"{k}={v}" for k, v in status.items() if v), flush=True)
            last = status
        if not status["outstanding"] and not status["active"]:
            return status
        errors = query(
            "select return_message from cron.job_run_details where status='failed' order by runid desc limit 1"
        )
        if errors:
            raise RuntimeError(errors)
        time.sleep(0.45)
    raise TimeoutError(last)


def verify(name, n, retries, term="accepted"):
    rows = [e for e in events if e[0] == name]
    assert len(rows) == n + retries, (name, len(rows))
    times = [e[2] for e in rows]
    count = Counter(x[3] for x in rows)
    tags = defaultdict(list)
    for _, tag, ts, code, payload in rows:
        tags[tag].append((ts, code, payload))
    assert len(tags) == n
    for tag, sends in tags.items():
        assert all(x[2] == sends[0][2] for x in sends)
        assert all(x[1] == 429 for x in sends[:-1])
        if term == "accepted":
            assert sends[-1][1] == 201
        for idx, (a, b) in enumerate(zip(sends, sends[1:])):
            assert b[0] - a[0] >= (5, 15, 60)[idx] - 0.03
    peak = max(sum(t <= v < t + 1 for v in times) for t in times)
    print(
        name,
        "HTTP",
        dict(count),
        "span",
        round(times[-1] - times[0], 2),
        "seconds, peak in 1s",
        peak,
        "retry intervals",
        sorted(set(round(b[0] - a[0], 2) for sends in tags.values() for a, b in zip(sends, sends[1:]))),
        flush=True,
    )
    # Real packet arrivals can have jitter. Check the strict cap using the
    # actual DB release timestamps as well as reporting peak HTTP arrivals.
    assert peak <= 10
    assert (
        query("""select count(*) from (
      select started_at, count(*) n, started_at - lag(started_at) over(order by started_at) gap
      from alert_delivery_attempts group by started_at) t
      where n > 5 or gap < interval '1 second'""")
        == "0"
    )
    if name == "incident":
        assert times[5] - times[4] >= 3


def exercise():
    setup()
    start_batch("baseline", 19)
    # A competing session holds the watcher lock through two cron ticks.
    # Neither cron nor a second invocation may send during this interval.
    with subprocess.Popen(
        [
            str(pg / "psql"),
            "-XAtq",
            "-v",
            "ON_ERROR_STOP=1",
            "-c",
            "begin; select pg_advisory_xact_lock(61720415); select pg_sleep(2.5); rollback;",
        ],
        env=env,
        stdout=subprocess.DEVNULL,
    ) as holder:
        deadline = time.monotonic() + 2
        while (
            query(
                "select count(*) from pg_locks where locktype='advisory' and objid=61720415 and granted"
            )
            != "1"
        ):
            if time.monotonic() > deadline:
                raise TimeoutError("competing worker")
            time.sleep(0.02)
        assert query("select bwtf_send_alerts()") == "0"
        time.sleep(2)
        assert not events
        assert holder.wait(timeout=5) == 0
    state = wait_idle(35)
    assert state["accepted"] == 19 and state["retried"] == 0
    verify("baseline", 19, 0)
    start_batch("incident", 19)
    state = wait_idle(55)
    assert state["accepted"] == 19 and state["retried"] == 9
    verify("incident", 19, 9)
    assert (
        query(
            "select count(*) from alert_delivery_attempts where http_status=429 and retry_after='3' and rate_limit='10' and remaining='0' and reset_after='1'"
        )
        == "9"
    )
    start_batch("withdraw", 1)
    deadline = time.monotonic() + 15
    while batch_status()["retrying"] != 1:
        if time.monotonic() > deadline:
            raise TimeoutError("waiting for 429")
        time.sleep(0.15)
    query("update subscribers set active=false;")
    assert wait_idle(14)["skipped"] == 1
    verify("withdraw", 1, 0, "cancelled")
    start_batch("uncertain", 1)
    assert wait_idle(14)["uncertain"] == 1
    verify("uncertain", 1, 0, "unknown")
    start_batch("exhaust", 1)
    assert wait_idle(115)["failed"] == 1
    verify("exhaust", 1, 3, "failed")
    assert query("select count(*) from cron.job_run_details where status='failed'") == "0"
    assert query("select count(*) from net.http_request_queue") == "0"
    assert query("select count(*) from net._http_response") == str(len(events))
    assert query("select count(*) from alert_delivery_attempts where checked_at is null") == "0"
    print(
        query("""select 'cron',status,count(*) from cron.job_run_details group by 2;
      select 'http',status_code,count(*) from net._http_response group by 2;
      select 'release',max(n),round(min(gap),3) from (select started_at,n,
        extract(epoch from started_at-lag(started_at) over(order by started_at)) gap
        from (select started_at, count(*) n from alert_delivery_attempts group by 1) g) f;
      select 'worker active',active from cron.job;""")
    )
    print("NATIVE CHECKS PASSED", flush=True)


def run():
    global endpoint
    cmd(
        "initdb",
        "-D",
        str(data),
        "--auth-local=trust",
        "--auth-host=reject",
        "--encoding=UTF8",
        "--locale=C",
        "--username=postgres",
        "--no-instructions",
        stdout=subprocess.DEVNULL,
    )
    with ThreadingHTTPServer(("127.0.0.1", 0), Sink) as server:
        endpoint = "http://127.0.0.1:%d/mock/alerts" % server.server_port
        threading.Thread(target=server.serve_forever, daemon=True).start()
        opts = f"-k {sock} -p 55482 -c listen_addresses='' -c shared_preload_libraries=pg_cron,pg_net -c cron.database_name=postgres -c cron.use_background_workers=on -c pg_net.username=postgres -c pg_net.database_name=postgres -c max_worker_processes=14"
        try:
            cmd("pg_ctl", "-D", str(data), "-l", str(lab / "native.log"), "-o", opts, "-w", "start")
            assert query("show listen_addresses") == ""
            assert query("show data_directory") == str(data)
            exercise()
        finally:
            if (data / "postmaster.pid").exists():
                cmd("pg_ctl", "-D", str(data), "-m", "fast", "-w", "stop")
            server.shutdown()


if __name__ == "__main__":
    if sys.flags.optimize or len(sys.argv) != 2:
        raise SystemExit("Run without -O and pass the PostgreSQL bin directory as the only argument")
    with tempfile.TemporaryDirectory(prefix="bwtf-native-", dir="/tmp") as directory:
        configure(Path(directory).resolve(), Path(sys.argv[1]).resolve(strict=True))
        run()
