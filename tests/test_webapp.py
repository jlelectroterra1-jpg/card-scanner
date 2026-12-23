"""The web app's own sums: bracket, curve, tokens, and who may look.

    python -m unittest tests.test_webapp
"""
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import webapp  # noqa: E402


def card(name, text="", changer=False):
    return dict(name=name, text=text, changer=changer, oracle_id=name)


class WebAppTests(unittest.TestCase):
    def test_bracket_follows_the_december_2026_rules(self):
        plain, gc = [card("Opt")], [card(f"GC{i}", changer=True) for i in range(7)]
        ab, mild = [dict(cards=["A", "B"], strong=True)], [dict(cards=["A", "B"], strong=False)]
        turn = [card(f"T{i}", "Take an extra turn after this one.") for i in range(2)]
        for cards, combos, want in ((plain, [], 2), (gc[:1], [], 3), (gc[:3], [], 3), (gc[:4], [], 4), (gc[:6], [], 4), (gc, [], 5),
                                    ([card("Mox Opal", changer=True)], [], 4), (plain, ab, 2), ([card("A"), card("B")], ab, 3), ([card("A"), card("B")], mild, 2), (turn[:1], [], 2), (turn, [], 4),
                                    ([card("Armageddon")], [], 5), ([card("Sol Ring")], [], 2)):
            self.assertEqual(webapp.brackets.bracket(cards, combos)[0], want, cards)
        both = [card("A"), card("B")]
        self.assertEqual([webapp.brackets.bracket(both, mild, had)[0] for had in (["A"], ["A", "B"])], [4, 2])  # added on purpose, or already there

    def test_the_explanation_gives_a_way_down_that_works(self):
        b, gc = webapp.brackets, [card(f"GC{i}", changer=True) for i in range(14)]
        fast = [card(n, changer=True) for n in sorted(b.FAST_MANA)[:4]]
        for cards, want in ((fast[:1] + gc[:1], "Take out Ancient Tomb."), (gc[:4], "Take out any 1 of these: GC0, GC1, GC2 or GC3."),
                            (gc[:2], "Take out GC0 and GC1.")):
            title, steps = b.explain(cards, [])[-1]
            self.assertEqual(steps, [want])
        self.assertEqual(b.explain(fast + gc[:10], [])[-1][1], [f"Take out any 1 of these: {b._names([c['name'] for c in fast], 'or')}.",
                                                              "Take out 7 more Game Changers, whichever you like."])
        for before, after in ((fast + gc[:10], fast[1:] + gc[:3]), (fast[:3] + gc[:3], gc[:3])):  # following the steps drops one bracket
            self.assertEqual(b.bracket(after, [])[0], b.bracket(before, [])[0] - 1)

    def test_deck_brackets_combos_and_the_changer_list(self):
        import sqlite3
        b = webapp.brackets
        c = sqlite3.connect(":memory:")
        c.row_factory = sqlite3.Row
        self.addCleanup(c.close)
        c.executescript("""ATTACH ':memory:' AS scry;
            CREATE TABLE decks(id, name); CREATE TABLE deck_cards(deck_id, card_name, role);
            CREATE TABLE collection_items(card_name, scryfall_id); CREATE TABLE collection_item_availability(card_name, quantity, available);
            CREATE TABLE scry.oracle_cards(name, oracle_text, game_changer);
            CREATE TABLE scry.cards(id, name, image_small, image_normal, lang, promo, released_at, set_code, collector_number,
                                    rarity, type_line, finishes, usd);
            INSERT INTO decks VALUES (1, 'One'), (2, 'Two');
            INSERT INTO deck_cards VALUES (1, 'Boss', 'commander'), (1, 'A', 'main'), (1, 'Rift', 'sideboard'), (2, 'Rift', 'main');
            INSERT INTO scry.oracle_cards VALUES ('Boss', '', 0), ('A', '', 0), ('Rift', '', 1);
            INSERT INTO scry.cards VALUES
                ('lair', 'Rift', 's', 'n', 'en', 0, '2026', 'sld', '1', 'rare', '', 'nonfoil', '1'),
                ('showcase', 'Rift', 's', 'n', 'en', 0, '2025', 'new', '310', 'rare', '', 'nonfoil', '1'),
                ('base', 'Rift', 's', 'n', 'en', 0, '2025', 'new', '40', 'rare', '', 'nonfoil', '1'),
                ('old', 'Rift', 's', 'n', 'en', 0, '2012', 'old', '9', 'rare', '', 'nonfoil', '1');
            INSERT INTO collection_items VALUES ('Rift', 'lair'); INSERT INTO collection_item_availability VALUES ('Rift', 2, 1);""")
        c.executemany("INSERT INTO scry.cards(name, set_code, rarity, promo, type_line) VALUES (?, ?, 'common', 0, '')",
                      [(f"c{i}", s) for i in range(12) for s in ("new", "old", "sld")])
        with tempfile.TemporaryDirectory() as d, mock.patch.object(b, "COMBOS_PATH", os.path.join(d, "c.json")), \
                mock.patch("providers.CommanderSpellbookProvider.combos", return_value=[
                    dict(cards=["Boss", "A"], status="in_deck", also_needs=0, strong=True)]) as ask, mock.patch.object(b.time, "sleep"):
            got = b.of_decks(c)
            self.assertEqual([(got[d]["number"], got[d]["checked"], got[d]["changers"]) for d in (1, 2)], [(2, False, []), (0, False, ["Rift"])])
            for _ in range(2):
                self.assertTrue(b.look_up(b.of_decks(c)))
            ask.assert_called_once()  # remembered, and a deck without a commander is never asked about
            self.assertEqual([(x["number"], x["checked"]) for x in b.of_decks(c, 1).values()], [(3, True)])
            self.assertEqual(b.of_decks(c, 1)[1]["combos"][0]["cards"], ["Boss", "A"])
            c.execute("UPDATE deck_cards SET card_name = 'Rift' WHERE card_name = 'A'")
            self.assertEqual([(x["number"], x["checked"]) for x in b.of_decks(c, 1).values()], [(3, False)])  # edited: looked up again
        self.assertEqual([(x["id"], x["owned"], x["free"], x["decks"]) for x in b.changer_list(c)], [("base", 2, 1, ["One", "Two"])])

    def test_curve_types_and_colours(self):
        got = webapp.stats([dict(qty=2, type_line="Basic Land — Forest", cmc=0, cost=""),
                            dict(qty=1, type_line="Artifact Creature — Golem", cmc=9, cost="{9}"),
                            dict(qty=3, type_line="Instant", cmc=2, cost="{G/U}{G}")])
        self.assertEqual(got["curve"], [0, 0, 3, 0, 0, 0, 0, 1])
        self.assertEqual((got["average"], dict(got["types"])), (3.75, {"Land": 2, "Creature": 1, "Instant": 3}))
        self.assertEqual(got["pips"], [("U", 3), ("G", 6)])

    def test_tokens_are_looked_up_once(self):
        maker = dict(oracle_id="A", all_parts=[dict(id="t1", component="token"), dict(id="A", component="combo_piece")])
        token = dict(id="t1", oracle_id="beast", name="Beast", power="4", toughness="4", image_uris=dict(normal="x"))
        with tempfile.TemporaryDirectory() as d, mock.patch.object(webapp, "TOKENS_PATH", os.path.join(d, "t.json")), \
                mock.patch.object(webapp, "scryfall", side_effect=[[maker], [token]]) as ask:
            for _ in range(2):
                got = webapp.deck_tokens([card("A"), card("A")])
                self.assertEqual([(t["name"], t["pt"], t["made_by"]) for t in got], [("Beast", "4/4", ["A"])])
            self.assertEqual(ask.call_count, 2)

    def test_buttons_only_work_from_our_own_page(self):
        import http.client
        import json
        import threading
        server = webapp.Server(("127.0.0.1", 0), webapp.Handler)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        here, home = f"127.0.0.1:{server.server_port}", "application/json"
        with mock.patch.object(webapp, "act", return_value=dict(ok=True)) as act:
            for origin, kind, body, want in ((f"http://{here}", home, "{}", 200), ("http://evil.example", home, "{}", 403), (None, home, "{}", 403),
                                             (f"http://{here}", "text/plain", "{}", 403), (f"http://{here}", home, "[1]", 404), (f"http://{here}", home, "{", 400)):
                c = http.client.HTTPConnection(here, timeout=10)
                with mock.patch.object(webapp.traceback, "print_exc"):
                    c.request("POST", "/api/swap/7", body, {"Content-Type": kind, **({"Origin": origin} if origin else {})})
                    got = c.getresponse()
                    got.read()
                self.assertEqual(got.status, want, (origin, kind, body))
                c.close()
            act.assert_called_once_with(webapp.Handler.user_db, "swap", 7, {})

    @unittest.skipUnless(os.path.exists(webapp.CARDS_DB_PATH), "no cards.db")
    def test_scanned_cards_are_added_once(self):
        import userdb
        with tempfile.TemporaryDirectory() as d, mock.patch.object(userdb, "BACKUP_DIR", d):
            path = os.path.join(d, "u.db")
            db = webapp.UserDB(path)
            db.attach_cards_db()
            a, b = [r[0] for r in db.conn.execute("SELECT id FROM scry.cards WHERE lang = 'en' AND finishes = 'nonfoil,foil' AND usd_foil > 0 LIMIT 2")]
            db.close()
            say = lambda do, *cards: webapp.act(path, "scan", 0, dict(do=do, cards=list(cards)))  # noqa: E731
            nobody = "00000000-0000-0000-0000-000000000000.n.zz"
            first = [f"{a}.n.k1", f"{a}.n.k2", f"{b}.f.k3", nobody]
            self.assertEqual([c["have"] for c in say("look", *first)["cards"]], ["new", "new", "new", ""])
            self.assertEqual(say("add", *first), dict(added=3))
            self.assertEqual(say("add", *first), dict(added=0))  # pressed twice, or sent again from the phone
            again = say("look", *first, f"{a}.n.k4", f"{a}.n.k5", f"{a}.n.k6")["cards"]
            self.assertEqual([(c["key"], c["have"]) for c in again], [("zz", ""), ("k4", "spare"), ("k5", "spare"), ("k6", "deck")])
            db = webapp.UserDB(path)
            self.assertEqual(sorted((i["scryfall_id"], i["finish"], i["quantity"]) for i in db.items()), sorted([(a, "nonfoil", 2), (b, "foil", 1)]))
            db.close()
            for bad in ("x.n.k1", f"{a}.q.k1", f"{a}.n.<b>"):
                with self.assertRaises(ValueError):
                    say("add", bad)

    def test_the_collection_is_searched_and_says_where_a_card_is(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "u.db")
            db = webapp.UserDB(path)
            for name, sid, n in (("Alpha", "a", 3), ("Beta", "b", 1), *((f"Card {i}", f"c{i}", 1) for i in range(webapp.SOME))):
                db.conn.execute("INSERT INTO collection_items(collection_id, scryfall_id, card_name, set_code, collector_number, quantity, market_price) "
                                "VALUES (1, ?, ?, 'tst', '1', ?, 1)", (sid, name, n))
            db.conn.execute("INSERT INTO decks(id, name) VALUES (1, 'One')")
            db.conn.execute("INSERT INTO deck_cards(deck_id, card_name, quantity, collection_item_id) VALUES (1, 'Alpha', 1, 1), (1, 'Beta', 1, 2)")
            db.conn.commit()
            db.close()
            db = webapp.Decks(path)
            self.addCleanup(db.close)
            got = db.collection(dict(search="alp"))
            self.assertEqual([(c["name"], c["qty"], c["free"], c["decks"]) for c in got["cards"]], [("Alpha", 3, 2, ["One"])])
            self.assertEqual([c["name"] for c in db.collection(dict(show="decks", sort="name"))["cards"]], ["Alpha", "Beta"])
            self.assertNotIn("Beta", [c["name"] for c in db.collection(dict(show="spare", sort="name"))["cards"]])
            first, rest = db.collection(dict(sort="name")), db.collection({"sort": "name", "from": str(webapp.SOME)})
            self.assertEqual((first["count"], len(first["cards"]), len(rest["cards"])), (webapp.SOME + 4, webapp.SOME, 2))
            self.assertEqual(db.collection({"colour": "x'", "type": "%", "sort": "; DROP", "from": "-1"})["count"], webapp.SOME + 4)
            db.close()

    def test_a_deck_is_built_from_free_cards_and_saved_once(self):
        import userdb
        with tempfile.TemporaryDirectory() as d, mock.patch.object(userdb, "BACKUP_DIR", d):
            path = os.path.join(d, "u.db")
            db = webapp.UserDB(path)
            db.attach_cards_db()
            boss = "Adeline, Resplendent Cathar"
            names = [boss] + [r[0] for r in db.conn.execute("""SELECT name FROM scry.oracle_cards WHERE color_identity IN ('', 'W') AND legal_commander = 'legal'
                AND name != ? AND type_line NOT LIKE 'Basic%' ORDER BY edhrec_rank IS NULL, edhrec_rank LIMIT 250""", (boss,))]
            for n in names:
                r = db.conn.execute("SELECT id, set_code, collector_number FROM scry.cards WHERE name = ? AND lang = 'en' LIMIT 1", (n,)).fetchone()
                if r:
                    db.add_card(r[0], n, r[1], r[2])
            db.close()
            say = lambda do, **more: webapp.act(path, "build", 0, dict(dict(do=do, commander=boss, style="balanced", seed=0, weaker=False), **more))  # noqa: E731
            got = say("look")
            self.assertEqual((got["total"], got["complete"], got["free"], got["colours"]), (100, True, 1, "W"))
            with self.assertRaises(webapp.advisor.AdviceError):
                say("save", name="Mine", stamp="another deck")
            db = webapp.UserDB(path)
            self.assertEqual(db.decks(), [])  # looking saves nothing
            db.close()
            deck = say("save", name="Mine", stamp=got["stamp"])["deck"]
            with self.assertRaises(webapp.advisor.AdviceError):
                say("save", name="Mine", stamp=got["stamp"])  # pressed twice: those cards are in the deck now
            db = webapp.UserDB(path)
            self.assertEqual([(x["deck_id"], x["name"], x["card_count"]) for x in db.decks()], [(deck, "Mine", 100)])
            db.close()
            for bad in (dict(commander="Nobody"), dict(style="x"), dict(seed=-1)):
                with self.assertRaises((webapp.advisor.AdviceError, ValueError)):
                    say("look", **bad)

    def test_a_deck_is_deleted_with_or_without_its_cards(self):
        import userdb
        with tempfile.TemporaryDirectory() as d, mock.patch.object(userdb, "BACKUP_DIR", os.path.join(d, "b")), mock.patch.dict(webapp.JOBS, clear=True):
            path = os.path.join(d, "u.db")
            db = webapp.UserDB(path)
            db.attach_cards_db()
            sid = db.conn.execute("SELECT id FROM scry.cards WHERE name = 'Sol Ring' AND lang = 'en' LIMIT 1").fetchone()[0]
            lot = db.add_card(sid, "Sol Ring", "tst", "1", quantity=3)
            for n, name in ((1, "One"), (2, "Two")):
                db.conn.execute("INSERT INTO decks(id, name) VALUES (?, ?)", (n, name))
                db.conn.execute("INSERT INTO deck_cards(deck_id, card_name, scryfall_id, quantity, collection_item_id) VALUES (?, 'Sol Ring', ?, 1, ?)", (n, sid, lot))
            db.conn.commit()
            db.close()

            def left():
                db = webapp.UserDB(path)
                try:
                    return [x["name"] for x in db.decks()], db.copies_owned("Sol Ring")
                finally:
                    db.close()
            say = lambda n, do, name: webapp.act(path, "delete", n, dict(do=do, name=name))  # noqa: E731
            with self.assertRaises(webapp.advisor.AdviceError):
                say(1, "cards", "Two")  # an old page: the number belongs to another deck now
            webapp.JOBS[1, "say"] = dict(busy=True)
            with self.assertRaises(webapp.advisor.AdviceError):
                say(1, "apart", "One")
            webapp.JOBS[1, "say"] = dict(done=True)
            self.assertIsNone(say(1, "x", "One"))
            self.assertEqual(left(), (["One", "Two"], 3))
            say(1, "apart", "One")
            self.assertEqual((left(), webapp.JOBS), ((["Two"], 3), {}))
            self.assertEqual(say(2, "cards", "Two"), dict(moved=1))
            self.assertEqual(left(), ([], 2))
            self.assertEqual(len(os.listdir(userdb.BACKUP_DIR)), 2)

    def test_only_the_home_network_may_look(self):
        for client, host, ok in (("127.0.0.1", "localhost:8770", True), ("192.168.1.20", "192.168.1.10:8770", True),
                                 ("8.8.8.8", "192.168.1.10:8770", False), ("192.168.1.20", "evil.example:8770", False),
                                 ("127.0.0.1", None, False)):
            self.assertEqual(webapp.allowed(client, host), ok, (client, host))


if __name__ == "__main__":
    unittest.main()
