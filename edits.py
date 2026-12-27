"""Changing your cards and decks by hand from the web pages (webapp.py at home, online.py on the website).

find / versions only look. cards / decks do what one press on the page asks; each checks that the page was not out of date."""
import hashlib
import io
import json
import re

import deckrules
import manabox_link
from collection import CollectionStore
from userdb import FINISHES, UserDBError

FOUND = 40  # cards shown for a search
UNDOS = 5  # hand edits per deck that can be taken back
WHY = "web edit"


def can_lead(type_line, text):
    """The same rule as deckbuilder.owned_commanders."""
    return bool(re.match(r"Legendary.*Creature", (type_line or "").split(" // ")[0])) or "can be your commander" in (text or "")


def find(db, store, words):
    """Cards whose name has all these words, the best known first: [dict(name, id, owned, free, lead)]"""
    words = [w for w in words[:100].split() if w][:8]
    if not words:
        return []
    like = " AND ".join(["name LIKE ? ESCAPE '\\'"] * len(words))
    rows = db.conn.execute(f"""SELECT name, type_line, oracle_text FROM scry.oracle_cards WHERE {like} AND name IN (SELECT name FROM scry.cards)
        ORDER BY name LIKE ? DESC, edhrec_rank IS NULL, edhrec_rank, name LIMIT ?""",
                           (*("%" + re.sub(r"([\\%_])", r"\\\1", w) + "%" for w in words), words[0] + "%", FOUND)).fetchall()
    out = []
    for r in rows:
        have = db.holdings(r["name"])
        out.append(dict(name=r["name"], id=store.default_printing(r["name"])["id"], owned=have["owned"], free=have["spare"],
                        lead=can_lead(r["type_line"], r["oracle_text"])))
    return out


def versions(db, store, name, money):
    """Every printing of a card, the plain one first: [dict(id, set, name, finishes=[[finish, price]], have = the finishes you own)]"""
    have = {}
    for r in db.printings_owned(name):
        have.setdefault(r["scryfall_id"], []).append(r["finish"])
    return [dict(id=c["id"], have=have.get(c["id"], []), set=f"{c['set_code'].upper()} #{c['collector_number']}", name=c["set_name"],
                 finishes=[[f, money(CollectionStore.price_of(c, f)) if CollectionStore.price_of(c, f) else ""] for f in CollectionStore.finishes_of(c) or ["nonfoil"]])
            for c in store.printings(name)[:150]]


def _count(n, low, high=999):
    if type(n) is not int or not low <= n <= high:
        raise ValueError("not a number of cards")
    return n


def _card(store, said):
    card = store.card(str(said.get("id")))
    if not card:
        raise UserDBError("that card is not in the card list")
    finish = said.get("finish") or "nonfoil"
    have = CollectionStore.finishes_of(card) or ["nonfoil"]
    if finish not in FINISHES:
        raise ValueError("not a finish")
    return card, finish if finish in have else have[0]


def cards(db, store, said):
    """Your collection: add a card, set how many you have, or add a ManaBox file (look first, then add)."""
    do = said.get("do")
    if do == "add":
        card, finish = _card(store, said)
        db.add_card(card["id"], card["name"], card["set_code"], card["collector_number"], finish=finish, quantity=_count(said.get("qty"), 1),
                    language=card["lang"] or "en", oracle_id=card["oracle_id"], market_price=CollectionStore.price_of(card, finish))
        return dict(name=card["name"])
    if do == "set":
        item, now = db.item(_count(said.get("item"), 1, 10**9)), _count(said.get("qty"), 0)
        if not item or item["quantity"] != said.get("was"):
            raise UserDBError("this page is old. Press Refresh first")
        db.set_quantity(item["id"], now)
        return dict(qty=now)
    if do in ("look", "file"):
        text = str(said.get("text") or "")
        mine = CollectionStore(db)
        rows = mine.parse_manabox(io.StringIO(text.lstrip("\ufeff"), newline=""))
        sure = [r for r in rows if r["status"] in ("id", "set")]
        if not sure:
            raise UserDBError("no cards found in that file. In ManaBox: export your collection as CSV")
        stamp = "web " + hashlib.sha1(text.encode()).hexdigest()[:12]
        before = bool(db.conn.execute("SELECT 1 FROM import_log WHERE details = ?", (stamp,)).fetchone())
        if do == "look":
            return dict(cards=sum(r["quantity"] for r in sure), before=before, unknown=[r["row"].get("name") or "?" for r in rows if r not in sure][:20])
        if before and said.get("again") is not True:
            raise UserDBError("you added this file before")
        return dict(added=mine.commit_import(sure, db.default_collection_id(), source_name=stamp)[0])
    return None


