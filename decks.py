"""Commander deck data layer, on top of userdb.UserDB (deck tables) and Scryfall's
cards.db (names, types, colour identity, legality, prices, images).

Ownership of a deck card (see also the `deck_card_ownership` SQL view):
  linked to a collection copy  -> 'exact' / 'different_finish' / 'different_printing'
  not linked, physically in the deck (scanned) but not in the Collection -> 'deck_only'
  not linked, not physical -> 'missing' (possibly owned, but every copy is used elsewhere)
Copies are only ever linked if they are free (not used by another deck)."""
import csv
import io
import json
import os
import re
import sqlite3
from datetime import datetime

import deckrules
from userdb import CARDS_DB_PATH, FINISHES, UserDBError

MATCH_ORDER = ("exact", "different_finish", "different_printing")
OWNERSHIP_LABELS = {
    "exact": "Owned - exact printing",
    "different_finish": "Owned - different finish",
    "different_printing": "Owned - different printing",
    "deck_only": "In deck, not in Collection",
    "available": "In Collection - not linked yet",
    "in_use": "Owned, but used in another deck",
    "missing": "Not owned",
}


def card_price(card, finish):
    if not card:
        return 0.0
    v = {"foil": card.get("usd_foil"), "etched": card.get("usd_etched")}.get(finish or "nonfoil") or card.get("usd")
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


# Sets of mostly odd versions (Secret Lair, The List, playtest frames, "Eternal" bonus sets), and crossover sets
# (Marvel, Fallout...) or old-frame reprints (tsr). Used only when a card has no plainer printing.
# shortcut: typed in by hand, a new crossover set counts as normal until it is added here.
ODD_SETS = {"plst", "mb1", "mb2", "mbc", "30a", "sld", "slz", "sld2", "sldc", "dbl", "unk", "sunf", "tle", "tmc", "hoc"}
CROSSOVERS = {"tsr", "40k", "who", "ltr", "ltc", "pip", "acr", "fin", "fic", "spm", "tla", "tmt", "hob", "msh", "msc", "trk", "trc"}


_TIERS = {}  # card list (file and time) -> its answer: every page opens the list anew, and reading all of it is slow on the website


def _set_tiers(conn):
    """{set: 0 normal, 1 crossover}. A real set or Commander deck has commons; bonus sheets of special versions don't."""
    path = next((r[2] for r in conn.execute("PRAGMA database_list") if r[1] == "scry"), "")
    key = (path, os.stat(path).st_mtime_ns) if path else conn
    tiers = _TIERS.get(key)
    if tiers is None:
        tiers = {r[0]: int(r[0] in CROSSOVERS) for r in conn.execute(  # NOT INDEXED: jumping around by set is slower than one read
            """SELECT set_code FROM scry.cards NOT INDEXED WHERE rarity = 'common' AND NOT promo AND type_line NOT LIKE 'Basic%'
               GROUP BY set_code HAVING COUNT(DISTINCT name) >= 12""") if r[0] not in ODD_SETS}
        _TIERS.clear()
        _TIERS[key] = tiers
    return tiers


def named(conn, name, faces=True):
    """Every printing with this name; faces: the front of a two-sided card will do. The exact name first: only that can use the index."""
    tries = [("name = ?", (name,)), ("name = ? COLLATE NOCASE", (name,))]
    if faces and " // " not in name:
        tries = [tries[0], ("name >= ? AND name < ?", (name + " // ", name + " //!")), tries[1], ("name LIKE ?", (name + " // %",))]
    for where, args in tries:
        rows = conn.execute(f"SELECT * FROM scry.cards WHERE {where}", args).fetchall()
        if rows:
            return rows
    return []


def plain_first(conn, rows):
    """Printings of one card (dicts), the plain base version first: English, newest normal set, lowest number in it
    (borderless, showcase and other special versions are numbered after the normal ones). conn: has cards.db as scry."""
    tiers, out = _set_tiers(conn), {}
    for r in rows:  # some sets add special versions months later
        out[r["set_code"]] = min(out.get(r["set_code"], "9"), r["released_at"] or "9")
    number = lambda r: int(re.sub(r"\D", "", r["collector_number"] or "") or 0)  # noqa: E731
    rows = sorted(rows, key=lambda r: (r["set_code"], number(r)))
    rows.sort(key=lambda r: out[r["set_code"]], reverse=True)
    return sorted(rows, key=lambda r: (r["lang"] != "en", bool(r["promo"]), tiers.get(r["set_code"], 2),
                                       "nonfoil" not in (r["finishes"] or "").split(","), r["usd"] is None))


