"""The skill the build brief embeds, from this pinned commit: tdd for a feature; diagnosing-bugs first, then tdd, for a ticket labelled bug."""

import json
import sys

stdin = json.load(sys.stdin)
labels = {label.get('name', '') if isinstance(label, dict) else str(label) for label in stdin['state']['ticket'].get('labels') or []}
assets = stdin['assets']
parts = [assets['diagnosing-bugs'], assets['tdd']] if 'bug' in labels else [assets['tdd']]
json.dump({'method': '\n\n---\n\n'.join(part.strip() for part in parts)}, sys.stdout)
