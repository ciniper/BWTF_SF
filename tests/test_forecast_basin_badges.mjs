// Exercise the actual renderer: Baker's onset must not claim a discharge at OB.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';
const source = fs.readFileSync(new URL('../app/templates/forecast/page.html', import.meta.url), 'utf8');
const renderer = source.slice(source.indexOf('const RULE_BADGE ='), source.indexOf('\nconst fmtIn ='));
const ctx = vm.createContext({
  currentMode: 'live',
  BASIN_META: {westside: {name: 'Westside'}},
  ZONE_GROUPS: {ocean: ['Ocean Beach'], baker_china: ['Baker-China']},
  ZONE_GROUPS_BY_BASIN: {westside: ['Ocean Beach', 'Baker-China']},
  badge: (kind, icon, label) => `${kind}: ${label}`,
});
vm.runInContext(renderer, ctx);
const day = {live_corrections: {stage1: {westside: {rule: 'cso_onset', from: .007, to: 1}},
  groups: {'Baker-China': {rule: 'flag_hold', from: .1, to: .25}}}};
for (const rule of ['cso_onset','cso_anchor_prev_day','no_flag_downgrade']) {
  day.live_corrections.stage1.westside.rule = rule;
  for (const key of ['ocean','baker_china']) assert.equal(ctx.liveBadgesZone(day,key),'');
}
ctx.currentMode = 'check';
assert.match(ctx.liveBadgesZone(day,'baker_china'), /discharge advisory still posted here/);
day.live_corrections.stage1.westside.rule = 'cso_onset';
assert.match(ctx.liveBadgesZone(day,'ocean'), /Westside basin model adjustment/);
assert.doesNotMatch(ctx.liveBadgesZone(day,'ocean'), /discharge observed|posted here/);
console.log('PASS old rule badges remain confined to historical replay');
