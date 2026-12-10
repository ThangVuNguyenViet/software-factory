"""The task ledger on GitHub issues (ADR 0002): labels step:<name>, approved:<gate>; workers and artifacts in one comment block.
Labels read as triggers are only those in TRIGGER_LABELS (tests/test_dispatch_labels.py fails on any other): whether a task has screens is
read from facts (dispatcher/ui.py), never from the `ui` label, which is written for people to see.
The tracker is the truth; nothing here is cached between ticks. The only writer of step labels is move().

A gate counts as approved only with both halves (spec: "each backed by an answer comment"): the approved:<gate> label and an
"Approved <gate> by" answer comment posted after the task last arrived at the gate step ("dispatch: <from> -> <gate step>:").
A label alone (an agent's gh call, a crash inside approve) or an answer from an earlier visit to the gate passes nothing."""
from __future__ import annotations

import json
import re
import subprocess
import time
from dataclasses import dataclass, field, replace
from typing import Optional, Tuple

from . import metrics, shouldfix as shouldfixmod, steps as stepmod, ui as uimod

WORKERS_MARK = '<!-- dispatch:workers -->'
DESIGN_ROLES = stepmod.DESIGN_ROLES
STATE_MARK = '<!-- dispatch:state -->'   # a state comment (ADR 0023)
STATE_AT = re.compile(r'^State at ([\w-]+)')
PENDING = 'pending'          # WorkerRef.dispatch while worker-start runs; a tick that finds it starts nothing
ANSWER = re.compile(r'^Approved (\w+) by ')
ARRIVAL = re.compile(r'^dispatch: \S+ -> (\S+):')
RETURN = re.compile(r'^dispatch: (\S+) -> (\S+): ?(.*)', re.S)
SENDBACK = re.compile(r'^Owner answered "Send back"[.:]?\s*(.*)', re.S)
RESET = 'Rework count reset by owner.'
LOST_MARK = 'dispatch: resumed:'   # the tick replaced a lost worker (sf#702); each counts toward the rework cap, so a loop stops
OWNER_ANSWER = re.compile(r'^Owner answered "([^"]+)"')
STOPPED = 'needs:owner'
ASK_MARK = '<!-- dispatch:ask id='
ASK_ANSWER_MARK = '<!-- dispatch:ask-answer id='
RELEASE_STALLED = 'release-stalled'     # the night watch's: a signal ticket's merged fix is not on production (carehub#1268, sf#898)
MOVED: dict = {}     # task id -> the Task as this tick moved it; the tick's end tidies with it (paino#164: its new page was stopped)
# friction, retro: ADR 0025; night-watch and signal: the night watch's signal ticket (carehub ADR-0020, owner 7 Dec 2026, sf#830), labels code
# writes; release-stalled: the night watch's too, a fact it writes and takes off (carehub#1238 Q5, sf#898)
TRIGGER_LABELS = ('step:', 'on:', 'approved:', 'pin', 'fix', 'separate', 'friction', 'retro', STOPPED, 'night-watch', 'signal', RELEASE_STALLED)   # prefixes and names parse_task may read


class GateRefused(Exception):
    """A move that would pass an owner gate without approved:<gate>, or is not an edge of the step graph."""


class GhError(Exception):
    pass


@dataclass(frozen=True)
class WorkerRef:
    dispatch: str
    run: Optional[str]
    machine: str
    role: str
    step: str
    sent: Tuple[str, ...] = ()    # steps this worker has been told about (its brief or a resume message)
    patch_id: Optional[str] = None    # the PR patch a verifier was started on (ADR 0005)
    done: bool = False                # its worker_done arrived
    finished: Tuple[str, ...] = ()    # roles the primary thread reported done (worker-done --role) while it served that step
    task: Optional[str] = None        # its Orca Task: every later worker for this role and step is a retry of it (dispatcher/replacement.py)


