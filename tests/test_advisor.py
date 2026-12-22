"""The rules every AI swap must pass before it is shown.

    python -m unittest tests.test_advisor -v
"""
import json
import os
import sys
import time
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)
import advisor  # noqa: E402
import analyser  # noqa: E402
import edhrec_paste  # noqa: E402
from test_analyser_understanding import has_cards  # noqa: E402


def swap(cut, add):
    return dict(cut=cut, add=add, fixes="a problem", why="a reason")


class CheckTests(unittest.TestCase):
    B = dict(main=list("abcdefg"), owned=list("uvwxyz"), never_cut={"g"}, rejected={"r"})

    def test_only_valid_swaps_get_through(self):
        bad = [swap("not in deck", "u"), swap("g", "u"), swap("b", "not owned"), swap("b", "r"),
               dict(cut="b", add="u"), swap("a", "v"), swap("b", "z")]
        good, failed, _ = advisor.check(self.B, dict(swaps=[swap("a", "z")] + bad))
        self.assertEqual([(s["cut"], s["add"]) for s in good], [("a", "z")])
        self.assertEqual(len(failed), len(bad))

    def test_all_good_swaps_are_kept_and_problems_only_name_real_cards(self):
        good, failed, problems = advisor.check(self.B, dict(swaps=[swap(c, a) for c, a in zip("abcdef", "uvwxyz")],
                                                            problems=[dict(title="t", cards=["a", "a", "made up"])]))
        self.assertEqual((len(good), len(failed)), (6, 0))
        self.assertEqual(problems, [dict(title="t", cards=["a"])])

    def test_key_cards_unread_cards_and_combo_pieces_are_never_cut(self):
        b = dict(self.B, commanders=["boss"], info=lambda n: dict(type_line="Creature"),
                 combos=[dict(name="d + e", cards=["d", "e"], status="in_deck", missing=[])])
        cards = [dict(name=n, does="x", rating="core" if n == "a" else "ok", **{"with": ["boss", "made up", n]}) for n in "abde"]
        good, failed, _ = advisor.check(b, dict(cards=cards, swaps=[swap(c, a) for c, a in zip("abcd", "uvwx")]))
        self.assertEqual([s["cut"] for s in good], ["b"])  # a is a key card, c was never read, d is in a combo
        self.assertEqual(advisor.readings(b, cards)["b"]["with"], ["boss"])


class EdhrecPasteTests(unittest.TestCase):
    NAMES = [f"Card {c}" for c in "ABCDEFGHIJKL"] + ["Sacrifice", "Front // Back", "Lim-D\u00fbl's Vault", "Boss, the Big"]

    def test_reads_names_and_numbers_and_ignores_the_rest_of_the_page(self):
        tiles = "".join(f"Card {c}\n$1.50\n{40 + i}% of 1,234 decks\n+{i + 1}% synergy\n" for i, c in enumerate("ABCDEFGH"))
        page = ("Boss, the Big\nThemes\nSacrifice\n1.2K\nCard A\nHigh Synergy Cards\n" + tiles
                + "Front\n12%\ninclusion\n\u22123%\nsynergy\nLim-D\u00fbl\u2019s Vault\n9% of 50 decks\n0% synergy\nCard I 30% +2%\n")
        got = edhrec_paste.read(page, self.NAMES)
        self.assertEqual(len(got["cards"]), 11)
        self.assertEqual(got["cards"]["Card A"], [40, 1])  # its first mention has no numbers
        self.assertEqual(got["cards"]["Front // Back"], [12, -3])
        self.assertEqual(got["cards"]["Lim-D\u00fbl's Vault"], [9, 0])
        self.assertEqual(got["cards"]["Card I"], [30, 2])
        self.assertNotIn("Sacrifice", got["cards"])
        self.assertEqual(edhrec_paste.label(got, "Front // Back"), "in 12% of decks, synergy -3%")
        self.assertTrue(edhrec_paste.mentions(page, ["Boss, the Big"]))
        self.assertFalse(edhrec_paste.mentions(page, ["Someone Else"]))

    def test_reads_an_average_deck_and_refuses_anything_else(self):
        names = [f"Thing {i}" for i in range(40)]
        self.assertEqual(edhrec_paste.read("\n".join(f"1 {n}" for n in names), names)["average"], names)
        for text in ("", "hello", "Thing 1\n50%\n+3%"):
            self.assertEqual(edhrec_paste.read(text, names), dict(cards={}, average=[]))


