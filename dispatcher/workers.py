"""The Orca seam: the only module that runs `orca`. Starts workers in the machine's long-lived dispatcher Run, resumes them (run-use
before every send, ADR 0004), decides resume or fresh (ADR 0014; the primary thread always resumes, ADR 0019) and reads a stuck
worker's screen."""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

from . import contain, feedback, selfrun  # noqa: E402
from typing import Optional

from .ledger import CONFLICT_NOTE, Task, WorkerRef


class OrcaError(Exception):
    pass


class MachineDown(OrcaError):
    """The machine's Orca runtime does not answer the Mac (sf#731, ADR 0034): raised by _orca for a call with --environment <machine>."""

    def __init__(self, machine: str, message: str):
        super().__init__(message)
        self.machine = machine


LOG_STATE = None        # the dispatcher's state dir (bin/dispatch sets it): every wake-up is logged there (dispatcher/gate.py)
CONFIG = None           # the dispatcher's loaded config (bin/dispatch sets it): dispatcher_run reads its machines (ADR 0045)


def _wake(kind: str, task_id, **row) -> None:
    if LOG_STATE is not None:
        from . import gate
        gate.log(LOG_STATE, kind, task=task_id, **row)


# The skills a brief may name. Most of Matt Pocock's step skills set disable-model-invocation, so Pi never lists them and a worker told
# "the `triage` skill" has no path to it (paino#165's design session, 6 Dec 2026, searched the disk for batch-grill-me and loaded no other
# step skill). Every brief therefore ends with the SKILL.md path of each skill it names; sf-install checks each path on every machine.
SKILL_NAMES = ('triage', 'batch-grill-me', 'grilling', 'grill-with-ui', 'domain-modeling', 'research', 'prototype', 'codebase-design',
               'to-tickets', 'wayfinder', 'diagnosing-bugs', 'retro', 'correct', 'implement-spec', 'implement', 'tdd', 'pr', 'code-review',
               'review-artifact', 'impeccable', 'design-os-designer', 'statechart', 'create-verification-skill',
               'maintain-verification-skill', 'create-formal-verification-skill', 'be-ambitious')
SKILLS_HOME = '~/.agents/skills'


def named_skills(text: str) -> list:
    """The skills a brief names, by `name`, /name or "the name skill", in SKILL_NAMES order."""
    return [n for n in SKILL_NAMES if re.search(rf'(?<![\w/-])(?:`{re.escape(n)}`|/{re.escape(n)}(?![\w-])|{re.escape(n)} skill)', text)]


def with_skill_paths(text: str) -> str:
    """The brief plus one line giving the SKILL.md of every skill it names; read each before the step it serves."""
    names = named_skills(text)
    if not names:
        return text
    return text + ('Skills named above (read the SKILL.md before the step it serves; Pi does not list most of them): '
                   + '; '.join(f'{n}: {SKILLS_HOME}/{n}/SKILL.md' for n in names) + '.\n')


# Matt Pocock's skill for each step, with our additions on top (owner, 6 Dec 2026); a local stricter fork wins where one exists
SKILLS_BRIEF = ('Each part of the design runs through its skill: start an issue filed by hand or by code with the `triage` skill\'s categorise '
                'and verify steps (is it a bug or a change, does it reproduce), never its labels or comments; grill with `batch-grill-me` (our '
                'fork of `grilling` and `grill-with-docs`); settle the words with `domain-modeling` (the repo\'s glossary and ADRs); research '
                'with `research`; draw screens with `prototype`; shape modules with `codebase-design`; split big work with `to-tickets`. A ticket '
                'that states a time budget ("a 4-bar window under 50 ms") says it is a perf-tagged measurement run alone after the other suites, '
                'never an assertion in the default test tier (sf#747). When '
                'the issue belongs to a wayfinder map (a `wayfinder:` label, or a parent issue labelled `wayfinder:map`: '
                '`gh api repos/<repo>/issues/<n>/parent`), read the map first (Destination, Notes, Decisions so far) and treat it as the '
                'plan: a wayfinder decision ticket ends in a decision on the map, per the `wayfinder` skill.\n')
SIGNAL_BRIEF = ('This is a signal ticket (carehub ADR-0020): the night watch filed it for a production error, and it is a settled bug: '
                'nobody grills it and the owner is asked only at Merge (a real product choice still goes to `bin/dispatch ask`). Diagnose '
                'it with the `diagnosing-bugs` skill from the bundle on the issue (the tier, key, counts, release and stack; it has no '
                'customer text), reproduce it in a failing test first, then fix it. The PR and its commits say `Refs #{n}`, never `Fixes`, '
                '`Closes` or `Resolves #{n}`: only the loop closes a signal ticket, once the error stopped on production.\n')
FIX_BRIEF = ('This is a failure issue: diagnose it with the `diagnosing-bugs` skill (reproduce, minimise, hypothesise, instrument, fix, '
             'regression test) before you propose a fix.\n')


PRIMARY_BRIEF = ('You are this idea\'s design session (ADR 0024, 0026): you grill, research, prototype, approve the spec and, for big work, run '
                 '/to-tickets. File the approved issue (or each ticket) with its state comment: the spec, the design doc link and the '
                 'owner\'s decisions in his words. Then send worker_done and end (owner, 9 Dec 2026: no session stays open waiting; one job '
                 'per worker). A later idea about it gets its own design session, which reads this issue and its design doc. While you run, file each later approved addition as a new child ticket with '
                 '`bin/dispatch file-change "<the ticket>" --repo <repo> --from <your dispatch id> --parent <this issue> --blocked-by <#N|none>`, with its state '
                 'comment and the design doc link (a ticket that must wait for another names it with --blocked-by, never only in words or in the design doc\'s order; one that waits for none says --blocked-by none: ADR 0030, sf#778); it arrives approved (no second grill) and its implementor starts. You never build: '
                 'the build starts each ticket\'s implementor, a fresh session briefed only from its issue.\n'
                 + SKILLS_BRIEF +
                 'The design session is batch-grill-me\'s browser mode (ADR 0020, 0021, 0022): grill on a grill-with-ui page in wait '
                 'mode (this harness has no Monitor), with a picture from round 1 that the owner never has to ask for: the Today view (how it works now, the parts in '
                 'question marked) and, when a picture fits, the visual drawn in the background and redrawn when a settled answer changes it '
                 '(a prototype in the real app for UI, a graph or a checked statechart otherwise); when the topic moves between states (a user flow, a lifecycle, retries, a queue, a sync), model it with /statechart from round 1: Today is the current flow, checked, the proposed flow follows the settled answers, a rule that breaks (a red state) becomes a grill question, and the checked chart is the picture (beside the prototype for a UI flow); then a last round that shows the design doc and asks Approve '
                 'spec / Change / Hold. Every task is grilled (ADR 0013): a small one is one round, and you never ask whether to skip the grill. '
                 'As soon as round 1 is on the page, run `bin/dispatch grill-ready <task> --url <url> --session <the grill-with-ui session folder>`: '
                 'that opens the page in the owner\'s Chrome, served by the one Mac page server at localhost:8765 (ADR 0046: the design session runs on the Mac; no tunnels). Never wait for the last round to call him. '
                 'When the owner approves the spec on the last round, run `bin/dispatch approve <task> grill --answer "Approve spec"`; it is '
                 'refused until that round is on the page, and it records the grill, prototype and spec approvals at once.\n'
                 'Constraints (ADR 0040): the design doc and every ticket body carry a `## Constraints` section, one line per limit, '
                 'filter, cap, expiry, redaction or staff-managed control the spec adds, each marked with the owner\'s words that decided '
                 'it or `proposed`, or `None` when there are none. The Approve spec round shows each proposed line as its own yes/no '
                 'question; a no is removed before filing. What counts as a constraint is your judgement; approve refuses a design doc '
                 'without the section.\n'
                 'Ask the owner on the page, never by mail: nobody reads the loop terminal\'s mail, and a question sent there reaches the owner late as a card.\n'
                 '{research}'
                 'The prototype step and its Change answers arrive here as messages from the dispatcher.\n'
                 'For each ticket decide, with judgement (no rule), whether it needs a user-level verification run (when it changes a flow the user sees: '
                 'the repo\'s verify skill, or /create-verification-skill when the repo has none) or a formal model (state machines, concurrency, retries, '
                 'parsers, where a bug is costly: /create-formal-verification-skill or /statechart), and write which and why in the design doc; the '
                 'implementor runs what the doc names and the review page shows it.\n'
                 'For metric work (a ticket that counts, sums, compares or reports something: orders, money, uplift, holdouts, rates, '
                 'reports, stats), the design doc\'s test plan lists each metrics invariant that applies and the test that proves it: each '
                 'event counted once, ids namespaced per source, empty groups reported as zero, dates and periods validated, the answer '
                 'naming each side (sf#628). An empty arm or a one-sided answer is a design call for the owner on the grill page.\n')


