const fs = require('node:fs');
const path = require('node:path');

const artifactDirectory = path.join(__dirname, 'artifacts');
const resultsPath = path.join(artifactDirectory, 'playwright-results.json');
const screenshotDirectory = path.join(artifactDirectory, 'mobile-home-reference');
const reportPath = path.join(artifactDirectory, 'mobile-home-acceptance.md');

const lines = ['# PARMAR Mobile Home acceptance', ''];
let status = 'BLOCKED';
let expected = 0;
let passed = 0;
let failed = 0;
let skipped = 0;

if (fs.existsSync(resultsPath)) {
  const results = JSON.parse(fs.readFileSync(resultsPath, 'utf8'));
  const stats = results.stats || {};
  expected = Number(stats.expected || 0);
  failed = Number(stats.unexpected || 0);
  skipped = Number(stats.skipped || 0);
  passed = Math.max(0, expected - failed);
  status = expected > 0 && failed === 0 && skipped === 0 ? 'PASS' : 'FAIL';
}

const screenshots = ['360x800.png', '390x844.png', '420x844.png']
  .map((name) => ({
    name,
    exists: fs.existsSync(path.join(screenshotDirectory, name)),
  }));

if (status === 'PASS' && screenshots.some((item) => !item.exists)) {
  status = 'PARTIAL';
}

lines.push(`**Automated result: ${status}.**`);
lines.push('');
lines.push(`- Passed tests: ${passed}/${expected}`);
lines.push(`- Failed tests: ${failed}`);
lines.push(`- Skipped tests: ${skipped}`);
lines.push('');
lines.push('## Required viewport screenshots');
lines.push('');
lines.push('| Viewport | Screenshot artifact |');
lines.push('|---|---|');
for (const screenshot of screenshots) {
  lines.push(`| ${screenshot.name.replace('.png', '')} | ${screenshot.exists ? `\`mobile-home-reference/${screenshot.name}\`` : 'Missing'} |`);
}
lines.push('');
lines.push('Automated layout and keyboard-reachability assertions do not certify visual-design fidelity. Human review of the screenshots is still required before visual acceptance can be marked complete.');
lines.push('');
fs.mkdirSync(artifactDirectory, { recursive: true });
fs.writeFileSync(reportPath, lines.join('\n'));
if (!fs.existsSync(resultsPath)) {
  process.exitCode = 1;
}
