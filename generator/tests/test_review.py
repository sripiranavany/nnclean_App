import copy
import datetime as dt
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import review
from context import build_context, load_calendar, load_config
from generate import render_post, write_text
from store import PUBLISHED, REJECTED, WAITING, Store, content_hash


class ReviewTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.config = copy.deepcopy(load_config())
        cls.config["storage"]["public_base_url"] = "https://example.github.io/nnclean/posts"
        cls.ctx = build_context(dt.date(2027, 3, 15), cls.config, load_calendar(), [], offline=True)

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.store = Store(self.config, root=root)
        text, source, model = write_text(self.ctx, self.config, offline=True)
        photo = Image.new("RGB", (900, 1200), (120, 160, 200))
        record, images = render_post(text, self.ctx.to_dict(), self.config, root / "out", photo,
                                     source=source, model=model, credit={"source": "test", "file": "a.jpg"})
        self.post = self.store.stage(record, images, background=root / "out" / "background.jpg")
        self.hash = self.post["content_sha256"]

    def tearDown(self):
        self.tmp.cleanup()

    def test_reject(self):
        post = review.reject(self.store, self.post["id"], self.hash)
        self.assertEqual(post["status"], REJECTED)
        self.assertFalse(self.store.image_dir(self.post["id"]).exists())
        self.assertEqual(self.store.load(self.post["id"])["status"], REJECTED)

    def test_stale_hash_refused(self):
        with self.assertRaises(review.ReviewError):
            review.reject(self.store, self.post["id"], "0" * 64)

    def test_published_post_cannot_change(self):
        post = self.store.load(self.post["id"])
        post["status"] = PUBLISHED
        self.store.save(post)
        with self.assertRaises(review.ReviewError):
            review.edit(self.store, self.config, self.post["id"], self.hash, {"headline": "Neu"})
        with self.assertRaises(review.ReviewError):
            review.regenerate(self.store, self.config, self.post["id"], self.hash, offline=True)

    def test_edit_rerenders_new_revision(self):
        post = review.edit(self.store, self.config, self.post["id"], self.hash,
                           {"headline": "Glänzend sauber", "hashtags": ["#Fensterputz"]})
        self.assertEqual(post["status"], WAITING)
        self.assertEqual(post["revision"], 1)
        self.assertEqual(post["banner_text"]["headline"], "Glänzend sauber")
        self.assertEqual(post["text_source"], "edited")
        self.assertNotEqual(post["content_sha256"], self.hash)
        self.assertNotEqual(post["images"], self.post["images"])  # new file names, no stale cache
        self.assertEqual(post["content_sha256"], content_hash(post["caption"], self.store.image_paths(post)))
        self.assertEqual(len(list(self.store.image_dir(post["id"]).glob("*.jpg"))), 2)  # old revision removed
        self.assertTrue(self.store.background_path(post["id"]).exists())
        self.assertEqual(post["photo_credit"]["file"], "a.jpg")

    def test_edit_goes_through_validator(self):
        for bad in ({"caption": "Rufen Sie an: 079 123 45 67 " * 20},
                    {"caption": "Besuchen Sie https://example.com " * 20},
                    {"headline": "Wir malen Ihre Wohnung"},
                    {"headline": "x" * 80}):
            with self.assertRaises(review.ReviewError, msg=str(bad)):
                review.edit(self.store, self.config, self.post["id"], self.hash, bad)
        self.assertEqual(self.store.load(self.post["id"])["content_sha256"], self.hash)

    def test_eszett_is_replaced(self):
        post = review.edit(self.store, self.config, self.post["id"], self.hash, {"headline": "Grosser Glanz ß"})
        self.assertNotIn("ß", post["banner_text"]["headline"])

    def test_parse_edits(self):
        self.assertEqual(review.parse_edits('{"headline": "A"}'), {"headline": "A"})
        for bad in ("", "[]", "{}", "not json", '{"status": "published"}', '{"content_sha256": "x"}',
                    '{"headline": "' + "a" * 9000 + '"}'):
            with self.assertRaises(review.ReviewError, msg=bad[:40]):
                review.parse_edits(bad)

    def test_regenerate_text_keeps_background(self):
        post = review.regenerate(self.store, self.config, self.post["id"], self.hash, what="text", offline=True)
        self.assertEqual(post["revision"], 1)
        self.assertEqual(post["status"], WAITING)
        self.assertEqual(post["photo_credit"]["file"], "a.jpg")
        self.assertTrue(self.store.background_path(post["id"]).exists())

    def test_regenerate_rejected_post(self):
        rejected = review.reject(self.store, self.post["id"], self.hash)
        post = review.regenerate(self.store, self.config, self.post["id"], rejected["content_sha256"],
                                 what="both", offline=True)
        self.assertEqual(post["status"], WAITING)
        self.assertTrue(all(p.exists() for p in self.store.image_paths(post).values()))


if __name__ == "__main__":
    unittest.main()
