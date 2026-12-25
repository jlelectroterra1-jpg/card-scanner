"""The PC and the website matching (sync.py), through the real website code, with throw-away files."""
import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import closing
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import online
import sync
from userdb import UserDB, UserDBError


class SyncTest(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.pc = os.path.join(d.name, "user.db")
        for p in (mock.patch.object(online, "HOME", d.name), mock.patch.object(online.userdb, "BACKUP_DIR", os.path.join(d.name, "backups")),
                  mock.patch.object(sync, "PATH", os.path.join(d.name, "website.json")), mock.patch.object(sync, "call", self.call)):
            p.start()
            self.addCleanup(p.stop)
        self.lose = False
        online.start(online.invite("Ann"), "a long password")
        self.web = online.cards_of(1)
        self.key = online.pc_key(1)

    def call(self, key, what, body=None):
        env = dict(REQUEST_METHOD="POST" if body else "GET", PATH_INFO=f"/api/match/{what}", HTTP_HOST="cards.example", HTTP_X_KEY=key,
                   CONTENT_LENGTH=str(len(body or b"")))
        env["wsgi.input"] = io.BytesIO(body or b"")
        got = []
        out = b"".join(online.application(env, lambda status, headers: got.append(status)))
        if not got[0].startswith("200"):
            raise UserDBError(json.loads(out)["error"])
        if self.lose and body:
            raise UserDBError("no internet")
        return out

    def add(self, path, name, n=1):
        with closing(UserDB(path)) as db:
            db.add_card(name, name, "tst", "1", quantity=n)

    def cards(self, path):
        with closing(UserDB(path)) as db:
            return {r[0]: r[1] for r in db.conn.execute("SELECT card_name, quantity FROM collection_items")}

    def both(self, want):
        self.assertEqual((self.cards(self.pc), self.cards(self.web)), (want, want))

    def test_changes_go_both_ways_and_nothing_is_lost(self):
        self.add(self.pc, "Opt", 4)
        self.assertIsNone(sync.step(self.pc))  # not matched yet: touches nothing
        sync.page(self.pc, dict(do="connect", key=self.key))
        self.assertTrue(sync.state()["ask"])  # they never matched before, so it asks
        self.assertEqual((self.cards(self.pc), self.cards(self.web)), ({"Opt": 4}, {}))
        sync.page(self.pc, dict(do="keep", side="pc"))
        self.both({"Opt": 4})
        self.assertEqual(sync.step(self.pc), "same")

        self.add(self.web, "Duress")
        self.assertEqual(sync.step(self.pc), "pc")
        self.both({"Opt": 4, "Duress": 1})
        with closing(UserDB(self.pc)) as db:  # decks, links and dates come along, and the triggers are still there
            deck = db.create_deck("Blue")
            db.add_deck_card(deck, "Opt", 2, collection_item_id=db.conn.execute("SELECT id FROM collection_items WHERE card_name = 'Opt'").fetchone()[0])
            db.conn.execute("UPDATE decks SET updated_at = '2020-01-01T00:00:00Z'")
        self.assertEqual(sync.step(self.pc), "website")
        with closing(UserDB(self.web)) as db:
            self.assertEqual((db.deck(deck)["name"], db.deck_cards(deck)[0]["quantity"]), ("Blue", 2))
            self.assertEqual(db.conn.execute("SELECT updated_at FROM decks").fetchone()[0], "2020-01-01T00:00:00Z")
            self.assertEqual(db.conn.execute("SELECT COUNT(*) FROM sqlite_master WHERE type = 'trigger'").fetchone()[0], 4)
        self.assertEqual(sync.step(self.pc), "same")

        self.add(self.pc, "Shock")
        self.add(self.web, "Ponder")
        self.assertEqual(sync.step(self.pc), "ask")
        self.assertEqual((self.cards(self.pc)["Shock"], self.cards(self.web)["Ponder"]), (1, 1))
        self.assertEqual([sync.state()["ask"][side]["only"] for side in ("pc", "website")], [["1 × Shock"], ["1 × Ponder"]])
        self.assertEqual(sync.step(self.pc), "ask")  # it does not decide by itself later
        self.add(self.web, "Brainstorm")
        self.assertRaises(UserDBError, sync.step, self.pc, "pc")  # the page showed something older
        sync.step(self.pc, "website")
        self.both({"Opt": 4, "Duress": 1, "Ponder": 1, "Brainstorm": 1})
        self.assertIsNone(sync.state()["ask"])
        saved = [f for f in os.listdir(online.userdb.BACKUP_DIR) if f.startswith("user-") and "before-website" in f]
        self.assertTrue(any("Shock" in self.cards(os.path.join(online.userdb.BACKUP_DIR, f)) for f in saved))

    def test_only_dates_differ(self):
        for path in (self.pc, self.web):
            self.add(path, "Opt")
            with closing(UserDB(path)) as db:
                db.meta_set("where", path)
        sync.save(dict(key=self.key))
        self.assertEqual(sync.step(self.pc), "website")  # no question about nothing
        self.assertEqual(sync.step(self.pc), "same")

    def test_faults(self):
        self.add(self.pc, "Opt", 4)
        sync.save(dict(key=self.key))
        sync.step(self.pc)
        sync.step(self.pc, "pc")
        self.add(self.pc, "Shock")
        self.lose = True  # it arrived, but the answer got lost
        self.assertRaises(UserDBError, sync.step, self.pc)
        self.lose = False
        self.add(self.pc, "Duress")
        self.assertEqual(sync.step(self.pc), "website")
        self.both({"Opt": 4, "Shock": 1, "Duress": 1})
        os.remove(self.web)
        self.assertRaises(UserDBError, sync.step, self.pc)
        UserDB(self.web).close()  # the website lost everything: the PC must not follow by itself
        self.assertEqual(sync.step(self.pc), "ask")
        self.assertEqual(len(self.cards(self.pc)), 3)
        sync.step(self.pc, "pc")
        with closing(UserDB(self.web)) as db:
            now, text = sync.read(db)
            self.assertRaises(UserDBError, sync.write, db, "older", text)
            broken = json.loads(text)
            broken["rows"]["collection_items"][0][10] = -5
            self.assertRaises(Exception, sync.write, db, now, json.dumps(broken))
            self.assertEqual(sync.read(db)[0], now)
        self.assertRaises(ValueError, sync.unpack, sync.pack("x" * 1000)[:-5])
        self.assertFalse(sync.tried(self.pc) and self.key == online.pc_key(1))  # a newer key: the old one is out
        self.assertFalse(sync.tried(self.pc))
        self.assertIn("not known", sync.state()["error"])


if __name__ == "__main__":
    unittest.main()
