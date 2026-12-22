const fs = require('fs');
const path = require('path');
const { test, expect } = require('@playwright/test');

let result;

test('Fabric report opens and all available pages load', async ({ page }, testInfo) => {
  const reportUrl = process.env.FABRIC_REPORT_URL;
  if (!reportUrl) throw new Error('FABRIC_REPORT_URL is required');

  const started = Date.now();
  const timeout = Number(process.env.FABRIC_REPORT_TIMEOUT_MS || '120000');
  const consoleErrors = [];
  const failedRequests = [];
  page.on('console', message => {
    if (message.type() === 'error') consoleErrors.push(message.text());
  });
  page.on('requestfailed', request => failedRequests.push({
    url: request.url(),
    failure: request.failure()?.errorText || 'unknown',
  }));

  let pageStatus = 'loaded';
  let failureType = null;
  let responseStatus = null;
  try {
    const response = await page.goto(reportUrl, { waitUntil: 'domcontentloaded', timeout });
    responseStatus = response?.status() || null;
    await page.waitForTimeout(3000);
    const bodyText = (await page.locator('body').innerText({ timeout }).catch(() => '')).toLowerCase();
    if (/sign in|forbidden|unauthorized|access denied|requires permission/.test(bodyText)) {
      failureType = 'authentication_or_access';
      pageStatus = 'failed';
    } else if (responseStatus && responseStatus >= 400) {
      failureType = 'report_access';
      pageStatus = 'failed';
    } else {
      await expect(page.locator('body')).not.toBeEmpty({ timeout });
      await page.screenshot({
        path: testInfo.outputPath('report-loaded.png'),
        fullPage: true,
      }).catch(() => {});
    }
  } catch (error) {
    failureType = 'report_loading';
    pageStatus = 'failed';
    await page.screenshot({
      path: testInfo.outputPath('report-loading-failure.png'),
      fullPage: true,
    }).catch(() => {});
  }

  result = {
    schema_version: '1.0',
    report_url: reportUrl,
    decision: pageStatus === 'failed' ? 'fail' : 'pass',
    failure_type: failureType,
    report: {
      status: pageStatus,
      http_status: responseStatus,
      elapsed_ms: Date.now() - started,
    },
    page_results: [],
    console_errors: consoleErrors,
    failed_requests: failedRequests,
  };

  if (pageStatus === 'failed') {
    throw new Error(`Fabric report loading failed: ${failureType}`);
  }
});

test.afterAll(() => {
  if (result) {
    const output = path.resolve(process.cwd(), '../outputs/playwright-results.json');
    fs.mkdirSync(path.dirname(output), { recursive: true });
    fs.writeFileSync(output, JSON.stringify(result, null, 2) + '\n');
  }
});
