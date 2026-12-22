"""Test my deck: the quick games against the real odds, mana, combos, and Forge with made-up answers (no Java needed)."""
import os
import random
import sys
import time
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]

import playtest as T  # noqa: E402
from test_analyser_understanding import has_cards  # noqa: E402


def card(name, line, cost="", text="", identity="WUBRG", roles=()):
    return T.read_card(dict(name=name, type_line=line, cost=cost, text=text), identity, roles)


FOREST = card("Forest", "Basic Land — Forest", text="({T}: Add {G}.)")
ISLAND = card("Island", "Basic Land — Island")
BIG = card("Big", "Creature — Beast", "{9}{G}")
SAID = """Game Outcome: Match Duration 0m : 05s
Game Outcome: Turn {turn}
Game Outcome: Ai(1)-{a} has {x} because all opponents have lost
Game Outcome: Ai(2)-{b} has {y} because life total reached 0
"""


class CardTests(unittest.TestCase):
    def colours(self, *a, **k):
        return ["".join(sorted(u)) for u in card(*a, **k)["makes"]]

    def test_what_mana_a_card_gives(self):
        self.assertEqual(self.colours("Forest", "Basic Land — Forest"), ["G"])
        self.assertEqual(self.colours("Sol Ring", "Artifact", "{1}", "{T}: Add {C}{C}."), ["", ""])
        self.assertEqual(self.colours("Signet", "Artifact", "{2}", "{1}, {T}: Add {U}{R}."), ["RU"])  # it costs one to use
        self.assertEqual(self.colours("Pain land", "Land", "", "{T}: Add {C}.\n{T}: Add {B} or {G}. This land deals 1 damage to you."), ["BG"])
        self.assertEqual(self.colours("Fetch", "Land", "", "{T}, Sacrifice this land: Search your library for a basic land card", identity="WB"), ["BW"])
        self.assertEqual(self.colours("Petal", "Artifact", "{0}", "{T}, Sacrifice this artifact: Add one mana of any color."), [])  # only once
        self.assertEqual(self.colours("Treasure maker", "Instant", "{R}", 'Create a Treasure token. ({T}, Sacrifice this token: Add {R}.)'), [])
        self.assertTrue(card("Guildgate", "Land", "", "This land enters tapped.\n{T}: Add {G}.")["slow"])
        self.assertFalse(card("Shock", "Land", "", "As this land enters, you may pay 2 life. If you don't, it enters tapped.")["slow"])

    def test_paying(self):
        g, gu, none = frozenset("G"), frozenset("GU"), frozenset()
        cost = card("X", "Creature", "{1}{G}{U}")["cost"]
        self.assertEqual(T.pay([g, gu, none], cost), [])
        self.assertIsNone(T.pay([g, g, none], cost))
        self.assertIsNone(T.pay([g, gu], cost))


