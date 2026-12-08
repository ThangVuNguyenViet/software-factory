---
status: accepted
date: 2026-12-08
decided-by: owner (grill #881, 8 Dec 2026: accepted Q1 A, Q2 A, Q3 A; Approve spec)
---

# An account refusal is waited out and resumed, never filed

On 8 Dec 2026 at 06:18 and 06:24 UTC two workers on brother-vm (sf#800's build, carehub#1255's design session) got `Error: 403 permission_error "OAuth authentication is currently not allowed for this organization"` from Anthropic and their turns ended. Orca sent a stop report for each. `fixes.classify` reads only "ended without worker_done" in the report, so the dispatcher asked each worker whether it was waiting (it could not answer: its model was refused) and then filed a factory fix with a design session (#880, #881). The same refusal hit 12 workers on the Mac on 7 Dec from 05:53 to 06:25 UTC, and each worked again once the account did. Nothing in the factory was broken.

**Decision (Q1, A).** The dispatcher recognises an account refusal in the stop report's last output, before the "without worker_done" words. It asks nothing and files nothing. Every 15 minutes it resumes the same worker ("Continue where you left off"). After 30 minutes still refused, one line goes on the owner's waiting list per machine ("Anthropic is refusing the account on brother-vm since 06:18; 2 tasks wait"), cleared by itself when a resume works. This is the same answer as an Orca outage (ADR 0034).

**Decision (Q2, A).** #880 has the same cause and is folded into #881.

**Decision (Q3, A).** The worker's model plugin is not patched to retry a 403: the dispatcher's wait-and-resume is the one handler, in software-factory's tested code. A second Anthropic account is a spending choice the owner can make any time without changing this design.

**Rejected.** One immediate resume then a log ticket (today's path for a provider 5xx): both refusals seen lasted about 30 minutes, so an immediate resume fails again. A one-question page at once: both refusals cleared by themselves. Patching pi-multiprovider: lost on every plugin update and never reached brother-vm (the 7 Dec rate-limit patch).

**Checked.** A TLA+ model (`models/accountstop/StopHandling.tla`) holds two rules in the proposed flow: no factory fix for an account refusal, and no "are you waiting?" to a refused worker. Today's flow breaks both (the ask in 3 steps, the fix issue in 5, as built in PR #887).
