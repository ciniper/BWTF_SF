// With Playwright and Chromium installed, run against a local server or preview:
// node tests/today_zone_browser.cjs https://your-preview.vercel.app
const {chromium} = require('playwright');
const assert = require('node:assert/strict');

async function checkView(page, zone) {
  await page.waitForFunction(key => {
    if (!window.L || !MAP || ACTIVE !== key) return false;
    const target = key ? zoneView(key) : cityView();
    const shown = ALL_ORDERED.filter(m => MAP.hasLayer(m));
    return MAP.getZoom() === target.zoom &&
      shown.length === (key ? MARKERS[key].length : ALL_ORDERED.length) &&
      shown.every(m => (!key || m.__z.key === key) && MAP.getBounds().contains(m.getLatLng()));
  }, zone, {timeout: 5000});
  assert.equal(new URL(page.url()).searchParams.get('zone'), zone);
}

async function checkWidth(browser, width) {
  const page = await browser.newPage({viewport: {width, height: 800}});
  const open = zone => page.goto(new URL('/today?zone=' + zone, process.argv[2]).href,
    {waitUntil: 'domcontentloaded'});
  const scroll = () => page.evaluate(() => window.scrollY);
  await open('invalid');
  assert.equal(await scroll(), 0);
  for (const zone of ['baker_china', 'east', 'north', 'ocean']) {
    await open(zone);
    await checkView(page, zone);
    const map = await page.locator('#today-map').boundingBox();
    assert.ok(map.y >= 0 && map.y + map.height <= 800, 'linked map fits in viewport');
    if (width === 1200) assert.equal(await scroll(), 0);
  }
  if (width === 390) {
    await page.evaluate(() => window.scrollTo(0, 230));
    await page.reload();
    await checkView(page, 'ocean');
    assert.equal(await scroll(), 230);
    await page.goto(new URL('/today', process.argv[2]).href);
    assert.equal(await scroll(), 0);
    await page.locator('.zone[data-zone="east"]').click();
    await checkView(page, 'east');
    await page.waitForFunction(() => document.querySelector('#zones').getBoundingClientRect().top <= 21);
    const map = await page.locator('#today-map').boundingBox();
    assert.ok(map.y >= 0 && map.y + map.height <= 800);
    await page.emulateMedia({reducedMotion: 'reduce'});
    await page.evaluate(() => window.scrollBy(0, 45));
    const lower = await scroll();
    await page.locator('.zone[data-zone="ocean"]').click();
    await checkView(page, 'ocean');
    assert.equal(await scroll(), lower);
    await page.evaluate(() => window.scrollTo(0, 0));
    await page.locator('.zone[data-zone="ocean"]').click();
    await checkView(page, null);
    assert.equal(await scroll(), 0);
    await page.goBack();
    await checkView(page, 'ocean');
    assert.equal(await scroll(), 230);
  }
  await open('east&layers=labels#map');
  await page.locator('#map-reset').click();
  await checkView(page, null);
  assert.equal(new URL(page.url()).searchParams.get('layers'), 'labels');
  assert.equal(new URL(page.url()).hash, '#map');
  await page.reload({waitUntil: 'domcontentloaded'});
  await checkView(page, null);
  await page.locator('.zone[data-zone="north"]').click();
  await checkView(page, 'north');
  await page.reload({waitUntil: 'domcontentloaded'});
  await checkView(page, 'north');
  await page.close();
  console.log('Zone links, reset and reload passed at', width);
}

(async () => {
  const browser = await chromium.launch();
  try {
    for (const width of [390, 1200]) await checkWidth(browser, width);
  } finally {
    await browser.close();
  }
})();
