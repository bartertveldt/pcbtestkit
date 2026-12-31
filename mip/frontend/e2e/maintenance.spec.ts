import { expect, test, type Page } from '@playwright/test';
import { readFileSync } from 'node:fs';

const M = '/machines/pump-skid-01';
const password = (user: string) => process.env[`MIP_${user.toUpperCase()}_PASSWORD`] ?? readFileSync(new URL(`../../secrets/users/${user}`, import.meta.url), 'utf8').trim();
async function signIn(page: Page, user: string) {
  await page.goto('/');
  await page.getByLabel('User name').fill(user);
  await page.getByLabel('Password').fill(password(user));
  await page.getByRole('button', { name: 'Sign in' }).click();
  await expect(page.getByRole('heading', { name: 'Machines' })).toBeVisible();
}

// The last test records work, which starts a forecast again: like the platform tests, these need a fresh installation.
test('a viewer sees what is coming, from the machines to the reason, and cannot record work', async ({ page }) => {
  await signIn(page, 'viewer');
  await page.getByRole('row', { name: /Filling Line 1/ }).getByRole('link', { name: /days|today|tomorrow/ }).click();
  await expect(page.getByText(/Plan a stop before .*: \d jobs/)).toBeVisible();
  await expect(page.getByText(/Rises .* °C a day/)).toBeVisible();
  await expect(page.getByText('It trips at 90 °C')).toBeVisible();
  await expect(page.getByText(/past weeks of this machine are simulated/)).toBeVisible();
  await expect(page.getByRole('button', { name: 'Record work done…' })).toHaveCount(0);
  const status = await page.evaluate(async () => (await fetch('/api/v1/machines/pump-skid-01/components/pump-drive-02/maintenance', { method: 'POST', headers: { 'X-MIP-Request': '1', 'Content-Type': 'application/json' }, body: JSON.stringify({ taskId: 'grease-bearings' }) })).status);
  expect(status).toBe(403);
});

test('looking ahead shows what stops if nobody does anything', async ({ page }) => {
  await signIn(page, 'viewer');
  await page.goto('/machines/filling-line-01/explore?lens=ahead&day=45');
  await expect(page.getByText(/On .* the machine can do this/)).toBeVisible();
  await expect(page.getByText('What stops')).toBeVisible();
  await expect(page.getByText(/Line throughput/).first()).toBeVisible();
  await page.getByRole('button', { name: 'Back to today' }).click();
  await expect(page.getByText('What stops')).toHaveCount(0);
});

test('recorded work starts the forecast again, shows its effect and is audited', async ({ page }) => {
  test.setTimeout(150_000);
  await signIn(page, 'operator');
  await page.goto(`${M}/maintenance`);
  await expect(page.getByRole('heading', { name: /Pump drive 2: Grease the pump bearings/ })).toBeVisible();
  await page.getByRole('button', { name: 'Record work done…' }).click();
  await page.getByLabel('Note').fill('Bearings were dry');
  await page.getByRole('button', { name: 'Record work', exact: true }).click();
  await expect(page.getByText(/Bearings were dry/)).toBeVisible();
  await expect(page.getByRole('heading', { name: /Grease the pump bearings/ })).toHaveCount(0);
  await expect(page.getByText(/It helped/)).toBeVisible({ timeout: 110_000 });   // half a minute to settle, then measurements

  await page.context().clearCookies();
  await signIn(page, 'admin');
  await page.goto('/audit');
  await expect(page.getByText(/maintenance/i).first()).toBeVisible();
});
