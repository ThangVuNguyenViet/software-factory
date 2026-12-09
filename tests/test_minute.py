"""The minute check (ADR 0046, owner 9 Dec 2026): everything open is being worked on or is in Needs you with a working link; anything
answered, merged or closed leaves Needs you. dispatcher/minute.plan is pure: GOD's items, the pages that wait, the PRs' states."""
import random
import unittest

from dispatcher import minute

PAGE = 'http://localhost:8765/w/a/b/7/grill/'


def item(n, status='needs_you', *links):
    return {'number': n, 'status': status, 'title': f'item {n}', 'links': [dict(l) for l in links]}


def pr(ref, state=None):
    return {'kind': 'pr', 'ref': ref, **({'state': state} if state else {})}


def worker(ctx, state='running'):
    return {'kind': 'dispatch', 'ref': ctx, 'state': state}


def url(u):
    return {'kind': 'url', 'ref': u}


def page(u=PAGE, refs=()):
    return {'key': 'grill:a/b#7', 'url': u, 'title': 'Add export', 'line': 'Waiting on you: the design session.', 'refs': list(refs)}


class Plan(unittest.TestCase):
    def test_a_page_nobody_shows_him_gets_an_item_linking_its_address_and_task(self):
        (op,) = minute.plan([], [page(refs=['dispatch:ctx_a', 'pr:a/b#12'])], {})
        self.assertEqual((op['op'], op['item']), ('open', None))
        self.assertEqual(op['links'], [PAGE, 'dispatch:ctx_a', 'pr:a/b#12'])

    def test_the_tasks_own_item_takes_the_page_instead_of_a_second_item(self):
        (op,) = minute.plan([item(9, 'in_progress', worker('ctx_a'))], [page(refs=['dispatch:ctx_a'])], {})
        self.assertEqual((op['op'], op['item'], op['links']), ('open', '9', [PAGE]))
        made = {**item(5, 'in_progress'), 'title': 'Add export'}         # made for the page before pages were linked
        (op,) = minute.plan([made], [page()], {})
        self.assertEqual(op['item'], '5')

    def test_a_page_already_linked_asks_nothing(self):
        self.assertEqual(minute.plan([item(9, 'needs_you', url(PAGE))], [page()], {}), [])

    def test_an_answered_page_moves_its_item_on_with_his_words(self):
        (op,) = minute.plan([item(9, 'needs_you', url(PAGE))], [], {}, words={PAGE: 'Your answer: B. Sent to the worker.'})
        self.assertEqual((op['op'], op['item'], op['note']), ('close', '9', 'Your answer: B. Sent to the worker.'))

    def test_merged_or_closed_prs_end_the_item(self):
        # item 401, 9 Dec 2026: the owner merged carehub PR #1372 on its page and the item stayed in Needs you
        (op,) = minute.plan([item(401, 'needs_you', pr('Braise-Lab/carehub#1372'))], [], {'Braise-Lab/carehub#1372': 'merged'})
        self.assertEqual((op['op'], op['item']), ('done', '401'))
        self.assertEqual(minute.plan([item(4, 'needs_you', pr('a/b#1'), pr('a/b#2'))], [], {'a/b#1': 'merged', 'a/b#2': 'open'}), [])

    def test_finished_workers_end_an_item_only_when_its_task_is_not_open(self):
        done = item(3, 'in_progress', worker('ctx_a', 'completed'))
        self.assertEqual([o['op'] for o in minute.plan([done], [], {})], ['done'])
        self.assertEqual(minute.plan([done], [], {}, tasks={'a/b#7': ['dispatch:ctx_a']}), [])
        self.assertEqual(minute.plan([item(3, 'in_progress', worker('ctx_a', 'completed'), worker('ctx_b'))], [], {}), [])

    def test_whatever_the_facts_each_page_is_shown_and_each_item_is_written_once(self):
        rng = random.Random(9)
        for _ in range(3000):
            pages = [page(f'http://localhost:8765/ask/{i}/', [f'dispatch:ctx_{rng.randint(0, 4)}'] * rng.randint(0, 1))
                     for i in range(rng.randint(0, 4))]
            urls = [p['url'] for p in pages] + ['http://localhost:8765/ask/gone/']
            items = []
            for n in range(rng.randint(0, 6)):
                links = [worker(f'ctx_{rng.randint(0, 4)}', rng.choice(['running', 'completed'])) for _ in range(rng.randint(0, 2))]
                links += [pr(f'a/b#{rng.randint(1, 3)}') for _ in range(rng.randint(0, 2))]
                links += [url(rng.choice(urls)) for _ in range(rng.randint(0, 1))]
                items.append(item(n, rng.choice(['needs_you', 'in_progress', 'done']), *links))
            prs = {f'a/b#{i}': rng.choice(['open', 'merged', 'closed']) for i in (1, 2, 3)}
            ops = minute.plan(items, pages, prs)
            targets = [o['item'] for o in ops if o.get('item')]
            self.assertEqual(len(targets), len(set(targets)), ops)                      # one write per item
            open_items = {str(i['number']): i for i in items if i['status'] in minute.OPEN}
            for p in pages:                                                             # every waiting page reaches Needs you
                shown = any(p['url'] in {l['ref'] for l in i['links']} for i in open_items.values())
                self.assertTrue(shown or any(o['op'] == 'open' and o['url'] == p['url'] for o in ops), (p, items, ops))
            for o in ops:
                self.assertTrue(o['op'] == 'open' and o['item'] is None or o['item'] in open_items, o)   # only open items change
                if o['op'] == 'done':                                                   # nothing that waits on him is ended
                    links = {l['ref'] for l in open_items[o['item']]['links']}
                    self.assertFalse(links & {p['url'] for p in pages}, o)


if __name__ == '__main__':
    unittest.main()