IMPLEMENTOR_BRIEF = ('You are this ticket\'s one implementor (ADR 0024), started fresh at build. Everything you know comes from the issue: '
                     'the spec, the design doc it links, the state comments (the owner\'s decisions in his words) and, later, the PR. '
                     'Every later message for this ticket comes to you, warm or cold: fixes, Send backs, CI failures, folded scope, '
                     'verify. The independent critic is the pi-subagents reviewer on the frozen head, your fresh child (critic-decide decides; one round). You build the review page, '
                     'then the merge gate opens it for the owner. The owner may open this session any time.\n'
                     'Before critic-decide, check two things the critic\'s rubric makes Must-Fix (ADR 0034): a change that stops writing a '
                     'file format or stops starting a process ships a fixture of the old on-disk files and a tick test over them; a change '
                     'that adds or moves a path a message takes between actors (a click, an answer, a reply) has one test from the sender '
                     'to what the owner sees.\n'
                     'Constraints (ADR 0040): before you build a limit, filter, cap, expiry, redaction or staff-managed control the issue '
                     'does not mark with the owner\'s words (a `proposed` line, or one you would add), raise all of them in one batched '
                     '`bin/dispatch ask` of yes/no lines, once per task, and build the rest meanwhile.\n'
                     'Read first: gh issue view {n} -R {repo} --comments\n')


RETRO_BRIEF = ('You are the retro for this merged task (ADR 0025, the chief-of-staff rule: after friction, fix the cause, not the '
               'workaround), run with the `retro` skill\'s method. One short session: read the issue and its comments, the PR and its reviews, then the design session and the '
               'implementor session files named above, and look for what made the work slow or wrong. You open no PR and start no helpers.\n'
               'Results go to two places:\n'
               '1. GOD\'s wiki: each lesson as one dated claim on its topic page with the commit or PR it rests on, through '
               '`{root}/libexec/god-wiki add <page> "<claim> (<repo>@<sha> or PR #n)" --date <YYYY-MM-DD>` (it refreshes the index; layout '
               'in {root}/god/wiki/README.md). A claim that replaces an older one uses --supersedes eNN.\n'
               '2. The cause behind any friction: file it with `{root}/bin/dispatch file-change "<the cause and the fix>" --repo <the repo the '
               'cause lives in> --from retro:{task}`; it becomes a step:grill issue. Never fix it here.\n'
               '3. Look wider (owner, 6 Dec 2026): for each friction cause, search the code and the briefs for the same pattern elsewhere '
               'and put every place you find in that one issue.\n'               '4. A mistake in product code that has happened before becomes a deterministic check in that repo, never more prose in '
               'AGENTS.md (owner, 6 Dec 2026): name the mistake class and the highest level that stops it (architecture, types, a lint '
               'or CI rule, a test, docs last), per the `correct` skill, in the issue you file.\n'
               'Then worker_done: first line says what happened, at most 5 bullets, ids and paths on a last Refs: line. No retro is ever '
               'run on a retro.\n')


JUDGE_BRIEF = ('You are the judge for this merged task (#660, Warp\'s scorers): a grader, not a reviewer. Read the implementor session '
               'transcript (its path is on the Implementor session line above) turn by turn (its tool calls, reads, test runs and waits), the spec and the owner\'s decisions on the '
               'issue, and the PR diff; not the implementor\'s own summary. Give two labels, each with one line of reason that names what you saw '
               '(a turn, a command, a file):\n'
               '- efficiency: efficient | some-waste | wasteful. Wasteful: loops, the same files read again and again, many tool calls or '
               'screenshots for a small change, work done twice, a wait on something it could have checked.\n'
               '- spec-fit: fit | partial | off-spec, against the spec and the owner\'s decisions. Off-spec: it built something he did not '
               'decide, or left out what he did.\n'
               'Record them with `{root}/bin/dispatch judge-record {task} --efficiency <label> --spec-fit <label> --efficiency-why "<line>" '
               '--spec-fit-why "<line>" --worker <your dispatch id>`. A wasteful or off-spec label starts a retro by itself. You file '
               'nothing, edit nothing, open no PR and start no helpers.\n'
               'Then worker_done: the two labels and their reasons on the first lines.\n')


def judge_brief(task: Task, why: str = '') -> str:
    pr = task.artifacts.get('pr')
    return (f'Task {task.id}: {task.title}\nStep: judge. Role: judge.\n'
            f'Why this task: {why or "picked for the judge"}.\n'
            f'Issue: gh issue view {task.number} -R {task.repo} --comments\n'
            f'PR: #{pr}: gh pr diff {pr} -R {task.repo}\n'
            f'{session_hint(task)}{JUDGE_BRIEF.format(root=ROOT, task=task.id)}')


def session_dir(cwd: str) -> Path:
    """Pi keeps a session under ~/.pi/agent/sessions/--<cwd with / as ->--/ (one .jsonl per session)."""
    return Path.home() / '.pi' / 'agent' / 'sessions' / f'--{cwd.strip("/").replace("/", "-")}--'


def session_hint(task: Task) -> str:
    """Where the design session and the implementor sessions are (ADR 0024); the issue and the PR only when there is neither."""
    refs = [(name, ref) for name, ref in (('Design session', task.design), ('Implementor session', task.implementor))
            if ref is not None and ref.dispatch != 'pending']
    if not refs and task.primary is not None and task.primary.dispatch != 'pending':
        refs = [('Primary thread session', task.primary)]
    if not refs:
        return 'The task has no session on record; read the issue and the PR only.\n'
    return ''.join(_one_session(name, ref) for name, ref in refs)


def _one_session(name: str, ref) -> str:
    where = f'on {ref.machine}' if ref.machine != 'local' else 'on this Mac'
    try:
        d = json.loads(_orca(['orchestration', 'worker-show', '--dispatch', ref.dispatch, '--json', *_env(ref.machine)]))
        d = d.get('result', d)
        cwd = d.get('cwd') or d.get('worktreePath') or d.get('worktree') or ''
    except (OrcaError, ValueError, AttributeError):
        cwd = ''
    if cwd:
        folder = session_dir(cwd)
        newest = max(folder.glob('*.jsonl'), key=lambda f: f.stat().st_mtime, default=None) if ref.machine == 'local' and folder.is_dir() else None
        remote = '' if ref.machine == 'local' else f' (read it with `ssh {ref.machine} cat <file>`)'
        return f'{name} ({ref.dispatch}, {where}): {newest or str(folder) + "/ (newest .jsonl)"}{remote}\n'
    return (f'{name}: dispatch {ref.dispatch} {where}; its worktree is in `orca orchestration worker-show --dispatch '
            f'{ref.dispatch} --json`, and its Pi session is the newest .jsonl in ~/.pi/agent/sessions/--<worktree path, / as ->--/.\n')