@dataclass(frozen=True)
class Task:
    id: str                       # "<owner>/<repo>#<issue>"
    repo: str
    number: int
    title: str
    body: str
    step: str                     # label step:<name>
    ui: bool                      # decided by code (dispatcher/ui.py): the design session or the PR's files, never a label
    approvals: frozenset          # labels approved:<gate>
    workers: Tuple[WorkerRef, ...] = ()
    artifacts: dict = field(default_factory=dict)   # pr, preview-link, review-page
    workers_comment: Optional[int] = None
    seen_artifacts: dict = field(default_factory=dict)   # the artifacts as read, so a write applies only this run's changes
    seen_workers: tuple = ()                               # the worker refs as read, for the same reason
    step_labels: Tuple[str, ...] = ()
    # read from the PR by the tick, never stored
    head: Optional[str] = None
    patch: Optional[str] = None
    reviews: Tuple[tuple, ...] = ()       # the PR's review verdicts, oldest first: (commit, 'approve' | 'changes') (prs.verdicts)
    docs_only: bool = False
    sdlc: bool = False              # the PR changes sdlc/merge-checks.json: after the merge every repo gets the new block (#578)
    machine: Optional[str] = None   # label on:<machine>, written at the first build start (ADR 0008)
    states: Tuple[dict, ...] = ()   # state comments, oldest first: {at, text} (ADR 0023)
    pinned: bool = False            # label pin: the Mac only
    separate: bool = False          # label separate: the owner keeps it out of an open task's scope
    fix: bool = False               # label fix: a failure issue (#560); a failure inside its run files nothing
    retro: bool = False             # a retro task: label retro; it gets no retro of its own
    returns: Tuple[str, ...] = ()   # why each return to an earlier step happened since the owner last reset the count (#559)
    stopped: bool = False           # label needs:owner: the task hit max_rework and waits for the owner
    spend_usd: float = 0.0          # #652: USD the task's sessions spent since the owner last reset the count (their Spend lines)
    held: bool = False              # the owner's newest answer on one of its pages is Hold: nothing is resumed for it (sf#702)
    asks: Tuple[dict, ...] = ()     # questions a worker put on the issue with `dispatch ask` (a comment with the ask marker), oldest first
    ask_answers: frozenset = frozenset()   # ids of those asks the owner has answered (an ask-answer comment)
    error: Optional[str] = None   # the issue could not be read (a broken workers block); the task does nothing
    seen: str = ''                # what the tick read of the issue (updatedAt, labels, comment count, newest comment), for the change gate
    notes: Tuple[str, ...] = ()     # bodies of the comments a person or a session wrote; the dispatcher's own are left out (ADR 0030)
    last_move: Tuple[str, ...] = ()   # (from, to, note) of the newest "dispatch: a -> b: note" comment: what changed, for a worker message
    should_fix: Optional[dict] = None   # the reviewer's Should-Fix list it recorded (dispatcher/shouldfix.py), filed after the merge
    events: Tuple[tuple, ...] = ()  # (key, line): the decisions on the issue, posted on the task's Needs-you item once (sf#818)
    signal: bool = False            # labels night-watch and signal: a signal ticket, a settled bug only the loop closes (dispatcher/signals.py)
    tier: str = ''                  # a signal ticket's Serious or Degraded, from its body
    misses: Optional[object] = None   # a signal ticket's builds and misses read from its comments (signals.Misses)
    stalled: Optional[str] = None   # label release-stalled on a signal ticket: the night watch's latest word on why (signals.stalled_why)

    @property
    def design(self) -> Optional[WorkerRef]:
        """The design session (ADR 0024): grill, research, prototype, spec, /to-tickets. It ends when the approved issue is filed."""
        return next((w for w in self.workers if w.role in DESIGN_ROLES), None)

    @property
    def implementor(self) -> Optional[WorkerRef]:
        """The ticket's one implementor (ADR 0024), started fresh at build; every later message for the ticket goes to it."""
        # a task in flight from before ADR 0024: the design session that was told to build stays its implementor (no second session)
        return next((w for w in self.workers if w.role == 'build'), None) \
            or next((w for w in self.workers if w.role in DESIGN_ROLES and ('build' in w.sent or 'build' in w.finished)), None)

    @property
    def reviewer(self) -> Optional[WorkerRef]:
        """The PR's one Opus reviewer (ADR 0046, owner 9 Dec 2026), a worker of its own, never the implementor's child; the newest one."""
        return next((w for w in reversed(self.workers) if w.role == 'review'), None)

    @property
    def primary(self) -> Optional[WorkerRef]:
        """Who the task's messages go to now: the implementor once the build started, before that the design session (ADR 0024)."""
        return self.implementor or self.design or (self.workers[0] if self.workers else None)

    def session_name(self, ref: WorkerRef) -> str:
        return f'{self.repo.split("/")[1]}-{self.number}-{ref.role}'


def gh(*args) -> str:
    done = subprocess.run(['gh', *args], capture_output=True, text=True, check=False)
    if done.returncode:
        raise GhError(f'gh {" ".join(args)}: {done.stderr.strip()}')
    return done.stdout


def parse_block(comments) -> Tuple[tuple, dict, Optional[int]]:
    """The task's workers block. An issue that got two (a write from a stale copy of the task, carehub#1162, 5 Dec 2026) reads as one:
    the workers of every block in order, each dispatch once, and the artifacts merged; the first comment stays the one written."""
    workers, artifacts, first = [], {}, None
    for c in comments:
        if WORKERS_MARK in c.get('body', ''):
            m = re.search(r'```json\n(.*?)\n```', c['body'], re.S)
            data = json.loads(m.group(1)) if m else {}
            cid = re.search(r'issuecomment-(\d+)', c.get('url', ''))
            if first is None:
                first = int(cid.group(1)) if cid else None
            seen = {w.dispatch for w in workers}
            workers += [WorkerRef(**{**w, 'sent': tuple(w.get('sent', ())), 'finished': tuple(w.get('finished', ()))})
                        for w in data.get('workers', []) if w.get('dispatch') not in seen]
            artifacts.update(data.get('artifacts', {}))
    return tuple(workers), artifacts, first


