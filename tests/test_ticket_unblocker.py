"""The ticket unblocker (loop/scripts/unblocker.py, owner 2026-11-26): every open ticket is workable, waiting on a ticket, or waiting
on the person with an open card. Fakes stand in for gh and runpane; nothing here reaches the network or posts a card."""

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'loop' / 'scripts'))
sys.path.insert(0, str(ROOT / 'pane'))

import choices
import keeper
import unblocker

BARON = '__orchestration_session_464027ee-a1e5-40f0-92f2-97bc84f4c7c0__'
THIS_SESSION = '__orchestration_session_52e69bfb-d8d6-488e-8241-13c22af598f3__'
SOURCES = {'baron': {'remote': 'https://github.com/o/baron', 'trackers': [], 'keeper': {'session': BARON}}}


def issue(number, labels=('ready-for-agent',), body='', updated='2026-11-01T00:00:00Z', title=None):
    return {
        'number': number, 'title': title or f'Ticket {number}', 'body': body, 'html_url': f'https://github.com/o/baron/issues/{number}',
        'labels': [{'name': n} for n in labels], 'created_at': '2026-11-01T00:00:00Z', 'updated_at': updated, 'assignees': [],
        'state': 'open', 'issue_dependencies_summary': {'blocking': 0, 'blocked_by': 0},
    }  # fmt: skip


def ticket(number, labels=('ready-for-agent',), body='', deps=()):
    return {'number': number, 'slug': 'o/baron', 'labels': list(labels), 'body': body, 'dependencies': list(deps)}


class FakeWorld:
    """gh and runpane in memory: issues by slug, cards by id, lookup workers, breach posts."""

    def __init__(self, issues=(), closed=(), panes=(), runs=()):
        self.store = {'o/baron': {i['number']: i for i in issues}}
        self.closed = set(closed)
        self._panes, self._runs = list(panes), list(runs)
        self.cards, self.answers, self.open_cards = [], {}, set()
        self.comments, self.lookups, self.posted, self.started, self.closed_now = [], [], [], [], []

    # keeper's reads
    def issues(self, slug):
        return [i for i in self.store.get(slug, {}).values() if any(l['name'] == 'ready-for-agent' for l in i['labels'])]

    def all_issues(self, slug):
        return list(self.store.get(slug, {}).values())

    def dependency_blockers(self, slug, number):
        return []

    def is_open(self, slug, number):
        return (slug, number) not in self.closed and (number in self.store.get(slug, {}) or True)

    def pulls(self, sources):
        return []

    def panes(self):
        return self._panes

    def runs(self):
        return self._runs

    def free_gb(self):
        return 16.0

    def gate(self, ticket):
        return []

    def start(self, ticket, session, profile, sources):
        self.started.append((ticket['repo'], ticket['number'], session))
        return True, 'run'

    def post(self, title, context, links):
        self.posted.append((title, context))
        return True

    # the unblocker's
    def raise_card(self, card, session):
        self.cards.append((card, session))
        self.open_cards.add(card['id'])
        return True, ''

    def card_open(self, record):
        return record['id'] in self.open_cards

    def card_result(self, record):
        return self.answers.get(record['id'])

    def answer(self, card_id, result):
        self.open_cards.discard(card_id)
        self.answers[card_id] = result

    def relabel(self, slug, number, add, remove):
        found = self.store[slug][number]
        names = [l['name'] for l in found['labels'] if l['name'] not in remove]
        found['labels'] = [{'name': n} for n in names + [a for a in add if a not in names]]
        found['updated_at'] = '2026-11-26T12:00:00Z'
        return True

    def comment(self, slug, number, text):
        self.comments.append((number, text))
        return True

    def close(self, slug, number):
        self.closed_now.append(number)
        self.store[slug].pop(number)
        return True

    def start_lookup(self, repo, source, session, row, lookups):
        self.lookups.append((repo, row['number'], [l['lookup'] for l in lookups], session))
        return True, 'pane-1'

    def lookup_running(self, record):
        return True