def retro_brief(task: Task, why: str = '') -> str:
    pr = task.artifacts.get('pr')
    return (f'Task {task.id}: {task.title}\nStep: retro. Role: retro.\n'
            f'Why this task: {why or "picked for a retro"}.\n'
            f'Issue: gh issue view {task.number} -R {task.repo}\n'
            f'PR: #{pr}: gh pr view {pr} -R {task.repo} --comments\n'
            f'{session_hint(task)}{feedback.pointers(task.repo)}{with_skill_paths(RETRO_BRIEF.format(root=ROOT, task=task.id))}')


def cold_brief(task: Task, step: str) -> str:
    """ADR 0023: the previous primary thread is gone. Everything this one knows comes from the issue, its state comments, the PR and git."""
    last = task.states[-1]['text'] if task.states else 'none was written; read the issue comments for the owner\'s answers.'
    pr = task.artifacts.get('pr')
    return ('The previous session for this role is gone. You replace it and know nothing it knew except what is on the issue, its state '
            'comments, the PR and git (no session file).\n'
            f'Read first: gh issue view {task.number} -R {task.repo} --comments\n'
            f'The latest state comment:\n{last}\n'
            f'The PR: {pr or "none yet"}\n'
            'Git: check out the PR branch and read git log and git status before you change anything.\n')


VERIFY_BRIEF = ('When verify fails, run `bin/dispatch verify-failed <task> --why "<what failed>"` before you report, so the dispatcher counts '
                'the round and sends the task back to build (after the cap it asks the owner).\n')


def verifier_line(role: str) -> str:
    return VERIFY_BRIEF if role == 'verifier' else ''


DESIGN_BRIEF = ('Screens: when the PR changes UI files (ship.json ui.globs, else the default globs in dispatcher/ui.py; the dispatcher reads '
                'the PR, not a label), load the repo\'s DESIGN.md when it has one and the impeccable skill, prove the screens with the '
                'design-os-designer skill (build.mjs, validate.mjs = the ui gate, look.mjs at 375, 768 and 1440 px), then run '
                '`bin/dispatch design-check <task> --evidence <evidence folder>`; worker-done refuses a UI PR without it, and a UI PR '
                'with no approved prototype goes back to the prototype step.\n')


METRIC_WORDS = ('count', 'orders', 'money', 'revenue', 'uplift', 'holdout', 'experiment', 'a/b', 'rate', 'conversion',
                'report', 'stats', 'metric')     # each also matches with a plural s


def is_metric_work(task: Task) -> bool:
    """True when the issue's title or body names metric work (sf#628): one of METRIC_WORDS as a whole word, any case."""
    return bool(_METRIC_RX.search(f'{task.title}\n{task.body or ""}'))


_METRIC_RX = re.compile(r'(?<![\w/])(?:' + '|'.join(re.escape(w) for w in METRIC_WORDS) + r')s?(?![\w/])', re.IGNORECASE)


def metrics_line(task: Task, role: str) -> str:
    return METRICS_BRIEF if role == 'build' and is_metric_work(task) else ''


METRICS_BRIEF = ('Metric work (this issue counts, sums, compares or reports something; sf#628, the critic\'s Must-Fix findings on recsys#18): '
                 'before the first push write one test per invariant that applies, and list them under Invariants in the PR description '
                 'for the critic:\n'
                 '1. Count each event once: dedupe per event, and per capability or source when the same order can reach several.\n'
                 '2. Namespace ids per source: an id you mint never equals a tenant\'s or another source\'s id.\n'
                 '3. Empty groups still count: an arm, side or period with zero rows is reported as zero, never dropped.\n'
                 '4. Validate dates and periods: impossible dates refused, a period read from its own first day.\n'
                 '5. The answer names each side: "no data" only when every side is empty.\n')


BENCH_BRIEF = ('When the PR changes dispatcher.yaml, a brief (dispatcher/workers.py, classify.py, route.py, sdlc/roles/) or GOD\'s '
               'SOUL, settings or system prompt, run `bin/dispatch bench compare --task <task>` in the PR checkout before worker_done: it '
               'asks the fixed past decisions in benchmarks/replay.jsonl again at origin/main and at your head and names what the change '
               'broke and fixed (#661). Put its line in the PR body and the state comment; a case it broke is yours to fix or explain.\n')


REVIEW_PAGE_BRIEF = ('The review page is always built (the review-artifact skill, `bin/ship review-page review`) for a PR that is not '
                     'docs-only; `bin/dispatch worker-done` refuses a build without it. "Review: none" means no critic, never no page.\n')


def review_page_line(task: Task) -> str:
    return '' if selfrun.factory(task.repo) else REVIEW_PAGE_BRIEF


def stepmod_self_grill() -> str:
    from . import steps as stepmod
    return stepmod.SELF_GRILL


def with_task_id(task: Task, text: str) -> str:
    """Every `bin/dispatch` command in a brief names this task. A worker given `<task>` twice ran worker-done with the PR number
    as the task (#2 for issue #1) and its report was lost (acceptance test, 4 Dec 2026)."""
    for slot in ('<owner/repo>#<n>', '<owner/repo#n>', '<task>'):
        text = text.replace(slot, task.id)
    page = '' if selfrun.factory(task.repo) else ' --review-page <page path>'      # software-factory work builds no review page (8 Dec 2026)
    return text + (f'The task id for every `bin/dispatch` command is {task.id} (the issue, never the PR number). When the PR is up: '
                   f'`bin/dispatch worker-done {task.id} --role build --pr <PR number>{page}`.\n')


RESEARCH_BRIEF = ('Research and scouting run as Antigravity sessions on the Mac (owner, 6 Dec 2026), never separate tasks: for each question '
                  'run `orca orchestration worker-start --agent {agent} --model {model}{on} --spec-file <spec>`, with a spec that names the '
                  'question, the markdown file the answer goes to, and that it ends with worker_done. Several questions may run in parallel; '
                  'you judge what comes back. A follow-up on the same question goes to that research worker while it is live '
                  '(`orca orchestration send --to dispatch:<its id>`), not a new one. When `agy` fails (a banned account, no quota: `dispatch doctor` says so), use the '
                  'pi-subagents researcher instead, so the design session never stalls.\n')


SONNET_BRIEF = ('Research and scouting: the Antigravity research agent does not answer right now (`dispatch doctor` says why). Use the '
                'pi-subagents researcher on Sonnet for each question, several in parallel when they are independent; never start an agy worker.\n')


ELSEWHERE_BRIEF = ('Research and scouting: this session runs on {here}, and the Antigravity research agent runs only on {there} (agy is '
                   'installed there only, and this machine\'s Orca cannot place a worker there). Use the pi-subagents researcher for '
                   'research and scouting here, and say on the grill page that the research was done without Antigravity.\n')


def research_line(config=None, machine: str = 'local') -> str:
    from . import steps as stepmod
    try:
        w = (config or stepmod.load_config()).worker_for('research')
    except (stepmod.ConfigError, OSError):
        w = stepmod.Worker(agent='antigravity', model='gemini-4-hydrogen-high', effort=None, machine='local')
    from . import doctor
    if w.agent == 'antigravity' and doctor.research_down():
        return SONNET_BRIEF
    there = w.machine or 'local'
    if machine != there:        # brother-vm's Orca knows no server for the Mac (6 Dec 2026): a VM session cannot start an agy worker
        return ELSEWHERE_BRIEF.format(here=machine, there='the Mac' if there == 'local' else there)
    return RESEARCH_BRIEF.format(agent=w.agent, model=w.model, on='')