PARENT = re.compile(r'\bparent\s+#(\d+)\b', re.I)


def parent_of(task) -> Optional[int]:
    """The parent issue a /to-tickets child names ("parent #1153")."""
    m = PARENT.search(f'{task.title}\n{task.body}')
    return int(m.group(1)) if m else None


LISTED = re.compile(r'^\s*[-*]\s*#(\d+)\b', re.M)


def listed_children(tasks, repo: str, but=None) -> set:
    """Issue numbers that an open issue in `repo` lists on a list line ('- #1202 Outbound layer'): planned children (ADR 0030). Only
    list lines count, the shape `file-change --parent` and /to-tickets write, so a number named in passing shields nothing. `but`: the
    issue's own number, whose body never makes it its own child."""
    out = set()
    for t in tasks:
        if t.repo == repo and t.number != but:
            out |= {int(n) for n in LISTED.findall(t.body or '')}
    return out


def planned_child(task, tasks) -> bool:
    """A planned child of a design issue (ADR 0030): it names its parent ('parent #1201'), or an open issue in its repo lists it on a
    list line. Never routed or folded: sending it back to the session that split it would undo a split the owner approved."""
    return parent_of(task) is not None or task.number in listed_children(tasks, task.repo, but=task.number)


def trackers(tasks) -> set:
    """Ids of /to-tickets parents: an issue whose body lists child issues that name it as their parent is a tracker, not a task
    (carehub#1153, 5 Dec 2026). The children run; the parent stays off the queue."""
    out = set()
    for t in tasks:
        listed = {int(n) for n in re.findall(r'#(\d+)', t.body or '')}
        if t.artifacts.get('tracker') or any(c.repo == t.repo and c.number in listed and parent_of(c) == t.number for c in tasks):
            out.add(t.id)       # once a tracker, always (its block says so): its last ticket merging must not make it a task again
    return out


def finished_trackers(tasks) -> list:
    """Trackers whose every ticket is merged or closed (no open child left): their design session ends (ADR 0026)."""
    open_kids = {(c.repo, parent_of(c)) for c in tasks if parent_of(c)}
    return [t for t in tasks if t.id in trackers(tasks) and t.artifacts.get('tracker') and (t.repo, t.number) not in open_kids]


def parse_asks(comments) -> Tuple[tuple, frozenset]:
    """Questions a worker put on the issue (`dispatch ask`) and the ones answered: the tracker is the truth, so a VM worker's question
    reaches the Mac's tick and a lost state dir loses nothing."""
    asks, answered = [], set()
    for c in comments:
        body = c.get('body', '')
        m = re.match(re.escape(ASK_MARK) + r'(\w+) -->\n(.*)', body, re.S)
        if m:
            try:
                asks.append({**json.loads(m.group(2)), 'id': m.group(1)})
            except ValueError:
                pass
            continue
        m = re.match(re.escape(ASK_ANSWER_MARK) + r'(\w+) -->', body)
        if m:
            answered.add(m.group(1))
    return tuple(asks), frozenset(answered)


def parse_states(comments) -> tuple:
    found = []
    for c in comments:
        body = c.get('body', '')
        if body.startswith(STATE_MARK):
            m = STATE_AT.match(body[len(STATE_MARK):].lstrip())
            found.append({'at': m.group(1) if m else '', 'text': body[len(STATE_MARK):].strip()})
    return tuple(found)


def write_state(task: Task, at: str, decided: str, done: str, next_: str, notes: str = '', today: Optional[str] = None, spend: str = '') -> Task:
    """The state comment (ADR 0023): what was decided (the owner's words), what is done, what is next, what a new session must know.
    spend: the writing session's Spend line (#652, metrics.spend_line), its tokens and USD so far, read by the metrics and the spend cap."""
    lines = [f'State at {at}, {today or time.strftime("%Y-%m-%d")}.', f'Decided: {decided}', f'Done: {done}', f'Next: {next_}']
    if notes:
        lines.append(f'Notes: {notes}')
    sessions = [f'{name} {ref.dispatch} on {ref.machine}' for name, ref in (('design', task.design), ('implementor', task.implementor))
                if ref and ref.dispatch != PENDING]
    if sessions:        # ADR 0024: the owner's deep dive into either session starts from this line (Orca's worker list, or the review page's Open in Orca)
        lines.append(f'Sessions: {", ".join(sessions)}.')
    if spend:
        lines.append(spend)
    gh('issue', 'comment', str(task.number), '-R', task.repo, '--body', STATE_MARK + '\n' + '\n'.join(lines))
    return replace(task, states=task.states + ({'at': at, 'text': '\n'.join(lines)},))