class ClaudeTests(unittest.TestCase):
    def call(self, **out):
        with mock.patch.object(advisor, "find_claude", return_value="claude"), \
                mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": "x", "CLAUDE_CODE_USE_BEDROCK": "1"}), \
                mock.patch.object(advisor.subprocess, "run", return_value=mock.Mock(stdout=json.dumps(out), stderr="")) as run:
            try:
                return advisor._claude("deck"), run
            finally:
                self.env = run.call_args.kwargs["env"]

    def test_uses_the_plan_login_never_an_api_key(self):
        self.assertEqual(self.call(result="hi")[0], "hi")
        self.assertFalse([k for k in self.env if k.upper().startswith(("ANTHROPIC", "CLAUDE"))])

    def test_expired_login_asks_for_sign_in_and_other_errors_do_not(self):
        with self.assertRaises(advisor.NotSignedIn):
            self.call(is_error=True, result="Failed to authenticate: OAuth session expired and could not be refreshed")
        with self.assertRaises(advisor.AdviceError) as e:
            self.call(is_error=True, result="You've hit your usage limit")
        self.assertNotIsInstance(e.exception, advisor.NotSignedIn)


@unittest.skipUnless(has_cards(), "needs cards.db with oracle_cards")
class BriefTests(unittest.TestCase):
    def make(self):
        import shutil
        import tempfile

        import userdb
        from decks import DeckStore
        tmp = tempfile.mkdtemp(prefix="tmp_advisor_", dir=HERE)
        self.addCleanup(shutil.rmtree, tmp, True)
        old, userdb.BACKUP_DIR = userdb.BACKUP_DIR, os.path.join(tmp, "b")
        self.addCleanup(setattr, userdb, "BACKUP_DIR", old)
        db = userdb.UserDB(os.path.join(tmp, "u.db"))
        self.addCleanup(db.close)
        st = DeckStore(db)
        deck = st.create_deck("Talrand")
        st.commit_import(deck, st.parse_decklist("Commander\n1 Talrand, Sky Summoner\nDeck\n1 Ponder\n1 Counterspell\n5 Island"))
        own = {n: dict(owned=1, free=1, used_in=[], collection="Main") for n in
               ("Opt", "Preordain", "Ponder", "Lightning Bolt", "Ancestral Recall", "Brainstorm")}
        own["Brainstorm"]["free"] = 0
        self.addCleanup(setattr, analyser, "ownership_map", analyser.ownership_map)
        analyser.ownership_map = lambda udb, deck_id: own
        db.set_suggestion_feedback(deck, "Preordain", "not_for_deck")
        return db, st, deck

    def test_brief_only_offers_legal_in_colour_free_cards(self):
        db, st, deck = self.make()
        b = advisor.brief(db, st, deck)
        self.assertEqual(b["owned"], ["Opt"])  # in deck, off-colour, banned, in use and rejected are all left out
        self.assertEqual((b["size"], len(b["counts"]["Lands"])), (8, 5))
        self.assertIn("Opt | {U} | Instant | Scry 1", advisor.as_text(b))

    def test_the_second_read_can_throw_out_a_swap_and_correct_a_card(self):
        db, st, deck = self.make()
        stats = dict(sources=["Recommander"], scores={"Opt": 0.4, "Murmuring Mystic": 0.9, "Lightning Bolt": 1.0}, combos=[])
        b = advisor.brief(db, st, deck, stats)
        self.assertEqual(b["buy"], ["Murmuring Mystic"])  # not owned and in colour
        self.assertIn("fit 0.40", advisor.as_text(b))
        read = [dict(name=n, does="d", rating="weak", **{"with": []}) for n in ("Ponder", "Counterspell")]
        first = json.dumps(dict(plan="P.", cards=read, swaps=[swap("Ponder", "Opt")],
                                buy=[dict(add="Murmuring Mystic", why="w"), dict(add="Black Lotus", why="w")]))
        for keep, left in ((True, 1), (False, 0)):
            second = json.dumps(dict(swaps=[dict(cut="Ponder", add="Opt", keep=keep, why="checked", loss="l")],
                                     cards=[dict(name="Counterspell", does="makes a drake", rating="good",
                                                 **{"with": ["Talrand, Sky Summoner"]})]))
            said = [second, first]
            res = advisor.ask(b, send=lambda _t: said.pop())
            self.assertEqual((len(res["swaps"]), len(res["dropped"])), (left, 1 - left))
            self.assertEqual([x["add"] for x in res["buy"]], ["Murmuring Mystic"])
            self.assertEqual([(c["name"], c["rating"]) for c in res["cards"]], [("Ponder", "weak"), ("Counterspell", "good")])

    def test_an_unreadable_answer_is_an_error_not_a_crash(self):
        db, st, deck = self.make()
        b = advisor.brief(db, st, deck)
        for said in ("sorry, no", "{broken}", '{"swaps": ["x"]}', '{"problems": [1]}'):
            with self.assertRaises(advisor.AdviceError):
                advisor.ask(b, send=lambda _t, said=said: said)

    def test_get_swaps_from_checking_the_list_to_judging_the_card(self):
        from analyse_view import AnalyseScreen
        from test_analyser import FakeApp
        db, st, deck = self.make()
        app = FakeApp(db)
        sc = AnalyseScreen(app, 1400, 610, store=st)
        sc.mode, co = "coach", sc.coach
        sc.select_deck(deck)
        db.meta_set("player_stats", "no")
        answer = json.dumps(dict(plan="Cast spells. Attack with drakes.", cards=[dict(name="Ponder", does="d", rating="weak")],
                                 buy=[], problems=[dict(title="Slow", detail="d", cards=["Ponder"])],
                                 swaps=[swap("Ponder", "Opt"), swap("Ponder", "Lightning Bolt")]))
        review = json.dumps(dict(swaps=[dict(swap("Ponder", "Opt"), keep=True)]))
        with mock.patch.object(advisor, "_claude", side_effect=[answer, review]) as claude, \
                mock.patch.object(advisor.ask, "__defaults__", ("improve", "", "", lambda t: claude(t), lambda t: None)):
            co.click("c_start", None)
            self.assertTrue(co.state["checking"])  # nothing is asked until the list is confirmed
            claude.assert_not_called()
            sc.render()
            co.click("c_confirm", None)
            t0 = time.time()
            while co.started and time.time() - t0 < 60:
                time.sleep(0.05)
                sc.render()
        self.assertEqual([s["add"] for s in co.swaps()], ["Opt"])  # the off-colour one never shows
        for view in ("cards", "buy", "swaps"):
            co.click("c_view", view)
            sc.render()
        page = ("Opt", "Ponder", "Preordain", "Brainstorm", "Counterspell", "Negate", "Mana Leak", "Rapid Hybridization",
                "Pongify", "Murmuring Mystic", "Archmage Emeritus")
        app.clipboard_text = lambda: "Talrand, Sky Summoner\n" + "".join(f"{n}\n50% of 9 decks\n+{i}% synergy\n" for i, n in enumerate(page))
        co.click("c_edhrec", None)
        app.dialog.finish("paste")
        self.assertIsNone(co.state.get("edhrec"))  # not before you've seen what was read
        self.assertFalse([m for m in app.dialog.message if "Careful" in m])
        app.dialog.finish(True)
        self.assertEqual(co.state["edhrec"]["cards"]["Murmuring Mystic"], [50, 9])
        facts = advisor.brief(db, st, deck, None, co.state["edhrec"])
        self.assertEqual(facts["buy"][:2], ["Archmage Emeritus", "Murmuring Mystic"])  # best synergy first, only what isn't owned
        self.assertIn("EDHREC in 50% of decks, synergy +0%", advisor.as_text(facts))
        for view in ("cards", "swaps"):
            co.click("c_view", view)
            sc.render()
        co.click("c_wrong", "Ponder")
        app.dialog.text = "sets up my draws"
        app.dialog.finish(True)
        self.assertIn("sets up my draws", co.state["notes"][-1]["said"])
        names = lambda: {r["card_name"] for r in st.deck_cards(deck)}  # noqa: E731
        co.click("c_yes", "Opt")
        co.click("c_apply", None)
        self.assertIn("Ponder", names())  # not before you confirm
        app.dialog.finish(True)
        self.assertTrue("Opt" in names() and "Ponder" not in names())
        self.assertTrue(co.confirmed())
        self.assertEqual([t["into"] for t in co.trying], ["Opt"])
        co.click("c_bad", "Opt")
        app.dialog.text = "too slow"
        app.dialog.finish(True)
        self.assertEqual(co.trying, [])
        self.assertEqual(db.suggestion_feedback(deck)["Opt"], "not_for_deck")
        self.assertIn(dict(card="Opt", said="tried it, didn't work: too slow"), advisor.load_state(db, deck)["notes"])
        analyser.undo_last(db, st, deck)
        sc.after_change()
        self.assertEqual(co.swaps(), [])  # rejected: not offered again even though it would fit


if __name__ == "__main__":
    unittest.main()
