#!/usr/bin/env bash
set -euo pipefail

url=${1:-"https://wbcbugfree.github.io/daily-arXiv-ai-enhanced/?json=all"}
timeout=${2:-60000}

if ! command -v node >/dev/null; then
    echo "Install Node.js to run this script." >&2
    exit 1
fi

if ! node -e "require.resolve('puppeteer')" >/dev/null 2>&1; then
    npm install puppeteer >&2
fi

# Pass the URL as data, including any quotes, ampersands and non-ASCII terms.
node - "$url" "$timeout" <<'NODE'
const puppeteer = require('puppeteer');
const [url, milliseconds] = process.argv.slice(2);
const timeout = Number(milliseconds);

(async () => {
  if (!Number.isSafeInteger(timeout) || timeout <= 0) throw new Error('Invalid timeout');
  const browser = await puppeteer.launch({headless: true});
  try {
    const page = await browser.newPage();
    await page.goto(url, {waitUntil: 'domcontentloaded', timeout});
    await page.waitForFunction(() => document.body.dataset.jsonReady === 'true' ||
      document.body.textContent.trimStart().startsWith('{'), {timeout});
    const result = JSON.parse(await page.evaluate(() => document.body.textContent));
    console.log(JSON.stringify(result));
    if (result.error) process.exitCode = 1;
  } finally {
    await browser.close();
  }
})().catch(err => {
  console.error(err.message);
  process.exitCode = 1;
});
NODE
