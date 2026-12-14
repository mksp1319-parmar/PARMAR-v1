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

const { build } = require('esbuild');
Promise.all([
  build({
    entryPoints: [path.join(__dirname, 'static', 'voki-3d-entry.js')],
    bundle: true, minify: true, platform: 'browser', format: 'iife',
    target: ['es2020'], outfile: path.join(vendorDirectory, 'voki-3d.js'),
  }),
  build({
    entryPoints: [path.join(__dirname, 'static', 'home-command-hall.js')],
    bundle: true, minify: true, platform: 'browser', format: 'iife',
    target: ['es2020'], outfile: path.join(vendorDirectory, 'home-command-hall.js'),
  }),
]).catch((error) => { console.error(error); process.exitCode = 1; });
