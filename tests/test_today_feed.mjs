import {test} from "node:test";
import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import vm from "node:vm";

const script = readFileSync(new URL("../app/static/today_feed.js", import.meta.url), "utf8");

function tab({refresh = 0, expires = 600, dialog = null, fresh = true, previous = 0} = {}) {
  const timers = new Map(), events = {};
  const result = {timers, events, requests: 0, reloads: 0};
  const addEventListener = (name, fn) => { events[name] = fn; };
  vm.runInNewContext(script, {
    document: {
      body: {dataset: {feedRefresh:String(refresh), feedExpiry:String(expires)}},
      getElementById: () => dialog, addEventListener,
    },
    window: {addEventListener},
    location: {reload: () => result.reloads++},
    performance: {getEntriesByType: () => [{responseStart: 50}], now: () => 150},
    sessionStorage: {getItem: () => previous, setItem: () => {}},
    setTimeout(fn, delay) { timers.set(delay, fn); },
    async fetch(url, options) {
      result.requests++;
      assert.equal(url, "/api/today/refresh");
      assert.equal(options.method, "POST");
      return {ok:true, json:async () => ({fresh})};
    },
  });
  return result;
}

test("fresh page waits for three-minute boundary, then reloads after recovery", async () => {
  const page = tab({refresh: 120, expires: 840});
  assert.equal(page.requests, 0);
  await page.timers.get(119900)();
  assert.equal(page.requests, 1);
  assert.equal(page.reloads, 1);
});

test("failed refresh stays quiet and retries without extending the original expiry", async () => {
  const page = tab({fresh:false, expires:90});
  await page.timers.get(0)();
  await page.timers.get(60000)();
  assert.equal(page.requests, 2);
  assert.equal(page.reloads, 0);
  page.timers.get(89900)();
  assert.equal(page.reloads, 1);
});

test("unavailable board retries after the server cooldown and respects open email", async () => {
  let close;
  const dialog = {open:true, addEventListener: (event, fn) => { if (event === "close") close = fn; }};
  const page = tab({refresh:30, expires:0, dialog});
  await page.timers.get(29900)();
  assert.equal(page.reloads, 0);
  close();
  assert.equal(page.reloads, 1);
});

test("no reload loop if a different instance still serves the old watcher snapshot", async () => {
  const page = tab({previous: Date.now()});
  await page.timers.get(0)();
  assert.equal(page.reloads, 0);
  assert.ok(page.timers.has(60000));
});
