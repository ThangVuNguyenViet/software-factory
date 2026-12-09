import json, sys, tempfile, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from dispatcher import askpage


class RegisterReviewPage(unittest.TestCase):
    def register(self, tmp, pr=1011, head='0345d280378eff55b93c2fb1bedfb479ece076bf'):
        page = Path(tmp) / f'review-pr-{pr}'
        page.mkdir(exist_ok=True)
        (page / 'index.html').write_text('<html></html>')
        return askpage.add_review_page(Path(tmp) / 'god', 'o/software-factory', pr, head, 'a title', page, grill_home=Path(tmp) / 'g')

    def test_page_is_waiting_at_its_address_with_the_three_choices(self):
        with tempfile.TemporaryDirectory() as tmp:
            row = self.register(tmp)
            self.assertEqual(row['url'], 'http://localhost:8765/page/software-factory-pr-1011/')
            self.assertEqual([r['key'] for r in askpage.open_pages(Path(tmp) / 'god')], ['software-factory-pr-1011'])
            st = json.loads((Path(row['session']) / 'state.json').read_text())
            self.assertEqual([o['text'].split('**')[1] for o in st['questions'][0]['options']], ['Merge', 'Send back', 'Hold'])
            self.assertTrue((Path(row['session']) / 'review' / 'index.html').is_file())

    def test_registering_twice_keeps_one_row_and_the_session(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.register(tmp)
            self.register(tmp)
            self.assertEqual(len(askpage.open_pages(Path(tmp) / 'god')), 1)

    def test_a_missing_page_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(FileNotFoundError):
                askpage.add_review_page(Path(tmp), 'o/r', 1, 'abcdef0123', 't', Path(tmp) / 'none')


if __name__ == '__main__':
    unittest.main()
