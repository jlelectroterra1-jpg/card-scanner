"""Collection data layer: browsing (search / filter / sort), totals, statistics, export
and ManaBox CSV import - on top of userdb.UserDB, with card details (rarity, set name,
images, colour, type) looked up in Scryfall's cards.db by Scryfall ID.

Built for 10,000-50,000 cards: browsing returns just the ordered lot ids (one fast
query), and full rows are fetched only for the ones on screen.
"""
import csv
import io
import json
import os
import re
import sqlite3
import uuid
from datetime import datetime

from decks import plain_first
from userdb import CARDS_DB_PATH, CONDITIONS, FINISHES

SORTS = {
    "value": ("Highest value first", "ci.quantity * COALESCE(ci.market_price, 0) DESC"),
    "price": ("Price (each)", "COALESCE(ci.market_price, -1) DESC"),
    "name": ("Name", "ci.card_name COLLATE NOCASE ASC"),
    "quantity": ("Quantity", "ci.quantity DESC"),
    "set": ("Set", "ci.set_code ASC, CAST(ci.collector_number AS INTEGER) ASC, ci.collector_number ASC"),
    "added": ("Recently added", "ci.added_at DESC, ci.id DESC"),
}
RARITIES = ("common", "uncommon", "rare", "mythic", "special", "bonus")
COLOURS = {"W": "White", "U": "Blue", "B": "Black", "R": "Red", "G": "Green", "C": "Colourless", "M": "Multicolour"}
TYPES = ("Creature", "Instant", "Sorcery", "Artifact", "Enchantment", "Planeswalker", "Land", "Battle")
CONDITION_LABELS = {"mint": "Mint", "near_mint": "Near Mint", "lightly_played": "Lightly Played",
                    "moderately_played": "Moderately Played", "heavily_played": "Heavily Played", "damaged": "Damaged"}

MANABOX_HEADER = ["Name", "Set code", "Set name", "Collector number", "Foil", "Rarity", "Quantity",
                  "Scryfall ID", "Purchase price", "Condition", "Language", "Purchase price currency", "Binder Name"]


