"""fmt.check (spec #509, Format check): what the owner reads is short blocks of plain lines. Returns the reasons a text fails;
an empty list is a pass. Ids, hashes and paths belong on the closing `Refs:` line."""
from __future__ import annotations

import re

MAX_PARAGRAPH_WORDS, MAX_BULLETS, MAX_WORDS = 60, 5, 120
INLINE_LIST = re.compile(r'\(1\).*\(2\)', re.S)
OPAQUE = re.compile(r'\b(?=[0-9a-f]*\d)[0-9a-f]{7,}\b|\b(?:ctx|task|msg|run)_[0-9a-f]{6,}|(?:^|\s)(?:~|\.{1,2})?/[\w.\-]+/\S*')


def split_refs(text: str):
    lines = text.rstrip().splitlines()
    for i, line in enumerate(lines):
        if line.startswith('Refs:'):
            return '\n'.join(lines[:i]), '\n'.join(lines[i:])
    return text, ''


def check(text: str) -> list:
    body, _refs = split_refs(text)
    problems = []
    for para in re.split(r'\n\s*\n', body):
        if len(para.split()) > MAX_PARAGRAPH_WORDS:
            problems.append(f'a paragraph is over {MAX_PARAGRAPH_WORDS} words')
    if INLINE_LIST.search(body):
        problems.append('an inline (1) (2) list; use "- " bullets')
    if sum(1 for l in body.splitlines() if l.startswith('- ')) > MAX_BULLETS:
        problems.append(f'more than {MAX_BULLETS} bullets')
    if len(body.split()) > MAX_WORDS:
        problems.append(f'over {MAX_WORDS} words')
    if OPAQUE.search(body):
        problems.append('an id, hash or path outside the Refs: line')
    return problems
