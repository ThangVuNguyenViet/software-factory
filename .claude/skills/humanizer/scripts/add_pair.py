#!/usr/bin/env python3
"""Append a before/after pair to the owner's voice file, or report how many pairs are not yet summarised.

    add_pair.py BEFORE AFTER [--where W] [--why W] [--source S] [--file F]
    add_pair.py --status [--file F]
    add_pair.py --mark-summarised [--file F]

BEFORE and AFTER are each a path to a file or a literal string. The file defaults to $OWNER_VOICE_FILE, else
me/voice/copy.md in the owner's private `home` repo checked out beside this skill pack (or at ~/Workspace/home).
Commit the change in that repo afterwards. Plain code: no model call.
"""

import argparse
import datetime
import os
import re
import sys
from pathlib import Path

PAIR = re.compile(r'^### Pair (\d+)\b', re.MULTILINE)
MARK = re.compile(r'^<!-- summarised through pair (\d+) -->$', re.MULTILINE)
EVERY = 10


def voice_file(arg):
    if arg or os.environ.get('OWNER_VOICE_FILE'):
        return Path(arg or os.environ['OWNER_VOICE_FILE'])
    # The voice file lives in the owner's private home repo, checked out beside the skill pack (cloud) or in ~/Workspace.
    homes = [Path(__file__).resolve().parents[5] / 'home', Path.home() / 'Workspace' / 'home']
    for home in homes:
        if (home / 'me').is_dir():
            return home / 'me' / 'voice' / 'copy.md'
    sys.exit('no home repo found: check out the owner\'s home repo beside the skill pack, or set OWNER_VOICE_FILE')


def text_of(value):
    """A path that exists is read as a file; anything else is the text itself."""
    try:
        path = Path(value)
        if len(value) < 4096 and '\n' not in value and path.is_file():
            return path.read_text(encoding='utf-8').strip()
    except OSError:
        pass
    return value.strip()


def quote(text):
    return '\n'.join('> ' + line if line else '>' for line in text.splitlines()) or '>'


def counts(content):
    numbers = [int(n) for n in PAIR.findall(content)]
    marks = [int(n) for n in MARK.findall(content)]
    return (max(numbers) if numbers else 0), (max(marks) if marks else 0)


def append_pair(path, before, after, where='', why='', source='', today=None):
    content = path.read_text(encoding='utf-8') if path.exists() else ''
    total, _ = counts(content)
    number = total + 1
    today = today or datetime.date.today().isoformat()
    head = f'### Pair {number} · {today}' + (f' · {where}' if where else '')
    lines = ['', head, '', '**Before**', '', quote(text_of(before)), '', '**After** (his edit)', '', quote(text_of(after))]
    if why:
        lines += ['', f'Why: {why}']
    if source:
        lines += ['', f'Source: {source}']
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('a', encoding='utf-8') as handle:
        if content and not content.endswith('\n'):
            handle.write('\n')
        handle.write('\n'.join(lines) + '\n')
    return number


def status(path):
    content = path.read_text(encoding='utf-8') if path.exists() else ''
    total, marked = counts(content)
    pending = total - marked
    message = f'{total} pairs, {pending} not yet summarised.'
    if pending >= EVERY:
        message += ' Summarise them into rules now.'
    return message


def mark_summarised(path):
    content = path.read_text(encoding='utf-8') if path.exists() else ''
    total, _ = counts(content)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('a', encoding='utf-8') as handle:
        if content and not content.endswith('\n'):
            handle.write('\n')
        handle.write(f'\n<!-- summarised through pair {total} -->\n')
    return total


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('before', nargs='?')
    parser.add_argument('after', nargs='?')
    parser.add_argument('--where', default='')
    parser.add_argument('--why', default='')
    parser.add_argument('--source', default='')
    parser.add_argument('--file')
    parser.add_argument('--status', action='store_true')
    parser.add_argument('--mark-summarised', action='store_true')
    args = parser.parse_args(argv)
    path = voice_file(args.file)
    if args.status:
        print(status(path))
        return 0
    if args.mark_summarised:
        print(f'marked through pair {mark_summarised(path)}')
        return 0
    if args.before is None or args.after is None:
        parser.error('give BEFORE and AFTER (each a file path or a string)')
    number = append_pair(path, args.before, args.after, args.where, args.why, args.source)
    print(f'pair {number} added to {path}. {status(path)}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
