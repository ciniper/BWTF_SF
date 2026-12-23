import {test} from "node:test";
import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import vm from "node:vm";

const script = readFileSync(new URL("../app/templates/today/refresh.js", import.meta.url), "utf8");

// Simulate both independent clocks and deliver timers in deadline order.
function tab({refresh = 0, expires = 600, email = false, fresh = true, previous = 0} = {}) {
  let time = 100, serial = 0;
  const timers = new Map();
  const events = {};
  const listen = (name, fn) => { events[name] = fn; };
  const dialog = email ? {open:false, addEventListener:listen} : null;
  const board = {hidden:false, addEventListener:listen};
  const notice = {hidden:true};
  const document = {
    body: {dataset: {feedRefresh:String(refresh), feedExpiry:String(expires)}},
    hidden:false, addEventListener:listen,
    getElementById: id => id === "city-email-dialog" ? dialog : notice,
    querySelector: selector => selector === ".board" ? board : page.sample,
  };
  const page = {
    events, document, dialog, board, notice, sample:false, requests:0, reloads:0, fresh,
    input(type = "click", props = {}) {
      events[type]({type, isTrusted:true, target:{closest: () => true}, ...props});
    },
    closeSample() { page.sample = false; events["sample-popover-close"](); },
    async until(end) {
      assert.ok(time <= end);
      while (timers.size) {
        const [id, next] = [...timers].sort((a,b) => a[1].at - b[1].at)[0];
        if (next.at > end) break;
        timers.delete(id);
        time = next.at;
        await next.fn();
      }
      time = end;
    },
  };
  vm.runInNewContext(script, {
    document, window:{addEventListener:listen},
    location:{reload: () => page.reloads++},
    performance:{getEntriesByType: () => [{responseStart:50}], now: () => time + 50},
    Date:{now: () => 1700000000000 + time},
    sessionStorage:{getItem: () => previous, setItem: (_,value) => { previous = value; }},
    clearTimeout(id) { timers.delete(id); },
    setTimeout(fn, delay) { timers.set(++serial, {fn, at:time + delay}); return serial; },
    async fetch(url, options) {
      page.requests++;
      assert.equal(url, "/api/today/refresh");
      assert.equal(options.method, "POST");
      return {ok:true, json:async () => ({fresh:page.fresh})};
    },
  });
  return page;
}

test("fresh page waits for the three-minute boundary", async () => {
  const p = tab({refresh:120, expires:840});
  await p.until(119999);
  assert.equal(p.requests, 0);
  await p.until(120000);
  assert.equal(p.requests, 1);
  assert.equal(p.reloads, 1);
});

test("failed refresh retries without extending expiry or waiting on recent map use", async () => {
  const p = tab({fresh:false, expires:90});
  await p.until(89999);
  p.input();
  assert.equal(p.requests, 2);
  assert.equal(p.reloads, 0);
  await p.until(90000);
  assert.equal(p.reloads, 1);
});

test("unavailable board retries after cooldown and respects open City email", async () => {
  const p = tab({refresh:30, expires:0, email:true});
  p.dialog.open = true;
  await p.until(30000);
  assert.equal(p.requests, 1);
  assert.equal(p.reloads, 0);
  p.dialog.open = false;
  p.events.close();
  assert.equal(p.reloads, 1);
});

test("per-tab throttle prevents a reload loop between different instances", async () => {
  const p = tab({previous:1700000000000});
  await p.until(60000);
  assert.equal(p.reloads, 0);
  await p.until(60100);
  assert.equal(p.requests, 2);
  assert.equal(p.reloads, 1);
});

test("a ten-second read leaves twenty seconds from the marker tap, including on Escape", async () => {
  const p = tab({refresh:12});
  await p.until(10000);
  p.input();
  p.sample = true;
  await p.until(20000);
  assert.equal(p.requests, 1);
  p.input("keydown", {key:"Escape"});
  p.closeSample();
  await p.until(39999);
  assert.equal(p.reloads, 0);
  await p.until(40000);
  assert.equal(p.reloads, 1);
});

test("sample arrows never reset idle time and two readers release only one pending reload", async () => {
  const p = tab({refresh:12, email:true});
  p.input();
  p.sample = true;
  await p.until(39000);
  p.input("keydown", {key:"ArrowLeft"});
  p.dialog.open = true;
  p.closeSample();
  assert.equal(p.reloads, 0);
  p.dialog.open = false;
  p.events.close();
  p.events.pageshow();
  assert.equal(p.reloads, 1);
});

test("closing a sample before the deadline does not trigger a reload", async () => {
  const p = tab({refresh:120});
  p.sample = true;
  await p.until(45000);
  p.closeSample();
  await p.until(119999);
  assert.equal(p.reloads, 0);
});

test("real drag and keyboard input extend the delay, hovering and scripted clicks do not", async () => {
  const p = tab({refresh:15});
  await p.until(10000);
  p.input("pointerdown");
  await p.until(20000);
  p.input("pointermove", {buttons:1});
  await p.until(48000);
  p.input("keydown", {key:"+"});
  await p.until(70000);
  p.input("click", {isTrusted:false});
  p.input("pointermove", {buttons:0});
  await p.until(77999);
  assert.equal(p.reloads, 0);
  await p.until(78000);
  assert.equal(p.reloads, 1);
});

test("the five-minute fallback respects samples even when every background check fails", async () => {
  const p = tab({fresh:false});
  p.sample = true;
  await p.until(310000);
  assert.equal(p.reloads, 0);
  p.closeSample();
  assert.equal(p.reloads, 1);
});

test("hide expired statuses during a long read and reload once the tab is visible", async () => {
  const p = tab({expires:50});
  p.sample = true;
  await p.until(49999);
  assert.equal(p.board.hidden, false);
  await p.until(50000);
  assert.equal(p.board.hidden, true);
  assert.equal(p.notice.hidden, false);
  p.document.hidden = true;
  p.closeSample();
  assert.equal(p.reloads, 0);
  p.document.hidden = false;
  p.events.visibilitychange();
  p.events.pageshow();
  assert.equal(p.reloads, 1);
});
