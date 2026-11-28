const fs = require('node:fs');
const path = require('node:path');

const vendorDirectory = path.join(__dirname, 'static', 'vendor');
const markdownItDirectory = path.dirname(require.resolve('markdown-it'));
const domPurifyDirectory = path.dirname(require.resolve('dompurify'));

fs.mkdirSync(vendorDirectory, { recursive: true });
fs.copyFileSync(
  path.join(markdownItDirectory, 'browser', 'markdown-it.umd.min.js'),
  path.join(vendorDirectory, 'markdown-it.min.js'),
);
fs.copyFileSync(
  path.join(domPurifyDirectory, 'purify.min.js'),
  path.join(vendorDirectory, 'purify.min.js'),
);