def binders(db, said):
    """Your binders (collections in the database): make, rename or remove one, or move cards. No card is ever lost, and cards stay in their decks."""
    do = said.get("do")
    if do == "new":
        return dict(id=db.create_collection(str(said.get("name") or ""), kind="binder"))
    if do == "rename":
        return dict(name=db.rename_collection(_count(said.get("id"), 1, 10**9), str(said.get("name") or "")))
    if do == "delete":  # its cards go to the main one
        binder = _count(said.get("id"), 1, 10**9)
        db.backup("before-binder")
        db.delete_collection(binder, "move", db.default_collection_id())
        return {}
    if do == "move":
        to, items = _count(said.get("to"), 1, 10**9), said["items"]
        if not isinstance(items, list) or not 0 < len(items) <= 20000:
            raise ValueError("not a list of cards")
        was = {i: db.item(_count(i, 1, 10**9)) for i in items}
        if None in was.values():
            raise UserDBError("this page is old. Press Refresh first")
        move = [i for i, r in was.items() if r["collection_id"] != to]
        if len(move) > 60:
            db.backup("before-move")
        lots, undo = db.move_items(move, to), {}
        for i in move:
            undo.setdefault(was[i]["collection_id"], []).append(i)
        # cards that joined the same card already there can't be told apart any more: no Undo then
        return dict(moved=sum(was[i]["quantity"] for i in move), undo=[dict(to=k, items=v) for k, v in undo.items()] if lots == move else [])
    return None


WISHES = 500  # different cards on a wishlist


def wishlist(db):
    """The cards you want: [[card id, finish, how many]], the newest last. Kept in meta, so sync.py and backups carry it along."""
    return json.loads(db.meta_get("wishlist") or "[]")


def wish(db, store, said):
    """Your wishlist: add a card, or set how many you want (0 takes it off)."""
    if said.get("do") not in ("add", "set"):
        return None
    adding = said["do"] == "add"
    card, finish = _card(store, said)
    n = _count(said.get("qty"), 1 if adding else 0)
    with db.transaction() as c:
        now = wishlist(db)
        old = next((w for w in now if w[:2] == [card["id"], finish]), None)
        if not adding and (not old or old[2] != said.get("was")):
            raise UserDBError("this page is old. Press Refresh first")
        if old:
            old[2] = min(999, old[2] + n) if adding else n
        elif len(now) >= WISHES:
            raise UserDBError(f"your wishlist is full: {WISHES} different cards is the most")
        else:
            now.append([card["id"], finish, n])
        db.meta_set("wishlist", json.dumps([w for w in now if w[2]]), _conn=c)
    return dict(finish=finish)


def _keep(db, deck_id):
    """Remember the deck as it is, for Undo. Returns what Undo must send back."""
    with db.transaction() as c:
        snap = db.snapshot_deck(deck_id, WHY, _conn=c)
        c.execute("""DELETE FROM deck_snapshots WHERE deck_id = ? AND reason = ? AND id NOT IN
                     (SELECT id FROM deck_snapshots WHERE deck_id = ? AND reason = ? ORDER BY id DESC LIMIT ?)""", (deck_id, WHY, deck_id, WHY, UNDOS))
    return snap


def _list(db, deck_id):
    return [tuple(r) for r in db.conn.execute("SELECT scryfall_id, card_name, quantity, finish, role FROM deck_cards WHERE deck_id = ? ORDER BY 1, 4, 5, 3", (deck_id,))]


def _stamp(db, deck_id):
    return hashlib.sha1(json.dumps(_list(db, deck_id)).encode()).hexdigest()


