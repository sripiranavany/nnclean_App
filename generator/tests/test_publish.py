import copy
import hashlib
import io
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import publish
from context import load_config
from store import PARTIAL, PUBLISHED, WAITING, Store, StoreError, check_post_id

TOKEN = "EAAG-secret-page-token"
CREDS = publish.MetaCredentials("111", "222", TOKEN, "app-secret")


def jpeg(path: Path, colour=(10, 100, 200)) -> Path:
    Image.new("RGB", (1080, 1350), colour).save(path, "JPEG")
    return path


def response(status=200, json=None, content=b""):
    r = mock.Mock(status_code=status, content=content)
    r.json.return_value = json if json is not None else {}
    return r


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.config = copy.deepcopy(load_config())
        self.config["storage"]["public_base_url"] = "https://example.github.io/nnclean/posts"
        self.store = Store(self.config, root=root)
        out = root / "out"
        out.mkdir()
        images = {"feed": jpeg(out / "feed.jpg"), "story": jpeg(out / "story.jpg", (200, 10, 10))}
        record = {"id": "2027-03-15", "caption": "Sauber in den Frühling.\n\n#nnclean", "ai_generated": False}
        self.post = self.store.stage(record, images)
        self.hash = self.post["content_sha256"]
        self.feed_path = self.store.image_paths(self.post)["feed"]
        self.feed_bytes = self.feed_path.read_bytes()

    def tearDown(self):
        self.tmp.cleanup()

    def graph(self, post_side_effect, get_side_effect=None):
        session = mock.Mock()
        session.post.side_effect = post_side_effect
        session.get.side_effect = get_side_effect or [response(json={"status_code": "FINISHED"})]
        return publish.Graph(CREDS, "v27.0", session=session), session

    def pages(self, content=None):
        http = mock.Mock()
        http.get.return_value = response(content=self.feed_bytes if content is None else content)
        return http

    def run_publish(self, graph, http=None, platforms=("facebook", "instagram"), approved=None):
        return publish.run("2027-03-15", approved or self.hash, self.config, self.store, list(platforms),
                           graph=graph, creds=CREDS, sleep=lambda s: None, http=http or self.pages())


class StoreTest(Base):
    def test_stage_writes_pending_and_pages(self):
        self.assertEqual(self.post["status"], WAITING)
        self.assertTrue((self.store.pending_dir / "2027-03-15.json").exists())
        self.assertRegex(self.post["image_urls"]["feed"],
                         r"^https://example\.github\.io/nnclean/posts/2027-03-15/feed-[0-9a-f]{10}\.jpg$")

    def test_post_id_rejects_paths(self):
        for bad in ("../secrets", "2027-03-15/../../x", "2027-3-15", "", "2027-03-15.json"):
            with self.assertRaises(StoreError):
                check_post_id(bad)

    def test_restage_published_is_refused(self):
        post = self.store.load("2027-03-15")
        post["status"] = PUBLISHED
        self.store.save(post)
        with self.assertRaises(StoreError):
            self.store.stage({"id": "2027-03-15", "caption": "x"}, {}, force=False)


class VerifyTest(Base):
    def test_wrong_approved_hash_blocks(self):
        graph, session = self.graph([])
        with self.assertRaises(publish.PublishError):
            self.run_publish(graph, approved="0" * 64)
        session.post.assert_not_called()

    def test_changed_caption_blocks(self):
        post = self.store.load("2027-03-15")
        post["caption"] = "Jetzt 50% Rabatt!"
        self.store.save(post)
        graph, session = self.graph([])
        with self.assertRaises(publish.PublishError):
            self.run_publish(graph)
        session.post.assert_not_called()

    def test_changed_image_blocks(self):
        jpeg(self.feed_path, (0, 0, 0))
        graph, session = self.graph([])
        with self.assertRaises(publish.PublishError):
            self.run_publish(graph)
        session.post.assert_not_called()

    def test_rejected_status_blocks(self):
        post = self.store.load("2027-03-15")
        post["status"] = "rejected"
        self.store.save(post)
        with self.assertRaises(publish.PublishError):
            self.run_publish(self.graph([])[0])


