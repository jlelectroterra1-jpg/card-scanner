"""The Collection tab: browse, search, filter, sort and edit your permanent collection.

Drawn with ui.Painter like the rest of the app. Only the rows on screen are drawn and
only their thumbnails are loaded, so 50,000 cards stay quick; the big card picture is
fetched from Scryfall in the background the first time you open a card."""
import os
import threading
from collections import OrderedDict

import cv2
import requests

from collection import (COLOURS, CONDITION_LABELS, RARITIES, SORTS, TYPES, CollectionStore, finish_label)
from currency import display_currency
from ui import (DARK, card_grid, design_size, fit_picture, px, SmoothDraw, BG, BUTTON, BUTTON_HI, CARD_BG, GOLD, GREEN, MUTED, RARITY, RED, TEXT, YELLOW,
                Dialog, Painter, open_folder)
from userdb import CONDITIONS, FINISHES, UserDBError

HERE = os.path.dirname(os.path.abspath(__file__))
IMG_DIR = os.path.join(HERE, "data", "img")
LARGE_DIR = os.path.join(HERE, "data", "img_large")
HIGH_VALUE = 5.0
COND_SHORT = {"mint": "M", "near_mint": "NM", "lightly_played": "LP", "moderately_played": "MP",
              "heavily_played": "HP", "damaged": "DMG"}
PAGE_KEYS = {0x210000: "pgup", 0x220000: "pgdn", 0x240000: "home", 0x230000: "end",
             0x260000: "up", 0x280000: "down"}

FAILED = object()  # what _guard returns when a change was refused

LIST_X0, LIST_X1 = 16, 930
PANE_X0 = 946
TOOLBAR_Y, LIST_Y0, STRIP = 64, 118, 30  # the line of words under each card picture is STRIP high


