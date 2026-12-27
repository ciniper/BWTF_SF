import {test} from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import vm from 'node:vm';

const board = readFileSync(new URL('../app/templates/_today_board.html', import.meta.url), 'utf8');
const init = board.slice(board.indexOf('function initLayers()'), board.indexOf('window.addEventListener("DOMContentLoaded", initMap)'));
const zones = ['ocean', 'baker_china', 'north', 'east'];

function openToday(search) {
  const actions = [];
  const button = {classList: {toggle() {}}, addEventListener() {}, setAttribute() {}};
  vm.runInNewContext(init + '\ninitLayers();', {
    URLSearchParams, location: {search},
    MARKERS: Object.fromEntries(zones.map(key => [key, [{}]])),
    focusZone: key => actions.push(key),
    $: () => button,
    document: {querySelectorAll: () => [], querySelector: () => button},
    MutationObserver: class { observe() {} },
    LAYER: {labels: {}},
    setLayer: key => actions.push(key),
    setCity: on => actions.push(on),
  });
  return actions;
}

test('Today opens each linked zone once and honors existing layer options', () => {
  for (const zone of zones) assert.deepEqual(openToday('?zone=' + zone), [zone]);
  assert.deepEqual(openToday('?layers=labels&zone=east&city=0'), ['east', false, 'labels']);
});

test('Missing and unknown zone keys leave the whole city visible', () => {
  for (const query of ['', '?zone=', '?zone=missing', '?zone=constructor', '?zone=__proto__'])
    assert.deepEqual(openToday(query), []);
  assert.deepEqual(openToday('?zone=unknown&layers=labels'), ['labels']);
});