class Classify(unittest.TestCase):
    def test_ready_with_no_dependencies_is_workable(self):
        self.assertEqual(unblocker.classify(ticket(1), {})['state'], 'workable')

    def test_a_dependency_done_or_queued_keeps_it_workable_an_open_one_makes_it_wait_on_that_ticket(self):
        body = 'Blocked by #7\nBlocked by #8'
        self.assertEqual(unblocker.classify(ticket(1, body=body), {('o/baron', 7): 'done', ('o/baron', 8): 'queued'})['state'], 'workable')
        found = unblocker.classify(ticket(1, body=body), {('o/baron', 7): 'done', ('o/baron', 8): 'open'})
        self.assertEqual((found['state'], found['waits_on']), ('ticket', '#8'))
        unknown = unblocker.classify(ticket(1, deps=[('o/other', 3)]), {})
        self.assertEqual((unknown['state'], unknown['waits_on']), ('ticket', 'o/other#3'), 'an unread dependency counts as open')

    def test_every_hold_label_waits_on_the_person(self):
        for held in ('needs-info', 'needs-triage', 'ready-for-human', 'wayfinder:grilling'):
            found = unblocker.classify(ticket(1, labels=('wayfinder:task', held)), {})
            self.assertEqual(found['state'], 'person', held)
            self.assertIn(held, found['why'])
        self.assertEqual(unblocker.classify(ticket(1, labels=('ready-for-agent', 'needs-info')), {})['state'], 'person')
        self.assertEqual(unblocker.classify(ticket(1, labels=()), {})['state'], 'person', 'an unlabelled ticket needs triage')

    def test_a_parked_ticket_needs_both_a_reason_and_the_ticket_it_waits_on(self):
        good = unblocker.classify(
            ticket(1, labels=('parked',), body='Parked: the API ships first; waits on #12'), {('o/baron', 12): 'open'}
        )
        self.assertEqual((good['state'], good['waits_on']), ('ticket', '#12'))
        for body in ('Parked: the API ships first', 'Parked; waits on #12', ''):
            self.assertEqual(unblocker.classify(ticket(1, labels=('parked',), body=body), {})['state'], 'person', body)
        done = unblocker.classify(ticket(1, labels=('parked',), body='Parked: API first; waits on #12'), {('o/baron', 12): 'done'})
        self.assertEqual(done['state'], 'person')
        self.assertIn('#12', done['why'])

    def test_a_map_is_not_a_ticket(self):
        self.assertEqual(unblocker.classify(ticket(1, labels=('wayfinder:map',)), {})['state'], 'map')

    def test_a_ticket_whose_every_question_the_repo_answers_waits_on_a_lookup_worker(self):
        body = '## Open questions\n- Which port does the API use? lookup: services/api/config.ts\n'
        self.assertEqual(unblocker.classify(ticket(1, labels=('needs-info',), body=body), {})['state'], 'lookup')
        mixed = body + '- Which colour does the owner want?\n'
        self.assertEqual(unblocker.classify(ticket(1, labels=('needs-info',), body=mixed), {})['state'], 'person')


class Questions(unittest.TestCase):
    def test_lookup_rule_is_the_tag_on_the_line(self):
        body = '## Open questions\n- Port? lookup: services/api/config.ts\n- Colour?\n- Last release? lookup: `git tag --sort=-v:refname`\n## Done when\n- x'
        asks, lookups = unblocker.questions(body)
        self.assertEqual(asks, ['Colour?'])
        self.assertEqual([l['lookup'] for l in lookups], ['services/api/config.ts', 'git tag --sort=-v:refname'])

    def test_each_question_has_three_to_five_answers_exactly_one_recommended_and_passes_choices(self):
        plain = unblocker.question({'number': 4, 'title': 'Ticket 4', 'body': '', 'why': 'labelled needs-info'})
        body = '## Open question for the owner\n\nWhich fix? (a) clear it on hand-back. (b) refuse hand-back. (c) rewrite the promise.\n'
        options = unblocker.question({'number': 5, 'title': 'Ticket 5', 'body': body, 'why': 'labelled needs-info'})
        for q in (plain, options):
            choices.check_questions([q])
            self.assertEqual(sum(1 for c in q['choices'] if c.get('recommended')), 1)
            self.assertTrue(q['title'].startswith(f'#{q["ticket"]}'))
        self.assertEqual([c['label'][:3] for c in options['choices'][:3]], ['(a)', '(b)', '(c)'])
        asks = unblocker.question({'number': 6, 'title': 'T', 'body': '', 'why': 'x', 'asks': ['The reward per shop?']})
        self.assertEqual(next(c['label'] for c in asks['choices'] if c.get('recommended')), unblocker.WITH_NOTE)
        self.assertEqual(next(c['label'] for c in plain['choices'] if c.get('recommended')), unblocker.BUILD)
        decided = '## Decision (owner)\n\nKeep it.\n\n## Open decisions for the owner\n\n- The reward per shop.\n'
        self.assertEqual(unblocker.questions(decided)[0], ['The reward per shop.'])


