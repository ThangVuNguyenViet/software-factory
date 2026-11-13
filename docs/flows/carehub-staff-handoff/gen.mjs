// Generates docs/flows/carehub-staff-handoff/staff_handoff.qnt: each action names only what it changes; every other variable is kept.
import fs from "node:fs";

if (!process.argv[2]) {
  console.error("Usage: node gen.mjs staff_handoff.qnt <hackathon sha>");
  process.exit(2);
}

const vars = [
  ["channel", "str", "Where the chat is: \"tiktok\" (Seller Center and the TikTok app also reach the customer) or \"web\" (the web chat and the server API)."],
  ["owner", "str", "conversations.ownership and owner_staff_id: \"bot\", \"taken\" (staff took it over in the inbox) or \"handedOff\" (the bot's handoff_to_staff)."],
  ["takeoverFresh", "bool", "Less than the owner's pause (30 minutes) has passed since the inbox takeover."],
  ["staffRecent", "bool", "Staff's newest platform message is less than the pause old and is not End chat (staffActive)."],
  ["staffSinceOwned", "bool", "Staff wrote (or ended the chat) after owned_since."],
  ["replyDue", "bool", "The bot's newest handoff has no staff message after it (staffReplyDueAt)."],
  ["question", "str", "The bot's question to staff: \"none\", \"open\", \"answered\", \"expired\" or \"cancelled\"."],
  ["questionFlag", "bool", "conversations.attention is STAFF_QUESTION."],
  ["answerSaved", "bool", "Staff saved an answer that the question's workflow has not taken yet."],
  ["waiting", "bool", "The customer's newest message has no reply from the bot or staff."],
  ["claimed", "bool", "handled_message_id is that message: the bot has claimed it and will not read it again."],
  ["turn", "str", "The bot's turn on a customer message: \"idle\", \"thinking\" (the model runs) or \"sending\" (past the takeover checks)."],
  ["turnHandedOff", "bool", "That turn called handoff_to_staff."],
  ["turnStaffSpoke", "bool", "Staff wrote to the customer while that turn ran."],
  ["answerTurn", "str", "The bot's turn on a staff answer: \"idle\", \"reading\", \"thinking\" or \"sending\"."],
  ["answerFromCancelled", "bool", "That turn answers a question that was cancelled after staff answered it."],
  ["answerStaffSpoke", "bool", "Staff wrote to the customer while that turn ran."],
  ["handedBack", "bool", "Staff pressed Hand back to bot and nobody wrote to the customer since."],
  ["writes", "int", "Customer messages so far (bounded so TLC ends)."],
  ["asked", "bool", "The bot has asked its one question (bounded so TLC ends)."],
  ["spokeWhileHeld", "bool", "The bot sent a message while staff held the chat (not its own handoff message)."],
  ["spokeFromCancelled", "bool", "The bot replied from the answer to a cancelled question."],
  ["heldAfterHandBack", "bool", "After Hand back to bot, the bot claimed the customer's next message and left it to staff."],
];

const init = {
  channel: null, owner: '"bot"', takeoverFresh: "false", staffRecent: "false", staffSinceOwned: "false", replyDue: "false",
  question: '"none"', questionFlag: "false", answerSaved: "false", waiting: "false", claimed: "false", turn: '"idle"',
  turnHandedOff: "false", turnStaffSpoke: "false", answerTurn: '"idle"', answerFromCancelled: "false", answerStaffSpoke: "false",
  handedBack: "false", writes: "0", asked: "false", spokeWhileHeld: "false", spokeFromCancelled: "false", heldAfterHandBack: "false",
};

