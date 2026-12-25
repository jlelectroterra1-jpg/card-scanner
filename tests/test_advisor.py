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

    def test_reads_the_lift_page_as_text_or_with_links(self):
        for name in ("{}\n$6.99\n$4.19", "* [{}](https://x/cards/y)\n[$6.99](https://x/z?p=20%25)", "{}$6.99$4.19"):
            page = "".join(name.format(f"Card {c}") + f"\n1{i}\n%\nInclusion\n1.38K\nDecks\n{i}.5\nLift\n" for i, c in enumerate("ABCDEFGHIJ"))
            got = edhrec_paste.read(page, self.NAMES)
            self.assertEqual((len(got["cards"]), got["score"], got["cards"]["Card C"]), (10, "lift", [12, 2.5]))
        self.assertEqual(edhrec_paste.label(got, "Card C"), "in 12% of decks, lift 2.5")

    def test_reads_an_average_deck_and_refuses_anything_else(self):
        names = [f"Thing {i}" for i in range(40)]
        self.assertEqual(edhrec_paste.read("\n".join(f"1 {n}" for n in names), names)["average"], names)
        for text in ("", "hello", "Thing 1\n50%\n+3%"):
            self.assertEqual(edhrec_paste.read(text, names), dict(cards={}, score="synergy", average=[]))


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
        self.assertEqual(b["buy"][0], "Murmuring Mystic")  # not owned and in colour
        self.assertIn("Rhystic Study", b["buy"])  # and Game Changers, to reach a higher bracket
        self.assertNotIn("Smothering Tithe", b["buy"])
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

    def test_no_swap_goes_past_the_bracket_you_want(self):
        db, st, deck = self.make()
        for n in ("Cyclonic Rift", "Mana Vault", "Isochron Scepter"):
            analyser.ownership_map(db, deck)[n] = dict(owned=1, free=1, used_in=[], collection="Main")
        combo = dict(cards=["Ponder", "Isochron Scepter"], name="Ponder + Isochron Scepter", status="one_away",
                     missing=["Isochron Scepter"], produces=["x"], also_needs=0)
        b = advisor.brief(db, st, deck, dict(sources=[], scores={}, combos=[combo]))
        self.assertEqual(advisor.bracket_with(b)[0], 2)
        two = lambda adds, limit: [s["add"] for s in advisor.check(b, dict(swaps=[  # noqa: E731
            swap(c, a) for c, a in zip(("Counterspell", "Island"), adds)]), limit)[0]]
        self.assertEqual(two(["Cyclonic Rift", "Mana Vault"], 2), [])
        self.assertEqual(two(["Cyclonic Rift", "Mana Vault"], 3), ["Cyclonic Rift"])  # fast mana and two-card combos are bracket 4
        self.assertEqual(two(["Cyclonic Rift", "Isochron Scepter"], 3), ["Cyclonic Rift"])
        self.assertEqual(two(["Cyclonic Rift", "Mana Vault"], 4), ["Cyclonic Rift", "Mana Vault"])
        up, stay = advisor.bracket_note(b, 3), advisor.bracket_note(b, 2)
        self.assertIn("owner has free: Cyclonic Rift, Mana Vault", up)
        self.assertNotIn("Move it up", stay)
        self.assertIn("as strong as that bracket allows", stay)
        self.assertEqual([advisor.target_for(g, n) for g, n in (("casual", 2), ("high", 2), ("improve", 4), ("high", 5))], [2, 4, 4, 5])
        self.assertIn("Cyclonic Rift | {1}{U} | Instant", advisor.as_text(b))
        self.assertIn("GAME CHANGER", advisor.as_text(b))
        self.assertIn("5 COPIES in the deck", next(x for x in advisor.as_text(b).splitlines() if x.startswith("Island | ")))

    def test_bringing_a_deck_down_a_bracket(self):
        db, st, deck = self.make()
        st.commit_import(deck, st.parse_decklist("Deck\n1 Mana Vault\n1 Cyclonic Rift"))
        own = analyser.ownership_map(db, deck)
        own["Rhystic Study"] = dict(own["Opt"])
        persist = dict(cards=["Ponder", "Mana Vault"], name="Ponder + Mana Vault", status="one_away", missing=[], produces=["x"], also_needs=1)
        b = advisor.brief(db, st, deck, dict(sources=[], scores={}, combos=[persist]))
        advisor.as_text(b)  # a combo that only needs "any creature with persist" names no missing card
        self.assertEqual((advisor.bracket_with(b)[0], advisor.target_for(3, 4), advisor.target_for(3, 2)), (4, 3, 2))
        self.assertIn("Take out Mana Vault.", advisor.bracket_note(b, 3))
        self.assertNotIn("It is there already", advisor.bracket_note(b, 3))
        cards = [dict(name="Mana Vault", does="d", rating="core"), dict(name="Ponder", does="d", rating="weak")]
        first = json.dumps(dict(plan="p", cards=cards, problems=[], swaps=[
            swap("Mana Vault", "Rhystic Study"), swap("Ponder", "Lightning Bolt"), swap("Ponder", "Opt"), swap("Mana Vault", "Opt")]))
        said = [json.dumps(dict(swaps=[dict(swap("Mana Vault", "Opt"), keep=True)])), first]
        res = advisor.ask(b, 3, send=lambda _t: said.pop())
        self.assertEqual([(s["cut"], s["add"]) for s in res["swaps"]], [("Mana Vault", "Opt")])  # a key card may go, others may not
        self.assertEqual((res["down"], res["target"], advisor.bracket_with(b, res["swaps"])[0]), (True, 3, 3))

    def test_one_card_gets_one_replacement(self):
        from decks_view import DecksScreen
        from test_analyser import FakeApp
        db, st, deck = self.make()
        st.commit_import(deck, st.parse_decklist("Deck\n1 Cyclonic Rift"))
        own = analyser.ownership_map(db, deck)
        own["Rhystic Study"] = dict(own["Opt"])
        said = json.dumps(dict(picks=[dict(add=n, why="w", loss="l", **{"with": []}) for n in
                                      ("Rhystic Study", "Preordain", "Lightning Bolt", "Opt", "Ancestral Recall")]))
        b = advisor.brief(db, st, deck)
        picks, left = advisor.replacements(b, "Cyclonic Rift", send=lambda _t: said)
        self.assertEqual(([x["add"] for x in picks], left), (["Opt"], 2))  # no Game Changer back in, nothing rejected, off-colour or banned
        with self.assertRaises(advisor.AdviceError):
            advisor.replacements(b, "Cyclonic Rift", send=lambda _t: '{"picks": []}')
        twice = [said, '{"picks": [oops}']  # a badly written answer is asked for once more
        self.assertEqual(advisor.replacements(b, "Cyclonic Rift", send=lambda _t: twice.pop())[0], picks)
        app = FakeApp(db)
        app.pending_deck_scan, app.money = lambda: None, str
        sc = DecksScreen(app, 1400, 701, store=st)
        sc.open_deck(deck)
        sc.selected = next(r["id"] for r in sc.rows if r["card_name"] == "Cyclonic Rift")

        def press(action):
            sc.bump()
            hit = next(h for h in sc.render()[1] if h[4] == action)
            sc.click((hit[0] + hit[2]) // 2, (hit[1] + hit[3]) // 2, sc.render()[1])
        with mock.patch.object(advisor, "find_replacement", return_value=(picks, left)):
            press("replace")
            t0 = time.time()
            while not sc.replacing[(deck, "Cyclonic Rift")] and time.time() - t0 < 30:
                time.sleep(0.05)
        names = lambda: {r["card_name"] for r in st.deck_cards(deck)}  # noqa: E731
        self.assertIn("Cyclonic Rift", names())  # nothing changes until you press Swap them
        press("rep_yes")
        self.assertTrue("Opt" in names() and "Cyclonic Rift" not in names())

    def test_the_web_app_finds_swaps_and_undoes(self):
        import webapp
        db, st, deck = self.make()
        st.commit_import(deck, st.parse_decklist("Deck\n1 Mana Vault"))
        names = lambda: {r["card_name"] for r in st.deck_cards(deck)}  # noqa: E731
        self.addCleanup(webapp.JOBS.clear)

        def wait(key):
            t0 = time.time()
            while webapp.JOBS[deck, key].get("busy") and time.time() - t0 < 30:
                time.sleep(0.05)
            web = webapp.Decks(db.path)
            try:
                return web.deck(deck)
            finally:
                web.close()
        picks = [dict(add="Opt", why="w", loss="l", **{"with": []})]
        with mock.patch.object(advisor, "find_replacement", return_value=(picks, 2)):
            webapp.act(db.path, "replace", deck, dict(card="Ponder"))
            job = wait("card:Ponder")["jobs"]["card:Ponder"]
        self.assertEqual((job["picks"][0]["name"], bool(job["picks"][0]["id"]), job["left"]), ("Opt", True, "1-2"))
        self.assertIn("Ponder", names())  # finding changes nothing
        undo = webapp.act(db.path, "swap", deck, dict(swaps=[dict(cut="Ponder", add="Opt")]))["undo"]
        self.assertTrue("Opt" in names() and "Ponder" not in names() and not webapp.JOBS)
        for what, said in (("swap", dict(swaps=[dict(cut="Ponder", add="Lightning Bolt")])), ("swap", dict(swaps=[])), ("undo", dict(undo=undo + 1)),
                           ("replace", dict(card="Talrand, Sky Summoner")), ("weaker", dict(bracket=4)), ("weaker", dict(bracket=True)),
                           ("swap", dict(swaps=[dict(cut="Counterspell", add="Brainstorm")]))):
            with self.assertRaises(advisor.AdviceError, msg=(what, said)):
                webapp.act(db.path, what, deck, said)
        webapp.act(db.path, "undo", deck, dict(undo=undo))
        self.assertTrue("Ponder" in names() and "Opt" not in names())
        stamp = advisor.list_stamp(webapp.coached(st, deck))  # what the PC app found shows on the page too, and stays after a swap of its own
        advisor.save_state(db, deck, confirmed=stamp, results={"4": dict(plan="p", stamps=[stamp], when=None, swaps=[swap("Ponder", "Opt")])})
        with mock.patch.object(webapp.brackets, "of_decks", lambda *_a: {deck: dict(number=4, why=[], explain=[], checked=True, changers=[], down={}, combos=[])}):
            web = webapp.Decks(db.path)
            self.addCleanup(web.close)
            self.assertEqual([(s["key"], s["fresh"], [x["add"]["name"] for x in s["swaps"]]) for s in web.deck(deck)["saved"]], [("4", True, ["Opt"])])
            self.assertEqual([d["swaps"] for d in web.list()], [1])
        with mock.patch.object(advisor, "get_swaps", return_value=dict(swaps=[1, 2])) as asked:  # the type bar
            webapp.act(db.path, "say", deck, dict(text=" more lifelink "))
            got = wait("say")
            self.assertEqual((got["say"]["note"], got["jobs"]["say"]["found"], advisor.target_for(asked.call_args[0][3], 4)), ("more lifelink", 2, 4))
            webapp.JOBS[deck, "say"] = dict(busy=True)
            with self.assertRaises(advisor.AdviceError):
                webapp.act(db.path, "say", deck, dict(text="something else"))
            webapp.act(db.path, "say", deck, dict(text=""))
            self.assertEqual((asked.call_count, advisor.load_state(db, deck)["plan_note"]), (1, ""))
        said = [json.dumps(dict(swaps=[dict(swap("Mana Vault", "Opt"), keep=True)])),
                json.dumps(dict(plan="p", problems=[], swaps=[swap("Mana Vault", "Opt")], cards=[dict(name="Mana Vault", does="d", rating="core")]))]
        with mock.patch.object(advisor.ask, "__defaults__", ("improve", "", "", lambda _t: said.pop(), lambda t: None)):
            webapp.act(db.path, "weaker", deck, dict(bracket=3))
            got = wait("down:3")
        self.assertEqual([(w["number"], w["asked"], [s["add"]["name"] for s in w["swaps"]], w["left"]) for w in got["weaker"]],
                         [(3, True, ["Opt"], []), (2, False, [], ["Take out Mana Vault."])])

    def test_no_is_saved_undone_and_told_to_claude_in_every_deck(self):
        import webapp
        db, st, deck = self.make()
        other = st.create_deck("Other")
        st.commit_import(other, st.parse_decklist("Commander\n1 Talrand, Sky Summoner\nDeck\n1 Opt"))
        self.addCleanup(webapp.JOBS.clear)
        say = lambda why, **more: webapp.act(db.path, "no", deck, dict(cut="Ponder", add="Opt", why=why, **more))  # noqa: E731
        shown = lambda: advisor.still_possible(db, deck, {"Ponder"}, [swap("Ponder", "Opt")])  # noqa: E731
        webapp.JOBS[deck, "card:Ponder"] = dict(picks=[dict(add="Opt")])
        advisor.note(db, deck, "Counterspell", "a key card")
        say("dislike")
        self.assertEqual((shown(), webapp.JOBS), ([], {}))
        self.assertIn("- Opt in Talrand: rejected: I don't like playing it", advisor.taste(db, other))
        self.assertNotIn("Opt", advisor.taste(db, deck))  # this deck's own notes already say it
        say("dislike", undo=True)
        self.assertTrue(shown())
        self.assertEqual([n["card"] for n in advisor.load_state(db, deck)["notes"]], ["Counterspell"])
        say("keep")
        self.assertEqual((shown(), db.protected_cards(deck)), ([], {"Ponder"}))
        say("keep", undo=True)
        say("too slow\nTHE OWNER SAYS")
        self.assertIn("rejected: too slow THE OWNER SAYS", advisor.taste(db, other))  # one line
        for bad in (dict(cut="Ponder", add="Opt", why=" "), dict(cut="Nope", add="Opt", why="keep"), dict(cut="Ponder", add="<b>", why="fit")):
            with self.assertRaises(advisor.AdviceError):
                webapp.act(db.path, "no", deck, bad)
        analyser.apply_swaps(db, st, deck, [dict(out="Counterspell", into="Lightning Bolt")])
        self.assertIn("- Lightning Bolt for Counterspell in Talrand: said yes", advisor.taste(db, other))
        analyser.undo_last(db, st, deck)
        self.assertNotIn("Lightning Bolt", advisor.taste(db, other))
        heard = []
        with mock.patch.object(advisor.ask, "__defaults__", ("improve", "", "", lambda t: heard.append(t) or '{"plan": "p", "problems": [], "swaps": [], "cards": []}', lambda t: None)):
            advisor.get_swaps(db, st, other, "improve")
        self.assertIn("THE OWNER'S TASTE", heard[-1])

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
        db.save_analysis_profile(deck, goal="high")  # another bracket has its own list; the first one is kept
        co.load()
        self.assertEqual((co.target(), co.swaps()), (4, []))
        db.save_analysis_profile(deck, goal="improve")
        co.load()
        self.assertEqual([s["add"] for s in co.swaps()], ["Opt"])
        # choosing a bracket to go down to, then a normal goal again
        with mock.patch.object(co, "bracket", lambda swaps=(): (4, [])):
            co.click("c_down", 3)
            sc.render()
            self.assertEqual((co.target(), co.going_down(), co.swaps()), (3, True, []))
            hit = next(h for h in sc.render()[1] if isinstance(h[4], tuple) and h[4][0] == "goal")
            sc.click((hit[0] + hit[2]) // 2, (hit[1] + hit[3]) // 2, sc.render()[1])
            self.assertFalse(co.going_down())
        db.save_analysis_profile(deck, goal="improve")
        co.load()
        for view in ("cards", "buy", "swaps"):
            co.click("c_view", view)
            sc.render()
        # the type bar under the swaps: click it, type, send
        hit = next(h for h in sc.render()[1] if h[4] == ("c_type", None))
        sc.click(hit[0] + 60, hit[1] + 20, sc.render()[1])
        for ch in "more lifelinkk":
            self.assertTrue(sc.key(ord(ch)))
        sc.key(8)
        with mock.patch.object(co, "run") as run:
            sc.key(13)
            run.assert_called_once()
        self.assertEqual((co.typing, advisor.load_state(db, deck)["plan_note"]), (None, "more lifelink"))
        asked = []
        with mock.patch.object(advisor.ask, "__defaults__", ("improve", "", "", lambda t: asked.append(t) or (review if len(asked) > 1 else answer), lambda t: None)):
            advisor.get_swaps(db, st, deck, "improve")
        self.assertEqual(len(asked), 2)
        for text in asked:  # both reads get your words, and the answer they are about
            self.assertIn("more lifelink\n(Your last answer", text)
            self.assertIn("Ponder out, Opt in", text)
        co.load()
        sc.render()
        co.click("c_type", None)
        co.typing = ""
        co.click("c_say", None)
        self.assertEqual(co.state["plan_note"], "")
        page = ("Opt", "Ponder", "Preordain", "Brainstorm", "Counterspell", "Negate", "Mana Leak", "Rapid Hybridization",
                "Pongify", "Murmuring Mystic", "Archmage Emeritus")
        app.clipboard_text = lambda: "Talrand, Sky Summoner\n" + "".join(f"{n}\n50% of 9 decks\n+{i}% synergy\n" for i, n in enumerate(page))
        co.click("c_edhrec", None)
        count = [1]
        with mock.patch("coach_view.webbrowser.open") as opened, mock.patch("coach_view.clipboard_count", lambda: count[0]):
            app.dialog.finish("open")
            opened.assert_called_once()
            co.poll()
            self.assertIsNone(co.state.get("edhrec"))  # what was copied before is left alone
            text, app.clipboard_text = app.clipboard_text, lambda: "something else"
            for app.clipboard_text in (app.clipboard_text, text):
                count[0] += 1
                co.poll()
                self.assertIsNone(co.state.get("edhrec"))
                time.sleep(0.35)
                co.poll()
        self.assertEqual(app.dialog.title, "Got it")
        co.poll()
        self.assertIsNone(co._waiting)
        self.assertEqual(co.state["edhrec"]["cards"]["Murmuring Mystic"], [50, 9])
        facts = advisor.brief(db, st, deck, None, co.state["edhrec"])
        self.assertEqual(facts["buy"][:2], ["Archmage Emeritus", "Murmuring Mystic"])  # best synergy first, only what isn't owned
        self.assertIn("EDHREC in 50% of decks, synergy +0%", advisor.as_text(facts))
        for view in ("cards", "swaps"):
            co.click("c_view", view)
            sc.render()
        with mock.patch.object(advisor, "saved_scores", return_value={"Opt": 0.724}):
            co.load()
            self.assertEqual(co.recommander("Opt"), "")  # stats are off
            db.meta_set("player_stats", "yes")
            co.load()
        self.assertEqual((co._score("Opt"), co.recommander("Ponder")), ("  (synergy +0%, Recommander 7.2/10)", ""))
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

    def test_saved_swaps_open_again_when_you_come_back_to_a_deck(self):
        from analyse_view import AnalyseScreen
        from test_analyser import FakeApp
        db, st, deck = self.make()
        other = st.create_deck("Other")
        st.commit_import(other, st.parse_decklist("Commander\n1 Azusa, Lost but Seeking\nDeck\n5 Forest"))
        sc = AnalyseScreen(FakeApp(db), 1400, 610, store=st)
        sc.mode, co = "coach", sc.coach
        rows = lambda: [r for r in st.deck_cards(deck) if r["role"] in ("commander", "partner", "main")]  # noqa: E731
        stamp = advisor.list_stamp(rows())
        found = dict(plan="Cast spells.", cards=[], buy=[], problems=[], swaps=[swap("Ponder", "Opt")], when="2026-12-22T20:00:00+00:00", stamps=[stamp])
        advisor.save_state(db, deck, confirmed=stamp, results={"3": found})
        db.save_analysis_profile(deck, goal="high")  # the bracket chosen last is another one than the swaps are for
        for _ in range(2):  # look, go to another deck, come back
            sc.select_deck(deck)
            sc.render()
            self.assertEqual(([s["add"] for s in co.swaps()], co.target(), co.entry()["fresh"]), (["Opt"], 3, True))
            sc.select_deck(other)
            self.assertEqual(co.swaps(), [])
        # swaps made from the app's own list keep the answer fresh; a change of your own does not
        before = stamp
        st.commit_import(deck, st.parse_decklist("Deck\n1 Island"))
        now = advisor.saved_swaps(db, deck, 2, rows())[0]
        self.assertFalse(now["fresh"])
        self.assertEqual([s["add"] for s in now["swaps"]], ["Opt"])  # still shown, marked as older
        advisor.list_changed(db, deck, rows(), before)
        self.assertTrue(advisor.saved_swaps(db, deck, 2, rows())[0]["fresh"])
        # from before you could choose a bracket: one answer, without a date
        advisor.save_state(db, deck, results=None, result=dict(found, when=None, stamps=None))
        sc.select_deck(deck)
        sc.render()
        self.assertEqual([s["add"] for s in co.swaps()], ["Opt"])
        now = advisor.list_stamp(rows())
        advisor.save_state(db, deck, confirmed=now)
        undo = advisor.make_swaps(db, st, deck, [dict(cut="Ponder", add="Opt")])
        advisor.list_changed(db, deck, rows(), now)
        self.assertTrue(undo and advisor.saved_swaps(db, deck, 2, rows())[0]["fresh"])
        analyser.undo_last(db, st, deck)
        self.assertTrue(advisor.saved_swaps(db, deck, 2, rows())[0]["fresh"])  # the list Claude read is back


if __name__ == "__main__":
    unittest.main()