class Cards(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.out = Path(self.tmp.name)

    def once(self, world, now=0.0, dry_run=False, sources=SOURCES):
        return unblocker.once(world=world, sources=sources, config=dict(keeper.DEFAULTS), out=self.out, now=now, env={}, dry_run=dry_run)

    def test_one_repos_tickets_batch_into_cards_of_up_to_four_questions(self):
        world = FakeWorld([issue(n, ('needs-info',)) for n in range(1, 7)])
        self.once(world)
        self.assertEqual([len(c['questions']) for c, _ in world.cards], [3, 3])
        self.assertEqual({s for _, s in world.cards}, {BARON})
        world2 = FakeWorld([issue(n, ('needs-triage',)) for n in range(1, 5)])
        self.once(world2)
        self.assertEqual([len(c['questions']) for c, _ in world2.cards], [4])

    def test_a_card_links_the_ticket_and_its_research_as_html_never_raw_markdown(self):
        checkout = Path(self.tmp.name) / 'repo'
        (checkout / 'plans/reports').mkdir(parents=True)
        (checkout / 'plans/reports/r.md').write_text('# Research\n\nText.\n')
        sources = {'baron': {**SOURCES['baron'], 'checkout': str(checkout)}}
        world = FakeWorld([issue(1, ('needs-info',), body='See `plans/reports/r.md` and `plans/reports/missing.md`.')])
        self.once(world, sources=sources)
        links = world.cards[0][0]['links']
        self.assertEqual(links[0]['url'], 'https://github.com/o/baron/issues/1')
        paths = [l['path'] for l in links if 'path' in l]
        self.assertEqual(len(paths), 1)
        self.assertTrue(paths[0].endswith('.html'))
        self.assertTrue(Path(paths[0]).read_text().lstrip().lower().startswith('<!doctype html'))

    def test_no_re_raise_while_the_card_is_open_or_when_the_inputs_are_unchanged(self):
        world = FakeWorld([issue(1, ('needs-info',))])
        self.once(world)
        self.once(world, now=60)
        self.assertEqual(len(world.cards), 1, 'its card is open')
        world.open_cards.clear()  # the card went away unanswered (closed, Pane restarted)
        self.once(world, now=120)
        self.assertEqual(len(world.cards), 1, 'the same inputs are not asked again')

    def test_re_raise_when_the_inputs_change(self):
        world = FakeWorld([issue(1, ('needs-info',))])
        self.once(world)
        world.open_cards.clear()
        world.store['o/baron'][1]['body'] = 'Now with the screenshot.'
        self.once(world, now=60)
        self.assertEqual(len(world.cards), 2)

    def test_the_answer_relabels_comments_and_queues_it_for_the_keeper(self):
        world = FakeWorld([issue(1, ('wayfinder:task', 'needs-info', 'wayfinder:grilling')), issue(2, ('needs-triage',))])
        self.once(world)
        card = world.cards[0][0]
        labels = [c['label'] for c in card['questions'][0]['choices']]
        world.answer(card['id'], {'answers': [labels[0], unblocker.CLOSE], 'note': 'go ahead', 'id': 'Q-9'})
        report, _ = self.once(world, now=60)
        names = [l['name'] for l in world.store['o/baron'][1]['labels']]
        self.assertIn('ready-for-agent', names)
        for gone in ('needs-info', 'wayfinder:grilling'):
            self.assertNotIn(gone, names)
        number, text = world.comments[0]
        self.assertEqual(number, 1)
        self.assertIn(f'> {labels[0]}', text)
        self.assertIn(card['id'], text)
        self.assertIn('Q-9', text)
        self.assertIn('go ahead', text)
        self.assertEqual(world.closed_now, [2])
        self.assertEqual(report['repos']['baron']['applied'], ['#1', '#2'])
        self.assertEqual(report['repos']['baron']['counts'].get('workable'), 1)
        keeper.run_once(SOURCES, None, world, {}, now=60, env={})
        self.assertEqual(world.started, [('baron', 1, BARON)])

    def test_a_lookup_question_goes_to_a_worker_and_only_the_rest_goes_on_the_card(self):
        body = '## Open questions\n- Which port? lookup: services/api/config.ts\n- Which colour?\n'
        world = FakeWorld(
            [issue(1, ('needs-info',), body=body), issue(2, ('needs-info',), body='## Open questions\n- Port? lookup: a.ts\n')]
        )
        self.once(world)
        self.assertEqual(sorted((n, l) for _, n, l, _ in world.lookups), [(1, ['services/api/config.ts']), (2, ['a.ts'])])
        asked = [q['ticket'] for c, _ in world.cards for q in c['questions']]
        self.assertEqual(asked, [1])
        self.assertIn('Which colour?', world.cards[0][0]['questions'][0]['why'])
        self.assertNotIn('Which port', json.dumps(world.cards[0][0]['questions']))
        self.once(world, now=60)
        self.assertEqual(len(world.lookups), 2, 'a worker is started once per inputs')

    def test_a_parked_ticket_without_reason_or_dependency_gets_a_card(self):
        world = FakeWorld([issue(1, ('parked',)), issue(2, ('parked',), body='Parked: API first; waits on #9')])
        report, _ = self.once(world)
        self.assertEqual([q['ticket'] for c, _ in world.cards for q in c['questions']], [1])
        rows = {r['number']: r for r in report['repos']['baron']['tickets']}
        self.assertEqual((rows[2]['state'], rows[2]['waits_on']), ('ticket', '#9'))

    def test_never_the_forbidden_session_and_dry_run_posts_nothing(self):
        sources = {'software-factory': {'remote': 'https://github.com/o/baron', 'trackers': [], 'keeper': {'session': THIS_SESSION}}}
        world = FakeWorld([issue(1, ('needs-info',))])
        report, _ = self.once(world, sources=sources)
        self.assertEqual(world.cards, [])
        self.assertIn('no Session', report['repos']['software-factory']['why_not'])
        dry = FakeWorld([issue(1, ('needs-info',))])
        self.once(dry, dry_run=True)
        again, _ = self.once(dry, now=60, dry_run=True)
        self.assertEqual((dry.cards, dry.lookups, dry.comments), ([], [], []))
        self.assertEqual(
            [r['card'] is not None for r in again['repos']['baron']['tickets']], [True], 'each dry run shows the card it would post'
        )


class Status(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.out = Path(self.tmp.name)

    def once(self, world, now, sources=SOURCES):
        return unblocker.once(world=world, sources=sources, config=dict(keeper.DEFAULTS), out=self.out, now=now, env={})

    def test_per_state_counts_and_each_tickets_card_in_json_and_html(self):
        world = FakeWorld([
            issue(1), issue(2, body='Blocked by #1 (queued: still workable)'), issue(3, ('needs-info',)), issue(4, ('wayfinder:map',)),
            issue(5, ('parked',), body='Parked: later; waits on #1'),
        ])  # fmt: skip
        self.once(world, now=0)
        data = json.loads((self.out / 'baron.tickets.json').read_text())
        self.assertEqual(data['counts'], {'workable': 2, 'ticket': 1, 'person': 1, 'lookup': 0, 'map': 1})
        rows = {r['number']: r for r in data['tickets']}
        self.assertEqual(rows[3]['card'], world.cards[0][0]['id'])
        self.assertIsNone(rows[1]['card'])
        page = (self.out / 'baron.tickets.html').read_text()
        self.assertTrue(page.startswith('<!doctype html>'))
        self.assertIn(world.cards[0][0]['id'], page)

    def test_fifteen_minutes_without_a_card_posts_one_breach_card_and_exits_non_zero(self):
        world = FakeWorld([issue(1, ('needs-info',))])
        world.raise_card = lambda card, session: (False, 'Approvals are off')
        _, first = self.once(world, now=0)
        self.assertEqual((first, world.posted), (0, []))
        _, code = self.once(world, now=16 * 60)
        self.assertEqual(code, 1)
        self.assertEqual(len(world.posted), 1)
        self.assertIn('#1', world.posted[0][1])
        self.assertIn('Approvals are off', world.posted[0][1])
        _, again = self.once(world, now=30 * 60)
        self.assertEqual((again, len(world.posted)), (1, 1), 'the same breach posts no second card')

    def test_an_open_card_or_a_wait_on_a_ticket_is_no_breach(self):
        world = FakeWorld([issue(1, ('needs-info',)), issue(2, body='Blocked by #9')])
        self.once(world, now=0)
        _, code = self.once(world, now=60 * 60)
        self.assertEqual((code, world.posted), (0, []))


if __name__ == '__main__':
    unittest.main()