class DeckStore:
    def __init__(self, userdb, cards_db_path=CARDS_DB_PATH):
        self.udb = userdb
        self.conn = userdb.conn
        userdb.attach_cards_db(cards_db_path)

    # ---- card data -------------------------------------------------------------

    def card(self, scryfall_id):
        if not scryfall_id:
            return None
        r = self.conn.execute("SELECT * FROM scry.cards WHERE id = ?", (scryfall_id,)).fetchone()
        return dict(r) if r else None

    def printings(self, name):
        """All paper printings of a card, the plain base version first."""
        return plain_first(self.conn, [dict(r) for r in named(self.conn, name, faces=False)])

    def default_printing(self, name):
        p = plain_first(self.conn, [dict(r) for r in named(self.conn, name)])
        return p[0] if p else None

    # ---- decks -------------------------------------------------------------------

    def create_deck(self, name, format="commander"):
        name = (name or "").strip()
        if not name:
            raise ValueError("a deck needs a name")
        return self.udb.create_deck(name, format)

    def deck_list(self):
        """Every deck with commander, counts, value and ownership - for the Decks screen."""
        decks = self.udb.decks()
        own = {}
        for r in self.conn.execute("""SELECT deck_id, ownership, SUM(quantity) FROM deck_card_ownership
                                      WHERE role IN ('commander', 'partner', 'main') GROUP BY deck_id, ownership"""):
            own.setdefault(r[0], {})[r[1]] = r[2]
        values = {r[0]: r[1] for r in self.conn.execute(
            """SELECT dc.deck_id, SUM(dc.quantity * CAST(COALESCE(
                    CASE dc.finish WHEN 'foil' THEN s.usd_foil WHEN 'etched' THEN s.usd_etched END, s.usd, 0) AS REAL))
               FROM deck_cards dc LEFT JOIN scry.cards s ON s.id = dc.scryfall_id
               WHERE dc.role IN ('commander', 'partner', 'main') GROUP BY dc.deck_id""")}
        for d in decks:
            o = own.get(d["deck_id"], {})
            d["owned"] = sum(o.get(k, 0) for k in MATCH_ORDER) + o.get("deck_only", 0)
            d["missing"] = o.get("missing", 0)
            d["value"] = values.get(d["deck_id"], 0.0) or 0.0
            c = self.card(d.get("commander_scryfall_id"))
            d["commander_image"] = c and c.get("image_small")
        return decks

    def deck_cards(self, deck_id):
        """Deck cards joined with card data and ownership. Each row gets: card (dict),
        price, value, group, ownership ('exact'...'missing'), owned_info."""
        rows = [dict(r) for r in self.conn.execute(
            """SELECT dc.*, o.ownership, s.type_line, s.color_identity, s.legal_commander, s.set_code, s.set_name,
                      s.collector_number, s.rarity, s.image_small, s.image_normal, s.finishes AS available_finishes,
                      s.usd, s.usd_foil, s.usd_etched
               FROM deck_cards dc JOIN deck_card_ownership o ON o.deck_card_id = dc.id
               LEFT JOIN scry.cards s ON s.id = dc.scryfall_id
               WHERE dc.deck_id = ? ORDER BY dc.card_name COLLATE NOCASE""", (deck_id,))]
        missing = {r["card_name"] for r in rows if r["ownership"] == "missing"}
        lots = self._lots_by_name(missing)
        elsewhere = self._used_by_other_decks(missing, deck_id)
        for r in rows:
            r["price"] = card_price(r, r["finish"])
            r["value"] = r["price"] * r["quantity"]
            r["group"] = deckrules.group_of(r["type_line"], r["role"])
            if r["ownership"] == "missing":
                mine = lots.get(r["card_name"].lower(), [])
                if any(l["available"] > 0 for l in mine):
                    r["ownership"] = "available"
                elif r["card_name"].lower() in elsewhere:
                    r["ownership"] = "in_use"  # owned, but the copies are in other decks
                # else: every copy is already used by this deck -> still 'missing' for this row
        return rows

    def _lots_by_name(self, names):
        out = {}
        if not names:
            return out
        q = ",".join("?" * len(names))
        for r in self.conn.execute(
                f"""SELECT a.*, ci.condition, ci.language, c.name AS collection_name
                    FROM collection_item_availability a JOIN collection_items ci ON ci.id = a.collection_item_id
                    JOIN collections c ON c.id = ci.collection_id
                    WHERE a.card_name COLLATE NOCASE IN ({q}) AND a.quantity > 0""", list(names)):
            out.setdefault(r["card_name"].lower(), []).append(dict(r))
        return out

    def _used_by_other_decks(self, names, deck_id):
        if not names:
            return set()
        q = ",".join("?" * len(names))
        return {r[0].lower() for r in self.conn.execute(
            f"""SELECT DISTINCT ci.card_name FROM deck_cards dc JOIN collection_items ci ON ci.id = dc.collection_item_id
                WHERE dc.deck_id != ? AND ci.card_name COLLATE NOCASE IN ({q})""", [deck_id, *names])}

    def copies(self, card_name):
        """Every collection copy of a card: owned, free, and which decks use them."""
        lots = self._lots_by_name({card_name}).get(card_name.lower(), [])
        for l in lots:
            l["used_in"] = [dict(r) for r in self.conn.execute(
                """SELECT d.id AS deck_id, d.name, SUM(dc.quantity) AS copies FROM deck_cards dc
                   JOIN decks d ON d.id = dc.deck_id WHERE dc.collection_item_id = ? GROUP BY d.id""",
                (l["collection_item_id"],))]
        return lots

    def summary(self, deck_id, rows=None):
        rows = rows if rows is not None else self.deck_cards(deck_id)
        main = [r for r in rows if r["role"] in ("commander", "partner", "main")]
        info = self.udb.deck(deck_id) or {}
        commanders = [r for r in main if r["role"] in ("commander", "partner")]
        identity = deckrules.colour_identity(*(r["color_identity"] for r in commanders))
        counts = {k: 0 for k in OWNERSHIP_LABELS}
        for r in main:
            counts[r["ownership"]] += r["quantity"]
        owned = sum(counts[k] for k in MATCH_ORDER) + counts["deck_only"]
        top = sorted(main, key=lambda r: -r["price"])[:5]
        return dict(
            name=info.get("name"), format=info.get("format"), updated_at=info.get("updated_at"),
            count=sum(r["quantity"] for r in main), unique=len({r["card_name"] for r in main}),
            value=sum(r["value"] for r in main), identity=identity, commanders=commanders,
            ownership=counts, owned=owned, missing=sum(r["quantity"] for r in main) - owned,
            exact=counts["exact"], different=counts["different_finish"] + counts["different_printing"],
            top=top, warnings=deckrules.warnings(main, identity, has_commander=bool(commanders)))

    # ---- adding / editing ------------------------------------------------------------

    def add_card(self, deck_id, card, finish="nonfoil", quantity=1, role="main", physical=False, source="manual",
                 allocate=True):
        """Add a printing to a deck (merging with an identical row), then link free
        collection copies if there are any. Returns the deck-card id."""
        if finish not in FINISHES:
            finish = "nonfoil"
        if role in ("commander", "partner"):
            dc = self.udb.set_commander(deck_id, card["name"], card["id"], partner=role == "partner", finish=finish,
                                        oracle_id=card.get("oracle_id"), physical=physical, source=source)
        else:
            same = self.conn.execute(
                """SELECT id, quantity FROM deck_cards WHERE deck_id = ? AND scryfall_id = ? AND finish IS ?
                   AND role = ? AND physical = ? AND collection_item_id IS NULL""",
                (deck_id, card["id"], finish, role, 1 if physical else 0)).fetchone()
            if same:
                dc = same["id"]
                self.udb.update_deck_card(dc, quantity=same["quantity"] + quantity)
            else:
                dc = self.udb.add_deck_card(deck_id, card["name"], quantity=quantity, role=role, scryfall_id=card["id"],
                                            finish=finish, oracle_id=card.get("oracle_id"), physical=physical,
                                            source=source)
        if allocate:
            self.allocate(deck_id, [dc])
        return dc

    def allocate(self, deck_id, deck_card_ids=None):
        """Link not-yet-linked deck cards to FREE collection copies of the same card:
        same printing + finish first, then same printing, then any printing. Never takes
        copies used by other decks. Splits a row when only some copies are free.
        Returns the number of copies linked."""
        linked = 0
        with self.udb.transaction() as c:
            sql = "SELECT * FROM deck_cards WHERE deck_id = ? AND collection_item_id IS NULL"
            args = [deck_id]
            if deck_card_ids is not None:
                if not deck_card_ids:
                    return 0
                sql += f" AND id IN ({','.join('?' * len(deck_card_ids))})"
                args += list(deck_card_ids)
            queue = [dict(r) for r in c.execute(sql + " ORDER BY id", args)]
            while queue:
                dc = queue.pop(0)
                lot = self._best_free_lot(c, dc)
                if lot is None:
                    continue
                take = min(dc["quantity"], lot["available"])
                if take < dc["quantity"]:  # split: this row gets the free copies, a new row waits for more
                    c.execute("UPDATE deck_cards SET quantity = ? WHERE id = ?", (take, dc["id"]))
                    rest = c.execute(
                        """INSERT INTO deck_cards (deck_id, card_name, oracle_id, scryfall_id, quantity, finish, role,
                                                   physical, source)
                           SELECT deck_id, card_name, oracle_id, scryfall_id, ?, finish, 'main', physical, source
                           FROM deck_cards WHERE id = ?""", (dc["quantity"] - take, dc["id"])).lastrowid
                    queue.insert(0, dict(dc, id=rest, quantity=dc["quantity"] - take, role="main"))
                c.execute("UPDATE deck_cards SET collection_item_id = ? WHERE id = ?", (lot["id"], dc["id"]))
                linked += take
        return linked

    @staticmethod
    def _best_free_lot(c, dc):
        rows = c.execute(
            """SELECT ci.id, ci.scryfall_id, ci.finish, c.is_default,
                      ci.quantity - COALESCE((SELECT SUM(quantity) FROM deck_cards WHERE collection_item_id = ci.id), 0)
                      AS available
               FROM collection_items ci JOIN collections c ON c.id = ci.collection_id
               WHERE ci.card_name = ? COLLATE NOCASE AND ci.quantity > 0""", (dc["card_name"],)).fetchall()
        free = [dict(r) for r in rows if r["available"] > 0]
        if not free:
            return None

        def rank(l):
            same_print = l["scryfall_id"] == dc["scryfall_id"]
            same_finish = dc["finish"] is None or l["finish"] == dc["finish"]
            return (0 if same_print and same_finish else 1 if same_print else 2, -l["is_default"], l["id"])
        return min(free, key=rank)

    def link(self, deck_card_id, collection_item_id):
        self.udb.allocate(deck_card_id, collection_item_id)

    def unlink(self, deck_card_id):
        self.udb.update_deck_card(deck_card_id, unlink=True)

    def change_printing(self, deck_card_id, card, finish=None):
        dc = self.udb.deck_card(deck_card_id)
        f = finish or dc["finish"] or "nonfoil"
        if f not in (card.get("finishes") or "nonfoil").split(","):
            f = (card.get("finishes") or "nonfoil").split(",")[0]
        self.udb.update_deck_card(deck_card_id, scryfall_id=card["id"], card_name=card["name"], finish=f,
                                  oracle_id=card.get("oracle_id"))
        self.allocate(dc["deck_id"], [deck_card_id])

    def change_finish(self, deck_card_id, finish):
        dc = self.udb.deck_card(deck_card_id)
        self.udb.update_deck_card(deck_card_id, finish=finish)
        self.allocate(dc["deck_id"], [deck_card_id])

    def duplicate(self, deck_id, name):
        """Copy the list; ownership is recalculated from FREE copies only."""
        new = self.udb.duplicate_deck(deck_id, name)
        self.allocate(new)
        return new

    # ---- finishing a deck scan ---------------------------------------------------------

    def finish_scan(self, deck_id, entries):
        """Put scanned cards ({id, finish}) into the deck as physical cards and link
        free collection copies. The scanned commander card fills the commander slot
        instead of being added twice. Returns dict(added, linked, not_in_collection=[deck
        card ids with no copy in the Collection], in_use=[ids owned but used elsewhere])."""
        groups = {}
        for e in entries:
            key = (e["id"], e.get("finish") or "nonfoil")
            groups[key] = groups.get(key, 0) + 1
        touched, added = [], 0
        commanders = {r["card_name"].lower(): dict(r) for r in self.conn.execute(
            "SELECT * FROM deck_cards WHERE deck_id = ? AND role IN ('commander', 'partner')", (deck_id,))}
        for (sid, finish), n in groups.items():
            card = self.card(sid)
            if card is None:
                continue
            cmd = commanders.get(card["name"].lower())
            if cmd is not None and not cmd["physical"]:
                self.udb.update_deck_card(cmd["id"], scryfall_id=sid, finish=finish, physical=True,
                                          oracle_id=card.get("oracle_id"))
                cmd["physical"] = 1
                touched.append(cmd["id"])
                n -= 1
                added += 1
            if n <= 0:
                continue
            touched.append(self.add_card(deck_id, card, finish, quantity=n, physical=True, source="scan",
                                         allocate=False))
            added += n
        linked = self.allocate(deck_id)
        rows = [dict(r) for r in self.conn.execute(
            "SELECT * FROM deck_cards WHERE deck_id = ? AND physical = 1 AND collection_item_id IS NULL", (deck_id,))]
        owned_names = self._lots_by_name({r["card_name"] for r in rows})
        not_in, in_use = [], []
        for r in rows:
            (in_use if owned_names.get(r["card_name"].lower()) else not_in).append(r["id"])
        return dict(added=added, linked=linked, not_in_collection=not_in, in_use=in_use)

    # ---- checking a deck against the real cards ------------------------------------------

    def compare_scan(self, deck_id, entries):
        """How a rescan of the whole deck differs from the app's list, by card name (another
        printing is not a difference). Changes nothing. Each change has have / now (copies in the
        app / scanned) and decks = [(id, name)] it may have been moved from: other decks that list
        it when you don't own enough free copies."""
        scans, cards, have, leaders = {}, {}, {}, {}
        for e in entries:
            card = self.card(e["id"])
            if card:
                key = card["name"].lower()
                cards[key] = card
                scans.setdefault(key, []).append((e["id"], e.get("finish") or "nonfoil"))
        rows = [r for r in self.deck_cards(deck_id) if r["role"] in ("commander", "partner", "main")]
        for r in rows:
            key = r["card_name"].lower()
            if r["role"] == "main":
                have[key] = have.get(key, 0) + r["quantity"]
                cards.setdefault(key, dict(r, name=r["card_name"], id=r["scryfall_id"]))
            else:
                leaders[key] = r["card_name"]
        changes = []
        for key in sorted((set(scans) | set(have)) - set(leaders)):
            n, now, card, decks = have.get(key, 0), len(scans.get(key, [])), cards[key], []
            if n == now:
                continue
            if now > n and deckrules.copy_limit(card["name"], card.get("type_line")) is not None:
                free = sum(l["available"] for l in self._lots_by_name({key}).get(key, []))
                if free < now - n:
                    decks = [(r[0], r[1]) for r in self.conn.execute(
                        """SELECT DISTINCT d.id, d.name FROM deck_cards dc JOIN decks d ON d.id = dc.deck_id
                           WHERE dc.card_name = ? COLLATE NOCASE AND dc.role = 'main' AND d.id != ?
                           ORDER BY d.name COLLATE NOCASE""", (card["name"], deck_id))]
            changes.append(dict(name=card["name"], have=n, now=now, scans=scans.get(key, []), decks=decks,
                                scryfall_id=card["id"], image_small=card.get("image_small"),
                                image_normal=card.get("image_normal")))
        return dict(changes=changes, count=sum(r["quantity"] for r in rows),
                    matched=sum(min(n, len(scans.get(k, []))) for k, n in have.items()) + len(set(leaders) & set(scans)),
                    commander_missing=[n for k, n in leaders.items() if k not in scans])

    @staticmethod
    def _take_out(c, deck_id, name, n, scanned=()):
        """Take n copies out of a deck's main cards, printings you didn't scan first."""
        rows = [dict(r) for r in c.execute("SELECT * FROM deck_cards WHERE deck_id = ? AND role = 'main' AND card_name = ? "
                                           "COLLATE NOCASE", (deck_id, name))]
        if sum(r["quantity"] for r in rows) < n:
            raise ValueError(f"there aren't {n} copies of {name} to take out")
        for r in sorted(rows, key=lambda r: (r["scryfall_id"] in scanned, r["id"])):
            k = min(n, r["quantity"])
            if k == r["quantity"]:
                c.execute("DELETE FROM deck_cards WHERE id = ?", (r["id"],))
            elif k:
                c.execute("UPDATE deck_cards SET quantity = quantity - ? WHERE id = ?", (k, r["id"]))
            n -= k

    def apply_check(self, deck_id, changes):
        """Make the changes you agreed with (from compare_scan, plus from_deck = the deck a card was
        moved out of, or None) in one transaction, with a snapshot of every deck it touches.
        Collection cards are never removed. Returns the added deck cards you own no free copy of."""
        with self.udb.transaction() as c:
            touched = [deck_id, *sorted({ch["from_deck"] for ch in changes if ch.get("from_deck")})]
            snaps = [self.udb.snapshot_deck(d, "before checking the deck", _conn=c) for d in touched]
            known = {r[0] for r in c.execute("SELECT scryfall_id FROM deck_cards WHERE deck_id = ?", (deck_id,))}
            for ch in changes:
                extra = ch["now"] - ch["have"]
                if extra < 0:
                    self._take_out(c, deck_id, ch["name"], -extra, {s[0] for s in ch["scans"]})
                    continue
                if ch.get("from_deck"):
                    self._take_out(c, ch["from_deck"], ch["name"], extra)
                new = sorted(ch["scans"], key=lambda s: s[0] in known)[:extra]
                for sid, finish in dict.fromkeys(new):
                    self.udb.add_deck_card(deck_id, ch["name"], quantity=new.count((sid, finish)), scryfall_id=sid,
                                           finish=finish, oracle_id=(self.card(sid) or {}).get("oracle_id"),
                                           physical=True, source="scan", _conn=c)
            ids = [self.udb.log_applied(d, None, s, [], _conn=c) for d, s in zip(touched, snaps)]
            for i in ids:  # undoing one of them undoes them all, so a moved card is never in two decks or none
                self.udb.meta_set(f"undo_with:{i}", json.dumps(ids), _conn=c)
        self.allocate(deck_id)
        names = {ch["name"] for ch in changes if ch["now"] > ch["have"]}
        return [r["id"] for r in self.conn.execute("SELECT id, card_name FROM deck_cards WHERE deck_id = ? AND physical = 1 "
                                                   "AND collection_item_id IS NULL", (deck_id,)) if r["card_name"] in names]

    def add_to_collection(self, deck_card_ids, collection_id=None):
        """Add these (physical, unlinked) deck cards to the Collection and link them to
        the new copies - in one transaction. Returns copies added."""
        n = 0
        with self.udb.transaction() as c:
            for dc_id in deck_card_ids:
                dc = c.execute("SELECT * FROM deck_cards WHERE id = ? AND collection_item_id IS NULL",
                               (dc_id,)).fetchone()
                if dc is None:
                    continue
                card = self.card(dc["scryfall_id"]) or {}
                lot = self.udb.add_card(dc["scryfall_id"], dc["card_name"], card.get("set_code") or "?",
                                        card.get("collector_number") or "?", finish=dc["finish"] or "nonfoil",
                                        quantity=dc["quantity"], collection_id=collection_id,
                                        language=card.get("lang") or "en", oracle_id=card.get("oracle_id"),
                                        market_price=card_price(card, dc["finish"]) or None, _conn=c)
                c.execute("UPDATE deck_cards SET collection_item_id = ? WHERE id = ?", (lot, dc_id))
                n += dc["quantity"]
            if n:
                self.udb.log_import("deck_scan", collection_id or self.udb.default_collection_id(), n, _conn=c)
        return n

    def collect(self, deck_id, collection_id=None, everything=False):
        """Put the deck's cards you really have (physical) in the Collection: free copies you already own
        are linked first, only the rest are added. everything=True: you have the whole deck (not its
        maybeboard). Returns copies added."""
        if everything:
            with self.udb.transaction() as c:
                c.execute("UPDATE deck_cards SET physical = 1 WHERE deck_id = ? AND role != 'maybe' "
                          "AND collection_item_id IS NULL", (deck_id,))
        self.allocate(deck_id)
        ids = [r[0] for r in self.conn.execute("SELECT id FROM deck_cards WHERE deck_id = ? AND physical = 1 "
                                               "AND collection_item_id IS NULL", (deck_id,))]
        return self.add_to_collection(ids, collection_id)

    def _backup(self, reason):
        try:
            self.udb.backup(reason)
        except (OSError, sqlite3.Error) as e:
            raise UserDBError(f"Nothing changed - couldn't make a safety backup first ({e})") from e

    def take_apart(self, deck_id, collection_id=None):
        """The real deck was taken apart: its cards stay in (or join) the Collection as free copies and
        the deck goes. Returns copies added to the Collection."""
        self._backup("before-taking-deck-apart")
        n = self.collect(deck_id, collection_id)
        self.udb.delete_deck(deck_id)
        return n

    def delete_with_cards(self, deck_id):
        """Delete a deck and take the copies it was using out of the Collection. Other copies, and
        copies in other decks, stay. Returns copies removed."""
        self._backup("before-deleting-deck")
        with self.udb.transaction() as c:
            used = c.execute("SELECT collection_item_id, SUM(quantity) FROM deck_cards WHERE deck_id = ? AND role != 'maybe' "
                             "AND collection_item_id IS NOT NULL GROUP BY collection_item_id", (deck_id,)).fetchall()
            c.execute("DELETE FROM decks WHERE id = ?", (deck_id,))
            for lot, n in used:
                c.execute("UPDATE collection_items SET quantity = MAX(quantity - ?, 0) WHERE id = ?", (n, lot))
        return sum(n for _, n in used)

    # ---- import / export -------------------------------------------------------------------

    LINE = re.compile(r"^\s*(?:(\d+)\s*x?\s+)?(.+?)(?:\s+\(([A-Za-z0-9]{2,6})\)(?:\s+([0-9A-Za-z★\-]+))?)?"
                      r"(?:\s+\*(F|E|CMDR)\*)*(?:\s+\[[^\]]*\])?(?:\s+\^[^^]*\^)?\s*$")
    SECTIONS = {"commander": "commander", "commanders": "commander", "deck": "main", "main": "main",
                "mainboard": "main", "main deck": "main", "sideboard": "sideboard", "maybeboard": "maybe",
                "maybe": "maybe", "companion": "companion", "considering": "maybe"}
    SECTIONS.update(dict.fromkeys(("creature", "creatures", "artifact", "artifacts", "instant", "instants", "sorcery",
                                   "sorceries", "enchantment", "enchantments", "planeswalker", "planeswalkers",
                                   "battle", "battles", "land", "lands"), "main"))

    def parse_decklist(self, text):
        """Read a decklist: plain ('1 Sol Ring'), Moxfield/Archidekt/ManaBox text
        ('1x Sol Ring (C21) 263 *F*', section headers like 'Commander' or '// Sideboard',
        '*CMDR*' markers) or a CSV export with Name/Quantity/Set/Collector number columns.
        Nothing is written. Each row: dict(name, quantity, role, finish, status, card, note)
        with status 'set' (set + number matched), 'id', 'name' (newest printing used) or 'none'."""
        text = text.lstrip("﻿")
        first = text.splitlines()[0] if text.strip() else ""
        if "," in first and "name" in first.lower():
            return self._parse_csv(text)
        out, role = [], "main"
        for raw in text.splitlines():
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            head = re.sub(r"\s*\(\d+\)$", "", line.strip("/ :")).lower()  # 'Creatures (25)'
            boxed = re.fullmatch(r"\[([^\]]*)\]", head)  # '[CREATURES]': no card name looks like this
            head = boxed.group(1).strip(" :") if boxed else head
            if boxed or head in self.SECTIONS:
                role = self.SECTIONS.get(head, "main")
                continue
            if line.startswith("//"):
                continue
            m = self.LINE.match(line)
            if not m:
                continue
            qty, name, set_code, number, mark = m.group(1), m.group(2).strip(), m.group(3), m.group(4), m.group(5)
            r = dict(name=name, quantity=int(qty or 1), role=role, finish="nonfoil", set_code=set_code,
                     number=number, scryfall_id=None)
            if "*F*" in line:
                r["finish"] = "foil"
            if "*E*" in line:
                r["finish"] = "etched"
            if "*CMDR*" in line or "^Commander^" in line or "[Commander" in line:
                r["role"] = "commander"
            out.append(self._match(r))
        return self._assign_partner(out)

    def _parse_csv(self, text):
        out = []
        for row in csv.DictReader(io.StringIO(text)):
            r = {(k or "").strip().lower(): (v or "").strip() for k, v in row.items()}
            name = r.get("name") or r.get("card name") or r.get("card")
            if not name:
                continue
            try:
                qty = int(float(r.get("quantity") or r.get("count") or r.get("qty") or 1))
            except ValueError:
                qty = 1
            foil = (r.get("foil") or r.get("finish") or "").lower()
            out.append(self._match(dict(
                name=name, quantity=max(1, qty), role="commander" if "commander" in (r.get("board") or r.get("category")
                                                                                 or "").lower() else "main",
                finish="foil" if foil in ("foil", "true", "yes", "1") else ("etched" if foil == "etched" else "nonfoil"),
                set_code=r.get("set code") or r.get("edition") or r.get("set"),
                number=r.get("collector number") or r.get("collector_number") or r.get("number"),
                scryfall_id=r.get("scryfall id") or r.get("scryfall_id"))))
        return self._assign_partner(out)

    def match_rows(self, rows):
        """Rows read from a deck link, matched like parse_decklist does. Nothing is written."""
        return self._assign_partner([self._match(r) for r in rows])

    def _match(self, r):
        card = None
        if r.get("scryfall_id"):
            card = self.card(r["scryfall_id"])
            r["status"] = "id" if card else None
        if card is None and r.get("set_code") and r.get("number"):
            row = self.conn.execute("SELECT * FROM scry.cards WHERE set_code = ? AND collector_number = ? LIMIT 1",
                                    (r["set_code"].lower(), r["number"])).fetchone()
            card = dict(row) if row else None
            r["status"] = "set" if card else None
        if card is None:
            card = self.default_printing(r["name"])
            r["status"] = "name" if card else "none"
        r["card"] = card
        r["note"] = "printing guessed (newest)" if r["status"] == "name" and r.get("set_code") else ""
        if card and r["finish"] not in (card.get("finishes") or "nonfoil").split(","):
            r["finish"] = (card.get("finishes") or "nonfoil").split(",")[0]
        return r

    @staticmethod
    def _assign_partner(rows):
        n = 0
        for r in rows:
            if r["role"] == "commander":
                n += 1
                if n == 2:
                    r["role"] = "partner"
                elif n > 2:
                    r["role"] = "main"
        return rows

    def commit_import(self, deck_id, parsed, physical=False):
        """Add the matched rows of a parsed decklist to a deck, then link free collection
        copies. Rows that didn't match are skipped. physical=True: you have these cards (see
        collect). Returns cards added."""
        n = 0
        for r in parsed:
            if r["card"] is None or r["role"] not in ("commander", "partner", "companion", "main", "sideboard",
                                                       "maybe"):
                continue
            self.add_card(deck_id, r["card"], r["finish"], quantity=1 if r["role"] in ("commander", "partner")
                          else r["quantity"], role=r["role"], source="import", allocate=False,
                          physical=physical and r["role"] != "maybe")
            n += r["quantity"]
        self.allocate(deck_id)
        return n

    def export(self, deck_id, folder):
        """Write the deck as a decklist (commander first) and a ManaBox-style CSV."""
        rows = self.deck_cards(deck_id)
        info = self.udb.deck(deck_id)
        os.makedirs(folder, exist_ok=True)
        safe = re.sub(r"[^A-Za-z0-9_-]+", "_", info["name"]).strip("_") or "deck"
        stamp = datetime.now().strftime("%Y-%m-%d_%H%M")
        txt, csv_path = os.path.join(folder, f"{safe}_{stamp}.txt"), os.path.join(folder, f"{safe}_{stamp}.csv")
        order = {"commander": 0, "partner": 1, "companion": 2, "main": 3, "sideboard": 4, "maybe": 5}
        rows.sort(key=lambda r: (order.get(r["role"], 9), r["card_name"].lower()))

        def line(r):
            tag = {"foil": " *F*", "etched": " *E*"}.get(r["finish"] or "", "")
            where = f" ({r['set_code'].upper()}) {r['collector_number']}" if r.get("set_code") else ""
            return f"{r['quantity']} {r['card_name']}{where}{tag}"
        with open(txt, "w", encoding="utf-8") as f:
            sections = [("Commander", ("commander", "partner")), ("Companion", ("companion",)), ("Deck", ("main",)),
                        ("Sideboard", ("sideboard",)), ("Maybeboard", ("maybe",))]
            first = True
            for title, roles in sections:
                part = [r for r in rows if r["role"] in roles]
                if not part:
                    continue
                if not first:
                    f.write("\n")
                f.write(f"{title}\n")
                f.writelines(line(r) + "\n" for r in part)
                first = False
        with open(csv_path, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["Name", "Set code", "Set name", "Collector number", "Foil", "Rarity", "Quantity",
                        "Scryfall ID", "Board"])
            for r in rows:
                w.writerow([r["card_name"], (r.get("set_code") or "").upper(), r.get("set_name") or "",
                            r.get("collector_number") or "", "normal" if (r["finish"] or "nonfoil") == "nonfoil"
                            else r["finish"], r.get("rarity") or "", r["quantity"], r.get("scryfall_id") or "",
                            r["role"]])
        return txt, csv_path

    # ---- questions Phase 4 (analysis) will ask ------------------------------------------------

    def commander_identity(self, deck_id):
        rows = self.conn.execute(
            """SELECT s.color_identity FROM deck_cards dc LEFT JOIN scry.cards s ON s.id = dc.scryfall_id
               WHERE dc.deck_id = ? AND dc.role IN ('commander', 'partner')""", (deck_id,)).fetchall()
        return deckrules.colour_identity(*(r[0] for r in rows))

    def composition(self, deck_id):
        """{group: copies} - Creatures, Lands, Artifacts..."""
        out = {}
        for r in self.deck_cards(deck_id):
            if r["role"] in ("commander", "partner", "main"):
                out[r["group"]] = out.get(r["group"], 0) + r["quantity"]
        return out

    def missing_cards(self, deck_id):
        return [r for r in self.deck_cards(deck_id) if r["ownership"] in ("missing", "available", "in_use")
                and r["role"] in ("commander", "partner", "main")]

    def free_owned_cards(self, identity, legal_only=True):
        """Owned cards with at least one copy not used by any deck, inside a colour identity
        (and Commander-legal) - the pool a swap could come from."""
        allowed = set(identity or "")
        rows = self.conn.execute(
            """SELECT a.card_name, SUM(a.available) AS free, MAX(s.color_identity) AS color_identity,
                      MAX(s.type_line) AS type_line, MAX(s.legal_commander) AS legal
               FROM collection_item_availability a JOIN scry.cards s ON s.id = a.scryfall_id
               WHERE a.available > 0 GROUP BY a.card_name ORDER BY a.card_name""").fetchall()
        return [dict(r) for r in rows if set(r["color_identity"] or "") <= allowed
                and (not legal_only or r["legal"] == "legal")]


def ownership_label(row):
    return OWNERSHIP_LABELS.get(row.get("ownership"), row.get("ownership") or "")


__all__ = ["DeckStore", "card_price", "ownership_label", "OWNERSHIP_LABELS", "UserDBError"]