ANIMATION_BRIEF = ('Code-heavy animation (2D/2.5D rigs, bones, procedural motion, canvas, CustomPainter, Rive, three.js; not a CSS transition '
                   'or a stock widget animation) is never yours to build (owner, 6 Dec 2026): you judge when a task has it, and start a Fable '
                   'worker, `orca orchestration worker-start --agent {agent} --model {model} --worktree current --spec-file <goal brief>`. The goal '
                   'brief is written with the `be-ambitious` skill: the goal beyond the goal, the raw material a top expert starts from, outside '
                   'judges with what counts as a pass, the missing access named; never step-by-step guidance (example: '
                   '~/Workspace/software-factory/sdlc/roles/fable-goal-brief-example.md). It commits on your branch and never pushes; wait for its worker_done before touching '
                   'its files, judge it against its outside judges, and own the result. When it fails, retry it once with the judges\' findings; '
                   'if that fails too, build it yourself and say so in the state comment. A refused start (no model, quota, account) skips the retry.\n')
ANIMATION_FALLBACK = ('pi', 'anthropic/claude-fable-5-2')
ANIMATION_ROLES = ('grill', 'prototype', 'build')     # the design session and the implementor; never the verifier or the retro


def animation_line(config=None) -> str:
    """The Fable worker line, written from roles.animation; the issue's model when the config has none or cannot load (sf#648)."""
    from . import steps as stepmod
    try:
        roles = (config or stepmod.load_config()).roles or {}
    except (stepmod.ConfigError, OSError):
        roles = {}
    w = roles.get('animation')
    agent, model = (w.agent, w.model) if w and w.model else ANIMATION_FALLBACK
    return ANIMATION_BRIEF.format(agent=agent, model=model)


def brief(task: Task, role: str, step: str, answers: str = '', cold: bool = False, machine: str = 'local') -> str:
    if role == 'retro':
        return retro_brief(task, answers)
    if role == 'judge':
        return judge_brief(task, answers)
    role_brief = PRIMARY_BRIEF.replace('{research}', research_line(machine=machine)) + (FIX_BRIEF if task.fix else '') if role in ('grill', 'prototype') else IMPLEMENTOR_BRIEF.format(n=task.number, repo=task.repo) \
        if role in ('build', 'verifier') else ''
    role_brief += signal_line(task, role)
    return with_skill_paths(with_task_id(task, f'{role_brief + cold_brief(task, step) if cold else ""}'
            f'{selfrun.brief(task, role)}{STATE_BRIEF}{ASK_BRIEF}{WAIT_BRIEF}{EVIDENCE_BRIEF if role == "build" else ""}{review_page_line(task) if role == "build" else ""}{bench_line(task, role)}{DESIGN_BRIEF if role in ("build", "grill") else ""}{metrics_line(task, role)}{verifier_line(role)}'
            f'{animation_line() if role in ANIMATION_ROLES else ""}'
            f'Task {task.id}: {task.title}\nStep: {step}. Role: {role}.\n'
            f'Read the issue first: gh issue view {task.number} -R {task.repo}\n'
            f'Owner approvals so far: {", ".join(sorted(task.approvals)) or "none"}.\n'
            f'{role_brief if not cold else ""}{stack_line(task, role)}{conflict_message(task) if role == "build" else ""}'
            f'{feedback.pointers(task.repo)}{answers}'))


def signal_line(task: Task, role: str) -> str:
    return SIGNAL_BRIEF.format(n=task.number) if role == 'build' and getattr(task, 'signal', False) else ''


def bench_line(task: Task, role: str) -> str:
    return BENCH_BRIEF.replace('<task>', task.id) if role == 'build' and task.repo.endswith('/software-factory') else ''


def stack_line(task: Task, role: str) -> str:
    from . import stack
    return stack.brief(task) if role == 'build' else ''


EVIDENCE_BRIEF = ('Build this one ticket the way /implement-spec\'s implementer steps say, with the evidence rule (ADR 0029, owner, 6 Dec 2026): '
                  '(1) confirm your branch is based on the base (main, or the stack base) before you start; (2) for a ticket that affects a rendered UI or '
                  'user flow follow /implement\'s ui-checks before editing; (3) merge the base tip into your branch before worker_done; (4) for every behaviour '
                  'change choose the evidence and declare it in the PR body. First ask, in this order, and stop at the first yes: is it prompt text, UI copy, '
                  'config values, styling or layout (kind d: "No test: <which>", the critic judges it); is it a bug fix or logic with an independent oracle (a '
                  'spec, a worked example, a boundary: kind a, a unit test at a public seam, or an integration test with the real collaborator when the risk is '
                  'at a boundary); does it only exist when assembled, a user flow (kind b: a verification run with the repo\'s verify skill, created once with '
                  '/create-verification-skill when the repo has none, kept current with /maintain-verification-skill; the design doc may name it); is a bug '
                  'costly where tests only sample, a state machine, concurrency, retries or a parser (kind c: a formal check, /statechart or '
                  '/create-formal-verification-skill, as the design doc names; when the PR changes a modelled flow (a models/ spec, or the design doc\'s model), '
                  'update the model and run what the statechart skill\'s "Tie the model to the code" says: handlers, path replays, the trace; a rule that breaks is a Must-Fix, '
                  'and the review page shows the chart before and after with the rules and bounds); else write nothing. Prefer no new test over a bad test: a test that restates '
                  'the code, text-matches a prompt or doc, mocks the system under test, needs a test-only seam, sleeps, or asserts nothing is a Must-Fix for the critic. '
                  'A time budget the ticket states ("a 4-bar window under 50 ms") is built as a perf-tagged measurement run alone after the other suites, never as '
                  'an assertion in the default test tier; a bound of 10 s or more used only to catch a hang is fine anywhere (sf#747). '
                  'Kind a is /tdd (pstack\'s scope: bug fixes and independent-oracle logic), one slice at a time: commit the test first with a stub so it fails on its '
                  'assertion (a missing import or name is not red), quote the failure, then the implementation in a later commit; committed tests are never bent. '
                  'Write the PR body with the pr skill, with the sections the check reads. PR body: a "Red" section with one line per test the PR adds, `path::Class::test_name: <the failing output>`, and/or "Verification run: <what it '
                  'drove, where the evidence is>", "Formal check: <model and rules>", "No test: <exception>". Before worker_done run `bin/dispatch test-evidence '
                  '<task> --pr <n> --repo-dir <your checkout>`: it checks each Red test from git (failed at the commit that added it, for the behaviour, passes at '
                  'the head) and writes red.json for the review page, which also shows a verification or formal run when there is one. When it fails, fix and run it again.\n')


# The Waiting rule, one text for task briefs and for the workers GOD starts (god/router/tools.mjs appends it to theirs; sf#877)
WAIT_BRIEF = (ROOT / 'god' / 'router' / 'wait-rule.md').read_text()


STATE_BRIEF = ('At every owner gate and at worker_done, write the state comment on the issue (ADR 0023): `bin/dispatch state <task> --at '
               '<gate or worker-done> --decided "<the owner\'s words>" --done "<PR, head, page>" --next "<what happens next>" '
               '[--notes "<what a new session must know>"]`. Nothing a later step needs may live only in this session.\n')


PROTOTYPE_MSG = ('The task has screens and no approved prototype, so the prototype comes before the build. Build it as if real in the app '
                 '(impeccable, the repo\'s DESIGN.md), show it on a grill-with-ui page (its Visualize step), then run `bin/dispatch '
                 'worker-done <task> --role prototype --preview <that page url>`. The owner gets it in Chrome with Go / Change; the build '
                 'step comes to you after Go.\n')


CRITIC_NUDGE = ('Verify waits on your critic decision and none is recorded for your PR. Judge your own diff by size and risk, then run '
                '~/Workspace/software-factory/bin/critic-decide --pr {repo}#{pr} --decision big|small --why "<size and risk>".\n')

