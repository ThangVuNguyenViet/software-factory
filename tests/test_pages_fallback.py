import os, sys, tempfile, unittest
from pathlib import Path
from unittest import mock
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from dispatcher import pages


class Fallback(unittest.TestCase):
    def run_fetch(self, have):
        with tempfile.TemporaryDirectory() as tmp:
            os.environ['REVIEW_STAGING'] = tmp
            dest = pages.mac_path('o/carehub', 1150)
            if have:
                dest.mkdir(parents=True)
                (dest / 'index.html').write_text('x')
            gone = mock.Mock(returncode=23, stderr='rsync: change_dir "x" failed: No such file or directory (2)')
            with mock.patch('subprocess.run', return_value=gone):
                return pages.fetch('o/carehub', 1150, str(dest))

    def test_page_already_on_the_mac(self):
        self.assertTrue(self.run_fetch(True).endswith('carehub-pr-1150'))

    def test_missing_everywhere_still_raises(self):
        with self.assertRaises(pages.PageError):
            self.run_fetch(False)


if __name__ == '__main__':
    unittest.main()
