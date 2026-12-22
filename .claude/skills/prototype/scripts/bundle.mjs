#!/usr/bin/env node
// Bundles one page of a Vite app into a folder that opens anywhere, such as a Claude artifact.
// node bundle.mjs <app folder> <page, relative to it> <new out folder> ["query the page starts with"]
import { existsSync, readFileSync, readdirSync, rmSync, writeFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import { join, resolve } from 'node:path';
import { pathToFileURL } from 'node:url';

const [app, page, out, query = ''] = process.argv.slice(2);
if (!app || !page || !out) throw new Error('usage: bundle.mjs <app folder> <page> <new out folder> ["query"]');
const root = resolve(app), folder = resolve(out);
if (existsSync(folder) && readdirSync(folder).length) throw new Error(`${folder} is not empty`);

const { build } = await import(pathToFileURL(createRequire(join(root, 'package.json')).resolve('vite')).href);
await build({
  root, base: './', logLevel: 'warn',
  build: {
    target: 'esnext', outDir: folder, copyPublicDir: false, assetsInlineLimit: 1e8, cssCodeSplit: false,
    rollupOptions: { input: join(root, page), output: { inlineDynamicImports: true } },
  },
});

// Vite keeps the page's own folder; an artifact starts at index.html. An artifact's address has no query, so the page sets it.
const built = join(folder, page);
const start = query ? `<script>history.replaceState(null, '', ${JSON.stringify('?' + query).replaceAll('<', '\\u003c')})</script>` : '';
const html = readFileSync(built, 'utf8').replaceAll('../'.repeat(page.split('/').length - 1) + 'assets/', './assets/').replace('<head>', () => '<head>' + start);
rmSync(join(folder, page.split('/')[0]), { recursive: true });
writeFileSync(join(folder, 'index.html'), html);
console.log(join(folder, 'index.html'));
