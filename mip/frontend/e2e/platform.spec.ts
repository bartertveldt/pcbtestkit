import { expect, test, type Page } from '@playwright/test';
import { readFileSync } from 'node:fs';

const M = '/machines/filling-line-01';
const password = (user: string) => process.env[`MIP_${user.toUpperCase()}_PASSWORD`] ?? readFileSync(new URL(`../../secrets/users/${user}`, import.meta.url), 'utf8').trim();

async function signIn(page: Page, user: string) {
  await page.goto('/');
  await page.getByLabel('User name').fill(user);
  await page.getByLabel('Password').fill(password(user));
  await page.getByRole('button', { name: 'Sign in' }).click();
  await expect(page.getByRole('heading', { name: 'Machines' })).toBeVisible();
}
const scenario = (page: Page, componentId: string, name: string) => page.evaluate(async ([c, s]) => {
  const r = await fetch('/api/v1/machines/filling-line-01/simulation', { method: 'POST', headers: { 'X-MIP-Request': '1', 'Content-Type': 'application/json' }, body: JSON.stringify({ componentId: c, scenario: s }) });
  if (!r.ok) throw new Error(`${s}: ${r.status}`);
}, [componentId, name]);
const row = (page: Page, table: string, name: string) => page.locator('section', { has: page.getByRole('heading', { name: table, exact: true }) }).getByRole('row').filter({ hasText: name });

test('a wrong password is refused', async ({ page }) => {
  await page.goto('/');
  await page.getByLabel('User name').fill('viewer');
  await page.getByLabel('Password').fill('not the password');
  await page.getByRole('button', { name: 'Sign in' }).click();
  await expect(page.getByRole('alert')).toBeVisible();
});

