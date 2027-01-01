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
        for p in (mock.patch.object(online, "HOME", d.name), mock.patch.object(online.userdb, "BACKUP_DIR", os.path.join(d.name, "backups"))):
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

    def test_only_your_own_cards(self):
        a, b = self.join("Ann"), self.join("Bob")
        db = online.UserDB(online.cards_of(1))
        db.create_deck("Ann's secret deck")
        db.close()
        for path in ("/api/decks", "/api/deck/1", "/api/collection", "/api/download", "/api/sets", "/api/set", "/api/trade", "/api/wishes", "/api/rules", "/api/tokens/1", "/api/me"):
            for nobody in ("", "in=nope"):
                self.assertEqual(self.ask(path, cookie=nobody)[0], 401, path)
        self.assertEqual([d["name"] for d in self.ask("/api/decks", cookie=a)[1]], ["Ann's secret deck"])
        self.assertEqual(self.ask("/api/decks", cookie=b)[1], [])
        self.assertEqual(self.ask("/api/deck/1", cookie=b)[0], 404)
        for what in ("delete", "decks", "cards", "wish", "binders", "scan", "build", "swap"):
            self.assertEqual(self.ask(f"/api/{what}/1", dict(do="apart", name="Ann's secret deck"))[0], 401, what)
        self.assertEqual(self.ask("/api/delete/1", dict(do="apart", name="Ann's secret deck"), b)[0], 409)
        self.assertEqual(self.ask("/api/phones/1", dict(do="code"), a)[0], 404)
        for what in ("say", "replace", "weaker", "test"):  # these need a PC, and this person has none
            self.assertEqual(self.ask(f"/api/{what}/1", dict(text="x", card="x", bracket=2, do="start"), a)[0], 409, what)
        for path, want in (("", 200), ("app.js", 200), ("models/en_dict.json", 200), ("build_data.py", 404), ("../online.py", 404), ("data/../../online.py", 404), ("_test/00.jpg", 404)):
            self.assertEqual(self.ask("/scanner/" + path)[0], want, path)
        for path in ("/people.db", "/1.db", "/../data/user.db", "/qr.png"):
            self.assertEqual(self.ask(path, cookie=a)[0], 404, path)
        for bad in ("https://evil.example", "http://cards.example"):
            self.assertEqual(self.ask("/api/out", {}, a, HTTP_ORIGIN=bad)[0], 403)
        ask = dict(do="ask", commander="Krenko, Mob Boss", style="balanced")
        self.assertEqual(self.ask("/api/build/0", ask, a)[0], 409)  # no PC
        online.pc_key(1)
        self.assertEqual(self.ask("/api/build/0", ask, a)[0], 200)
        self.assertEqual([(x["deck"], x["what"], x["said"]) for x in online.asks(1)], [(0, "build", ask)])
        self.assertTrue(self.ask("/api/jobs/0", cookie=a)[1]["build:balanced:Krenko, Mob Boss"]["waiting"])
        self.assertEqual(self.ask("/api/jobs/0", cookie=b)[1], {})
        self.assertEqual(self.ask("/api/say/0", dict(cancel="build:balanced:Krenko, Mob Boss"), a)[0], 200)
        self.assertEqual(online.asks(1), [])
        self.assertEqual(self.ask("/api/out", {}, a)[0], 200)
        self.assertEqual([self.ask("/api/decks", cookie=x)[0] for x in (a, b)], [401, 200])

    def test_the_front_page_is_only_added_up_again_after_a_change(self):
        a, b = self.join("Ann"), self.join("Bob")
        real, names = online.webapp.Decks.list, lambda who: [d["name"] for d in self.ask("/api/decks", cookie=who)[1]]
        with mock.patch.object(online.webapp.Decks, "list", autospec=True, side_effect=real) as add_up:
            self.assertEqual(names(a), [])
            self.ask("/api/decks/0", dict(do="new", name="One"), a)
            first = names(a)
            self.assertEqual(len(first), 1)
            before = add_up.call_count
            self.assertEqual((names(a), add_up.call_count), (first, before))
            self.assertEqual(names(b), [])  # never somebody else's
            os.utime(online.cards_of(1), (1, 1))  # a set time: two changes within one tick of the clock look the same
            self.assertEqual((names(a), add_up.call_count), (first, before + 2))

    def test_load_puts_a_copy_in_one_account(self):
        a, b = self.join("Ann"), self.join("Bob")
        source = os.path.join(online.HOME, "pc.db")
        db = online.UserDB(source)
        db.create_deck("From the PC")
        db.close()
        online.load("ann", source)
        self.assertEqual([[d["name"] for d in self.ask("/api/decks", cookie=x)[1]] for x in (a, b)], [["From the PC"], []])
        self.assertRaises(online.No, online.load, "Nobody", source)
        self.assertRaises(online.No, online.load, "Ann", source)  # never over cards that are there

    def test_making_a_collection_and_a_deck_by_hand(self):
        a, b = self.join("Ann"), self.join("Bob")
        do = lambda what, n=0, **said: self.ask(f"/api/{what}/{n}", said, a)[:2]  # noqa: E731
        mine = lambda: {c["name"]: (c["qty"], c["free"]) for c in self.ask("/api/collection", cookie=a)[1]["cards"]}  # noqa: E731
        ring = self.ask("/api/find?search=sol+ring", cookie=a)[1][0]
        self.assertEqual((ring["name"], ring["owned"], ring["lead"]), ("Sol Ring", 0, False))
        self.assertEqual(self.ask("/api/find?search=%25", cookie=a)[1], [])  # a wildcard is just a letter
        self.assertIn(ring["id"], [v["id"] for v in self.ask("/api/versions?name=Sol+Ring", cookie=a)[1]])
        self.assertEqual(do("cards", do="add", id=ring["id"], finish="nonfoil", qty=2)[0], 200)
        for bad in (0, -1, "2", 10**6):
            self.assertEqual(do("cards", do="add", id=ring["id"], qty=bad)[0], 400)
        item = self.ask("/api/collection", cookie=a)[1]["cards"][0]["item"]
        self.assertEqual(do("cards", do="set", item=item, was=5, qty=1)[0], 409)  # an old page
        self.assertEqual(do("cards", do="set", item=item, was=2, qty=1)[0], 200)
        self.assertEqual(mine(), {"Sol Ring": (1, 1)})
        self.assertEqual(do("binders", do="new", name="Red box")[0], 200)
        self.assertEqual([[b["name"] for b in self.ask("/api/collection", cookie=x)[1]["binders"]] for x in (a, b)], [["Main Collection", "Red box"], ["Main Collection"]])
        self.assertEqual([do("wish", do="add", id=ring["id"], qty=2)[0], do("wish", do="set", id=ring["id"], was=9, qty=0)[0]], [200, 409])
        self.assertEqual([[(c["name"], c["qty"]) for c in self.ask("/api/wishes", cookie=x)[1]["cards"]] for x in (a, b)], [[("Sol Ring", 2)], []])

        status, made = do("decks", do="new", name="Elves", list="Commander\n1 Marwyn, the Nurturer\nDeck\n1 Sol Ring\n3 Forest\n1 Not A Real Card", own=True)
        self.assertEqual((status, made["unknown"]), (200, ["Not A Real Card"]))
        n = made["deck"]
        self.assertEqual(mine(), {"Sol Ring": (1, 0), "Marwyn, the Nurturer": (1, 0), "Forest": (3, 0)})  # the Sol Ring you had is used, not a second one
        cards = lambda: {c["name"]: (g["name"], c["qty"]) for g in self.ask(f"/api/deck/{n}", cookie=a)[1]["groups"] for c in g["cards"]}  # noqa: E731
        start = cards()
        self.assertIn("already", do("decks", n, do="add", id=ring["id"])[1]["error"])
        self.assertEqual(do("cards", do="set", item=item, was=1, qty=0)[0], 409)  # it is in a deck
        undo = do("decks", n, do="out", id=ring["id"], name="Sol Ring")[1]["undo"]
        self.assertNotIn("Sol Ring", cards())
        self.assertEqual(mine()["Sol Ring"], (1, 1))
        self.assertEqual(do("decks", n, do="undo", undo=undo)[0], 200)
        self.assertEqual((cards(), mine()["Sol Ring"]), (start, (1, 0)))
        self.assertEqual(do("decks", n, do="undo", undo=undo)[0], 409)  # only once the deck is what it was after the change
        elf = next(c for c in self.ask("/api/find?search=ezuri+renegade", cookie=a)[1])
        self.assertEqual(do("decks", n, do="lead", id=ring["id"])[0], 409)
        self.assertEqual(do("decks", n, do="lead", id=elf["id"])[0], 200)
        self.assertEqual((cards()[elf["name"]][0], cards()["Marwyn, the Nurturer"][0]), ("Commander", "Creature"))
        self.assertEqual(do("decks", do="new", name="Bad", list="nothing here at all")[0], 409)
        self.assertEqual(len(self.ask("/api/decks", cookie=a)[1]), 1)

        text = "\ufeffName,Set code,Collector number,Foil,Quantity,Scryfall ID\nSol Ring,,,normal,4,%s\nWho Knows,,,normal,1,\n" % ring["id"]
        self.assertEqual(do("cards", do="look", text=text)[1], dict(cards=4, before=False, unknown=["Who Knows"]))
        self.assertEqual(do("cards", do="file", text=text)[1], dict(added=4))
        self.assertEqual(do("cards", do="file", text=text)[0], 409)  # not twice by accident
        self.assertEqual(mine()["Sol Ring"], (5, 4))
        for _ in range(5):
            extra = do("decks", do="new", name="Gone", list="1 Island")[1]["deck"]
            self.assertEqual(do("delete", extra, do="apart", name="Gone")[0], 200)
        self.assertEqual(len(os.listdir(online.userdb.BACKUP_DIR)), online.BACKUPS)
        self.assertEqual((self.ask("/api/decks", cookie=b)[1], self.ask("/api/collection", cookie=b)[1]["count"]), ([], 0))
        self.assertFalse([f for f in os.listdir(online.HOME) if f.endswith(("-wal", "-shm"))])


if __name__ == "__main__":
    unittest.main()
