const { test, expect } = require('@playwright/test');

test('Fabric report opens and visible content loads', async ({ page }) => {
  const reportUrl = process.env.FABRIC_REPORT_URL;
  if (!reportUrl) throw new Error('FABRIC_REPORT_URL is required');
  const timeout = Number(process.env.FABRIC_REPORT_TIMEOUT_MS || '120000');
  await page.goto(reportUrl, { waitUntil: 'domcontentloaded', timeout });
  await page.waitForTimeout(3000);
  await expect(page.locator('body')).not.toBeEmpty({ timeout });
});