test('a viewer sees state but is offered no changes', async ({ page }) => {
  await signIn(page, 'viewer');
  await page.goto(`${M}/components/drive-filler`);
  await expect(page.getByRole('heading', { name: 'Live values' })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Configure' })).toHaveCount(0);
  await expect(page.getByRole('link', { name: 'Definition' })).toHaveCount(0);
  await expect(page.getByRole('link', { name: 'Audit log' })).toHaveCount(0);
});

test('the topology is drawn from the definition and opens a component', async ({ page }) => {
  await signIn(page, 'engineer');
  await page.goto(`${M}/topology`);
  await expect(page.locator('.react-flow__node-component')).toHaveCount(11);
  await page.locator('.react-flow__node-component', { hasText: 'Conveyor drive' }).click();
  const detail = page.getByRole('article', { name: 'Conveyor drive' });
  await expect(detail.getByText('Nordwerk Drives')).toBeVisible();
  await expect(detail.getByText('Rotational speed')).toBeVisible();
  await expect(detail.getByText('Modbus TCP')).toBeVisible();
});

test('a lost sensor appears without a reload and takes a capability with it', async ({ page }) => {
  await signIn(page, 'engineer');
  for (const sensor of ['sensor-temperature', 'sensor-pressure', 'valve-filling']) await scenario(page, sensor, 'recover');
  await page.goto(M);
  await page.evaluate(() => { (window as unknown as { kept: boolean }).kept = true; });
  const sensor = row(page, 'Components', 'Product temperature sensor');
  const filling = page.getByRole('listitem').filter({ hasText: 'Closed-loop filling' });
  await expect(sensor).toContainText('Running');
  await expect(filling).not.toContainText('Not available');
  await scenario(page, 'sensor-temperature', 'disconnect');
  await expect(sensor).toContainText('Offline');
  await expect(filling).toContainText('Not available');
  await scenario(page, 'sensor-temperature', 'recover');
  await expect(sensor).toContainText('Running');
  await expect(filling).not.toContainText('Not available');
  expect(await page.evaluate(() => (window as unknown as { kept?: boolean }).kept)).toBe(true);
});

test('a configuration change is checked, sent, and confirmed by the device', async ({ page }) => {
  await signIn(page, 'engineer');
  await page.goto(`${M}/components/drive-filler`);
  const setpoint = page.getByRole('article').getByRole('row').filter({ hasText: 'Speed setpoint' });
  await expect(setpoint).toContainText('rpm');
  const target = (await setpoint.textContent())!.includes('1,200 rpm') ? 1300 : 1200;
  await page.getByRole('button', { name: 'Configure' }).click();
  const dialog = page.getByRole('dialog');
  const input = dialog.getByLabel('Speed setpoint');
  await input.fill('99999');
  await dialog.getByLabel('Reason').fill('End-to-end test');
  await dialog.getByRole('button', { name: 'Request change' }).click();
  await expect(dialog.getByText('At most 3000 rpm.').first()).toBeVisible();
  await input.fill(String(target));
  await dialog.getByRole('button', { name: 'Request change' }).click();
  await expect(dialog).toHaveCount(0);
  await expect(page.getByText('Stored in twin')).toBeVisible();
  const shown = `${target.toLocaleString('en-GB')} rpm`;
  await expect(setpoint.getByRole('cell').nth(1)).toHaveText(shown);
  await expect(page.getByText('Stored in twin')).toHaveCount(0);
});

test('a corrupt firmware image is refused by the device and audited', async ({ page }) => {
  await signIn(page, 'engineer');
  await page.goto(`${M}/firmware`);
  const drive = row(page, 'Installed firmware', 'Conveyor drive');
  await expect(drive).toBeVisible();
  test.skip((await drive.getByRole('button', { name: 'Update' }).count()) === 0, 'The conveyor drive is up to date already.');
  const installed = await drive.getByRole('cell').nth(1).textContent();
  const history = row(page, 'Update history', 'Conveyor drive');
  const earlier = await history.count();
  await scenario(page, 'drive-conveyor', 'corrupt-next-firmware');
  await drive.getByRole('button', { name: 'Update' }).click();
  await expect(page.getByRole('dialog').getByText('no firmware is flashed')).toBeVisible();
  await page.getByLabel('Reason').fill('Corrupt image test');
  await page.getByRole('button', { name: 'Request update' }).click();
  await expect(history).toHaveCount(earlier + 1);   // an earlier run may have left the same result
  const newest = history.first();
  await expect(newest).toContainText('Checksum did not match', { timeout: 30_000 });
  await expect(newest).toContainText('Failed');
  await expect(drive.getByRole('cell').nth(1)).toHaveText(installed!);
  await page.goto('/audit');
  await expect(async () => {
    await page.getByRole('button', { name: 'Refresh' }).click();
    await expect(page.getByRole('row').filter({ hasText: 'firmware.result' }).first()).toContainText('Failed', { timeout: 1000 });
  }).toPass();
});

test('a simulated update changes the reported version', async ({ page }) => {
  await signIn(page, 'engineer');
  await page.goto(`${M}/firmware`);
  await expect(row(page, 'Installed firmware', 'Main controller')).toBeVisible();
  const candidate = page.locator('section', { has: page.getByRole('heading', { name: 'Installed firmware' }) }).getByRole('row').filter({ has: page.getByRole('button', { name: 'Update' }) }).last();
  test.skip((await candidate.count()) === 0, 'Every component is up to date already.');
  const name = (await candidate.getByRole('link').textContent())!;
  const target = (await candidate.getByRole('cell').nth(3).textContent())!.match(/^\d+\.\d+\.\d+/)![0];
  await candidate.getByRole('button', { name: 'Update' }).click();
  await page.getByLabel('Reason').fill('End-to-end test');
  await page.getByRole('button', { name: 'Request update' }).click();
  await expect(row(page, 'Installed firmware', name).getByRole('cell').nth(1)).toHaveText(target, { timeout: 30_000 });
  await expect(row(page, 'Update history', name).first()).toContainText('Checksum matched');
});

test('a replaced component is noticed and can be registered', async ({ page }) => {
  await signIn(page, 'engineer');
  await page.goto(`${M}/components/valve-filling`);
  await scenario(page, 'valve-filling', 'replace-component');
  await page.getByRole('button', { name: 'Confirm replacement' }).click();
  await page.getByLabel('Reason').fill('End-to-end test');
  await page.getByRole('button', { name: 'Register this unit' }).click();
  await expect(page.getByRole('button', { name: 'Confirm replacement' })).toHaveCount(0);
});

test('the definition is checked before it is saved, and can be exported', async ({ page }) => {
  await signIn(page, 'engineer');
  await page.goto(`${M}/definition`);
  const heading = page.getByRole('heading', { name: /^Definition, version/ });
  const version = Number((await heading.textContent())!.match(/\d+/)![0]);
  const download = page.waitForEvent('download');
  await page.getByRole('link', { name: 'Export' }).click();
  expect((await download).suggestedFilename()).toMatch(/filling-line-01.*\.json$/);

  await page.getByRole('button', { name: 'Edit', exact: true }).click();
  const editor = page.getByLabel('Definition (JSON)');
  const text = await editor.inputValue();
  await editor.fill(text.replace('"parentId": "controller-01"', '"parentId": "nowhere"'));
  await page.getByRole('button', { name: 'Check' }).click();
  await expect(page.getByRole('alert')).toContainText('nowhere');
  await editor.fill(text.replace(/"location": "[^"]*"/, `"location": "Hall 2, bay ${version + 4}"`));
  await page.getByLabel('What changed').fill('Moved (end-to-end test)');
  await page.getByRole('button', { name: 'Save new version' }).click();
  await expect(heading).toHaveText(`Definition, version ${version + 1}`);
});

test('an administrator adds and disables a user', async ({ page }) => {
  await signIn(page, 'admin');
  await page.goto('/users');
  const name = `test-${Date.now()}`;
  await page.getByRole('button', { name: 'Add user' }).click();
  await page.getByLabel('User name').fill(name);
  await page.getByLabel('Password').fill('short');
  await page.getByRole('button', { name: 'Save' }).click();
  await expect(page.getByRole('alert')).toBeVisible();
  await page.getByLabel('Password').fill('a sufficiently long one');
  await page.getByRole('button', { name: 'Save' }).click();
  const user = page.getByRole('row').filter({ hasText: name });
  await user.getByRole('button', { name: 'Disable' }).click();
  await expect(user).toContainText('Disabled');
});
