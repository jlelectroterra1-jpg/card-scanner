"""Check my deck: rescan a deck, compare it with the app's list, change only what you agree with.

    python -m unittest tests.test_check_deck -v
"""
import os
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)
import analyser  # noqa: E402
import userdb  # noqa: E402
from decks import DeckStore  # noqa: E402

HAS_CARDS = os.path.exists(os.path.join(os.path.dirname(HERE), "data", "cards.db"))


@unittest.skipUnless(HAS_CARDS, "needs cards.db")
class CheckDeckTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="tmp_check_", dir=HERE)
        self.addCleanup(shutil.rmtree, self.tmp, True)
        old, userdb.BACKUP_DIR = userdb.BACKUP_DIR, os.path.join(self.tmp, "b")
        self.addCleanup(setattr, userdb, "BACKUP_DIR", old)
        self.db = userdb.UserDB(os.path.join(self.tmp, "u.db"))
        self.addCleanup(self.db.close)
        self.st = DeckStore(self.db)
        for n in ("Sol Ring", "Opt", "Ponder"):
            c = self.st.default_printing(n)
            self.db.add_card(c["id"], n, c["set_code"], c["collector_number"])
        self.caesar = self.deck("Caesar", "Commander\n1 Caesar, Legion's Emperor\nDeck\n1 Sol Ring\n5 Swamp")
        self.storm = self.deck("Storm", "Commander\n1 Talrand, Sky Summoner\nDeck\n1 Ponder\n1 Counterspell\n5 Island")

    def deck(self, name, text):
        d = self.st.create_deck(name)
        self.st.commit_import(d, self.st.parse_decklist(text))
        return d

    def scan(self, *names):
        return [dict(id=self.st.default_printing(n)["id"], finish="nonfoil", name=n) for n in names]

    def names(self, deck):
        out = {}
        for r in self.st.deck_cards(deck):
            out[r["card_name"]] = out.get(r["card_name"], 0) + r["quantity"]
        return out

    def everything(self):
        return [tuple(r) for r in self.db.conn.execute(
            "SELECT deck_id, card_name, quantity, role, collection_item_id FROM deck_cards ORDER BY deck_id, card_name")]

    def test_compare_finds_every_kind_of_difference_and_changes_nothing(self):
        before = self.everything()
        got = self.st.compare_scan(self.storm, self.scan("Ponder", "Sol Ring", "Opt", *["Island"] * 6))
        self.assertEqual({c["name"]: (c["have"], c["now"]) for c in got["changes"]},
                         {"Counterspell": (1, 0), "Island": (5, 6), "Opt": (0, 1), "Sol Ring": (0, 1)})
        asked = {c["name"]: c["decks"] for c in got["changes"] if c["decks"]}
        self.assertEqual(asked, {"Sol Ring": [(self.caesar, "Caesar")]})  # Opt is free, basics are never asked about
        self.assertEqual(got["commander_missing"], ["Talrand, Sky Summoner"])
        self.assertEqual((got["count"], got["matched"]), (8, 6))
        self.assertEqual(self.everything(), before)

    def test_another_printing_is_not_a_difference(self):
        ids = [p["id"] for p in self.st.printings("Counterspell")]
        mine = next(r["scryfall_id"] for r in self.st.deck_cards(self.storm) if r["card_name"] == "Counterspell")
        other = dict(id=next(i for i in ids if i != mine), finish="nonfoil")
        got = self.st.compare_scan(self.storm, self.scan("Talrand, Sky Summoner", "Ponder", *["Island"] * 5) + [other])
        self.assertEqual((got["changes"], got["commander_missing"]), ([], []))

    def test_moved_card_changes_both_decks_and_undo_restores_both(self):
        before, owned = self.everything(), self.db.copies_owned("Sol Ring")
        got = self.st.compare_scan(self.storm, self.scan("Ponder", "Sol Ring", *["Island"] * 3))
        self.st.apply_check(self.storm, [dict(c, from_deck=self.caesar if c["name"] == "Sol Ring" else None)
                                         for c in got["changes"]])
        self.assertEqual(self.names(self.storm), {"Talrand, Sky Summoner": 1, "Ponder": 1, "Sol Ring": 1, "Island": 3})
        self.assertNotIn("Sol Ring", self.names(self.caesar))
        ring = next(r for r in self.st.deck_cards(self.storm) if r["card_name"] == "Sol Ring")
        self.assertIsNotNone(ring["collection_item_id"])  # the owned copy moved along with it
        self.assertEqual(self.db.copies_owned("Sol Ring"), owned)
        analyser.undo_last(self.db, self.st, self.caesar)  # from either deck
        self.assertEqual(self.everything(), before)
        self.assertIsNone(self.db.last_applied(self.storm))

    def test_undo_refuses_when_the_other_deck_changed_again(self):
        got = self.st.compare_scan(self.storm, self.scan("Ponder", "Counterspell", "Sol Ring", *["Island"] * 5))
        self.st.apply_check(self.storm, [dict(got["changes"][0], from_deck=self.caesar)])
        got = self.st.compare_scan(self.caesar, self.scan("Opt", *["Swamp"] * 5))
        self.st.apply_check(self.caesar, got["changes"])
        after = self.everything()
        with self.assertRaises(userdb.UserDBError):
            analyser.undo_last(self.db, self.st, self.storm)
        self.assertEqual(self.everything(), after)

    def test_another_copy_never_touches_the_other_deck(self):
        got = self.st.compare_scan(self.storm, self.scan("Ponder", "Counterspell", "Sol Ring", *["Island"] * 5))
        not_in = self.st.apply_check(self.storm, [dict(c, from_deck=None) for c in got["changes"]])
        self.assertIn("Sol Ring", self.names(self.caesar))
        self.assertEqual([self.db.deck_card(i)["card_name"] for i in not_in], ["Sol Ring"])  # offered for the Collection

    def test_a_failed_update_changes_nothing(self):
        got = self.st.compare_scan(self.storm, self.scan("Opt", "Sol Ring"))
        before = self.everything()
        bad = [dict(c, from_deck=self.caesar if c["name"] == "Opt" else None) for c in got["changes"]]  # Opt isn't in Caesar
        with self.assertRaises(ValueError):
            self.st.apply_check(self.storm, bad)
        self.assertEqual(self.everything(), before)
        self.assertIsNone(self.db.last_applied(self.storm))


if __name__ == "__main__":
    unittest.main()