class QuickGameTests(unittest.TestCase):
    def test_the_games_follow_the_real_odds(self):
        r = T.goldfish([FOREST] * 37 + [BIG] * 62, [], games=4000, seed=1)
        self.assertAlmostEqual(r["keep"], 100 * sum(T.exactly(99, 37, 7, k) for k in range(2, 6)), delta=2.5)
        # nothing is castable, so the pieces of a "combo" are only drawn: 7 cards and one a turn
        deck = [FOREST] * 97 + [card("A", "Artifact", "{9}{G}{G}{G}{G}{G}{G}"), card("B", "Artifact", "{9}{G}{G}{G}{G}{G}{G}")]
        with mock.patch.object(T, "keepable", lambda hand: True):
            r = T.goldfish(deck, [], [["A", "B"]], games=6000, seed=2)
        for turn, share in zip(T.COMBO_TURNS, r["combos"][0]["by"]):
            self.assertAlmostEqual(share, 100 * (7 + turn) * (6 + turn) / (99 * 98), delta=1.2)

    def test_it_notices_what_is_wrong(self):
        leader = card("Boss", "Legendary Creature", "{2}{U}")
        few, many = (T.goldfish([FOREST] * n + [BIG] * (99 - n), [], games=300, seed=3) for n in (20, 65))
        self.assertGreater(few["stuck"], 30)
        self.assertGreater(many["flooded"], 50)
        wrong = T.goldfish([FOREST] * 36 + [ISLAND] * 2 + [BIG] * 61, [leader], games=300, seed=3)
        self.assertEqual((wrong["worst"], wrong["colour"] > 50), ("U", True))
        self.assertIn("blue", T.tips(wrong)[0][1])
        good = T.goldfish([ISLAND] * 38 + [BIG] * 61, [leader], games=300, seed=3)
        self.assertEqual((good["commander"], good["colour"]), (3, 0))
        self.assertTrue(all(1 <= len(T.tips(r)) <= 3 for r in (few, many, wrong, good)))
        self.assertEqual(good, T.goldfish([ISLAND] * 38 + [BIG] * 61, [leader], games=300, seed=3))  # same seed, same games

    def test_a_tutor_finds_only_what_it_can(self):
        demonic, worldly = dict(name="Demonic", value=2, tutor=["unrestricted"]), dict(name="Worldly", value=1, tutor=["creature"])
        combo = dict(pieces={"A": "Creature", "B": "Artifact"}, tutors=[demonic, worldly])
        self.assertTrue(T.found(combo, {"A", "B"}, 1))
        self.assertTrue(T.found(combo, {"Demonic", "Worldly"}, 5))
        self.assertTrue(T.found(combo, {"B", "Worldly"}, 5))
        self.assertFalse(T.found(combo, {"A", "Worldly"}, 5))
        self.assertFalse(T.found(combo, {"B", "Demonic"}, 1))  # not paid for yet

    def test_a_third_hand_costs_a_card(self):
        with mock.patch.object(T, "keepable", side_effect=[False, False, False, True]):
            hand, library, taken, first = T.opening([FOREST] * 40 + [BIG] * 59, random.Random(1))
        self.assertEqual((len(hand), len(library), taken, first), (6, 93, 2, False))


