"""The Decks tab: your Commander decks, one deck's cards grouped by type, card details,
and the dialogs for creating, searching, importing, exporting and managing decks.
Scanning a deck itself happens on the Scanner tab (Scan Deck mode, see deckscan.py)."""
import os
import threading
import webbrowser
from datetime import datetime, timezone

import cv2
import requests

import brackets
import deckrules
import manabox_link
from collection import CONDITION_LABELS, finish_label
from decks import OWNERSHIP_LABELS, DeckStore
from ui import (BRACKET, card_grid, over, design_size, fit_picture, px, SmoothDraw, BG, BUTTON, BUTTON_HI, CARD_BG, EDGE, GOLD, GREEN, MUTED, RED, ROW_SEL, TEXT, YELLOW, Dialog,
                Painter, open_folder)
from userdb import FINISHES, UserDB, UserDBError

HERE = os.path.dirname(os.path.abspath(__file__))
IMG_DIR = os.path.join(HERE, "data", "img")
LARGE_DIR = os.path.join(HERE, "data", "img_large")
FAILED = object()
HIGH_VALUE = 5.0
PIP = {"W": (240, 230, 200), "U": (110, 170, 240), "B": (150, 130, 150), "R": (235, 110, 90), "G": (110, 200, 120)}
OWN_COLOUR = {"exact": GREEN, "different_finish": GREEN, "different_printing": GREEN, "deck_only": YELLOW,
              "available": YELLOW, "in_use": RED, "missing": RED}
OWN_SHORT = {"exact": "You own it", "different_finish": "You own it", "different_printing": "You own it", "deck_only": "Not in Collection",
             "available": "One is free", "in_use": "In another deck", "missing": "Not owned"}
LIST_X0, LIST_X1, PANE_X0 = 16, 930, 946
GROUP_H, STRIP = 32, 30   # a heading, and the line of words under each card picture
COMBO_H, PIC_W, PIC_H = 172, 110, 154  # a combo and its card pictures (Magic card ratio 63:88)
COLS = 2                   # cards side by side in Build Deck
TILES = 3                  # decks side by side on the front page
THUMB_W, THUMB_H = 80, 112  # pictures in Build Deck's list
WHEEL_LINES = 1  # lines of cards per mouse-wheel step in the deck card list
SB_W = 8         # deck list scrollbar width


def when(ts):
    """'2026-10-01T10:00:00Z' -> 'today' / 'yesterday' / '3 days ago' / '12 Sep'."""
    if not ts:
        return ""
    try:
        t = datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except ValueError:
        return ts[:10]
    days = (datetime.now(timezone.utc).date() - t.date()).days
    return "today" if days <= 0 else "yesterday" if days == 1 else f"{days} days ago" if days < 14 else t.strftime("%d %b")


def num(cn):
    return str(cn or "").replace("★", "*")


def advisor_short(why):
    """The first sentence of a longer reason, for answers from before Claude gave a short one."""
    return why.split(". ")[0].rstrip(".")


def confirm_undo(app, store, deck_id, after):
    """Ask, then undo the deck's last applied swaps or deck check."""
    import analyser
    last = app.userdb.last_applied(deck_id)
    if not last:
        return
    decks = [d["name"] for d in analyser.undo_group(app.userdb, last)]
    what = ("the swaps: " + ", ".join(f"{s['into']} -> {s['out']}" for s in last["swaps"][:6]) +
            (" ..." if len(last["swaps"]) > 6 else "")) if last["swaps"] else "the last deck check"

    def done(ok, _t):
        if not ok:
            return
        try:
            analyser.undo_last(app.userdb, store, deck_id)
        except (UserDBError, ValueError) as e:
            return app.toast(f"Nothing changed: {e}", RED)
        app.toast(f"Undone - {' and '.join(decks)} back as before", GREEN)
        after()
    app.open_dialog(Dialog("Undo the last change?", [f"Puts {' and '.join(decks)} back as before {what}.",
                                                     "Edits made since then are undone too."],
                           buttons=[("Cancel", None, "normal"), ("Undo", True, "primary")], on_done=done))


class Images:
    """Card pictures: small ones from data/img, big ones fetched once in the background."""

    def __init__(self, on_arrive):
        self.cache, self.fetching, self.on_arrive = {}, set(), on_arrive

    def small(self, scryfall_id, url=None, w=None, h=None):
        if not scryfall_id:
            return None
        if w:
            w, h = px(w), px(h)
        key = (scryfall_id, w, h)
        if key in self.cache:
            return self.cache[key]
        path = os.path.join(IMG_DIR, scryfall_id + ".jpg")
        img = cv2.imread(path) if os.path.exists(path) else None
        if img is None:
            self.fetch(url, path)
            return None
        if w:
            img = fit_picture(img, w, h)
        if len(self.cache) > 800:
            self.cache.clear()
        self.cache[key] = img
        return img

    def large(self, scryfall_id, url_large=None, url_small=None):
        if not scryfall_id:
            return None
        path = os.path.join(LARGE_DIR, scryfall_id + ".jpg")
        if os.path.exists(path):
            img = cv2.imread(path)
            if img is not None:
                return img
        self.fetch(url_large, path)
        return self.small(scryfall_id, url_small)

    def fetch(self, url, path):
        if not url or path in self.fetching or len(self.fetching) > 6:
            return
        self.fetching.add(path)

        def run():
            try:
                os.makedirs(os.path.dirname(path), exist_ok=True)
                data = requests.get(url, headers={"User-Agent": "HomeCardScanner/0.3"}, timeout=20).content
                with open(path + ".part", "wb") as f:
                    f.write(data)
                os.replace(path + ".part", path)
                self.cache = {k: v for k, v in self.cache.items() if k[0] != os.path.basename(path)[:-4]}
                self.on_arrive()
            except (requests.RequestException, OSError):
                pass
            finally:
                self.fetching.discard(path)
        threading.Thread(target=run, daemon=True).start()


