"""The cheap-model step between code and a worker (owner, 5 Dec 2026: "code, then a cheap model, then a worker"). Asked only where code
cannot decide, once per issue, and the answer and its reason are kept in the task's artifacts so it is never asked again:
  - ui-guess: does an issue change screens, when no design-session fact and no PR exists yet (the PR's real files override it);
  - fold-guess: does an issue that names no files belong to an open task in the same repo;
  - same-cause: is a change about to be filed the same cause as an open issue `file-change` filed (sf#920; asked before the issue exists).
A Haiku-class model through `pi -p` (no tools, no session); $DISPATCH_CLASSIFIER replaces the command (tests). Every call is logged."""
from __future__ import annotations

import json
import os
import re
import shlex
import subprocess
from pathlib import Path
from typing import Optional

from . import gate

MODEL = 'anthropic/claude-haiku-4-5'
SYSTEM = 'You classify software issues for a dispatcher. Reply with one JSON object only, no prose.'


def _command(model: Optional[str] = None, system: Optional[str] = None) -> list:
    override = os.environ.get('DISPATCH_CLASSIFIER')
    if override:
        return shlex.split(override)
    return ['pi', '-p', '--no-session', '--no-tools', '--no-extensions', '--no-skills', '--no-mcp', '--no-prompt-templates',
            '--model', model or MODEL, '--thinking', 'off', '--system-prompt', system or SYSTEM]


def ask(state: Path, task_id: str, kind: str, prompt: str, model: Optional[str] = None, system: Optional[str] = None) -> Optional[dict]:
    """One call; the parsed JSON object, or None when the model gave none (the caller then does what code alone would do). A replay
    benchmark (dispatcher/bench.py) passes the model and system prompt of the commit it replays."""
    gate.log(state, 'classify', task=task_id, why=kind)
    try:
        done = subprocess.run(_command(model, system), input=prompt, capture_output=True, text=True, check=False, timeout=120)
    except (OSError, subprocess.TimeoutExpired):
        return None
    m = re.search(r'\{.*\}', done.stdout or '', re.S)
    try:
        return json.loads(m.group(0)) if m else None
    except ValueError:
        return None


UI_WORDS = re.compile(r'\b(screens?|pages?|buttons?|UI|views?|layouts?|forms?|dialogs?|modals?|tabs?|menus?|widgets?|styl(?:e|es|ing)|CSS|'
                      r'prototypes?|onboarding flow|settings (?:list|screen|page)|status line|copy)\b', re.I)


def has_ui_words(task) -> bool:
    """Code first: an issue that names no screen word is not UI, and the model is never asked (coordinator, 5 Dec 2026)."""
    return bool(UI_WORDS.search(f'{task.title}\n{task.body}'))


def ui_prompt(task) -> str:
    return ('UI = screens a person sees in the product. Does this issue add or change such a screen (its layout, controls, styling or '
            'visible copy) as its main work? A change to the backend, data, models, APIs, MCP or tool servers, scripts, tooling or docs is '
            'not, even when a screen will later show its result. Answer {"ui": true|false, "why": "<one short sentence>"}.\n\n'
            f'Repo: {task.repo}\nTitle: {task.title}\n\n{task.body[:4000]}')


def fold_prompt(task, candidates) -> str:
    listed = '\n'.join(f'- #{t.number}: {t.title} :: {t.body[:300].replace(chr(10), " ")}' for t in candidates)
    return ('A new issue was filed. Is it the SAME CODE CHANGE as one of these open tasks in the same repo: the same files, module or PR, '
            'so that its work would be written in that task\'s PR? A shared topic, customer, platform or feature area is not enough (two '
            'issues that both mention outbound campaigns can be different changes). Answer null unless the new issue\'s work would be '
            'written in that task\'s PR. A design session or a plan that covers a whole area (a v1, an epic, a list of decisions) is not one '
            'code change: work it decided is its own task, so answer null for it. Answer {"task": <number or null>, "why": "<one short '
            'sentence>"}.\n\n'
            f'New issue #{task.number}: {task.title}\n{task.body[:3000]}\n\nOpen tasks:\n{listed}')


def same_cause_prompt(change: str, where: str, candidates) -> str:
    """sf#920: candidates are dicts or objects with number, title and body (the open issues code picked)."""
    get = lambda c, k: c.get(k) if isinstance(c, dict) else getattr(c, k, None)
    listed = '\n'.join(f'- #{get(c, "number")}: {get(c, "title")} :: {(get(c, "body") or "")[:300].replace(chr(10), " ")}' for c in candidates)
    return ('A change is about to be filed as a new issue. Is it the SAME CAUSE as one of these open issues: would fixing that issue fix '
            'this one too? A shared file, area, topic or source (the same retro, the same session) is not enough: one retro often files '
            'several different causes. Answer null unless fixing that issue fixes this one. Answer {"issue": <number or null>, "why": '
            '"<one short sentence>"}.\n\n'
            f'New change (from {where}):\n{change[:3000]}\n\nOpen issues:\n{listed}')