def gates_without_state(task: Task) -> list:
    """Approved gates whose state comment was never written. The design session's one approval covers the prototype gate too."""
    have = {s['at'] for s in task.states}
    return [g for g in ('grill', 'prototype', 'merge') if g in task.approvals and g not in have
            and not (g == 'prototype' and 'grill' in have)]


def promote(task: Task, ref: WorkerRef, old: WorkerRef) -> Task:
    """A fresh session replaces a design session or implementor that Orca says is gone (ADR 0023, 0024): it takes the old one's place
    in the block and keeps what the old one reported done."""
    new = replace(ref, finished=old.finished)
    out = []
    for w in task.workers:
        if w.dispatch == old.dispatch:
            out.append(new)
        elif w.dispatch != ref.dispatch:
            out.append(w)
    return write_workers(task, tuple(out))


CONFLICT_NOTE = 'merge conflict with main'          # #622/#633: merge-gate -> build when the approved PR conflicts with main
HEAD_MOVED_NOTE = 'the head moved before the merge'  # merge-gate -> verify when the PR moved under the merge
# the dispatcher's own returns, never an owner decision: the owner's answers stand and they count toward no rework cap (owner, 6 Dec 2026:
# no cap on conflict hand-backs)
GUARD_NOTES = ('set without approval', 'has no approved prototype', CONFLICT_NOTE, HEAD_MOVED_NOTE)


def answered_gates(comments, config: stepmod.Config) -> set:
    """Gates whose newest answer comment still stands: no return to the gate's step or an earlier one came after it (a Send back, a
    Change, a failed verify). An answer from an earlier visit to the gate passes nothing; an answer given ahead of the gate (the design
    session approves the prototype too, ADR 0021) stands when the task arrives there. Acceptance, 5 Dec 2026: the arrival rule threw
    that design-session approval away one tick after the task passed the prototype gate, and the build went back to the prototype."""
    order = {s.name: i for i, s in enumerate(config.steps)}
    gate_step = {s.gate: s.name for s in config.steps if s.kind == 'owner-gate'}
    answered, backs = {}, []
    for n, c in enumerate(comments):
        body = c.get('body', '')
        if ANSWER.match(body):
            answered[ANSWER.match(body).group(1)] = n
        moved = RETURN.match(body)
        if moved and moved.group(1) in order and moved.group(2) in order and order[moved.group(2)] < order[moved.group(1)] \
                and not any(g in moved.group(3) for g in GUARD_NOTES):
            backs.append((n, order[moved.group(2)]))
    return {g for g, n in answered.items() if g in gate_step
            and not any(m > n and to <= order.get(gate_step[g], -1) for m, to in backs)}


def returns_of(comments, config: stepmod.Config) -> tuple:
    """Each return to an earlier step, read from the comments so the count survives restarts: a move along a rework or on_fail edge,
    and the owner's Send back. The owner's reset comment starts the count again."""
    found = []
    for c in comments:
        body = c.get('body', '').strip()
        if body == RESET:
            found = []
            continue
        moved, sent = RETURN.match(body), SENDBACK.match(body)
        if moved and moved.group(3).strip() == 'owner Send back':
            continue                    # the owner's Send back comment already counted this return
        if moved and moved.group(3).strip().startswith((CONFLICT_NOTE, HEAD_MOVED_NOTE)):
            continue                    # main moved, not the work: never a rework round
        if moved and moved.group(3).strip().startswith(stepmod.REVIEW_NOTE):
            continue                    # a review round: verify's max_rounds counts those (ADR 0046), never the rework cap
        if moved:
            src = config.step(moved.group(1))
            if src and moved.group(2) in (src.rework, src.on_fail):
                found.append(moved.group(3).strip() or f'{moved.group(1)} sent back to {moved.group(2)}')
        elif sent:
            found.append(re.sub(r'^>\s*', '', sent.group(1).strip().splitlines()[0]) if sent.group(1).strip() else 'sent back by the owner')
        elif body.startswith(LOST_MARK):
            found.append(body[len('dispatch: '):].splitlines()[0])
    return tuple(found)


def held_of(comments) -> bool:
    """The owner's newest answer on one of the task's pages (an 'Owner answered "<label>"' comment) is Hold, and he has not reset since."""
    for c in reversed(comments):
        body = c.get('body', '').strip()
        if body == RESET:
            return False
        answer = OWNER_ANSWER.match(body)
        if answer:
            return answer.group(1) == 'Hold'
    return False


GATE_NAMES = {'grill': 'Spec', 'prototype': 'Prototype', 'merge': 'Merge'}
STOPPED_LINE = re.compile(r'^dispatch: stopped (.*?),? waiting for the owner')


