// One tap to the pictures in a reply (pi terminal sessions in Orchestrator).
//
// When a reply in a terminal (tui) session holds ```mermaid fences or names image files, the reply becomes one page built by
// review/markdown-page.mjs: every diagram zooms and pans and fits its box, every picture opens full size on a tap, in the reader's
// theme. The page is saved in the session's artifact folder, registered (`ao artifact add`), opened in the Browser panel
// (`ao preview`), and the reply gets the page's ao://sessions/<project>/<session>/artifacts/<path> link.
// Why: `ao render` refuses terminal sessions (SESSION_MODE_MISMATCH) and `ao preview` of a .md file shows Mermaid as code.
//
// Nothing happens in chat sessions (pi-acp), outside Orchestrator, on aborted or failed runs, or on replies with no visuals.
// A standalone session (empty project ID) has no ao:// session link, so the reply names the page's path instead; it is still
// registered and opened.

import { existsSync, statSync } from 'node:fs';
import { basename, dirname, isAbsolute, join, relative, resolve } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

import { artifactDir } from './worker-gate.mjs';

const HERE = dirname(fileURLToPath(import.meta.url));
/** The shared page builder; the extension runs from a software-factory checkout, so it sits two folders up. */
export const BUILDER = resolve(HERE, '..', '..', 'review', 'markdown-page.mjs');
export const CUSTOM_TYPE = 'ao-visuals';
export const FOLDER = 'visuals';

const MERMAID_FENCE = /^[ \t]*(`{3,}|~{3,})[ \t]*mermaid\b[^\n]*\n[\s\S]*?^[ \t]*\1[ \t]*$/gim;
const IMAGE_EXT = 'png|jpe?g|gif|webp|avif|svg';
const MARKDOWN_IMAGE = /!\[[^\]]*\]\(\s*<?([^)\s>]+)>?(?:\s+"[^"]*")?\s*\)/g;
// A path: absolute, ~/, ./, ../ or a relative path with a folder or a bare file name, ending in a picture extension.
const BARE_PATH = new RegExp(String.raw`(?<![\w/.~-])((?:~|\.{1,2})?/?[\w@%+.~-]+(?:/[\w@%+.~ -]*[\w@%+.~-])*\.(?:${IMAGE_EXT}))(?![\w/-])`, 'gi');

const textOf = (message) =>
  typeof message?.content === 'string'
    ? message.content
    : (message?.content ?? []).filter((part) => part?.type === 'text').map((part) => part.text).join('\n');

/** The text of the reply: every assistant message after the last user message, in order. */
export function replyText(messages = []) {
  let start = 0;
  messages.forEach((message, at) => { if (message?.role === 'user') start = at + 1; });
  return messages.slice(start).filter((message) => message?.role === 'assistant').map(textOf).filter(Boolean).join('\n\n');
}

const expand = (path, cwd, home) => (path.startsWith('~/') ? join(home, path.slice(2)) : isAbsolute(path) ? path : resolve(cwd, path));
const isFile = (path) => { try { return statSync(path).isFile(); } catch { return false; } };

/**
 * What a reply shows: its Mermaid diagrams and the picture files it names that exist.
 * Pictures inside a fence (code) do not count; a Markdown picture keeps its place, a bare path is shown under "Pictures".
 */
export function findVisuals(text, { cwd = process.cwd(), home = process.env.HOME ?? '' } = {}) {
  const diagrams = [...text.matchAll(MERMAID_FENCE)].length;
  // Fences and inline code hide bare paths only from the picture list; a path in `code` is still a picture the reply names.
  const prose = text.replace(/^[ \t]*(`{3,}|~{3,})[^\n]*\n[\s\S]*?^[ \t]*\1[ \t]*$/gm, '');
  const embedded = new Set();
  for (const match of prose.matchAll(MARKDOWN_IMAGE)) {
    if (/^[a-z][\w+.-]*:/i.test(match[1]) && !match[1].startsWith('file:')) continue;
    const path = expand(decodeURI(match[1].replace(/^file:\/\//, '')), cwd, home);
    if (isFile(path)) embedded.add(path);
  }
  const named = [];
  const withoutEmbeds = prose.replace(MARKDOWN_IMAGE, ' ').replace(/\]\([^)]*\)/g, ' ').replace(/(?:https?|ao|file):\/\/\S+/g, ' ');
  for (const match of withoutEmbeds.matchAll(BARE_PATH)) {
    const path = expand(match[1], cwd, home);
    if (isFile(path) && !embedded.has(path) && !named.includes(path)) named.push(path);
  }
  return { diagrams, embedded: [...embedded], named, any: diagrams > 0 || embedded.size > 0 || named.length > 0 };
}