CRITIC_CHILD = ('Your critic decision was big, so the PR gets one independent review, and you run it (ADR 0024: one implementor per '
                'ticket; no separate verify session). Use the pi-subagents reviewer on the frozen head of PR {repo}#{pr}: a fresh child '
                'with no history of this work (its model is pinned in ~/.pi/agent/settings.json), never an Orca worker. When the `subagent` tool is '
                'not in your session, run `~/Workspace/software-factory/bin/critic-decide --pr {repo}#{pr} --decision big --why "<size and risk>" '
                '--no-subagent-tool` (and add `--no-subagent-tool` to a later `--fix-of` call) and wait for the queued critic it starts; never improvise a critic with `pi -p` or `claude -p`. Run `bin/dispatch test-evidence {repo}#{n} '
                '--pr {pr}` first and give the critic the Tests section of ~/Workspace/software-factory/sdlc/roles/review.md as its rubric, with '
                'the test-evidence.json it wrote (red check, static flags, mutation facts); the code-review skill on both axes (standards, spec) plus that rubric. Fix every Must-Fix it finds in this same session '
                'and push, then run `~/Workspace/software-factory/bin/critic-decide --pr {repo}#{pr} --fix-of <the head the critic read>`: when '
                'the fix touches a screen, tenant access or money it says SECOND, and you run one second and last critic the same way on the fix '
                'diff only (owner, 6 Dec 2026), fix its Must-Fix and push with no third; else no second critic. Record its Should-Fix list with '
                '`bin/dispatch should-fix {repo}#{n} --pr {pr} --manifest <its review-manifest.json>` (or one `--item "P2 | what | where"` each); '
                'the dispatcher files each as an issue when the PR merges (#664). Then rebuild the review page and '
                'run `bin/dispatch worker-done {repo}#{n} --role verifier`. When the critic finds a '
                'problem you cannot fix, run `bin/dispatch verify-failed {repo}#{n} --why "<what failed>"`.\n')

ASK_BRIEF = ('A question for the owner is never an Orca ask or a Needs-you card: run `bin/dispatch ask <task> --question "<one line ending in ?>" '
             '--option "<recommended> (recommended) | <what it leads to>" --option "<choice> | <what it leads to>" --context "<what is being decided and why now, what you found>" [--visual <html file>] --worker <your dispatch id>` (2 to 4 --option flags, recommended first). Conflicts, rebases, lockfiles, CI flakes and docs-only merges are never his: handle them yourself. Write the question and context for the owner in product words (what is being decided and what each choice does to the product); file, function and command names go only on a last Refs line, and only the context of this task goes on the page. Never ask without context; show it as a picture (a prototype, an archify graph) when one fits, else in words. It opens a page '
             'in his Chrome and his answer comes back to you as a message; end your turn and wait for it. `orca orchestration ask` is for agent-to-agent questions only.\n')


def changed(task: Task, step: str) -> str:
    """The one thing that changed, named for a warm thread (owner, 5 Dec 2026: a wake-up carries only what changed)."""
    pr = task.artifacts.get('pr')
    if step == 'critic-decide':
        return f'PR #{pr} is up at head {(getattr(task, "head", None) or "?")[:8]} and no critic decision is recorded for it'
    if step == stepmod_self_grill():
        return 'software-factory work never waits on the owner (owner, 8 Dec 2026), so no grill page opens for him'
    if step.startswith('verify:'):
        return f'PR #{pr} head is {(getattr(task, "head", None) or "?")[:8]} (patch {step[7:]}), not verified yet, and your critic decision was big'
    move = getattr(task, 'last_move', ())
    src, to, note = (tuple(move) + ('', '', ''))[:3] if move else ('', '', '')
    if to == step and src in ('verify',) and note:
        return f'verify sent it back to {step}: {note}'
    if to == step and src == 'merge-gate' and note.startswith(CONFLICT_NOTE):
        if 'merge' in task.approvals:
            return f'the owner approved the merge of PR #{pr}, but it hit a {note}'
        return f'PR #{pr} waits at the merge gate and hit a {note}'
    if to == step and src == 'merge-gate':
        return f'the owner sent it back from the review page: {note or "see the issue"}'
    if to == step and note.startswith('the PR changes UI files'):
        return note
    if to == step == 'build' and src == 'done' and getattr(task, 'signal', False):
        prs = str(task.artifacts.get('signal-prs') or '').split(',')[-1]
        return f'the night watch says the error is still firing on production after PR #{prs} merged; build one more fix on this ticket (a new PR)'
    if step == 'build':
        got = [g for g in ('grill', 'prototype') if g in task.approvals]
        return f'the owner approved the {" and the ".join("spec" if g == "grill" else g for g in got) or "spec"}'
    if to == step and note:
        return f'{src} -> {step}: {note}'
    return f'the task reached step {step}'


STEP_TODO = {
    'build': 'Build the approved spec into one PR on this thread with `/implement` and the evidence rule (the first message has it: Red tests with `bin/dispatch test-evidence`, a verification run, a formal check or a named exception), then run critic-decide and build the review page.',
    'prototype': None,
}


CONFLICT_MSG = ('PR #{pr} conflicts with main: {why}\n'
                'Check out the PR branch, merge origin/main, resolve the conflicts (keep both sides\' intent; regenerate generated files such as '
                'migration snapshots and journals), run the tests and push. Where the conflict is in code, your change meets another PR\'s: write a '
                'joint test that runs your change and that PR\'s together (red first when you can) and push it with the fix; worker-done refuses a '
                'conflict fix in code whose new commits add or change no test (owner, 8 Dec 2026). Then run `bin/dispatch worker-done {repo}#{n} '
                '--role build --pr {pr} --review-page <the review page already recorded> --repo-dir <the PR branch checkout>`. A conflict fix is '
                'no change otherwise (owner, 7 Dec 2026): no critic, no critic-decide, no test evidence, no new review page. The owner\'s open page, which says "Updating with main" with Merge off, gets Merge back for '
                'the new head; his Merge, if he gave it, stands and the new head merges with no new owner page. Conflicts are never the owner\'s: '
                'do not ask him.\n')


def conflict_message(task: Task) -> str:
    """The conflict hand-back (#622): the same instructions for a resumed build worker and a fresh one; '' when the task is not one."""
    move = tuple(getattr(task, 'last_move', ()) or ())
    if len(move) != 3 or move[1] != 'build' or not move[2].startswith(CONFLICT_NOTE):
        return ''
    met = (task.artifacts.get('conflict-joins') or '').splitlines()
    return (CONFLICT_MSG.format(repo=task.repo, n=task.number, pr=task.artifacts.get('pr', '<n>'), why=move[2][len(CONFLICT_NOTE):].lstrip(': '))
            + (f'Your change meets main here: {"; ".join(met)}. The joint test runs your change and that PR\'s together.\n' if met else ''))


def _message(task: Task, step: str, role: str) -> str:
    """A warm thread gets what changed and what to do, never the whole brief again (only a cold thread gets the ledger brief)."""
    head = f'Task {task.id}: {changed(task, step)}.\n'
    if step == 'build' and conflict_message(task):
        return head + conflict_message(task)
    if step == 'critic-decide':
        return with_skill_paths(head + CRITIC_NUDGE.format(repo=task.repo, pr=task.artifacts.get('pr', '<n>')))
    if step == 'prototype':
        return with_skill_paths(head + PROTOTYPE_MSG)
    if step == stepmod_self_grill():
        return with_skill_paths(head + selfrun.GRILL_BRIEF)
    if step.startswith('verify:'):
        return with_skill_paths(head + CRITIC_CHILD.format(repo=task.repo, pr=task.artifacts.get('pr', '<n>'), n=task.number))
    todo = STEP_TODO.get(step) or f'Do the {role} step; the owner\'s answers are on the issue (gh issue view {task.number} -R {task.repo}).'
    return head + todo + '\n' + signal_line(task, role) + (selfrun.brief(task, role) + EVIDENCE_BRIEF + review_page_line(task) + bench_line(task, role) + DESIGN_BRIEF + metrics_line(task, role) if role == 'build' and 'build' not in _told(task) else '') + verifier_line(role)


def _told(task: Task) -> tuple:
    return tuple(s for w in getattr(task, 'workers', ()) for s in w.sent)


def message(task: Task, step: str, role: str) -> str:
    return with_task_id(task, _message(task, step, role))


NEEDS_CALLER = {'send', 'worker-start', 'run-use', 'reply'}


