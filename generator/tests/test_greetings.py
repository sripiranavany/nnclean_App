import copy
import datetime as dt
import json
import re
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import greetings
import publish
import review
from context import load_config
from store import EXPIRED, PUBLISHED, REJECTED, SCHEDULED, WAITING, Store
from test_publish import CREDS, Base, response
from validate import validate_post

UTC = dt.timezone.utc
WORKFLOW = Path(__file__).resolve().parents[2] / ".github" / "workflows" / "publish.yml"


def _cron_field(field: str, value: int) -> bool:
    for part in field.split(","):
        if part == "*":
            return True
        lo, _, hi = part.partition("-")
        if int(lo) <= value <= int(hi or lo):
            return True
    return False


def cron_fires(expr: str, when: dt.datetime) -> bool:
    minute, hour, dom, month, dow = expr.split()
    return (_cron_field(minute, when.minute) and _cron_field(hour, when.hour) and _cron_field(dom, when.day)
            and _cron_field(month, when.month) and _cron_field(dow, (when.weekday() + 1) % 7))


class DatesTest(unittest.TestCase):
    def setUp(self):
        self.config = load_config()

    def test_due_window_this_season(self):
        due = lambda d: [(o["id"], str(day)) for o, day in greetings.due_greetings(d, self.config)]  # noqa: E731
        self.assertEqual(due(dt.date(2026, 12, 22)), [("weihnachten", "2026-12-25")])
        self.assertEqual(due(dt.date(2026, 12, 28)), [("neujahr", "2027-01-01")])
        self.assertEqual(due(dt.date(2026, 12, 25)), [("neujahr", "2027-01-01")])  # the day itself is too late
        self.assertEqual(due(dt.date(2027, 3, 22)), [("ostern", "2027-03-28")])

    def test_every_greeting_is_staged_by_one_monday_run(self):
        for year in range(2027, 2037):
            for occ in self.config["greetings"]["occasions"]:
                day = greetings.occasion_date(occ, year)
                mondays = [day - dt.timedelta(days=n) for n in range(1, 8)
                           if (day - dt.timedelta(days=n)).weekday() == 0]
                self.assertEqual(len(mondays), 1)
                self.assertIn((occ["id"], day), [(o["id"], d) for o, d in
                                                 greetings.due_greetings(mondays[0], self.config)])

    def test_publish_time_follows_swiss_summer_time(self):
        self.assertEqual(greetings.publish_window(dt.date(2026, 12, 25), self.config),
                         ("2026-12-25T07:00:00+00:00", "2026-12-26T22:59:00+00:00"))
        self.assertEqual(greetings.publish_window(dt.date(2027, 8, 1), self.config)[0], "2027-08-01T06:00:00+00:00")

    def test_publish_workflow_runs_soon_after_each_greeting(self):
        crons = re.findall(r'cron:\s*"([^"]+)"', WORKFLOW.read_text(encoding="utf-8"))
        self.assertTrue(crons)
        for year in range(2027, 2037):
            for occ in self.config["greetings"]["occasions"]:
                start = dt.datetime.fromisoformat(
                    greetings.publish_window(greetings.occasion_date(occ, year), self.config)[0])
                runs = [start + dt.timedelta(minutes=m) for m in range(0, 121)]
                self.assertTrue(any(cron_fires(c, t) for c in crons for t in runs),
                                f"no publish.yml run within 2 h after {occ['id']} {start}")

    def test_fixed_texts_are_valid(self):
        for occ in self.config["greetings"]["occasions"]:
            for year in (2027, 2030):
                ctx = greetings.build_context(occ, greetings.occasion_date(occ, year), self.config)
                result = validate_post(greetings.fallback_text(ctx, self.config), self.config, kind="greeting")
                self.assertTrue(result.ok, f"{occ['id']}: {result.errors}")
                self.assertEqual(result.post["highlights"], [])
                self.assertNotIn("{year}", json.dumps(result.post))

    def test_greeting_validation_keeps_the_hard_rules(self):
        occ = self.config["greetings"]["occasions"][0]
        ctx = greetings.build_context(occ, dt.date(2027, 12, 25), self.config)
        bad = {**greetings.fallback_text(ctx, self.config)}
        bad["caption"] += " Jetzt 20% Rabatt unter www.example.ch!"
        errors = validate_post(bad, self.config, kind="greeting").errors
        self.assertTrue(any("Links" in e for e in errors))
        self.assertTrue(any("Rabatte" in e for e in errors))