// What a staff message (from the inbox or from Seller Center) changes, besides ownership.
const staffWrites = {
  staffRecent: "true", staffSinceOwned: "true", waiting: "false", replyDue: "false", handedBack: "false",
  questionFlag: 'if (question == "expired") false else questionFlag',
  turnStaffSpoke: 'turnStaffSpoke or turn != "idle"', answerStaffSpoke: 'answerStaffSpoke or answerTurn != "idle"',
};
// Inbox.setOwnership(…, 'bot') when staff's hold is over (channel.ts staffKeeps).
const backToBotIfHoldOver = {
  owner: 'if (not(held) and owner != "bot") "bot" else owner',
  takeoverFresh: "if (not(held)) false else takeoverFresh",
  staffSinceOwned: 'if (not(held) and owner != "bot") false else staffSinceOwned',
  questionFlag: 'if (not(held) and owner != "bot") false else questionFlag',
};

const actions = [
  ["TheCustomerWrites", "The customer writes. A new message is not claimed yet.",
    ["writes < 2"], { writes: "writes + 1", waiting: "true", claimed: "false" }],

  ["TheBotPicksUpTheMessage", "pollConversation: markHandled claims the newest message before anything else, then staffKeeps asks staffHold. A hold leaves the message\n  // to staff and the bot never reads it again (ALREADY_HANDLED); no hold starts the model, and a stored staff ownership goes back to the bot.",
    ['waiting', 'not(claimed)', 'turn == "idle"'],
    { claimed: "true", turn: 'if (held) "idle" else "thinking"', turnHandedOff: "false", turnStaffSpoke: "false",
      heldAfterHandBack: "heldAfterHandBack or (held and handedBack)", handedBack: "false", ...backToBotIfHoldOver }],

  ["TheBotAsksStaff", "The model calls ask_staff. askStaff refuses while staff own the chat (CONVERSATION_WITH_STAFF).",
    ['turn == "thinking"', "not(asked)", 'owner == "bot"'],
    { asked: "true", question: '"open"', questionFlag: "true" }],

  ["TheBotHandsOff", "The model calls handoff_to_staff: Inbox.handOff (ownership staff, no staff member, attention AGENT_HANDOFF), then cancelOpen.",
    ['turn == "thinking"', "not(turnHandedOff)"],
    { owner: '"handedOff"', takeoverFresh: "false", staffSinceOwned: "false", replyDue: "true", turnHandedOff: "true", questionFlag: "false",
      question: 'if (question == "open") "cancelled" else question', handedBack: "false" }],

  ["TheBotChecksBeforeSending", "answerCustomer after the model: takenOver (an inbox takeover wins), then the platform's newest page (a staff reply after the customer's\n  // message wins), then a newer customer message (the next turn answers both), unless this turn handed off.",
    ['turn == "thinking"'],
    { turn: 'if (owner == "taken" or turnStaffSpoke or (waiting and not(claimed) and not(turnHandedOff))) "idle" else "sending"' }],

  ["TheBotSends", "channel.sendText, then recordBotReply. Nothing reads ownership between the checks and the send.",
    ['turn == "sending"'],
    { turn: '"idle"', spokeWhileHeld: "spokeWhileHeld or (held and not(turnHandedOff))", waiting: "if (claimed) false else waiting" }],

  ["StaffTakeOver", "Take over in the inbox (shown while the chat is not staff's as of now): setOwnership(staff), then cancelOpen.",
    ["not(shownStaff)"],
    { owner: '"taken"', takeoverFresh: "true", staffSinceOwned: "false", questionFlag: "false",
      question: 'if (question == "open") "cancelled" else question', handedBack: "false" }],

  ["StaffReplyInTheInbox", "Reply in the inbox: a chat that is not staff's as of now is taken over first (setOwnership, cancelOpen); a chat the bot handed off\n  // keeps ownership staff with no staff member. Then the reply is sent as customer service.",
    [],
    { ...staffWrites,
      owner: 'if (shownStaff) owner else "taken"', takeoverFresh: "if (shownStaff) takeoverFresh else true",
      question: 'if (not(shownStaff) and question == "open") "cancelled" else question',
      questionFlag: 'if (not(shownStaff) or question == "expired") false else questionFlag' }],

  ["StaffReplyInSellerCenter", "Staff reply in Seller Center or the TikTok app: only the platform knows; ownership is unchanged.",
    ['channel == "tiktok"'],
    staffWrites],

  ["StaffEndTheChat", "End chat in Seller Center: a session_end notice, so staffActive is over and the hold after a takeover or a handoff ends too.",
    ['channel == "tiktok"', "staffRecent or shownStaff"],
    { staffRecent: "false", staffSinceOwned: "true" }],

  ["StaffHandBack", "Hand back to bot (shown while the chat is staff's as of now): setOwnership(bot), then the channel's released(). Only the web chat\n  // implements released() (a session_end line); a TikTok chat keeps staff's last reply.",
    ["shownStaff"],
    { owner: '"bot"', takeoverFresh: "false", staffSinceOwned: "false", questionFlag: "false", handedBack: "true",
      staffRecent: 'if (channel == "web") false else staffRecent' }],

  ["StaffAnswerTheQuestion", "Staff answer the open question, or an expired one (a late answer). An answer to a cancelled question is kept as a note and\n  // changes nothing here.",
    ['question == "open" or question == "expired"', "not(answerSaved)"],
    { answerSaved: "true", question: 'if (question == "expired") "answered" else question',
      questionFlag: 'if (question == "expired") false else questionFlag' }],

  ["TheQuestionExpires", "The question's workflow waits 30 minutes of staff time, then expires it: the bot sends nothing, and the flag stays until staff act.",
    ['question == "open"', "not(answerSaved)"],
    { question: '"expired"' }],

  ["TheWorkflowTakesTheAnswer", "The workflow receives the answer (DBOS.recv), closes the question as answered (a no-op when a takeover cancelled it first),\n  // and starts the answer's bot turn.",
    ["answerSaved", 'answerTurn == "idle"'],
    { answerSaved: "false", answerTurn: '"reading"', answerStaffSpoke: "false", answerFromCancelled: 'question == "cancelled"',
      question: 'if (question == "open") "answered" else question', questionFlag: 'if (question == "open") false else questionFlag' }],

  ["TheAnswerTurnReadsTheChat", "replyToQuestion: claimReply, then staffKeeps. A hold ends the turn with no reply.",
    ['answerTurn == "reading"'],
    { answerTurn: 'if (held) "idle" else "thinking"', ...backToBotIfHoldOver }],

  ["TheAnswerTurnChecksBeforeSending", "answerCustomer's checks after the model: takenOver, then a staff reply on the platform since the turn began.",
    ['answerTurn == "thinking"'],
    { answerTurn: 'if (owner == "taken" or answerStaffSpoke) "idle" else "sending"' }],

  ["TheAnswerTurnSends", "channel.sendText and recordBotReply for the staff answer's reply.",
    ['answerTurn == "sending"'],
    { answerTurn: '"idle"', spokeWhileHeld: "spokeWhileHeld or held", spokeFromCancelled: "spokeFromCancelled or answerFromCancelled",
      waiting: "if (claimed) false else waiting" }],

  ["StaffsPauseRunsOut", "The owner's pause passes since staff's newest platform message.",
    ["staffRecent"], { staffRecent: "false" }],

  ["TheTakeoverPauseRunsOut", "The owner's pause passes since the inbox takeover.",
    ["takeoverFresh"], { takeoverFresh: "false" }],
];

