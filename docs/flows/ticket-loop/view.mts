// What the owner sees of one ticket: its issue and thread, the review page against the branch, and what merged.
type Vars = {
  ticket: string;
  youAsked: boolean;
  dispatched: boolean;
  branchHead: bigint | number;
  pageCommit: bigint | number;
  mergedCommit: bigint | number;
};

export const title = "One ticket through the loop and the ship review";

export const state = (v: Vars): string => {
  switch (v.ticket) {
    case "ready":
      return v.dispatched ? (v.youAsked ? "You said start, handed to a session" : "Handed to a session") : "Ticket queued";
    case "building":
      return "Ticket being built";
    case "stopped":
      return "Thread stopped before a review page";
    case "asking":
      return "Thread asking you";
    case "page":
      return Number(v.branchHead) === Number(v.pageCommit) ? "Review page waiting for you" : "Review page out of date";
    default:
      return Number(v.mergedCommit) === Number(v.pageCommit) ? "Merged what the page showed" : "Merged a commit the page never showed";
  }
};

export const group = (v: Vars): string =>
  v.ticket === "merged" ? "done" : v.ticket === "page" ? "you" : v.ticket === "ready" ? "queued" : "work";

export const colors = { queued: "tan", work: "blue", you: "yellow", done: "teal" };

const steps: Record<string, string | null> = {
  YouTypeStart: "you type start <n>",
  YouPressAcceptNamingIt: "you press Accept on a page naming it",
  YouPressAccept: "you press Accept on another page",
  ASessionTakesTheTask: "a session reads the start task",
  TheSessionStartsIt: "the session makes the worktree and starts",
  GitRefusesASecondWorktree: "git refuses a second worktree",
  TheThreadAsksYou: "the thread asks you",
  TheThreadPublishesThePage: "the thread publishes the review page",
  TheThreadStopsShort: "the thread stops short",
  ANewCommitIsPushed: "a commit is pushed after the page",
  YouPressMergeOnGitHub: "you press Merge on GitHub",
  YouShipThePage: "you answer ship",
  YourShipIsRefused: "you answer ship and it is refused",
  AnotherEventArrives: "another PR's CI or an issue change arrives",
  TheRunnerRunsTheLoop: "the Mac runs the loop",
  TheMacSleeps: "the Mac sleeps",
  TheMacWakes: "the Mac wakes",
  TheRoomFills: "other tickets fill the room",
  TheRoomFrees: "the room frees up",
};
export const step = (action: string) => (action in steps ? steps[action] : action);
