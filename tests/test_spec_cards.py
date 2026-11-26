"""pane/spec_page.py and pane/steps/spec-cards render syntax-highlighted HTML for specs (`spec.md` -> `spec.html`) and
research/ADR markdown (`research.html`), open them beside the run, and ask for approval or revision on Pane Approvals cards."""

import json
import os
import re
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PROCEED = 'Hand the research to sf-matt-pocock to plan and build'
STEP = ROOT / 'pane' / 'steps' / 'spec-cards'
sys.path.insert(0, str(ROOT / 'pane'))
import spec_page

FAKE_RUNPANE = textwrap.dedent("""\
    #!/usr/bin/env python3
    import json, os, sys
    state_path = os.environ['FAKE_STATE']
    state = json.load(open(state_path))
    args = [a for a in sys.argv[1:] if a != '--json']
    state['calls'].append(args)
    if args[:2] == ['profiles', 'runs']:
        print(json.dumps({'ok': True, 'runs': state.get('runs', [])}))
    elif args[:2] == ['panels', 'open']:
        print(json.dumps({'ok': True}))
    elif args[:1] == ['notify']:
        replies = state.get('replies', [])
        reply = replies.pop(0) if replies else {'unavailable': True, 'next': 'Approvals off'}
        print(json.dumps(reply))
    else:
        sys.exit(f'fake runpane: {args}')
    json.dump(state, open(state_path, 'w'))
""")

SAMPLE_SPEC = """# Spec: Order Lookup (#401)

Tracking issue: https://github.com/o/r/issues/401

## Problem Statement

Support agents cannot verify order status without switching tools.

## User Stories

1. As an agent, I want to see the order status.
2. As an agent, I want to see the carrier link.

## Interfaces & Seams

- Module boundary: `services/orders/` owns provider adapters; `app/routes/orders.ts` reads `OrderSource`.

```ts
export interface OrderSource {
  // Fetch latest shipment state
  lookup(orderId: string): Promise<OrderStatus>;
}
```

```dart
sealed class OrderState {
  const OrderState();
}
```

```sql
CREATE TABLE order_events (
  id TEXT PRIMARY KEY,
  -- event time
  created_at TIMESTAMPTZ NOT NULL
);
```

```text
+------------+     lookup()     +-------------+
| OrdersUI   | ---------------> | OrderSource |
+------------+                  +-------------+
```

| Field | Type | Notes |
| --- | --- | --- |
| `orderId` | `string` | Brand order ref |

> Note: timeouts degrade gracefully.
"""


def git(folder, *args):
    return subprocess.run(['git', '-C', str(folder), *args], check=True, capture_output=True, text=True)


class SpecPage(unittest.TestCase):
    def test_spec_html_has_no_script_no_external_assets_and_highlights_interfaces_first(self):
        page = spec_page.render(SAMPLE_SPEC, feedback_md='- Clarify timeout value')
        self.assertNotIn('<script', page.lower())
        self.assertIn('prefers-color-scheme:dark', page)
        self.assertIsNone(re.search(r'(src|href)="https?://(?!github\.com/o/r/issues/)', page))

        # ## Interfaces & Seams is featured near the top before Problem Statement and User Stories.
        self.assertIn('class="featured"', page)
        self.assertLess(page.index('Interfaces &amp; Seams'), page.index('Problem Statement'))
        self.assertLess(page.index('Problem Statement'), page.index('User Stories'))

        # Syntax highlighting across languages + diagram preserved cleanly.
        self.assertIn('tok-kw', page)
        self.assertIn('tok-type', page)
        self.assertIn('tok-com', page)
        self.assertIn('<pre class="diagram">', page)
        self.assertIn('OrdersUI', page)
        self.assertIn('<table>', page)
        self.assertIn('<blockquote>', page)
        self.assertIn('Clarify timeout value', page)

    def test_extract_issue_url_and_title(self):
        self.assertEqual(spec_page.extract_title(SAMPLE_SPEC), 'Spec: Order Lookup (#401)')
        self.assertEqual(spec_page.extract_issue_url(SAMPLE_SPEC), 'https://github.com/o/r/issues/401')

    def test_tags_and_headings_never_stall_markdown_parser(self):
        html_out = spec_page.render('# Title\n\n#decision [[link]] and #tag\n\n## Sub\n\n### Leaf\n')
        self.assertIn('#decision', html_out)
        self.assertIn('<h3>Leaf</h3>', html_out)


