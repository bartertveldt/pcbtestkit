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
const model = (page: Page) => expect(page.locator('[data-ready="true"]')).toBeVisible({ timeout: 30_000 });
const triangle = (x: number) => ({ name: 'guard.stl', mimeType: 'model/stl', buffer: Buffer.from(`solid guard\nfacet normal 0 0 1\nouter loop\nvertex 0 0 0\nvertex ${x} 0 0\nvertex 0 ${x} 0\nendloop\nendfacet\nendsolid guard\n`) });

test('a STEP assembly is shown, and its parts are the components', async ({ page }) => {
  await signIn(page, 'engineer');
  await page.goto(`${M}/files`);
  await page.getByRole('link', { name: 'Machine assembly' }).click();
  await model(page);
  const parts = page.getByRole('list', { name: 'Parts' });
  await expect(parts.getByRole('button', { name: /Conveyor drive/ })).toContainText('Conveyor drive:');   // matched by name

  const relay = parts.getByRole('button', { name: /SR3_DIN/ });
  await relay.click();
  const choice = page.getByLabel('This part is');
  await choice.selectOption('safety-01');
  await expect(page.getByRole('region', { name: 'Selected part' }).getByRole('link')).toHaveAttribute('href', `${M}/components/safety-01`);
  await choice.selectOption('auto');
  await expect(page.getByRole('region', { name: 'Selected part' }).getByRole('link')).toHaveCount(0);
});

test('a KiCad project is shown with its board, schematic, parts and checks', async ({ page }) => {
  await signIn(page, 'operator');
  await page.goto(`${M}/files`);
  await page.getByRole('link', { name: 'Sensor electronics' }).click();
  const picture = page.getByRole('tabpanel').getByRole('img');
  await expect(picture).toBeVisible({ timeout: 30_000 });
  for (const tab of ['Board', 'Schematic']) {
    await page.getByRole('tab', { name: tab }).click();
    await expect.poll(() => picture.evaluate((i: HTMLImageElement) => i.naturalWidth)).toBeGreaterThan(0);
  }
  await page.getByRole('tab', { name: '3D' }).click();
  await model(page);
  await page.getByRole('tab', { name: 'Parts list' }).click();
  await expect(page.getByRole('row').filter({ hasText: 'STM32G031K8U6' })).toBeVisible();
  await page.getByRole('tab', { name: /Checks/ }).click();
  await expect(page.getByRole('heading', { name: /design rules/ })).toBeVisible();
  await expect(page.getByRole('button', { name: 'New version' })).toHaveCount(0);   // an operator only looks
});

test('an engineer adds a file, a new version, and deletes it', async ({ page }) => {
  await signIn(page, 'engineer');
  await page.goto(`${M}/files`);
  const title = `Guard ${Date.now()}`;
  await page.getByRole('button', { name: 'Add file' }).click();
  await page.getByLabel('File', { exact: true }).setInputFiles(triangle(10));
  await page.getByLabel('Title').fill(title);
  await page.getByRole('dialog').getByLabel('Belongs to').selectOption('drive-conveyor');
  await page.getByLabel('Hardware revision').fill('Z9');
  await page.getByLabel('Comment').fill('First (end-to-end test)');
  await page.getByRole('button', { name: 'Upload', exact: true }).click();
  await expect(page.getByRole('heading', { name: title })).toBeVisible();
  await expect(page.getByText(/This file is for revision Z9/)).toBeVisible();
  await model(page);

  await page.getByRole('button', { name: 'New version' }).click();
  await page.getByLabel('File', { exact: true }).setInputFiles(triangle(20));
  await page.getByLabel('Comment').fill('Second (end-to-end test)');
  await page.getByRole('button', { name: 'Upload', exact: true }).click();
  await expect(page.getByRole('row').filter({ hasText: 'Second (end-to-end test)' })).toBeVisible();
  await page.getByRole('button', { name: 'Show' }).click();
  await expect(page.getByText('You are looking at version 1.')).toBeVisible();
  const download = page.waitForEvent('download');
  await page.getByRole('link', { name: 'Download version 1' }).click();
  expect((await download).suggestedFilename()).toBe('guard.stl');

  await page.getByRole('button', { name: 'Change', exact: true }).click();
  await page.getByRole('button', { name: 'Delete…' }).click();
  await page.getByRole('button', { name: 'Delete the file' }).click();
  await expect(page.getByRole('heading', { name: /CAD models/ })).toBeVisible();
  await expect(page.getByRole('link', { name: title })).toHaveCount(0);
});

test('from a fault on the machine to the suspect part on the board', async ({ page }) => {
  await signIn(page, 'operator');
  await page.goto(`${M}/components/sensor-pressure`);
  await expect(page.getByText(/Serial number .* passed on/).or(page.getByText(/no production test on file/))).toBeVisible();
  await page.getByRole('link', { name: 'Find a fault on the circuit board' }).click();
  await model(page);
  const result = page.getByRole('region', { name: 'Result' });
  await expect(result).toContainText('Start with the supply, VIN_12V');
  await page.getByLabel('Measured at VIN_12V, in volts').fill('12,1');   // a decimal comma is fine too
  await expect(result).toContainText('Next: +5V');
  await page.getByLabel('Measured at +5V, in volts').fill('0.2');
  await expect(result).toContainText('suspect U1');
  await expect(page.getByText(/electrolytic capacitor.* heat source/)).toBeVisible();
  const note = `End-to-end test ${Date.now()}`;
  await page.getByLabel('Note').fill(note);
  await page.getByRole('button', { name: 'Save with this unit' }).click();
  await expect(page.getByRole('listitem').filter({ hasText: note })).toContainText('failed');
});
