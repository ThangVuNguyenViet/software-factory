import contextlib, csv, io, tempfile, unittest
from datetime import date, timedelta

import market

NEW, OLD = date.today().isoformat(), (date.today() - timedelta(days=700)).isoformat()
FIELDS = ["market", "mark", "kind", "place", "date", "who", "link", "note"]


def row(mark, i, kind="post", place=None, date=NEW, who="person", note=""):
    return dict(market="m", mark=mark, kind=kind, place=place or f"p{i}", date=date, who=who, link=f"{mark}{i}", note=note)


PAIN = [row("pain", i, kind="job" if i == 0 else "post") for i in range(5)]
PAY = [row("pay", i, kind="job" if i == 0 else "price") for i in range(3)]
GAP = [row("gap", i, place=f"rival{i % 2}") for i in range(5)] + [row("searched", 0)]
REACH = [row("reach", i) for i in range(2)]
PAID = [row("paid", i) for i in range(3)]


def verdict(rows):
    with tempfile.NamedTemporaryFile("w", suffix=".csv", newline="") as f:
        w = csv.DictWriter(f, FIELDS)
        w.writeheader()
        w.writerows(rows)
        f.flush()
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            market.score(f.name)
    return out.getvalue().split(": ", 1)[1].splitlines()[0]


class Verdicts(unittest.TestCase):
    def test_public_evidence_alone_is_never_build(self):
        self.assertEqual(verdict(PAIN + PAY + GAP + REACH), "TEST FURTHER")

    def test_a_free_rival_drops_the_market(self):
        self.assertIn("free rival", verdict(PAIN + PAY + GAP + REACH + [row("blocker", 0, who="seller")]))

    def test_buyers_who_paid_outrank_public_reading(self):
        self.assertIn("BUILD", verdict(PAIN[:2] + REACH + PAID))
        self.assertIn("DROP", verdict(PAIN[:2] + REACH + PAID[:2]))

    def test_sellers_and_old_posts_are_not_pain(self):
        for bad in (dict(who="seller"), dict(date=OLD)):
            self.assertEqual(verdict(PAIN[:4] + [row("pain", 9, **bad)] + PAY), "DROP (pain not shown)")

    def test_one_post_quoted_twice_is_one_person(self):
        self.assertIn("DROP", verdict(PAIN[:4] + [{**PAIN[0], "note": "another line of it"}] + PAY))

    def test_reviews_on_one_page_are_separate_people(self):
        day = lambda i: (date.today() - timedelta(days=i)).isoformat()
        reviews = [{**row("pain", 0, kind="review", place=f"app{i % 3}", date=day(i)), "link": "same page"} for i in range(4)]
        self.assertEqual(verdict(PAIN[:1] + reviews + PAY), "TEST FURTHER")

    def test_calls_need_visitors_who_sign_up_and_a_real_problem(self):
        calls, base = [row("call", i) for i in range(5)], PAIN + PAY + GAP + REACH
        page = lambda n: [row("visitor", 0, note="100 from one group"), row("signup", 0, note=f"{n} joined")]
        self.assertEqual(verdict(base + calls + page(9)), "TEST FURTHER")
        self.assertEqual(verdict(base + calls + page(10)), "BUILD")
        self.assertEqual(verdict(base + calls + page(10) + [row("call-no", i) for i in range(5)]), "TEST FURTHER")
        self.assertEqual(verdict([r for r in base if r["mark"] != "searched"] + calls + page(10)), "TEST FURTHER")

    def test_a_mistyped_row_stops_the_score(self):
        for bad in (row("bloker", 0), row("pain", 0, date="Dec 2019"), row("pain", 0, who="maker"), row("visitor", 0, note="1,200 visits")):
            with self.assertRaises(SystemExit):
                verdict(PAIN + PAY + [bad])


if __name__ == "__main__":
    unittest.main()
