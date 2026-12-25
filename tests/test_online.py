"""The website version: who gets in, and that everybody sees only their own cards.

    python -m unittest tests.test_online
"""
import io
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import online  # noqa: E402


class OnlineTests(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        p = mock.patch.object(online, "HOME", d.name)
        p.start()
        self.addCleanup(p.stop)

    def ask(self, path, said=None, cookie="", **more):
        path, _, query = path.partition("?")
        body = b"" if said is None else json.dumps(said).encode()
        got = {}
        env = {"REQUEST_METHOD": "GET" if said is None else "POST", "PATH_INFO": path, "QUERY_STRING": query, "HTTP_HOST": "cards.example",
               "HTTP_ORIGIN": "https://cards.example", "CONTENT_TYPE": "application/json", "CONTENT_LENGTH": str(len(body)),
               "HTTP_COOKIE": cookie, "wsgi.input": io.BytesIO(body), **more}
        out = b"".join(online.application(env, lambda status, headers: got.update(status=int(status[:3]), headers=dict(headers))))
        return got["status"], json.loads(out) if "json" in got["headers"]["Content-Type"] else out, got["headers"]

    def join(self, name, password="a long password"):
        status, _, headers = self.ask("/api/new", dict(code=online.invite(name), password=password))
        self.assertEqual(status, 200)
        for word in ("HttpOnly", "SameSite=Strict", "Secure"):
            self.assertIn(word, headers["Set-Cookie"])
        return headers["Set-Cookie"].split(";")[0]

    def test_a_link_works_once_and_a_new_one_changes_the_password(self):
        code = online.invite("Sam")
        self.assertEqual(self.ask("/api/new", dict(code=code, password="short"))[0], 409)
        self.assertEqual(self.ask("/api/new", dict(code="wrong", password="a long password"))[0], 409)
        self.assertEqual(self.ask("/api/new", dict(code=code, password="a long password"))[0], 200)
        self.assertEqual(self.ask("/api/new", dict(code=code, password="another password"))[0], 409)
        old = online.invite("Sam")
        cookie = self.join("sam", "the new password")  # the same person, whatever the capitals
        self.assertEqual(self.ask("/api/new", dict(code=old, password="another password"))[0], 409)
        self.assertEqual(self.ask("/api/in", dict(name="SAM", password="a long password"))[0], 409)
        self.assertEqual(self.ask("/api/in", dict(name="SAM", password="the new password"))[0], 200)
        self.assertEqual(self.ask("/api/me", cookie=cookie)[1], dict(name="Sam"))
        with mock.patch.object(online, "INVITE_DAYS", -1):
            self.assertEqual(self.ask("/api/new", dict(code=online.invite("Late"), password="a long password"))[0], 409)
        with online.people() as c:
            self.assertNotIn("the new password", "".join(c.iterdump()))

    def test_guessing_is_stopped(self):
        self.join("Sam")
        for _ in range(online.TRIES):
            self.assertIn("wrong", self.ask("/api/in", dict(name="Sam", password="nope"))[1]["error"])
        self.assertIn("Too many", self.ask("/api/in", dict(name="sam", password="a long password"))[1]["error"])
        self.assertIn("wrong", self.ask("/api/in", dict(name="Nobody", password="nope"))[1]["error"])  # does not say who has an account
        with mock.patch.object(online, "TRY_SECONDS", -1):
            self.assertEqual(self.ask("/api/in", dict(name="Sam", password="a long password"))[0], 200)

    def test_only_your_own_cards_and_only_looking(self):
        a, b = self.join("Ann"), self.join("Bob")
        db = online.UserDB(online.cards_of(1))
        db.create_deck("Ann's secret deck")
        db.close()
        for path in ("/api/decks", "/api/deck/1", "/api/collection", "/api/rules", "/api/tokens/1", "/api/me"):
            for nobody in ("", "in=nope"):
                self.assertEqual(self.ask(path, cookie=nobody)[0], 401, path)
        self.assertEqual([d["name"] for d in self.ask("/api/decks", cookie=a)[1]], ["Ann's secret deck"])
        self.assertEqual(self.ask("/api/decks", cookie=b)[1], [])
        self.assertEqual(self.ask("/api/deck/1", cookie=b)[0], 404)
        for what in ("delete", "swap", "say", "scan", "build", "phones"):
            self.assertEqual(self.ask(f"/api/{what}/1", dict(do="apart", name="Ann's secret deck"), a)[0], 404, what)
        for path in ("/people.db", "/1.db", "/../data/user.db", "/api/jobs/1", "/qr.png"):
            self.assertEqual(self.ask(path, cookie=a)[0], 404, path)
        for bad in ("https://evil.example", "http://cards.example"):
            self.assertEqual(self.ask("/api/out", {}, a, HTTP_ORIGIN=bad)[0], 403)
        self.assertEqual(self.ask("/api/out", {}, a)[0], 200)
        self.assertEqual([self.ask("/api/decks", cookie=x)[0] for x in (a, b)], [401, 200])

    def test_load_puts_a_copy_in_one_account(self):
        a, b = self.join("Ann"), self.join("Bob")
        source = os.path.join(online.HOME, "pc.db")
        db = online.UserDB(source)
        db.create_deck("From the PC")
        db.close()
        online.load("ann", source)
        self.assertEqual([[d["name"] for d in self.ask("/api/decks", cookie=x)[1]] for x in (a, b)], [["From the PC"], []])
        self.assertRaises(online.No, online.load, "Nobody", source)


if __name__ == "__main__":
    unittest.main()