def _first_line(text: str, limit: int = 160) -> str:
    line = next((re.sub(r'^>\s?', '', l).strip() for l in text.splitlines() if re.sub(r'^>\s?', '', l).strip()), '')
    return line if len(line) <= limit else line[:limit - 1].rstrip() + '…'


def events_of(comments) -> tuple:
    """The decisions on the issue as (key, line), oldest first (sf#818): what the owner (or the dispatcher for him) decided on a page, one
    line each (ADR 0016), keyed by the comment so a decision is posted on the item once."""
    asks = {a['id']: a.get('question', '') for a in parse_asks(comments)[0]}
    out = []
    for n, c in enumerate(comments):
        body = (c.get('body') or '').strip()
        cid = re.search(r'issuecomment-(\d+)', c.get('url') or '')
        key = f'comment:{cid.group(1) if cid else n}'
        approved = re.match(r'^Approved (\w+) by (.+?)(?: on \d{4}-\d\d-\d\d)?:', body)
        answer = OWNER_ANSWER.match(body)
        ask = re.match(re.escape(ASK_ANSWER_MARK) + r'(\w+) -->\nOwner answered: (.*)', body, re.S)
        stopped = STOPPED_LINE.match(body)
        if approved:
            name = GATE_NAMES.get(approved.group(1), approved.group(1).capitalize())
            by = re.sub(r'^(the )?owner\b.*', 'owner', re.sub(r'\s*\(.*', '', approved.group(2)))   # 'the owner in ctx_...' is the owner too
            line = f'{name} approved.' if by == 'owner' else f'{name} approved by {_first_line(by, 80)}.'
        elif answer and answer.group(1) == 'Send back':
            line = f'Sent back: {_first_line(SENDBACK.match(body).group(1)) or "no note"}'
        elif answer and answer.group(1) in ('Hold', 'Close'):
            line = {'Hold': 'Held.', 'Close': 'Closed.'}[answer.group(1)]
        elif answer:
            said = _first_line(body[answer.end():])
            line = f'You answered "{answer.group(1)}"' + (f': {said}' if said else '.')
        elif ask:
            key = f'ask:{ask.group(1)}'      # one answer, however many times its record was written
            line = f'You answered "{_first_line(asks.get(ask.group(1), ""), 90)}": {_first_line(ask.group(2))}'
        elif stopped:
            line = f'Stopped {stopped.group(1)}; waiting for you.'
        else:
            continue
        if key not in {k for k, _ in out}:
            out.append((key, line))
    return tuple(out)


def parse_task(repo: str, issue: dict, config: Optional[stepmod.Config] = None) -> Optional[Task]:
    labels = [l['name'] for l in issue.get('labels', [])]
    steps = tuple(l[5:] for l in labels if l.startswith('step:'))
    if not steps:
        return None
    config = config or stepmod.load_config()
    comments = issue.get('comments', [])
    signal = 'night-watch' in labels and 'signal' in labels
    task = Task(id=f'{repo}#{issue["number"]}', repo=repo, number=issue['number'], title=issue.get('title', ''),
                body=issue.get('body') or '', step=steps[0], ui=False, step_labels=steps,
                stopped=STOPPED in labels, held=held_of(comments), returns=returns_of(comments, config), spend_usd=metrics.spend_since_reset(comments),
                machine=next((l[3:] for l in labels if l.startswith('on:')), None), pinned='pin' in labels, separate='separate' in labels, fix='fix' in labels,
                retro='retro' in labels or bool(re.search(r'^From: retro\b', issue.get('body') or '', re.M)),
                approvals=frozenset(l[9:] for l in labels if l.startswith('approved:')) & answered_gates(comments, config))
    if signal:
        from . import signals
        task = replace(task, signal=True, tier=signals.tier(task.body), misses=signals.misses(comments),
                       stalled=signals.stalled_why(comments) if RELEASE_STALLED in labels else None)
    try:
        workers, artifacts, cid = parse_block(comments)
    except (ValueError, TypeError, AttributeError) as err:
        return replace(task, error=f'workers block is unreadable ({err}); fix the comment by hand')
    asks, answered = parse_asks(comments)
    moves = [RETURN.match(c.get('body', '')) for c in comments]
    moves = [m for m in moves if m]
    seen = json.dumps([issue.get('updatedAt') or '', sorted(labels), len(comments), (comments[-1].get('url') or '') if comments else '',
                       [w.__dict__ for w in workers], artifacts], default=str)     # the workers block is edited in place
    return replace(task, seen=seen, last_move=(moves[-1].group(1), moves[-1].group(2), moves[-1].group(3).strip()[:600]) if moves else (), workers=workers, artifacts=artifacts, seen_artifacts=dict(artifacts), seen_workers=workers, workers_comment=cid,
                   ui=uimod.from_artifacts(artifacts),
                   states=parse_states(comments), asks=asks, ask_answers=answered, notes=notes_of(comments),
                   should_fix=shouldfixmod.parse(comments), events=events_of(comments))


