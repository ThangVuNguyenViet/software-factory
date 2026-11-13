// The merged chart's view (flow-promises step 5), used only by merge-chart.mjs; the check runs on view.mts.
// A chart state marked as breaking a promise holds only model states that break it: P1, P2 and P4 are kept as flags once they
// happen, so their labels hold every state after the break; P3 and P5 get labels drawn from their exact conditions. Every other
// state takes the check's label with "customer waiting" folded in, and a handoff and a takeover both read "staff hold it".
import * as check from "./view.mts";

type Vars = Parameters<typeof check.state>[0] & {
  claimed: boolean;
  turn: string;
  answerTurn: string;
  answerSaved: boolean;
  heldAfterHandBack: boolean;
};

export const title = check.title;

const held = (v: Vars) =>
  v.staffRecent || (v.owner === "handedOff" && !v.staffSinceOwned) || (v.owner === "taken" && !v.staffSinceOwned && v.takeoverFresh);
const shownStaff = (v: Vars) => v.owner !== "bot" && held(v);
const needsStaff = (v: Vars) => (v.owner === "handedOff" && !v.staffSinceOwned) || v.questionFlag || v.replyDue;

export const state = (v: Vars): string => {
  if (v.spokeFromCancelled || v.spokeWhileHeld) return check.state(v);
  if (v.heldAfterHandBack) return "Bot left the customer to staff after Hand back";
  const idle = v.turn === "idle" && v.answerTurn === "idle" && !v.answerSaved;
  if (v.waiting && v.claimed && idle && !needsStaff(v) && !shownStaff(v)) return "Bot answering, customer left unanswered";
  if (v.replyDue && !shownStaff(v)) return "Needs staff, reply due, the bot answers";
  return check.state(v).replace(", customer waiting", "").replace("handed to staff", "staff hold it");
};

export const group = (v: Vars): string =>
  ["Bot left the customer to staff after Hand back", "Bot answering, customer left unanswered", "Needs staff, reply due, the bot answers"].includes(
    state(v),
  )
    ? "broken"
    : check.group(v);
export const colors = check.colors;

// Hidden from the merged chart (every step of each, so no arrow narrows): time passing and the question's own life. The check's chart
// and report keep them.
const hidden = new Set(["StaffsPauseRunsOut", "TheTakeoverPauseRunsOut", "TheQuestionExpires", "TheWorkflowTakesTheAnswer", "TheBotChecksBeforeSending",
  "TheAnswerTurnChecksBeforeSending"]);
// The bot's turn on a staff answer shares the arrows of its turn on a customer message.
const same: Record<string, string> = {
  TheAnswerTurnReadsTheChat: "the bot picks up the message",
  TheAnswerTurnChecksBeforeSending: "the bot checks nobody took over",
  TheAnswerTurnSends: "the bot sends its reply",
};
export const step = (action: string) => (hidden.has(action) ? null : same[action] ?? check.step(action));