const names = vars.map(([n]) => n);
const line = (n, expr) => `${n}' = ${/\s/.test(expr) && !/^".*"$/.test(expr) ? `(${expr})` : expr}`;
const wrap = (items, indent) => {
  const out = [];
  let cur = indent;
  for (const item of items) {
    if (cur.length + item.length + 2 > 140 && cur.trim()) { out.push(cur.trimEnd()); cur = indent; }
    cur += item + ", ";
  }
  if (cur.trim()) out.push(cur.trimEnd());
  return out.join("\n");
};

let q = `// CareHub's staff handoff, as the owner and the shop's staff see one conversation: who holds it, which inbox tab shows it, the bot's
// question to staff, and what reaches the customer. The customer, the bot's turns, staff (in the inbox and in Seller Center), the
// question's DBOS workflow and the owner's pause all act in any order.
//
// GENERATED by gen.mjs beside this file; edit that and run it again.
//
// Read from hackathon at HACKATHON_SHA: services/carehub-inbox/src/channel.ts (pollConversation, replyToQuestion, answerCustomer, staffKeeps),
// app.ts (takeover, resume, reply, question answer routes), store.ts (setOwnership, handOff, askStaff, answerQuestion, expireQuestion),
// staff-session.ts (staffHold, currentStaffState), staff-questions.ts (the question workflow, cancelOpen), staff-reply-due.ts and web-chat.ts.
module staff_handoff {
`;
for (const [n, t, c] of vars) q += `  // ${c}\n  var ${n}: ${t}\n`;
q += `
  // staffHold (staff-session.ts): staff hold the chat for the pause after their newest message, after the bot's handoff until they write,
  // and for the pause after an inbox takeover until they write.
  pure def holds(staffRecent: bool, owner: str, staffSinceOwned: bool, takeoverFresh: bool): bool =
    staffRecent or (owner == "handedOff" and not(staffSinceOwned)) or (owner == "taken" and not(staffSinceOwned) and takeoverFresh)
  val held = holds(staffRecent, owner, staffSinceOwned, takeoverFresh)
  // currentStaffState: the inbox shows a stored staff ownership whose hold is over as the bot's.
  val shownStaff = owner != "bot" and held
  // The inbox tab (inboxView after asOfNow): Needs staff for a handoff staff have not acted on, a question flag, or a staff reply due.
  val tab =
    if ((owner == "handedOff" and not(staffSinceOwned)) or questionFlag or replyDue) "Needs staff"
    else if (shownStaff) "Staff handling"
    else "Bot answering"

  action init = all {
${wrap(names.map((n) => (n === "channel" ? 'channel\' \\in Set("tiktok", "web")' : line(n, init[n]))), "    ")}
  }
`;
// Quint has no \in for primes; use nondet.
q = q.replace(`channel' \\in Set("tiktok", "web")`, `channel' = c`).replace("  action init = all {", '  action init = nondet c = Set("tiktok", "web").oneOf()\n  all {');

