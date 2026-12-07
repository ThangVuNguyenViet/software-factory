"""The readable-format check for everything the owner reads (ADR 0016). Plain code, no model call.

check(text) returns reasons, empty when the text is readable: the first line says what happened or what is needed, at most 5 bullets,
paragraphs of at most 60 words, no inline "(1) (2)" list, and ids, hashes and paths only on the last `Refs:` line. Markdown is fine:
Orca renders bold, lists and links in comments (docs/research/orca-dispatcher-facts-261204.md)."""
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




def shown_title(title: str) -> str:
    """sf#837 (ADR 0041, Q4): a task's title as a page or a worker message shows it: paths and hashes out, at most 90 characters."""
    return clip(scrub(title), 90)


def clip(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[:limit - 1].rstrip() + '…'


def scrub(text: str) -> str:
    """Paths and hashes replaced by '…', for text the owner reads on a page (a worker's prompt, a merge error)."""
    return PATH.sub('…', HASH.sub('…', text))