def _caller(cmd) -> list:
    """Orca names the caller of send, worker-start and run-use from the live session (ORCA_AGENT_SESSION_ID or ORCA_TERMINAL_HANDLE).
    The 10-minute tick runs from launchd with neither, and every one of those commands failed with no_active_sender_terminal
    (acceptance test, 4 Dec 2026), so it speaks as GOD's bot (DISPATCH_ORCA_FROM, default bot:GOD): workers' reports reach GOD's chat."""
    if len(cmd) < 2 or cmd[0] != 'orchestration' or cmd[1] not in NEEDS_CALLER or '--from' in cmd:
        return []
    if os.environ.get('ORCA_AGENT_SESSION_ID') or os.environ.get('ORCA_TERMINAL_HANDLE'):
        return []
    caller = os.environ.get('DISPATCH_ORCA_FROM', 'bot:GOD')
    return ['--from', caller] if caller else []     # set and empty: the caller's own identity (a bare '--from ' was refused, 9 Dec 2026)


# A machine's Orca runtime that does not answer the Mac (sf#731, ADR 0034): Orca's error codes, never the machine's name
OUTAGE = re.compile(r'remote_runtime_unavailable|runtime_timeout|Could not connect to the remote Orca runtime|'
                    r'Remote Orca runtime closed the connection', re.I)


ORCA_TIMEOUT = 120


def _orca(cmd, machine: str = 'local') -> str:
    """One Orca call. A call with --environment <m> to a machine already down this tick is not made; one that fails with an outage
    error marks the machine down (reach.mark_down) and raises MachineDown. The Mac's own Orca failing stays an OrcaError."""
    from . import reach
    target = cmd[cmd.index('--environment') + 1] if '--environment' in cmd[:-1] else None
    if target and target != 'local' and target in reach._down:
        raise MachineDown(target, f'{target}: its Orca did not answer earlier this tick: {reach._down[target]}')
    full = ['orca', *cmd, *_caller(cmd)]
    try:        # a hung Orca is a failed call, never a hung tick or page request (PR #953 review, round 2)
        done = subprocess.run(full, capture_output=True, text=True, check=False, timeout=ORCA_TIMEOUT)
    except subprocess.TimeoutExpired:
        raise OrcaError(f'{" ".join(full)}: no answer in {ORCA_TIMEOUT} s')
    if done.returncode:
        message = f'{" ".join(full)}: {(done.stderr or done.stdout).strip()}'
        if target and target != 'local' and OUTAGE.search(message):
            reach.mark_down(target, (done.stderr or done.stdout).strip(), LOG_STATE)
            raise MachineDown(target, message)
        raise OrcaError(message)
    return done.stdout


def _env(machine: str) -> list:
    return [] if machine == 'local' else ['--environment', machine]


FENCED = re.compile(r'consumer_fenced', re.I)


OWN_RUN = re.compile(r'worker_cannot_coordinate_own_run')


def own_run_refusal(err) -> bool:
    """True when an Orca error is the own-Run refusal: a worker's command reached a step only the dispatcher may run (sf#703)."""
    return bool(OWN_RUN.search(str(err)))


NO_TERMINAL = re.compile(r'stable_pane_required|no_active_sender_terminal')


def cannot_coordinate(err) -> bool:
    """True when Orca refused because this process may not coordinate the Run: a worker's own Run (sf#703), or a caller with no live
    Orca terminal (sf#807: the page server's tick sent --from bot:GOD). Never a fault in the task: the loop does the step next."""
    return own_run_refusal(err) or bool(NO_TERMINAL.search(str(err)))


WORKSPACE_REMOVED = re.compile(r"workspace Dispatch ctx_[0-9a-f]+'s worker ran in was removed")


class WorkspaceGone(OrcaError):
    """Orca refused a message: the worker's workspace was removed (sf#832). The task needs a fresh worker, not a fix issue."""


def may_coordinate(run: str) -> bool:
    """One run-use as this caller. False on the own-Run refusal (Orca applies nothing); True when bound; another Orca error raises."""
    try:
        _bind(run)
    except OrcaError as err:
        if own_run_refusal(err):
            return False
        raise
    return True


def _bind(run) -> None:
    """Bind this caller to the Run on the Mac: a plain run-use, never --environment, which a VM refuses (session_caller_host_boundary,
    ADR 0004). Orca checks the fence on the Mac for a VM call too (sf#625: worker-start --on brother-vm was fenced)."""
    _orca(['orchestration', 'run-use', '--id', run])


def _fenced_retry(cmd: list, run) -> str:
    """Run cmd; when Orca answers consumer_fenced (GOD's chat shares the bot:GOD caller and rebound it between the bind and the call),
    bind again and run it once more. A second fence, or any other error, raises (sf#625)."""
    try:
        return _orca(cmd)
    except OrcaError as err:
        if not run or not FENCED.search(str(err)):
            raise
    _bind(run)
    return _orca(cmd)


def dispatcher_run(config=None, machine: str = 'local') -> Optional[str]:
    """The dispatcher Run for a machine: dispatcher.yaml machines.<machine>.run (ADR 0045). The only Run start, resume, send and settle
    record or bind; never a Run number another machine's Orca reports. None when the config names none or cannot load."""
    from . import steps as stepmod
    try:
        machines = (config or CONFIG or stepmod.load_config()).machines
    except (stepmod.ConfigError, OSError):
        return None
    m = machines.get(machine)
    return m.run if m else None


def this_machine(config=None) -> Optional[str]:
    """The machine this command runs on: the dispatcher.yaml entry whose host is this host's short name; else local on a Mac (the only
    Mac is the dispatcher's); None when unknown, so a VM never records itself as local (sf#897: carehub#1279 to #1285)."""
    import socket
    from . import steps as stepmod
    try:
        machines = (config or CONFIG or stepmod.load_config()).machines
    except (stepmod.ConfigError, OSError):
        machines = {}
    here = socket.gethostname().split('.')[0].lower()
    for name, m in machines.items():
        if m.host and m.host.split('.')[0].lower() == here:
            return name
    return 'local' if sys.platform == 'darwin' else None


@dataclass(frozen=True)
class MacRecord:
    """The Mac's own Orca record of a worker (worker-show without --environment)."""
    run: Optional[str]      # its runId: the Run the Mac knows the worker under
    machine: str            # its 'server', else 'local'


NO_DISPATCH = re.compile(r'dispatch_not_found|worker not found|Worker Dispatch \S+ was not found', re.I)
RUN_NOT_FOUND = re.compile(r'run_not_found')


def mac_record(dispatch: str) -> Optional[MacRecord]:
    """`orca orchestration worker-show --dispatch <d> --json` on the Mac, never --environment, following handedOnTo. None when the Mac's
    Orca does not know the worker (a gone worker, ADR 0041); any other Orca error raises."""
    try:
        st = status(WorkerRef(dispatch=dispatch, run=None, machine='local', role='', step=''), raw=True)
    except OrcaError as err:
        if NO_DISPATCH.search(str(err)) and not isinstance(err, MachineDown):
            return None
        raise
    return MacRecord(run=st.get('runId') or None, machine=st.get('server') or 'local')