class DecksScreen:
    def __init__(self, app, width, height, store=None):
        self.app = app
        self.W, self.H = width, height
        self.store = store or DeckStore(app.userdb)
        self.view, self.deck_id, self.selected = "list", None, None
        self.grouping, self.sort = "type", "name"
        self.scroll = self.list_scroll = 0
        self.open_dd = None
        self.decks, self.rows, self.info = [], [], None
        self.brackets, self._checking = {}, False  # deck id -> brackets.of_decks; looking up combos in the background
        self.protected = set()  # cards the analyser must never suggest cutting (this deck)
        self.replacing = {}  # (deck id, card name) -> dict(picks, at, left, error); {} while Claude is looking
        self.version = 0
        self._key = self._cache = None
        self.images = Images(self.bump)
        self._linked, self.linking = None, False
        self.refresh()

    # ---- data ---------------------------------------------------------------------

    def bump(self):
        self.version += 1

    def refresh(self):
        self.decks = self.store.deck_list()
        self.brackets = brackets.of_decks(self.store.conn)
        self.saved = self.saved_swaps()
        self.check_combos()
        if self.view == "deck" and self.deck_id is not None:
            if self.app.userdb.deck(self.deck_id) is None:
                self.view, self.deck_id = "list", None
            else:
                self.rows = self.store.deck_cards(self.deck_id)
                self.info = self.store.summary(self.deck_id, self.rows)
                self.protected = self.app.userdb.protected_cards(self.deck_id)
                if self.selected is not None and self.selected not in {r["id"] for r in self.rows}:
                    self.selected = None
        self.bump()

    def saved_swaps(self):
        """{deck id: the newest saved Get swaps answer that still has swaps in it}, for the badges."""
        import advisor
        out = {}
        for d in self.decks:
            rows = [r for r in self.store.deck_cards(d["deck_id"]) if r["role"] in ("commander", "partner", "main")] \
                if advisor.load_state(self.app.userdb, d["deck_id"]) else []
            found = rows and advisor.saved_swaps(self.app.userdb, d["deck_id"], self.brackets.get(d["deck_id"], {}).get("number") or 2, rows)
            if found and found[0]["swaps"]:
                out[d["deck_id"]] = found[0]
        return out

    def check_combos(self):
        """Look up the two-card combos of new or changed decks in the background (only if you said yes to player stats)."""
        new = {d: b for d, b in self.brackets.items() if b["leaders"] and not b["checked"]}
        if not new or self._checking or self.app.userdb.meta_get("player_stats") != "yes":
            return
        self._checking = True

        def run():
            try:
                brackets.look_up(new, on_each=lambda: setattr(self, "_found", True))
            finally:
                self._checking, self._found = False, True
        threading.Thread(target=run, daemon=True).start()

    def find_replacement(self, name):
        """Ask Claude what to put in for this one card, in the background."""
        import advisor
        key, path = (self.deck_id, name), self.app.userdb.path
        self.replacing[key] = {}

        def run():
            db = None
            try:
                db = UserDB(path)
                picks, left = advisor.find_replacement(db, DeckStore(db), *key)
                found = dict(picks=picks, at=0, left=left)
            except advisor.NotSignedIn:
                found = dict(error="Sign in to Claude first: press Get swaps at the top.")
            except (advisor.AdviceError, UserDBError) as e:
                found = dict(error=str(e))
            except Exception as e:  # noqa: BLE001 - never leave it looking forever
                print(f"Find a replacement: {e!r}")
                found = dict(error="Something went wrong in the app. Your deck is fine.")
            finally:
                if db is not None:
                    db.close()
            self.replacing[key] = found
            self.bump()
        threading.Thread(target=run, daemon=True).start()

    def _replacement(self, p, x0, x1, y, name, found):
        """The card Claude picked, with its picture, in place of the panel's other buttons."""
        s = found["picks"][found["at"]]
        free = [o for o in self.app.userdb.printings_owned(s["add"]) if o["available"] > 0]
        card = (self.store.card(free[0]["scryfall_id"]) if free else self.store.default_printing(s["add"])) or {}
        h = min(209, self.H - 10 - y - 74)
        w = round(h * 63 / 88)
        p.d.rounded_rectangle((x0 - 2, y - 2, x0 + w + 2, y + h + 2), radius=10, fill=GREEN)
        p.paste(self.images.large(card.get("id"), card.get("image_normal"), card.get("image_small")), x0, y, w, h, radius=8)
        p.hit((x0, y, x0 + w, y + h), ("view", card.get("id")))
        tx, yy = x0 + w + 16, y
        yy = p.lines(tx, yy, s["add"], "name", GREEN, x1 - tx, 2)
        if len(found["picks"]) > 1:
            p.text((tx, yy), f"{found['at'] + 1} of {len(found['picks'])}", font="small", fill=MUTED)
            yy += 22
        yy = p.lines(tx, yy + 2, s.get("short") or advisor_short(s["why"]), "small", TEXT, x1 - tx, 4)
        p.button((tx, y + h - 38, tx + 100, y + h), "Why?", "rep_why", icon="why")
        p.badge(x1, y + h - 36, found["left"])
        y += h + 12
        third = (x1 - x0 - 12) / 3
        for i, (label, action, style, icon) in enumerate((("Swap", "rep_yes", "primary", "swap"), ("Next", "rep_next", "normal", "right"),
                                                          ("No", "rep_no", "normal", "no"))):
            last = action == "rep_next" and len(found["picks"]) == 1
            p.button((x0 + i * (third + 6), y, x0 + i * (third + 6) + third, y + 44), label, None if last else action,
                     style="disabled" if last else style, icon=icon)

    def swap_in(self, r, add):
        import advisor
        try:
            advisor.make_swaps(self.app.userdb, self.store, self.deck_id, [dict(cut=r["card_name"], add=add)])
        except (advisor.AdviceError, UserDBError, ValueError) as e:
            return self.app.toast(f"Nothing changed: {e}", RED)
        self.replacing.pop((self.deck_id, r["card_name"]), None)
        self.refresh()
        self.selected = next((x["id"] for x in self.rows if x["card_name"] == add), None)
        self.app.toast(f"{r['card_name']} is out, {add} is in. You can undo it under More", GREEN)

    def bracket_lines(self):
        """The front page: ('head', bracket, how many decks) and ('decks', [up to TILES decks])."""
        out, groups = [], {}
        for d in self.decks:
            groups.setdefault(self.brackets.get(d["deck_id"], {}).get("number", 0), []).append(d)
        for number in (2, 3, 4, 5, 0):
            decks = groups.get(number, [])
            out += [("head", number, len(decks))] if decks else []
            out += [("decks", decks[i:i + TILES]) for i in range(0, len(decks), TILES)]
        return out

    def open_deck(self, deck_id):
        self.view, self.deck_id, self.selected, self.scroll = "deck", deck_id, None, 0
        self.grouping = "type" if self.grouping == "combos" else self.grouping
        self.refresh()

    def money(self, usd):
        return self.app.money(usd)

    def display_rows(self):
        """The deck's cards as list lines: ('group', label, count) and ('card', row)."""
        rows = list(self.rows)
        key = (lambda r: (-r["price"], r["card_name"].lower())) if self.sort == "price" else \
            (lambda r: r["card_name"].lower())
        rows.sort(key=key)
        out = []
        if self.grouping == "type":
            for g in deckrules.GROUP_ORDER:
                part = [r for r in rows if r["group"] == g and r["role"] in ("commander", "partner", "main")]
                if part:
                    out.append(("group", deckrules.GROUP_LABELS[g], sum(r["quantity"] for r in part)))
                    out += [("card", r) for r in part]
        else:
            part = [r for r in rows if r["role"] in ("commander", "partner", "main")]
            out.append(("group", "All cards", sum(r["quantity"] for r in part)))
            out += [("card", r) for r in part]
        for role, label in (("companion", "Companion"), ("sideboard", "Sideboard"), ("maybe", "Maybeboard")):
            part = [r for r in rows if r["role"] == role]
            if part:
                out.append(("group", label, sum(r["quantity"] for r in part)))
                out += [("card", r) for r in part]
        return out

    def combos(self):
        return (self.brackets.get(self.deck_id) or {}).get("combos", [])

    def grid_lines(self):
        """display_rows as lines on screen: ('group', label, count) and ('cards', [a row of them]); or ('combo', combo)."""
        if self.grouping == "combos":
            return [("combo", c) for c in self.combos()]
        out, cols = [], self.grid()[0]
        for line in self.display_rows():
            if line[0] == "group":
                out.append(line)
            elif out and out[-1][0] == "cards" and len(out[-1][1]) < cols:
                out[-1][1].append(line[1])
            else:
                out.append(("cards", [line[1]]))
        return out

    def grid(self):
        """(cards side by side, height of a row, picture width, picture height) for this window."""
        return card_grid(LIST_X1 - 18 - LIST_X0, self.H - 106 - 6, STRIP, GROUP_H)

    # ---- drawing -----------------------------------------------------------------------

    def render(self):
        self.poll()
        if self._found:
            self._found = False
            self.brackets = brackets.of_decks(self.store.conn)
            self.bump()
        toast = self.app.toast_text()
        pending = self.app.pending_deck_scan()
        key = (self.version, self.view, self.deck_id, self.selected, self.scroll, self.list_scroll, self.open_dd,
               self.grouping, self.sort, toast, repr(self.app.settings.get("currency")),
               self.app.settings.get("usd_zar"), pending and (pending["deck_id"], len(pending["entries"])))
        if key == self._key and self._cache is not None:
            return self._cache
        p = Painter(self.W, self.H, BG)
        popup = None
        if self.view == "list":
            self._deck_list(p, pending)
        else:
            popup = self._deck_view(p, pending)
        if popup:
            popup(p)
        if toast:
            p.toast(*toast, LIST_X0, LIST_X1)
        self.zooms = [] if popup else p.zooms
        self._key, self._cache = key, (p.to_bgr(), p.hits)
        return self._cache

    def _pips(self, p, x, y, identity, size=18):
        if not identity:
            p.d.ellipse((x, y, x + size, y + size), fill=(170, 170, 175))
            p.text((x + size / 2, y + size / 2), "C", font="label", fill=(30, 30, 30), anchor="mm")
            return x + size + 4
        for ch in identity:
            p.d.ellipse((x, y, x + size, y + size), fill=PIP.get(ch, MUTED))
            p.text((x + size / 2, y + size / 2), ch, font="label", fill=(30, 30, 30), anchor="mm")
            x += size + 4
        return x

    def _deck_list(self, p, pending):
        p.text((LIST_X0 + 4, 32), "My decks", font="title", anchor="lm")
        x = self.W - 16
        for label, action, style, icon in reversed([("Import", "import_new", "normal", "get"), ("New deck", "new", "primary", "add")]):
            w = p.button_w(label, icon)
            p.button((x - w, 10, x, 54), label, action, style=style, icon=icon)
            x -= w + 8
        y = 64
        if pending:
            p.d.rounded_rectangle((LIST_X0, y, self.W - 16, y + 52), radius=12, fill=(52, 46, 30))
            p.icon(LIST_X0 + 26, y + 27, "camera", 22, YELLOW)
            p.text((LIST_X0 + 48, y + 26), f"You were scanning {pending['deck_name']} ({len(pending['entries'])} cards)", font="name", fill=YELLOW,
                   anchor="lm", width=self.W - 400)
            p.button((self.W - 16 - 262, y + 6, self.W - 16 - 132, y + 46), "Carry on", "resume_pending", style="primary")
            p.button((self.W - 16 - 124, y + 6, self.W - 22, y + 46), "Stop", "discard_pending", style="danger")
            y += 62
        if not self.decks:
            p.icon(self.W / 2, y + 120, "decks", 70, MUTED)
            p.text((self.W / 2, y + 190), "No decks yet", font="title", anchor="mm")
            p.text((self.W / 2, y + 226), "Press New deck, pick your commander, then scan the cards.", font="body", fill=MUTED, anchor="mm")
            return
        if any(b["leaders"] and not b["checked"] for b in self.brackets.values()):
            p.text((LIST_X0 + 150, 33), "Looking for combos..." if self._checking else
                   "Combos not checked yet" + ("" if self.app.userdb.meta_get("player_stats") == "yes" else
                                               ": turn on Player stats in Analyse"),
                   font="small", fill=YELLOW, anchor="lm")
        # decks side by side under their bracket's heading; scrolled a line at a time
        tile_h, head_h, gap = 178, 46, 12
        tile_w = (self.W - 16 - LIST_X0 - gap * (TILES - 1)) // TILES
        lines = self.bracket_lines()
        heights = [head_h if line[0] == "head" else tile_h for line in lines]
        last = len(lines) - 1  # the first line on screen when scrolled right down
        while last > 0 and sum(heights[last - 1:]) <= self.H - y - 20:
            last -= 1
        self.list_scroll = max(0, min(self.list_scroll, last))
        shown = []
        for line, h in list(zip(lines, heights))[self.list_scroll:]:
            if y > self.H - 40:  # the last row may be cut off, which shows there is more below
                break
            if line[0] == "head":
                number = line[1]
                x = LIST_X0 + 4
                if number:
                    x = p.badge(x, y + 7, number, 32, left=True) + 12
                p.text((x, y + 24), brackets.GROUPS[number].split(": ")[-1] if number != 2 else "Friendly", font="title", fill=BRACKET[number], anchor="lm")
            else:
                shown += [(d, i, y) for i, d in enumerate(line[1])]
            y += h
        for d, i, ty in shown:
            b = self.brackets.get(d["deck_id"]) or dict(number=0, changers=[])
            tx = LIST_X0 + i * (tile_w + gap)
            box = (tx, ty, tx + tile_w, ty + tile_h - 10)
            p.d.rounded_rectangle(box, radius=14, fill=CARD_BG, outline=EDGE)
            card = self.images.small(d.get("commander_scryfall_id"), d.get("commander_image"))
            if card is not None:
                p.art_banner(card, (tx + 1, ty + 1, tx + tile_w, ty + tile_h - 10), radius=13)
            p.hit(box, ("open", d["deck_id"]))
            p.paste(card, tx + 8, ty + 7, 110, 154, radius=7, card=d.get("commander_scryfall_id"))
            x, right = tx + 132, tx + tile_w - 12
            yy = p.lines(x, ty + 12, d["name"], "name", width=right - x, most=2, step=24)
            if not d["commander"]:
                p.text((x, yy + 4), "No commander yet", font="small", fill=YELLOW)
            facts = [(f"{d['missing']} missing", RED, "warn")] if d["missing"] else []
            facts += [(f"{d['card_count']} cards", YELLOW, "warn")] if d["card_count"] != deckrules.DECK_SIZE else []
            k = len(b.get("combos", ()))
            facts += [(f"{k} combo{'s' if k != 1 else ''}", TEXT, "combo")] if k else []
            saved = self.saved.get(d["deck_id"])
            facts = facts[:1 if saved else 2]
            cy = ty + tile_h - 10 - 12 - 24
            if saved:
                n = len(saved["swaps"])
                end = p.chip(x, cy, f"{n} swap{'s' if n != 1 else ''} saved", GREEN, fill=(24, 58, 44), icon="saved")
                p.hit((x, cy - 4, end, cy + 28), ("saved", d["deck_id"]))
                cy -= 32
            cx = x
            for text, colour, icon in facts:
                cx = p.chip(cx, cy, text, colour, icon=icon)
            if yy + 24 < cy:
                p.text((x, yy + 4), self.money(d["value"]), font="body", fill=GOLD if d["value"] >= 100 else TEXT)
            if b["number"]:
                p.badge(right, ty + tile_h - 10 - 46, b["number"])

    def _deck_view(self, p, pending):
        info = self.info
        if info is None:
            return None
        # top bar
        p.button((LIST_X0, 10, LIST_X0 + 106, 54), "Decks", "back", icon="back")
        tx = LIST_X0 + 122
        x = self.W - 16
        scanning_this = pending and pending["deck_id"] == self.deck_id
        full = info["count"] >= deckrules.DECK_SIZE  # nothing left to scan in, but it can be checked
        scan_label = "Carry on scanning" if scanning_this else "Check" if full else "Scan"
        for label, action, style, icon in reversed([
                ("Get swaps", "improve", "primary", "swap"),
                (scan_label, "check" if full and not scanning_this else "scan", "normal" if full or scanning_this else "primary", "camera"),
                ("Test", "test", "normal", "play"), ("Add", "add", "normal", "add"),
                ("More", "dd:more", "selected" if self.open_dd else "normal", "more")]):
            w = p.button_w(label, icon)
            p.button((x - w, 10, x, 54), label, action, style=style, icon=icon)
            x -= w + 8
        b = self.brackets.get(self.deck_id) or dict(number=0)
        name_w = min(p.f["title"].getlength(info["name"]), x - tx - 24 * len(info["identity"] or "C") - 20)
        p.text((tx, 32), info["name"], font="title", anchor="lm", width=name_w + 1)
        self._pips(p, tx + name_w + 14, 22, info["identity"], 20)
        # summary line
        y = 62
        n = info["count"]
        ok = n == deckrules.DECK_SIZE
        p.icon(LIST_X0 + 14, y + 18, "yes" if ok else "warn", 18, GREEN if ok else YELLOW)
        count_text = f"{n} cards" if ok else f"{n} of {deckrules.DECK_SIZE} cards"
        p.text((LIST_X0 + 30, y + 17), count_text, font="name", fill=GREEN if ok else YELLOW, anchor="lm")
        x = LIST_X0 + 30 + p.f["name"].getlength(count_text) + 20
        p.text((x, y + 17), self.money(info["value"]), font="name", fill=GOLD if info["value"] >= 100 else TEXT, anchor="lm")
        x += p.f["name"].getlength(self.money(info["value"])) + 20
        if info["missing"]:
            p.text((x, y + 17), f"{info['missing']} missing", font="name", fill=RED, anchor="lm")
        # grouping / sorting toggles
        gx = LIST_X1 - 12
        for label, action, on in reversed([("By type", ("group", "type"), self.grouping == "type"),
                                           ("A-Z", ("group", "all"), self.grouping == "all"),
                                           (f"Combos ({len(self.combos())})", ("group", "combos"), self.grouping == "combos"),
                                           ("Name", ("sort", "name"), self.sort == "name"),
                                           ("Price", ("sort", "price"), self.sort == "price")]):
            w = p.f["label"].getlength(label) + 22
            p.button((gx - w, y + 1, gx, y + 33), label, action, style="selected" if on else "ghost", font="label")
            gx -= w + (24 if label == "Name" else 4)
        self._card_list(p, y + 42)
        if self.selected is not None:
            self._card_detail(p)
        else:
            self._overview(p)
        if not self.open_dd:
            return None
        x0, y0, width = self.W - 16 - 300, 58, 300
        if self.open_dd == "commander":
            items = [("search_cmd", "Search for the commander", "search"), ("scan_cmd", "Scan the commander", "camera"),
                     ("search_partner", "Search for a partner", "search"), ("scan_partner", "Scan a partner", "camera")]
            if any(r["role"] == "partner" for r in self.rows):
                items.append(("remove_partner", "Remove the partner", "no"))
        elif self.open_dd == "card":
            r = next((x for x in self.rows if x["id"] == self.selected), None)
            if r is None:
                return None
            items = [("card:printing", "Change the version", "copy")]
            if r["collection_item_id"]:
                items.append(("card:unlink", "Unlink my copy", "link"))
            elif r["ownership"] == "available":
                items.append(("card:link", "Link my copy", "link"))
            items.append(("card:main", "Not the commander", "no") if r["role"] in ("commander", "partner") else ("card:commander", "Make it the commander", "star"))
            if r["role"] != "partner":
                items.append(("card:partner", "Make it the partner", "person"))
            y0 = self._more_y - 40 * len(items) - 12
        else:
            items = []
            if self.app.userdb.last_applied(self.deck_id):
                items.append(("undo", "Undo last change", "undo"))
            items += [("print", "Print", "print"), ("check", "Check my deck (rescan)", "camera"), ("scan_more", "Scan more cards", "camera"), ("commander", "Commander...", "star"),
                      ("rename", "Rename", "edit"), ("duplicate", "Copy this deck", "copy"), ("import_into", "Import cards", "get"),
                      ("export", "Export", "send"), ("owned", "What do I own?", "collection"), ("link_all", "Link my copies", "link"),
                      ("own_all", "I own all these cards", "yes"), ("apart", "Take apart", "build"), ("delete", "Delete deck", "delete")]
        return lambda pp: pp.popup_list(x0, y0, width, items, "menu", None, max_rows=14)

    def _card_list(self, p, top):
        lines = self.grid_lines()
        cols, row_h, pw, ph = self.grid()
        heights = [GROUP_H if l[0] == "group" else COMBO_H if l[0] == "combo" else row_h for l in lines]
        avail = self.H - top - 8
        # scroll is in lines; clamp so the last lines are reachable
        total, maxs = 0, len(lines)
        for i in range(len(lines) - 1, -1, -1):
            total += heights[i]
            if total > avail:
                maxs = i + 1
                break
        else:
            maxs = 0
        self.scroll = max(0, min(self.scroll, maxs))
        self._sb = dict(top=top, bottom=self.H - 8, total=len(lines), maxs=maxs, visible=0, thumb=None)
        y = top
        if not lines:
            p.text(((LIST_X0 + LIST_X1) / 2, top + 120), "No combos found in this deck" if self.grouping == "combos" else
                   "No cards yet - press Scan Deck, Add Card or Import",
                   font="body", fill=MUTED, anchor="mm")
        problem = {w["card"] for w in (self.info or {}).get("warnings", []) if w.get("card")}
        for i in range(self.scroll, len(lines)):
            line = lines[i]
            h = heights[i]
            if y > self.H - 60:  # the last row may be cut off, which shows there is more below
                break
            if line[0] == "group":
                p.text((LIST_X0 + 4, y + 16), line[1], font="name", fill=YELLOW, anchor="lm")
                p.text((LIST_X0 + 14 + p.f["name"].getlength(line[1]), y + 17), str(line[2]), font="body", fill=MUTED, anchor="lm")
                y += h
                continue
            if line[0] == "combo":
                self._combo_row(p, line[1], y)
                y += h
                continue
            step = (LIST_X1 - 18 - LIST_X0 - pw - 6) / max(1, cols - 1)
            for k, r in enumerate(line[1]):
                self._card_tile(p, r, LIST_X0 + 3 + k * step, y + 3, pw, ph, problem)
            y += h
        self._sb["visible"] = sum(1 for i in range(self.scroll, len(lines))
                                  if top + sum(heights[self.scroll:i + 1]) <= self.H - 6)
        self._scrollbar(p)

    def _combo_row(self, p, c, y):
        """One combo: its cards, what it does, and what else you need."""
        x, right = LIST_X0, LIST_X1 - 14
        box = (x, y, right, y + COMBO_H - 8)
        p.d.rounded_rectangle(box, radius=10, fill=CARD_BG, outline=EDGE)
        have = {r["card_name"]: r for r in self.rows}
        for n in c["cards"][:4]:
            r = have.get(n) or {}
            p.paste(self.images.small(r.get("scryfall_id"), r.get("image_small"), PIC_W, PIC_H), x + 5, y + 5, PIC_W, PIC_H, radius=6,
                    card=r.get("scryfall_id"))
            x += PIC_W + 5
        x, w, y = x + 14, right - x - 28, y + 9
        for font, colour, text, most in (("name", TEXT, brackets.title(c), 2), ("label", RED if c["strong"] else GREEN, brackets.STRONG if c["strong"]
                                         else brackets.MILD, 1), ("row", TEXT, ", ".join(c["does"]), 2),
                                         ("small", MUTED, "You need: " + c["needs"] if c["needs"] else "", 1)):
            lines = _wrap(p, text, font, w) if text else []
            for i, line in enumerate(lines[:most]):
                p.text((x, y), line + (" ..." if i == most - 1 and len(lines) > most else ""), font=font, fill=colour, width=w)
                y += 26 if font == "name" else 22
        p.button((right - 96, box[3] - 44, right - 10, box[3] - 10), "How?", ("combo", c["url"]), icon="why")
        p.hit(box, ("combo", c["url"]))

    def _card_tile(self, p, r, x, y, w, h, problem):
        """The card's picture, with only what the picture can't tell you."""
        chosen, leader = r["id"] == self.selected, r["role"] in ("commander", "partner")
        if chosen or leader:
            p.d.rounded_rectangle((x - 3, y - 3, x + w + 3, y + h + 3), radius=11, fill=GREEN if chosen else GOLD)
        card = self.images.small(r["scryfall_id"], r.get("image_small"), w, h)
        p.paste(card, x, y, w, h, radius=8, card=r["scryfall_id"])
        if card is None:
            p.lines(x + 8, y + 10, r["card_name"], "small", width=w - 16, most=4)
        if r["quantity"] > 1:
            p.d.rounded_rectangle((x + w - 50, y + h - 38, x + w - 6, y + h - 6), radius=10, fill=(14, 16, 25))
            p.text((x + w - 28, y + h - 22), f"x{r['quantity']}", font="name", anchor="mm")
        marks = [("warn", RED)] if r["card_name"] in problem else []
        marks += [("star", GOLD)] if r["card_name"] in (self.brackets.get(self.deck_id) or {}).get("changers", ()) else []
        marks += [("shield", GREEN)] if r["card_name"] in self.protected else []
        for i, (icon, colour) in enumerate(marks):
            p.d.ellipse((x + 6 + i * 34, y + h - 38, x + 38 + i * 34, y + h - 6), fill=(14, 16, 25))
            p.icon(x + 22 + i * 34, y + h - 21, icon, 18, colour)
        ty, own = y + h + 15, r["ownership"]
        price = self.money(r["price"])
        p.text((x + w - 2, ty), price, font="rowb", anchor="rm", fill=GOLD if r["price"] >= HIGH_VALUE else TEXT)
        room = w - p.f["rowb"].getlength(price) - 8
        if own in ("deck_only", "available", "in_use", "missing"):
            p.text((x + 2, ty), OWN_SHORT[own], font="label", fill=OWN_COLOUR[own], anchor="lm", width=room)
        elif (r["finish"] or "nonfoil") != "nonfoil":
            p.text((x + 2, ty), finish_label(r["finish"]), font="label", fill=YELLOW, anchor="lm", width=room)
        p.hit((x, y, x + w, y + h + 28), ("card", r["id"]))

    def _scrollbar(self, p):
        """Vertical scrollbar for the deck card list: shows where you are; click above /
        below the thumb to page, drag the thumb to scroll."""
        sb = self._sb
        x1 = LIST_X1 - 1
        x0 = x1 - SB_W
        t0, t1 = sb["top"], sb["bottom"]
        p.d.rounded_rectangle((x0, t0, x1, t1), radius=4, fill=CARD_BG)
        if sb["maxs"] <= 0:
            return  # everything fits
        h = max(28, (t1 - t0) * sb["visible"] / max(1, sb["total"]))
        ty = t0 + (t1 - t0 - h) * self.scroll / sb["maxs"]
        sb["thumb"] = (ty, ty + h)
        p.d.rounded_rectangle((x0, ty, x1, ty + h), radius=4,
                              fill=YELLOW if self._drag is not None else (110, 114, 126))
        p.hit((x0 - 6, t0, x1 + 4, t1), ("sb", "track"))
        p.hit((x0 - 6, ty, x1 + 4, ty + h), ("sb", "thumb"))

    # ---- deck list scrolling ----------------------------------------------------------

    _sb = None
    zooms = ()  # see ui.Painter.zooms
    _found = False  # the background look-up has news
    _more_y = 300  # where the card panel's More button is
    _drag = None  # offset of the pointer inside the thumb while dragging it

    def max_scroll(self):
        if self._sb is None or self._sb.get("total") != len(self.grid_lines()):
            self.render()  # (geometry of the current list)
        return self._sb["maxs"] if self._sb else 0

    def page(self):
        """Lines per Page Up / Down: the card rows that fit, minus one for overlap. Fixed
        (not "what's on screen now", which changes with group headings), so Page Down then
        Page Up comes back to the same place."""
        sb, row = self._sb or dict(top=0, bottom=self.H), COMBO_H if self.grouping == "combos" else self.grid()[1]
        return max(1, (sb["bottom"] - sb["top"]) // row - 1)

    def scroll_to(self, line):
        self.scroll = max(0, min(int(line), self.max_scroll()))
        self.bump()

    def scroll_by(self, n):
        self.scroll_to(self.scroll + n)

    def drag(self, x, y):
        """Mouse moved with the button held: move the thumb (only while dragging it)."""
        sb = self._sb
        if self._drag is None or not sb or not sb["thumb"]:
            return
        th = sb["thumb"][1] - sb["thumb"][0]
        room = max(1, sb["bottom"] - sb["top"] - th)
        self.scroll_to(round((y - self._drag - sb["top"]) / room * sb["maxs"]))

    def release(self):
        if self._drag is not None:
            self._drag = None
            self.bump()

    def _pane(self, p, title=""):
        x0, y0, x1, y1 = PANE_X0, 64, self.W - 16, self.H - 10
        p.d.rounded_rectangle((x0, y0, x1, y1), radius=14, fill=CARD_BG)
        return x0, y0, x1, y1

    def _overview(self, p):
        info = self.info
        x0, y0, x1, y1 = self._pane(p)
        cmds, left, right = info["commanders"], x0 + 16, x1 - 16
        h = min(224, max(160, (y1 - y0) // 3))
        w = round(h * 63 / 88)
        box = (left, y0 + 16, left + w, y0 + 16 + h)
        if cmds:
            c = cmds[0]
            p.paste(self.images.large(c["scryfall_id"], c.get("image_normal"), c.get("image_small")), left, y0 + 16, w, h, radius=8)
            p.hit(box, ("view", c["scryfall_id"]))
            if len(cmds) > 1:
                c2 = cmds[1]
                p.paste(self.images.small(c2["scryfall_id"], c2.get("image_small")), left + w - 74, y0 + h - 92, 80, 112, radius=6)
        else:
            p.d.rounded_rectangle(box, radius=8, fill=BUTTON)
            p.icon(left + w / 2, y0 + h / 2, "add", 34, MUTED)
            p.text((left + w / 2, y0 + h / 2 + 40), "Pick a commander", font="label", fill=YELLOW, anchor="mm")
            p.hit(box, "search_cmd")
        tx, y = left + w + 18, y0 + 18
        y = p.lines(tx, y, " + ".join(c["card_name"].split(" // ")[0] for c in cmds) or "No commander yet", "name", YELLOW, right - tx, 3)
        b = self.brackets.get(self.deck_id)
        if b and b["number"]:
            bx = p.badge(tx, y + 8, b["number"], 38, left=True)
            p.text((bx + 10, y + 27), "Bracket", font="name", fill=BRACKET[b["number"]], anchor="lm")
            p.hit((tx, y + 6, right, y + 48), "bracket")
            p.button((tx, y + 56, tx + 104, y + 94), "Why?", "bracket", icon="why")
        y = y0 + h + 32
        saved = self.saved.get(self.deck_id)
        if saved:
            n = len(saved["swaps"])
            p.button((left, y, right, y + 46), f"See {n} saved swap{'s' if n != 1 else ''}", ("saved", self.deck_id), style="selected", icon="saved")
            y += 56
        share = min(1, info["owned"] / info["count"]) if info["count"] else 0
        p.text((left, y + 2), "You own", font="body", fill=MUTED)
        p.text((right, y + 2), f"{info['owned']} of {info['count']}", font="rowb", fill=GREEN if share == 1 else YELLOW, anchor="ra")
        p.d.rounded_rectangle((left, y + 28, right, y + 36), radius=4, fill=BUTTON)
        if share:
            p.d.rounded_rectangle((left, y + 28, left + max(8, (right - left) * share), y + 36), radius=4, fill=GREEN)
        y += 50
        for i, warning in enumerate(info["warnings"]):
            if y > y1 - 60 or i == 3:
                p.button((left, y, right, y + 34), f"{len(info['warnings']) - i} more warnings", "warnings", font="label")
                y += 42
                break
            p.icon(left + 10, y + 11, "warn", 18, RED if warning["kind"] in ("legality", "colour", "duplicate") else YELLOW)
            y = p.lines(left + 28, y, warning["text"], "small", width=right - left - 28, most=2) + 6
        if y < y1 - 110:
            p.text((left, y + 4), "Worth the most", font="body", fill=MUTED)
            y += 34
            top = info["top"][:4]
            ph = min(140, y1 - y - 34)
            pw = min(round(ph * 63 / 88), (right - left - 30) // 4)
            for i, r in enumerate(top if ph >= 60 else []):
                x = left + i * (pw + 10)
                p.paste(self.images.small(r["scryfall_id"], r.get("image_small")), x, y, pw, pw * 88 / 63, radius=6, card=r["scryfall_id"])
                p.text((x + pw / 2, y + pw * 88 / 63 + 14), self.money(r["price"]), font="label", fill=GOLD, anchor="mm")
                p.hit((x, y, x + pw, y + pw * 88 / 63 + 22), ("card", r["id"]))

    def _card_detail(self, p):
        r = next((x for x in self.rows if x["id"] == self.selected), None)
        if r is None:
            return self._overview(p)
        x0, y0, x1, y1 = self._pane(p)
        left, right = x0 + 16, x1 - 16
        found = self.replacing.get((self.deck_id, r["card_name"])) if r["role"] == "main" else None
        picked = found and found.get("picks")
        ih = min(280, y1 - y0 - (320 if not picked else 330))
        ih = max(ih, 150)
        iw = round(ih * 63 / 88)
        p.paste(self.images.large(r["scryfall_id"], r.get("image_normal"), r.get("image_small")), left, y0 + 16, iw, ih, radius=9)
        p.hit((left, y0 + 16, left + iw, y0 + 16 + ih), ("view", r["scryfall_id"]))  # click = large viewer
        p.button((x1 - 46, y0 + 8, x1 - 8, y0 + 46), "", "close", style="ghost", icon="no")
        tx = left + iw + 16
        y = p.lines(tx, y0 + 16, r["card_name"], "name", width=x1 - 50 - tx, most=3)
        p.text((tx, y + 4), self.money(r["price"]), font="big", fill=GOLD if r["price"] >= HIGH_VALUE else TEXT)
        y += 44
        p.text((tx, y), OWN_SHORT[r["ownership"]], font="rowb", fill=OWN_COLOUR[r["ownership"]], width=right - tx)
        y += 24
        used = {}
        for c in self.store.copies(r["card_name"]):
            for u in c["used_in"]:
                used[u["name"]] = used.get(u["name"], 0) + u["copies"]
        used.pop(self.info["name"], None)
        lines = [f"{(r.get('set_code') or '').upper()} #{num(r.get('collector_number'))}"] + (["Also in " + ", ".join(used)] if used else [])
        for line in lines:
            if y < y0 + ih - 10:
                y = p.lines(tx, y, line, "small", MUTED, right - tx, 2) + 2
        y = y0 + 16 + ih + 14
        if picked:
            return self._replacement(p, left, right, y + 2, r["card_name"], found)
        p.button((left, y, left + 44, y + 40), "-", "qty-", font="name")
        p.text((left + 70, y + 20), str(r["quantity"]), font="name", anchor="mm")
        p.button((left + 96, y, left + 140, y + 40), "+", "qty+", font="name")
        avail = [f for f in (r.get("available_finishes") or "nonfoil").split(",") if f in FINISHES]
        bx = left + 156
        for f in avail if len(avail) > 1 else []:
            w = p.f["label"].getlength(finish_label(f)) + 22
            p.button((bx, y, bx + w, y + 40), finish_label(f), ("finish", f),
                     style="selected" if f == (r["finish"] or "nonfoil") else "ghost", font="label")
            bx += w + 4
        y += 52
        half = (right - left - 8) / 2
        if r["role"] == "main":
            p.button((left, y, right, y + 48), "Looking... about a minute" if found == {} else "Find a replacement",
                     None if found == {} else "replace", style="disabled" if found == {} else "primary", icon="clock" if found == {} else "swap", font="name")
            y += 56
            if found and found.get("error"):
                y = p.lines(left, y, found["error"], "small", YELLOW, right - left, 2) + 4
            kept = r["card_name"] in self.protected
            p.button((left, y, left + half, y + 42), "Kept safe" if kept else "Never cut", ("protect", not kept), style="selected" if kept else "normal",
                     icon="shield")
            x = left + half + 8
        else:
            x = left
        self._more_y = y
        p.button((x, y, right, y + 42), "More", "dd:card", style="selected" if self.open_dd == "card" else "normal", icon="more")
        y = max(y + 50, y1 - 56)
        if y + 42 <= y1 - 4:
            p.button((left, y, right, y + 42), "Remove from deck", "remove", style="danger", icon="delete")

    # ---- input ---------------------------------------------------------------------------

    def click(self, x, y, hits):
        action = None
        for x0, y0, x1, y1, a in reversed(hits):
            if x0 <= x <= x1 and y0 <= y <= y1:
                action = a
                break
        was = self.open_dd
        self.open_dd = None
        if action is None:
            self.bump()
            return
        if isinstance(action, str) and action.startswith("dd:"):
            self.open_dd = None if was == action[3:] else action[3:]
        elif isinstance(action, tuple) and action[0] == "menu":
            self.menu(action[1])
        elif isinstance(action, tuple) and action[0] == "open":
            self.open_deck(action[1])
        elif isinstance(action, tuple) and action[0] == "saved":
            self.app.switch_tab("analyse")
            self.app.analyse_screen.mode = "coach"
            self.app.analyse_screen.select_deck(action[1])
        elif isinstance(action, tuple) and action[0] == "view":
            from card_viewer import open_viewer
            open_viewer(self.app, self.store.card(action[1]))
        elif isinstance(action, tuple) and action[0] == "card":
            self.selected = None if self.selected == action[1] else action[1]
        elif isinstance(action, tuple) and action[0] == "sb":
            thumb = (self._sb or {}).get("thumb")
            if action[1] == "thumb" and thumb:
                self._drag = y - thumb[0]
            elif thumb:
                self.scroll_by(-self.page() if y < thumb[0] else self.page())
        elif isinstance(action, tuple) and action[0] == "combo":
            self.explain_combo(next(c for c in self.combos() if c["url"] == action[1]))
        elif isinstance(action, tuple) and action[0] == "group":
            self.grouping, self.scroll = action[1], 0
        elif isinstance(action, tuple) and action[0] == "sort":
            self.sort, self.scroll = action[1], 0
        elif action == "back":
            self.view, self.selected = "list", None
            self.refresh()
        elif action == "close":
            self.selected = None
        else:
            self.action(action)
        self.bump()

    def wheel(self, delta):
        if self.view == "list":
            self.list_scroll = max(0, self.list_scroll + (-1 if delta > 0 else 1))
        else:
            self.scroll_by(-WHEEL_LINES if delta > 0 else WHEEL_LINES)
        self.bump()

    def key(self, key):
        if key == 27:
            if self.open_dd:
                self.open_dd = None
            elif self.selected is not None:
                self.selected = None
            elif self.view == "deck":
                self.view = "list"
                self.refresh()
        elif key == 0x2E0000 and self.selected is not None:
            self.action("remove")
        elif self.view == "deck" and key in (0x210000, 0x220000, 0x240000, 0x230000, 0x260000, 0x280000):
            if key == 0x210000:      # Page Up
                self.scroll_by(-self.page())
            elif key == 0x220000:    # Page Down
                self.scroll_by(self.page())
            elif key == 0x240000:    # Home
                self.scroll_to(0)
            elif key == 0x230000:    # End
                self.scroll_to(self.max_scroll())
            else:                    # Up / Down arrows: a few rows, as before
                self.scroll_by(-1 if key == 0x260000 else 1)
        elif key in (0x210000, 0x260000):  # deck list (tiles): PgUp / Up
            self.wheel(1)
        elif key in (0x220000, 0x280000):
            self.wheel(-1)
        else:
            return False
        self.bump()
        return True

    # ---- actions ---------------------------------------------------------------------------

    def _guard(self, fn, *args, **kw):
        try:
            return fn(*args, **kw)
        except (UserDBError, ValueError) as e:
            self.app.toast(str(e), RED)
            return FAILED

    def menu(self, item):
        if item == "commander":
            self.open_dd = "commander"
        elif item.startswith("card:"):
            what = item[5:]
            self.action(("role", what) if what in ("main", "commander", "partner") else what)
        {"search_cmd": lambda: self.pick_commander(False), "scan_cmd": lambda: self.app.start_commander_scan(
            self.deck_id, False), "search_partner": lambda: self.pick_commander(True),
         "scan_partner": lambda: self.app.start_commander_scan(self.deck_id, True),
         "remove_partner": self.remove_partner, "rename": self.rename, "duplicate": self.duplicate,
         "import_into": lambda: self.import_deck(into=self.deck_id), "export": self.export,
         "print": self.print_deck, "check": lambda: self.action("check"), "scan_more": lambda: self.action("scan"),
         "undo": lambda: confirm_undo(self.app, self.store, self.deck_id, self.refresh),
         "apart": self.take_apart, "owned": self.what_i_own, "link_all": self.link_all, "own_all": self.own_all, "delete": self.delete}.get(item, lambda: None)()

    def action(self, action):
        if action == "new":
            return self.new_deck()
        if action == "import_new":
            return self.import_deck()
        if action == "resume_pending":
            return self.app.resume_deck_scan()
        if action == "discard_pending":
            return self.app.confirm_discard_deck_scan()
        if action == "search_cmd":
            return self.pick_commander(False)
        if action == "scan":
            return self.app.start_deck_scan(self.deck_id)
        if action == "check":
            return self.app.start_deck_scan(self.deck_id, check=True)
        if action == "add":
            return self.app.open_dialog(CardPicker(self, "Add a card", self._add_picked))
        if action == "improve":
            self.app.switch_tab("analyse")
            self.app.analyse_screen.mode = "coach"
            return self.app.analyse_screen.select_deck(self.deck_id)
        if action == "apart":
            return self.take_apart()
        if action == "test":
            from playtest_view import TestDialog
            return self.app.open_dialog(TestDialog(self))
        if action == "bracket":
            return self.explain_bracket()
        if action == "warnings":
            return self.app.open_dialog(Dialog("Warnings", ["- " + w["text"] for w in self.info["warnings"][:14]]))
        r = next((x for x in self.rows if x["id"] == self.selected), None)
        if r is None:
            return
        udb = self.app.userdb
        if action == "qty+":
            self._guard(udb.update_deck_card, r["id"], quantity=r["quantity"] + 1)
            limit = deckrules.copy_limit(r["card_name"], r.get("type_line"))
            if limit is not None and r["quantity"] + 1 > limit:
                self.app.toast(f"Note: Commander allows {limit} {r['card_name']}", YELLOW)
        elif action == "qty-":
            if r["quantity"] <= 1:
                return self.confirm_remove(r)
            self._guard(udb.update_deck_card, r["id"], quantity=r["quantity"] - 1)
        elif isinstance(action, tuple) and action[0] == "finish":
            self._guard(self.store.change_finish, r["id"], action[1])
        elif action == "printing":
            return self.app.open_dialog(CardPicker(
                self, f"Printing of {r['card_name']}", lambda card, finish: self._after(
                    self._guard(self.store.change_printing, r["id"], card, finish)), name=r["card_name"]))
        elif action == "unlink":
            self._guard(self.store.unlink, r["id"])
        elif action == "link":
            return self.choose_copy(r)
        elif isinstance(action, tuple) and action[0] == "role":
            self._guard(udb.set_role, r["id"], action[1])
        elif isinstance(action, tuple) and action[0] == "protect":
            udb.protect_card(self.deck_id, r["card_name"], action[1])
            self.app.toast(f"{r['card_name']} will never be suggested as a cut" if action[1]
                           else f"{r['card_name']} can be suggested as a cut again", GREEN)
        elif action == "remove":
            return self.confirm_remove(r)
        elif action == "replace":
            self.find_replacement(r["card_name"])
        elif action == "rep_why":
            found = self.replacing[(self.deck_id, r["card_name"])]
            s = found["picks"][found["at"]]
            return self.app.open_dialog(Dialog(s["add"], ["## You gain", s["why"]] + (["## You lose", s["loss"]] if s["loss"] else [])
                                               + (["## Works with", ", ".join(s["with"])] if s.get("with") else [])))
        elif action in ("rep_yes", "rep_next", "rep_no"):
            found = self.replacing[(self.deck_id, r["card_name"])]
            if action == "rep_yes":
                return self.swap_in(r, found["picks"][found["at"]]["add"])
            if action == "rep_no":
                del self.replacing[(self.deck_id, r["card_name"])]
            else:
                found["at"] = (found["at"] + 1) % len(found["picks"])
        self.refresh()

    def explain_combo(self, c):
        lines = ["Does: " + ", ".join(c["does"])] + (["You need: " + c["needs"]] if c["needs"] else [])
        room = 16 - sum(1 + len(t) // 60 for t in lines)  # lines left in the pop-up
        for i, step in enumerate(c["how"].split("\n"), 1):
            room -= 1 + len(step) // 60
            if room < 0:
                lines.append("... the rest is on Commander Spellbook")
                break
            lines.append(f"{i}. {step}")

        def done(v, _t):
            if v:
                webbrowser.open(c["url"])
        self.app.open_dialog(Dialog(brackets.title(c), lines, buttons=[("Open on Commander Spellbook", True, "normal"), ("OK", None, "primary")],
                                    on_done=done))

    def what_i_own(self):
        o = self.info["ownership"]
        self.app.open_dialog(Dialog("What do I own?", [
            f"{o['exact']} are exactly this version", f"{o['different_finish'] + o['different_printing']} are another version",
            f"{o['deck_only']} are in the deck, but not in your Collection", f"{self.info['missing']} you don't own, or another deck uses them"]))

    def explain_bracket(self):
        b = self.brackets[self.deck_id]
        lines = [f"- {s}" if s != h else "## " + h for h, said in b["explain"] for s in [h] + said]
        lines += [] if b["checked"] else ["- Combos weren't checked yet, so it could be higher."]

        def done(v, _t):
            if v == "rules":
                self.app.switch_tab("brackets")
            elif v == "combos":
                self.grouping, self.scroll = "combos", 0
                self.bump()
        self.app.open_dialog(Dialog(f"Why is {self.info['name']} a bracket {brackets.SHORT[b['number']]}?", lines,
                                    buttons=([("See combos", "combos", "normal")] if self.combos() else [])
                                    + [("All rules", "rules", "normal"), ("OK", None, "primary")], on_done=done))

    def _after(self, result, message=None):
        if result is not FAILED and message:
            self.app.toast(message, GREEN)
        self.refresh()

    def _add_picked(self, card, finish):
        n = self._guard(self.store.add_card, self.deck_id, card, finish)
        if n is not FAILED:
            name = card["name"]
            have = sum(r["quantity"] for r in self.rows if r["card_name"] == name and r["role"] in ("main", "commander",
                                                                                                  "partner"))
            limit = deckrules.copy_limit(name, card.get("type_line"))
            extra = f" - note: already {have} in the deck" if limit is not None and have >= limit else ""
            self.app.toast(f"Added {name}{extra}", YELLOW if extra else GREEN)
        self.refresh()

    def confirm_remove(self, r):
        self.app.open_dialog(Dialog(
            f"Remove {r['card_name']}?", ["It comes out of this deck." + (" The collection copy becomes free again."
                                                                          if r["collection_item_id"] else "")],
            buttons=[("Cancel", None, "normal"), ("Remove", True, "danger")],
            on_done=lambda v, _t: v and self._after(self._guard(self.app.userdb.remove_deck_card, r["id"]),
                                                    f"Removed {r['card_name']}")))

    def choose_copy(self, r):
        free = [c for c in self.store.copies(r["card_name"]) if c["available"] > 0]
        if not free:
            return self.app.toast("No free copy - every copy is used in a deck", RED)
        opts = []
        for c in free:
            card = self.store.card(c["scryfall_id"]) or {}
            opts.append((c["collection_item_id"], f"{(card.get('set_code') or '').upper()} "
                                                  f"#{num(card.get('collector_number'))} {finish_label(c['finish'])}, "
                                                  f"{CONDITION_LABELS.get(c['condition'], c['condition'])} - "
                                                  f"{c['collection_name']} ({c['available']} free)", "normal"))
        self.app.open_dialog(Dialog(f"Link a copy of {r['card_name']}", kind="choice", options=opts[:8],
                                    buttons=[("Cancel", None, "normal")],
                                    on_done=lambda v, _t: v and self._after(self._guard(self.store.link, r["id"], v),
                                                                            "Linked to your copy")))

    def link_all(self):
        n = self._guard(self.store.allocate, self.deck_id)
        if n is not FAILED:
            self.app.toast(f"Linked {n} owned cop{'y' if n == 1 else 'ies'}" if n else "No free copies to link",
                           GREEN if n else MUTED)
        self.refresh()

    def own_all(self):
        deck, name, dest = self.deck_id, self.info["name"], self.app.destination_name()

        def done(ok, _t):
            if ok:
                n = self._guard(self.store.collect, deck, self.app.destination_id(), everything=True)
                if n is not FAILED:
                    self.app.toast(f"Added {n} cards to {dest}" if n else "They were all in your Collection already", GREEN)
            self.refresh()
        self.app.open_dialog(Dialog(
            f"Do you own every card in {name}?",
            [f"Cards that aren't in your Collection yet are added to {dest}. Copies you own that no other deck is "
             "using are used first, so nothing is counted twice."],
            buttons=[("Cancel", None, "normal"), ("Yes, I own them all", True, "primary")], on_done=done))

    def pick_commander(self, partner):
        def picked(card, finish):
            self._after(self._guard(self.store.add_card, self.deck_id, card, finish,
                                    role="partner" if partner else "commander"),
                        f"{card['name']} is now the {'partner ' if partner else ''}commander")
        self.app.open_dialog(CardPicker(self, "Choose the partner" if partner else "Choose the commander", picked,
                                        legendary_first=True))

    def remove_partner(self):
        r = next((x for x in self.rows if x["role"] == "partner"), None)
        if r:
            self.confirm_remove(r)

    def new_deck(self):
        def named(ok, text):
            if not ok or not text.strip():
                return

            def fmt(v, _t):
                if v is None:
                    return
                deck = self._guard(self.store.create_deck, text.strip(), v)
                if deck is FAILED:
                    return
                self.open_deck(deck)
                self.app.open_dialog(Dialog(
                    "Choose the commander", f"How do you want to pick the commander for {text.strip()}?",
                    kind="choice", options=[("search", "Search by name", "primary"),
                                            ("scan", "Scan it with the camera", "normal")],
                    buttons=[("Later", None, "normal")],
                    on_done=lambda how, _t2: how == "search" and self.pick_commander(False)
                    or how == "scan" and self.app.start_commander_scan(deck, False)))
            self.app.open_dialog(Dialog("Format", f"Format for {text.strip()}", kind="choice",
                                        options=[("commander", "Commander", "primary"), ("brawl", "Brawl", "normal"),
                                                 ("casual", "Casual / other", "normal")],
                                        buttons=[("Cancel", None, "normal")], on_done=fmt))
        self.app.open_dialog(Dialog("New deck", "Name the deck, e.g. My Atraxa Deck", kind="input",
                                    buttons=[("Cancel", None, "normal"), ("Next", True, "primary")], on_done=named))

    def rename(self):
        name = self.info["name"]
        self.app.open_dialog(Dialog(f"Rename {name}", kind="input", text=name,
                                    buttons=[("Cancel", None, "normal"), ("Rename", True, "primary")],
                                    on_done=lambda v, t: v and t.strip() and self._after(
                                        self._guard(self.app.userdb.rename_deck, self.deck_id, t.strip()),
                                        f"Renamed to {t.strip()}")))

    def duplicate(self):
        name = self.info["name"]

        def done(v, t):
            if v and t.strip():
                new = self._guard(self.store.duplicate, self.deck_id, t.strip())
                if new is not FAILED:
                    self.open_deck(new)
                    self.app.toast(f"Created {t.strip()} - it only uses free copies from your Collection", GREEN)
        self.app.open_dialog(Dialog("Duplicate deck", ["Name for the copy. The copy has the same card list but",
                                                       "doesn't take the physical cards this deck uses."],
                                    kind="input", text=f"{name} (copy)",
                                    buttons=[("Cancel", None, "normal"), ("Duplicate", True, "primary")],
                                    on_done=done))

    def delete(self):
        info, n = self.info, sum(r["quantity"] for r in self.rows if r["collection_item_id"] and r["role"] != "maybe")
        self.app.open_dialog(Dialog(
            f"Delete {info['name']}?",
            [f"The deck is deleted and the {n} cards it uses are taken out of your Collection too. Other copies you "
             "own stay.", "Still have the cards? Choose Take it apart: the deck goes, the cards stay in your Collection."],
            buttons=[("Cancel", None, "normal"), ("Take it apart", "apart", "normal"),
                     ("Delete deck and cards", "delete", "danger")], on_done=self._remove_deck(self.deck_id, info["name"])))

    def take_apart(self):
        info = self.info
        planned = sum(r["quantity"] for r in self.rows if not r["collection_item_id"] and not r["physical"]
                      and r["role"] != "maybe")
        self.app.open_dialog(Dialog(
            f"Did you take {info['name']} apart?",
            ["The deck goes, and its cards stay in your Collection, free to use in other decks. Export the deck first "
             "(More menu) if you want to keep the list."] +
            ([f"{planned} cards you don't own are not added. If you do own them, press More > I own all these cards "
              "first."] if planned else []),
            buttons=[("Cancel", None, "normal"), ("Yes, take it apart", "apart", "primary")],
            on_done=self._remove_deck(self.deck_id, info["name"])))

    def _remove_deck(self, deck, name):
        def done(how, _t):
            if how:
                n = self._guard(self.store.take_apart, deck, self.app.destination_id()) if how == "apart" else \
                    self._guard(self.store.delete_with_cards, deck)
                if n is not FAILED:
                    if (self.app.pending_deck_scan() or {}).get("deck_id") == deck:
                        self.app.discard_deck_scan()
                    self.view, self.deck_id, self.selected = "list", None, None
                    self.app.toast(f"Took {name} apart - its cards are free in your Collection" +
                                   (f" ({n} added)" if n else "") if how == "apart" else
                                   f"Deleted {name} and took {n} cards out of your Collection", GREEN)
            self.refresh()
        return done

    def print_deck(self):
        """Print Deck: this deck's exact printings and quantities, as a Word document of real-size
        cards (print_view / printdeck). Nothing in the deck changes."""
        import printdeck
        from print_view import PrintDialog
        items = printdeck.items_from_deck(self.store, self.deck_id)
        if not items:
            return self.app.toast("This deck has no cards to print yet", YELLOW)
        self.app.open_dialog(PrintDialog(self.app, items, (self.info or {}).get("name") or "Deck"))

    def export(self):
        txt, csv_path = self.store.export(self.deck_id, self.app.export_dir())
        self.app.toast("Exported the deck (decklist + CSV) to exports\\", GREEN)
        open_folder(os.path.dirname(txt))

    def import_deck(self, into=None):
        def source(v, _t):
            if v is None:
                return
            text, name = None, None
            if v == "file":
                path = self.app.ask_open_file("Import a decklist", [("Decklists", "*.txt *.csv *.dek"),
                                                                    ("All files", "*.*")])
                if not path:
                    return
                try:
                    with open(path, encoding="utf-8-sig", errors="replace") as f:
                        text = f.read()
                except OSError as e:
                    return self.app.toast(f"Couldn't read the file: {e}", RED)
                name = os.path.splitext(os.path.basename(path))[0]
            else:
                text = self.app.clipboard_text()
                name = "Imported deck"
            if not text or not text.strip():
                return self.app.toast("That was empty - copy a decklist or ManaBox link first", RED)
            link = manabox_link.deck_link(text)
            if link:
                return self.fetch_link(link, into)
            parsed = self.store.parse_decklist(text)
            if not parsed:
                return self.app.toast("No cards found in that list", RED)
            self.app.open_dialog(DeckImportPreview(self, parsed, into, name))
        self.app.open_dialog(Dialog("Import a decklist", ["Copy a ManaBox deck link or a decklist first, or choose a "
                                                          "file (Moxfield / Archidekt / ManaBox)."], kind="choice",
                                    options=[("clip", "Paste what I copied (link or list)", "normal"),
                                             ("file", "From a file...", "normal")],
                                    buttons=[("Cancel", None, "normal")], on_done=source))

    def fetch_link(self, link, into):
        if self.linking:
            return
        self.linking = True
        self.app.toast("Getting the deck from ManaBox...", YELLOW)

        def work():
            try:
                self._linked = (into, manabox_link.fetch(link))
            except Exception as e:  # noqa: BLE001
                self._linked = (into, e)
        threading.Thread(target=work, daemon=True).start()

    def poll(self):
        """Pick up a fetched deck link on the UI thread (the database belongs to it)."""
        if self._linked is None or self.app.dialog is not None:
            return
        (into, got), self._linked, self.linking = self._linked, None, False
        if isinstance(got, Exception):
            return self.app.toast(f"No deck: {got}", RED)
        name, rows = got
        if not rows:
            return self.app.toast("That ManaBox deck is empty", RED)
        self.app.open_dialog(DeckImportPreview(self, self.store.match_rows(rows), into, name))


class CardPicker(Dialog):
    """Find a card by name, then pick the printing. on_pick(card_row, finish)."""

    def __init__(self, screen, title, on_pick, name=None, legendary_first=False):
        super().__init__(title)
        self.screen, self.on_pick, self.legendary_first = screen, on_pick, legendary_first
        self.text, self.matches, self.sel = "", [], 0
        self.step, self.prints, self.pscroll = "name", [], 0
        self.finish = "nonfoil"
        if name:
            self.choose_name(name)

    def search(self):
        names = self.screen.app.db.search(self.text, 12) if len(self.text.strip()) >= 2 else []
        if self.legendary_first and names:
            store = self.screen.store

            def legendary(n):
                c = store.default_printing(n)
                return 0 if c and "Legendary" in (c.get("type_line") or "") else 1
            names.sort(key=legendary)
        self.matches, self.sel = names[:8], 0

    def choose_name(self, name):
        self.prints = self.screen.store.printings(name)
        self.step, self.pscroll = "printing", 0
        if len(self.prints) == 1:
            self.pick(self.prints[0])

    def pick(self, card):
        finishes = (card.get("finishes") or "nonfoil").split(",")
        finish = self.finish if self.finish in finishes else finishes[0]
        self.done = True
        self.on_pick(card, finish)

    def draw(self, canvas_bgr):
        import numpy as np
        from PIL import Image
        H, W = design_size(canvas_bgr)
        p = Painter(W, H)
        p.img = Image.fromarray(cv2.cvtColor((canvas_bgr * 0.35).astype(np.uint8), cv2.COLOR_BGR2RGB))
        p.d = SmoothDraw(p.img)
        bw, bh = 620, 470
        x0, y0 = (W - bw) // 2, (H - bh) // 2
        x1, y1 = x0 + bw, y0 + bh
        p.d.rounded_rectangle((x0, y0, x1, y1), radius=14, fill=CARD_BG, outline=BUTTON_HI)
        p.text((x0 + 24, y0 + 22), self.title, font="name", fill=YELLOW, width=bw - 48)
        y = y0 + 58
        if self.step == "name":
            p.input_box((x0 + 24, y, x1 - 24, y + 40), self.text, "Type the card name...", True, None)
            y += 52
            if not self.matches and len(self.text.strip()) >= 2:
                p.text((x0 + 24, y), "No card by that name", font="body", fill=MUTED)
            for i, n in enumerate(self.matches):
                p.button((x0 + 24, y, x1 - 24, y + 32), n, ("name", n), style="selected" if i == self.sel else "normal")
                y += 36
        else:
            name = self.prints[0]["name"] if self.prints else ""
            p.text((x0 + 24, y), f"{name}: {len(self.prints)} printing{'s' if len(self.prints) != 1 else ''} - "
                                 "pick yours (the first is a sensible default)", font="small", fill=MUTED, width=bw - 48)
            y += 24
            fx = x0 + 24
            for f in FINISHES:
                w = p.f["label"].getlength(finish_label(f)) + 20
                p.button((fx, y, fx + w, y + 26), finish_label(f), ("finish", f),
                         style="selected" if f == self.finish else "ghost", font="label")
                fx += w + 4
            y += 34
            vis = 8
            self.pscroll = max(0, min(self.pscroll, max(0, len(self.prints) - vis)))
            for c in self.prints[self.pscroll:self.pscroll + vis]:
                p.d.rounded_rectangle((x0 + 24, y, x1 - 24, y + 32), radius=8, fill=BUTTON)
                p.paste(self.screen.images.small(c["id"], c.get("image_small"), 20, 28), x0 + 30, y + 2, 20, 28, radius=2)
                p.text((x0 + 60, y + 16), f"{c.get('set_name') or ''}", font="row", anchor="lm", width=300)
                p.text((x0 + 370, y + 16), f"{c['set_code'].upper()} #{num(c['collector_number'])}", font="small",
                       fill=MUTED, anchor="lm")
                p.text((x0 + 470, y + 16), (c.get("released_at") or "")[:4], font="small", fill=MUTED, anchor="lm")
                p.text((x1 - 34, y + 16), self.screen.money(float(c.get("usd") or 0)) if c.get("usd") else "-",
                       font="small", fill=MUTED, anchor="rm")
                p.hit((x0 + 24, y, x1 - 24, y + 32), ("print", c["id"]))
                y += 36
            if len(self.prints) > vis:
                p.text((x0 + 24, y1 - 70), f"{self.pscroll + 1}-{min(len(self.prints), self.pscroll + vis)} of "
                                           f"{len(self.prints)} (mouse wheel to scroll)", font="small", fill=MUTED)
        by = y1 - 50
        if self.step == "printing":
            p.button((x0 + 24, by, x0 + 124, by + 34), "< Back", ("back", None))
        p.button((x1 - 124, by, x1 - 24, by + 34), "Cancel", ("btn", None))
        self.hits = p.hits
        return p.to_bgr()

    def click(self, x, y):
        for x0, y0, x1, y1, a in self.hits:
            if x0 <= x <= x1 and y0 <= y <= y1 and a:
                kind, v = a
                if kind == "name":
                    self.choose_name(v)
                elif kind == "print":
                    self.pick(next(c for c in self.prints if c["id"] == v))
                elif kind == "finish":
                    self.finish = v
                elif kind == "back":
                    self.step = "name"
                elif kind == "btn":
                    self.done = True
                return

    def wheel(self, delta):
        self.pscroll += -3 if delta > 0 else 3

    def key(self, key):
        if key == 27:
            self.done = True
        elif self.step == "name":
            if key == 13 and self.matches:
                self.choose_name(self.matches[self.sel])
            elif key == 0x260000:
                self.sel = max(0, self.sel - 1)
            elif key == 0x280000:
                self.sel = min(len(self.matches) - 1, self.sel + 1)
            elif key == 8:
                self.text = self.text[:-1]
                self.search()
            elif 32 <= key < 127:
                self.text += chr(key)
                self.search()
        elif key == 13 and self.prints:
            self.pick(self.prints[self.pscroll])
        elif key == 8:
            self.step = "name"


class DeckImportPreview(Dialog):
    """Preview of a decklist import - nothing is written until Import is pressed."""

    def __init__(self, screen, parsed, into, name):
        super().__init__("Import preview")
        self.screen, self.parsed, self.into, self.name, self.scroll = screen, parsed, into, name, 0

    def draw(self, canvas_bgr):
        import numpy as np
        from PIL import Image
        H, W = design_size(canvas_bgr)
        p = Painter(W, H)
        p.img = Image.fromarray(cv2.cvtColor((canvas_bgr * 0.35).astype(np.uint8), cv2.COLOR_BGR2RGB))
        p.d = SmoothDraw(p.img)
        x0, y0, x1, y1 = 120, 30, W - 120, H - 30
        p.d.rounded_rectangle((x0, y0, x1, y1), radius=14, fill=CARD_BG, outline=BUTTON_HI)
        target = (self.screen.app.userdb.deck(self.into) or {}).get("name") if self.into else f"a new deck '{self.name}'"
        p.text((x0 + 24, y0 + 20), f"Import into {target}", font="name", fill=YELLOW, width=x1 - x0 - 48)
        ok = [r for r in self.parsed if r["card"]]
        bad = [r for r in self.parsed if not r["card"]]
        guessed = [r for r in ok if r["status"] == "name"]
        y = y0 + 54
        p.text((x0 + 24, y), f"{sum(r['quantity'] for r in ok)} cards found", fill=GREEN)
        p.text((x0 + 220, y), f"{len(guessed)} with the printing guessed (change later)", fill=YELLOW if guessed else MUTED)
        p.text((x1 - 24, y), f"{len(bad)} not recognised", fill=RED if bad else MUTED, anchor="ra")
        y += 30
        rows = sorted(self.parsed, key=lambda r: (r["card"] is not None, r["role"] not in ("commander", "partner")))
        vis = (y1 - 80 - y) // 26
        self.scroll = max(0, min(self.scroll, max(0, len(rows) - vis)))
        for r in rows[self.scroll:self.scroll + vis]:
            card = r["card"] or {}
            status = {"id": ("Exact", GREEN), "set": ("Exact", GREEN), "name": ("Name", YELLOW),
                      "none": ("Not found", RED)}[r["status"]]
            p.text((x0 + 24, y), status[0], font="small", fill=status[1])
            p.text((x0 + 104, y), f"{r['quantity']}", font="small")
            p.text((x0 + 134, y), card.get("name") or r["name"], font="small", width=330,
                   fill=YELLOW if r["role"] in ("commander", "partner") else TEXT)
            p.text((x0 + 474, y), r["role"] if r["role"] != "main" else "", font="small", fill=MUTED)
            if card:
                p.text((x0 + 574, y), f"{card['set_code'].upper()} #{num(card['collector_number'])} "
                                      f"{finish_label(r['finish'])}", font="small", fill=MUTED, width=x1 - x0 - 600)
            y += 26
        if len(rows) > vis:
            p.text((x0 + 24, y1 - 66), f"{self.scroll + 1}-{min(len(rows), self.scroll + vis)} of {len(rows)} lines "
                                       "(mouse wheel to scroll)", font="small", fill=MUTED)
        cmd = next((r["card"]["name"] for r in ok if r["role"] == "commander"), None)
        twin = next((d["name"] for d in self.screen.decks if cmd and not self.into and d["commander"] == cmd), None)
        p.text((x0 + 24, y1 - 40), f"You already have this commander's deck ({twin}). This adds a second deck, and "
                                   "its cards again." if twin else f"The cards also go into "
                                   f"{self.screen.app.destination_name()}. Free copies you own are used first.",
               font="small", fill=YELLOW if twin else TEXT, width=x1 - x0 - 370)
        n = sum(r["quantity"] for r in ok)
        p.button((x1 - 24 - 200, y1 - 50, x1 - 24, y1 - 16), f"Import {n} cards", ("btn", True),
                 style="primary" if n else "disabled")
        p.button((x1 - 24 - 310, y1 - 50, x1 - 24 - 210, y1 - 16), "Cancel", ("btn", None))
        self.hits = p.hits
        return p.to_bgr()

    def click(self, x, y):
        for x0, y0, x1, y1, a in self.hits:
            if x0 <= x <= x1 and y0 <= y <= y1 and a and a[0] == "btn":
                self.finish(a[1])
                return

    def wheel(self, delta):
        self.scroll += -5 if delta > 0 else 5

    def key(self, key):
        if key == 27:
            self.finish(None)
        elif key == 13:
            self.finish(True)

    def finish(self, value):
        self.done = True
        if not value:
            return
        sc = self.screen
        deck = self.into
        if deck is None:
            deck = sc._guard(sc.store.create_deck, self.name or "Imported deck")
            if deck is FAILED:
                return
        n = sc._guard(sc.store.commit_import, deck, self.parsed, physical=True)
        added = sc._guard(sc.store.collect, deck, sc.app.destination_id()) if n is not FAILED else FAILED
        if added is not FAILED:
            sc.app.toast(f"Imported {n} cards - {added} new in your Collection", GREEN)
        sc.open_deck(deck)


class DeckPicker(Dialog):
    """Choose a deck by its commander's picture. A green mark shows which decks have swaps saved."""

    def __init__(self, screen, on_done):
        super().__init__("Which deck?")
        self.screen, self.pick, self.scroll = screen, on_done, 0
        import advisor
        store, db = screen.store, screen.app.userdb
        bracket = brackets.of_decks(store.conn)
        self.items = []
        for d in store.deck_list():
            n = (bracket.get(d["deck_id"]) or {}).get("number") or 0
            rows = [r for r in store.deck_cards(d["deck_id"]) if r["role"] in ("commander", "partner", "main")]
            saved = advisor.saved_swaps(db, d["deck_id"], n or 2, rows) if advisor.load_state(db, d["deck_id"]) else []
            self.items.append((d, n, len(saved[0]["swaps"]) if saved else 0))
        self.items.sort(key=lambda t: t[1] or 9)

    def draw(self, canvas_bgr):
        p, W, H = over(canvas_bgr)
        cols, w = 7, 166
        h, step = w * 88 / 63, w * 88 / 63 + 50
        fit = max(1, int((H - 120) // step))
        rows = -(-len(self.items) // cols)
        self.scroll = max(0, min(self.scroll, rows - fit))
        bw, bh = cols * (w + 14) + 34, 70 + min(rows, fit) * step + 14
        x0, y0 = (W - bw) / 2, max(8, (H - bh) / 2)
        p.d.rounded_rectangle((x0, y0, x0 + bw, y0 + bh), radius=16, fill=CARD_BG, outline=BUTTON_HI)
        p.text((x0 + 24, y0 + 36), self.title, font="title", anchor="lm")
        if rows > fit:
            p.text((x0 + 200, y0 + 38), "scroll for more", font="body", fill=MUTED, anchor="lm")
        p.button((x0 + bw - 60, y0 + 14, x0 + bw - 16, y0 + 58), "", ("btn", None), icon="no")
        for i, (d, n, saved) in enumerate(self.items[self.scroll * cols:(self.scroll + fit) * cols]):
            x, y = x0 + 24 + i % cols * (w + 14), y0 + 70 + i // cols * step
            if d["deck_id"] == self.screen.deck_id:
                p.d.rounded_rectangle((x - 4, y - 4, x + w + 4, y + h + 4), radius=12, fill=GREEN)
            p.paste(self.screen.images.small(d.get("commander_scryfall_id"), d.get("commander_image"), w, round(h)), x, y, w, h, radius=9)
            if n:
                p.badge(x + w - 6, y + h - 42, n)
            if saved:
                p.chip(x + 6, y + h - 32, str(saved), GREEN, fill=(16, 42, 32), icon="saved")
            p.text((x + w / 2, y + h + 20), d["name"], font="rowb", anchor="mm", width=w)
            p.hit((x, y, x + w, y + h + 36), ("btn", d["deck_id"]))
        self.hits = p.hits
        return p.to_bgr()

    def wheel(self, delta):
        self.scroll += -1 if delta > 0 else 1

    def finish(self, value):
        self.done = True
        self.pick(value)


def _wrap(p, text, font, width):
    f = p.f[font]
    words, lines, cur = str(text).split(), [], ""
    for w in words:
        trial = (cur + " " + w).strip()
        if f.getlength(trial) <= width or not cur:
            cur = trial
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines or [""]
