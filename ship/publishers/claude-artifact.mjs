// Claude Code (a Claude Code Project thread or any Claude Code session): its Artifact tool can only be called by the agent, so this
// publisher hands the call back as {done:false, tool:'Artifact', file_path, files, capabilities}: the page is the file_path, `files`
// maps each relative path the page links to its file. The agent makes exactly that call and passes the link it gets to
// `bin/ship publish --record`, which writes it into the PR (owner, 2026-11-13: every PR for review links its published page).
// Chosen whenever CLAUDECODE is 1 (owner, 2026-11-13; it was opt-in while AO was the board, which left Claude Code workers publishing
// by hand), unless a project or SHIP_PUBLISHER asks for another publisher. Inside an AO session ao still wins: it publishes itself.
export const name = 'claude-artifact';
export const applies = (env, requested = '') => requested === name || (env.CLAUDECODE === '1' && !requested);

/** The review page has no buttons: the owner merges on the PR. */
export const CAPABILITIES = {};

export function publish({ page, files, env }) {
  if (env.CLAUDECODE !== '1') throw new Error("Claude Code's Artifact tool is not available here (CLAUDECODE is not 1)");
  return { done: false, tool: 'Artifact', file_path: page, files, capabilities: CAPABILITIES };
}

/** What the agent must do with a done:false result. */
export const reported = (result, { page }) => `not reported: call the ${result.tool} tool with file_path ${page}, files ${JSON.stringify(result.files)}, capabilities ${JSON.stringify(result.capabilities)}; if it fails, go on`;