def _send(machine: str, run, args: list, ref: Optional[WorkerRef] = None) -> Optional[WorkerRef]:
    """Bind the Run on the Mac, then send (ADR 0004), on every machine (sf#625). A VM worker is reached with `send --on <machine>`:
    send --environment is refused as agent_server_route_refused (acceptance test, 4 Dec 2026), so the Run goes with --run.
    A bind refused for want of an Orca terminal (stable_pane_required: the review and ask page servers, 8 Dec 2026) is skipped and the
    send made with --run, which Orca takes: before, every owner comment from a page went "Not sent".
    A run_not_found on the bind is a wrong record first (ADR 0045, sf#897): the worker is read again from the Mac's own Orca and, when
    the Mac knows it, its Run (else the dispatcher Run of its machine) is bound and the message goes there; the corrected ref is
    returned for the caller to record. Once per bind (owner, 8 Dec 2026: "Keep the line"): a second refusal raises. A worker the Mac
    does not know raises the first error, which the gone-worker rule reads (ADR 0041)."""
    healed = None
    if run:
        try:
            _bind(run)
        except OrcaError as err:
            if NO_TERMINAL.search(str(err)) and not isinstance(err, MachineDown):
                pass        # outside Orca: the send's --run names the Run
            elif ref is None or isinstance(err, MachineDown) or not RUN_NOT_FOUND.search(str(err)):
                raise
            else:
                mac = mac_record(ref.dispatch)
                fixed = mac and (mac.run or dispatcher_run(None, mac.machine))
                if not fixed:
                    raise
                _bind(fixed)
                healed = replace(ref, run=fixed, machine=mac.machine)
                machine, run = healed.machine, fixed
    on = [] if machine == 'local' else ['--on', machine]
    _fenced_retry(['orchestration', 'send', *on, *args, *(['--run', run] if run else [])], run)
    return healed


def start(task: Task, role: str, step: str, worker, machine: str, run, state: Path, cold: bool = False, why: str = '') -> WorkerRef:
    briefs = Path(state) / 'briefs'
    briefs.mkdir(parents=True, exist_ok=True)
    file = briefs / f'{task.repo.replace("/", "__")}-{task.number}-{role}.md'
    file.write_text(brief(task, role, step, answers=why, cold=cold, machine=machine))
    cmd = ['orchestration', 'worker-start', '--spec-file', str(file), '--agent', worker.agent, '--worktree', 'new-top-level',
           '--name', f'{task.repo.split("/")[1]}-{task.number}-{role}', '--repo', f'name:{task.repo.split("/")[1]}',
           '--task-title', task.title[:80], '--json']
    if role == 'build' and task.artifacts.get('stack-base') and not task.artifacts.get('stack-retargeted'):
        cmd += ['--base-branch', f'origin/{task.artifacts["stack-base"]}']     # a stacked ticket starts on its blocker's branch (ADR 0028)
    if worker.model:
        cmd += ['--model', worker.model]
        if worker.effort:
            cmd += ['--effort', worker.effort]
    if machine != 'local':
        cmd += ['--on', machine]    # the VM's own Orca; never --item, which is a Mac item number (ADR 0002)
    if run:
        cmd += ['--run', run]
    if run:
        _bind(run)    # the Run first, every time and on every machine (ADR 0004): else consumer_fenced (#618, sf#625)
    out = _fenced_retry(cmd, run)
    ctx = re.search(r'ctx_[0-9a-f]+', out)
    if not ctx:
        raise OrcaError(f'worker-start printed no dispatch id: {out.strip()[:200]}')
    _wake('start', task.id, role=role, step=step, why='cold' if cold else (why or 'new'))
    run_id = re.search(r'run_[0-9a-f]+', out)
    ref = WorkerRef(dispatch=ctx.group(0), run=run_id.group(0) if run_id else run, machine=machine, role=role, step=step, sent=(step,))
    _contain(ref)
    return ref


def _workspace(ref: WorkerRef) -> Optional[str]:
    """The worker's workspace ('<repo id>::<path>'), or None when Orca does not say."""
    try:
        return status(ref).workspace
    except OrcaError:
        return None


def _contain(ref: WorkerRef) -> None:
    """ADR 0035 item 4 (sf#796): the new worker's terminals get their 4 GB cap on its machine (Linux; the Mac has the spawn gate).
    Never fails the start: housekeeping caps it again within 10 minutes."""
    where = _workspace(ref)
    if where and not where.startswith('folder:'):
        contain.cap(ref.machine, workspace=where)


@dataclass(frozen=True)
class Status:
    """What `orca orchestration worker-show --json` says about one worker. Fields Orca does not give stay None."""
    live: bool
    stage: str
    run: Optional[str]
    terminal: Optional[str]
    finished_at: Optional[float]      # epoch seconds
    context_tokens: Optional[int]
    workspace: Optional[str] = None   # '<repo-id>::<path>' or 'folder:<id>'
    state: Optional[str] = None       # Orca's task state: ready, succeeded, failed, stopped (someone ended it), ...
    liveness: Optional[str] = None    # live, exited (the agent process is gone: no background job of its can wake it), unverifiable
    progress_at: Optional[float] = None   # its last progress note (progressUpdatedAt), epoch seconds

    @property
    def awaiting_agent(self) -> bool:
        return self.stage == 'awaiting_agent'


def _epoch(value) -> Optional[float]:
    if value in (None, ''):
        return None
    if isinstance(value, (int, float)):
        return value / 1000 if value > 1e12 else float(value)
    try:
        return datetime.fromisoformat(str(value).replace('Z', '+00:00')).timestamp()
    except ValueError:
        return None


def status(ref: WorkerRef, raw: bool = False):
    """The worker's state. Each message to a settled worker is a follow-up dispatch, and the old id reads settled and unverifiable,
    so the newest dispatch in the handedOnTo chain is the one that says whether the session is warm (acceptance test, 4 Dec 2026:
    a warm primary thread looked cold and the build step started a new session)."""
    dispatch, d = ref.dispatch, {}
    for _ in range(20):
        out = _orca(['orchestration', 'worker-show', '--dispatch', dispatch, '--json', *_env(ref.machine)])
        try:
            data = json.loads(out)
        except ValueError:
            raise OrcaError(f'worker-show for {dispatch} printed no JSON: {out.strip()[:200]}')
        d = data.get('result', data)
        nxt = d.get('handedOnTo') if isinstance(d, dict) else None
        if not nxt or nxt == dispatch:
            break
        dispatch = nxt
    if raw:
        return d if isinstance(d, dict) else {}
    tokens = d.get('contextTokens')
    return Status(live=d.get('liveness') == 'live', stage=d.get('stage') or '', run=d.get('runId'), terminal=d.get('terminal'),
                  finished_at=_epoch(d.get('finishedAt') or d.get('settledAt')),
                  context_tokens=tokens if isinstance(tokens, int) else None, workspace=d.get('workspace'), state=d.get('state'),
                  liveness=d.get('liveness'), progress_at=_epoch(d.get('progressUpdatedAt')))


GONE = re.compile(r'not found|no such|unknown|does not exist|consumer_fenced|fenced|gone', re.I)


def status_or_gone(ref: WorkerRef) -> Status:
    """status(), except that a worker Orca no longer knows (deleted, fenced) reads as gone, which sends the primary thread to a fresh
    session (ADR 0023). Any other Orca error still stops the tick."""
    try:
        return status(ref)
    except MachineDown:
        raise                   # an outage is never a gone worker (sf#731)
    except OrcaError as err:
        if GONE.search(str(err)):
            return Status(live=False, stage='gone', run=ref.run, terminal=None, finished_at=0.0, context_tokens=None)
        raise


def warm(st: Status, now: float, warm_minutes: int, small_tokens: int) -> bool:
    """ADR 0014: live, or finished less than `warm_minutes` ago, or context under `small_tokens`. Unknown values never count as warm."""
    if st.live:
        return True
    if st.finished_at is not None and now - st.finished_at < warm_minutes * 60:
        return True
    return st.context_tokens is not None and st.context_tokens < small_tokens


def choose(task: Task, ref: WorkerRef, st: Status, now: float, warm_minutes: int, small_tokens: int) -> str:
    """'resume' or 'fresh'. The primary thread is always resumed, warm or cold, and replaced only when Orca says it is gone (ADR 0019;
    owner, 5 Dec 2026: "a bunch of sessions" per task came from the old 1 h / 50k rule still applied to it). The fresh session is briefed
    from the issue, its state comments, the PR and git (ADR 0023). Other workers keep the warm rule of ADR 0014."""
    if ref in (task.primary, task.design, task.implementor):
        return 'fresh' if st.stage == 'gone' else 'resume'
    if warm(st, now, warm_minutes, small_tokens):
        return 'resume'
    return 'fresh'


