import base64
import io
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import photos

CTX = {"topic_id": "weihnachtsputz", "service": "cleaning", "photo_query": "clean room",
       "photo_queries": ["clean room"],
       "image_scene": "a clean living room", "season": "Winter"}
GEM = {"enabled": True, "model": "gemini-3.1-flash-lite-image", "aspect_ratio": "3:4"}


def jpeg_b64() -> str:
    buf = io.BytesIO()
    Image.new("RGB", (30, 40), (10, 120, 200)).save(buf, "JPEG")
    return base64.b64encode(buf.getvalue()).decode()


class PhotoTest(unittest.TestCase):
    def test_library_first(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "cleaning").mkdir()
            Image.new("RGB", (20, 20)).save(Path(tmp) / "cleaning" / "a.jpg")
            photo = photos.pick_local("weihnachtsputz", "cleaning", seed=1, library=Path(tmp))
            self.assertEqual(photo.credit["source"], "library")

    def test_only_jpeg_png_webp_decoded(self):
        for fmt in ("JPEG", "PNG", "WEBP"):
            buf = io.BytesIO()
            Image.new("RGB", (8, 8)).save(buf, fmt)
            self.assertEqual(photos._decode(buf.getvalue()).size, (8, 8))
        for fmt in ("TIFF", "BMP", "GIF"):
            buf = io.BytesIO()
            Image.new("RGB", (8, 8)).save(buf, fmt)
            with self.assertRaises(OSError):
                photos._decode(buf.getvalue())

    def test_transparent_image_rejected(self):
        buf = io.BytesIO()
        Image.new("RGBA", (8, 8), (255, 0, 0, 0)).save(buf, "PNG")
        with self.assertRaises(ValueError):
            photos._decode(buf.getvalue())
        buf = io.BytesIO()
        Image.new("RGBA", (8, 8), (255, 0, 0, 255)).save(buf, "PNG")  # alpha channel, fully opaque: fine
        self.assertEqual(photos._decode(buf.getvalue()).mode, "RGB")

    def test_pixabay_png_cutouts_skipped(self):
        hit = {"tags": "christmas, candles", "largeImageURL": "https://pixabay.com/get/x_1280.png"}
        self.assertLess(photos.score_hit(hit, "christmas candles"), 0)
        hit["largeImageURL"] = "https://pixabay.com/get/x_1280.jpg"
        self.assertGreater(photos.score_hit(hit, "christmas candles"), 0)

    def test_library_bad_format_skipped(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "cleaning").mkdir()
            Image.new("RGB", (20, 20)).save(Path(tmp) / "cleaning" / "a.jpg", "TIFF")  # renamed TIFF
            with self.assertLogs("photos", "WARNING"):
                self.assertIsNone(photos.pick_local("x", "cleaning", seed=1, library=Path(tmp)))

    def test_gemini_image_parsed_and_key_in_header(self):
        resp = mock.Mock(status_code=200)
        resp.json.return_value = {"steps": [{"type": "model_output", "content": [
            {"type": "text", "text": "hier"}, {"type": "image", "mime_type": "image/jpeg", "data": jpeg_b64()}]}]}
        with mock.patch("photos.requests.post", return_value=resp) as post:
            photo = photos.fetch_gemini_image("a clean room", "Winter", GEM, api_key="k")
        self.assertEqual(photo.image.size, (30, 40))
        self.assertEqual(post.call_args.kwargs["headers"]["x-goog-api-key"], "k")
        self.assertNotIn("k", post.call_args.args[0].split("/")[-1])
        prompt = post.call_args.kwargs["json"]["input"]
        self.assertIn("no text", prompt)

    def test_gemini_image_off_by_default(self):
        config = {"photos": {"gemini_image": {**GEM, "enabled": False}}}
        with mock.patch.object(photos, "LIBRARY", Path("/nonexistent")), \
                mock.patch("photos.fetch_pexels", return_value=None), \
                mock.patch("photos.fetch_gemini_image") as gem:
            self.assertIsNone(photos.find_photo(CTX, config, seed=1))
        gem.assert_not_called()

    def test_gemini_error_is_soft(self):
        resp = mock.Mock(status_code=403, text="billing required")
        with mock.patch("photos.requests.post", return_value=resp):
            self.assertIsNone(photos.fetch_gemini_image("a clean room", "Winter", GEM, api_key="k"))

    def _hit(self, i, tags, likes=10):
        return {"id": i, "largeImageURL": f"https://cdn.pixabay.com/photo/{i}_1280.jpg", "user": "anna",
                "pageURL": f"https://pixabay.com/photos/x-{i}/", "tags": tags, "likes": likes}

    def _search(self, hits):
        resp = mock.Mock(status_code=200)
        resp.json.return_value = {"hits": hits}
        return resp

    def _download(self):
        buf = io.BytesIO()
        Image.new("RGB", (40, 60)).save(buf, "JPEG")
        data = buf.getvalue()
        resp = mock.Mock()
        resp.raw.read = lambda n, decode_content=True: data
        return resp

    def test_score_filters_bad_tags(self):
        self.assertLess(photos.score_hit({"tags": "paper, texture, background"}, "empty apartment"), 0)
        self.assertLess(photos.score_hit({"tags": "church, autumn, leaves"}, "autumn front door"), 0)
        self.assertLess(photos.score_hit({"tags": "woman, cleaning, kitchen"}, "clean kitchen"), 0)
        good = photos.score_hit({"tags": "apartment, empty, interior, room"}, "empty apartment")
        weak = photos.score_hit({"tags": "architecture, building"}, "empty apartment")
        self.assertGreater(good, weak)

    def test_pixabay_picks_usable_and_skips_recent(self):
        hits = [self._hit(1, "paper, texture"), self._hit(2, "empty, apartment, interior"),
                self._hit(3, "church, building")]
        with mock.patch("photos.requests.get", side_effect=[self._search(hits), self._download()]) as get:
            photo = photos.fetch_pixabay(["empty apartment"], seed=1, api_key="k")
        self.assertEqual(photo.credit["url"], "https://pixabay.com/photos/x-2/")
        self.assertEqual(get.call_args_list[0].kwargs["params"]["orientation"], "vertical")
        with mock.patch("photos.requests.get", side_effect=[self._search(hits), self._search(hits)]):
            self.assertIsNone(photos.fetch_pixabay(["empty apartment"], seed=1, api_key="k",
                                                   exclude={"https://pixabay.com/photos/x-2/"}))

    def test_pixabay_tries_next_query_and_hides_url_in_logs(self):
        empty = self._search([])
        good = self._search([self._hit(5, "moving, boxes, cardboard")])
        with mock.patch("photos.requests.get", side_effect=[empty, empty, good, self._download()]) as get:
            photo = photos.fetch_pixabay(["moving boxes apartment", "moving boxes"], seed=1, api_key="k")
        queries = [c.kwargs["params"]["q"] for c in get.call_args_list[:3]]
        self.assertEqual(queries, ["moving boxes apartment", "moving boxes", "moving boxes"])
        self.assertIsNotNone(photo)
        err = photos.requests.ConnectionError("failed for url https://pixabay.com/api/?key=SECRET")
        with mock.patch("photos.requests.get", side_effect=err), self.assertLogs("photos") as logs:
            photos.fetch_pixabay("clean room", seed=1, api_key="SECRET")
        self.assertNotIn("SECRET", "".join(logs.output))

    def test_pixabay_rejects_foreign_image_host(self):
        hit = {**self._hit(7, "clean, room, interior"), "largeImageURL": "https://evil.example/x.jpg"}
        with mock.patch("photos.requests.get", return_value=self._search([hit])):
            self.assertIsNone(photos.fetch_pixabay("clean room", seed=1, api_key="k"))

if __name__ == "__main__":
    unittest.main()