class CollectionStore:
    def __init__(self, userdb, cards_db_path=CARDS_DB_PATH):
        self.udb = userdb
        self.conn = userdb.conn
        self.has_cards_db = os.path.exists(cards_db_path)
        if self.has_cards_db:
            userdb.attach_cards_db(cards_db_path)
            cols = {r[1] for r in self.conn.execute("PRAGMA scry.table_info(cards)")}
        else:
            cols = set()
        # Colour / type filters need the fields added to cards.db in Phase 1 (Update Prices).
        self.has_colour = "color_identity" in cols
        self.has_type = "type_line" in cols

    # ---- browsing -------------------------------------------------------------

    def _where(self, f):
        """SQL WHERE clause + args for a filter dict:
        collection_id, search, set_code, finish, condition, rarity, colour, type, no_lands, spare (at least one copy is in no deck),
        in_decks (at least one copy is in a deck), not_in (a deck: only cards it does not have), within (only these colours)."""
        where, args = ["ci.quantity > 0"], []
        if f.get("collection_id"):
            where.append("ci.collection_id = ?")
            args.append(f["collection_id"])
        for tok in (f.get("search") or "").lower().split():
            # every word must match: card name contains it, or it IS the set code / number
            where.append("(ci.card_name LIKE ? ESCAPE '\\' OR ci.set_code = ? OR ci.collector_number = ?)")
            args += ["%" + tok.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%", tok, tok]
        for key, col in (("set_code", "ci.set_code"), ("finish", "ci.finish"), ("condition", "ci.condition")):
            if f.get(key):
                where.append(f"{col} = ?")
                args.append(f[key].lower() if key == "set_code" else f[key])
        self._needs_join = bool(f.get("rarity") or f.get("colour") or f.get("type") or f.get("no_lands") or f.get("within") is not None)
        if f.get("rarity") and self.has_cards_db:
            where.append("s.rarity = ?")
            args.append(f["rarity"])
        if f.get("colour") and self.has_colour:
            c = f["colour"]
            if c == "C":
                where.append("COALESCE(s.color_identity, '') = ''")
            elif c == "M":
                where.append("LENGTH(COALESCE(s.color_identity, '')) > 1")
            else:  # only this colour: mixed cards are under Multicolour
                where.append("s.color_identity = ?")
                args.append(c)
        if f.get("type") and self.has_type:
            where.append("s.type_line LIKE ?")
            args.append(f"%{f['type']}%")
        if f.get("within") is not None and self.has_colour:
            where += [f"COALESCE(s.color_identity, '') NOT LIKE '%{c}%'" for c in "WUBRG" if c not in f["within"]]
        if f.get("not_in"):
            where.append("ci.card_name NOT IN (SELECT card_name FROM deck_cards WHERE deck_id = ? AND role IN ('commander', 'partner', 'main'))")
            args.append(f["not_in"])
        if f.get("spare"):
            where.append("ci.quantity > (SELECT COALESCE(SUM(dc.quantity), 0) FROM deck_cards dc WHERE dc.collection_item_id = ci.id)")
        if f.get("in_decks"):
            where.append("ci.id IN (SELECT collection_item_id FROM deck_cards WHERE collection_item_id IS NOT NULL)")
        if f.get("no_lands") and self.has_type:  # the front side decides: a spell with a land on its back stays
            where.append("SUBSTR(COALESCE(s.type_line, ''), 1, INSTR(COALESCE(s.type_line, '') || ' // ', ' // ')) NOT LIKE '%Land%'")
        return " AND ".join(where), args

    def _from(self, join=True):
        return ("FROM collection_items ci LEFT JOIN scry.cards s ON s.id = ci.scryfall_id"
                if self.has_cards_db and join else "FROM collection_items ci")

    def query_ids(self, f, sort="value"):
        """Ids of matching lots, in display order."""
        where, args = self._where(f)
        order = SORTS.get(sort, SORTS["value"])[1]
        return [r[0] for r in self.conn.execute(
            f"SELECT ci.id {self._from(self._needs_join)} WHERE {where} "
            f"ORDER BY {order}, ci.card_name COLLATE NOCASE, ci.id", args)]

    def rows(self, ids):
        """Full rows for these lot ids (same order)."""
        if not ids:
            return []
        extra = (", s.rarity, s.set_name, s.image_small, s.image_normal, s.finishes AS available_finishes, "
                 "s.usd, s.usd_foil, s.usd_etched" if self.has_cards_db else "")
        extra += ", s.color_identity, s.type_line" if self.has_colour and self.has_type else ""
        q = ",".join("?" * len(ids))
        found = {r["id"]: dict(r) for r in self.conn.execute(
            f"SELECT ci.*, c.name AS collection_name {extra} {self._from()} "
            f"JOIN collections c ON c.id = ci.collection_id WHERE ci.id IN ({q})", ids)}
        out = []
        for i in ids:
            r = found.get(i)
            if r:
                r["value"] = (r["market_price"] or 0) * r["quantity"]
                out.append(r)
        return out

    def summary(self, f):
        """Totals for what the filter shows: copies, unique card names, value (USD)."""
        where, args = self._where(f)
        r = self.conn.execute(
            f"""SELECT COALESCE(SUM(ci.quantity), 0), COUNT(DISTINCT ci.card_name COLLATE NOCASE),
                       COALESCE(SUM(ci.quantity * COALESCE(ci.market_price, 0)), 0), COUNT(*)
                {self._from(self._needs_join)} WHERE {where}""", args).fetchone()
        return dict(cards=r[0], unique=r[1], value=r[2], lots=r[3])

    # ---- statistics ---------------------------------------------------------------

    def stats(self, collection_id=None, in_decks=False):
        f = {"collection_id": collection_id, "in_decks": in_decks}
        where, args = self._where(f)
        s = self.summary(f)
        s["foils"] = self.conn.execute(
            f"SELECT COALESCE(SUM(ci.quantity), 0) {self._from(False)} WHERE {where} AND ci.finish != 'nonfoil'",
            args).fetchone()[0]
        s["top"] = self.rows(self.query_ids(f, "price")[:10])
        s["by_set"] = [dict(set_code=r[0], set_name=r[1], cards=r[2], value=r[3]) for r in self.conn.execute(
            f"""SELECT ci.set_code, {'MAX(s.set_name)' if self.has_cards_db else 'NULL'}, SUM(ci.quantity),
                       SUM(ci.quantity * COALESCE(ci.market_price, 0)) AS v
                {self._from()} WHERE {where} GROUP BY ci.set_code ORDER BY v DESC LIMIT 8""", args)]
        s["by_rarity"] = {}
        if self.has_cards_db:
            for r in self.conn.execute(f"SELECT s.rarity, SUM(ci.quantity) {self._from()} WHERE {where} "
                                       "GROUP BY s.rarity", args):
                s["by_rarity"][r[0] or "unknown"] = r[1]
        return s

    # ---- set completion -------------------------------------------------------------
    # A card counts once, however many versions of it the set has.

    def sets(self):
        """Every set: dict(code, name, date, total, have, best = the picture of your most valuable card in it)."""
        mine = {}
        for r in self.conn.execute("""SELECT set_code, card_name, scryfall_id FROM collection_items
                                      WHERE quantity > 0 ORDER BY COALESCE(market_price, 0) DESC, id"""):
            mine.setdefault(r["set_code"], dict(names=set(), best=r["scryfall_id"]))["names"].add(r["card_name"])
        for m in mine.values():
            m["best"] = (self.conn.execute("SELECT image_normal FROM scry.cards WHERE id = ?", (m["best"],)).fetchone() or [None])[0]
        none = dict(names=(), best=None)
        return [dict(code=r[0], name=r[1], date=r[2], total=r[3], have=len(mine.get(r[0], none)["names"]), best=mine.get(r[0], none)["best"])
                for r in self._set_sizes()]

    def _set_sizes(self):
        """[code, name, date, number of cards] of every set, remembered next to cards.db: counting takes the website 6 seconds."""
        cards = next(r["file"] for r in self.conn.execute("PRAGMA database_list") if r["name"] == "scry")
        path, stat = os.path.join(os.path.dirname(cards), "sets.json"), os.stat(cards)
        stamp = [stat.st_mtime_ns, stat.st_size]  # new prices or sets: count again
        try:
            with open(path, encoding="utf-8") as f:
                kept = json.load(f)
            if kept["stamp"] == stamp:
                return kept["sets"]
        except (OSError, ValueError, KeyError, TypeError):
            pass
        sets = [list(r) for r in self.conn.execute("SELECT set_code, MAX(set_name), MIN(released_at), COUNT(DISTINCT name) FROM scry.cards GROUP BY set_code")]
        part = f"{path}.{uuid.uuid4().hex}"
        try:
            with open(part, "w", encoding="utf-8") as f:
                json.dump(dict(stamp=stamp, sets=sets), f)
            os.replace(part, path)
        except OSError:  # it only makes the next time faster
            if os.path.exists(part):
                os.remove(part)
        return sets

    def set_cards(self, code):
        """The cards of a set in number order: dict(card = your version or else the plain one, qty, other = you have it from another set)."""
        have = dict(self.conn.execute("SELECT scryfall_id, SUM(quantity) FROM collection_items WHERE quantity > 0 GROUP BY scryfall_id").fetchall())
        owned, out = {r[0] for r in self.conn.execute("SELECT card_name FROM collection_items WHERE quantity > 0")}, {}
        number = lambda c: (int(re.sub(r"\D", "", c["collector_number"] or "") or 0), c["collector_number"])  # noqa: E731
        for c in sorted((dict(r) for r in self.conn.execute("SELECT * FROM scry.cards WHERE set_code = ?", (code,))), key=number):
            x = out.setdefault(c["name"], dict(card=c, qty=0))
            if c["id"] in have:
                if not x["qty"]:
                    x["card"] = c
                x["qty"] += have[c["id"]]
        return [dict(x, other=not x["qty"] and n in owned) for n, x in out.items()]

    # ---- export ---------------------------------------------------------------------

    @staticmethod
    def manabox_csv(rows):
        """These lots (from rows) as the text of a ManaBox CSV file."""
        out = io.StringIO(newline="")
        w = csv.writer(out)
        w.writerow(MANABOX_HEADER)
        for r in rows:
            w.writerow([r["card_name"], r["set_code"].upper(), r.get("set_name") or "", r["collector_number"],
                        "normal" if r["finish"] == "nonfoil" else r["finish"], r.get("rarity") or "",
                        r["quantity"], r["scryfall_id"],
                        "" if r["purchase_price"] is None else f"{r['purchase_price']:.2f}",
                        r["condition"], r["language"], r["purchase_currency"] or "", r["collection_name"]])
        return out.getvalue()

    def export(self, collection_id, folder, name=None):
        """Write the collection as a ManaBox CSV and a plain decklist. Returns both paths."""
        os.makedirs(folder, exist_ok=True)
        rows = self.rows(self.query_ids({"collection_id": collection_id}, "name"))
        safe = re.sub(r"[^A-Za-z0-9_-]+", "_", name or "collection").strip("_") or "collection"
        stamp = datetime.now().strftime("%Y-%m-%d_%H%M")
        csv_path = os.path.join(folder, f"{safe}_{stamp}_manabox.csv")
        txt_path = os.path.join(folder, f"{safe}_{stamp}_list.txt")
        with open(csv_path, "w", newline="", encoding="utf-8") as fh:
            fh.write(self.manabox_csv(rows))
        with open(txt_path, "w", encoding="utf-8") as fh:
            for r in rows:
                tag = {"foil": " *F*", "etched": " *E*"}.get(r["finish"], "")
                fh.write(f"{r['quantity']} {r['card_name']} ({r['set_code'].upper()}) {r['collector_number']}{tag}\n")
        return csv_path, txt_path

    # ---- ManaBox CSV import ----------------------------------------------------------

    def parse_manabox(self, path):
        """Read a ManaBox CSV (its path, or the open file) and match every row to a Scryfall printing. Nothing is
        written. Each result: dict(row=..., status=..., card=..., quantity, finish,
        condition, language, purchase_price, note) where status is
          'id'    - matched by Scryfall ID (certain)
          'set'   - matched by set code + collector number (certain)
          'name'  - only the card name matched (uncertain printing: newest one picked)
          'none'  - no match"""
        with open(path, newline="", encoding="utf-8-sig") if isinstance(path, (str, os.PathLike)) else path as fh:
            rows = list(csv.DictReader(fh))
        out = []
        for row in rows:
            r = {(k or "").strip().lower(): (v or "").strip() for k, v in row.items()}
            res = dict(row=r, status="none", card=None, note="")
            try:
                res["quantity"] = max(1, int(float(r.get("quantity") or 1)))
            except ValueError:
                res["quantity"], res["note"] = 1, "quantity unreadable, using 1"
            foil = (r.get("foil") or "").lower()
            res["finish"] = "foil" if foil in ("foil", "true", "yes", "1") else ("etched" if foil == "etched" else "nonfoil")
            cond = (r.get("condition") or "near_mint").lower().replace(" ", "_")
            res["condition"] = cond if cond in CONDITIONS else "near_mint"
            res["language"] = (r.get("language") or "en").lower()[:5] or "en"
            try:
                res["purchase_price"] = float(r["purchase price"]) if r.get("purchase price") else None
            except ValueError:
                res["purchase_price"] = None
            res["purchase_currency"] = r.get("purchase price currency") or None
            card = None
            sid = r.get("scryfall id")
            if sid:
                card = self._card("id = ?", sid)
                if card:
                    res["status"] = "id"
            if card is None and r.get("set code") and r.get("collector number"):
                card = self._card("set_code = ? AND collector_number = ?", r["set code"].lower(), r["collector number"])
                if card:
                    res["status"] = "set"
            if card is None and r.get("name"):
                card = self._plain("name = ? COLLATE NOCASE", r["name"])
                if card is None and " // " not in r["name"]:
                    card = self._plain("name LIKE ?", r["name"] + " // %")
                if card:
                    res["status"] = "name"
                    res["note"] = "only the name matched - printing is a guess"
            if card is not None and res["finish"] not in (card.get("finishes") or "nonfoil").split(","):
                res["note"] = (res["note"] + "; " if res["note"] else "") + f"{res['finish']} not made for this printing"
            res["card"] = card
            out.append(res)
        return out

    def _card(self, where, *args):
        if not self.has_cards_db:
            return None
        r = self.conn.execute(f"SELECT * FROM scry.cards WHERE {where} LIMIT 1", args).fetchone()
        return dict(r) if r else None

    def _plain(self, where, *args):
        """The plain base printing, when only the name is known."""
        rows = self.conn.execute(f"SELECT * FROM scry.cards WHERE {where}", args).fetchall() if self.has_cards_db else []
        return dict(plain_first(self.conn, rows)[0]) if rows else None

    # ---- correcting a lot's printing / finish ----------------------------------------

    def card(self, scryfall_id):
        return self._card("id = ?", scryfall_id)

    def printings_for(self, item):
        """Every known printing of this lot's card - found by oracle ID (from the lot, or
        from its current printing); the name is only used when neither is known.
        Newest first, English before other languages."""
        if not self.has_cards_db:
            return []
        oracle = item.get("oracle_id") or (self.card(item["scryfall_id"]) or {}).get("oracle_id")
        order = "ORDER BY lang = 'en' DESC, released_at DESC, set_code, CAST(collector_number AS INTEGER), collector_number"
        if oracle:
            rows = self.conn.execute(f"SELECT * FROM scry.cards WHERE oracle_id = ? {order}", (oracle,))
        else:
            rows = self.conn.execute(f"SELECT * FROM scry.cards WHERE name = ? COLLATE NOCASE {order}",
                                     (item["card_name"],))
        return [dict(r) for r in rows]

    @staticmethod
    def finishes_of(card):
        """The finishes Scryfall lists for a printing (in nonfoil / foil / etched order)."""
        have = set((card or {}).get("finishes", "").split(","))
        return [f for f in FINISHES if f in have]

    @staticmethod
    def price_of(card, finish):
        """Scryfall's USD price for exactly this printing + finish (None if it has none)."""
        v = (card or {}).get({"nonfoil": "usd", "foil": "usd_foil", "etched": "usd_etched"}[finish])
        return float(v) if v not in (None, "") else None

    def merge_check(self, item_id, scryfall_id=None, finish=None):
        """If the change would merge this lot into another identical one:
        dict(target=<lot>, conflicts=[...]) - else None."""
        item = self.udb.item(item_id)
        card = self.card(scryfall_id) if scryfall_id else None
        target = self.udb.merge_target(item_id, scryfall_id=scryfall_id, finish=finish,
                                       language=(card or {}).get("lang"))
        if target is None:
            return None
        return dict(target=target, conflicts=self.udb.merge_conflicts(item, target))

    def change_finish(self, item_id, finish):
        """Switch a lot to another finish that exists for its printing; price follows."""
        item = self.udb.item(item_id)
        card = self.card(item["scryfall_id"])
        if card is not None and finish not in self.finishes_of(card):
            raise ValueError(f"{card['name']} ({card['set_code'].upper()} #{card['collector_number']}) "
                             f"doesn't exist in {finish}")
        return self.udb.change_finish(item_id, finish, market_price=self.price_of(card, finish) if card else None)

    def change_printing(self, item_id, scryfall_id, finish=None):
        """Correct a lot to another exact printing. Keeps its finish when that printing has
        it (else the first finish it does have, or the one asked for)."""
        item = self.udb.item(item_id)
        card = self.card(scryfall_id)
        if card is None:
            raise ValueError("that printing isn't in the card data")
        finishes = self.finishes_of(card) or ["nonfoil"]
        finish = finish or (item["finish"] if item["finish"] in finishes else finishes[0])
        if finish not in finishes:
            raise ValueError(f"that printing doesn't exist in {finish}")
        return self.udb.change_printing(item_id, card, finish, market_price=self.price_of(card, finish),
                                        finishes=finishes)

    def commit_import(self, parsed, collection_id, include_name_matches=False, source_name=""):
        """Add matched rows in one transaction. Uncertain (name-only) rows are only added
        when include_name_matches is True. Returns (copies added, rows added)."""
        ok = {"id", "set"} | ({"name"} if include_name_matches else set())
        copies = lots = 0
        with self.udb.transaction() as c:
            for p in parsed:
                if p["status"] not in ok:
                    continue
                card = p["card"]
                price = {"foil": card.get("usd_foil"), "etched": card.get("usd_etched")}.get(p["finish"]) or card.get("usd")
                self.udb.add_card(card["id"], card["name"], card["set_code"], card["collector_number"],
                                  finish=p["finish"], quantity=p["quantity"], collection_id=collection_id,
                                  condition=p["condition"], language=p["language"],
                                  market_price=float(price) if price else None,
                                  purchase_price=p["purchase_price"], purchase_currency=p["purchase_currency"],
                                  oracle_id=card.get("oracle_id"), _conn=c)
                copies += p["quantity"]
                lots += 1
            if copies:
                self.udb.log_import("manabox_csv", collection_id, copies, source_name, _conn=c)
        return copies, lots


def finish_label(f):
    return {"nonfoil": "Non-foil", "foil": "Foil", "etched": "Etched"}.get(f, f)