def resume(task: Task, ref: WorkerRef, step: str, role: str, st: Status, state: Path) -> Optional[WorkerRef]:
    """Bind this caller to the worker's Run, then send. The Run comes first, every time (ADR 0004): a send from a caller bound to
    another Run is refused as consumer_fenced. The Run is the one on record, else the dispatcher Run of the worker's machine; never
    st.run, which a worker-show --environment <vm> answers with the VM's own Run number (sf#897). Returns the corrected ref when
    the bind was healed (see _send), for the caller to record."""
    run = ref.run or dispatcher_run(None, ref.machine)
    if not run:
        raise OrcaError(f'{ref.dispatch} has no Run to bind')
    msgs = Path(state) / 'briefs'
    msgs.mkdir(parents=True, exist_ok=True)
    file = msgs / f'{task.repo.replace("/", "__")}-{task.number}-{ref.role}-{step}-message.md'
    file.write_text(message(task, step, role))
    try:
        healed = _send(ref.machine, run, ['--to', f'dispatch:{ref.dispatch}', '--subject', f'{task.id}: step {step}',
                                          '--body-file', str(file), '--type', 'dispatch'], ref)
    except OrcaError as err:
        if WORKSPACE_REMOVED.search(str(err)) and not isinstance(err, MachineDown):
            raise WorkspaceGone(str(err)) from err
        raise
    _wake('resume', task.id, role=role, step=step, why=changed(task, step)[:200])
    return healed


PROMPTS = re.compile(r'trust|sign[ -]?in|log[ -]?in|authenticat|permission|allow|approve|\(y/n\)|\[y/n\]|press enter|'
                     r'^\s*[❯>]\s*\d\.|^\s*\d\.\s+(yes|no)\b|select', re.I | re.M)


def stuck_prompt(ref: WorkerRef, st: Status) -> Optional[str]:
    """The prompt text when a not-ready worker's screen shows one (trust, sign-in, permission, a menu), else None."""
    if not st.terminal:
        return None
    out = _orca(['terminal', 'read', '--terminal', st.terminal, '--screen', *_env(ref.machine)])
    lines = [l for l in out.splitlines() if l.strip()]
    return '\n'.join(lines[-8:]) if PROMPTS.search(out) else None


def send(ref: WorkerRef, subject: str, body_file: Path, task_id=None) -> Optional[WorkerRef]:
    """Send the worker a message (the reasons its report was bounced): bind its Run first, every time (ADR 0004). Returns the corrected ref when the bind was healed (see _send), for the caller to record."""
    # --type handoff: a send without a type is a status note, which never wakes the worker (7 Dec 2026: a bounced report sat unread)
    healed = _send(ref.machine, ref.run, ['--to', f'dispatch:{ref.dispatch}', '--subject', subject, '--body-file', str(body_file), '--type', 'handoff'], ref)
    _wake('send', task_id, why=subject[:200])
    return healed


def to_god(task_id: str, body_file: Path) -> None:
    """A Send the worker could not take goes to GOD's chat, whose SOUL routes it with `god work` (owner, 8 Dec 2026: every Send on an
    owner page reaches the worker or GOD, never "Not sent")."""
    body = f'The worker of {task_id} was not reachable, so this comes to you. Route it with `god work`, with these words.\n\n'
    _orca(['orchestration', 'send', '--to', 'bot:GOD', '--type', 'handoff', '--subject', f'Owner on {task_id}: worker not reachable'[:140],
           '--body', body + Path(body_file).read_text()])


def stop(ref: WorkerRef) -> None:
    """End a worker: a design session whose tickets are all merged or closed (ADR 0026). A VM worker is stopped by the VM's own Orca:
    the Mac's --environment call is refused as session_caller_host_boundary (6 Dec 2026, five closed paino and software-factory
    sessions on brother-vm stayed live). Then everything in its workspace ends at once (ADR 0035 item 1, sf#796): Orca stops the
    agent's terminal, never the servers and daemons the worker detached from it."""
    where = _workspace(ref)
    if ref.machine == 'local':
        _orca(['orchestration', 'worker-stop', '--dispatch', ref.dispatch])
    else:
        done = subprocess.run(['ssh', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=10', ref.machine,
                               f'orca orchestration worker-stop --dispatch {ref.dispatch} --json'], capture_output=True, text=True, check=False)
        if done.returncode:
            raise OrcaError(f'worker-stop {ref.dispatch} on {ref.machine}: {(done.stderr or done.stdout).strip()[:300]}')
    if where and not where.startswith('folder:'):
        contain.end(ref.machine, where)


FINISHED = ('succeeded', 'failed', 'stopped', 'canceled', 'cancelled', 'abandoned')


def owner_words(dispatch: str, subject: str, body_file: Path) -> bool:
    """The owner's words from a page, as an Orca message to the live worker, sent in the click's own request (owner, 9 Dec 2026).
    The caller is the coordinator that owns the worker's Run (run-show coordinator_handle), which Orca accepts as --from from a process
    with no Orca session of its own (the page server, 9 Dec 2026), else GOD's bot, whose chats coordinate the other Runs (a chat cannot
    be named as a caller: session_caller_chat_not_declarable). False when no worker is live or Orca refuses: a finished worker's message
    is a follow-up only a bound coordinator may start (consumer_fenced), so the caller puts the words on the issue."""
    try:
        st = status(WorkerRef(dispatch=dispatch, run=None, machine='local', role='', step=''), raw=True)
        if st.get('liveness') != 'live' or st.get('state') in FINISHED:
            return False
        run = json.loads(_orca(['orchestration', 'run-show', '--id', st['runId'], '--json', '--full'])) if st.get('runId') else {}
    except (OrcaError, ValueError):
        return False
    caller = ((run.get('result') or {}).get('run') or {}).get('coordinator_handle') or os.environ.get('DISPATCH_ORCA_FROM') or 'bot:GOD'
    on = [] if (st.get('server') or 'local') == 'local' else ['--on', st['server']]
    from .host import server_env        # this process's own Orca identity would refuse another --from (consumer_fenced)
    try:
        done = subprocess.run(['orca', 'orchestration', 'send', *on, '--to', f'dispatch:{st.get("dispatchId") or dispatch}', '--type',
                               'handoff', '--subject', subject[:140], '--body-file', str(body_file), '--from', caller],
                              capture_output=True, text=True, env=server_env(), check=False, timeout=30)
    except (subprocess.TimeoutExpired, OSError):
        return False        # a hung Orca refused it: his words go on the issue
    return done.returncode == 0


def reply(message_id: str, text: str) -> None:
    """Answer a worker's `orchestration ask` with the owner's answer (the id of its mail)."""
    _orca(['orchestration', 'reply', '--id', str(message_id), '--body', text])


def open_thread(ref: WorkerRef) -> None:
    """Bring the worker's terminal to the front in Orca (the review page's link to the worker that built the PR)."""
    st = status(ref)
    if not st.terminal:
        raise OrcaError('The worker has no open terminal.')
    try:
        _orca(['terminal', 'switch', '--terminal', st.terminal, *_env(ref.machine)])
    except OrcaError:
        # a chat worker (structworker_...) is not a terminal (owner, 5 Dec 2026: Open in Orca did nothing): open its worktree, where its chat is
        where = st.workspace or ''
        path = where.split('::', 1)[1] if '::' in where else ''
        if not path:
            raise
        _orca(['worktree', 'activate', '--worktree', f'path:{path}', *_env(ref.machine)])
    bring_orca_forward()


def bring_orca_forward() -> None:
    """Orca has no deep link to a terminal (#604): `terminal switch` picks the tab, `open -a Orca` raises the window. Never fatal."""
    if sys.platform == 'darwin':
        subprocess.run(['open', '-a', 'Orca'], capture_output=True, check=False)
