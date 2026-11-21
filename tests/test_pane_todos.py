"""pane/steps/pane_todos.py: finds the open to-do that names a ticket or batch and attaches a page to it (sf#344)."""

import subprocess
import sys
import unittest
from pathlib import Path
from typing import ClassVar

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'pane' / 'steps'))
import pane_todos


def fake(todos, attach_fails=False, list_fails=False):
    calls = []

    def runpane(*args):
        calls.append(args)
        code = 1 if (args[1] == 'attach' and attach_fails) or (args[1] == 'list' and list_fails) else 0
        return ({'todos': todos} if args[1] == 'list' else {}), subprocess.CompletedProcess(args, code, '', '')

    return runpane, calls


class PaneTodos(unittest.TestCase):
    TODOS: ClassVar = [
        {'ref': 'T-1', 'title': 'Other work', 'summary': 'nothing', 'state': 'started'},
        {'ref': 'T-2', 'title': 'o/r#7 make the widget', 'summary': '', 'state': 'done'},
        {'ref': 'T-3', 'title': 'Build', 'summary': 'Ticket o/r#7: the widget', 'state': 'started'},
    ]

    def test_it_finds_the_open_todo_that_names_the_ticket(self):
        runpane, _ = fake(self.TODOS)
        self.assertEqual(pane_todos.find(runpane, 'o/r#7'), 'T-3')

    def test_a_key_matches_on_a_boundary_not_inside_a_longer_number(self):
        todos = [
            {'ref': 'T-4', 'title': 'o/r#70 the other widget', 'summary': 'Batch: b-12', 'state': 'started'},
            {'ref': 'T-5', 'title': 'Build o/r#7.', 'summary': 'Batch: b-1', 'state': 'started'},
        ]
        runpane, _ = fake(todos)
        self.assertEqual(pane_todos.find(runpane, 'o/r#7'), 'T-5')
        self.assertEqual(pane_todos.find(runpane, 'Batch: b-1'), 'T-5')
        runpane, _ = fake(todos[:1])
        self.assertIsNone(pane_todos.find(runpane, 'o/r#7'))
        self.assertIsNone(pane_todos.find(runpane, 'Batch: b-1'))

    def test_a_ticket_no_todo_names_has_none(self):
        runpane, _ = fake(self.TODOS)
        self.assertIsNone(pane_todos.find(runpane, 'o/r#99'))

    def test_a_todo_list_pane_cannot_give_is_no_todo(self):
        runpane, _ = fake(self.TODOS, list_fails=True)
        self.assertIsNone(pane_todos.find(runpane, 'o/r#7'))

    def test_attach_gives_the_page_to_the_todo_with_a_label(self):
        runpane, calls = fake(self.TODOS)
        self.assertTrue(pane_todos.attach(runpane, 'T-3', '/tmp/page.html', 'Review page #13'))
        self.assertEqual(calls, [('todos', 'attach', 'T-3', '/tmp/page.html', '--label', 'Review page #13')])

    def test_attach_without_a_todo_or_when_pane_refuses_is_false_and_raises_nothing(self):
        runpane, calls = fake(self.TODOS, attach_fails=True)
        self.assertFalse(pane_todos.attach(runpane, None, '/tmp/p.html', 'x'))
        self.assertEqual(calls, [])
        self.assertFalse(pane_todos.attach(runpane, 'T-3', '/tmp/p.html', 'x'))


if __name__ == '__main__':
    unittest.main()
