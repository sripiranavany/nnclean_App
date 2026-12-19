import json
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import notify
from context import load_config

INFO = {"type": "service_account", "project_id": "nnclean-approve", "client_email": "fcm@nnclean-approve.iam.gserviceaccount.com",
        "private_key": "-----BEGIN PRIVATE KEY-----\nx\n-----END PRIVATE KEY-----\n", "token_uri": "https://oauth2.googleapis.com/token"}
ACCESS = "ya29.secret-access-token"


def response(status=200, body=None):
    r = mock.Mock(status_code=status)
    r.json.return_value = body if body is not None else {}
    return r


class NotifyTest(unittest.TestCase):
    config = load_config()

    def test_message_carries_only_post_id(self):
        msg = notify.build_message("2027-03-15", self.config)["message"]
        self.assertEqual(msg["data"], {"post_id": "2027-03-15"})
        self.assertEqual(msg["topic"], self.config["notify"]["topic"])
        self.assertIn("15.03.2027", msg["notification"]["body"])
        self.assertEqual(msg["android"]["notification"]["channel_id"], "posts")

    def test_send_uses_header_token_and_project_url(self):
        session = mock.Mock()
        session.post.return_value = response(body={"name": "projects/nnclean-approve/messages/123"})
        name = notify.send("2027-03-15", self.config, INFO, session=session, token_fn=lambda info: ACCESS)
        self.assertTrue(name.endswith("/123"))
        url = session.post.call_args.args[0]
        kwargs = session.post.call_args.kwargs
        self.assertEqual(url, "https://fcm.googleapis.com/v1/projects/nnclean-approve/messages:send")
        self.assertEqual(kwargs["headers"]["Authorization"], f"Bearer {ACCESS}")
        self.assertNotIn(ACCESS, url)
        self.assertNotIn(ACCESS, json.dumps(kwargs["json"]))

    def test_error_does_not_leak_token(self):
        session = mock.Mock()
        session.post.return_value = response(403, {"error": {"status": "PERMISSION_DENIED", "message": "no"}})
        with self.assertRaises(notify.NotifyError) as ctx:
            notify.send("2027-03-15", self.config, INFO, session=session, token_fn=lambda info: ACCESS)
        self.assertIn("PERMISSION_DENIED", str(ctx.exception))
        self.assertNotIn(ACCESS, str(ctx.exception))

    def test_bad_post_id_sends_nothing(self):
        session = mock.Mock()
        with self.assertRaises(Exception):
            notify.send("../x", self.config, INFO, session=session, token_fn=lambda info: ACCESS)
        session.post.assert_not_called()

    def test_service_account_checks(self):
        self.assertEqual(notify.load_service_account(json.dumps(INFO))["project_id"], "nnclean-approve")
        for bad in ("not json", "[]", json.dumps({**INFO, "type": "authorized_user"}),
                    json.dumps({**INFO, "private_key": ""}), json.dumps({**INFO, "project_id": "../x"}),
                    json.dumps({**INFO, "token_uri": "https://evil.example/token"})):
            with self.assertRaises(notify.NotifyError, msg=bad[:30]):
                notify.load_service_account(bad)

    def test_missing_secret_is_not_an_error(self):
        with mock.patch.dict("os.environ", {}, clear=True), self.assertLogs("notify", "WARNING"):
            self.assertEqual(notify.main(["2027-03-15"]), 0)


if __name__ == "__main__":
    unittest.main()
