// What staff and the owner see of one conversation: its inbox tab, who holds it, and what reached the customer.
type Vars = {
  owner: string;
  takeoverFresh: boolean;
  staffRecent: boolean;
  staffSinceOwned: boolean;
  replyDue: boolean;
  questionFlag: boolean;
  waiting: boolean;
  spokeWhileHeld: boolean;
  spokeFromCancelled: boolean;
};

// staffHold and the inbox tab, as staff_handoff.qnt defines them.
const held = (v: Vars) =>
  v.staffRecent || (v.owner === "handedOff" && !v.staffSinceOwned) || (v.owner === "taken" && !v.staffSinceOwned && v.takeoverFresh);
const shownStaff = (v: Vars) => v.owner !== "bot" && held(v);
const tab = (v: Vars) =>
  (v.owner === "handedOff" && !v.staffSinceOwned) || v.questionFlag || v.replyDue ? "Needs staff" : shownStaff(v) ? "Staff handling" : "Bot answering";

export const title = "One CareHub conversation between the bot and staff";

export const state = (v: Vars): string => {
  if (v.spokeFromCancelled) return "Bot replied from a cancelled question";
  if (v.spokeWhileHeld) return "Bot wrote while staff held the chat";
  const where = tab(v);
  const who = held(v) ? (v.owner === "handedOff" ? "handed to staff" : "staff hold it") : "the bot answers";
  return `${where}, ${who}${v.waiting ? ", customer waiting" : ""}`;
};

export const group = (v: Vars): string =>
  v.spokeWhileHeld || v.spokeFromCancelled ? "broken" : tab(v) === "Needs staff" ? "needs" : held(v) ? "staff" : "bot";

export const colors = { bot: "teal", staff: "blue", needs: "yellow", broken: "tan" };

const steps: Record<string, string | null> = {
  TheCustomerWrites: "the customer writes",
  TheBotPicksUpTheMessage: "the bot picks up the message",
  TheBotAsksStaff: "the bot asks staff a question",
  TheBotHandsOff: "the bot hands the chat to staff",
  TheBotChecksBeforeSending: "the bot checks nobody took over",
  TheBotSends: "the bot sends its reply",
  StaffTakeOver: "staff press Take over",
  StaffReplyInTheInbox: "staff reply in the inbox",
  StaffReplyInSellerCenter: "staff reply in Seller Center",
  StaffEndTheChat: "staff end the chat in Seller Center",
  StaffHandBack: "staff press Hand back to bot",
  StaffAnswerTheQuestion: "staff answer the bot's question",
  TheQuestionExpires: "the question expires",
  TheWorkflowTakesTheAnswer: "the question's workflow takes the answer",
  TheAnswerTurnReadsTheChat: "the bot reads the chat for the answer",
  TheAnswerTurnChecksBeforeSending: "the bot checks nobody took over",
  TheAnswerTurnSends: "the bot sends its reply from the answer",
  StaffsPauseRunsOut: "30 minutes pass since staff wrote",
  TheTakeoverPauseRunsOut: "30 minutes pass since the takeover",
};
export const step = (action: string) => (action in steps ? steps[action] : action);