def notes_of(comments) -> tuple:
    """The comments a person or a session wrote (ADR 0030): every comment of the dispatcher's own (its markers, moves, approvals, the
    owner's answers it posts, the rework reset) is left out. All are written by one GitHub account, so the text decides."""
    own = (ARRIVAL, RETURN, ANSWER, SENDBACK)
    out = []
    for c in comments:
        body = c.get('body') or ''
        if '<!-- dispatch:' in body or body.strip() == RESET or any(r.match(body) for r in own) or body.startswith('Folded in from #'):
            continue
        out.append(body)
    return tuple(out)


FIELDS = 'number,title,body,labels,comments,updatedAt'


def _issues(repo: str, cache=None) -> list:
    """The open issues of `repo`. With a cache folder, a light list (number, updatedAt) first: when nothing changed since the last full
    read, the cached full read is used (owner, 5 Dec 2026: cheaper GitHub reads); any change reads everything again."""
    if cache is None:
        return json.loads(gh('issue', 'list', '-R', repo, '--state', 'open', '--limit', '200', '--json', FIELDS) or '[]')
    from pathlib import Path
    path = Path(cache) / f'{repo.replace("/", "__")}.json'
    light = json.loads(gh('issue', 'list', '-R', repo, '--state', 'open', '--limit', '200', '--json', 'number,updatedAt') or '[]')
    stamp = sorted((i['number'], i.get('updatedAt') or '') for i in light)
    try:
        kept = json.loads(path.read_text())
        if kept.get('stamp') == [list(x) for x in stamp] and all(i.get('updatedAt') for i in light):
            return kept['issues']
    except (OSError, ValueError, AttributeError):
        pass
    issues = json.loads(gh('issue', 'list', '-R', repo, '--state', 'open', '--limit', '200', '--json', FIELDS) or '[]')
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({'stamp': sorted([i['number'], i.get('updatedAt') or ''] for i in issues), 'issues': issues}))
    except OSError:
        pass
    return issues


def load(repos, config: Optional[stepmod.Config] = None, cache=None, unlabelled: Optional[list] = None) -> list:
    """The tasks of `repos`. `unlabelled`, when given, collects (repo, issue) for each open issue with no step label (a signal ticket
    the night watch filed waits there until the tick takes it, dispatcher/signals.py)."""
    tasks = []
    for repo in repos:
        for i in _issues(repo, cache):
            t = parse_task(repo, i, config)
            if t:
                tasks.append(t)
            elif unlabelled is not None:
                unlabelled.append((repo, i))
    return tasks


def ensure_label(repo: str, name: str):
    gh('label', 'create', name, '-R', repo, '--force')


def move(task: Task, to: str, note: str, config: stepmod.Config) -> Task:
    """Move a task to `to`. Refuses past an owner gate without approved:<gate>, and anything that is not an edge of the graph."""
    step = config.step(task.step)
    if step is None:
        raise GateRefused(f'{task.id} is at unknown step "{task.step}"')
    if to not in stepmod.allowed_moves(config, step, task.ui):
        raise GateRefused(f'{task.id}: {task.step} -> {to} is not a step of the graph')
    # a gate that no longer applies (the prototype page of a task found to have no screens) is skipped, not refused (models/lifecycle)
    if step.kind == 'owner-gate' and stepmod.applies(step, task.ui) and to == stepmod.resolve_next(config, step, task.ui) \
            and step.gate not in task.approvals:
        raise GateRefused(f'{task.id}: {task.step} -> {to} needs approved:{step.gate}')
    moved = _relabel(task, to, note)
    if to in (step.rework, step.on_fail):
        moved = reset_for_rework(moved, config.step(to))
    return moved


def revert(task: Task, to: str, note: str, config: Optional[stepmod.Config] = None) -> Task:
    """Put a task back at an earlier step (a label set outside the dispatcher). Never forward, so it needs no approval."""
    moved = _relabel(task, to, note)
    target = config.step(to) if config else None
    return reset_for_rework(moved, target) if target else moved


def reset_for_rework(task: Task, step: stepmod.Step) -> Task:
    """A step reached again (Send back, a failed verify) is a new round: its worker is told again, so forget that it was told about
    the step and that its role finished (#537)."""
    if not step.role:
        return task
    def fresh(w: WorkerRef) -> WorkerRef:
        return replace(w, sent=tuple(s for s in w.sent if s != step.name), finished=tuple(r for r in w.finished if r != step.role),
                       done=False if w.role == step.role else w.done)
    workers = tuple(fresh(w) for w in task.workers)
    return write_workers(task, workers) if workers != task.workers else task


