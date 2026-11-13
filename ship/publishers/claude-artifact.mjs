// Claude Code: its Artifact tool can only be called by the agent, so this publisher hands the call back as
// {done:false, tool:'Artifact', files, capabilities}: the page is the file_path, `files` maps each relative path the page links to its
// file, and the agent makes the call (ship/publish.mjs prints the instruction). It is never chosen by default: only when the project's
// ship.json review.publisher or SHIP_PUBLISHER names it, and ao still wins inside an Orchestrator session. Outside Claude Code
// (CLAUDECODE is not 1) the tool is not there, so it fails with a plain message and the next publisher takes the page.
export const name = 'claude-artifact';
export const applies = (env, requested) => requested === name;

/** The review page has no buttons: the owner merges on the PR. */
export const CAPABILITIES = {};

export function publish({ files, env }) {
  if (env.CLAUDECODE !== '1') throw new Error("Claude Code's Artifact tool is not available here (CLAUDECODE is not 1)");
  return { done: false, tool: 'Artifact', files, capabilities: CAPABILITIES };
}

/** What the agent must do with a done:false result. */
export const reported = (result, { page }) => `not reported: call the ${result.tool} tool with file_path ${page}, files ${JSON.stringify(result.files)}, capabilities ${JSON.stringify(result.capabilities)}; if it fails, go on`;
