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

// These tests only read and calculate, and use the machine that the other tests leave alone where its state matters.
test('a viewer plays a failure through, without a 3D model and without touching the machine', async ({ page }) => {
  await signIn(page, 'viewer');
  await page.goto('/machines/pump-skid-01/explore?lens=critical');
  const first = page.getByRole('list', { name: 'Critical parts' }).getByRole('listitem').first();
  await expect(first).toContainText('Pump PLC');
  await first.getByRole('button', { name: 'Play it through' }).click();
  const result = page.getByRole('region', { name: 'Result' });
  await expect(result).toContainText(/Cooling flow.*becomes.*Not available/);
  await expect(result).toContainText('Depends on Pump PLC');

  // One of two pumps: half the flow stays.
  await page.getByRole('button', { name: 'Clear all' }).click();
  await page.getByRole('list', { name: 'Components' }).getByRole('button', { name: /Pump drive 1/ }).click();
  await page.getByText('Fails', { exact: true }).click();
  await expect(result).toContainText(/Cooling flow.*becomes.*m³\/h/);
  await expect(page.getByRole('button', { name: /^Request/ })).toHaveCount(0);
  await expect(page.getByRole('banner').or(page.locator('header')).filter({ hasText: 'Cooling Pump Skid' }).first()).toContainText('Running');
});

test('the model shows load now and earlier', async ({ page }) => {
  await signIn(page, 'operator');
  await page.goto(`${M}/explore`);
  await expect(page.locator('[data-ready="true"]')).toBeVisible({ timeout: 30_000 });
  await page.getByRole('button', { name: 'Load', exact: true }).click();
  const load = page.getByRole('list', { name: 'Load' });
  await expect(load.getByRole('button', { name: /Conveyor drive.*°C, \d+%/ })).toBeVisible();
  await page.getByLabel('Look back').focus();
  await page.keyboard.press('ArrowLeft');
  await expect(page.getByLabel('Look back')).toHaveAttribute('aria-valuetext', '5 seconds ago');
  await expect(load.getByRole('button', { name: /Conveyor drive.*°C, \d+%/ })).toBeVisible();
});

test('from an idea to a request: firmware and settings are tried first', async ({ page }) => {
  await signIn(page, 'engineer');
  await page.goto('/machines/pump-skid-01/explore?lens=what-if');
  await page.getByRole('list', { name: 'Components' }).getByRole('button', { name: /Pump drive 1/ }).click();
  await page.getByRole('radio', { name: 'As it is' }).check({ force: true });
  await page.getByLabel(/Speed limit/).fill('500');
  await expect(page.getByRole('region', { name: 'Result' })).toContainText(/Cooling flow.*becomes/);
  await page.getByRole('button', { name: 'Request these settings…' }).click();
  const dialog = page.getByRole('dialog');
  await expect(dialog.getByLabel(/Speed limit/)).toHaveValue('500');
  await expect(dialog.getByLabel('Reason')).toBeVisible();   // nothing is sent without one
  await dialog.getByRole('button', { name: 'Cancel' }).click();
  await page.getByLabel(/Speed limit/).fill('999999');
  await expect(page.getByRole('alert')).toContainText('At most');
});
