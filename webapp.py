"""Your decks as a web app for this PC and your phone (same Wi-Fi). It can ask Claude for swaps, and it only changes a
deck when you press the button that makes the swap.

    python webapp.py            (or double-click "Start Web App.bat")

Pages are in phone/. Looking (GET) opens the databases read-only; asking and swapping (POST) opens them to write.
"""
import hashlib
import ipaddress
import json
import os
import re
import socket
import sqlite3
import subprocess
import sys
import threading
import time
import traceback
import webbrowser
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

import requests

import advisor
import analyser
import brackets
import deckbuilder
import deckrules
import edhrec_paste
import edits
import phones
import sync
import playtest
from advisor import advisor_short, when
from collection import COLOURS, CollectionStore
from currency import money
from decks import DeckStore
from providers import edhrec_url
from userdb import CARDS_DB_PATH, USER_DB_PATH, UserDB, UserDBError

HERE = os.path.dirname(os.path.abspath(__file__))
PAGES = os.path.join(HERE, "phone")
DATA = os.path.join(HERE, "data")
TOKENS_PATH = os.path.join(DATA, "tokens.json")
PHONES_PATH = os.path.join(DATA, "phones.json")
PORT = 8770
SOME = 60  # cards of the collection sent at a time
MAX_SAID = 3000000  # bytes from the page: enough for a ManaBox file with 15,000 cards
HEADERS = {"User-Agent": "HomeCardScanner/0.8", "Accept": "application/json"}
IN_DECK = ("commander", "partner", "main")
TYPES = ("Land", "Creature", "Planeswalker", "Battle", "Instant", "Sorcery", "Artifact", "Enchantment")

_token_lock = threading.Lock()


