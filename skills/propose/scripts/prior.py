#!/usr/bin/env python3
"""Finds what is already researched, decided or answered about the idea (bin/sdlc find-prior-research), grill answers included.

stdin:  {"state": {"terms": str, "folder": str}}
stdout: {"prior": object}
"""

from common import finish, save, state, tool

current = state()
prior = tool('find-prior-research', *current['terms'].split(), '--root', '.')
save(current['folder'], 'prior.json', prior)
finish(prior=prior)
