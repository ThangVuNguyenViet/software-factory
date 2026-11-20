"""The fake `gh` and `bin/ship` of the sf-ticket run's tests (tests/test_pane_sf_ticket_run.py): each logs its calls into FAKE_DIR and
answers what the ticket run's scripts read, so nothing reaches GitHub."""

GH = """\
#!{python}
import json, os, sys, time
from pathlib import Path
fixture = Path(os.environ['FAKE_DIR'])
args = sys.argv[1:]
with open(fixture / 'gh.log', 'a') as log:
    log.write(' '.join(args) + '\\n')
def flag(name):
    return args[args.index(name) + 1] if name in args else None
if args[:2] == ['pr', 'list']:
    while (fixture / 'gh-hold').exists():
        time.sleep(0.1)
    prs = json.loads((fixture / 'prs.json').read_text())
    if flag('--head'):
        prs = [pr for pr in prs if pr['headRefName'] == flag('--head')]
    print(json.dumps(prs))
elif args[:2] == ['pr', 'create']:
    prs = json.loads((fixture / 'prs.json').read_text())
    prs.append({{'number': 21, 'title': flag('--title'), 'headRefName': flag('--head'), 'body': flag('--body'), 'files': []}})
    (fixture / 'prs.json').write_text(json.dumps(prs))
    print('https://github.com/o/r/pull/21')
elif args[:2] == ['issue', 'view']:
    labels = json.loads((fixture / 'labels.json').read_text()) if (fixture / 'labels.json').exists() else []
    print(json.dumps({{'title': 'Make the widget', 'body': 'Build the widget, test first.', 'url': 'https://github.com/o/r/issues/7',
                      'labels': [{{'name': name}} for name in labels]}}))
else:
    sys.exit('fake gh: ' + ' '.join(args))
"""

# software-factory's `bin/ship` in the fixture's software-factory tree: it logs each call and does what the ticket run's scripts read.
# Flag files make the preflight fail (once, or always) or the gate fail, the gate wait for the train, or the gate hold.
SHIP = """\
#!{python}
import json, os, subprocess, sys, time
from pathlib import Path
fixture = Path(os.environ['FAKE_DIR'])
args = sys.argv[1:]
with open(fixture / 'ship.log', 'a') as log:
    log.write(' '.join(args) + '\\n')
def flag(name):
    return args[args.index(name) + 1] if name in args else None
verb = args[0]
head = subprocess.run(['git', 'rev-parse', 'HEAD'], capture_output=True, text=True).stdout.strip()
if verb == 'preflight':
    if (fixture / 'preflight-fails-once').exists():
        (fixture / 'preflight-fails-once').unlink()
        sys.exit('preflight: ruff check failed: widget.py:1 E501 line too long')
    if (fixture / 'preflight-fails').exists():
        sys.exit('preflight: ruff check failed: widget.py:1 E501 line too long')
    print('preflight passed in 2.1 s: clean tree, 1 commit names o/r#7, 3 static steps')
elif verb == 'path':
    print(fixture / 'reports')
elif verb == 'diff':
    report = Path(flag('--report'))
    report.mkdir(parents=True, exist_ok=True)
    (report / 'diffstat.txt').write_text(' src/widget.py | 3 +++\\n 1 file changed, 3 insertions(+)\\n')
    (report / 'commits.txt').write_text('abc1234 widget\\n')
    print('diff written to', report)
elif verb == 'gate':
    if (fixture / 'gate-broken').exists():
        sys.exit('ship: the machine queue is not answering')
    while (fixture / 'gate-hold').exists():
        time.sleep(0.1)
    report = Path(flag('--report'))
    report.mkdir(parents=True, exist_ok=True)
    if (fixture / 'gate-train').exists():
        gate = {{'ok': False, 'trainWaiting': True, 'commit': head, 'steps': []}}
    else:
        ok = not (fixture / 'gate-fails').exists()
        gate = {{'ok': ok, 'commit': head, 'steps': [{{'step': 'tests', 'static': False, 'exitCode': 0 if ok else 1}}]}}
    (report / 'gate.json').write_text(json.dumps(gate))
    sys.exit(0 if gate['ok'] or gate.get('trainWaiting') else 1)
elif verb == 'review-page' and args[1] == 'build':
    body = Path(flag('--body')).read_text()
    Path(flag('--out')).write_text(f'<html><h1>{{flag("--title")}}</h1>ship merge {{flag("--pr")}} --commit {{flag("--commit")}}{{body}}</html>')
elif verb == 'publish':
    pr, commit = flag('--pr'), flag('--commit')
    print(json.dumps({{'pr': int(pr), 'commit': commit, 'publisher': 'local', 'link': flag('--page'), 'call': None, 'recorded': True,
                      'merge_command': f'ship merge {{pr}} --repo o/r --commit {{commit}}'}}))
elif verb == 'merge':
    print(f'merged #{{args[1]}} at {{flag("--commit")}}')
elif verb == 'local-ci' and args[1] == 'post':
    print('{{}}')
else:
    sys.exit('fake ship: ' + ' '.join(args))
"""