/** The page's Markdown: the reply as written, its Markdown pictures resolved, then every other picture it names. */
export function pageMarkdown(text, visuals, { cwd = process.cwd(), home = process.env.HOME ?? '' } = {}) {
  let markdown = text.replace(MARKDOWN_IMAGE, (whole, src) => {
    if (/^[a-z][\w+.-]*:/i.test(src) && !src.startsWith('file:')) return whole;
    const path = expand(decodeURI(src.replace(/^file:\/\//, '')), cwd, home);
    return isFile(path) ? whole.replace(src, encodeURI(path)) : whole;
  });
  if (visuals.named.length) {
    markdown += `\n\n## Pictures\n\n${visuals.named.map((path) => `![${basename(path)}](${encodeURI(path)})\n\n\`${path}\``).join('\n\n')}\n`;
  }
  return markdown;
}

const slug = (text) => {
  const words = text.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '');
  return (words.length <= 40 ? words : words.slice(0, 41).replace(/-[^-]*$/, '')) || 'reply';
};
const stamp = (date) => date.toISOString().replace(/\D/g, '').slice(0, 14);

/** ao://sessions/<project>/<session>/artifacts/<path>, each segment percent-encoded; undefined without a project. */
export function artifactLink(project, session, path) {
  if (!project || !session) return undefined;
  return `ao://sessions/${encodeURIComponent(project)}/${encodeURIComponent(session)}/artifacts/${path.split('/').map(encodeURIComponent).join('/')}`;
}

async function projectOf(exec, session, env) {
  if (env.AO_PROJECT_ID !== undefined) return env.AO_PROJECT_ID;
  try {
    const result = await exec('ao', ['session', 'get', session, '--json'], { timeout: 10_000 });
    const payload = JSON.parse(result.stdout);
    return (payload.session ?? payload).projectId ?? '';
  } catch {
    return '';
  }
}

/**
 * Builds, saves, registers and opens the page for one reply. Returns { page, link, note } or undefined when the reply shows nothing.
 * `exec(cmd, args, options)` is pi.exec; `builder` is review/markdown-page.mjs's module.
 */
export async function publishVisuals({ text, cwd, env = process.env, exec, builder, now = new Date() }) {
  const home = env.HOME ?? '';
  const visuals = findVisuals(text, { cwd, home });
  if (!visuals.any) return undefined;
  const folder = artifactDir(env);
  if (!folder) return undefined;
  const markdown = pageMarkdown(text, visuals, { cwd, home });
  const heading = (markdown.match(/^#\s+(.+)$/m) ?? [])[1];
  const prose = text.replace(/^[ \t]*(`{3,}|~{3,})[^\n]*\n[\s\S]*?^[ \t]*\1[ \t]*$/gm, '');
  const name = `${stamp(now)}-${slug(heading ?? (prose.match(/[A-Za-z][^\n]{0,60}/) ?? ['reply'])[0])}.html`;
  const out = join(folder, FOLDER, name);
  const { writeMarkdownPage } = builder;
  const written = writeMarkdownPage({ markdown, out, base: cwd, title: heading || `Reply, ${now.toISOString().slice(0, 16).replace('T', ' ')}` });
  const path = relative(folder, out).split('\\').join('/');
  const problems = [];
  const run = async (args) => {
    try {
      const result = await exec('ao', args, { timeout: 20_000 });
      if (result.code !== 0) problems.push(`ao ${args[0]} ${basename(args[1])}: ${(result.stderr || result.stdout || `exit ${result.code}`).trim().split('\n')[0]}`);
    } catch (error) {
      problems.push(`ao ${args[0]}: ${error.message ?? error}`);
    }
  };
  await run(['artifact', 'add', out]);
  await run(['preview', out]);
  const link = artifactLink(await projectOf(exec, env.AO_SESSION_ID, env), env.AO_SESSION_ID, path);
  const what = [visuals.diagrams && `${visuals.diagrams} diagram${visuals.diagrams === 1 ? '' : 's'}`, written.images.length && `${written.images.length} picture${written.images.length === 1 ? '' : 's'}`].filter(Boolean).join(', ');
  const lines = [`Visuals (${what}): ${link ?? out}`];
  if (!link) lines.push(`Saved as this session's artifact ${path}${problems.some((p) => p.startsWith('ao preview')) ? '' : ' and opened in the Browser panel'}.`);
  for (const problem of problems) lines.push(problem);
  return { page: out, path, link, what, problems, note: lines.join('\n'), missing: written.missing };
}

let builderModule;
const loadBuilder = async () => (builderModule ??= await import(pathToFileURL(BUILDER).href));

/** Registers the agent_before_settle handler. Terminal sessions in Orchestrator only. */
export function installVisuals(pi, { env = process.env, builder } = {}) {
  pi.on('agent_before_settle', async (event, ctx) => {
    if (ctx?.mode !== 'tui' || !env.AO_SESSION_ID || event?.outcome !== 'completed') return undefined;
    const text = replyText(event.context?.contextMessages ?? []);
    if (!text) return undefined;
    let result;
    try {
      if (!findVisuals(text, { cwd: ctx.cwd, home: env.HOME ?? '' }).any) return undefined;
      result = await publishVisuals({ text, cwd: ctx.cwd ?? process.cwd(), env, exec: (cmd, args, options) => pi.exec(cmd, args, options), builder: builder ?? (await loadBuilder()) });
    } catch (error) {
      ctx.ui?.notify?.(`Visuals page not built: ${error.message ?? error}`, 'warning');
      return undefined;
    }
    if (!result) return undefined;
    return {
      entries: [...(event.entries ?? []), { type: 'custom_message', customType: CUSTOM_TYPE, content: result.note, display: true, details: { page: result.page, link: result.link } }],
    };
  });
}
