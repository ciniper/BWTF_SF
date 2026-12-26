// Offline only. Run with Node and @electric-sql/pglite 0.5.16 on NODE_PATH.
// Cron and HTTP are local recorders. No database credentials or network calls.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { PGlite } = require('@electric-sql/pglite');
const read = file => fs.readFileSync(path.join(__dirname, '..', file), 'utf8');

async function run(db) {
    const rows = async sql => (await db.query(sql)).rows;
    await db.exec(`
        create role anon;
        create role authenticated;
        create role service_role;
        create schema cron;
        create schema net;
        create table cron.job(jobid bigserial primary key, jobname text unique, schedule text, command text);
        create function cron.schedule(text,text,text) returns bigint language sql as $$
          insert into cron.job(jobname,schedule,command) values ($1,$2,$3) returning jobid
        $$;
        create function cron.unschedule(bigint) returns void language sql as $$
          delete from cron.job where jobid=$1
        $$;
        create table net.requests(url text, body jsonb, timeout_ms int);
        create function net.http_post(url text, body jsonb, timeout_milliseconds int) returns void language sql as $$
          insert into net.requests values ($1,$2,$3)
        $$;
        create table public.forecast_history(forecast_date date primary key, first_snapshot jsonb,
            first_generated_at timestamptz, last_snapshot jsonb, last_generated_at timestamptz, refreshes int);
        create table public.subscribers(id int);
        create table public.watcher_config(key text primary key, value text, updated_at timestamptz default now());
        create function public.bwtf_forecast_refresh() returns void language sql as $$ select $$;
    `);
    for (const migration of ['005_forecast_predictions', '023_forecast_checkpoints',
        '024_retire_forecast_history', '20261216000000_live_model_registry']) {
        await db.exec(read('db/migrations/' + migration + '.sql'));
    }
    const models = await rows('select model_id, lineup, promoted, enabled from forecast_predictions order by model_id');
    assert.deepEqual(models.map(m => m.lineup.s1), ['ecmwf_ifs025', 'gfs_seamless', 'icon_seamless']);
    assert.deepEqual(models.map(m => m.promoted), [false, false, true]);
    for (const m of models) {
        const file = m.promoted ? 'served.json' : 'candidates/' + m.model_id + '/manifest.json';
        const manifest = JSON.parse(read('features/forecast/data/models/' + file));
        assert.equal(m.model_id, manifest.name);
        assert.deepEqual(m.lineup, manifest.lineup);
        assert.equal(m.enabled, true);
    }
    const jobs = () => rows('select jobname,schedule,command from cron.job order by jobname');
    const alternatives = {jobname: 'bwtf-forecast-alternatives', schedule: '5,35 * * * *',
        command: 'select public.bwtf_refresh_alternatives()'};
    assert.deepEqual(await jobs(), [alternatives]);
    await db.exec("select cron.schedule('bwtf-forecast-gfs','5,35 * * * *','old trial')");
    const staging = read('db/staging.sql');
    const origin = 'https://bwtf-abcdef123-chazington.vercel.app';
    const enable = staging.replace('constant text := null', "constant text := '" + origin + "'");
    await db.exec(enable);
    await db.exec(enable);
    assert.deepEqual(await jobs(), [alternatives, {jobname: 'bwtf-forecast-refresh',
        schedule: alternatives.schedule, command: 'select public.bwtf_forecast_refresh()'}]);

    await db.exec(alternatives.command);
    await db.exec(alternatives.command); // A duplicate dispatch cannot invalidate a pending token.
    const requests = await rows("select * from net.requests order by body->>'model'");
    assert.deepEqual(requests.map(r => r.body.model), models.slice(0, 2).map(m => m.model_id));
    assert.equal(new Set(requests.map(r => r.body.token)).size, 2);
    for (const r of requests) {
        assert.equal(r.url, origin + '/forecast/api/refresh-alternative');
        assert.equal(r.timeout_ms, 55000);
        assert.ok(r.body.token);
    }
    await db.exec(`
        update forecast_predictions set dispatched_at=now()-interval '4 minutes' where not promoted;
        update forecast_predictions set enabled=false where model_id like 'ecmwf-%';
        update forecast_predictions set refresh_started_at=now() where model_id like 'gfs-%';
        select public.bwtf_refresh_alternatives();
    `);
    assert.equal((await rows('select * from net.requests')).length, 2);
    await db.exec('update forecast_predictions set refresh_started_at=null; select public.bwtf_refresh_alternatives()');
    assert.equal((await rows("select * from net.requests where body->>'model' like 'gfs-%'")).length, 2);
    // Only the official result may reach the legacy grader, even in the same slot.
    await db.exec(`
        update forecast_predictions set enabled=true, generated_at='2026-12-25T08:05:00Z',
          snapshot=jsonb_build_object('model',jsonb_build_object(
            'name',model_id,'lineup',lineup,'alternative',not promoted));
        select bwtf_record_forecast('2026-12-25',snapshot,generated_at)
          from forecast_predictions where promoted;
    `);
    const checkpoints = await rows('select model_id, was_promoted from forecast_model_checkpoints order by model_id');
    assert.deepEqual(checkpoints, models.map(m => ({model_id: m.model_id, was_promoted: m.promoted})));
    assert.deepEqual(await rows("select snapshot#>>'{model,name}' as model from forecast_checkpoints"),
        [{model: models[2].model_id}]);
    await db.exec(staging);
    assert.deepEqual(await jobs(), []);
    console.log('PASS registry seeds, synchronized schedules, isolated dispatch, retry guards and staging pause');
}

const db = new PGlite();
run(db).finally(() => db.close()).catch(error => { console.error(error.message); process.exitCode = 1; });
