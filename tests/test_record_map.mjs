import {test} from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import vm from 'node:vm';

function setup() {
  const emitter = () => {
    const events = new Map();
    return {events, addEventListener(k, fn) { events.set(k, fn); }, removeEventListener(k) { events.delete(k); },
      on(k, fn) { events.set(k, fn); return this; }, off(k) { events.delete(k); return this; },
      emit(k, event = {}) { events.get(k)?.(event); }};
  };
  const window = emitter(), document = {...emitter(), visibilityState: 'visible'}, reload = emitter();
  window.visualViewport = emitter();
  let resize, disconnected = false;
  class ResizeObserver { constructor(fn) { resize = fn; } observe() {} disconnect() { disconnected = true; } }
  window.ResizeObserver = ResizeObserver;
  const frames = new Map(), timers = new Map(); let sequence = 0, redraws = 0, stops = 0;
  const sizes = [], container = {clientWidth: 330, clientHeight: 300}, status = {textContent: ''};
  const map = {...emitter(), invalidateSize(options) { sizes.push(options); }, stop() { stops++; }};
  const tiles = {...emitter(), redraw() { redraws++; this.emit('loading'); }};
  const ctx = {window, document, ResizeObserver, requestAnimationFrame(fn) { const id = ++sequence; frames.set(id, fn); return id; },
    cancelAnimationFrame(id) { frames.delete(id); }, setTimeout(fn) { const id = ++sequence; timers.set(id, fn); return id; }, clearTimeout(id) { timers.delete(id); }};
  vm.runInNewContext(readFileSync('app/static/record-map.js', 'utf8'), ctx);
  window.attachRecordMapRecovery(map, tiles, container, status, reload);
  const flush = queue => { const pending = [...queue.values()]; queue.clear(); pending.forEach(fn => fn()); };
  return {window, document, reload, map, tiles, container, status, sizes, frames, timers,
    resize: () => resize(), frame: () => flush(frames), tick: () => flush(timers),
    get redraws() { return redraws; }, get disconnected() { return disconnected; }};
}

test('container and visual viewport changes coalesce and keep the map centered', () => {
  const s = setup(); s.resize(); s.window.visualViewport.emit('resize');
  assert.equal(s.frames.size, 1); s.frame();
  assert.equal(s.sizes.length, 1); assert.equal(s.sizes[0].animate, false); assert.equal(s.sizes[0].pan, true);
  assert.equal(s.redraws, 0);
  s.container.clientWidth = 0; s.resize(); s.frame(); assert.equal(s.sizes.length, 1);
  s.container.clientWidth = 600; s.resize(); s.frame(); assert.equal(s.sizes.length, 2);
});

test('failed tiles retry once, manual recovery works, success clears warning', () => {
  const s = setup(); s.frame(); s.tiles.emit('loading');
  for (let i = 0; i < 8; i++) s.tiles.emit('tileerror');
  assert.equal(s.timers.size, 1); s.tick(); s.frame(); assert.equal(s.redraws, 1);
  s.tiles.emit('tileerror'); s.tiles.emit('load'); assert.equal(s.timers.size, 0);
  assert.match(s.status.textContent, /could not load/);
  s.reload.emit('click'); s.frame(); assert.equal(s.redraws, 2);
  s.tiles.emit('load'); assert.equal(s.status.textContent, '');
});

test('returning from background or offline recovers tiles, unload detaches listeners', () => {
  const s = setup(); s.frame();
  s.window.emit('pageshow', {persisted: true}); s.frame(); assert.equal(s.redraws, 1);
  s.document.emit('visibilitychange'); s.frame(); assert.equal(s.redraws, 2);
  s.window.emit('online'); s.frame(); assert.equal(s.redraws, 3);
  s.tiles.emit('tileerror'); s.resize(); s.map.emit('unload');
  assert.equal(s.frames.size, 0); assert.equal(s.timers.size, 0); assert.equal(s.disconnected, true);
  assert.equal(s.window.events.size, 0); assert.equal(s.document.events.size, 0);
});


test('keyboard viewport resizing leaves unchanged map containers alone',()=>{
  const s=setup();s.frame();
  for(let i=0;i<12;i++){s.window.visualViewport.emit('resize');s.frame();}
  assert.equal(s.sizes.length,1);assert.equal(s.redraws,0);
  s.container.clientHeight=360;s.resize();s.frame();assert.equal(s.sizes.length,2);
});
