"""The readable-format check for everything the owner reads (ADR 0016). Plain code, no model call.

check(text) returns reasons, empty when the text is readable: the first line says what happened or what is needed, at most 5 bullets,
paragraphs of at most 60 words, no inline "(1) (2)" list, and ids, hashes and paths only on the last `Refs:` line. A card is held to
about 120 words and to Orca's own lint (question 140 characters, context 300 characters and 5 lines). Markdown is fine: Orca renders
bold, lists and links in comments (docs/research/orca-dispatcher-facts-261204.md)."""
from __future__ import annotations

import re
from dataclasses import dataclass

HASH = re.compile(r'\b(?=[0-9a-f]*\d)(?=[0-9a-f]*[a-f])[0-9a-f]{7,40}\b|\b(?:ctx|task|msg|run)_[0-9a-f]{6,}|'
                  r'[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}')
PATH = re.compile(r'(?:^|(?<=[\s(`]))(?:~|\.{1,2})?/[\w.@-]+(?:/[\w.@-]+)+')
INLINE_LIST = re.compile(r'\(\s*(?:1|a)\s*\)[^\n]*\(\s*(?:2|b)\s*\)', re.I)
BULLET = re.compile(r'^\s*(?:[-*]|\d+[.)])\s+')
URL_OR_CODE = re.compile(r'https?://\S+|`[^`]*`')


@dataclass(frozen=True)
class Limits:
    max_paragraph_words: int = 60
    max_card_words: int = 120
    max_bullets: int = 5
    max_question: int = 140
    max_context: int = 300
    max_context_lines: int = 5

    @classmethod
    def from_dict(cls, data: dict | None) -> 'Limits':
        known = {k: v for k, v in (data or {}).items() if k in cls.__dataclass_fields__}
        return cls(**known)


def words(text: str) -> int:
    return len(text.split())


def split_refs(text: str) -> tuple[str, str]:
    """The body and the last `Refs:` line (empty when there is none)."""
    lines = text.rstrip().splitlines()
    if lines and lines[-1].lstrip().lower().startswith('refs:'):
        return '\n'.join(lines[:-1]), lines[-1]
    return text, ''


def _blocks(body: str) -> list[list[str]]:
    blocks, cur = [], []
    for line in body.splitlines():
        if line.strip():
            cur.append(line)
        elif cur:
            blocks.append(cur)
            cur = []
    return blocks + ([cur] if cur else [])


def _opaque(text: str) -> bool:
    text = URL_OR_CODE.sub(' ', text)
    return bool(HASH.search(text) or PATH.search(text))


def check(text: str, limits: Limits = Limits()) -> list[str]:
    body, _ = split_refs(text)
    reasons = []
    lines = [l for l in body.splitlines() if l.strip()]
    if not lines:
        return ['the text is empty']
    first = lines[0].strip()
    if BULLET.match(first) or first.startswith(('#', '<!--')) or first.lower().startswith('deep dive'):
        reasons.append('the first line must say what happened or what is needed (not a bullet, heading, marker or "Deep dive")')
    bullets = sum(1 for l in lines if BULLET.match(l))
    if bullets > limits.max_bullets:
        reasons.append(f'{bullets} bullets (max {limits.max_bullets})')
    for block in _blocks(body):
        prose = [l for l in block if not BULLET.match(l)]
        n = words(' '.join(prose))
        if n > limits.max_paragraph_words:
            reasons.append(f'paragraph of {n} words (max {limits.max_paragraph_words})')
        for l in block:
            if BULLET.match(l) and words(l) > limits.max_paragraph_words:
                reasons.append(f'bullet of {words(l)} words (max {limits.max_paragraph_words})')
    if INLINE_LIST.search(body):
        reasons.append('inline (1) (2) list: use "- " bullets, one fact each')
    if '<!--' in body:
        reasons.append('a raw <!-- marker is in the text')
    if any(re.match(r'\s*deep dive\b', l, re.I) for l in lines):
        reasons.append('"Deep dive" line goes on the last Refs: line')
    if _opaque(body):
        reasons.append('an id, hash or path is outside the last Refs: line')
    return reasons


def bare_numbers(text: str) -> list[str]:
    """A worker's report (not code's own text, whose titles quote issues verbatim): Orca links a bare #N to the chat's own repo, so
    recsys numbers opened carehub issues (owner, 6 Dec 2026)."""
    bare = BARE_NUMBER.findall(text)
    return [f'name the repo with every number ({", ".join(sorted(set(bare))[:3])} -> carehub#1185, recsys#22)'] if bare else []


BARE_NUMBER = re.compile(r'(?<![\w/.-])#\d+\b')


def check_card(card: dict, limits: Limits = Limits()) -> list[str]:
    """The card's own rules: Orca's lint plus the readable format on the context and every ask."""
    reasons = []
    title = card.get('title', '')
    if '<!--' in title:
        reasons.append('the card title is raw spec text, use the task title')
    context = card.get('context', '')
    if len(context) > limits.max_context:
        reasons.append(f'context is {len(context)} characters (max {limits.max_context})')
    if len([l for l in context.splitlines() if l.strip()]) > limits.max_context_lines:
        reasons.append(f'context is over {limits.max_context_lines} lines')
    texts, total = [], words(split_refs(context)[0])
    for ask in card.get('asks', []):
        q = ask.get('question', '')
        if len(q) > limits.max_question:
            reasons.append(f'question is {len(q)} characters (max {limits.max_question})')
        if not q.endswith('?'):
            reasons.append('question does not end with ?')
        if not ask.get('options'):
            reasons.append('ask has no options')
        elif not 0 <= ask.get('recommended', -1) < len(ask['options']):
            reasons.append('ask has no recommended option')
        texts += [q] + [f"{o.get('label', '')} {o.get('detail', '')}" for o in ask.get('options', [])]
        total += words(' '.join(texts[-1 - len(ask.get('options', [])):]))
    if total > limits.max_card_words:
        reasons.append(f'card of {total} words (max {limits.max_card_words})')
    if context.strip():
        reasons += check(context, limits)
    reasons += [f'ask text: {r}' for t in texts for r in check(t, limits) if 'outside the last Refs' in r]
    return list(dict.fromkeys(reasons))