class ReadOnlyDB(UserDB):
    def __init__(self, path):  # not UserDB's own: that one may upgrade the file
        self.path = path
        self.conn = sqlite3.connect("file:" + path.replace("\\", "/").replace("%", "%25").replace("#", "%23") + "?mode=ro",
                                    uri=True, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row


JOBS = {}  # (deck id, "card:<name>", "down:<bracket>" or "say") -> dict(busy, step) while Claude works, then the answer or an error
MAX_JOBS = 2
_jobs_lock = threading.Lock()


def start_job(path, deck_id, key, work):
    """Ask Claude in the background; the page looks at JOBS now and then. Asking for the same thing twice is one job."""
    with _jobs_lock:
        if JOBS.get((deck_id, key), {}).get("busy"):
            return
        if sum(1 for j in JOBS.values() if j.get("busy")) >= MAX_JOBS:
            raise advisor.AdviceError("Claude is still busy with your other questions. Try again in a minute.")
        job = JOBS[deck_id, key] = dict(busy=True, step="Reading your deck")

    def run():
        db = None
        try:
            db = UserDB(path)
            found = work(db, DeckStore(db), lambda text: job.update(step=text))
        except advisor.NotSignedIn:
            found = dict(error="Claude is signed out. On your PC, double-click Sign In To Claude.bat, then try again.")
        except (advisor.AdviceError, UserDBError) as e:
            found = dict(error=str(e))
        except Exception:  # noqa: BLE001 - never leave the page waiting forever
            traceback.print_exc()
            found = dict(error="Something went wrong on the PC. Your deck is fine.")
        finally:
            if db is not None:
                db.close()
        JOBS[deck_id, key] = found
    threading.Thread(target=run, daemon=True).start()


FINISH = dict(n="nonfoil", f="foil", e="etched")


def scanned(said):
    """The cards the phone scanner sent: [dict(key, id, finish)]. Its key is the moment it was scanned, so one card never counts twice."""
    out = {}
    for text in said["cards"][:2000]:
        m = re.fullmatch(r"([0-9a-f-]{36})\.([nfe])\.([0-9a-z]{1,12})", text)
        if not m:
            raise ValueError("not a scanned card")
        out[m[3]] = dict(key=m[3], id=m[1], finish=FINISH[m[2]])
    return list(out.values())


def add_scanned(db, cards):
    """Put scanned cards in the main collection. Cards that were added before are left out."""
    into = db.default_collection_id()
    with db.transaction() as c:
        before = json.loads(db.meta_get("phone_added") or "[]")
        new = []
        for s in cards:
            card = db.conn.execute("SELECT * FROM scry.cards WHERE id = ?", (s["id"],)).fetchone()
            if s["key"] in before or not card:
                continue
            price = card[dict(nonfoil="usd", foil="usd_foil", etched="usd_etched")[s["finish"]]]
            db.add_card(card["id"], card["name"], card["set_code"], card["collector_number"], finish=s["finish"], collection_id=into,
                        language=card["lang"] or "en", oracle_id=card["oracle_id"], market_price=float(price) if price else None, _conn=c)
            new.append(s["key"])
        if new:
            db.meta_set("phone_added", json.dumps((before + new)[-5000:]), _conn=c)
            db.log_import("scanner", into, len(new), "phone", _conn=c)
    return len(new)


def build_key(said):
    return f"build:{said.get('style')}:{said.get('commander')}"


def picked(said):
    """The cards Claude chose, as the page sends them back. deckbuilder takes only those you still have free."""
    p = said.get("picks")
    if p is None:
        return None
    if type(p["land_count"]) is not int or not 30 <= p["land_count"] <= 45:
        raise ValueError("not Claude's cards")
    return dict(cards=[(str(n), str(why)[:200]) for n, why in p["cards"][:99]], lands=[str(n) for n in p["lands"][:99]], land_count=p["land_count"])


def build(path, said):
    """A deck for one of your commanders from your free cards. Saves it as a new deck only for do = "save", and only if it is still the deck you saw.
    do = "ask": Claude chooses the cards, in the background."""
    name, style, seed = said.get("commander"), said.get("style"), said.get("seed", 0)
    if style not in deckbuilder.STYLE or type(seed) is not int or not 0 <= seed < 10**6:
        raise ValueError("not a deck to build")
    db, view = UserDB(path), Decks(path)
    try:
        store = DeckStore(db)
        own = next((c for c in view.commanders() if c["name"] == name), None)
        if not own:
            raise advisor.AdviceError("You don't have that commander any more.")
        if said["do"] == "ask":
            start_job(path, 0, build_key(said), lambda udb, decks, step: advisor.build_deck(udb, decks, name, style, step))
            return dict(job=build_key(said))
        try:
            r = deckbuilder.build(db, store, name, dict(style=style, seed=seed, fill_weaker=said.get("weaker") is True, picks=picked(said)))
            stamp = hashlib.sha1(json.dumps([[c["name"], c["qty"], c["scryfall_id"]] for c in r["cards"]]).encode()).hexdigest()
            if said.get("do") == "save":
                title = str(said.get("name") or "").strip()[:60]
                if not title:
                    raise advisor.AdviceError("Give the deck a name first.")
                if stamp != said.get("stamp"):
                    raise advisor.AdviceError("Your cards have changed since. Press Another mix, then save.")
                deck = deckbuilder.save(db, store, r, title)
                JOBS.pop((0, build_key(said)), None)  # those cards are in a deck now
                return dict(deck=deck)
        except deckbuilder.BuildError as e:
            raise advisor.AdviceError(str(e)) from None
        groups = {}
        for c in r["cards"]:
            groups.setdefault(c["section"], []).append(dict(id=c["scryfall_id"], name=c["name"], qty=c["qty"], price=view.money(c["price"]) if c["price"] else "", why=c["why"][0]))
        return dict(own, job=JOBS.get((0, build_key(said))), pc=True, stamp=stamp, total=r["total"], complete=r["complete"], value=view.money(r["value"]), art=view.art(store.card(own["id"])),
                    style=[t for t in r["plan"]["primary"] + r["plan"]["secondary"][:2] if t] + ([r["plan"]["tribe"]] if r["plan"]["tribe"] else []),
                    few=[s["stage"].replace("Engine: ", "").replace("Targeted interaction", "Removal").lower() for s in r["shortfalls"][:4]],
                    groups=[dict(name=n, count=sum(c["qty"] for c in cards), cards=cards) for n, cards in groups.items()])
    finally:
        db.close()
        view.close()


def check(db, store, deck_id, said):
    """Scan your real deck again and see what differs. Only do = "save" changes the deck, and only what you ticked."""
    cards, seen, unknown = [], {}, 0
    for e in scanned(said):
        card = store.card(e["id"])
        if not card:
            unknown += 1
            continue
        limit = deckrules.copy_limit(card["name"], card["type_line"], card.get("oracle_text"))
        seen[card["name"]] = seen.get(card["name"], 0) + 1
        if limit is None or seen[card["name"]] <= limit:  # the camera saw the same card twice
            cards.append(e)
    found = store.compare_scan(deck_id, cards)
    if said.get("do") == "look":
        return dict(matched=found["matched"], count=found["count"], unseen=found["commander_missing"], unknown=unknown,
                    changes=[dict(id=c["scryfall_id"], decks=c["decks"], **{k: c[k] for k in ("name", "have", "now")}) for c in found["changes"]])
    if said.get("do") != "save":
        return None
    here, todo = {c["name"]: c for c in found["changes"]}, {}
    for s in said["changes"]:
        c, came = here.get(s["name"]), s.get("from_deck")
        if not c or [c["have"], c["now"]] != [s["have"], s["now"]]:
            raise advisor.AdviceError("The deck has changed since. Press Refresh first.")
        if came is not None and came not in [d for d, _ in c["decks"]]:
            raise ValueError("not a deck it can come from")
        todo[c["name"]] = dict(c, from_deck=came)
    if not todo:
        raise advisor.AdviceError("Tick at least one card.")
    new = store.apply_check(deck_id, list(todo.values()))
    return dict(added=store.add_to_collection(new) if said.get("own") is True else 0, undo=db.last_applied(deck_id)["id"])


def edhrec(db, store, deck_id, said):
    """Keep the numbers of an EDHREC page you copied yourself. Nothing here ever contacts EDHREC."""
    if said.get("do") == "remove":
        advisor.save_state(db, deck_id, edhrec=None)
        return dict(ok=True)
    leaders = [r["card_name"] for r in store.deck_cards(deck_id) if r["role"] in ("commander", "partner")]
    if not leaders:
        raise advisor.AdviceError("Choose this deck's commander first: tap it on the Cards page.")
    text = str(said["text"])
    got = edhrec_paste.read(text, [r[0] for r in db.conn.execute("SELECT name FROM scry.oracle_cards WHERE legal_commander != 'not_legal'")])
    if not (got["cards"] or got["average"]):
        raise advisor.AdviceError("No EDHREC numbers in that. Copy the whole page, then paste it again.")
    if not edhrec_paste.mentions(text, leaders) and said.get("sure") is not True:
        return dict(ask=f"This page is not about {' and '.join(leaders)}.")
    for n in leaders:
        got["cards"].pop(n, None)
    old = advisor.load_state(db, deck_id).get("edhrec") or {}  # a copied average deck and the commander's page are kept side by side
    advisor.save_state(db, deck_id, edhrec=dict(cards=got["cards"] or old.get("cards", {}), score=got["score"] if got["cards"] else old.get("score"),
                                                average=got["average"] or old.get("average", []), when=time.strftime("%d %b").lstrip("0")))
    return dict(cards=len(got["cards"] or got["average"]))


PRICES = (0, "prices")  # its place in JOBS: no deck has number 0


def prices(path):
    """A fresh card list from Scryfall (about 80 MB), then your cards get the new prices. In a program of its own, because it needs a lot of memory."""
    with _jobs_lock:
        if JOBS.get(PRICES, {}).get("busy"):
            return dict(job="prices")
        JOBS[PRICES] = dict(busy=True, step="Getting the new prices")

    def run():
        try:
            r = subprocess.run([sys.executable, os.path.join(HERE, "update_db.py")], capture_output=True, text=True, encoding="utf-8", errors="replace",
                               timeout=3600, cwd=HERE, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            if r.returncode:
                print(r.stderr)
                raise OSError("the update stopped")
            db = UserDB(path)
            try:
                db.refresh_prices()
            finally:
                db.close()
            JOBS[PRICES] = dict(done=True)
        except Exception:  # noqa: BLE001 - never leave the page waiting forever
            traceback.print_exc()
            JOBS[PRICES] = dict(error="The new prices did not work. Your old ones are still there.")
    threading.Thread(target=run, daemon=True).start()
    return dict(job="prices")


def prices_age():
    return int((time.time() - os.path.getmtime(CARDS_DB_PATH)) / 86400)


def act(path, what, deck_id, said):
    """What a button on the page does. said: its JSON. Returns the answer, or raises AdviceError/UserDBError/ValueError."""
    if what == "scan" and said.get("do") == "look":
        db = Decks(path)
        try:
            return dict(cards=db.scanned(scanned(said)))
        finally:
            db.close()
    if what == "build" and said.get("do") in ("look", "save", "ask"):
        return build(path, said)
    if what == "prices":
        return prices(path)
    db = UserDB(path)
    try:
        store = DeckStore(db)
        if what == "scan" and said.get("do") == "add":
            return dict(added=add_scanned(db, scanned(said)))
        if what == "cards":
            return edits.cards(db, store, said)
        if what == "binders":
            return edits.binders(db, said)
        if what == "wish":
            return edits.wish(db, store, said)
        if what == "decks":
            return edits.decks(db, store, deck_id, said)
        if not db.deck(deck_id):
            raise advisor.AdviceError("That deck is not here any more.")
        if what == "check":
            return check(db, store, deck_id, said)
        if what == "edhrec":
            return edhrec(db, store, deck_id, said)
        if what == "replace":
            card = said.get("card")
            if card not in {r["card_name"] for r in store.deck_cards(deck_id) if r["role"] == "main"}:
                raise advisor.AdviceError("That card is not in the deck any more.")

            def find(udb, decks, step):
                step("Finding a card you own")
                picks, left = advisor.find_replacement(udb, decks, deck_id, card)
                return dict(picks=picks, left=brackets.SHORT[left])
            start_job(path, deck_id, f"card:{card}", find)
            return dict(job=f"card:{card}")
        elif what == "weaker":
            n = said.get("bracket")
            if type(n) is not int or n not in brackets.of_decks(db.conn, deck_id).get(deck_id, dict(down=()))["down"]:
                raise advisor.AdviceError("The deck is already in that bracket or lower.")
            start_job(path, deck_id, f"down:{n}", lambda udb, decks, step: dict(done=bool(advisor.get_swaps(udb, decks, deck_id, n, step))))
            return dict(job=f"down:{n}")
        elif what == "say":
            text = str(said["text"]).strip()[:500]
            if not text:
                advisor.save_state(db, deck_id, plan_note="")
                return dict(ok=True)
            rows = coached(store, deck_id)
            if not any(r["role"] == "commander" for r in rows):
                raise advisor.AdviceError("Choose this deck's commander first: tap it on the Cards page.")
            goal = said_about(db, deck_id, (brackets.of_decks(db.conn, deck_id).get(deck_id) or {}).get("number") or 2, rows)
            key = f"down:{goal}" if isinstance(goal, int) else "say"
            if JOBS.get((deck_id, key), {}).get("busy"):
                raise advisor.AdviceError("Claude is already looking. Send this when it is done.")
            advisor.save_state(db, deck_id, plan_note=text)
            start_job(path, deck_id, key, lambda udb, decks, step: dict(done=True, found=len(advisor.get_swaps(udb, decks, deck_id, goal, step)["swaps"])))
            return dict(job=key)
        elif what == "ask":  # no PC: their own Claude reads the question, and they paste its answer
            rows, found, n = coached(store, deck_id), brackets.of_decks(db.conn, deck_id).get(deck_id) or {}, said.get("bracket")
            if not any(r["role"] == "commander" for r in rows):
                raise advisor.AdviceError("Choose this deck's commander first: tap it on the Cards page.")
            if n is not None and (type(n) is not int or n not in found["down"]):
                raise advisor.AdviceError("The deck is already in that bracket or lower.")
            if said.get("do") == "answer":
                goal = n or said_about(db, deck_id, found.get("number") or 2, rows)
                return dict(found=len(advisor.take_answer(db, store, deck_id, goal, str(said["text"])[:200000])["swaps"]))
            if n is None:
                advisor.save_state(db, deck_id, plan_note=str(said["text"]).strip()[:500])
            return dict(text=advisor.question(db, store, deck_id, n or said_about(db, deck_id, found.get("number") or 2, rows)))
        elif what == "swap":
            swaps = [dict(cut=str(s["cut"]), add=str(s["add"])) for s in said["swaps"]][:advisor.MAX_SWAPS]
            if not swaps:
                raise advisor.AdviceError("Choose at least one swap.")
            before = advisor.list_stamp(coached(store, deck_id))
            mine = said.get("mine") is True
            undo = advisor.make_swaps(db, store, deck_id, swaps, mine)
            if not mine:
                advisor.list_changed(db, deck_id, coached(store, deck_id), before)
            for s in swaps:
                JOBS.pop((deck_id, f"card:{s['cut']}"), None)
            return dict(undo=undo)
        elif what == "no":
            cut, add, why = str(said["cut"]), str(said["add"]), " ".join(str(said["why"]).split())[:200]
            if not why:
                raise advisor.AdviceError("Say why in a few words.")
            if why == "keep" and cut not in {r["card_name"] for r in store.deck_cards(deck_id) if r["role"] == "main"}:
                raise advisor.AdviceError("That card is not in the deck any more.")
            if not db.conn.execute("SELECT 1 FROM scry.oracle_cards WHERE name = ?", (add,)).fetchone():
                raise advisor.AdviceError("That card is not known.")
            if said.get("undo"):
                advisor.unrefuse(db, deck_id, cut, add, why)
                return dict(ok=True)
            advisor.refuse(db, deck_id, cut, add, why)
            for (d, key), job in list(JOBS.items()):
                if d == deck_id and job.get("picks"):
                    job["picks"] = [p for p in job["picks"] if (key != f"card:{cut}" if why == "keep" else p["add"] != add)]
                    if not job["picks"]:
                        JOBS.pop((d, key), None)
        elif what == "undo":
            if (db.last_applied(deck_id) or {}).get("id") != said.get("undo"):
                raise advisor.AdviceError("The deck has changed since, so this can't be undone.")
            analyser.undo_last(db, store, deck_id)
        elif what == "delete" and said.get("do") in ("apart", "cards"):
            if db.deck(deck_id)["name"] != said.get("name"):  # numbers are used again: an old page must not delete a newer deck
                raise advisor.AdviceError("This page is old. Press Refresh first.")
            if any(j.get("busy") for (d, _), j in list(JOBS.items()) if d == deck_id):
                raise advisor.AdviceError("Claude is still busy with this deck. Try again when it is done.")
            moved = store.take_apart(deck_id) if said["do"] == "apart" else store.delete_with_cards(deck_id)  # both make a backup first
            match = playtest.MATCHES.pop(deck_id, None)
            if match:
                match.stop()
            for key in [k for k in list(JOBS) if k[0] == deck_id]:
                JOBS.pop(key, None)
            return dict(moved=moved)
        elif what == "test" and said.get("do") in ("solo", "start", "stop"):
            try:
                if said["do"] == "solo":
                    playtest.solo(db, store, deck_id)
                elif said["do"] == "start":
                    playtest.start_games(path, db, store, deck_id)
                elif deck_id in playtest.MATCHES:
                    playtest.MATCHES[deck_id].stop()
            except ValueError as e:
                raise advisor.AdviceError(str(e)) from None
        else:
            return None
        return dict(ok=True)
    finally:
        db.close()


ASKED = {}  # the website's key for a piece of work -> dict(deck, name: its key in JOBS or None for the real games, told: the last step)


def website_asks(path):
    """Work asked for on the website: take one at a time, and tell the website how far it is. True: busy with one."""
    try:
        key = sync.load().get("key")
        if not key:
            ASKED.clear()
            return False
        tell = lambda ask, **what: sync.call(key, 3, json.dumps(dict(key=ask, **what)).encode())  # noqa: E731
        todo = json.loads(sync.call(key, 3))
        for ask, a in list(ASKED.items()):
            if a["name"] is not None:
                job = JOBS.get((a["deck"], a["name"])) or dict(error="Something went wrong on the PC. Your deck is fine.")
            else:
                match, view = playtest.MATCHES.get(a["deck"]), Decks(path)
                try:
                    playing = (view.test(a["deck"]) or {}).get("playing")
                finally:
                    view.close()
                job = dict(busy=True, step=json.dumps(playing)) if playing else dict(error=match.error) if match and match.error else dict(done=True)
                if playing and ask not in {t["key"] for t in todo}:  # you pressed Stop there
                    match.stop()
            if job.get("busy"):
                if job["step"] != a["told"]:
                    tell(ask, step=job["step"])
                    a["told"] = job["step"]
                continue
            if not job.get("error") and (not sync.tried(path) or sync.load().get("ask")):  # the answer has to be there before it says so
                continue
            if a["name"] == "prices" and not job.get("error") and not sync.list_is_there():
                continue
            tell(ask, step="Done", answer=job)
            del ASKED[ask]
            todo = [t for t in todo if t["key"] != ask]
        if ASKED:
            return True
        s = sync.load()
        note = "Your PC and the website are not the same. On your PC, open Website and choose which one is right." if s.get("ask") else s.get("error") or ""
        for t in todo:
            if note:
                if t["note"] != note:
                    tell(t["key"], note=note)
                continue
            if sum(1 for j in list(JOBS.values()) if j.get("busy")) >= MAX_JOBS or t["what"] not in ("say", "weaker", "replace", "test", "prices", "build"):
                continue
            try:
                did = act(path, t["what"], t["deck"], t["said"])
            except (advisor.AdviceError, UserDBError) as e:
                tell(t["key"], step="Done", answer=dict(error=str(e)))
                continue
            ASKED[t["key"]] = dict(deck=t["deck"], name=did.get("job"), told="")
            return True
        send_combos(key, path)
    except UserDBError:
        pass  # no internet: it looks again soon
    except Exception:  # noqa: BLE001 - matching goes on
        traceback.print_exc()
    return bool(ASKED)


COMBOS = dict(decks=None, sent=None)  # the decks as last looked up, and the combos the website has


def send_combos(key, path):
    """The website cannot ask which combos a deck has, so the PC does, and sends what it knows."""
    db = ReadOnlyDB(path)
    try:
        DeckStore(db)
        decks = brackets.of_decks(db.conn)
        now = hashlib.sha1(repr(sorted((d, x["names"]) for d, x in decks.items())).encode()).hexdigest()
        if now != COMBOS["decks"] and db.meta_get("player_stats") == "yes":
            brackets.look_up({d: x for d, x in decks.items() if not x["checked"]})
        COMBOS["decks"] = now
    finally:
        db.close()
    try:
        with open(brackets.COMBOS_PATH, "rb") as f:
            known = f.read()
    except FileNotFoundError:
        return
    if known != COMBOS["sent"]:
        if json.loads(sync.call(key, 0))["owner"]:  # everybody there uses the same list
            sync.call(key, 4, known)
        COMBOS["sent"] = known


def said_about(db, deck_id, now, rows):
    """The goal your words are for: the newest swaps you got, else a goal you chose before."""
    saved = advisor.saved_swaps(db, deck_id, now, rows)
    return saved[0]["goal"] if saved else (db.analysis_profile(deck_id) or {}).get("goal") or "improve"


def coached(store, deck_id):
    return [r for r in store.deck_cards(deck_id) if r["role"] in IN_DECK]


def front_type(type_line):
    front = (type_line or "").split(" // ")[0]
    return next((t for t in TYPES if t in front), "Other")


def stats(rows):
    """Mana curve (0 to 7+), average, card types and colours of the costs. rows: qty, type_line, cmc, cost."""
    curve, types, pips, total, spells = [0] * 8, {}, {}, 0.0, 0
    for r in rows:
        t = front_type(r["type_line"])
        types[t] = types.get(t, 0) + r["qty"]
        if t == "Land":
            continue
        curve[min(7, int(r["cmc"]))] += r["qty"]
        total, spells = total + r["cmc"] * r["qty"], spells + r["qty"]
        for symbol in re.findall(r"\{([^}]+)\}", r["cost"]):
            for ch in symbol:
                if ch in "WUBRG":
                    pips[ch] = pips.get(ch, 0) + r["qty"]
    return dict(curve=curve, average=round(total / spells, 2) if spells else 0,
                types=sorted(types.items(), key=lambda t: -t[1]), pips=[(c, pips[c]) for c in "WUBRG" if c in pips])


class Decks:
    def __init__(self, user_db=USER_DB_PATH, cards_db=CARDS_DB_PATH):
        self.db = ReadOnlyDB(user_db)
        self.store = DeckStore(self.db, cards_db)
        try:
            with open(os.path.join(DATA, "settings.json"), encoding="utf-8") as f:
                self.settings = json.load(f)
        except (OSError, ValueError):
            self.settings = {}

    def close(self):
        self.db.close()

    def money(self, usd):
        return money(usd, self.settings, 0 if usd >= 100 else 2)

    def art(self, card):
        return ((card or {}).get("image_normal") or "").replace("/normal/", "/art_crop/")

    def list(self):
        out, found = [], brackets.of_decks(self.db.conn)
        for d in self.store.deck_list():
            card = self.store.card(d.get("commander_scryfall_id")) or {}
            rows = self.db.conn.execute("""SELECT s.color_identity FROM deck_cards dc JOIN scry.cards s ON s.id = dc.scryfall_id
                                           WHERE dc.deck_id = ? AND dc.role IN ('commander', 'partner')""", (d["deck_id"],))
            count = self.db.conn.execute("""SELECT COALESCE(SUM(quantity), 0) FROM deck_cards WHERE deck_id = ?
                                            AND role IN ('commander', 'partner', 'main')""", (d["deck_id"],)).fetchone()[0]
            number = (found.get(d["deck_id"]) or {}).get("number") or 2
            saved = advisor.saved_swaps(self.db, d["deck_id"], number, coached(self.store, d["deck_id"])) if advisor.load_state(self.db, d["deck_id"]) else []
            out.append(dict(id=d["deck_id"], name=d["name"], count=count, swaps=len(saved[0]["swaps"]) if saved else 0, value=self.money(d["value"]), art=self.art(card),
                            commander=card.get("name") or "", bracket=self.bracket(found.get(d["deck_id"])), colours=deckrules.colour_identity(*(r[0] for r in rows))))
        return out

    def _filter(self, ask, binders):
        """What the My cards page asks for, as a filter for CollectionStore. fits: a deck, for the free cards that could go in it."""
        deck = int(ask["fits"]) if re.fullmatch(r"[0-9]{1,9}", ask.get("fits", "")) else None
        leaders = [r for r in self.store.deck_cards(deck) if r["role"] in ("commander", "partner")] if deck else []
        return dict(not_in=deck, within="".join(deckrules.colour_identity(*(r["color_identity"] for r in leaders))) if leaders else None,
                    collection_id=next((b["id"] for b in binders if str(b["id"]) == ask.get("binder")), None), search=ask.get("search", "")[:100],
                    colour=ask.get("colour") if ask.get("colour") in COLOURS else None, type=ask.get("type") if ask.get("type") in TYPES else None,
                    spare=bool(deck) or ask.get("show") == "spare", in_decks=ask.get("show") == "decks")

    def download(self, ask):
        """The cards that the My cards page shows, all of them, as a ManaBox CSV file."""
        store = CollectionStore(self.db)
        rows = store.rows(store.query_ids(self._filter(ask, self.binders()), "name"))
        return dict(csv=store.manabox_csv(rows), count=sum(r["quantity"] for r in rows))

    def collection(self, ask):
        """Your cards, searched and sorted like on the PC, SOME at a time; and which decks each one is in. ids: only the numbers, but of all of them."""
        store = CollectionStore(self.db)
        binders = self.binders()
        f = self._filter(ask, binders)
        if ask.get("ids"):
            return dict(ids=store.query_ids(f))
        start = int(ask["from"]) if re.fullmatch(r"[0-9]{1,6}", ask.get("from", "")) else 0
        ids, total = store.query_ids(f, ask.get("sort"))[start:start + SOME], store.summary(f)
        decks = {}
        for item, name, n in self.db.conn.execute(f"""SELECT dc.collection_item_id, d.name, SUM(dc.quantity) FROM deck_cards dc JOIN decks d ON d.id = dc.deck_id
                WHERE dc.collection_item_id IN ({",".join("?" * len(ids))}) GROUP BY dc.collection_item_id, d.id ORDER BY d.name""", ids):
            decks.setdefault(item, []).append((name, n))
        return dict(count=total["cards"], lots=total["lots"], value=self.money(total["value"]), binders=binders, cards=[dict(
            binder=r["collection_name"] if len(binders) > 1 else "",
            item=r["id"], id=r["scryfall_id"], name=r["card_name"], qty=r["quantity"], set=f"{r['set_code'].upper()} #{r['collector_number']}",
            finish=r["finish"], price=self.money(r["market_price"]) if r["market_price"] else "", decks=[n for n, _ in decks.get(r["id"], [])],
            free=max(0, r["quantity"] - sum(n for _, n in decks.get(r["id"], [])))) for r in store.rows(ids)])

    def binders(self):
        """The places your cards are in, the fullest first, each with the picture of its most valuable card."""
        return [dict(id=r["id"], name=r["name"], main=bool(r["is_default"]), count=r["n"], value=self.money(r["v"]), art=self.art(self.store.card(r["scryfall_id"])))
                for r in self.db.conn.execute("""SELECT c.id, c.name, c.is_default, COALESCE(SUM(ci.quantity), 0) AS n, COALESCE(SUM(ci.quantity * COALESCE(ci.market_price, 0)), 0) AS v,
                    (SELECT scryfall_id FROM collection_items WHERE collection_id = c.id AND quantity > 0 ORDER BY COALESCE(market_price, 0) DESC, id LIMIT 1) AS scryfall_id
                    FROM collections c LEFT JOIN collection_items ci ON ci.collection_id = c.id AND ci.quantity > 0 GROUP BY c.id ORDER BY n DESC, c.name""")]

    def sets(self):
        return [dict(code=s["code"], name=s["name"], date=s["date"], total=s["total"], have=s["have"], art=self.art(dict(image_normal=s["best"])))
                for s in CollectionStore(self.db).sets()]

    def set(self, ask):
        cards, out = CollectionStore(self.db).set_cards(ask.get("code", "")[:10].lower()), []
        for x in cards:
            c = x["card"]
            usd = c["usd"] or c["usd_foil"] or c["usd_etched"]
            out.append(dict(id=c["id"], name=c["name"], number=c["collector_number"], qty=x["qty"], other=x["other"], price=self.money(float(usd)) if usd else ""))
        return dict(name=cards[0]["card"]["set_name"] if cards else "", cards=out)

    def find(self, ask):
        return edits.find(self.db, self.store, ask.get("search", ""))

    def versions(self, ask):
        return edits.versions(self.db, self.store, ask.get("name", "")[:200], self.money)

    def wishes(self):
        """The cards you want, the newest first, with the price of exactly that version."""
        mine, out, total = {r[0] for r in self.db.conn.execute("SELECT card_name FROM collection_items WHERE quantity > 0")}, [], 0.0
        for card_id, finish, qty in reversed(edits.wishlist(self.db)):
            c = self.store.card(card_id)
            if not c:
                continue
            usd = CollectionStore.price_of(c, finish)
            total += (usd or 0) * qty
            out.append(dict(id=card_id, name=c["name"], set=f"{c['set_code'].upper()} #{c['collector_number']}", finish=finish, qty=qty,
                            price=self.money(usd * qty) if usd else "", have=c["name"] in mine))
        return dict(cards=out, total=self.money(total))

    def trade(self, ask):
        """Two piles against each other at today's prices. give and get: "<card id>.<n, f or e>.<how many>,..." It changes nothing."""
        piles, worth, giving = {}, {}, {}
        for side in ("give", "get"):
            piles[side], worth[side] = [], 0.0
            for code in ask.get(side, "").split(",")[:100]:
                m = re.fullmatch(r"([0-9a-f-]{36})\.([nfe])\.([1-9][0-9]{0,2})", code)
                c = m and self.store.card(m[1])
                if not c:
                    continue
                finish, qty, note = {"n": "nonfoil", "f": "foil", "e": "etched"}[m[2]], int(m[3]), ""
                usd = CollectionStore.price_of(c, finish)
                worth[side] += (usd or 0) * qty
                if side == "give":
                    have = self.db.holdings(c["name"])
                    giving[c["name"]] = giving.get(c["name"], 0) + qty
                    note = ("Not in your cards" if not have["owned"] else f"You have {have['owned']}" if have["owned"] < giving[c["name"]]
                            else f"In {', '.join(n for n, _ in have['decks'])}" if have["spare"] < giving[c["name"]] else "")
                piles[side].append(dict(code=code, id=c["id"], name=c["name"], set=f"{c['set_code'].upper()} #{c['collector_number']}", finish=finish,
                                        qty=qty, price=self.money(usd * qty) if usd else "", note=note))
        more = worth["give"] - worth["get"]
        return dict(**piles, worth={side: self.money(v) for side, v in worth.items()}, more="give" if more > 0 else "get", gap=self.money(abs(more)),
                    share=worth["give"] / sum(worth.values()) if any(worth.values()) else 0.5, fair=abs(more) <= 0.05 * max(worth.values()))

    def commanders(self):
        """The cards you own that can lead a deck: free ones first, and which decks the others are in."""
        names, found = set(deckbuilder.owned_commanders(self.db, self.store)), {}
        for name, card_id, free, colours in self.db.conn.execute("""SELECT a.card_name, a.scryfall_id, a.available, s.color_identity FROM collection_item_availability a
                LEFT JOIN scry.cards s ON s.id = a.scryfall_id WHERE a.quantity > 0 ORDER BY a.available DESC, a.collection_item_id"""):
            if name in names:
                c = found.setdefault(name, dict(name=name, id=card_id, free=0, colours=deckrules.colour_identity(colours), decks=[]))
                c["free"] += max(0, free)
        for name, deck in self.db.conn.execute("""SELECT DISTINCT ci.card_name, d.name FROM deck_cards dc JOIN decks d ON d.id = dc.deck_id
                JOIN collection_items ci ON ci.id = dc.collection_item_id ORDER BY d.name"""):
            if name in found:
                found[name]["decks"].append(deck)
        return sorted(found.values(), key=lambda c: (not c["free"], c["name"].lower()))

    def scanned(self, cards):
        """The scanned cards with their name and price, and whether you have them already. Leaves out cards that were added before."""
        before, seen, out = set(json.loads(self.db.meta_get("phone_added") or "[]")), {}, []
        for s in cards:
            if s["key"] in before:
                continue
            card = self.store.card(s["id"])
            if not card:
                out.append(dict(s, name="", have=""))
                continue
            name = card["name"]
            if name not in seen:
                seen[name] = self.db.holdings(name)
            spare = seen[name]["spare"]
            seen[name]["spare"] = max(0, spare - 1)  # two scans of a card you have one spare of: the second is an extra
            usd = card.get(dict(nonfoil="usd", foil="usd_foil", etched="usd_etched")[s["finish"]])
            out.append(dict(s, name=name, set=f"{card['set_code'].upper()} #{card['collector_number']}", price=self.money(float(usd)) if usd else "",
                            have="spare" if spare else "deck" if seen[name]["owned"] else "new"))
        return out

    def bracket(self, b):
        b = b or dict(number=0, why=[], explain=[], checked=False, changers=[])
        n = b["number"]
        return dict(number=n, label=brackets.SHORT.get(n, ""), group="Friendly" if n == 2 else brackets.GROUPS[n].split(": ")[-1], why=b["why"], explain=b["explain"], checked=b["checked"],
                    changers=len(b["changers"]), rules=brackets.RULES.get(n, []))

    def shown_combos(self, b, main):
        ids = {r["name"]: r["scryfall_id"] for r in main}
        return [dict(title=brackets.title(c), strong=c["strong"], grade=brackets.STRONG if c["strong"] else brackets.MILD, does=c["does"], needs=c["needs"],
                     how=c["how"].split("\n"), cards=[dict(id=ids[n], name=n) for n in c["cards"] if n in ids]) for c in (b or {}).get("combos", [])]

    def combos(self):
        """Look up the two-card combos of new or changed decks, if the owner said yes to that."""
        allowed = self.db.meta_get("player_stats") == "yes"
        return dict(allowed=allowed, done=allowed and brackets.look_up(brackets.of_decks(self.db.conn)))

    def rules(self):
        return dict(date=brackets.RULES_DATE, updated=brackets.updated(),
                    brackets=[dict(number=n, name=brackets.NAMES[n], rules=r) for n, r in brackets.RULES.items()],
                    changers=[{k: c[k] for k in ("id", "name", "fast", "owned", "free", "decks")}
                              for c in brackets.changer_list(self.db.conn)])

    def shown(self, name):
        """A card as the page shows it: your own free copy if you have one."""
        free = next((o["scryfall_id"] for o in self.db.printings_owned(name) if o["available"] > 0), None)
        return dict(name=name, id=free or (self.store.default_printing(name) or {}).get("id"))

    def jobs(self, deck_id, mine=None):
        """What Claude is busy with or found for this deck, with pictures."""
        out, names = {}, {r["card_name"] for r in self.store.deck_cards(deck_id)}
        for (d, key), job in list(JOBS.items()) if mine is None else [((deck_id, k), j) for k, j in mine.items()]:
            if d == deck_id:
                if job.get("picks"):
                    fits = {s["add"] for s in advisor.still_possible(self.db, deck_id, names, [dict(cut=key[5:], add=p["add"]) for p in job["picks"]])}
                    job = dict(job, picks=[p for p in job["picks"] if p["add"] in fits])
                    if not fits:
                        continue
                out[key] = dict(job, picks=[dict(p, **self.shown(p["add"])) for p in job["picks"]]) if job.get("picks") else dict(job)
        return out

    def weaker(self, deck_id, found, main):
        """For each lower bracket: what has to come out, the swaps found for it, and what is left to do after them."""
        saved, names, out = advisor.load_state(self.db, deck_id).get("results") or {}, {r["name"] for r in main}, []
        ids = {r["name"]: r["scryfall_id"] for r in main}
        for n, steps in ((found or {}).get("down") or {}).items():
            res = saved.get(f"down{n}")
            swaps = advisor.still_possible(self.db, deck_id, names, res["swaps"]) if res else []
            after = names - {s["cut"] for s in swaps} | {s["add"] for s in swaps}
            cards = [dict(name=r["name"], text=r["oracle_text"] or "", changer=bool(r["game_changer"])) for r in self.db.conn.execute(
                f"SELECT name, oracle_text, game_changer FROM scry.oracle_cards WHERE name IN ({','.join('?' * len(after))}) ORDER BY name", sorted(after))]
            known = (brackets.known_pairs(names) or []) + [c for c in (res or {}).get("pairs") or [] if isinstance(c, dict)]
            there = brackets.bracket(cards, known, names)[0] <= n
            out.append(dict(number=n, label=brackets.SHORT[n], steps=steps, asked=bool(res), left=[] if there else brackets.steps(cards, known, n),
                            swaps=self.shown_swaps(swaps, ids, advisor.load_state(self.db, deck_id).get("edhrec") or {})))
        return out

    def shown_swaps(self, swaps, ids, page):
        return [dict(cut=dict(id=ids[s["cut"]], name=s["cut"]), add=self.shown(s["add"]), why=s["why"], loss=s.get("loss") or "", seen=edhrec_paste.label(page, s["add"]),
                     short=s.get("short") or advisor_short(s["why"])) for s in swaps]

    def saved(self, deck_id, found, main):
        """The swaps Claude found (going down a bracket has its own list, in weaker)."""
        now, ids, page = (found or {}).get("number") or 2, {r["name"]: r["scryfall_id"] for r in main}, advisor.load_state(self.db, deck_id).get("edhrec") or {}
        return [dict(key=s["key"], label=f"Go up to {s['key']}" if int(s["key"]) > now else "Stronger, same bracket", fresh=s["fresh"], when=when(s["when"]),
                     plan=s["result"].get("plan") or "", swaps=self.shown_swaps(s["swaps"], ids, page))
                for s in advisor.saved_swaps(self.db, deck_id, now, main) if s["swaps"] and not s["key"].startswith("down")]

    def to_buy(self, deck_id, found, main):
        """Cards you don't own that Claude thinks would help this deck most, from the same answers as the swaps."""
        now, names, no = (found or {}).get("number") or 2, {r["name"] for r in main}, self.db.suggestion_feedback(deck_id)
        mine = set(analyser.ownership_map(self.db, deck_id))
        wished, out = {(self.store.card(w[0]) or {}).get("name") for w in edits.wishlist(self.db)}, {}
        for s in advisor.saved_swaps(self.db, deck_id, now, main):
            for x in s["result"].get("buy") or []:
                if x["add"] not in names | mine and no.get(x["add"]) != "not_for_deck" and x["add"] not in out:
                    c = self.store.default_printing(x["add"])
                    if c:
                        usd = CollectionStore.price_of(c, "nonfoil")
                        out[x["add"]] = dict(id=c["id"], name=x["add"], why=x["why"], price=self.money(usd) if usd else "", wished=x["add"] in wished)
        return list(out.values())

    def say(self, deck_id, found, main):
        """The type bar: what you told Claude about this deck, and which swaps it will look for."""
        now = (found or {}).get("number") or 2
        goal = said_about(self.db, deck_id, now, main)
        n = advisor.target_for(goal, now)
        return dict(note=advisor.load_state(self.db, deck_id).get("plan_note") or "",
                    label=f"Down to {brackets.SHORT[n]}" if n < now else f"Go up to {n}" if n > now else "Stronger, same bracket")

    def _cards(self, deck_id):
        rows = self.store.deck_cards(deck_id)
        names = sorted({r["card_name"] for r in rows})
        info = {r["name"]: dict(r) for r in self.db.conn.execute(
            f"SELECT * FROM scry.oracle_cards WHERE name IN ({','.join('?' * len(names))})", names)}
        for r in rows:
            i = info.get(r["card_name"]) or {}
            r.update(name=r["card_name"], qty=r["quantity"], cmc=float(i.get("cmc") or 0), cost=i.get("mana_cost") or "",
                     type_line=r["type_line"] or i.get("type_line"), text=i.get("oracle_text") or "",
                     changer=bool(i.get("game_changer")), oracle_id=i.get("oracle_id") or r["oracle_id"])
        return rows

    def deck(self, deck_id):
        info = self.db.deck(deck_id)
        if not info:
            return None
        rows = self._cards(deck_id)
        main = [r for r in rows if r["role"] in IN_DECK]
        groups = {}
        for r in sorted(rows, key=lambda r: (r["cmc"], r["name"])):
            title = {"commander": "Commander", "partner": "Commander", "sideboard": "Sideboard", "maybe": "Maybe",
                     "companion": "Companion"}.get(r["role"]) or front_type(r["type_line"])
            groups.setdefault(title, []).append(dict(
                id=r["scryfall_id"], name=r["name"], qty=r["qty"], price=self.money(r["price"]) if r["price"] else "",
                foil=r["finish"] in ("foil", "etched"), changer=r["changer"], missing=r["ownership"] == "missing",
                lead=r["role"] == "main" and edits.can_lead(r["type_line"], r["text"])))
        order = ["Commander", "Companion", "Creature", "Planeswalker", "Battle", "Instant", "Sorcery", "Artifact", "Enchantment",
                 "Other", "Land", "Sideboard", "Maybe"]
        found = brackets.of_decks(self.db.conn, deck_id).get(deck_id)
        leaders = [r for r in main if r["role"] in ("commander", "partner")]
        return dict(id=deck_id, name=info["name"], count=sum(r["qty"] for r in main),
                    uses=sum(r["qty"] for r in rows if r["collection_item_id"] and r["role"] != "maybe"),
                    value=self.money(sum(r["value"] for r in main)), art=self.art(leaders[0] if leaders else None),
                    colours=deckrules.colour_identity(*(r["color_identity"] for r in leaders)),
                    bracket=self.bracket(found), weaker=self.weaker(deck_id, found, main), saved=self.saved(deck_id, found, main), buy=self.to_buy(deck_id, found, main), say=self.say(deck_id, found, main), jobs=self.jobs(deck_id),
                    combos=self.shown_combos(found, main), edhrec=dict(link=edhrec_url([r["name"] for r in leaders]) if leaders else "", when=(advisor.load_state(self.db, deck_id).get("edhrec") or {}).get("when")),
                    leaders=[dict(id=r["scryfall_id"], name=r["name"]) for r in leaders],
                    groups=[dict(name=g, count=sum(c["qty"] for c in groups[g]), cards=groups[g]) for g in order if g in groups],
                    **stats(main))

    def test(self, deck_id):
        """Everything the Test page shows. The hands are shuffled on the page itself."""
        if not self.db.deck(deck_id):
            return None
        cards, leaders = playtest.read_deck(self.db, self.store, deck_id)
        kept, stamp, match = playtest.load(self.db, deck_id), advisor.list_stamp(coached(self.store, deck_id)), playtest.MATCHES.get(deck_id)
        out = dict(cards=[dict(id=c["id"], name=c["name"], land=c["land"]) for c in cards], ids={c["name"]: c["id"] for c in cards + leaders},
                   turns=playtest.COMBO_TURNS, total=playtest.OPPONENTS, forge=None, solo=None, ready=bool(playtest.forge_files()), playing=None, error="")
        for part in ("solo", "forge"):
            if kept.get(part):
                out[part] = dict(kept[part], fresh=kept[part]["stamp"] == stamp, when=when(kept[part]["when"]))
                out[part].pop("games" if part == "forge" else "stamp")
        if out["solo"]:
            out["solo"]["tips"] = [dict(icon=i, text=t) for i, t in playtest.tips(kept["solo"])]
        if match:
            out["error"] = match.error
            if not match.done:
                r = match.summary()
                out["playing"] = dict(total=match.total, **{k: r[k] for k in ("played", "won", "lost", "draws", "failed")})
        return out

    def tokens(self, deck_id):
        try:
            return dict(tokens=deck_tokens([r for r in self._cards(deck_id) if r["role"] in IN_DECK]))
        except (requests.RequestException, ValueError, KeyError) as e:
            print(f"Tokens: {e}")
            return dict(tokens=None)


def scryfall(ids):
    """Scryfall's documented collection request, 75 cards at a time. ids: [{'id': ...} or {'oracle_id': ...}]"""
    out = []
    for i in range(0, len(ids), 75):
        r = requests.post("https://api.scryfall.com/cards/collection", json=dict(identifiers=ids[i:i + 75]), headers=HEADERS, timeout=20)
        r.raise_for_status()
        out += r.json()["data"]
        time.sleep(0.1)  # Scryfall asks for a short pause between requests
    return out


def deck_tokens(cards):
    """[dict(name, pt, image, made_by)] - the tokens and emblems these cards make. Each card is looked up once and remembered."""
    with _token_lock:
        try:
            with open(TOKENS_PATH, encoding="utf-8") as f:
                known = json.load(f)
        except (OSError, ValueError):
            known = {}
        if "emblems" not in known:  # remembered before emblems were kept: look everything up once more
            known = dict(emblems=[])
        new = sorted({c["oracle_id"] for c in cards if c["oracle_id"]} - set(known))
        if new:
            parts = {o: [] for o in new}
            for c in scryfall([dict(oracle_id=o) for o in new]):
                oid = c.get("oracle_id") or (c.get("card_faces") or [{}])[0].get("oracle_id")
                parts[oid] = [p["id"] for p in c.get("all_parts") or [] if p["component"] == "token" or (p.get("type_line") or "").startswith("Emblem")]
            looks = {}
            for t in scryfall([dict(id=i) for i in sorted({i for p in parts.values() for i in p})]):
                face = t if "image_uris" in t else (t.get("card_faces") or [{}])[0]
                looks[t["id"]] = dict(key=t.get("oracle_id") or t["id"], name=t["name"], type=t.get("type_line") or "",
                                      pt=f"{t['power']}/{t['toughness']}" if t.get("power") else "",
                                      image=(face.get("image_uris") or {}).get("normal"))
            known.update({o: [looks[i] for i in p if i in looks] for o, p in parts.items()})
            with open(TOKENS_PATH + ".part", "w", encoding="utf-8") as f:
                json.dump(known, f)
            os.replace(TOKENS_PATH + ".part", TOKENS_PATH)
    out = {}
    for c in cards:
        for t in known.get(c["oracle_id"], []):
            made = out.setdefault(t["key"], dict(t, made_by=[]))["made_by"]
            if c["name"] not in made:
                made.append(c["name"])
    return sorted(out.values(), key=lambda t: (-len(t["made_by"]), t["name"]))


GUARD = {"X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer", "X-Frame-Options": "DENY",
         "Content-Security-Policy": "default-src 'self'; img-src 'self' https://*.scryfall.io; connect-src 'self' https://cards.scryfall.io; style-src 'self' 'unsafe-inline'; "
                                    "base-uri 'none'; form-action 'self'; frame-ancestors 'none'"}


def is_away(host):
    return bool(re.fullmatch(r"[a-z0-9-]+\.[a-z0-9-]+\.ts\.net", host or ""))


def allowed(client, host):
    """Only this PC, the home network (only by address, so a website can't reach in through a made-up name) and your own
    Tailscale, which hands its visitors over from this PC itself. This is not the lock: Handler.who() is."""
    name = re.sub(r":\d+$", "", host or "").strip("[]")
    try:
        if is_away(host):
            return ipaddress.ip_address(client).is_loopback
        return ipaddress.ip_address(client).is_private and (name == "localhost" or ipaddress.ip_address(name).is_private)
    except ValueError:
        return False


class Handler(SimpleHTTPRequestHandler):
    user_db = USER_DB_PATH
    timeout = 60  # a visitor that stops talking does not keep a line open
    server_version, sys_version = "Cards", ""

    def __init__(self, *a, **k):
        super().__init__(*a, directory=PAGES, **k)

    def log_message(self, *a):
        pass

    def end_headers(self):
        for k, v in GUARD.items():
            self.send_header(k, v)
        if not self.path.startswith("/img/"):
            self.send_header("Cache-Control", "no-cache")
        super().end_headers()

    def send(self, body, kind="application/json", status=200, **headers):
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        for k, v in headers.items():
            self.send_header(k.replace("_", "-"), v)
        self.end_headers()
        self.wfile.write(body)

    def on_this_pc(self):
        """Sitting at the PC itself. Tailscale's visitors also come from this PC's address, but by another name."""
        name = re.sub(r":\d+$", "", self.headers.get("Host") or "")
        return (ipaddress.ip_address(self.client_address[0]).is_loopback and name in ("localhost", "127.0.0.1")
                and not any(h.lower().startswith(("x-forwarded", "forwarded", "tailscale-")) for h in self.headers))

    def may_enter(self):
        found = re.search(r"(?:^|; )phone=([\w-]+)", self.headers.get("Cookie") or "")
        return self.on_this_pc() or phones.known(PHONES_PATH, found and found[1])

    def welcome(self):
        """Let in to the building at all? Tailscale marks visitors from the open internet (Funnel): never those."""
        return allowed(self.client_address[0], self.headers.get("Host")) and "Tailscale-Funnel-Request" not in self.headers

    def ask_phone(self):
        return self.send(b'{"error": "This phone is not connected yet."}', status=401)

    def phones(self, said):
        """The On my phone page, only for the PC itself."""
        if said.get("do") == "remove":
            phones.remove(PHONES_PATH, said.get("id"))
        elif said.get("do") == "code":
            phones.new_code()
        else:
            return None
        return dict(code=phones.current_code(), address=address(), away=bool(phones.away(PORT)),
                    phones=[dict(id=p["id"], name=p["name"], seen=time.strftime("%d %b", time.localtime(p["seen"]))) for p in phones.load(PHONES_PATH)])

    def join(self, said):
        key = phones.join(PHONES_PATH, said.get("code"), phones.kind(self.headers.get("User-Agent")))
        if not key:
            raise advisor.AdviceError("That number is wrong or too old. Get a new one on your PC.")
        safe = "; Secure" if is_away(self.headers.get("Host")) else ""
        self.send(b"{}", Set_Cookie=f"phone={key}; Path=/; Max-Age=34560000; HttpOnly; SameSite=Strict{safe}")

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        if not self.welcome():
            return self.send_error(403)
        path = self.path.split("?")[0]
        try:
            if path.startswith(("/api/", "/img/", "/qr")) and not self.may_enter():
                return self.ask_phone()
            if path == "/icon.png":
                with open(os.path.join(HERE, "web", "icon-192.png"), "rb") as f:
                    return self.send(f.read(), "image/png")
            if path == "/qr.png":
                return self.send(qr(f"{address()}/#/join/{phones.current_code()}"), "image/png") if self.on_this_pc() else self.send_error(403)
            if path == "/api/address":
                return self.send(json.dumps(address()).encode())
            m = re.fullmatch(r"/(img|api)/([\w-]+)(?:/(\d+))?", path)
            if not m:
                return super().do_GET()
            db = Decks(self.user_db)
            try:
                if m[1] == "img":
                    return self.picture(db, m[2])
                deck_id = int(m[3] or 0)
                ask = {k: v[0] for k, v in parse_qs(urlsplit(self.path).query).items()}
                make = dict(prices=lambda: dict(days=prices_age(), ready=True, job=JOBS.get(PRICES)), commanders=db.commanders, collection=lambda: db.collection(ask), download=lambda: db.download(ask), sets=db.sets, set=lambda: db.set(ask), find=lambda: db.find(ask), versions=lambda: db.versions(ask), trade=lambda: db.trade(ask), wishes=db.wishes, decks=db.list, combos=db.combos, rules=db.rules, deck=lambda: db.deck(deck_id), tokens=lambda: db.tokens(deck_id), test=lambda: db.test(deck_id), jobs=lambda: db.jobs(deck_id)).get(m[2])
                data = make and make()
            finally:
                db.close()
            if data is None:
                return self.send(b'{"error": "That deck is not here any more."}', status=404)
            self.send(json.dumps(data).encode())
        except ConnectionError:
            pass  # the phone went away
        except Exception:  # noqa: BLE001
            traceback.print_exc()
            self.send(b'{"error": "Something went wrong on the PC. Its window says what."}', status=500)

    def do_POST(self):
        """The buttons. Only from our own page: other websites open on this PC send a different Origin."""
        host, size = self.headers.get("Host"), self.headers.get("Content-Length") or ""
        if (not self.welcome() or self.headers.get("Origin") != f"http{'s' if is_away(host) else ''}://{host}"
                or self.headers.get("Content-Type") != "application/json" or not size.isdigit() or int(size) > MAX_SAID):
            self.close_connection = True
            if size.isdigit() and int(size) <= MAX_SAID:
                self.rfile.read(int(size))  # hanging up on unread words makes Windows drop our answer
            return self.send_error(403)
        try:
            said = json.loads(self.rfile.read(int(size)))
            m = re.fullmatch(r"/api/(\w+)/(\d+)", self.path)
            if m and m[1] == "join" and isinstance(said, dict):
                return self.join(said)
            if not self.may_enter():
                return self.ask_phone()
            if m and m[1] == "website":  # phones may look, and say which side is right; the key is for the PC itself
                data = sync.page(self.user_db, said) if isinstance(said, dict) and (self.on_this_pc() or said.get("do") in ("state", "keep", "now")) else None
            elif m and m[1] == "phones":
                data = self.phones(said) if isinstance(said, dict) and self.on_this_pc() else None
            else:
                data = act(self.user_db, m[1], int(m[2]), said) if m and isinstance(said, dict) else None
            if data is None:
                return self.send(b'{"error": "The page asked for something this version does not know. Reload it."}', status=404)
            self.send(json.dumps(data).encode())
        except ConnectionError:
            pass  # the phone went away
        except (advisor.AdviceError, UserDBError) as e:
            text = str(e)
            self.send(json.dumps(dict(error=text[:1].upper() + text[1:])).encode(), status=409)
        except (ValueError, KeyError, TypeError):
            traceback.print_exc()
            self.send(b'{"error": "That did not work, and nothing was changed. Reload the page and try again."}', status=400)
        except Exception:  # noqa: BLE001
            traceback.print_exc()
            self.send(b'{"error": "Something went wrong on the PC. Its window says what."}', status=500)

    def picture(self, db, card_id):
        """The picture already on this PC, or Scryfall's own address for it."""
        for folder in ("img_large", "img"):
            path = os.path.join(DATA, folder, card_id + ".jpg")
            if os.path.exists(path):
                with open(path, "rb") as f:
                    return self.send(f.read(), "image/jpeg", Cache_Control="max-age=604800")
        url = (db.store.card(card_id) or {}).get("image_normal")
        if not url:
            return self.send_error(404)
        self.send(b"", "text/plain", 302, Location=url)


def address():
    """Where the phone finds this PC: anywhere if that is set up, else on this Wi-Fi. (Connecting a UDP socket sends nothing; it only picks the network card.)"""
    if phones.away(PORT):
        return phones.away(PORT)
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("192.0.2.1", 9))
            ip = s.getsockname()[0]
        except OSError:
            ip = "127.0.0.1"
    return f"http://{ip}:{PORT}"


def qr(text):
    import cv2
    code = cv2.QRCodeEncoder.create().encode(text)
    code = cv2.resize(cv2.copyMakeBorder(code, 2, 2, 2, 2, cv2.BORDER_CONSTANT, value=255), None, fx=8, fy=8,
                      interpolation=cv2.INTER_NEAREST)
    return cv2.imencode(".png", code)[1].tobytes()


class Server(ThreadingHTTPServer):
    allow_reuse_address = False  # on Windows, reuse would let two copies run on one port
    daemon_threads = True


if __name__ == "__main__":
    here = f"http://localhost:{PORT}"
    show = sync.SITE if sync.state()["on"] else here  # one place for everything: the website, when this PC is matched with it
    quiet = "--no-browser" in sys.argv
    try:
        server = Server(("0.0.0.0", PORT), Handler)
    except OSError:
        print("The web app is already running. Opening it.")
        if not quiet:
            webbrowser.open(show)
        sys.exit()
    print(f"Your decks are open.\n\n  On this PC:     {here}\n  On your phone:  press 'On my phone' on that page\n\n"
          "Keep this window open while you use it. Close it to stop.")
    sync.start(Handler.user_db, website_asks)
    if not quiet:
        webbrowser.open(show)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
