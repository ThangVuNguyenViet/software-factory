#!/usr/bin/env python3
"""A gh that answers `gh api -X GET <path>` from SDLC_FAKE (a JSON file of path -> response), logs each call, and fails on writes."""

import json
import os
import sys

args = sys.argv[1:]
if args[:3] != ['api', '-X', 'GET']:
    sys.exit(f'fake gh: only GET reads are allowed, got {args}')
path = args[3]
with open(os.environ['SDLC_FAKE_LOG'], 'a') as log:
    log.write(path + '\n')
with open(os.environ['SDLC_FAKE']) as fake:
    answers = json.load(fake)
if path not in answers:
    sys.exit(f'fake gh: 404 {path}')
print(json.dumps(answers[path]))