def _relabel(task: Task, to: str, note: str) -> Task:
    ensure_label(task.repo, f'step:{to}')
    args = ['issue', 'edit', str(task.number), '-R', task.repo, '--add-label', f'step:{to}']
    for old in task.step_labels or (task.step,):
        if old != to:
            args += ['--remove-label', f'step:{old}']
    gh(*args)
    gh('issue', 'comment', str(task.number), '-R', task.repo, '--body', f'dispatch: {task.step} -> {to}: {note}')
    MOVED[task.id] = replace(task, step=to, step_labels=(to,), last_move=(task.step, to, note.strip()[:600]))
    return MOVED[task.id]


def approve_from_parent(task: Task, parent: str, today: Optional[str] = None) -> Task:
    """The prototype approval a child inherits from the parent's design session, where the owner saw the prototype and approved the spec."""
    return _approve(task, 'prototype', f'Approved with the spec in the design session of {parent}, which drew the prototype', 'owner', today)


def record_approval(task: Task, gate: str, answer: str, by: str, config: stepmod.Config, today: Optional[str] = None) -> Task:
    """Record the owner's answer. The design session's one approval (ADR 0021) also covers the prototype gate when the session drew a
    prototype the owner saw (artifact prototype-shown, read from the session by code); a task with screens and no prototype goes
    through the prototype step and its Go page."""
    step = config.step(task.step)
    if step is None or step.kind != 'owner-gate' or step.gate != gate:
        raise GateRefused(f'{task.id} is at {task.step}, not at the {gate} gate')
    task = _approve(task, gate, answer, by, today)
    return _approve(task, 'prototype', answer, by, today) if gate == 'grill' and task.artifacts.get('prototype-shown') else task


def _approve(task: Task, gate: str, answer: str, by: str, today: Optional[str]) -> Task:
    quoted = '\n'.join('> ' + line for line in answer.splitlines() or [''])
    # the answer first: a crash before the label leaves an answer without a label, which passes nothing
    gh('issue', 'comment', str(task.number), '-R', task.repo, '--body',
       f'Approved {gate} by {by} on {today or time.strftime("%Y-%m-%d")}:\n\n{quoted}')
    ensure_label(task.repo, f'approved:{gate}')
    gh('issue', 'edit', str(task.number), '-R', task.repo, '--add-label', f'approved:{gate}')
    return replace(task, approvals=task.approvals | {gate})


def record_worker(task: Task, ref: WorkerRef) -> Task:
    """Add `ref`, replacing a pending ref for the same role and step (written before worker-start, see bin/dispatch)."""
    workers = tuple(w for w in task.workers if not (w.dispatch == PENDING and w.role == ref.role and w.step == ref.step)) + (ref,)
    return write_workers(task, workers)


def heal_worker(task: Task, ref: WorkerRef) -> Task:
    """Record the Run and machine a healed bind found for `ref` (ADR 0045, sf#897); the rest of its record stays."""
    out = tuple(replace(w, run=ref.run, machine=ref.machine) if w.dispatch == ref.dispatch else w for w in task.workers)
    return write_workers(task, out) if out != task.workers else task


def drop_pending(task: Task, role: str, step: str) -> Task:
    """worker-start failed: remove the pending ref so the next tick may try again."""
    return write_workers(task, tuple(w for w in task.workers if not (w.dispatch == PENDING and w.role == role and w.step == step)))


def _merge_remote(task: Task, workers: tuple) -> Tuple[tuple, dict]:
    """A worker's `dispatch worker-done` and a tick can write the block at the same time; the tick read the issue first, so writing its
    copy back erased the PR and review page the worker had just recorded (acceptance test, 4 Dec 2026). Re-read the block and
    apply only what this process changed since it read the block: artifacts it set or removed, and the done/finished marks of a ref
    it changed (a Send back clears them on purpose); any other ref keeps the marks now on the issue."""
    try:
        body = gh('api', f'repos/{task.repo}/issues/comments/{task.workers_comment}', '--jq', '.body')
        remote_workers, remote_artifacts, _ = parse_block([{'body': body}])
    except (GhError, ValueError, TypeError, AttributeError):
        return workers, task.artifacts
    artifacts = dict(remote_artifacts)
    for k in set(task.seen_artifacts) | set(task.artifacts):
        if task.artifacts.get(k) != task.seen_artifacts.get(k):
            if k in task.artifacts:
                artifacts[k] = task.artifacts[k]
            else:
                artifacts.pop(k, None)
    theirs = {w.dispatch: w for w in remote_workers}
    seen = {w.dispatch: w for w in task.seen_workers}
    merged = []
    for w in workers:
        r, before = theirs.get(w.dispatch), seen.get(w.dispatch)
        if r and before:
            if w.done == before.done:
                w = replace(w, done=r.done)
            if w.finished == before.finished:
                w = replace(w, finished=r.finished)
        merged.append(w)
    return tuple(merged), artifacts