class SpecCards(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.bin = self.root / 'bin'
        self.bin.mkdir()
        (self.bin / 'runpane').write_text(FAKE_RUNPANE)
        (self.bin / 'runpane').chmod(0o755)
        self.worktree = self.root / 'repo'
        self.worktree.mkdir()
        self.scratch = self.root / 'scratch'
        self.scratch.mkdir()
        self.state_path = self.root / 'state.json'
        self.state_path.write_text(json.dumps({'calls': [], 'runs': [], 'replies': []}))

    def run_cmd(self, cmd, runs=(), replies=(), pane_id='pane-1'):
        self.state_path.write_text(json.dumps({'calls': [], 'runs': list(runs), 'replies': list(replies)}))
        env = {
            **{k: v for k, v in os.environ.items() if k not in ('PANE_PANEL_ID', 'PANE_SESSION_DIR', 'PANE_ORCHESTRATION_SESSION_ID')},
            'FAKE_STATE': str(self.state_path),
            'PANE_RUNPANE_BIN': str(self.bin / 'runpane'),
            'PANE_SCRATCH_DIR': str(self.scratch),
            'PANE_WORKSPACE_PATH': str(self.worktree),
            'PANE_SESSION_ID': pane_id,
        }
        done = subprocess.run([str(STEP), cmd], env=env, capture_output=True, text=True, check=False, timeout=60)
        return done, json.loads(self.state_path.read_text())

    def test_spec_page_decide_approve_and_route(self):
        (self.scratch / 'spec.md').write_text(SAMPLE_SPEC)
        done, state = self.run_cmd('page')
        self.assertEqual(done.returncode, 0, done.stderr)
        spec_html = self.scratch / 'spec.html'
        self.assertTrue(spec_html.is_file())
        self.assertIn('tok-kw', spec_html.read_text())
        panels = [c for c in state['calls'] if c[:2] == ['panels', 'open']]
        self.assertEqual(len(panels), 1)
        self.assertIn(spec_html.resolve().as_uri(), panels[0])

        done, state = self.run_cmd('decide', replies=[{'answer': 'Approve the spec and plan the batch'}])
        self.assertEqual(done.returncode, 0, done.stderr)
        notify = next(c for c in state['calls'] if c[0] == 'notify')
        labels = [c['label'] for c in json.loads(notify[notify.index('--choices') + 1])]
        self.assertEqual(labels, ['Approve the spec and plan the batch', 'Revise the spec', 'Stop here'])
        links = json.loads(notify[notify.index('--links') + 1])
        self.assertEqual(links[0]['path'], str(spec_html.resolve()))
        self.assertEqual(links[1]['url'], 'https://github.com/o/r/issues/401')
        decision = json.loads((self.scratch / 'spec-decision.json').read_text())
        self.assertTrue(decision['approved'])

        route, _ = self.run_cmd('route')
        self.assertEqual(route.returncode, 0)

    def test_spec_page_falls_back_to_spec_step_summary_when_spec_md_absent(self):
        runs = [
            {
                'paneId': 'pane-1',
                'state': 'running',
                'updatedAt': '2026-11-24T00:00:00Z',
                'history': [{'step': 'spec', 'summary': SAMPLE_SPEC}],
            }
        ]
        done, _ = self.run_cmd('page', runs=runs)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertTrue((self.scratch / 'spec.md').is_file())
        self.assertTrue((self.scratch / 'spec.html').is_file())

    def test_spec_decide_revise_appends_feedback_and_routes_to_spec(self):
        (self.scratch / 'spec.md').write_text(SAMPLE_SPEC)
        done, _ = self.run_cmd('decide', replies=[{'answer': 'Revise the spec', 'note': 'Use a Result union instead of throwing'}])
        self.assertEqual(done.returncode, 0, done.stderr)
        decision = json.loads((self.scratch / 'spec-decision.json').read_text())
        self.assertFalse(decision['approved'])
        self.assertIn('Use a Result union instead of throwing', (self.scratch / 'spec-feedback.md').read_text())

        route, _ = self.run_cmd('route')
        self.assertEqual(route.returncode, 1)
        self.assertEqual(self.run_cmd('is-revise')[0].returncode, 0)

    def test_stop_here_ends_with_no_revision(self):
        (self.scratch / 'spec.md').write_text(SAMPLE_SPEC)
        done, _ = self.run_cmd('decide', replies=[{'answer': 'Stop here'}])
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.run_cmd('route')[0].returncode, 1)
        self.assertEqual(self.run_cmd('is-revise')[0].returncode, 1)

    def test_spec_decide_returns_nonzero_when_notify_unavailable(self):
        (self.scratch / 'spec.md').write_text(SAMPLE_SPEC)
        done, _ = self.run_cmd('decide', replies=[{'unavailable': True, 'next': 'Approvals off'}])
        self.assertEqual(done.returncode, 1)

    def test_the_reason_a_card_was_not_shown_is_kept_for_the_typed_fallback_ask(self):
        (self.scratch / 'spec.md').write_text(SAMPLE_SPEC)
        done, _ = self.run_cmd('decide', replies=[{'unavailable': 'Approvals is off in Pane settings'}])
        self.assertEqual(done.returncode, 1)
        self.assertIn('Approvals is off in Pane settings', (self.scratch / 'notify.err').read_text())
        (self.scratch / 'spec-decision.json').unlink(missing_ok=True)
        done, _ = self.run_cmd('decide', replies=[{'unavailable': True, 'next': 'Pane is not running'}])
        lines = (self.scratch / 'notify.err').read_text().splitlines()
        self.assertEqual(len(lines), 2, 'one line per failure, newest last')
        self.assertIn('Pane is not running', lines[-1])

    def test_research_page_renders_markdown_and_adr_when_no_html_exists(self):
        git(self.worktree, 'init', '-q', '-b', 'main')
        (self.worktree / 'README.md').write_text('# Repo\n')
        git(self.worktree, 'add', '-A')
        git(self.worktree, '-c', 'user.email=t@t', '-c', 'user.name=t', 'commit', '-q', '-m', 'init')
        git(self.worktree, 'update-ref', 'refs/remotes/origin/main', 'HEAD')

        (self.scratch / 'research.md').write_text('# Product Research\n\n## Findings\n\nCompared 3 tools.\n')
        adr = self.worktree / 'docs' / 'decisions' / '0001-queue.md'
        adr.parent.mkdir(parents=True)
        adr.write_text('# ADR 0001\n\n```py\ndef enqueue(item: str) -> None:\n    pass\n```\n')

        done, state = self.run_cmd('research-page')
        self.assertEqual(done.returncode, 0, done.stderr)
        html_out = (self.scratch / 'research.html').resolve()
        self.assertTrue(html_out.is_file())
        content = html_out.read_text()
        self.assertIn('Compared 3 tools.', content)
        self.assertIn('tok-kw', content)
        panels = [c for c in state['calls'] if c[:2] == ['panels', 'open']]
        self.assertIn(html_out.as_uri(), panels[0])

        done, state = self.run_cmd('research-decide', replies=[{'answer': PROCEED}])
        self.assertEqual(done.returncode, 0, done.stderr)
        notify = next(c for c in state['calls'] if c[0] == 'notify')
        links = json.loads(notify[notify.index('--links') + 1])
        self.assertEqual(links[0]['path'], str(html_out))
        route, _ = self.run_cmd('research-route')
        self.assertEqual(route.returncode, 0)

    def test_research_page_prefers_existing_html_and_handles_done_and_unavailable(self):
        round_html = self.scratch / 'round-1' / 'index.html'
        round_html.parent.mkdir(parents=True)
        round_html.write_text('<html><body>Round 1</body></html>')

        done, state = self.run_cmd('research-page')
        self.assertEqual(done.returncode, 0, done.stderr)
        panels = [c for c in state['calls'] if c[:2] == ['panels', 'open']]
        self.assertIn(round_html.resolve().as_uri(), panels[0])

        done, _ = self.run_cmd('research-decide', replies=[{'answer': 'Done (research only)'}])
        self.assertEqual(done.returncode, 0)
        route, _ = self.run_cmd('research-route')
        self.assertEqual(route.returncode, 1)

        unavail, _ = self.run_cmd('research-decide', replies=[{'unavailable': True, 'next': 'Approvals off'}])
        self.assertEqual(unavail.returncode, 1)


if __name__ == '__main__':
    unittest.main()
