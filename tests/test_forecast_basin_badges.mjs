// Exercise the actual renderer: Baker's onset must not claim a discharge at OB.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';
const source = fs.readFileSync(new URL('../app/templates/forecast/page.html', import.meta.url), 'utf8');
const renderer = source.slice(source.indexOf('const RULE_BADGE ='), source.indexOf('\nconst fmtIn ='));
const ctx = vm.createContext({
  BASIN_META: {westside: {name: 'Westside'}},
  ZONE_GROUPS: {ocean: ['Ocean Beach'], baker_china: ['Baker-China']},
  ZONE_GROUPS_BY_BASIN: {westside: ['Ocean Beach', 'Baker-China']},
  badge: (kind, icon, label) => `${kind}: ${label}`,
});
vm.runInContext(renderer, ctx);
const day = {live_corrections: {stage1: {westside: {rule: 'cso_onset', from: .007, to: 1}},
  groups: {'Baker-China': {rule: 'flag_hold', from: .1, to: .25}}}};
let html = ctx.liveBadgesZone(day, 'ocean');
assert.match(html, /Westside basin model adjustment/);
assert.match(html, /discharge advisory in basin/);
assert.doesNotMatch(html, /discharge observed|posted here|flagged here/);
assert.match(ctx.liveBadgesZone(day, 'baker_china'), /discharge advisory still posted here/);
day.live_corrections.stage1.westside.rule = 'cso_anchor_prev_day';
html = ctx.liveBadgesZone(day, 'ocean');
assert.match(html, /Westside basin model adjustment.*advisory recorded next day/);
assert.doesNotMatch(html, /discharge observed|posted here/);
// The older fixture above has no zone breakdown. Scoped corrections must never
// show Baker's own onset or backdated adjustment on Ocean Beach.
day.live_corrections.stage1_by_zone = {ocean: {}};
for (const rule of ['cso_onset','cso_anchor_prev_day']) {
  day.live_corrections.stage1.westside.rule = rule;
  assert.equal(ctx.liveBadgesZone(day,'ocean'), '');
  assert.match(ctx.liveBadgesZone(day,'baker_china'), /Westside basin model adjustment/);
}
day.live_corrections.stage1 = {};
assert.equal(ctx.liveBadgesZone(day, 'ocean'), '');
assert.match(source, /basinRuleBadge\(key, s1\)/);
assert.doesNotMatch(source, /['"]discharge observed['"]/);
console.log('PASS basin onset, next-day anchor, local hold, and absent evidence labels');
