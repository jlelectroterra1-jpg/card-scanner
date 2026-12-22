"""'Check my deck': after rescanning a deck, show how the real cards differ from the app's list.
You tick what's right; nothing is written until Update deck, and that can be undone."""
import cv2
import numpy as np
from PIL import Image

from decks_view import Images
from ui import design_size, SmoothDraw, BUTTON_HI, CARD_BG, GREEN, MUTED, ROW_ALT, YELLOW, Dialog, Painter

ROW_H, HEAD_H = 60, 32
GROUPS = [("added", "IN YOUR DECK, NOT IN THE APP"), ("count", "DIFFERENT NUMBER OF COPIES"),
          ("missing", "IN THE APP, NOT SCANNED - tick the ones you really took out")]


def kind_of(c):
    return "added" if not c["have"] else "missing" if not c["now"] else "count"


class CheckDeckDialog(Dialog):
    """on_done(None) = keep scanning, on_done([changes]) = make these changes (maybe none)."""

    def __init__(self, deck_name, found, on_done):
        super().__init__(f"What changed in {deck_name}?", on_done=on_done)
        self.found, self.changes = found, found["changes"]
        # A card the scanner saw is really there; one it didn't see may only have been missed.
        self.ticked = {i for i, c in enumerate(self.changes) if c["now"] > c["have"]}
        self.origin = {}  # change -> deck it moved from, or 0 for another copy
        self.open = None  # change whose "where from" list is open
        self.shown = 0
        self.scroll = 0
        self.images = Images(lambda: None)

    def unanswered(self):
        return [i for i in sorted(self.ticked) if self.changes[i]["decks"] and i not in self.origin]

    def total(self):
        return self.found["count"] + sum(self.changes[i]["now"] - self.changes[i]["have"] for i in self.ticked)

    def rows(self):
        out = []
        for kind, label in GROUPS:
            idx = [i for i, c in enumerate(self.changes) if kind_of(c) == kind]
            if idx:
                out += [("head", kind, f"{label}  ({len(idx)})")] + [("card", i, None) for i in idx]
        return out

    def draw(self, canvas_bgr):
        H, W = design_size(canvas_bgr)
        p = Painter(W, H)
        p.img = Image.fromarray(cv2.cvtColor((canvas_bgr * 0.35).astype(np.uint8), cv2.COLOR_BGR2RGB))
        p.d = SmoothDraw(p.img)
        x0, y0, x1, y1 = 130, 14, W - 130, H - 14
        p.d.rounded_rectangle((x0, y0, x1, y1), radius=14, fill=CARD_BG, outline=BUTTON_HI)
        p.text((x0 + 24, y0 + 14), self.title, font="title", width=x1 - x0 - 48)
        notes = f"{self.found['matched']} cards match."
        if self.found["commander_missing"]:
            notes += f" {' and '.join(self.found['commander_missing'])} (commander) wasn't scanned and stays."
        p.text((x0 + 24, y0 + 46), notes, font="body", fill=MUTED, width=x1 - x0 - 48)
        lx1, top, bottom = x1 - 290, y0 + 74, y1 - 64
        rows = self.rows()
        room = lambda start: next((k for k in range(start, len(rows)) if sum(  # noqa: E731
            HEAD_H if r[0] == "head" else ROW_H for r in rows[start:k + 1]) > bottom - top), len(rows))
        while self.scroll and room(self.scroll - 1) == len(rows):
            self.scroll -= 1  # never scroll past the end
        y, end, popup = top, room(self.scroll), None
        for kind, i, label in rows[self.scroll:end]:
            if kind == "head":
                p.text((x0 + 24, y + 17), label, font="label", fill=YELLOW, anchor="lm")
                if i == "missing":
                    p.button((lx1 - 90, y + 4, lx1, y + 28), "Tick all", ("all", None), font="label")
                y += HEAD_H
                continue
            c, on = self.changes[i], i in self.ticked
            p.d.rounded_rectangle((x0 + 20, y, lx1, y + ROW_H - 6), radius=8, fill=BUTTON_HI if i == self.shown else ROW_ALT)
            p.hit((x0 + 20, y, lx1, y + ROW_H - 6), ("show", i))
            p.tick_box((x0 + 32, y + 13, x0 + 60, y + 41), on, ("tick", i))
            p.paste(self.images.small(c["scryfall_id"], c["image_small"], 34, 48), x0 + 72, y + 3, 34, 48, radius=3)
            what = {"added": "add it", "missing": "take it out"}.get(kind_of(c), f"app says {c['have']}, you scanned {c['now']}")
            p.text((x0 + 118, y + 27), c["name"], font="name", anchor="lm", width=330)
            p.text((x0 + 460, y + 27), what, font="body", fill=GREEN if on else MUTED, anchor="lm", width=lx1 - x0 - 690
                   if c["decks"] else lx1 - x0 - 480)
            if c["decks"]:
                names = dict(c["decks"])
                text = "Where is it from?" if i not in self.origin else \
                    f"Moved from {names[self.origin[i]]}" if self.origin[i] else "It's another copy"
                box = (lx1 - 220, y + 11, lx1 - 10, y + 43)
                p.dropdown(box, text, ("from", i), active=on and i not in self.origin)
                if self.open == i:
                    popup = (box[0], box[3] + 2, 210, [(d, f"Moved from {n}") for d, n in c["decks"]] + [(0, "It's another copy")])
            y += ROW_H
        if end < len(rows) or self.scroll:
            p.text((x1 - 145, top + 386), "Scroll for more cards", font="small", fill=YELLOW, anchor="mm")
        c = self.changes[self.shown]
        p.paste(self.images.large(c["scryfall_id"], c["image_normal"], c["image_small"]), x1 - 266, top + 4, 242, 338, radius=10)
        p.text((x1 - 145, top + 362), "Click a card to see it here", font="small", fill=MUTED, anchor="mm")
        n, wait = self.total(), self.unanswered()
        p.text((x0 + 24, y1 - 32), f"Say where {len(wait)} card{'s' if len(wait) != 1 else ''} came from first" if wait else
               f"After this: {n} cards" + ("" if n == 100 else " - a Commander deck has 100"), font="name", anchor="lm",
               fill=GREEN if n == 100 and not wait else YELLOW)
        label = f"Update deck ({len(self.ticked)})" if self.ticked else "Finish, change nothing"
        p.button((x1 - 224, y1 - 52, x1 - 24, y1 - 14), label, ("update", None), style="disabled" if wait else "primary")
        p.button((x1 - 374, y1 - 52, x1 - 234, y1 - 14), "Keep scanning", ("keep", None))
        if popup:
            p.popup_list(*popup, "origin", self.origin.get(self.open))
        self.hits = p.hits
        return p.to_bgr()

    def click(self, x, y):
        action = next((a for x0, y0, x1, y1, a in reversed(self.hits) if x0 <= x <= x1 and y0 <= y <= y1), None)
        was, self.open = self.open, None
        if action is None:
            return
        kind, v = action
        if kind == "tick":
            self.ticked ^= {v}
            self.shown = v
        elif kind == "show":
            self.shown = v
        elif kind == "all":
            missing = {i for i, c in enumerate(self.changes) if kind_of(c) == "missing"}
            self.ticked = self.ticked - missing if missing <= self.ticked else self.ticked | missing
        elif kind == "from":
            self.open, self.shown = None if was == v else v, v
        elif kind == "origin":
            self.origin[was] = v
            self.ticked.add(was)
        elif kind == "keep":
            self.finish(None)
        elif kind == "update":
            self.finish([dict(self.changes[i], from_deck=self.origin.get(i) or None) for i in sorted(self.ticked)])

    def wheel(self, delta):
        self.open = None
        self.scroll = max(0, min(len(self.rows()) - 1, self.scroll + (-1 if delta > 0 else 1)))

    def key(self, key):
        if key == 27:
            self.finish(None)
