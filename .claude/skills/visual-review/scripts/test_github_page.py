import base64, io, pathlib, re, tempfile, unittest
from unittest import mock

from PIL import Image

import github_page as gp


class PageTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = pathlib.Path(folder.name)

    def picture(self, name, size=(40, 20), **save):
        Image.new("RGB", size, "red").save(self.folder / name, **save)

    def shown(self, text):
        page, _ = gp.with_pictures(text, self.folder)
        return [Image.open(io.BytesIO(base64.b64decode(b))) for b in re.findall(r"base64,([^\"]+)", page)], page

    def test_every_way_of_writing_an_img_shows_its_picture(self):
        self.picture("a b.png")
        for tag in ('<img alt="Home > Settings" src="a b.png">', "<img src='a%20b.png'/>", '<IMG SRC = "a b.png">', '<p>é\n<img data-src="x" src="a b.png"></p>'):
            pictures, page = self.shown(f"<h1>Before</h1>\n{tag}<p>after</p>")
            self.assertEqual([(40, 20)], [p.size for p in pictures], tag)
            self.assertTrue(page.startswith("<h1>Before</h1>\n") and page.endswith("<p>after</p>"))
        self.assertIn('alt="Home &gt; Settings"', self.shown('<img alt="Home > Settings" src="a b.png">')[1])

    def test_refuses_what_would_be_missing(self):
        self.picture("a.png")
        for text in ('<img src="gone.png">', '<video src="v.mp4"></video>', '<img src="https://x/a.png" srcset="a.png 2x">', '<p style="background:url(a.png)">', '<a href="full.html">all</a>'):
            with self.assertRaisesRegex(SystemExit, "nothing published"):
                gp.with_pictures(text, self.folder)

    def test_links_and_remote_pictures_stay(self):
        text = '<a href="#top">top</a><a href="https://x">x</a><img src="https://x/a.png">'
        self.assertEqual((text, 0), gp.with_pictures(text, self.folder))

    def test_a_very_tall_screenshot_is_shrunk(self):
        self.picture("tall.png", (1440, 17000))
        self.assertLessEqual(self.shown('<img src="tall.png">')[0][0].height, 16383)

    def test_a_turned_photo_stands_upright(self):
        exif = Image.Exif(); exif[274] = 6
        self.picture("p.jpg", (40, 20), exif=exif)
        self.assertEqual((20, 40), self.shown('<img src="p.jpg">')[0][0].size)

    def test_a_moving_picture_is_refused(self):
        frames = [Image.new("RGB", (9, 9), c) for c in ("red", "blue")]
        frames[0].save(self.folder / "m.gif", save_all=True, append_images=frames[1:])
        with self.assertRaisesRegex(SystemExit, "moves"):
            gp.with_pictures('<img src="m.gif">', self.folder)

    def test_a_page_too_big_is_refused(self):
        with self.assertRaisesRegex(SystemExit, "Split"):
            gp.with_pictures("x" * gp.LIMIT, self.folder)

    def test_nothing_is_written_to_a_public_repository(self):
        page = self.folder / "p.html"
        page.write_text("<p>words</p>")
        calls = []
        def github(path, method="GET", **fields):
            calls.append(method)
            return {"private": False}
        with mock.patch.object(gp, "gh", github), mock.patch("sys.argv", ["x", "o/r#1", str(page), "--name", "Proof"]):
            with self.assertRaisesRegex(SystemExit, "is public"):
                gp.main()
        self.assertEqual(["GET"], calls)


if __name__ == "__main__":
    unittest.main()
