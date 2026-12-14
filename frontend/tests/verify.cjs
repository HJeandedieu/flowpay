// Checks the public site's user-visible behavior; never contacts the Django/payment API.
const { chromium } = require('@playwright/test');
const { spawn } = require('node:child_process');
const { once } = require('node:events');
const { mkdir, writeFile } = require('node:fs/promises');
const path = require('node:path');
const assert = require('node:assert/strict');

(async () => {
  const root = path.resolve(__dirname, '..');
  const output = path.resolve(root, '../.local/landing-checks');
  await mkdir(output, { recursive: true });
  const server = spawn(process.execPath, ['server.mjs'], { cwd: root, env: { ...process.env, PORT: '0' }, windowsHide: true });
  let browser;
  try {
    const [chunk] = await once(server.stdout, 'data');
    const base = chunk.toString().match(/http:\/\/127\.0\.0\.1:\d+/)?.[0];
    assert.ok(base, 'Preview server must announce its local URL');
    browser = await chromium.launch({ channel: 'chrome', headless: true });
    const errors = [];
    const page = await browser.newPage({ viewport: { width: 1440, height: 1000 }, reducedMotion: 'reduce' });
    page.on('pageerror', error => errors.push(error.message));
    page.on('response', response => { if (response.status() >= 400) errors.push(`${response.status()} ${response.url()}`); });
    await page.goto(base, { waitUntil: 'networkidle' });
    await page.evaluate(() => document.fonts.ready);
    assert.equal(await page.locator('h1').count(), 1);
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
    await page.screenshot({ path: path.join(output, 'desktop.png') });

    await page.getByRole('tab', { name: 'For utilities', exact: true }).click();
    assert.equal(await page.locator('#utility-panel').isVisible(), true);
    assert.equal(await page.locator('#household-panel').isVisible(), false);
    await page.getByRole('tab', { name: 'For utilities', exact: true }).press('ArrowLeft');
    assert.equal(await page.locator('#household-panel').isVisible(), true);
    await page.getByRole('button', { name: 'Buy water', exact: true }).click();
    assert.equal((await page.locator('#demo-balance').innerText()).trim(), '4.5 L');
    await page.getByRole('button', { name: 'Simulate a 500 RWF payment', exact: true }).click();
    assert.equal((await page.locator('#demo-balance').innerText()).trim(), '4.5 L', 'Payment must not apply credit');
    assert.match(await page.locator('#demo-message').innerText(), /pending device confirmation/);
    await page.getByRole('button', { name: 'Simulate device confirmation', exact: true }).click();
    assert.equal((await page.locator('#demo-balance').innerText()).trim(), '9.5 L');
    await page.keyboard.press('Escape');
    assert.equal(await page.locator('#demo-dialog').isVisible(), false);
    await page.locator('summary').filter({ hasText: 'Can I use CashWater today?' }).click();
    assert.match(await page.locator('details[open]').innerText(), /school prototype/);
    await page.screenshot({ path: path.join(output, 'desktop-full.png'), fullPage: true });

    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto(base, { waitUntil: 'networkidle' });
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
    await page.screenshot({ path: path.join(output, 'mobile.png') });
    await page.getByRole('button', { name: 'Open navigation', exact: true }).click();
    await page.locator('#mobile-nav').getByRole('link', { name: 'The experience', exact: true }).click();
    assert.equal(await page.locator('#mobile-nav').isVisible(), false);
    await page.getByRole('button', { name: 'Take a closer look', exact: true }).click();
    assert.equal(await page.locator('#demo-dialog').isVisible(), true);
    assert.equal(await page.evaluate(() => document.querySelector('dialog[open]').getBoundingClientRect().right <= innerWidth), true);
    await page.keyboard.press('Escape');
    await page.screenshot({ path: path.join(output, 'mobile-full.png'), fullPage: true });
    for (const width of [320, 768, 1024, 1920]) {
      await page.setViewportSize({ width, height: 900 });
      assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true, `No horizontal overflow at ${width}px`);
    }
    assert.deepEqual(errors, [], 'No missing assets or JavaScript errors');
    const blocked = await page.request.get(base + '/.env');
    assert.equal(blocked.status(), 404, 'Preview cannot serve the backend environment');
    await writeFile(path.join(output, 'results.json'), JSON.stringify({ passed: true, checks: ['desktop/mobile rendering', 'assets and JavaScript', 'audience tabs and keyboard switching', 'pending vs applied credit', 'dialog Escape', 'FAQ/prototype messaging', 'mobile navigation', '320–1920px overflow', 'environment file inaccessible'] }, null, 2));
    console.log('Landing-page browser checks passed. Screenshots: .local/landing-checks');
  } finally {
    if (browser) await browser.close();
    server.kill();
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