class ForgeTests(unittest.TestCase):
    def test_reading_a_game(self):
        won = SAID.format(turn=9, a="ME", x="won", b="D1", y="lost")
        self.assertEqual(T.read_game(won), dict(won=True, turn=9))
        self.assertEqual(T.read_game(SAID.format(turn=9, a="D1", x="won", b="ME", y="lost")), dict(won=False, turn=9))
        self.assertEqual(T.read_game(SAID.format(turn=24, a="ME", x="won", b="D1", y="won")), dict(won=None, turn=24))  # out of time
        self.assertIsNone(T.read_game("Exception in thread main"))

    def test_a_deck_file(self):
        names = {"delver of secrets": "Delver of Secrets", "fire // ice": "Fire // Ice", "island": "Island"}
        text, unknown = T.dck("ME", [(1, "Delver of Secrets // Insectile Aberration", True), (1, "Fire // Ice", False), (9, "Island", False), (1, "Brand New", False)], names)
        self.assertEqual(text.split("\n")[1:], ["Name=ME", "[Commander]", "1 Delver of Secrets", "[Main]", "1 Fire // Ice", "9 Island", ""])
        self.assertEqual(unknown, ["Brand New"])

    def match(self, run, n=6):
        with mock.patch.object(T, "forge_names", lambda: {"island": "Island"}):
            m = T.Match([(99, "Island", False)], [(f"Deck {i}", [(99, "Island", False)]) for i in range(n)], run=run)
            t0 = time.time()
            while not m.done and time.time() - t0 < 10:
                time.sleep(0.02)
        self.assertTrue(m.done)
        return m

    def test_games_are_counted_and_a_crash_is_not_a_loss(self):
        def run(folder, files, on_start):
            i = int(next(f for f in files if f != "me.dck")[1:-4])
            self.assertTrue(all(os.path.exists(os.path.join(folder, f)) for f in files))
            return "" if i == 0 else SAID.format(turn=5 + i, a="ME", x="won" if i < 4 else "lost", b=f"D{i}", y="lost" if i < 4 else "won")
        r = self.match(run).summary()
        self.assertEqual((r["played"], r["won"], r["lost"], r["failed"], r["win_turn"], r["best"][0], r["worst"][0]), (5, 3, 2, 1, 7, "Deck 1", "Deck 4"))

    def test_stop_ends_the_game_that_is_playing(self):
        killed = []

        class Process:
            def kill(self):
                killed.append(1)

        def run(folder, files, on_start):
            on_start(Process())
            m.stop()
            return ""
        with mock.patch.object(T, "forge_names", lambda: {"island": "Island"}), mock.patch.object(T.threading.Thread, "start"):
            m = T.Match([(99, "Island", False)], [("Deck", [(99, "Island", False)])] * 5, run=run)
        with mock.patch.object(T, "forge_names", lambda: {"island": "Island"}):
            m._go()
        self.assertTrue(m.done and m.stopped and killed and not m.games)

    @unittest.skipUnless(has_cards(), "needs data/cards.db")
    def test_a_saved_test_knows_when_the_deck_changed(self):
        from test_advisor import BriefTests
        db, st, deck = BriefTests.make(self)
        with self.assertRaises(ValueError):
            T.solo(db, st, deck)  # only a few cards
        st.commit_import(deck, st.parse_decklist("Deck\n60 Island"))
        r = T.solo(db, st, deck, games=50, seed=1)
        self.assertEqual(r["games"], 50)
        stamp = T.advisor.list_stamp(T.deck_rows(db, st, deck))
        self.assertEqual(T.load(db, deck)["solo"]["stamp"], stamp)
        with mock.patch.object(T, "forge_files", lambda: ("java", "jar")), mock.patch.object(T, "precons", lambda: []), \
                mock.patch.object(T, "opponents", lambda *_a: [("Other", [(99, "Island", False)])]), \
                mock.patch.object(T, "forge_names", lambda: {r["card_name"].lower(): r["card_name"] for r in T.deck_rows(db, st, deck)}):
            m = T.start_games(db.path, db, st, deck, run=lambda *_a: SAID.format(turn=8, a="ME", x="won", b="D0", y="lost"))
            self.addCleanup(T.MATCHES.clear)
            t0 = time.time()
            while not m.done and time.time() - t0 < 10:
                time.sleep(0.02)
            m._processes.clear()
        kept = T.load(db, deck)
        self.assertEqual((m.error, kept["forge"]["won"], kept["solo"]["games"], kept["forge"]["stamp"]), ("", 1, 50, stamp))
        import webapp
        web = webapp.Decks(db.path)
        self.addCleanup(web.close)
        page = web.test(deck)
        self.assertEqual((page["forge"]["won"], page["forge"]["fresh"], page["solo"]["fresh"], len(page["cards"]), page["playing"]),
                         (1, True, True, sum(r["quantity"] for r in T.deck_rows(db, st, deck)) - 1, None))
        self.assertIsNone(web.test(999))
        st.commit_import(deck, st.parse_decklist("Deck\n1 Opt"))
        self.assertFalse(web.test(deck)["solo"]["fresh"])  # the deck changed: the page tests it again
        webapp.act(db.path, "test", deck, dict(do="solo"))
        self.assertTrue(web.test(deck)["solo"]["fresh"])
        self.assertIsNone(webapp.act(db.path, "test", deck, dict(do="other")))
        with mock.patch.object(T, "forge_files", lambda: None), self.assertRaises(webapp.advisor.AdviceError):
            webapp.act(db.path, "test", deck, dict(do="start"))
        with mock.patch.object(T, "forge_files", lambda: None), self.assertRaises(ValueError):
            T.start_games(db.path, db, st, deck)


if __name__ == "__main__":
    unittest.main()
