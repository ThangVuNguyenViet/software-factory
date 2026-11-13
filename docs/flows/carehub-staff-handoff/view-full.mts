// The merged chart's view (flow-promises step 5): the check's view, with "customer waiting" folded in everywhere except where it
// breaks P3 and P4, and the bot's two kinds of turn drawn as one. Used only by merge-chart.mjs; the check runs on view.mts.
import * as check from "./view.mts";

type Vars = Parameters<typeof check.state>[0];

export const title = check.title;

export const state = (v: Vars): string => {
  const label = check.state(v);
  if (label === "Bot answering, staff hold it, customer waiting") return "Bot answering while staff hold it, customer unanswered";
  return label.replace(", customer waiting", "").replace("handed to staff", "staff hold it");
};

export const group = check.group;
export const colors = check.colors;

// Hidden from the merged chart (every step of each, so no arrow narrows): time passing and the question's own life. The check's chart
// and report keep them.
const hidden = new Set(["StaffsPauseRunsOut", "TheTakeoverPauseRunsOut", "TheQuestionExpires", "TheWorkflowTakesTheAnswer", "TheBotChecksBeforeSending",
  "TheAnswerTurnChecksBeforeSending"]);
const same: Record<string, string> = {
  TheAnswerTurnReadsTheChat: "the bot picks up the message",
  TheAnswerTurnChecksBeforeSending: "the bot checks nobody took over",
  TheAnswerTurnSends: "the bot sends its reply",
};
export const step = (action: string) => (hidden.has(action) ? null : same[action] ?? check.step(action));
