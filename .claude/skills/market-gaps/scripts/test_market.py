import contextlib, csv, io, tempfile, unittest
from datetime import date, timedelta

import market

NEW, OLD = date.today().isoformat(), (date.today() - timedelta(days=700)).isoformat()
FIELDS = ["market", "mark", "kind", "place", "date", "who", "link", "note"]


def row(mark, i, kind="post", place=None, date=NEW, who="person", note=""):
    return dict(market="m", mark=mark, kind=kind, place=place or f"p{i}", date=date, who=who, link=f"{mark}{i}", note=note)


PAIN = [row("pain", i, kind="job" if i == 0 else "post") for i in range(5)]
PAY = [row("pay", i, kind="job" if i == 0 else "price") for i in range(3)]
GAP = [row("gap", i, place=f"rival{i % 2}") for i in range(5)]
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
    def test_everything_passed_is_build(self):
        self.assertEqual(verdict(PAIN + PAY + GAP + REACH + PAID), "BUILD")

    def test_public_evidence_alone_is_never_build(self):
        self.assertEqual(verdict(PAIN + PAY + GAP + REACH), "TEST FURTHER")

    def test_a_blocker_drops_even_a_market_with_buyers(self):
        self.assertEqual(verdict(PAIN + PAY + GAP + REACH + PAID + [row("blocker", 0, who="seller")]), "DROP")

    def test_sellers_and_old_posts_are_not_pain(self):
        for bad in (dict(who="seller"), dict(date=OLD)):
            self.assertEqual(verdict(PAIN[:4] + [row("pain", 9, **bad)] + PAY), "DROP")

    def test_the_same_link_counts_once(self):
        self.assertEqual(verdict(PAIN[:4] + [PAIN[0]] + PAY), "DROP")

    def test_calls_need_visitors_who_sign_up(self):
        calls, base = [row("call", i) for i in range(5)], PAIN + PAY + GAP + REACH
        page = lambda n: [row("visitor", 0, note="100 from one group"), row("signup", 0, note=f"{n} joined")]
        self.assertEqual(verdict(base + calls + page(9)), "TEST FURTHER")
        self.assertEqual(verdict(base + calls + page(10)), "BUILD")


if __name__ == "__main__":
    unittest.main()