class PublishTest(Base):
    def ok_posts(self):
        return [response(json={"id": "fbphoto", "post_id": "111_fbpost"}),
                response(json={"id": "container1"}),
                response(json={"id": "igmedia"})]

    def test_full_publish_and_token_handling(self):
        graph, session = self.graph(self.ok_posts())
        post = self.run_publish(graph)
        self.assertEqual(post["status"], PUBLISHED)
        self.assertEqual(post["publish"]["facebook"]["post_id"], "111_fbpost")
        self.assertEqual(post["publish"]["instagram"]["id"], "igmedia")
        for call in session.post.call_args_list + session.get.call_args_list:
            url = call.args[0]
            self.assertNotIn(TOKEN, url)
            self.assertEqual(call.kwargs["headers"]["Authorization"], f"Bearer {TOKEN}")
            self.assertNotIn(TOKEN, str(call.kwargs.get("params", "")))
            self.assertNotIn(TOKEN, str(call.kwargs.get("data", "")))
        fb = session.post.call_args_list[0]
        self.assertTrue(fb.args[0].endswith("/v27.0/111/photos"))
        self.assertIn("source", fb.kwargs["files"])
        self.assertIn("appsecret_proof", fb.kwargs["data"])
        ig = session.post.call_args_list[1]
        self.assertEqual(ig.kwargs["data"]["image_url"], self.post["image_urls"]["feed"])
        self.assertNotIn("is_ai_generated", ig.kwargs["data"])

    def test_already_published_is_noop(self):
        graph, session = self.graph(self.ok_posts())
        self.run_publish(graph)
        graph2, session2 = self.graph([])
        self.run_publish(graph2)
        session2.post.assert_not_called()

    def test_instagram_failure_keeps_facebook_and_retry_skips_it(self):
        posts = [response(json={"id": "fbphoto", "post_id": "111_fbpost"}),
                 response(status=400, json={"error": {"code": 9004, "message": "media download failed"}})]
        graph, _ = self.graph(posts)
        with self.assertRaises(publish.PublishError):
            self.run_publish(graph)
        saved = self.store.load("2027-03-15")
        self.assertEqual(saved["status"], PARTIAL)
        self.assertIn("9004", saved["last_error"])
        graph2, session2 = self.graph([response(json={"id": "container2"}), response(json={"id": "igmedia"})])
        post = self.run_publish(graph2)
        self.assertEqual(post["status"], PUBLISHED)
        self.assertFalse(any(c.args[0].endswith("/photos") for c in session2.post.call_args_list))

    def test_instagram_waits_for_pages_and_refuses_wrong_bytes(self):
        self.config["meta"]["public_url_wait_s"] = 0
        graph, session = self.graph(self.ok_posts()[1:])
        with self.assertRaises(publish.PublishError):
            self.run_publish(graph, http=self.pages(content=b"old image"), platforms=["instagram"])
        session.post.assert_not_called()

    def test_container_error_stops_before_publish(self):
        graph, session = self.graph([response(json={"id": "c1"})],
                                    [response(json={"status_code": "ERROR"})])
        with self.assertRaises(publish.PublishError):
            self.run_publish(graph, platforms=["instagram"])
        self.assertEqual(session.post.call_count, 1)  # no media_publish

    def test_ai_generated_flag_sent(self):
        post = self.store.load("2027-03-15")
        post["ai_generated"] = True
        self.store.save(post)
        graph, session = self.graph(self.ok_posts()[1:])
        self.run_publish(graph, platforms=["instagram"])
        self.assertEqual(session.post.call_args_list[0].kwargs["data"]["is_ai_generated"], "true")

    def test_credentials_repr_hides_token(self):
        self.assertNotIn(TOKEN, repr(CREDS))

    def test_missing_env_is_clear(self):
        with mock.patch.dict("os.environ", {}, clear=True):
            with self.assertRaises(publish.PublishError):
                publish.MetaCredentials.from_env(["facebook"])


if __name__ == "__main__":
    unittest.main()
