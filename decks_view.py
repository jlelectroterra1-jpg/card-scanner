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
from ui import (design_size, fit_picture, px, SmoothDraw, BG, BUTTON, BUTTON_HI, CARD_BG, EDGE, GOLD, GREEN, MUTED, RED, ROW_SEL, TEXT, YELLOW, Dialog,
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
OWN_SHORT = {"exact": "Owned - exact", "different_finish": "Owned - other finish",
             "different_printing": "Owned - other printing", "deck_only": "Deck only",
             "available": "In Collection (link)", "in_use": "In another deck", "missing": "Not owned"}
LIST_X0, LIST_X1, PANE_X0 = 16, 930, 946
ROW_H, GROUP_H, COLS = 153, 26, 2  # the deck's cards, two side by side; three lines + two headings fit
PIC_W, PIC_H = 97, 136     # their pictures (Magic card ratio 63:88)
THUMB_W, THUMB_H = 80, 112  # pictures in Build Deck's list
WHEEL_LINES = 2  # lines of cards per mouse-wheel step in the deck card list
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
        p.text((x0, y), f"PUT IN INSTEAD ({found['at'] + 1} of {len(found['picks'])})", font="label", fill=MUTED)
        p.paste(self.images.large(card.get("id"), card.get("image_normal"), card.get("image_small")), x0, y + 20, 112, 156, radius=6)
        p.hit((x0, y + 20, x0 + 112, y + 176), ("view", card.get("id")))
        tx, yy = x0 + 124, y + 18
        p.text((tx, yy), s["add"], font="rowb", fill=GREEN, width=x1 - tx)
        yy += 21
        for text, colour, most in ((s["why"], TEXT, 5), ("You lose: " + s["loss"] if s["loss"] else "", MUTED, 2),
                                   (f"Deck would be bracket {brackets.SHORT[found['left']]}", MUTED, 1)):
            for line in (_wrap(p, text, "small", x1 - tx) if text else [])[:most]:
                p.text((tx, yy), line, font="small", fill=colour, width=x1 - tx)
                yy += 16
            yy += 2
        third = (x1 - x0 - 12) / 3
        for i, (label, action, style) in enumerate((("Swap them", "rep_yes", "primary"), ("Another one", "rep_next", "normal"), ("Never mind", "rep_no", "ghost"))):
            last = action == "rep_next" and len(found["picks"]) == 1
            p.button((x0 + i * (third + 6), y + 184, x0 + i * (third + 6) + third, y + 214), label, None if last else action,
                     style="disabled" if last else style, font="label")

    def swap_in(self, r, add):
        import advisor
        import analyser
        udb = self.app.userdb
        try:  # the collection may have changed since Claude answered
            if add not in advisor.brief(udb, self.store, self.deck_id)["owned"]:
                return self.app.toast(f"Nothing changed: you have no free copy of {add} any more", RED)
            analyser.apply_swaps(udb, self.store, self.deck_id, [dict(out=r["card_name"], into=add)])
        except (UserDBError, ValueError) as e:
            return self.app.toast(f"Nothing changed: {e}", RED)
        self.replacing.pop((self.deck_id, r["card_name"]), None)
        self.refresh()
        self.selected = next((x["id"] for x in self.rows if x["card_name"] == add), None)
        self.app.toast(f"{r['card_name']} is out, {add} is in. To undo: More, Undo last change", GREEN)

    def bracket_lines(self):
        """The front page: ('head', bracket, how many decks) and ('decks', [one or two decks])."""
        out, groups = [], {}
        for d in self.decks:
            groups.setdefault(self.brackets.get(d["deck_id"], {}).get("number", 0), []).append(d)
        for number in (2, 3, 4, 5, 0):
            decks = groups.get(number, [])
            out += [("head", number, len(decks))] if decks else []
            out += [("decks", decks[i:i + 2]) for i in range(0, len(decks), 2)]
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
        """display_rows as lines on screen: ('group', label, count) and ('cards', [one or two rows]); or ('combo', combo)."""
        if self.grouping == "combos":
            return [("combo", c) for c in self.combos()]
        out = []
        for line in self.display_rows():
            if line[0] == "group":
                out.append(line)
            elif out and out[-1][0] == "cards" and len(out[-1][1]) < COLS:
                out[-1][1].append(line[1])
            else:
                out.append(("cards", [line[1]]))
        return out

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
            text, colour = toast
            w = p.f["body"].getlength(text) + 30
            x0 = (LIST_X0 + LIST_X1 - w) / 2
            p.d.rounded_rectangle((x0, self.H - 44, x0 + w, self.H - 12), radius=16, fill=(46, 52, 75))
            p.text((x0 + 15, self.H - 28), text, fill=colour, anchor="lm")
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
        p.text((LIST_X0, 28), "Decks", font="title", anchor="lm")
        p.text((LIST_X0 + 80, 30), f"{len(self.decks)} deck{'s' if len(self.decks) != 1 else ''}", font="body",
               fill=MUTED, anchor="lm")
        x = self.W - 16
        for label, action, style in reversed([("Import Deck", "import_new", "normal"), ("New Deck", "new", "primary")]):
            w = p.f["button"].getlength(label) + 30
            p.button((x - w, 12, x, 46), label, action, style=style)
            x -= w + 8
        y = 60
        if pending:
            p.d.rounded_rectangle((LIST_X0, y, self.W - 16, y + 44), radius=10, fill=(52, 46, 30))
            p.text((LIST_X0 + 14, y + 22), f"Unfinished scan: {pending['deck_name']} - {len(pending['entries'])} cards "
                                           "scanned so far", font="body", fill=YELLOW, anchor="lm")
            p.button((self.W - 16 - 230, y + 6, self.W - 16 - 126, y + 38), "Resume", "resume_pending", style="primary")
            p.button((self.W - 16 - 118, y + 6, self.W - 24, y + 38), "Discard", "discard_pending", style="danger")
            y += 54
        if not self.decks:
            p.text((self.W / 2, y + 140), "No decks yet", font="name", anchor="mm")
            p.text((self.W / 2, y + 170), "Click New Deck, choose the commander, then Scan Deck and feed the cards "
                                          "through the scanner.", font="body", fill=MUTED, anchor="mm")
            return
        if any(b["leaders"] and not b["checked"] for b in self.brackets.values()):
            p.text((LIST_X0 + 170, 30), "Checking for combos..." if self._checking else
                   "Combos aren't checked yet. " + ("" if self.app.userdb.meta_get("player_stats") == "yes" else
                                                             "Turn on Other players' stats in Analyse."),
                   font="small", fill=YELLOW, anchor="lm")
        # two decks side by side under their bracket's heading; scrolled a line at a time
        tile_h, head_h, cols, gap = 174, 40, 2, 10
        tile_w = (self.W - 16 - LIST_X0 - gap) // cols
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
                p.text((LIST_X0 + 4, y + 21), brackets.GROUPS[line[1]], font="title", fill=GOLD, anchor="lm")
                w = p.f["title"].getlength(brackets.GROUPS[line[1]])
                p.text((LIST_X0 + w + 18, y + 23), f"{line[2]} deck{'s' if line[2] != 1 else ''}", font="body", fill=MUTED, anchor="lm")
            else:
                shown += [(d, i, y) for i, d in enumerate(line[1])]
            y += h
        for d, i, ty in shown:
            b = self.brackets.get(d["deck_id"]) or dict(number=0, changers=[])
            tx = LIST_X0 + i * (tile_w + gap)
            box = (tx, ty, tx + tile_w, ty + tile_h - 8)
            p.d.rounded_rectangle(box, radius=12, fill=CARD_BG, outline=EDGE)
            card = self.images.small(d.get("commander_scryfall_id"), d.get("commander_image"))
            if card is not None:
                p.art_banner(card, (tx + 1, ty + 1, tx + tile_w, ty + tile_h - 8), radius=11)
            p.paste(card, tx + 10, ty + 5, 112, 156, radius=7, card=d.get("commander_scryfall_id"))
            x, room = tx + 138, tile_w - 138 - 16
            p.text((x, ty + 18), d["name"], font="name", width=room - 120)
            p.text((tx + tile_w - 16, ty + 30), self.money(d["value"]), font="big", anchor="rm",
                   fill=GOLD if d["value"] >= 100 else TEXT)
            cmd = d["commander"] or "No commander yet"
            if d.get("partner"):
                cmd += " + " + d["partner"]
            p.text((x, ty + 52), cmd, font="body", fill=MUTED if d["commander"] else YELLOW, width=room)
            p.text((x, ty + 86), f"{d['card_count']} cards", font="row", fill=TEXT)
            ox = x + p.f["row"].getlength(f"{d['card_count']} cards") + 16
            p.text((ox, ty + 86), f"{d['owned']} owned", font="row", fill=GREEN)
            ox += p.f["row"].getlength(f"{d['owned']} owned") + 10
            p.text((ox, ty + 86), f"/ {d['missing']} missing", font="row", fill=RED if d["missing"] else MUTED)
            if d["card_count"]:  # how much of the deck you own
                share = min(1, d["owned"] / d["card_count"])
                p.d.rounded_rectangle((x, ty + 112, x + 220, ty + 117), radius=3, fill=BUTTON)
                if share:
                    p.d.rounded_rectangle((x, ty + 112, x + max(6, 220 * share), ty + 117), radius=3, fill=GREEN)
            n = len(b["changers"])
            k = len(b.get("combos", ()))
            combo = f", {k} combo{'s' if k != 1 else ''}" if k else ""
            p.text((x, ty + 130), (f"{n} Game Changer{'s' if n != 1 else ''}{combo} - " if b["number"] else "")
                   + f"updated {when(d['updated_at'])}", font="small", fill=MUTED)
            if b["number"]:
                self._bracket_badge(p, tx + tile_w - 16, ty + 118, b["number"])
            p.hit(box, ("open", d["deck_id"]))

    def _bracket_badge(self, p, right, y, number):
        label = brackets.SHORT[number]
        w = max(34, p.f["name"].getlength(label) + 18)
        p.d.rounded_rectangle((right - w, y, right, y + 32), radius=9, fill=GOLD)
        p.text((right - w / 2, y + 16), label, font="name", fill=(26, 20, 0), anchor="mm")

    def _deck_view(self, p, pending):
        info = self.info
        if info is None:
            return None
        # top bar
        p.button((LIST_X0, 10, LIST_X0 + 90, 44), "< Decks", "back")
        p.text((LIST_X0 + 104, 27), info["name"], font="title", anchor="lm", width=300)
        tx = LIST_X0 + 104 + min(300, p.f["title"].getlength(info["name"])) + 14
        tx = p.chip(tx, 17, info["format"].title(), MUTED)
        self._pips(p, tx + 4, 18, info["identity"])
        x = self.W - 16
        scanning_this = pending and pending["deck_id"] == self.deck_id
        full = info["count"] >= deckrules.DECK_SIZE  # nothing left to scan in, but it can be checked
        scan_label = f"Resume scan ({len(pending['entries'])})" if scanning_this else "Check my deck" if full else "Scan Deck"
        anchors = {}
        for label, action, style in reversed([(scan_label, "check" if full and not scanning_this else "scan", "primary"), ("Get swaps", "improve", "primary"),
                                              ("Add Card", "add", "normal"),
                                              ("Print Deck", "print", "normal"),
                                              ("Take apart", "apart", "normal"),
                                              ("Commander", "dd:commander", "dd"), ("More", "dd:more", "dd")]):
            w = p.f["button"].getlength(label) + (40 if style == "dd" else 28)
            if style == "dd":
                p.dropdown((x - w, 10, x, 44), label, action, active=self.open_dd == action[3:])
                anchors[action[3:]] = x - w
            else:
                p.button((x - w, 10, x, 44), label, action, style=style)
            x -= w + 8
        # summary line
        y = 56
        n = info["count"]
        if n == deckrules.DECK_SIZE:
            count_text, count_colour = f"Deck complete - {n} cards", GREEN
        elif n > deckrules.DECK_SIZE:
            count_text, count_colour = f"{n} / {deckrules.DECK_SIZE} cards - too many", YELLOW
        else:
            count_text, count_colour = f"{n} / {deckrules.DECK_SIZE} cards", TEXT
        p.text((LIST_X0, y + 14), count_text, font="name", fill=count_colour, anchor="lm")
        x = LIST_X0 + p.f["name"].getlength(count_text) + 20
        p.text((x, y + 14), self.money(info["value"]), font="name", fill=GOLD if info["value"] >= 100 else TEXT,
               anchor="lm")
        x += p.f["name"].getlength(self.money(info["value"])) + 20
        own = f"{info['owned']} owned"
        p.text((x, y + 14), own, font="body", fill=GREEN, anchor="lm")
        x += p.f["body"].getlength(own) + 10
        p.text((x, y + 14), f"{info['missing']} missing", font="body", fill=RED if info["missing"] else MUTED,
               anchor="lm")
        # grouping / sorting toggles
        gx = LIST_X1 - 12
        for label, action, on in reversed([(f"Combos ({len(self.combos())})", ("group", "combos"), self.grouping == "combos"),
                                           ("By type", ("group", "type"), self.grouping == "type"),
                                           ("All A-Z", ("group", "all"), self.grouping == "all"),
                                           ("Name", ("sort", "name"), self.sort == "name"),
                                           ("Price", ("sort", "price"), self.sort == "price")]):
            w = p.f["label"].getlength(label) + 20
            p.button((gx - w, y + 2, gx, y + 26), label, action, style="selected" if on else "ghost", font="label")
            gx -= w + (14 if label == "Name" else 4)
        self._card_list(p, y + 36)
        if self.selected is not None:
            self._card_detail(p)
        else:
            self._overview(p)
        if not self.open_dd:
            return None
        if self.open_dd == "commander":
            items = [("search_cmd", "Search for the commander"), ("scan_cmd", "Scan the commander"),
                     ("search_partner", "Search for a partner"), ("scan_partner", "Scan a partner")]
            if any(r["role"] == "partner" for r in self.rows):
                items.append(("remove_partner", "Remove the partner"))
            width = 250
        else:
            items = [("check", "Check my deck (rescan)"), ("scan_more", "Scan cards into deck")]
            if self.app.userdb.last_applied(self.deck_id):
                items.append(("undo", "Undo last change"))
            items += [("rename", "Rename deck"), ("duplicate", "Duplicate deck"), ("import_into", "Import cards into deck"),
                     ("export", "Export deck"), ("link_all", "Link owned copies now"),
                      ("own_all", "I own all these cards"), ("delete", "Delete deck")]
            width = 230
        x0 = min(anchors.get(self.open_dd, self.W - width - 16), self.W - width - 8)
        return lambda pp: pp.popup_list(x0, 48, width, items, "menu", None, max_rows=10)

    def _card_list(self, p, top):
        lines = self.grid_lines()
        heights = [GROUP_H if l[0] == "group" else ROW_H for l in lines]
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
            if y + h > self.H - 6:
                break
            if line[0] == "group":
                p.text((LIST_X0 + 4, y + 15), f"{line[1].upper()}  ({line[2]})", font="label", fill=YELLOW, anchor="lm")
                y += h
                continue
            if line[0] == "combo":
                self._combo_row(p, line[1], y)
                y += h
                continue
            w = (LIST_X1 - 14 - LIST_X0 - 8 * (COLS - 1)) // COLS
            for k, r in enumerate(line[1]):
                self._card_tile(p, r, LIST_X0 + k * (w + 8), y, w, problem)
            y += h
        self._sb["visible"] = sum(1 for i in range(self.scroll, len(lines))
                                  if top + sum(heights[self.scroll:i + 1]) <= self.H - 6)
        self._scrollbar(p)

    def _combo_row(self, p, c, y):
        """One combo: its cards, what it does, and what else you need."""
        x, right = LIST_X0, LIST_X1 - 14
        box = (x, y, right, y + ROW_H - 8)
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
                y += 22 if font == "name" else 20
        p.text((x, box[3] - 12), "Click to see how it works", font="small", fill=MUTED, anchor="ls")
        p.hit(box, ("combo", c["url"]))

    def _card_tile(self, p, r, x, y, w, problem):
        box = (x, y, x + w, y + ROW_H - 8)
        chosen, leader = r["id"] == self.selected, r["role"] in ("commander", "partner")
        p.d.rounded_rectangle(box, radius=10, fill=ROW_SEL if chosen else CARD_BG, outline=GREEN if chosen else EDGE)
        p.paste(self.images.small(r["scryfall_id"], r.get("image_small"), PIC_W, PIC_H), x + 5, y + 5, PIC_W, PIC_H,
                radius=6, card=r["scryfall_id"])
        tx, right = x + PIC_W + 18, x + w - 12
        name = r["card_name"] if r["quantity"] == 1 else f"{r['quantity']} x {r['card_name']}"
        lines = _wrap(p, name, "name", right - tx - 14)
        for j, line in enumerate(lines[:1] + ([" ".join(lines[1:])] if len(lines) > 1 else [])):
            p.text((tx, y + 9 + j * 22), line, font="name", fill=YELLOW if leader else TEXT, width=right - tx - 14)
        if r["card_name"] in problem:
            p.text((right, y + 11), "!", font="name", fill=RED, anchor="ra")
        p.text((tx, y + 58), f"{(r.get('set_code') or '').upper()} #{num(r.get('collector_number'))}", font="row",
               fill=MUTED, width=110)
        foil = (r["finish"] or "nonfoil") != "nonfoil"
        p.text((tx + 118, y + 58), finish_label(r["finish"] or "nonfoil"), font="row", fill=YELLOW if foil else MUTED)
        p.text((tx, y + 82), OWN_SHORT[r["ownership"]], font="row", fill=OWN_COLOUR[r["ownership"]], width=right - tx)
        if r["card_name"] in (self.brackets.get(self.deck_id) or {}).get("changers", ()):
            p.text((tx, y + 106), "Game Changer", font="label", fill=GOLD, anchor="lm")
        if r["card_name"] in self.protected:
            p.text((tx, y + 124), "protected", font="label", fill=GREEN, anchor="lm")
        p.text((right, y + 122), self.money(r["price"]), font="price", anchor="rm",
               fill=GOLD if r["price"] >= HIGH_VALUE else TEXT)
        p.hit(box, ("card", r["id"]))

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
    _drag = None  # offset of the pointer inside the thumb while dragging it

    def max_scroll(self):
        if self._sb is None or self._sb.get("total") != len(self.grid_lines()):
            self.render()  # (geometry of the current list)
        return self._sb["maxs"] if self._sb else 0

    def page(self):
        """Lines per Page Up / Down: the card rows that fit, minus one for overlap. Fixed
        (not "what's on screen now", which changes with group headings), so Page Down then
        Page Up comes back to the same place."""
        sb = self._sb or dict(top=0, bottom=10 * ROW_H)
        return max(1, (sb["bottom"] - sb["top"]) // ROW_H - 1)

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
        x0, y0, x1, y1 = PANE_X0, 56, self.W - 16, self.H - 10
        p.d.rounded_rectangle((x0, y0, x1, y1), radius=12, fill=CARD_BG)
        if title:
            p.text((x0 + 16, y0 + 14), title, font="name", fill=YELLOW)
        return x0, y0, x1, y1

    def _overview(self, p):
        info = self.info
        x0, y0, x1, y1 = self._pane(p)
        cmds = info["commanders"]
        if cmds:
            c = cmds[0]
            p.paste(self.images.large(c["scryfall_id"], c.get("image_normal"), c.get("image_small")), x0 + 14, y0 + 14,
                    130, 181, radius=7)
            p.hit((x0 + 14, y0 + 14, x0 + 144, y0 + 195), ("view", c["scryfall_id"]))
            if len(cmds) > 1:
                c2 = cmds[1]
                p.paste(self.images.small(c2["scryfall_id"], c2.get("image_small")), x0 + 100, y0 + 120, 60, 84,
                        radius=5)
        else:
            p.d.rounded_rectangle((x0 + 14, y0 + 14, x0 + 144, y0 + 195), radius=7, fill=BUTTON)
            p.text((x0 + 79, y0 + 104), "No commander", font="small", fill=MUTED, anchor="mm")
            p.hit((x0 + 14, y0 + 14, x0 + 144, y0 + 195), "search_cmd")
        tx = x0 + 160
        y = y0 + 16
        names = " + ".join(c["card_name"] for c in cmds) or "Choose a commander (Commander menu)"
        for line in _wrap(p, names, "rowb", x1 - tx - 12)[:3]:
            p.text((tx, y), line, font="rowb", fill=YELLOW if cmds else MUTED)
            y += 20
        y += 4
        self._pips(p, tx, y, info["identity"])
        y += 26
        p.text((tx, y), deckrules.colour_words(info["identity"]), font="small", fill=MUTED, width=x1 - tx - 12)
        y += 26
        o = info["ownership"]
        for label, value, colour in (("Exact printing", o["exact"], GREEN),
                                     ("Other printing / finish", o["different_finish"] + o["different_printing"], GREEN),
                                     ("In deck, not in Collection", o["deck_only"], YELLOW),
                                     ("Not owned / used elsewhere", info["missing"], RED)):
            p.text((tx, y), label, font="small", fill=MUTED)
            p.text((x1 - 16, y), str(value), font="rowb", fill=colour if value else MUTED, anchor="ra")
            y += 19
        y = max(y, y0 + 205) + 4
        b = self.brackets.get(self.deck_id)
        if b and b["number"]:
            top = y
            self._bracket_badge(p, x1 - 16, y + 4, b["number"])
            p.text((x0 + 16, y + 2), brackets.GROUPS[b["number"]], font="name", fill=GOLD)
            y += 26
            lines = [part for w in b["why"] for part in _wrap(p, w, "small", x1 - x0 - 90)]
            for line in lines[:3]:
                p.text((x0 + 16, y), line, font="small")
                y += 17
            p.button((x0 + 16, y + 4, x1 - 16, y + 34), f"Why is it a {brackets.SHORT[b['number']]}, and how do I change it?", "bracket", font="label")
            y += 44
            p.hit((x0 + 8, top, x1 - 8, y - 4), "bracket")
        warns = info["warnings"]
        p.text((x0 + 16, y), f"WARNINGS ({len(warns)})" if warns else "NO WARNINGS", font="label",
               fill=RED if warns else GREEN)
        y += 20
        shown = 0
        for w in warns:
            if y > y1 - 150:
                break
            lines = _wrap(p, w["text"], "small", x1 - x0 - 44)[:2]
            p.text((x0 + 16, y), "!", font="rowb", fill=RED if w["kind"] in ("legality", "colour", "duplicate") else YELLOW)
            for line in lines:
                p.text((x0 + 30, y), line, font="small")
                y += 17
            y += 3
            shown += 1
        if shown < len(warns):
            p.text((x0 + 30, y), f"... and {len(warns) - shown} more", font="small", fill=MUTED)
            y += 20
        y = max(y + 6, y1 - 130)
        p.text((x0 + 16, y), "MOST VALUABLE", font="label", fill=MUTED)
        y += 20
        for r in info["top"]:
            if y > y1 - 20:
                break
            p.text((x0 + 16, y), r["card_name"], font="small", width=x1 - x0 - 120)
            p.text((x1 - 16, y), self.money(r["price"]), font="rowb", fill=GOLD if r["price"] >= HIGH_VALUE else TEXT,
                   anchor="ra")
            p.hit((x0 + 10, y - 2, x1 - 10, y + 18), ("card", r["id"]))
            y += 20

    def _card_detail(self, p):
        r = next((x for x in self.rows if x["id"] == self.selected), None)
        if r is None:
            return self._overview(p)
        x0, y0, x1, y1 = self._pane(p)
        p.button((x1 - 34, y0 + 8, x1 - 8, y0 + 34), "x", "close")
        iw, ih = 150, 209
        p.paste(self.images.large(r["scryfall_id"], r.get("image_normal"), r.get("image_small")), x0 + 14, y0 + 14,
                iw, ih, radius=7)
        p.hit((x0 + 14, y0 + 14, x0 + 14 + iw, y0 + 14 + ih), ("view", r["scryfall_id"]))  # click = large viewer
        tx, tw = x0 + 14 + iw + 14, x1 - (x0 + 14 + iw + 14) - 40
        y = y0 + 16
        for line in _wrap(p, r["card_name"], "name", tw + 30)[:2]:
            p.text((tx, y), line, font="name")
            y += 22
        p.text((tx, y + 2), r.get("set_name") or "", font="small", fill=MUTED, width=tw + 30)
        y += 20
        p.text((tx, y + 2), f"{(r.get('set_code') or '').upper()} #{num(r.get('collector_number'))} - "
                            f"{(r.get('rarity') or '').title()}", font="small", fill=MUTED, width=tw + 30)
        y += 20
        p.text((tx, y + 2), r.get("type_line") or "", font="small", fill=MUTED, width=tw + 30)
        y += 22
        self._pips(p, tx, y + 2, r.get("color_identity") or "", size=16)
        y += 26
        p.text((tx, y), self.money(r["price"]), font="big", fill=GOLD if r["price"] >= HIGH_VALUE else TEXT)
        y += 34
        p.text((tx, y), f"each - total {self.money(r['value'])}", font="small", fill=MUTED)
        y += 22
        p.text((tx, y), OWNERSHIP_LABELS[r["ownership"]], font="rowb", fill=OWN_COLOUR[r["ownership"]],
               width=tw + 30)
        # ownership details
        y = y0 + 14 + ih + 10
        copies = self.store.copies(r["card_name"])
        owned = sum(c["quantity"] for c in copies)
        free = sum(c["available"] for c in copies)
        p.text((x0 + 16, y), f"Owned: {owned}   Available: {free}", font="body", fill=TEXT if owned else MUTED)
        y += 22
        used = {}
        for c in copies:
            for u in c["used_in"]:
                used[u["name"]] = used.get(u["name"], 0) + u["copies"]
        if used:
            text = "Used in: " + ", ".join(f"{n} ({q})" for n, q in used.items())
            for line in _wrap(p, text, "small", x1 - x0 - 32)[:2]:
                p.text((x0 + 16, y), line, font="small", fill=MUTED)
                y += 18
        y += 4
        # editing
        lx, vx = x0 + 16, x0 + 110
        p.text((lx, y + 14), "Quantity", font="small", fill=MUTED, anchor="lm")
        p.button((vx, y, vx + 32, y + 28), "-", "qty-")
        p.text((vx + 52, y + 14), str(r["quantity"]), font="name", anchor="mm")
        p.button((vx + 72, y, vx + 104, y + 28), "+", "qty+")
        y += 34
        p.text((lx, y + 14), "Finish", font="small", fill=MUTED, anchor="lm")
        avail = [f for f in (r.get("available_finishes") or "nonfoil").split(",") if f in FINISHES]
        bx = vx
        for f in avail:
            w = p.f["label"].getlength(finish_label(f)) + 20
            p.button((bx, y, bx + w, y + 28), finish_label(f), ("finish", f),
                     style="selected" if f == (r["finish"] or "nonfoil") else "ghost", font="label")
            bx += w + 4
        y += 34
        found = self.replacing.get((self.deck_id, r["card_name"])) if r["role"] == "main" else None
        if found and found.get("picks"):
            return self._replacement(p, x0 + 16, x1 - 16, y + 4, r["card_name"], found)
        half = (x1 - x0 - 32 - 6) / 2
        p.button((x0 + 16, y, x0 + 16 + half, y + 28), "Change printing", "printing", font="label")
        if r["collection_item_id"]:
            p.button((x0 + 22 + half, y, x1 - 16, y + 28), "Unlink copy", "unlink", font="label")
        elif r["ownership"] == "available":
            p.button((x0 + 22 + half, y, x1 - 16, y + 28), "Link owned copy", "link", style="primary", font="label")
        else:
            p.button((x0 + 22 + half, y, x1 - 16, y + 28), "Link owned copy", None, style="disabled", font="label")
        y += 34
        if r["role"] in ("commander", "partner"):
            p.button((x0 + 16, y, x0 + 16 + half, y + 28), "Make main-deck card", ("role", "main"), font="label")
        else:
            p.button((x0 + 16, y, x0 + 16 + half, y + 28), "Make commander", ("role", "commander"), font="label")
        if r["role"] != "partner":
            p.button((x0 + 22 + half, y, x1 - 16, y + 28), "Make partner", ("role", "partner"), font="label")
        if r["role"] == "main":
            y += 34
            if r["card_name"] in self.protected:
                p.button((x0 + 16, y, x1 - 16, y + 28), "Protected from cut suggestions - Unprotect",
                         ("protect", False), font="label")
            else:
                p.button((x0 + 16, y, x1 - 16, y + 28), "Protect from cuts (the analyser will never suggest cutting it)",
                         ("protect", True), font="label")
            y += 34
            p.button((x0 + 16, y, x1 - 16, y + 32), "Finding a card you own... this takes about a minute" if found == {} else "Find a replacement",
                     None if found == {} else "replace", style="disabled" if found == {} else "primary")
            if found and found.get("error"):
                p.text((x0 + 16, y + 38), found["error"], font="small", fill=YELLOW, width=x1 - x0 - 32)
        y = y1 - 40
        p.button((x0 + 16, y, x1 - 16, y + 30), "Remove from deck", "remove", style="danger")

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
        {"search_cmd": lambda: self.pick_commander(False), "scan_cmd": lambda: self.app.start_commander_scan(
            self.deck_id, False), "search_partner": lambda: self.pick_commander(True),
         "scan_partner": lambda: self.app.start_commander_scan(self.deck_id, True),
         "remove_partner": self.remove_partner, "rename": self.rename, "duplicate": self.duplicate,
         "import_into": lambda: self.import_deck(into=self.deck_id), "export": self.export,
         "check": lambda: self.action("check"), "scan_more": lambda: self.action("scan"),
         "undo": lambda: confirm_undo(self.app, self.store, self.deck_id, self.refresh),
         "link_all": self.link_all, "own_all": self.own_all, "delete": self.delete}.get(item, lambda: None)()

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
        if action == "print":
            return self.print_deck()
        if action == "bracket":
            return self.explain_bracket()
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

    def explain_bracket(self):
        b = self.brackets[self.deck_id]
        lines = [f"- {s}" if s != h else h.upper() for h, said in b["explain"] for s in [h] + said]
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