for (const [name, comment, guards, set] of actions) {
  const items = [...guards, ...names.filter((n) => n !== "channel").map((n) => line(n, set[n] ?? n)), line("channel", "channel")];
  q += `\n  // ${comment}\n  action ${name} = all {\n${wrap(items, "    ")}\n  }\n`;
}
q += `
  action step = any {
${wrap(actions.map(([n]) => n), "    ")}
  }

  val vars = (${names.join(", ")})

  // The promises. The agent picked them on 2026-11-13 for the owner, who confirms or changes them on the review page (issue #52).

  /// P1. While staff hold a chat (they took it over, wrote in the last 30 minutes, or the bot handed it to them), the bot sends the customer nothing.
  val P1BotKeepsOutWhileStaffHold = not(spokeWhileHeld)

  /// P2. A question that a takeover or a handoff cancelled never makes the bot write to the customer.
  val P2CancelledQuestionStaysQuiet = not(spokeFromCancelled)

  /// P3. A customer message nobody answered never sits under Bot answering while the bot will not answer it.
  val P3NoCustomerLeftUnseen = (waiting and claimed and turn == "idle" and answerTurn == "idle" and not(answerSaved)) implies tab != "Bot answering"

  /// P4. After Hand back to bot, the bot answers the customer's next message.
  val P4HandBackGivesTheBotTheNextMessage = not(heldAfterHandBack)

  /// P5. A chat shows a staff reply as due only while staff hold it.
  val P5ReplyDueOnlyWhileStaffHold = replyDue implies shownStaff
}
`;
const sha = process.argv[3] ?? "HEAD";
fs.writeFileSync(process.argv[2], q.replace("HACKATHON_SHA", sha));
