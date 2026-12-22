import json, os, re, tempfile, types, unittest
from unittest import mock

import requests as rq

REPO = "o/p"
ASK = {"repo": REPO, "title": "Fix login", "words": "login is broken", "done_when": ["signs in", "shows an error"]}


class FakeGitHub:
    def __init__(self):
        self.issues, self.comments, self.private, self.down = [], [], True, set()

    def __call__(self, path, method="GET", **fields):
        repo = re.match(r"repos/([^/]+/[^/?]+)", path)[1]
        if repo in self.down:
            raise rq.Refused("403")
        if "/labels" in path:
            return [{"name": rq.LABEL}]
        one = re.search(r"/issues/(\d+)", path)
        if one and path.endswith("/comments"):
            self.comments.append(fields["body"])
            return {"html_url": "https://x/comment"}
        if one:
            issue = self.issues[int(one[1]) - 1]
            issue.update(fields)
            return dict(issue)
        if method == "POST":
            self.issues.append({"number": len(self.issues) + 1, "state": "open", "html_url": "u", "closed_at": "9999", "title": fields["title"], "body": fields["body"]})
            return dict(self.issues[-1])
        if "/issues?" in path:
            return [dict(i) for i in self.issues]
        return {"private": self.private}


class RequestsTest(unittest.TestCase):
    def setUp(self):
        self.gh = FakeGitHub()
        for patch in (mock.patch.object(rq, "gh", self.gh), mock.patch.object(rq.time, "sleep"), mock.patch.dict(os.environ, REQUEST_REPOS=REPO), mock.patch("builtins.print")):
            patch.start()
            self.addCleanup(patch.stop)

    def file(self, text):
        f = tempfile.NamedTemporaryFile("w", delete=False)
        self.addCleanup(os.unlink, f.name)
        with f:
            f.write(text)
        return f.name

    def add(self, *asks):
        rq.add(types.SimpleNamespace(batch=self.file(json.dumps(asks))))

    def decide(self, text="- Fix it in place, because one caller uses it\nNo peers: routine fix"):
        rq.decide(types.SimpleNamespace(ref=f"{REPO}#1", decisions=self.file(text)))

    def prove(self, text):
        rq.prove(types.SimpleNamespace(ref=f"{REPO}#1", proof=self.file(text)))

    def test_same_title_with_other_words_is_its_own_request(self):
        self.add(ASK, {**ASK, "words": "login is slow"})
        self.assertEqual(2, len(self.gh.issues))

    def test_recording_twice_keeps_one(self):
        self.add(ASK)
        self.add(ASK)
        self.assertEqual(1, len(self.gh.issues))

    def test_a_bad_batch_records_nothing(self):
        for bad in ({"done_when": "abc"}, {"done_when": [""]}, {"done_when": ["a\nb"]}, {"words": " "}, {"repo": "o/other"}):
            with self.assertRaises(rq.Refused):
                self.add(ASK, {**ASK, **bad})
        self.gh.private = False
        with self.assertRaises(rq.Refused):
            self.add(ASK)
        self.assertEqual([], self.gh.issues)

    def test_closes_only_when_every_item_has_evidence(self):
        self.add(ASK)
        self.decide()
        for weak in ("D1: `t` exit 0", "D1: `t` exit 0\nD2: looks fine", "D1: `t` exit 0\nD2: NOT verified, `t`", "D1: `t` exit 0\nD2: `t` exit 1"):
            with self.assertRaises(rq.Refused):
                self.prove(weak)
        self.assertEqual("open", self.gh.issues[0]["state"])
        self.prove("D1: `t` exit 0\nD2: before `t` exit 1, after `t` exit 0, https://x/a.png")
        self.assertEqual("Proven", rq.standing(self.gh.issues[0]))

    def test_an_item_written_by_hand_blocks_the_proof(self):
        self.add(ASK)
        self.decide()
        self.gh.issues[0]["body"] += "\n- [ ] keeps playlists"
        with self.assertRaises(rq.Refused):
            self.prove("D1: https://x\nD2: https://x")

    def test_reopening_asks_for_new_proof_of_everything(self):
        self.add(ASK)
        self.decide()
        self.prove("D1: https://x\nD2: https://x")
        rq.reopen(types.SimpleNamespace(ref=f"{REPO}#1", missed=["keeps playlists"]))
        self.gh.issues[0]["state"] = "closed"
        self.assertEqual("Closed without proof", rq.standing(self.gh.issues[0]))
        with self.assertRaises(rq.Refused):
            self.prove("D1: https://x\nD2: https://x")
        self.prove("D1: https://x\nD2: https://x\nD3: https://x")

    def test_needs_decisions_with_reasons_before_proof(self):
        self.add(ASK)
        with self.assertRaisesRegex(rq.Refused, "decisions"):
            self.prove("D1: https://x\nD2: https://x")
        with self.assertRaises(rq.Refused):
            self.decide("- Fix it in place")
        self.decide()
        self.decide("- Rewrite it, because two callers need it\nNo peers: routine fix")
        self.assertEqual(1, self.gh.issues[0]["body"].count("**Decided:**"))
        self.prove("D1: https://x\nD2: https://x")

    def test_needs_the_peers_studied_or_why_none(self):
        self.add(ASK)
        why = "- One inbox, because it is where people look\n"
        for missing in ("", "P1: Linear, took the inbox", "P1: Linear https://x", "No peers:", "P1: A https://x: took a\nP2: B", "P1: A https://x: took a\nNo peers: small"):
            with self.assertRaisesRegex(rq.Refused, "peers"):
                self.decide(why + missing)
        self.assertEqual([], self.gh.comments)
        self.decide(why + "P1: Linear https://x: took the inbox\nP2: Height https://y: took nothing, because it needs a team")
        self.assertIn("(2 peers studied)", self.gh.issues[0]["body"])
        self.prove("D1: https://x\nD2: https://x")

    def test_decisions_recorded_before_the_peers_rule_do_not_close(self):
        self.add(ASK)
        self.decide()
        self.gh.issues[0]["body"] = self.gh.issues[0]["body"].replace(" (no peers needed)", "")
        with self.assertRaisesRegex(rq.Refused, "peers"):
            self.prove("D1: https://x\nD2: https://x")

    def test_an_owner_is_not_replaced_silently(self):
        self.add(ASK)
        own = lambda link, force=False: rq.own(types.SimpleNamespace(ref=f"{REPO}#1", thread=link, title="T", force=force))
        own("https://a")
        with self.assertRaises(rq.Refused):
            own("https://b")
        own("https://b", force=True)
        self.assertIn("https://b", self.gh.issues[0]["body"])

    def test_list_still_shows_the_rest_when_a_repository_is_unreachable(self):
        self.add(ASK)
        self.gh.down = {"o/gone"}
        with mock.patch.dict(os.environ, REQUEST_REPOS=f"o/gone {REPO}"), mock.patch("builtins.print") as out, self.assertRaisesRegex(rq.Refused, "o/gone"):
            rq.show(types.SimpleNamespace(days=7))
        self.assertIn("Fix login", str(out.call_args_list))


if __name__ == "__main__":
    unittest.main()