def write_workers(task: Task, workers: tuple) -> Task:
    if task.workers_comment:
        workers, artifacts = _merge_remote(task, workers)
        task = replace(task, artifacts=artifacts)
    body = (WORKERS_MARK + '\n```json\n' + json.dumps({'workers': [w.__dict__ for w in workers], 'artifacts': task.artifacts},
                                                      indent=1) + '\n```')
    task = replace(task, seen_artifacts=dict(task.artifacts), seen_workers=tuple(workers))
    if task.workers_comment:
        gh('api', '-X', 'PATCH', f'repos/{task.repo}/issues/comments/{task.workers_comment}', '-f', f'body={body}')
    else:
        out = gh('issue', 'comment', str(task.number), '-R', task.repo, '--body', body)
        cid = re.search(r'issuecomment-(\d+)', out or '')
        return replace(task, workers=workers, workers_comment=int(cid.group(1)) if cid else None)
    return replace(task, workers=workers)


def record_sent(task: Task, ref: WorkerRef, step: str) -> Task:
    """Note that `ref` has been told about `step`, so the next tick does not send it again."""
    told = replace(ref, sent=ref.sent + ((step,) if step not in ref.sent else ()))
    return write_workers(task, tuple(told if w.dispatch == ref.dispatch else w for w in task.workers))


def record_artifacts(task: Task, artifacts: dict, done_role: Optional[str] = None) -> Task:
    """Merge artifacts (pr, review-page, ...) into the block; a None value removes one. done_role marks that role's newest worker done."""
    merged = {**task.artifacts, **artifacts}
    workers = list(task.workers)
    if done_role:
        for i in range(len(workers) - 1, -1, -1):
            if workers[i].role == done_role:
                workers[i] = replace(workers[i], done=True)
                break
        else:                       # the design session or the implementor served this role's step (ADR 0024)
            owner = task.design if done_role in DESIGN_ROLES else task.primary
            at = next((i for i, w in enumerate(workers) if owner and w.dispatch == owner.dispatch), 0 if workers else None)
            if at is not None and done_role not in workers[at].finished:
                workers[at] = replace(workers[at], finished=workers[at].finished + (done_role,))
    task = replace(task, artifacts={k: v for k, v in merged.items() if v is not None})
    return write_workers(task, tuple(workers))


def require_merge_allowed(task: Task, docs_only: bool):
    """No merge without approved:merge, except a docs-only PR (ADR 0018)."""
    if not docs_only and 'merge' not in task.approvals:
        raise GateRefused(f'{task.id}: no merge without approved:merge')


def finish(task: Task, note: str) -> Task:
    """After a merge: label step:done and close the issue. Callers have run require_merge_allowed."""
    task = _relabel(task, 'done', note)
    if not task.signal:         # only the loop closes a signal ticket, once the error stopped on production (carehub ADR-0020)
        gh('issue', 'close', str(task.number), '-R', task.repo)
    return task


def missing_gate_step(task: Task, config: stepmod.Config) -> Optional[str]:
    """The earliest owner-gate step whose approval a task past it lacks (a step label set by hand), else None."""
    for s in stepmod.gates_before(config, task.step, task.ui):
        if s.gate not in task.approvals:
            return s.name
    return None


def set_machine(task: Task, machine: str) -> Task:
    """Write on:<machine> so the task's later steps stay where its build started."""
    ensure_label(task.repo, f'on:{machine}')
    gh('issue', 'edit', str(task.number), '-R', task.repo, '--add-label', f'on:{machine}')
    return replace(task, machine=machine)


def stop(task: Task, reasons: tuple) -> Task:
    """max_rework or max_spend_usd reached: label needs:owner and say so on the issue. Nothing starts until the owner answers the card."""
    ensure_label(task.repo, STOPPED)
    gh('issue', 'edit', str(task.number), '-R', task.repo, '--add-label', STOPPED)
    why = reasons[-1][len('spend: '):] if reasons and reasons[-1].startswith('spend: ') else f'after {len(reasons)} returns'
    gh('issue', 'comment', str(task.number), '-R', task.repo, '--body', f'dispatch: stopped {why}, waiting for the owner.')
    return replace(task, stopped=True)


def reset_rework(task: Task, config: stepmod.Config) -> Task:
    """The owner's Send back on a stopped task: the count starts again and the step's worker is told again."""
    gh('issue', 'comment', str(task.number), '-R', task.repo, '--body', RESET)
    gh('issue', 'edit', str(task.number), '-R', task.repo, '--remove-label', STOPPED)
    task = replace(task, stopped=False, returns=())
    step = config.step(task.step)
    return reset_for_rework(task, step) if step else task