class StageTest(unittest.TestCase):
    def test_stage_due_once_and_renders(self):
        with tempfile.TemporaryDirectory() as tmp:
            config = copy.deepcopy(load_config())
            config["storage"]["public_base_url"] = "https://example.github.io/nnclean/posts"
            store = Store(config, root=Path(tmp))
            ids = greetings.stage_due(dt.date(2026, 12, 22), config, store, offline=True)
            self.assertEqual(ids, ["2026-12-25-1"])
            post = store.load("2026-12-25-1")
            self.assertEqual((post["status"], post["kind"], post["occasion"]), (WAITING, "greeting", "weihnachten"))
            self.assertEqual(post["publish_at"], "2026-12-25T07:00:00+00:00")
            self.assertTrue(all(p.exists() for p in store.image_paths(post).values()))
            self.assertEqual(greetings.stage_due(dt.date(2026, 12, 23), config, store, offline=True), [])

            # Reject and regenerate keep the greeting fields; a change drops an earlier approval.
            post.update(status=SCHEDULED, approved_sha256=post["content_sha256"])
            store.save(post)
            edited = review.edit(store, config, post["id"], post["content_sha256"], {"subline":
                                 "Wir wünschen Ihnen von Herzen frohe und besinnliche Weihnachtstage."})
            self.assertEqual((edited["status"], edited["kind"]), (WAITING, "greeting"))
            self.assertNotIn("approved_sha256", edited)
            self.assertEqual(edited["publish_at"], post["publish_at"])
            rejected = review.reject(store, post["id"], edited["content_sha256"])
            self.assertEqual(rejected["status"], REJECTED)


class ScheduleTest(Base):
    """A greeting approved early is only scheduled; --due posts it at publish_at, never after publish_until."""

    def setUp(self):
        super().setUp()
        self.post.update(kind="greeting", publish_at="2027-03-15T07:00:00+00:00",
                         publish_until="2027-03-16T22:59:00+00:00")
        self.store.save(self.post)

    def ok(self):
        return self.graph([response(json={"id": "fbphoto", "post_id": "111_fbpost"}),
                           response(json={"id": "container1"}), response(json={"id": "igmedia"})])

    def at(self, text):
        return dt.datetime.fromisoformat(text).replace(tzinfo=UTC)

    def test_early_approval_schedules_then_due_publishes(self):
        graph, session = self.ok()
        post = publish.run("2027-03-15", self.hash, self.config, self.store, ["facebook", "instagram"],
                           graph=graph, creds=CREDS, now=self.at("2027-03-13T10:00"))
        self.assertEqual(post["status"], SCHEDULED)
        self.assertEqual(post["approved_sha256"], self.hash)
        session.post.assert_not_called()

        kwargs = dict(graph=graph, creds=CREDS, sleep=lambda s: None, http=self.pages())
        self.assertEqual(publish.run_due(self.config, self.store, ["facebook", "instagram"],
                                         now=self.at("2027-03-15T06:59"), **kwargs), [])
        session.post.assert_not_called()
        self.assertEqual(publish.run_due(self.config, self.store, ["facebook", "instagram"],
                                         now=self.at("2027-03-15T07:07"), **kwargs), ["2027-03-15"])
        self.assertEqual(self.store.load("2027-03-15")["status"], PUBLISHED)

    def test_due_refuses_content_changed_after_approval(self):
        graph, session = self.ok()
        publish.run("2027-03-15", self.hash, self.config, self.store, ["facebook"], graph=graph, creds=CREDS,
                    now=self.at("2027-03-13T10:00"))
        post = self.store.load("2027-03-15")
        post["caption"] += " geändert"
        self.store.save(post)
        with self.assertRaises(publish.PublishError):
            publish.run_due(self.config, self.store, ["facebook"], now=self.at("2027-03-15T07:07"), graph=graph,
                            creds=CREDS)
        session.post.assert_not_called()

    def test_late_approval_publishes_at_once_but_never_after_until(self):
        graph, session = self.ok()
        post = publish.run("2027-03-15", self.hash, self.config, self.store, ["facebook", "instagram"],
                           graph=graph, creds=CREDS, sleep=lambda s: None, http=self.pages(),
                           now=self.at("2027-03-15T09:30"))
        self.assertEqual(post["status"], PUBLISHED)

    def test_expired_is_never_posted(self):
        graph, session = self.ok()
        with self.assertRaises(publish.PublishError):
            publish.run("2027-03-15", self.hash, self.config, self.store, ["facebook"], graph=graph, creds=CREDS,
                        now=self.at("2027-03-17T08:00"))
        self.assertEqual(self.store.load("2027-03-15")["status"], EXPIRED)
        session.post.assert_not_called()


if __name__ == "__main__":
    unittest.main()
