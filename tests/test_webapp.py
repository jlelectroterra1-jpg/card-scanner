"""The web app's own sums: bracket, curve, tokens, and who may look.

    python -m unittest tests.test_webapp
"""
import io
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
        maker = dict(oracle_id="A", all_parts=[dict(id="t1", component="token"), dict(id="A", component="combo_piece", type_line="Creature"),
                                                dict(id="e1", component="combo_piece", type_line="Emblem — Elspeth")])
        emblem = dict(id="e1", name="Elspeth Emblem", type_line="Emblem — Elspeth", image_uris=dict(normal="y"))
        token = dict(id="t1", oracle_id="beast", name="Beast", power="4", toughness="4", image_uris=dict(normal="x"))
        with tempfile.TemporaryDirectory() as d, mock.patch.object(webapp, "TOKENS_PATH", os.path.join(d, "t.json")), \
                mock.patch.object(webapp, "scryfall", side_effect=[[maker], [token, emblem]]) as ask:
            with open(webapp.TOKENS_PATH, "w", encoding="utf-8") as f:
                f.write('{"A": []}')  # from before emblems were kept
            for _ in range(2):
                got = webapp.deck_tokens([card("A"), card("A")])
                self.assertEqual([(t["name"], t["pt"], t["made_by"]) for t in got], [("Beast", "4/4", ["A"]), ("Elspeth Emblem", "", ["A"])])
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
            self.assertEqual((len(got["binders"]), got["cards"][0]["binder"]), (1, ""))
            db.close()
            db = webapp.UserDB(path)
            red = db.create_collection("Red box")
            db.create_collection("Empty")
            db.move_items([2], red)
            db.close()
            db = webapp.Decks(path)
            got = db.collection(dict(binder=str(red)))
            self.assertEqual([(c["name"], c["binder"]) for c in got["cards"]], [("Beta", "Red box")])
            self.assertEqual([b["count"] for b in got["binders"]], [webapp.SOME + 3, 1, 0])
            file = db.download(dict(binder=str(red)))  # what you see is what is in the file, and it can be read back
            back = webapp.CollectionStore(db.db).parse_manabox(io.StringIO(file["csv"], newline=""))
            self.assertEqual((file["count"], [(r["row"]["name"], r["row"]["binder name"], r["quantity"]) for r in back]), (1, [("Beta", "Red box", 1)]))
            self.assertEqual(db.download({})["count"], webapp.SOME + 4)  # not only the first page
            self.assertEqual(db.collection(dict(binder="99"))["count"], webapp.SOME + 4)  # a binder that is gone: all cards
            db.close()

    def test_binders_never_lose_a_card_or_a_deck_link(self):
        with tempfile.TemporaryDirectory() as d, mock.patch("userdb.BACKUP_DIR", os.path.join(d, "backups")):
            path = os.path.join(d, "u.db")
            db = webapp.UserDB(path)
            db.attach_cards_db()
            ids = [r[0] for r in db.conn.execute("SELECT id FROM scry.cards WHERE set_code = 'dsk' ORDER BY id LIMIT 3")]
            lots = [db.add_card(i, f"Card {n}", "dsk", str(n), quantity=2) for n, i in enumerate(ids)]
            deck = db.create_deck("One")
            db.add_deck_card(deck, "Card 0", scryfall_id=ids[0], collection_item_id=lots[0])
            main = db.default_collection_id()
            state = lambda: ([tuple(r) for r in db.conn.execute("SELECT card_name, collection_id, quantity FROM collection_items ORDER BY card_name, id")],  # noqa: E731
                             [r["collection_item_id"] for r in db.deck_cards(deck)])
            before = state()
            say = lambda **s: webapp.act(path, "binders", 0, s)  # noqa: E731
            red = say(do="new", name=" Red  box ")["id"]
            with self.assertRaises(webapp.UserDBError):
                say(do="new", name="red box")
            for bad in (dict(to=red, items=[]), dict(to=red, items=[lots[0], "2"]), dict(to=red, items=[lots[0], 999]), dict(to=99, items=[lots[0]])):
                with self.assertRaises((ValueError, webapp.UserDBError)):
                    say(do="move", **bad)
            self.assertEqual(state(), before)  # all or nothing
            r = say(do="move", to=red, items=[*lots[:2], lots[0]])
            self.assertEqual((r, state()[0][0][1]), (dict(moved=4, undo=[dict(to=main, items=lots[:2])]), red))
            say(do="move", **r["undo"][0])
            self.assertEqual(state(), before)
            say(do="move", to=red, items=lots[:1])
            self.assertEqual(say(do="move", to=red, items=lots[:1])["moved"], 0)
            db.add_card(ids[0], "Card 0", "dsk", "0", quantity=1)  # the same card in both places
            say(do="rename", id=red, name="Reds")
            with self.assertRaises(webapp.UserDBError):
                say(do="delete", id=main)
            say(do="delete", id=red)
            after = state()
            self.assertEqual(after[0], [("Card 0", main, 3), ("Card 1", main, 2), ("Card 2", main, 2)])
            self.assertEqual(db.item(after[1][0])["card_name"], "Card 0")  # the deck still has it
            db.close()

    def test_the_wishlist_is_kept_checked_and_seen_by_sync(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "u.db")
            db = webapp.UserDB(path)
            db.attach_cards_db()
            a = db.conn.execute("SELECT id, name, usd FROM scry.cards WHERE set_code = 'dsk' AND usd > 1 AND finishes LIKE '%nonfoil%' LIMIT 1").fetchone()
            tables, before = webapp.sync._tables(db.conn), webapp.sync.read(db)[1]
            db.close()
            say = lambda **s: webapp.act(path, "wish", 0, dict(s, id=s.get("id", a[0])))  # noqa: E731
            say(do="add", qty=1)
            say(do="add", qty=2)
            for bad in (dict(do="add", qty=0), dict(do="add", qty="1"), dict(do="add", qty=1, id="nope"), dict(do="set", was=1, qty=5)):
                with self.assertRaises((ValueError, webapp.UserDBError)):
                    say(**bad)
            view = webapp.Decks(path)
            r = view.wishes()
            self.assertEqual(([(c["name"], c["qty"], c["have"]) for c in r["cards"]], r["total"]), ([(a[1], 3, False)], view.money(3 * float(a[2]))))
            after = webapp.sync.dump(view.db.conn)
            view.close()
            self.assertEqual((webapp.sync.only_in(tables, after, before), webapp.sync.only_in(tables, before, after)), (["3 on the wishlist"], []))
            say(do="set", was=3, qty=0)
            view = webapp.Decks(path)
            self.assertEqual(view.wishes()["cards"], [])
            view.close()

    def test_a_trade_adds_up_both_sides(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "u.db")
            db = webapp.UserDB(path)
            db.attach_cards_db()
            a, b = db.conn.execute("""SELECT id, name, usd, set_code FROM scry.cards WHERE set_code = 'dsk' AND usd > 1 AND finishes LIKE '%nonfoil%'
                                      GROUP BY name ORDER BY usd DESC LIMIT 2""").fetchall()
            nothing = db.conn.execute("SELECT id FROM scry.cards WHERE usd IS NULL AND id IS NOT NULL LIMIT 1").fetchone()[0]
            db.add_card(a[0], a[1], a[3], "1")
            db.close()
            view = webapp.Decks(path)
            self.addCleanup(view.close)
            r = view.trade(dict(give=f"{a[0]}.n.2,x.n.1,{a[0]}.n.0", get=f"{b[0]}.n.1,{nothing}.n.1"))
            gap = 2 * float(a[2]) - float(b[2])
            self.assertEqual((r["more"], r["gap"], r["fair"]), ("give", view.money(gap), False))
            self.assertEqual([(c["name"], c["qty"], c["note"]) for c in r["give"]], [(a[1], 2, "You have 1")])  # nonsense is left out
            self.assertEqual([bool(c["price"]) for c in r["get"]], [True, False])
            self.assertTrue(view.trade(dict(give=f"{a[0]}.n.1", get=f"{a[0]}.n.1"))["fair"])
            self.assertEqual(view.trade({})["share"], 0.5)
            self.assertEqual([v["have"] for v in view.versions(dict(name=a[1])) if v["id"] == a[0]], [["nonfoil"]])
            view.close()

    def test_a_set_counts_a_card_once_and_shows_what_is_missing(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "u.db")
            db = webapp.UserDB(path)
            db.attach_cards_db()
            twice = db.conn.execute("""SELECT a.id, b.id, a.name, a.set_code FROM scry.cards a JOIN scry.cards b ON b.set_code = a.set_code AND b.name = a.name AND b.id > a.id
                                       WHERE a.set_code = 'dsk' AND a.type_line NOT LIKE 'Basic%' LIMIT 1""").fetchone()
            for sid in twice[:2]:
                db.add_card(sid, twice[2], "dsk", "1")
            db.close()
            view = webapp.Decks(path)
            self.addCleanup(view.close)
            row, cards = next(s for s in view.sets() if s["code"] == "dsk"), view.set(dict(code="DSK"))["cards"]
            self.assertEqual((row["have"], row["total"]), (1, len(cards)))
            self.assertEqual([(c["name"], c["qty"]) for c in cards if c["qty"]], [(twice[2], 2)])
            self.assertEqual(view.set(dict(code="'x"))["cards"], [])
            view.close()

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
            # what Claude chose: only cards you have free, then the builder fills up
            have = [n for n in names[1:] if n in {c["name"] for g in got["groups"] for c in g["cards"]}]
            picks = dict(cards=[[n, "Claude's reason"] for n in have[:20]] + [["Black Lotus", "x"]], lands=["Not A Land"], land_count=38)
            mine = {c["name"]: c for g in say("look", picks=picks)["groups"] for c in g["cards"]}
            self.assertNotIn("Black Lotus", mine)
            self.assertIn("Claude's reason", {c["why"] for c in mine.values()})
            with self.assertRaises(ValueError):
                say("look", picks=dict(picks, land_count=5))
            with mock.patch.object(webapp.advisor, "build_deck", lambda *a: dict(plan="p", **picks)):
                job = say("ask")["job"]
                for _ in range(100):
                    if not webapp.JOBS[0, job].get("busy"):
                        break
                    webapp.time.sleep(0.02)
            self.assertEqual(say("look")["job"]["plan"], "p")
            deck = say("save", name="Mine", stamp=got["stamp"])["deck"]
            self.assertNotIn((0, job), webapp.JOBS)  # those cards are used now
            with self.assertRaises(webapp.advisor.AdviceError):
                say("save", name="Mine", stamp=got["stamp"])  # pressed twice: those cards are in the deck now
            db = webapp.UserDB(path)
            self.assertEqual([(x["deck_id"], x["name"], x["card_count"]) for x in db.decks()], [(deck, "Mine", 100)])
            db.close()
            for bad in (dict(commander="Nobody"), dict(style="x"), dict(seed=-1)):
                with self.assertRaises((webapp.advisor.AdviceError, ValueError)):
                    say("look", **bad)

    def test_a_scanned_deck_is_compared_and_only_the_ticks_change_it(self):
        from decks import DeckStore
        from userdb import UserDB
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "u.db")
            db = UserDB(path)
            store = DeckStore(db)
            made = webapp.edits.new_deck(db, store, dict(name="Elves", list="Commander\n1 Marwyn, the Nurturer\nDeck\n1 Sol Ring\n1 Llanowar Elves", own=True))["deck"]
            other = webapp.edits.new_deck(db, store, dict(name="Other", list="1 Opt", own=True))["deck"]
            pic = lambda n: store.default_printing(n)["id"]  # noqa: E731
            scans = [f"{pic(n)}.n.{i}" for i, n in enumerate(("Marwyn, the Nurturer", "Sol Ring", "Opt", "Lightning Bolt", "Opt"))]  # the camera saw Opt twice
            db.close()
            act = lambda what, **said: webapp.act(path, what, made, said)  # noqa: E731

            def names():
                db = UserDB(path)
                try:
                    return [sorted(r["card_name"] for r in DeckStore(db).deck_cards(n)) for n in (made, other)]
                finally:
                    db.close()
            before, look = names(), act("check", do="look", cards=scans)
            self.assertEqual((look["matched"], {c["name"]: (c["have"], c["now"], c["decks"]) for c in look["changes"]}),
                             (2, {"Opt": (0, 1, [(other, "Other")]),
                                  "Lightning Bolt": (0, 1, []), "Llanowar Elves": (1, 0, [])}))
            self.assertEqual(names(), before)
            with self.assertRaises(webapp.advisor.AdviceError):  # an old page
                act("check", do="save", cards=scans, changes=[dict(name="Opt", have=1, now=2)])
            did = act("check", do="save", cards=scans, own=True, changes=[dict(name="Opt", have=0, now=1, from_deck=other), dict(name="Lightning Bolt", have=0, now=1)])
            self.assertEqual(names(), [sorted(before[0] + ["Opt", "Lightning Bolt"]), []])  # Llanowar Elves was not ticked, so it stays
            self.assertEqual(did["added"], 1)
            act("undo", undo=did["undo"])
            self.assertEqual(names()[0], before[0])

            page = "".join(f"{n}\n{40 + i}% of 1,234 decks\n+{i}% synergy\n" for i, n in enumerate(
                ("Sol Ring", "Opt", "Llanowar Elves", "Elvish Mystic", "Fyndhorn Elves", "Cultivate", "Kodama's Reach", "Farseek", "Beast Within", "Craterhoof Behemoth")))
            with self.assertRaises(webapp.advisor.AdviceError):
                act("edhrec", text="hello")
            self.assertIn("Marwyn", act("edhrec", text=page)["ask"])  # another commander's page is not taken without asking
            self.assertEqual(act("edhrec", text="Marwyn, the Nurturer\n" + page), dict(cards=10))
            view = webapp.Decks(path)
            shown = view.deck(made)["edhrec"]
            view.close()
            self.assertTrue(shown["when"] and shown["link"].startswith("https://edhrec.com/"))
            act("edhrec", do="remove")

    def test_new_prices_run_once_and_keep_the_old_ones_when_it_fails(self):
        import time
        with mock.patch.object(webapp.subprocess, "run", side_effect=lambda *a, **k: (time.sleep(0.3), mock.Mock(returncode=1, stderr=""))[1]) as ran, \
                mock.patch("builtins.print"), mock.patch.object(webapp.traceback, "print_exc"):
            for _ in range(2):
                self.assertEqual(webapp.act("no.db", "prices", 0, {}), dict(job="prices"))
            while webapp.JOBS[webapp.PRICES].get("busy"):
                time.sleep(0.02)
        ran.assert_called_once()
        self.assertIn("old ones", webapp.JOBS.pop(webapp.PRICES)["error"])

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

    def test_a_phone_gets_in_only_with_the_number_on_the_pc(self):
        import http.client
        import json
        import threading
        import phones
        with tempfile.TemporaryDirectory() as d, mock.patch.object(webapp, "PHONES_PATH", os.path.join(d, "p.json")), \
                mock.patch.object(webapp.Handler, "user_db", os.path.join(d, "u.db")), mock.patch.object(phones, "away", lambda port: ""):
            webapp.UserDB(webapp.Handler.user_db).close()
            server = webapp.Server(("127.0.0.1", 0), webapp.Handler)
            threading.Thread(target=server.serve_forever, daemon=True).start()
            self.addCleanup(server.server_close)
            self.addCleanup(server.shutdown)
            pc, away, home = f"127.0.0.1:{server.server_port}", "pc.my-net.ts.net", "192.168.1.10:8770"

            def ask(host, path, said=None, origin=None, **headers):
                c = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=20)
                headers = {k.replace("_", "-"): v for k, v in headers.items()}
                if said is not None:
                    headers.update({"Content-Type": "application/json", "Origin": origin or ("https://" if host == away else "http://") + host})
                c.request("GET" if said is None else "POST", path, None if said is None else json.dumps(said), dict(headers, Host=host))
                r = c.getresponse()
                body = r.read()
                c.close()
                return r.status, body, r.headers

            self.assertEqual(ask(pc, "/api/decks")[0], 200)
            for host, extra in ((away, {}), (home, {}), (pc, dict(X_Forwarded_For="100.80.1.1")), (home, dict(Cookie="phone=nope"))):
                self.assertEqual(ask(host, "/")[0], 200)  # the empty page, so it can ask for the number
                for path in ("/api/decks", "/api/address", "/img/x", "/qr.png"):
                    self.assertEqual(ask(host, path, **extra)[0], 401, (host, path))
                for path in ("/api/scan/0", "/api/delete/1", "/api/phones/0"):
                    self.assertEqual(ask(host, path, dict(do="code"), **extra)[0], 401, (host, path))
            self.assertEqual(ask(away, "/", Tailscale_Funnel_Request="?1")[0], 403)  # the open internet
            self.assertEqual(ask(away, "/api/join/0", dict(code="1"), origin="https://evil.example")[0], 403)

            code = lambda: json.loads(ask(pc, "/api/phones/0", dict(do="code"))[1])["code"]  # noqa: E731
            self.assertEqual(ask(away, "/api/join/0", dict(code=""))[0], 409)  # no number is on show
            right = code()
            for _ in range(phones.TRIES):
                self.assertEqual(ask(away, "/api/join/0", dict(code="wrong"))[0], 409)
            self.assertEqual(ask(away, "/api/join/0", dict(code=right))[0], 409)  # too many guesses: the number is gone
            with mock.patch.object(phones, "CODE_SECONDS", -1):
                self.assertEqual(ask(away, "/api/join/0", dict(code=code()))[0], 409)
            right = code()
            status, _, headers = ask(away, "/api/join/0", dict(code=right), User_Agent="Mozilla (iPhone; x)")
            self.assertEqual(status, 200)
            cookie = headers["Set-Cookie"]
            for word in ("HttpOnly", "SameSite=Strict", "Secure"):
                self.assertIn(word, cookie)
            self.assertEqual(ask(away, "/api/join/0", dict(code=right))[0], 409)  # works once
            key = cookie.split(";")[0]
            self.assertEqual(ask(away, "/api/decks", Cookie=key)[0], 200)
            self.assertNotEqual(ask(away, "/api/phones/0", dict(do="code"), Cookie=key)[0], 200)  # a phone can't let others in
            with open(webapp.PHONES_PATH) as f:
                self.assertNotIn(key.split("=")[1], f.read())
            mine = phones.load(webapp.PHONES_PATH)
            self.assertEqual([p["name"] for p in mine], ["iPhone"])
            self.assertEqual(json.loads(ask(pc, "/api/phones/0", dict(do="remove", id=mine[0]["id"]))[1])["phones"], [])
            self.assertEqual(ask(away, "/api/decks", Cookie=key)[0], 401)

    def test_the_anywhere_address_comes_from_tailscale(self):
        import json
        import phones
        says = json.dumps({"Web": {"pc.my-net.ts.net:443": {"Handlers": {"/": {"Proxy": "http://127.0.0.1:8770"}}}}})
        for out, port, want in ((says, 8770, "https://pc.my-net.ts.net"), (says, 8771, ""), ("{}", 8770, ""), ("oops", 8770, "")):
            with mock.patch.object(phones, "tailscale", return_value="ts"), mock.patch.object(phones.subprocess, "run", return_value=mock.Mock(stdout=out)), \
                    mock.patch.dict(phones._away, at=0):
                self.assertEqual(phones.away(port), want)
        for client, host, ok in (("127.0.0.1", "pc.my-net.ts.net", True), ("192.168.1.20", "pc.my-net.ts.net", False), ("127.0.0.1", "ts.net.evil.example", False)):
            self.assertEqual(webapp.allowed(client, host), ok, host)

    def test_only_the_home_network_may_look(self):
        for client, host, ok in (("127.0.0.1", "localhost:8770", True), ("192.168.1.20", "192.168.1.10:8770", True),
                                 ("8.8.8.8", "192.168.1.10:8770", False), ("192.168.1.20", "evil.example:8770", False),
                                 ("127.0.0.1", None, False)):
            self.assertEqual(webapp.allowed(client, host), ok, (client, host))


if __name__ == "__main__":
    unittest.main()