class CollectionScreen:
    zooms = ()  # see ui.Painter.zooms

    def __init__(self, app, width, height, store=None):
        self.app = app
        self.W, self.H = width, height
        self.store = store or CollectionStore(app.userdb)
        self.collection_id = None  # None = every box together
        self.in_decks = False  # show only cards that are in a deck
        self.search, self.focus = "", None
        self.filters = {}  # rarity / colour / type
        self.sort = "value"
        self.scroll, self.selected, self.open_dd = 0, None, None
        self.ids, self.summary_data, self.stats_data = [], {}, None
        self._stats_key = None
        self.data_version = 0  # bumped whenever cards are added/edited/removed
        self.version = 0
        self._key = self._cache = None
        self._rows_key, self._rows = None, []
        self.thumbs = OrderedDict()
        self._fetching = set()
        self.refresh()

    # ---- data -----------------------------------------------------------------

    @property
    def visible_cards(self):
        cols, row_h, _, _ = self.grid
        return max(1, (self.H - LIST_Y0 - 24) // row_h) * cols

    @property
    def grid(self):
        """(cards side by side, height of a row, picture width, picture height) for this window."""
        return card_grid(LIST_X1 - 18 - LIST_X0, self.H - LIST_Y0 - 24, STRIP)

    def clamp(self, i):
        """The first card to show so card i's line is on top: a whole line, never past the end."""
        cols = self.grid[0]
        last = max(0, -(-(len(self.ids) - self.visible_cards) // cols) * cols)
        return max(0, min(i // cols * cols, last))

    def query_filter(self):
        return dict(collection_id=self.collection_id, in_decks=self.in_decks, search=self.search, **self.filters)

    def refresh(self, data_changed=True):
        """Re-run the query. data_changed=False (search/filter/sort changes) keeps the
        statistics, which describe the whole collection, instead of recomputing them."""
        if data_changed:
            self.data_version += 1
        self.ids = self.store.query_ids(self.query_filter(), self.sort)
        self.summary_data = self.store.summary(self.query_filter())
        self.scroll = self.clamp(self.scroll)
        if self.selected is not None and self.selected not in set(self.ids):
            self.selected = None
        self.bump()

    def bump(self):
        self.version += 1

    def visible(self):
        key = (self.version, self.scroll)
        if key != self._rows_key:
            self._rows = self.store.rows(self.ids[self.scroll:self.scroll + self.visible_cards + self.grid[0]])  # and one row cut off, to show there is more
            self._rows_key = key
        return self._rows

    def selected_row(self):
        if self.selected is None:
            return None
        rows = self.store.rows([self.selected])
        return rows[0] if rows else None

    def money(self, usd):
        return self.app.money(usd)

    # ---- images (lazy) -----------------------------------------------------------

    def thumb(self, row):
        sid = row["scryfall_id"]
        if sid in self.thumbs:
            self.thumbs.move_to_end(sid)
            return self.thumbs[sid]
        path = os.path.join(IMG_DIR, sid + ".jpg")
        img = cv2.imread(path) if os.path.exists(path) else None
        if img is None:
            self._fetch(row.get("image_small"), path)
            return None
        img = fit_picture(img, *(px(v) for v in self.grid[2:]))
        self.thumbs[sid] = img
        if len(self.thumbs) > 600:
            self.thumbs.popitem(last=False)
        return img

    def large(self, row):
        sid = row["scryfall_id"]
        path = os.path.join(LARGE_DIR, sid + ".jpg")
        if os.path.exists(path):
            img = cv2.imread(path)
            if img is not None:
                return img
        self._fetch(row.get("image_normal"), path)
        small = os.path.join(IMG_DIR, sid + ".jpg")
        return cv2.imread(small) if os.path.exists(small) else None  # small one until the big one arrives

    def _fetch(self, url, path):
        """Download an image in the background; redraw when it arrives."""
        if not url or path in self._fetching or len(self._fetching) > 6:
            return
        self._fetching.add(path)

        def run():
            try:
                os.makedirs(os.path.dirname(path), exist_ok=True)
                data = requests.get(url, headers={"User-Agent": "HomeCardScanner/0.2"}, timeout=20).content
                with open(path + ".part", "wb") as f:
                    f.write(data)
                os.replace(path + ".part", path)
                self.thumbs.pop(os.path.basename(path)[:-4], None)
                self.bump()
            except (requests.RequestException, OSError):
                pass
            finally:
                self._fetching.discard(path)
        threading.Thread(target=run, daemon=True).start()

    # ---- drawing -----------------------------------------------------------------

    def render(self):
        toast = self.app.toast_text()
        key = (self.version, self.scroll, self.selected, self.open_dd, self.focus, self.search, toast,
               display_currency(self.app.settings))
        if key == self._key and self._cache is not None:
            return self._cache
        p = Painter(self.W, self.H, BG)
        popup = self._header(p)
        self._list(p)
        if self.selected is not None:
            self._detail(p)
        else:
            self._stats(p)
        if popup:
            popup(p)
        if toast:
            p.toast(*toast, LIST_X0, LIST_X1)
        self.zooms = [] if popup else p.zooms
        self._key, self._cache = key, (p.to_bgr(), p.hits)
        return self._cache

    def _collections(self):
        return self.app.userdb.collections()

    def _collection_name(self):
        if self.collection_id is None:
            return "All my cards"
        for c in self._collections():
            if c["id"] == self.collection_id:
                return c["name"]
        return "?"

    def _header(self, p):
        name = "Cards in decks" if self.in_decks else self._collection_name()
        p.dropdown((LIST_X0, 10, 290, 54), name, "dd:collection", active=self.open_dd == "collection")
        s = self.summary_data
        text = f"{s.get('cards', 0):,} cards"
        p.text((310, 32), text, font="title", anchor="lm")
        p.text((326 + p.f["title"].getlength(text), 32), self.money(s.get("value", 0)), font="title", anchor="lm", fill=GOLD)
        x = self.W - 16
        w = p.button_w("More", "more")
        p.button((x - w, 10, x, 54), "More", "dd:more", style="selected" if self.open_dd == "more" else "normal", icon="more")
        sort_label = SORTS[self.sort][0]
        sw = p.f["button"].getlength(sort_label) + 74
        sx = x - w - 8
        p.dropdown((sx - sw, 10, sx, 54), "", "dd:sort", active=self.open_dd == "sort")
        p.icon(sx - sw + 22, 33, "sort", 18, MUTED)
        p.text((sx - sw + 40, 32), sort_label, font="button", anchor="lm")

        # toolbar: search, colours, type, rarity, tick boxes
        y0, y1 = TOOLBAR_Y, TOOLBAR_Y + 42
        p.input_box((LIST_X0, y0, 290, y1), self.search, "Search a card", self.focus == "search", "search")
        x = 304
        from decks_view import PIP
        for c, label in COLOURS.items():
            on = self.filters.get("colour") == c
            cx, cy = x + 17, (y0 + y1) / 2
            if on:
                p.d.ellipse((cx - 20, cy - 20, cx + 20, cy + 20), fill=GREEN)
            colour = PIP.get(c, (170, 170, 175) if c == "C" else GOLD)
            p.d.ellipse((cx - 16, cy - 16, cx + 16, cy + 16), fill=colour)
            p.text((cx, cy), c if c != "M" else "+", font="name", fill=DARK, anchor="mm")
            p.hit((x - 2, y0, x + 36, y1), ("pick:colour", None if on else c))
            x += 40
        x += 10
        anchors = {}
        for dd, label in (("type", "Type"), ("rarity", "Rarity")):
            text = (self.filters.get(dd) or label).title()
            w = p.f["button"].getlength(text) + 40
            p.dropdown((x, y0, x + w, y1), text, f"dd:{dd}", active=dd in self.filters or self.open_dd == dd)
            anchors[dd] = x
            x += w + 8
        for key, label in (("no_lands", "Hide lands"), ("spare", "Hide cards in decks")):
            p.tick_box((x + 8, y0 + 8, x + 34, y0 + 34), key in self.filters, ("tick", key))
            p.text((x + 42, y0 + 21), label, font="button", anchor="lm")
            w = 42 + p.f["button"].getlength(label)
            p.hit((x + 34, y0, x + w, y1), ("tick", key))  # the words work too
            x += w + 12
        if self.filters or self.search:
            p.button((x, y0, x + p.button_w("Clear", "no"), y1), "Clear", "clear", icon="no")

        if not self.open_dd:
            return None
        dd = self.open_dd
        if dd == "collection":
            items = [(False, "All my cards"), (True, "Cards in decks")]
            sel, top, width = self.in_decks, 58, 274
        elif dd == "rarity":
            items = [(None, "All rarities")] + [(r, r.title()) for r in RARITIES]
            sel, top, width = self.filters.get("rarity"), y1 + 4, 190
        elif dd == "type":
            items = [(None, "All types")] + [(t, t) for t in TYPES]
            sel, top, width = self.filters.get("type"), y1 + 4, 190
        elif dd == "more":
            items = [("refresh", "Refresh prices", "refresh"), ("sets", "Worth by set", "chart"), ("import", "Import a file", "get"),
                     ("export", "Export", "send"), ("manage", "My collections", "settings")]
            sel, top, width = None, 58, 260
        else:
            items = [(k, v[0]) for k, v in SORTS.items()]
            sel, top, width = self.sort, 58, 260
        x = anchors.get(dd, LIST_X0 if dd == "collection" else self.W)
        return lambda pp: pp.popup_list(min(x, self.W - width - 16), top, width, items, f"pick:{dd}", sel, max_rows=14)

    def _list(self, p):
        x0, x1, y = LIST_X0, LIST_X1, LIST_Y0
        rows = self.visible()
        if not rows:
            msg = ("No cards found. Try Clear." if (self.search or self.filters)
                   else "No cards in decks yet." if self.in_decks
                   else "No cards yet. Scan some, then press Add to Collection.")
            p.icon((x0 + x1) / 2, y + 110, "search", 60, MUTED)
            p.text(((x0 + x1) / 2, y + 180), msg, font="name", fill=MUTED, anchor="mm")
        cols, row_h, pw, ph = self.grid
        step = (x1 - 18 - x0 - pw - 6) / max(1, cols - 1)
        for i, r in enumerate(rows):
            cx, cy = x0 + 3 + i % cols * step, y + 3 + i // cols * row_h
            if r["id"] == self.selected:
                p.d.rounded_rectangle((cx - 3, cy - 3, cx + pw + 3, cy + ph + 3), radius=11, fill=GREEN)
            img = self.thumb(r)
            p.paste(img, cx, cy, pw, ph, radius=8, card=r["scryfall_id"])
            if img is None:
                p.lines(cx + 8, cy + 10, r["card_name"], "small", width=pw - 16, most=4)
            if r["quantity"] > 1:
                p.d.rounded_rectangle((cx + pw - 40, cy + ph - 30, cx + pw - 5, cy + ph - 5), radius=8, fill=(14, 16, 25))
                p.text((cx + pw - 22, cy + ph - 18), f"x{r['quantity']}", font="rowb", anchor="mm")
            price = r["market_price"]
            each = self.money(price) if price is not None else "no price"
            p.text((cx + pw - 2, cy + ph + 15), each, font="rowb", anchor="rm", fill=GOLD if (price or 0) >= HIGH_VALUE else TEXT)
            note = finish_label(r["finish"]) if r["finish"] != "nonfoil" else COND_SHORT.get(r["condition"], "") if r["condition"] != "near_mint" else ""
            p.text((cx + 2, cy + ph + 15), note, font="label", fill=YELLOW, anchor="lm")
            p.hit((cx, cy, cx + pw, cy + ph + 28), ("row", r["id"]))
        # scrollbar
        n, vis = len(self.ids), self.visible_cards
        track = (x1 - 8, y, x1 - 1, y + vis // cols * row_h - 8)
        p.d.rounded_rectangle(track, radius=3, fill=CARD_BG)
        if n > vis:
            h = max(28, (track[3] - track[1]) * vis / n)
            top = track[1] + (track[3] - track[1] - h) * self.scroll / max(1, self.clamp(n))
            p.d.rounded_rectangle((track[0], top, track[2], top + h), radius=3, fill=BUTTON_HI)
            p.hit((track[0] - 6, track[1], track[2] + 4, track[3]), "scrollbar")

    def _pane_box(self, p):
        x0, y0, x1, y1 = PANE_X0, TOOLBAR_Y + 54, self.W - 16, self.H - 10
        p.d.rounded_rectangle((x0, y0, x1, y1), radius=14, fill=CARD_BG)
        return x0, y0, x1, y1

    def _detail(self, p):
        r = self.selected_row()
        if r is None:
            return self._stats(p)
        x0, y0, x1, y1 = self._pane_box(p)
        left, right = x0 + 16, x1 - 16
        p.button((x1 - 46, y0 + 8, x1 - 8, y0 + 46), "", "close", style="ghost", icon="no")
        ih = max(150, min(270, y1 - y0 - 290))
        iw = round(ih * 63 / 88)
        p.paste(self.large(r), left, y0 + 16, iw, ih, radius=9, card=r["scryfall_id"])
        p.hit((left, y0 + 16, left + iw, y0 + 16 + ih), ("view", r["scryfall_id"]))  # click = large viewer
        tx = left + iw + 16
        y = p.lines(tx, y0 + 16, r["card_name"], "name", width=x1 - 50 - tx, most=3)
        price = r["market_price"]
        p.text((tx, y + 4), self.money(price) if price is not None else "no price", font="big", fill=GOLD if (price or 0) >= HIGH_VALUE else TEXT)
        y += 44
        lang = "" if (r.get("language") or "en") == "en" else f" {r['language'].upper()}"
        lines = [f"Total {self.money(r['value'])}"] if r["quantity"] > 1 else []
        lines += [r.get("set_name") or r["set_code"].upper(), f"{r['set_code'].upper()} #{num(r['collector_number'])}{lang}"]
        lines += [f"In {r['collection_name']}"] if self.collection_id is None else []
        lines += [f"Added {(r['added_at'] or '')[:10]}"]
        for line in lines:
            if y < y0 + ih - 4:
                y = p.lines(tx, y, line, "small", MUTED, right - tx, 2) + 2

        # what you can change, under the picture
        y = y0 + ih + 30
        alloc = self.app.userdb.availability(r["id"]) or {}
        p.button((left, y, left + 44, y + 38), "-", "qty-", font="name")
        p.text((left + 72, y + 19), str(r["quantity"]), font="name", anchor="mm")
        p.button((left + 100, y, left + 144, y + 38), "+", "qty+", font="name")
        if alloc.get("allocated"):
            p.text((left + 160, y + 19), f"{alloc['allocated']} in decks", font="body", fill=YELLOW, anchor="lm")
        y += 46
        avail = [f for f in (r.get("available_finishes") or "nonfoil,foil,etched").split(",") if f in FINISHES]
        bx = left
        for f in [f for f in FINISHES if f in avail or f == r["finish"]]:
            w = p.f["label"].getlength(finish_label(f)) + 24
            p.button((bx, y, bx + w, y + 36), finish_label(f), ("finish", f),
                     style="selected" if f == r["finish"] else "ghost", font="label")
            bx += w + 6
        p.dropdown((max(bx, right - 190), y, right, y + 36), CONDITION_LABELS.get(r["condition"], r["condition"]), "condition")
        y += 44
        half = (right - left - 8) / 2
        paid = (f"Paid {'R' if r['purchase_currency'] == 'ZAR' else '$'}{r['purchase_price']:,.2f}"
                if r["purchase_price"] is not None else "What I paid")
        p.button((left, y, left + half, y + 36), paid, "purchase", style="ghost", font="label", icon="edit")
        p.button((left + half + 8, y, right, y + 36), r["notes"] or "Add a note", "notes", style="ghost", font="label", icon="edit")
        y = max(y + 44, y1 - 96)
        p.button((left, y, left + half, y + 38), "Change version", "printing", font="label", icon="copy")
        p.button((left + half + 8, y, right, y + 38), "Move to...", "move", font="label", icon="right")
        p.button((left, y + 44, right, y + 82), "Remove", "remove", style="danger", icon="delete")

    def _stats(self, p):
        x0, y0, x1, y1 = self._pane_box(p)
        key = (self.collection_id, self.in_decks, self.data_version)
        if self.stats_data is None or self._stats_key != key:
            self.stats_data = self.store.stats(self.collection_id, self.in_decks)
            self._stats_key = key
        s, left, right = self.stats_data, x0 + 16, x1 - 16
        half = (right - left) / 2
        for i, (value, label) in enumerate(((f"{s['cards']:,}", "cards"), (self.money(s["value"]), "worth"), (f"{s['unique']:,}", "different"),
                                            (f"{s['foils']:,}", "foils"))):
            x, y = left + i % 2 * half, y0 + 16 + i // 2 * 64
            p.text((x, y), value, font="big", fill=GOLD if label == "worth" else TEXT, width=half - 8)
            p.text((x, y + 34), label, font="body", fill=MUTED)
        y = y0 + 158
        total = sum(s["by_rarity"].values())
        if total:  # one bar, a colour per rarity
            x = left
            for k in RARITIES:
                w = (right - left) * s["by_rarity"].get(k, 0) / total
                p.d.rounded_rectangle((x, y, x + w, y + 12), radius=0, fill=RARITY.get(k, MUTED))
                x += w
            x = left
            for k in ("common", "uncommon", "rare", "mythic"):
                if s["by_rarity"].get(k):
                    p.rarity_dot(x, y + 24, k)
                    p.text((x + 14, y + 20), k.title(), font="small", fill=MUTED)
                    x += 24 + p.f["small"].getlength(k.title()) + 8
            y += 54
        p.text((left, y), "Worth the most", font="name")
        y += 32
        if not s["top"]:
            p.text((left, y), "Nothing yet", font="body", fill=MUTED)
            return
        gap, cols = 10, 4
        pw = (right - left - gap * (cols - 1)) / cols
        ph = pw * 88 / 63
        for i, r in enumerate(s["top"][:8]):
            x, yy = left + i % cols * (pw + gap), y + i // cols * (ph + 30)
            if yy + ph + 24 > y1:
                break
            row = (self.store.rows([r["id"]]) or [r])[0]
            path = os.path.join(IMG_DIR, row["scryfall_id"] + ".jpg")
            img = cv2.imread(path) if os.path.exists(path) else self._fetch(row.get("image_small"), path)
            p.paste(img, x, yy, pw, ph, radius=6, card=row["scryfall_id"])
            p.text((x + pw / 2, yy + ph + 13), self.money(r["market_price"]), font="label", fill=GOLD, anchor="mm")
            p.hit((x, yy, x + pw, yy + ph + 24), ("row", r["id"]))

    # ---- input -------------------------------------------------------------------

    def click(self, x, y, hits):
        action = None
        for x0, y0, x1, y1, a in reversed(hits):  # popups are drawn last, so they win
            if x0 <= x <= x1 and y0 <= y <= y1:
                action = a
                break
        was_open = self.open_dd
        self.open_dd = None
        if action is None:
            self.focus = None
            self.bump()
            return
        if isinstance(action, tuple) and action[0].startswith("pick:"):
            return self.pick(action[0][5:], action[1])
        if isinstance(action, str) and action.startswith("dd:"):
            dd = action[3:]
            if dd == "colour" and not self.store.has_colour or dd == "type" and not self.store.has_type:
                self.app.toast("Run Update Prices once to filter by colour and card type", YELLOW)
            else:
                self.open_dd = None if was_open == dd else dd
            self.bump()
            return
        if action == "search":
            self.focus = "search"
        elif isinstance(action, tuple) and action[0] == "tick":
            key = action[1]
            if key == "no_lands" and not self.store.has_type:
                return self.app.toast("Run Update Prices once to filter by card type", YELLOW)
            if key == "no_lands" and self.filters.get("type") == "Land":
                del self.filters["type"]
            self.pick(key, None if key in self.filters else True)
        elif action == "clear":
            self.search, self.filters = "", {}
            self.refresh(False)
        elif isinstance(action, tuple) and action[0] == "view":
            from card_viewer import open_viewer
            open_viewer(self.app, self.store.card(action[1]))
        elif isinstance(action, tuple) and action[0] == "row":
            self.selected = None if self.selected == action[1] else action[1]
        elif action == "scrollbar":
            frac = (y - LIST_Y0) / max(1, self.visible_cards // self.grid[0] * self.grid[1])
            self.scroll_to(int(frac * len(self.ids)) - self.visible_cards // 2)
        elif action == "close":
            self.selected = None
        else:
            self.action(action)
        self.bump()

    def pick(self, dd, value):
        if dd == "more":
            return self.stats_by_set() if value == "sets" else self.action(value)
        if dd == "colour" and not self.store.has_colour:
            return self.app.toast("Run Update Prices once to filter by colour", YELLOW)
        if dd == "collection":
            self.collection_id, self.in_decks = None, value
            if value:  # the opposite of this view
                self.filters.pop("spare", None)
        elif dd == "sort":
            return self.set_sort(value)
        else:
            if value is None:
                self.filters.pop(dd, None)
            else:
                self.filters[dd] = value
                if dd == "spare":
                    self.in_decks = False
                if (dd, value) == ("type", "Land"):
                    self.filters.pop("no_lands", None)
        self.scroll = 0
        self.refresh(False)

    def stats_by_set(self):
        s = self.stats_data or self.store.stats(self.collection_id, self.in_decks)
        self.app.open_dialog(Dialog("Worth by set", [f"{r['set_name'] or r['set_code'].upper()}: {self.money(r['value'])} ({r['cards']:,} cards)"
                                                     for r in s["by_set"][:14]] or ["Nothing yet"]))

    def set_sort(self, sort):
        self.sort = sort
        self.scroll = 0
        self.refresh(False)

    def scroll_to(self, i):
        self.scroll = self.clamp(i)
        self.bump()

    def wheel(self, delta):
        if self.open_dd:
            return
        self.scroll_to(self.scroll + (-self.grid[0] if delta > 0 else self.grid[0]))

    def key(self, key):
        """Keyboard on the Collection tab. Typing goes straight into the search box."""
        nav = PAGE_KEYS.get(key)
        if self.focus == "search" or (nav is None and 32 < key < 127 and chr(key).isalnum()):
            if key == 27:
                if self.search:
                    self.search = ""
                    self.refresh(False)
                self.focus = None
            elif key in (13, 9):
                self.focus = None
            elif key == 8:
                self.search = self.search[:-1]
                self.refresh(False)
            elif nav in ("up", "down"):
                self.focus = None
                return self.key(key)
            elif 32 <= key < 127:
                self.focus = "search"
                self.search += chr(key)
                self.scroll = 0
                self.refresh(False)
            self.bump()
            return True
        if key == 27:
            self.selected, self.open_dd = None, None
        elif nav in ("up", "down") and self.ids:
            i = self.ids.index(self.selected) if self.selected in self.ids else (-1 if nav == "down" else len(self.ids))
            i = max(0, min(len(self.ids) - 1, i + (1 if nav == "down" else -1)))
            self.selected = self.ids[i]
            if i < self.scroll:
                self.scroll = self.clamp(i)
            elif i >= self.scroll + self.visible_cards:
                self.scroll = self.clamp(i - self.visible_cards + self.grid[0])
        elif nav == "pgdn":
            self.scroll_to(self.scroll + self.visible_cards)
        elif nav == "pgup":
            self.scroll_to(self.scroll - self.visible_cards)
        elif nav == "home":
            self.scroll_to(0)
        elif nav == "end":
            self.scroll_to(len(self.ids))
        elif key == 0x2E0000 and self.selected is not None:  # Delete
            self.action("remove")
        elif chr(key) in "+=" if 0 <= key < 256 else False:
            self.action("qty+")
        elif chr(key) == "-" if 0 <= key < 256 else False:
            self.action("qty-")
        else:
            return False
        self.bump()
        return True

    # ---- actions -------------------------------------------------------------------

    def _guard(self, fn, *args, **kw):
        """Run a database change; show refusals (e.g. cards used in decks) as a message."""
        try:
            return fn(*args, **kw)
        except (UserDBError, ValueError) as e:
            self.app.toast(str(e), RED)
            return FAILED

    def action(self, action):
        udb = self.app.userdb
        r = self.selected_row() if self.selected is not None else None
        if action == "manage":
            return self.manage()
        if action == "refresh":
            return self.refresh_prices()
        if action == "export":
            return self.export()
        if action == "import":
            return self.import_csv()
        if r is None:
            return
        if action == "qty+":
            self._guard(udb.set_quantity, r["id"], r["quantity"] + 1)
        elif action == "qty-":
            if r["quantity"] <= 1:
                return self.confirm_remove(r)
            self._guard(udb.set_quantity, r["id"], r["quantity"] - 1)
        elif isinstance(action, tuple) and action[0] == "finish" and action[1] != r["finish"]:
            return self.change(r, finish=action[1])
        elif action == "printing":
            if not self.store.has_cards_db:
                return self.app.toast("Card data missing - run Update Prices first", RED)
            self.app.open_dialog(PrintingPicker(self, r))
            return
        elif action == "condition":
            self.app.open_dialog(Dialog(
                "Condition", f"{r['card_name']} ({r['set_code'].upper()})", kind="choice",
                options=[(c, CONDITION_LABELS[c], "selected" if c == r["condition"] else "normal") for c in CONDITIONS],
                buttons=[("Cancel", None, "normal")],
                on_done=lambda v, _t: v and self._after(self._guard(udb.update_item, r["id"], condition=v))))
            return
        elif action == "purchase":
            cur, _ = display_currency(self.app.settings)
            self.app.open_dialog(Dialog(
                "Purchase price", [f"What you paid for each {r['card_name']}, in {cur}.", "Leave empty to clear it."],
                kind="input", numeric=True,
                text="" if r["purchase_price"] is None else f"{r['purchase_price']:.2f}",
                buttons=[("Cancel", None, "normal"), ("Save", True, "primary")],
                on_done=lambda v, t: v and self._save_purchase(r, t, cur)))
            return
        elif action == "notes":
            self.app.open_dialog(Dialog(
                "Notes", r["card_name"], kind="input", text=r["notes"] or "", placeholder="e.g. signed, from a trade",
                buttons=[("Cancel", None, "normal"), ("Save", True, "primary")],
                on_done=lambda v, t: v and self._after(self._guard(udb.update_item, r["id"], notes=t.strip() or None))))
            return
        elif action == "move":
            others = [c for c in self._collections() if c["id"] != r["collection_id"]]
            if not others:
                self.app.toast("Make another collection first (Manage > New collection)", YELLOW)
                return
            self.app.open_dialog(Dialog(
                "Move to collection", f"{r['quantity']} x {r['card_name']}", kind="choice",
                options=[(c["id"], c["name"], "normal") for c in others], buttons=[("Cancel", None, "normal")],
                on_done=lambda v, _t: v and self._after(self._guard(udb.move_items, [r["id"]], v),
                                                        f"Moved to {next(c['name'] for c in others if c['id'] == v)}")))
            return
        elif action == "remove":
            return self.confirm_remove(r)
        self.refresh()

    def change(self, r, scryfall_id=None, finish=None):
        """Correct the printing and/or finish of a lot. Merges with an identical lot you
        already have - asking first when their purchase prices or notes differ."""
        store = self.store
        check = self._guard(store.merge_check, r["id"], scryfall_id=scryfall_id,
                            finish=finish or (None if scryfall_id else r["finish"]))
        if check is FAILED:
            return

        def do():
            if scryfall_id:
                lot = self._guard(store.change_printing, r["id"], scryfall_id, finish)
            else:
                lot = self._guard(store.change_finish, r["id"], finish)
            if lot is FAILED:
                return self.refresh()
            new = self.app.userdb.item(lot)
            what = f"{new['set_code'].upper()} #{num(new['collector_number'])} {finish_label(new['finish'])}"
            msg = (f"Merged: now {new['quantity']} x {new['card_name']} ({what})" if check
                   else f"Changed to {what}")
            self._after(lot, msg)

        if check and check["conflicts"]:
            t = check["target"]
            lines = [f"You already have {t['quantity']} x {t['card_name']} ({t['set_code'].upper()} "
                     f"#{num(t['collector_number'])}, {finish_label(t['finish'])}, "
                     f"{CONDITION_LABELS.get(t['condition'], t['condition'])}) in this collection.",
                     f"The two entries will become one of {t['quantity'] + r['quantity']} copies. "
                     f"Their {' and '.join(check['conflicts'])} differ:"]
            if "purchase price" in check["conflicts"]:
                lines.append("- purchase price becomes the average per copy; both original prices are "
                             "written into the notes")
            if "notes" in check["conflicts"]:
                lines.append("- both notes are kept (joined)")
            lines.append("Deck links stay with the cards.")
            self.app.open_dialog(Dialog("Merge with your existing copies?", lines,
                                        buttons=[("Cancel", None, "normal"), ("Merge", True, "primary")],
                                        on_done=lambda v, _t: v and do()))
            return
        do()

    def _after(self, result, message=None):
        if result is not FAILED and message:
            self.app.toast(message, GREEN)
        if isinstance(result, int) and self.selected is not None:
            self.selected = result
        self.refresh()

    def _save_purchase(self, r, text, cur):
        if not text.strip():
            return self._after(self._guard(self.app.userdb.update_item, r["id"], purchase_price=None,
                                           purchase_currency=None))
        try:
            value = float(text.strip().replace(",", "."))
        except ValueError:
            return self.app.toast("That isn't a number", RED)
        self._after(self._guard(self.app.userdb.update_item, r["id"], purchase_price=value, purchase_currency=cur))

    def confirm_remove(self, r):
        def done(v, _t):
            if v and self._guard(self.app.userdb.delete_item, r["id"]) is not FAILED:
                self.selected = None
                self.app.toast(f"Removed {r['card_name']}", GREEN)
            self.refresh()
        self.app.open_dialog(Dialog(
            f"Remove {r['card_name']}?",
            [f"This takes {'the card' if r['quantity'] == 1 else 'all ' + str(r['quantity']) + ' copies'} "
             f"({r['set_code'].upper()} #{r['collector_number']}, {finish_label(r['finish']).lower()}) "
             f"out of {r['collection_name']}."],
            buttons=[("Cancel", None, "normal"), ("Remove", True, "danger")], on_done=done))

    # ---- collections ---------------------------------------------------------------

    def new_collection(self):
        def done(v, t):
            if v and t.strip():
                cid = self._guard(self.app.userdb.create_collection, t.strip())
                if isinstance(cid, int):
                    self.app.toast(f"Created {t.strip()}", GREEN)
            self.refresh()
        self.app.open_dialog(Dialog("New collection", "e.g. Trade Binder, Box 1, Expensive Cards", kind="input",
                                    buttons=[("Cancel", None, "normal"), ("Create", True, "primary")], on_done=done))

    def manage(self):
        cid = self.collection_id
        name = self._collection_name()
        options = [("new", "New collection", "normal")]
        is_main = cid is not None and any(c["id"] == cid and c["is_default"] for c in self._collections())
        if cid is not None:
            options.append(("rename", f"Rename {name}", "normal"))
            if not is_main:
                options.append(("delete", f"Delete {name}", "danger"))
        else:
            options += [("rename_pick", "Rename a collection...", "normal"), ("delete_pick", "Delete a collection...", "danger")]
        note = (f"{name} is your main collection - it can be renamed but not deleted." if is_main
                else "Your boxes and binders."
                if cid is None else f"Manage {name}.")
        self.app.open_dialog(Dialog("Collections", note, kind="choice",
                                    options=options, buttons=[("Close", None, "normal")],
                                    on_done=lambda v, _t: {"new": self.new_collection, "rename": self.rename,
                                                           "rename_pick": self.rename_pick,
                                                           "delete_pick": self.delete_pick,
                                                           "delete": self.delete}.get(v, lambda: None)()))

    def rename_pick(self):
        """Choose which collection to rename (when all cards are showing)."""
        self.app.open_dialog(Dialog(
            "Rename which collection?", kind="choice", buttons=[("Cancel", None, "normal")],
            options=[(c["id"], c["name"] + ("  (main)" if c["is_default"] else ""), "normal")
                     for c in self._collections()],
            on_done=lambda v, _t: v is not None and self.rename(v)))

    def delete_pick(self):
        others = [c for c in self._collections() if not c["is_default"]]
        if not others:
            return self.app.toast("You only have your main collection, and that one stays", YELLOW)
        self.app.open_dialog(Dialog(
            "Delete which collection?", kind="choice", buttons=[("Cancel", None, "normal")],
            options=[(c["id"], c["name"], "normal") for c in others],
            on_done=lambda v, _t: v is not None and self.delete(v)))

    def rename(self, cid=None, text=None, problem=None):
        """Rename a collection - only its name changes (same id, cards, deck links, default flag)."""
        cid = cid if cid is not None else self.collection_id
        col = next((c for c in self._collections() if c["id"] == cid), None)
        if col is None:
            return
        name = col["name"]
        msg = [problem] if problem else []
        msg.append("Only the name changes - its cards, deck links and settings stay exactly as they are.")

        def done(v, t):
            if not v:
                return
            try:
                new = self.app.userdb.rename_collection(cid, t)
            except (UserDBError, ValueError) as e:
                return self.rename(cid, t, str(e))  # ask again, keeping what was typed
            if new != name:
                self.app.toast(f'Renamed "{name}" to "{new}"', GREEN)
            self.refresh()
        self.app.open_dialog(Dialog(f"Rename {name}", msg, kind="input", text=name if text is None else text,
                                    buttons=[("Cancel", None, "normal"), ("Rename", True, "primary")], on_done=done))

    def delete(self, cid=None):
        udb = self.app.userdb
        cid = cid if cid is not None else self.collection_id
        col = next((c for c in self._collections() if c["id"] == cid), None)
        if col is None:
            return
        name = col["name"]
        if col["is_default"]:
            self.app.open_dialog(Dialog(f"{name} is protected", "Your main collection can't be deleted.",
                                        buttons=[("OK", None, "primary")]))
            return
        counts = udb.collection_counts(cid)

        def finish(result_msg):
            self.collection_id = None
            self.selected = None
            self.app.toast(result_msg, GREEN)
            self.refresh()

        if not counts["copies"]:
            self.app.open_dialog(Dialog(f"Delete {name}?", "It's empty.", buttons=[
                ("Cancel", None, "normal"), ("Delete", True, "danger")],
                on_done=lambda v, _t: v and self._guard(udb.delete_collection, cid) is not FAILED and finish(f"Deleted {name}")))
            return
        others = [c for c in self._collections() if c["id"] != cid]
        n = counts["copies"]

        def chosen(v, _t):
            if v is None:
                return
            if v == "delete":
                self.app.open_dialog(Dialog(
                    f"Permanently delete {n} cards?",
                    [f"{name} and the {n} cards in it will be removed from your collection. This can't be undone "
                     "(a backup is only made before app upgrades)."],
                    buttons=[("Cancel", None, "normal"), (f"Delete {n} cards", True, "danger")],
                    on_done=lambda ok, _t2: ok and self._guard(udb.delete_collection, cid, "delete") is not FAILED
                    and finish(f"Deleted {name} and its {n} cards")))
            else:
                target = next(c for c in others if c["id"] == v)
                if self._guard(udb.delete_collection, cid, "move", v) is not FAILED:
                    finish(f"Moved {n} cards to {target['name']} and deleted {name}")
        self.app.open_dialog(Dialog(
            f"Delete {name}?", f"It has {n} card{'s' if n != 1 else ''} in it. What should happen to them?",
            kind="choice", options=[(c["id"], f"Move them to {c['name']}", "normal") for c in others]
            + [("delete", f"Delete the collection and its {n} cards", "danger")],
            buttons=[("Cancel", None, "normal")], on_done=chosen))

    # ---- prices / export / import ------------------------------------------------------

    def refresh_prices(self):
        n = self._guard(self.app.userdb.refresh_prices)
        if n is not FAILED:
            self.app.toast(f"Prices updated for {n:,} entries from your local card data", GREEN)
        self.refresh()

    def export(self):
        name = self._collection_name() if self.collection_id is not None else "all_collections"
        csv_path, txt_path = self.store.export(self.collection_id, self.app.export_dir(), name)
        self.app.toast(f"Exported {name} (ManaBox CSV + list) to exports\\", GREEN)
        open_folder(os.path.dirname(csv_path))

    def import_csv(self):
        path = self.app.ask_open_file("Import a ManaBox CSV", [("CSV files", "*.csv"), ("All files", "*.*")])
        if not path:
            return
        try:
            parsed = self.store.parse_manabox(path)
        except (OSError, UnicodeDecodeError, ValueError) as e:
            return self.app.toast(f"Couldn't read that file: {e}", RED)
        target = self.collection_id or self.app.userdb.default_collection_id()
        target_name = next(c["name"] for c in self._collections() if c["id"] == target)
        self.app.open_dialog(ImportPreview(self, parsed, target, target_name, os.path.basename(path)))


class ImportPreview(Dialog):
    """Shows what a ManaBox CSV would add before anything is written."""

    def __init__(self, screen, parsed, collection_id, collection_name, filename):
        super().__init__("Import preview")
        self.screen, self.parsed = screen, parsed
        self.collection_id, self.collection_name, self.filename = collection_id, collection_name, filename
        self.include_names = False
        self.scroll = 0

    def counts(self):
        c = {"id": 0, "set": 0, "name": 0, "none": 0}
        q = {"id": 0, "set": 0, "name": 0, "none": 0}
        for p in self.parsed:
            c[p["status"]] += 1
            q[p["status"]] += p["quantity"]
        return c, q

    def draw(self, canvas_bgr):
        import numpy as np
        from PIL import Image
        H, W = design_size(canvas_bgr)
        p = Painter(W, H)
        p.img = Image.fromarray(cv2.cvtColor((canvas_bgr * 0.35).astype(np.uint8), cv2.COLOR_BGR2RGB))
        p.d = SmoothDraw(p.img)
        x0, y0, x1, y1 = 80, 30, W - 80, H - 30
        p.d.rounded_rectangle((x0, y0, x1, y1), radius=14, fill=CARD_BG, outline=BUTTON_HI)
        p.text((x0 + 24, y0 + 20), f"Import {self.filename} into {self.collection_name}", font="name", fill=YELLOW,
               width=x1 - x0 - 48)
        c, q = self.counts()
        y = y0 + 54
        p.text((x0 + 24, y), f"Matched exactly: {c['id'] + c['set']} rows ({q['id'] + q['set']} cards)", fill=GREEN)
        p.text((x0 + 380, y), f"Name only (printing guessed): {c['name']} rows ({q['name']} cards)", fill=YELLOW)
        p.text((x1 - 24, y), f"Not found: {c['none']}", fill=RED if c["none"] else MUTED, anchor="ra")
        y += 30
        rows_y, row_h = y + 22, 26
        for label, cx in (("Status", 0), ("Qty", 120), ("Card", 170), ("Set / #", 520), ("Finish", 640),
                          ("Cond.", 720), ("Note", 790)):
            p.text((x0 + 24 + cx, y), label, font="label", fill=MUTED)
        vis = (y1 - 80 - rows_y) // row_h
        order = {"none": 0, "name": 1, "set": 2, "id": 3}  # problems first
        rows = sorted(self.parsed, key=lambda r: order[r["status"]])
        self.scroll = max(0, min(self.scroll, max(0, len(rows) - vis)))
        for i, r in enumerate(rows[self.scroll:self.scroll + vis]):
            ry = rows_y + i * row_h
            st = {"id": ("Scryfall ID", GREEN), "set": ("Set + number", GREEN), "name": ("Name only", YELLOW),
                  "none": ("Not found", RED)}[r["status"]]
            p.text((x0 + 24, ry), st[0], font="small", fill=st[1])
            p.text((x0 + 144, ry), str(r["quantity"]), font="small")
            card = r["card"] or {}
            p.text((x0 + 194, ry), card.get("name") or r["row"].get("name", "?"), font="small", width=340)
            p.text((x0 + 544, ry), f"{(card.get('set_code') or r['row'].get('set code', '')).upper()} "
                                   f"#{card.get('collector_number') or r['row'].get('collector number', '')}",
                   font="small", fill=MUTED, width=110)
            p.text((x0 + 664, ry), finish_label(r["finish"]), font="small", fill=MUTED)
            p.text((x0 + 744, ry), COND_SHORT.get(r["condition"], r["condition"]), font="small", fill=MUTED)
            p.text((x0 + 814, ry), r["note"], font="small", fill=MUTED, width=x1 - x0 - 840)
        if len(rows) > vis:
            p.text((x0 + 24, y1 - 66), f"Showing {self.scroll + 1}-{min(len(rows), self.scroll + vis)} of {len(rows)} "
                                       "rows (scroll with the mouse wheel)", font="small", fill=MUTED)
        by = y1 - 50
        if c["name"]:
            box = "[x]" if self.include_names else "[  ]"
            p.button((x0 + 24, by, x0 + 420, by + 34), f"{box} Also import {q['name']} name-only cards",
                     ("toggle", None), style="selected" if self.include_names else "normal")
        n_cards = q["id"] + q["set"] + (q["name"] if self.include_names else 0)
        p.button((x1 - 24 - 220, by, x1 - 24, by + 34), f"Import {n_cards} cards", ("btn", True),
                 style="primary" if n_cards else "disabled")
        p.button((x1 - 24 - 330, by, x1 - 24 - 230, by + 34), "Cancel", ("btn", None))
        self.hits = p.hits
        return p.to_bgr()

    def click(self, x, y):
        for x0, y0, x1, y1, action in self.hits:
            if x0 <= x <= x1 and y0 <= y <= y1:
                if action[0] == "toggle":
                    self.include_names = not self.include_names
                elif action[0] == "btn":
                    self.finish(action[1])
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
        if value:
            result = self.screen._guard(self.screen.store.commit_import, self.parsed, self.collection_id,
                                        self.include_names, self.filename)
            copies = 0 if result is FAILED else result[0]
            if copies:
                self.screen.app.toast(f"Imported {copies:,} cards into {self.collection_name}", GREEN)
            self.screen.refresh()


class PrintingPicker(Dialog):
    """Pick the exact printing (and finish) of a collection lot. All printings of the
    card (by oracle ID) from the local card data; type to filter by set name, set code
    or collector number. Click a printing to preview it, then Use this printing."""

    VIS = 9

    def __init__(self, screen, row):
        super().__init__(f"Change printing - {row['card_name']}")
        self.screen, self.row = screen, row
        self.all = screen.store.printings_for(row)
        self.text, self.scroll = "", 0
        self.shown = list(self.all)
        self.sel = next((c["id"] for c in self.all if c["id"] == row["scryfall_id"]), self.all[0]["id"] if self.all else None)
        self.finish = row["finish"]
        self.scroll_to_sel()

    def card(self):
        """The selected printing - only while the filter still shows it."""
        return next((c for c in self.shown if c["id"] == self.sel), None)

    def filter(self):
        words = self.text.lower().split()

        def ok(c):
            hay = f"{c.get('set_name') or ''} {c['set_code']} #{c['collector_number']} {c['collector_number']}".lower()
            return all(w.lstrip("#") in hay for w in words)
        self.shown = [c for c in self.all if ok(c)]
        self.scroll = 0
        if self.shown and self.sel not in {c["id"] for c in self.shown}:
            self.select(self.shown[0]["id"])

    def select(self, sid):
        self.sel = sid
        fins = self.screen.store.finishes_of(self.card()) or ["nonfoil"]
        if self.finish not in fins:
            self.finish = self.row["finish"] if self.row["finish"] in fins else fins[0]

    def scroll_to_sel(self):
        ids = [c["id"] for c in self.shown]
        if self.sel in ids:
            i = ids.index(self.sel)
            if not self.scroll <= i < self.scroll + self.VIS:
                self.scroll = max(0, i - self.VIS // 2)

    def prices(self, c):
        store, out = self.screen.store, []
        for f in store.finishes_of(c):
            v = store.price_of(c, f)
            out.append(f"{'' if f == 'nonfoil' else finish_label(f) + ' '}{self.screen.money(v) if v is not None else '-'}")
        return "  ".join(out) or "-"

    def draw(self, canvas_bgr):
        import numpy as np
        from PIL import Image
        H, W = design_size(canvas_bgr)
        p = Painter(W, H)
        p.img = Image.fromarray(cv2.cvtColor((canvas_bgr * 0.35).astype(np.uint8), cv2.COLOR_BGR2RGB))
        p.d = SmoothDraw(p.img)
        x0, y0, x1, y1 = 60, 20, W - 60, H - 20
        p.d.rounded_rectangle((x0, y0, x1, y1), radius=14, fill=CARD_BG, outline=BUTTON_HI)
        p.text((x0 + 24, y0 + 18), self.title, font="name", fill=YELLOW, width=x1 - x0 - 48)
        lx1 = x1 - 250  # list on the left, preview on the right
        y = y0 + 50
        p.input_box((x0 + 24, y, lx1, y + 34), self.text, "Filter by set name, set code or collector number...",
                    True, None)
        y += 42
        p.text((x0 + 24, y), f"{len(self.shown)} of {len(self.all)} printings", font="small", fill=MUTED)
        y += 22
        rh = 44
        self.scroll = max(0, min(self.scroll, max(0, len(self.shown) - self.VIS)))
        for c in self.shown[self.scroll:self.scroll + self.VIS]:
            on = c["id"] == self.sel
            p.d.rounded_rectangle((x0 + 24, y, lx1, y + rh - 4), radius=8, fill=BUTTON_HI if on else BUTTON,
                                  outline=YELLOW if on else None)
            p.paste(self.screen.thumb(dict(scryfall_id=c["id"], image_small=c.get("image_small"))),
                    x0 + 30, y + 2, 26, 36, radius=2)
            p.rarity_dot(x0 + 64, y + 9, c.get("rarity"))
            p.text((x0 + 78, y + 3), c.get("set_name") or c["set_code"].upper(), font="rowb", width=300)
            lang = "" if (c.get("lang") or "en") == "en" else f" · {c['lang'].upper()}"
            sub = (f"{c['set_code'].upper()} #{num(c['collector_number'])} · {(c.get('rarity') or '').title()} · "
                   f"{(c.get('released_at') or '')[:10]}{lang}")
            p.text((x0 + 78, y + 22), sub, font="small", fill=MUTED, width=300)
            p.text((x0 + 390, y + 3), " / ".join(finish_label(f) for f in self.screen.store.finishes_of(c)),
                   font="small", fill=TEXT, width=lx1 - x0 - 400)
            p.text((x0 + 390, y + 22), self.prices(c), font="small", fill=MUTED, width=lx1 - x0 - 400)
            if c["id"] == self.row["scryfall_id"]:
                p.text((lx1 - 8, y + 3), "current", font="label", fill=GREEN, anchor="ra")
            p.hit((x0 + 24, y, lx1, y + rh - 4), ("print", c["id"]))
            y += rh
        if not self.shown:
            p.text((x0 + 24, y + 10), "No printing matches that filter", font="body", fill=MUTED)
        if len(self.shown) > self.VIS:
            p.text((x0 + 24, y1 - 30), f"{self.scroll + 1}-{min(len(self.shown), self.scroll + self.VIS)} of "
                                       f"{len(self.shown)} (mouse wheel or arrow keys)", font="small", fill=MUTED)
        # preview + finish + apply
        c = self.card()
        px = lx1 + 24
        if c:
            if self._preview[0] != c["id"] or self._preview[1] is None or not self._preview[2]:
                img = self.screen.large(dict(scryfall_id=c["id"], image_normal=c.get("image_normal")))
                big = os.path.exists(os.path.join(LARGE_DIR, c["id"] + ".jpg"))
                self._preview = (c["id"], img, big)  # re-read until the big picture has arrived
            p.paste(self._preview[1], px, y0 + 50, 200, 279, radius=10)
            py = y0 + 340
            p.text((px, py), f"{c['set_code'].upper()} #{num(c['collector_number'])}", font="rowb")
            py += 24
            fx = px
            for f in self.screen.store.finishes_of(c) or ["nonfoil"]:
                w = p.f["label"].getlength(finish_label(f)) + 20
                p.button((fx, py, fx + w, py + 26), finish_label(f), ("finish", f),
                         style="selected" if f == self.finish else "ghost", font="label")
                fx += w + 4
            py += 34
            v = self.screen.store.price_of(c, self.finish)
            p.text((px, py), (self.screen.money(v) if v is not None else "no price") + " each", font="name",
                   fill=GOLD if (v or 0) >= HIGH_VALUE else TEXT)
            same = c["id"] == self.row["scryfall_id"] and self.finish == self.row["finish"]
            p.button((px, y1 - 98, x1 - 24, y1 - 62), "Use this printing", ("use", None),
                     style="disabled" if same else "primary")
        p.button((px, y1 - 54, x1 - 24, y1 - 20), "Cancel", ("btn", None))
        self.hits = p.hits
        return p.to_bgr()

    def click(self, x, y):
        for x0, y0, x1, y1, a in reversed(self.hits):
            if x0 <= x <= x1 and y0 <= y <= y1 and a:
                kind, v = a
                if kind == "print":
                    if v == self.sel and self.last_click == v:
                        return self.use()  # second click on the same printing = use it
                    self.select(v)
                    self.last_click = v
                    return
                if kind == "finish":
                    self.finish = v
                elif kind == "use":
                    self.use()
                elif kind == "btn":
                    self.done = True
                return

    last_click = None
    _preview = (None, None, False)

    def use(self):
        c = self.card()
        if c is None:
            return
        self.done = True
        r = self.row
        if c["id"] == r["scryfall_id"] and self.finish == r["finish"]:
            return
        if c["id"] == r["scryfall_id"]:
            self.screen.change(r, finish=self.finish)
        else:
            self.screen.change(r, scryfall_id=c["id"], finish=self.finish)

    def wheel(self, delta):
        self.scroll += -3 if delta > 0 else 3

    def key(self, key):
        ids = [c["id"] for c in self.shown]
        if key == 27:
            self.done = True
        elif key == 13:
            self.use()
        elif key in (0x260000, 0x280000) and ids:
            i = ids.index(self.sel) if self.sel in ids else 0
            i = max(0, min(len(ids) - 1, i + (1 if key == 0x280000 else -1)))
            self.select(ids[i])
            self.scroll_to_sel()
        elif key == 8:
            self.text = self.text[:-1]
            self.filter()
        elif 32 <= key < 127:
            self.text += chr(key)
            self.filter()


def num(cn):
    return str(cn).replace("\u2605", "*")


def _wrap2(p, text, font, width):
    f = p.f[font]
    words, lines, cur = text.split(), [], ""
    for w in words:
        trial = (cur + " " + w).strip()
        if f.getlength(trial) <= width or not cur:
            cur = trial
        else:
            lines.append(cur)
            cur = w
    lines.append(cur)
    if len(lines) > 2:
        lines = [lines[0], p.fit(" ".join(lines[1:]), f, width)]
    return lines