def new_deck(db, store, said):
    """A new deck, empty or from a pasted list. own: you have these cards, so the ones that are not in your collection join it."""
    name, text = " ".join(str(said.get("name") or "").split())[:60], str(said.get("list") or "")[:50000]
    if not name:
        raise UserDBError("give the deck a name first")
    link = manabox_link.deck_link(text)
    if link:
        try:
            rows = store.match_rows(manabox_link.fetch(link)[1])
        except manabox_link.LinkError:
            raise UserDBError("that ManaBox link can't be opened here. Copy the card list in ManaBox and paste that") from None
    else:
        rows = store.parse_decklist(text)
    known = [r for r in rows if r["card"]]
    if text.strip() and not known:
        raise UserDBError("no cards found in that list. Put one card on each line, like: 1 Sol Ring")
    if sum(r["quantity"] for r in known) > 1000:
        raise UserDBError("that list is too long for one deck")
    deck_id = store.create_deck(name)
    try:
        own = said.get("own") is True
        store.commit_import(deck_id, known, physical=own)
        if own:
            store.collect(deck_id)  # all or nothing by itself, and the last step
    except BaseException:
        db.delete_deck(deck_id)
        raise
    return dict(deck=deck_id, unknown=[r["name"] for r in rows if not r["card"]][:20])


def decks(db, store, deck_id, said):
    """One change in a deck. Returns dict(undo): send it back with do = "undo" to have the deck as it was."""
    do = said.get("do")
    if do == "new":
        return new_deck(db, store, said)
    if not db.deck(deck_id):
        raise UserDBError("that deck is not here any more")
    if do == "name":
        name = " ".join(str(said.get("name") or "").split())[:60]
        if not name:
            raise UserDBError("give the deck a name first")
        db.rename_deck(deck_id, name)
        return dict(name=name)
    if do == "undo":
        snap, _, stamp = str(said.get("undo")).partition(":")
        newest = db.conn.execute("SELECT MAX(id) FROM deck_snapshots WHERE deck_id = ?", (deck_id,)).fetchone()[0]
        if str(newest) != snap or stamp != _stamp(db, deck_id):
            raise UserDBError("the deck has changed since, so this can't be undone")
        db.restore_snapshot(newest)
        return dict(ok=True)
    main = [r for r in db.deck_cards(deck_id) if r["role"] in ("commander", "partner", "main")]
    if do in ("add", "lead"):
        card, finish = _card(store, said)
        info = db.conn.execute("SELECT type_line, oracle_text FROM scry.oracle_cards WHERE name = ?", (card["name"],)).fetchone() or (card["type_line"], "")
        here = [r for r in main if r["card_name"] == card["name"]]
        if do == "lead":
            if not can_lead(*info):
                raise UserDBError(f"{card['name']} can't be a commander")
            if any(r["role"] == "commander" for r in here):
                raise UserDBError(f"{card['name']} is the commander already")
            snap = _keep(db, deck_id)
            row = here[0]["id"] if here else store.add_card(deck_id, card, finish)
            db.set_role(row, "commander")  # the commander before it stays in the deck
        else:
            limit = deckrules.copy_limit(card["name"], info[0], info[1])
            if limit is not None and sum(r["quantity"] for r in here) >= limit:
                raise UserDBError(f"{card['name']} is in this deck already")
            snap = _keep(db, deck_id)
            store.add_card(deck_id, card, finish)
    elif do == "out":
        rows = [r for r in db.deck_cards(deck_id) if r["scryfall_id"] == said.get("id") and r["card_name"] == said.get("name")]
        if not rows:
            raise UserDBError("that card is not in the deck any more")
        snap, r = _keep(db, deck_id), min(rows, key=lambda r: (r["collection_item_id"] is not None, r["role"] in ("commander", "partner")))  # a copy you don't own goes first
        if r["quantity"] > 1:
            db.update_deck_card(r["id"], quantity=r["quantity"] - 1)
        else:
            db.remove_deck_card(r["id"])
    else:
        return None
    return dict(undo=f"{snap}:{_stamp(db, deck_id)}")
