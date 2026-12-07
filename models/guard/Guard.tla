---- MODULE Guard ----
\* Moved from docs/research/sf-744-model (sf#744 build). Checked and replayed by tests/test_guard_model.py.
\* sf#744: a hand removal of a task's workspace, and the cleanup of a closed task's workspace. Mode "today" is main after sf#701
\* (the hooks let a removal run when the open-task check errors or times out; wt-cap force-deletes a dirty workspace whose branch has
\* no upstream once its task closes), "proposed" the fix (fail closed; no upstream and not in main counts as unpushed).
\* Left out: the hook on a closed task (Orca and git keep the branch, so a hand removal loses no commit); the waiting-page hold and the gh read of the task (unreadable counts as open; tests/test_wt_cap.py).
\* outside: loop/scripts/after_merge.py#cleanup - removes only a merged branch's worktree with nothing dirty or unpushed (models/workspace)
\* outside: libexec/ui_baseline.py#_promote - its own mkdtemp worktree for a UI baseline, never a task's workspace
\* outside: libexec/wt-cap#remove_orphan - a folder Orca does not list, untouched 7 days, never an open task's (judge refuses first); the branch stays in the repo and its unpushed commits go to a verified bundle, so no commit is lost (ADR 0038, models/workspace)
EXTENDS TLC
CONSTANT Mode
VARIABLES task, ws, check, dirty, local, by
vars == <<task, ws, check, dirty, local, by>>

Init == task = "open" /\ ws = "present" /\ check = "idle" /\ dirty \in BOOLEAN /\ local \in BOOLEAN /\ by = "nobody"

\* an agent runs `orca worktree rm --worktree <selector>` or `git worktree remove <path>`; the hook asks wt-cap --open-task, which
\* asks Orca (orca worktree show) and GitHub; the answer may be that it is an open task, not a task, or no answer (error, timeout, junk)
\* handler: hooks/claude/git-guardrail#removal, hooks/claude/git-guardrail#open_task_refusal, hooks/pi/git-guardrail.ts#removal, hooks/pi/git-guardrail.ts#workspaceBlock, libexec/wt-cap#open_task, libexec/wt-cap#orca_show
HookAsks == ws = "present" /\ check = "idle"
            /\ check' \in {"fails", IF task = "open" THEN "open" ELSE "notopen"}
            /\ UNCHANGED <<task, ws, dirty, local, by>>

\* the hook lets the removal run: today on "not open" or on no answer; proposed only on "not open"
HookAllows == check \in (IF Mode = "today" THEN {"notopen", "fails"} ELSE {"notopen"})
              /\ ws' = "removed" /\ by' = "hand" /\ check' = "idle" /\ UNCHANGED <<task, dirty, local>>

\* the hook blocks (exit 2) and the agent is told why
HookBlocks == check \in (IF Mode = "today" THEN {"open"} ELSE {"open", "fails"})
              /\ check' = "idle" /\ UNCHANGED <<task, ws, dirty, local, by>>

\* the dispatcher's cleanup once the task is closed: a dirty folder is saved as a patch and force-deleted, unless it has unpushed
\* commits; today "unpushed" is read only against an upstream, so commits on a branch with no upstream do not count
\* handler: libexec/wt-cap#judge, libexec/wt-cap#remove, libexec/wt-cap#save_leftovers
Cleanup == task = "closed" /\ ws = "present"
           /\ (Mode = "today" \/ ~local)
           /\ (dirty \/ ~local)
           /\ ws' = "removed" /\ by' = "cleanup" /\ UNCHANGED <<task, check, dirty, local>>

\* handler: bin/dispatch#end_sessions
CloseTask == task = "open" /\ task' = "closed" /\ UNCHANGED <<ws, check, dirty, local, by>>

Done == task = "closed" /\ check = "idle" /\ UNCHANGED vars

Next == HookAsks \/ HookAllows \/ HookBlocks \/ Cleanup \/ CloseTask \/ Done
Spec == Init /\ [][Next]_vars

\* Rules
WorkspaceKeptWhileOpen == ws = "removed" => task = "closed"
\* the cleanup never removes a workspace holding commits that are on no remote (a hand removal keeps the local branch: Orca and git
\* never delete it without --delete-branch / branch -D, so only the open-task rule guards it)
CleanupKeepsUnpushed == by = "cleanup" => ~local
====
