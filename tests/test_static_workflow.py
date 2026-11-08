"""The reusable static-checks workflow: its step that reads ship.json's "ci" field, run as GitHub would run it."""

import json
import os
import subprocess
import tempfile
import textwrap
import unittest
from pathlib import Path

WORKFLOW = Path(__file__).resolve().parent.parent / '.github' / 'workflows' / 'static.yml'


def step_script(name):
    """The `run: |` block of the step called `name`, dedented as GitHub runs it."""
    lines = WORKFLOW.read_text().splitlines()
    start = next(i for i, line in enumerate(lines) if line.strip() == f'- name: {name}')
    run = next(i for i in range(start, len(lines)) if lines[i].strip() == 'run: |')
    body = []
    for line in lines[run + 1 :]:
        if line.strip() and not line.startswith(' ' * 10):
            break
        body.append(line)
    return textwrap.dedent('\n'.join(body))


class ReadToolchains(unittest.TestCase):
    def read(self, config):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / '.git' / 'info').mkdir(parents=True)
            (root / 'ship.json').write_text(json.dumps(config))
            output = root / 'output'
            output.write_text('')
            done = subprocess.run(
                ['bash', '-e', '-c', step_script('Read the toolchains in ship.json')],
                cwd=root,
                env={**os.environ, 'GITHUB_OUTPUT': str(output)},
                check=False,
                capture_output=True,
                text=True,
            )
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertIn('.software-factory', (root / '.git' / 'info' / 'exclude').read_text())
            return output.read_text()

    def test_each_named_toolchain_and_the_install_command_become_outputs(self):
        out = self.read({'steps': [], 'ci': {'toolchains': {'node': '26', 'flutter': '3.47.6'}, 'install': 'npm ci\nnpm ci --prefix web'}})
        self.assertIn('node=26\n', out)
        self.assertIn('flutter=3.47.6\n', out)
        self.assertIn('python=\n', out)
        self.assertIn('install<<SHIP_CI_INSTALL\nnpm ci\nnpm ci --prefix web\nSHIP_CI_INSTALL\n', out)

    def test_a_ship_json_without_ci_sets_up_nothing(self):
        out = self.read({'steps': []})
        for tool in ('node', 'python', 'uv', 'pnpm', 'flutter', 'rust'):
            self.assertIn(f'{tool}=\n', out)
        self.assertIn('install<<SHIP_CI_INSTALL\n\nSHIP_CI_INSTALL\n', out)


if __name__ == '__main__':
    unittest.main()
