"""The scanner's side panel ("dashboard"), drawn with Pillow for proper fonts.

Panel.render(view) returns the panel as a BGR image plus clickable areas
[(x0, y0, x1, y1, action)]. It only redraws when what it shows has changed."""
import os

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

FONT_DIR = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")

# Trebuchet is one of the fonts recommended for dyslexic readers: open shapes, and b/d/p/q that differ.
# It comes with Windows, and so does the icon font.
REGULAR, BOLD = ["trebuc.ttf", "segoeui.ttf", "arial.ttf"], ["trebucbd.ttf", "segoeuib.ttf", "arialbd.ttf"]
ICON_FONT = ["segmdl2.ttf"]

BG = (14, 16, 25)
CARD_BG = (25, 28, 42)
BUTTON = (41, 46, 66)
BUTTON_HI = (66, 74, 106)
EDGE = (45, 51, 73)  # thin outline round cards
TEXT = (240, 242, 250)
MUTED = (156, 164, 188)
GREEN = (76, 211, 138)
YELLOW = (255, 203, 92)
RED = (255, 112, 112)
GOLD = (255, 192, 74)
RARITY = {"common": (160, 164, 172), "uncommon": (170, 200, 222), "rare": (228, 196, 100),
          "mythic": (240, 130, 60), "special": (180, 140, 240), "bonus": (180, 140, 240)}
HIGH_VALUE = 5.0


class Zoom:
    """How much bigger than the 1400 x 650 design the window is. Screens are laid out in design
    pixels; Font, SmoothDraw and the paste helpers turn them into real ones, so text stays sharp."""
    k = 1.0


def px(v):
    """Design pixels -> real pixels."""
    return int(round(v * Zoom.k))


def design_size(img):
    """(height, width) of a drawn picture in design pixels."""
    return int(round(img.shape[0] / Zoom.k)), int(round(img.shape[1] / Zoom.k))


def fit_picture(bgr, w, h):
    return cv2.resize(bgr, (w, h), interpolation=cv2.INTER_AREA if bgr.shape[0] >= h else cv2.INTER_CUBIC)


class _font:
    """A font measured in design pixels and drawn at the window's real size."""

    def __init__(self, names, size):
        self.names, self.size, self.loaded = names, size, {}

    def real(self):
        size = round(self.size * Zoom.k, 2)
        if size not in self.loaded:
            self.loaded[size] = self._load(size)
        return self.loaded[size]

    def _load(self, size):
        for n in self.names:
            try:
                return ImageFont.truetype(os.path.join(FONT_DIR, n), size)
            except OSError:
                continue
        return ImageFont.load_default(size)

    def getlength(self, text):
        return self.real().getlength(text) / Zoom.k


class RawDraw(ImageDraw.ImageDraw):
    """ImageDraw whose rounded corners and circles have smooth edges (Pillow's own are jagged)."""
    _masks = {}

    def _corner(self, r):
        if r not in self._masks:
            big = Image.new("L", (r * 8, r * 8), 0)
            ImageDraw.Draw(big).ellipse((0, 0, r * 16 - 1, r * 16 - 1), fill=255)
            tl = big.resize((r, r), Image.LANCZOS)
            tr = tl.transpose(Image.FLIP_LEFT_RIGHT)
            self._masks[r] = (tl, tr, tl.transpose(Image.FLIP_TOP_BOTTOM), tr.transpose(Image.FLIP_TOP_BOTTOM))
        return self._masks[r]

    def rounded_rectangle(self, xy, radius=0, fill=None, outline=None, width=1, **kw):
        x0, y0, x1, y1 = (int(round(v)) for v in xy)
        if outline is not None and fill is not None and x1 - x0 > 2 * width and y1 - y0 > 2 * width:
            self.rounded_rectangle((x0, y0, x1, y1), radius, outline)
            return self.rounded_rectangle((x0 + width, y0 + width, x1 - width, y1 - width), max(radius - width, 0), fill)
        r = min(int(radius), (x1 - x0 + 1) // 2, (y1 - y0 + 1) // 2)
        if fill is None or outline is not None or kw or r < 1 or self.im.mode != "RGB":
            return super().rounded_rectangle((x0, y0, x1, y1), radius, fill, outline, width, **kw)
        if x1 - x0 >= 2 * r:
            self.rectangle((x0 + r, y0, x1 - r, y1), fill=fill)
        if y1 - y0 >= 2 * r:
            self.rectangle((x0, y0 + r, x1, y1 - r), fill=fill)
        for mask, (x, y) in zip(self._corner(r), ((x0, y0), (x1 - r + 1, y0), (x0, y1 - r + 1),
                                                  (x1 - r + 1, y1 - r + 1))):
            self._image.paste(fill, (x, y), mask)

    def ellipse(self, xy, fill=None, outline=None, width=1):
        x0, y0, x1, y1 = xy
        if fill is None or outline is not None or abs((x1 - x0) - (y1 - y0)) > 0.5 or self.im.mode != "RGB":
            return super().ellipse(xy, fill, outline, width)
        self.rounded_rectangle(xy, radius=(x1 - x0 + 1) // 2, fill=fill)


class SmoothDraw:
    """Draws on a real-size picture using design-pixel positions."""

    def __init__(self, img):
        self.raw = RawDraw(img)

    @staticmethod
    def _xy(xy):
        return [tuple(v * Zoom.k for v in p) if isinstance(p, (tuple, list)) else p * Zoom.k for p in xy]

    def text(self, xy, text, font, fill=None, anchor=None):
        self.raw.text(tuple(self._xy(xy)), text, font=font.real(), fill=fill, anchor=anchor)

    def rounded_rectangle(self, xy, radius=0, fill=None, outline=None, width=1):
        self.raw.rounded_rectangle(self._xy(xy), px(radius), fill, outline, max(1, px(width)))

    def ellipse(self, xy, fill=None):
        self.raw.ellipse(self._xy(xy), fill=fill)

    def polygon(self, xy, fill=None):
        self.raw.polygon(self._xy(xy), fill=fill)

    def line(self, xy, fill=None, width=1):
        self.raw.line(self._xy(xy), fill=fill, width=max(1, px(width)))


def _money(view, usd):
    fmt = view.get("money")
    return fmt(usd) if fmt else f"${usd:,.2f}"


_icons = {}


class Panel:
    def __init__(self, width, height):
        self.W, self.H = width, height
        self.f = {
            "big": _font(BOLD, 28), "price": _font(BOLD, 30), "name": _font(BOLD, 20), "body": _font(REGULAR, 17),
            "small": _font(REGULAR, 15), "label": _font(BOLD, 14), "button": _font(BOLD, 16), "row": _font(REGULAR, 16),
        }
        self._key = None
        self._cache = None

    # ---- helpers ------------------------------------------------------------

    def _fit(self, text, font, width):
        """Shorten text with an ellipsis so it fits in `width` pixels."""
        if font.getlength(text) <= width:
            return text
        while text and font.getlength(text + "…") > width:
            text = text[:-1]
        return text + "…"

    def _wrap2(self, text, font, width):
        words, lines, cur = text.split(), [], ""
        for w in words:
            trial = (cur + " " + w).strip()
            if font.getlength(trial) <= width or not cur:
                cur = trial
            else:
                lines.append(cur)
                cur = w
        lines.append(cur)
        if len(lines) > 2:
            lines = [lines[0], self._fit(" ".join(lines[1:]), font, width)]
        return lines

    @staticmethod
    def _icon(d, x, y, name, size, fill):
        from ui import ICONS
        d.text((x, y), ICONS[name], font=_icons.setdefault(size, _font(ICON_FONT, size)), fill=fill, anchor="mm")

    def _button(self, d, box, label, action, buttons, primary=False, danger=False, icon=None, on=False):
        x0, y0, x1, y1 = box
        d.rounded_rectangle(box, radius=10, fill=GREEN if primary else BUTTON_HI if on else BUTTON, outline=GREEN if on else None, width=2)
        colour = (10, 30, 16) if primary else (RED if danger else TEXT)
        extra = (26 if label else 18) if icon else 0
        label = self._fit(label, self.f["button"], x1 - x0 - 8 - extra)
        x = (x0 + x1 - self.f["button"].getlength(label) - extra) / 2
        if icon:
            self._icon(d, x + 9, (y0 + y1) / 2 + 1, icon, 18, colour)
        d.text((x + extra, (y0 + y1) / 2), label, font=self.f["button"], fill=colour, anchor="lm")
        buttons.append((x0, y0, x1, y1, action))

    def _chip(self, d, x, y, text, colour):
        w = self.f["label"].getlength(text) + 18
        d.rounded_rectangle((x, y, x + w, y + 24), radius=12, fill=BUTTON)
        d.text((x + 9, y + 12), text, font=self.f["label"], fill=colour, anchor="lm")
        return x + w + 6

    @staticmethod
    def _paste(img, bgr, x, y, w, h, radius=6):
        if bgr is None:
            SmoothDraw(img).rounded_rectangle((x, y, x + w, y + h), radius=radius, fill=BUTTON)
            return
        w, h = px(w), px(h)
        tile = Image.fromarray(cv2.cvtColor(fit_picture(bgr, w, h), cv2.COLOR_BGR2RGB))
        mask = Image.new("L", (w, h), 0)
        ImageDraw.Draw(mask).rounded_rectangle((0, 0, w - 1, h - 1), radius=px(radius), fill=255)
        img.paste(tile, (px(x), px(y)), mask)

    # ---- sections -----------------------------------------------------------

    def _header(self, d, v):
        p = 16
        d.text((p, 10), f"{v['count']} card{'s' if v['count'] != 1 else ''}", font=self.f["big"], fill=TEXT)
        d.text((self.W - p, 10), _money(v, v["total"]), font=self.f["big"], fill=GOLD, anchor="ra")
        x = self._scan_chip(d, p, 50, v)
        if v.get("lock"):
            x = self._chip(d, x, 50, f"Only {v['lock'].upper()}", YELLOW)
        if v.get("foil_default"):
            x = self._chip(d, x, 50, "All foil", YELLOW)
        text, colour = {"ok": (None, GREEN), "check": ("Check background", YELLOW),
                        "stale": ("Learn background again", YELLOW)}.get((v.get("bg") or {}).get("state"), ("Learn the background", RED))
        if text:  # only when there is something to do
            self._chip(d, x, 50, text, colour)
        elif v["rate"] and v.get("auto_scan"):
            d.text((self.W - p, 62), f"{v['rate']:.0f} a minute", font=self.f["small"], fill=MUTED, anchor="rm")

    def _scan_chip(self, d, x, y, v):
        """Scanning (green dot) / Off (red dot) - always visible in the header."""
        on = v.get("auto_scan")
        text = "Scanning" if on else "Off"
        w = self.f["label"].getlength(text) + 34
        d.rounded_rectangle((x, y, x + w, y + 24), radius=12, fill=(30, 70, 44) if on else BUTTON)
        d.ellipse((x + 9, y + 7, x + 19, y + 17), fill=GREEN if on else RED)
        d.text((x + 25, y + 12), text, font=self.f["label"], fill=GREEN if on else TEXT, anchor="lm")
        return x + w + 6

    def _scan_control(self, d, v, buttons, top):
        """The big Start / Stop button, between the last card and the recent list."""
        p, h = 16, 52
        on, wide = v.get("auto_scan"), not v.get("show_destination")
        box = (p, top, self.W - p if wide else p + 200, top + h)
        d.rounded_rectangle(box, radius=12, fill=BUTTON_HI if on else GREEN, outline=RED if on else None, width=2)
        colour, word = (TEXT, "Stop") if on else ((10, 30, 16), "Start")
        x = (box[0] + box[2] - self.f["name"].getlength(word) - 30) / 2
        self._icon(d, x + 9, top + h / 2 + 1, "stop" if on else "play", 20, colour)
        d.text((x + 30, top + h / 2), word, font=self.f["name"], fill=colour, anchor="lm")
        buttons.append((*box, "scan_toggle"))
        if not wide:
            skip = v.get("skip_owned")
            b = (box[2] + 8, top, self.W - p, top + h)
            d.rounded_rectangle(b, radius=12, fill=(30, 70, 44) if skip else BUTTON, outline=GREEN if skip else None, width=2)
            d.ellipse((b[0] + 14, top + 19, b[0] + 28, top + 33), fill=GREEN if skip else BG)
            d.text((b[0] + 38, top + h / 2), "Skip cards I have", font=self.f["button"], fill=GREEN if skip else TEXT, anchor="lm")
            buttons.append((*b, "skip_owned"))
        return top + h + 12

    def _last_card(self, img, d, v, buttons, top):
        p, last = 16, v["last"]
        d.rounded_rectangle((p, top, self.W - p, top + 262), radius=14, fill=CARD_BG, outline=EDGE)
        if last is None:
            self._icon(d, self.W / 2, top + 84, "camera", 56, MUTED)
            d.text((self.W / 2, top + 146), "Put a card in the box", font=self.f["name"], fill=TEXT, anchor="mm")
            d.text((self.W / 2, top + 178), "Hold it still. It scans by itself." if v.get("auto_scan") else "Then press Start",
                   font=self.f["body"], fill=MUTED, anchor="mm")
            return top + 274
        iw, ih = 143, 200
        self._paste(img, last["image"], p + 10, top + 10, iw, ih, radius=8)
        buttons.append((p + 10, top + 10, p + 10 + iw, top + 10 + ih, "view_last"))  # click = large viewer
        x = p + 10 + iw + 16
        width = self.W - p - 10 - x
        y = top + 14
        for line in self._wrap2(last["name"], self.f["name"], width):
            d.text((x, y), line, font=self.f["name"], fill=TEXT)
            y += 26
        uncertain, price = last.get("uncertain"), last["price"]
        # An uncertain printing's price is provisional ("~"): the cheapest regular printing was assumed.
        d.text((x, y + 4), ("~" if uncertain else "") + _money(v, price), font=self.f["price"],
               fill=YELLOW if uncertain else (GOLD if price >= HIGH_VALUE else TEXT))
        y += 48
        for line in self._wrap2(last["set_name"], self.f["small"], width):
            d.text((x, y), line, font=self.f["small"], fill=MUTED)
            y += 19
        d.ellipse((x, y + 5, x + 9, y + 14), fill=RARITY.get(last["rarity"], MUTED))
        d.text((x + 15, y), f"{last['set_code'].upper()} #{last['number']}", font=self.f["small"], fill=MUTED)
        y += 26
        cx = self._chip(d, x, y, last["finish"].title(), YELLOW) if last["finish"] != "nonfoil" else x
        if uncertain:
            self._chip(d, cx, y, "Which version?", YELLOW)
        # Buttons along the bottom of the card block, under the picture.
        by, bx = top + 218, p + 10
        for w, label, action, icon in ((36, "", "prev", "back"), (112, "Version", "choose", None), (36, "", "next", "right"),
                                       (84, "Foil", "foil", "star"), (0, "Remove", "remove", None)):
            x1 = bx + w if w else self.W - p - 10
            self._button(d, (bx, by, x1, by + 36), label, action, buttons, danger=action == "remove", icon=icon,
                         primary=action == "choose" and bool(uncertain), on=action == "foil" and last["finish"] != "nonfoil")
            bx = x1 + 6
        return self._have(d, last, buttons, top + 270) if last.get("have") else top + 274

    def _have(self, d, last, buttons, top):
        """New / You have it / Extra copy, straight under the last card."""
        p = 16
        kind, text = last["have"]
        title, colour, fill = {"new": ("New", GREEN, (22, 62, 44)), "spare": ("You have it", YELLOW, (70, 56, 24)),
                               "copy": ("Extra copy", (130, 185, 255), (28, 48, 84))}[kind]
        d.rounded_rectangle((p, top, self.W - p, top + 34), radius=10, fill=fill)
        d.text((p + 12, top + 17), title, font=self.f["name"], fill=colour, anchor="lm")
        x, right = p + 24 + self.f["name"].getlength(title), self.W - p - 12
        if last.get("skipped"):
            self._button(d, (right - 62, top + 5, right + 6, top + 29), "Add it", "unskip", buttons)
            right -= 72
        d.text((x, top + 17), self._fit(("Skipped: " if last.get("skipped") else "") + text, self.f["small"], right - x),
               font=self.f["small"], fill=TEXT, anchor="lm")
        return top + 44

    def _recent(self, img, d, v, top, bottom):
        p = 16
        if bottom - top < 60 or not (v["recent"] or v.get("skipped")):
            return
        d.text((p, top), "Before that", font=self.f["label"], fill=MUTED)
        if v.get("skipped") and v.get("show_destination"):
            label = f"{v['skipped']} skipped"
            w = self.f["button"].getlength(label) + 24
            self._button(d, (int(self.W - p - w), top - 6, self.W - p, top + 20), label, "show_skipped", self._buttons)
        y, row_h = top + 24, 46
        for r in v["recent"]:
            if y + row_h - 4 > bottom:
                break
            self._paste(img, r["image"], p, y, 30, 42, radius=4)
            price = r["price"]
            ptxt = _money(v, price)
            pw = self.f["row"].getlength(ptxt)
            d.text((p + 42, y + 21), self._fit(r["name"], self.f["row"], self.W - 2 * p - 52 - pw - 26), font=self.f["row"],
                   fill=MUTED if r.get("skipped") else TEXT, anchor="lm")
            if r.get("uncertain"):
                self._icon(d, self.W - p - pw - 14, y + 21, "why", 14, YELLOW)
            elif r["finish"] != "nonfoil":
                self._icon(d, self.W - p - pw - 14, y + 21, "star", 14, YELLOW)
            d.text((self.W - p, y + 21), ptxt, font=self.f["row"], fill=GOLD if price >= HIGH_VALUE else MUTED, anchor="rm")
            y += row_h

    def _destination(self, d, buttons):
        """Where 'Add' puts the scanned cards, and the button itself."""
        p, y, v = 16, self.H - 116, self._view
        pending = v.get("pending", 0)
        lw = self.W - 2 * p - 190
        box = (p, y, p + lw, y + 44)
        d.rounded_rectangle(box, radius=10, fill=BUTTON if v.get("can_choose_destination") else CARD_BG)
        self._icon(d, p + 20, y + 23, "collection", 18, MUTED)
        d.text((p + 38, y + 22), self._fit(v.get("destination") or "Main Collection", self.f["button"], lw - 62), font=self.f["button"], fill=TEXT, anchor="lm")
        if v.get("can_choose_destination"):
            cx, cy = p + lw - 14, y + 22
            d.polygon([(cx - 5, cy - 3), (cx + 5, cy - 3), (cx, cy + 4)], fill=MUTED)
            buttons.append((*box, "destination"))
        self._button(d, (p + lw + 6, y, self.W - p, y + 44), f"Save {pending} card{'s' if pending != 1 else ''}" if pending else "Save cards",
                     "add_collection", buttons, primary=bool(pending), icon="add")

    def _deck_header(self, d, v):
        """Scan Deck / Scan Commander mode: what we're scanning into, and progress."""
        dm = v["deck_mode"]
        p = 16
        if dm["kind"] == "commander":
            self._chip(d, p, 8, "Scan the " + ("partner" if dm.get("partner") else "commander"), YELLOW)
            d.text((p, 38), self._fit(dm["name"], self.f["name"], self.W - 2 * p), font=self.f["name"], fill=TEXT)
            d.text((p, 64), "Put the commander in the box", font=self.f["small"], fill=MUTED)
            return
        chip_x = self.W - p - (self.f["label"].getlength("Scanning" if v.get("auto_scan") else "Off") + 34)
        self._scan_chip(d, chip_x, 8, v)
        x = self._chip(d, p, 8, "Checking" if dm.get("check") else "Deck", YELLOW)
        d.text((x + 4, 20), self._fit(dm["name"], self.f["button"], chip_x - x - 14), font=self.f["button"],
               fill=TEXT, anchor="lm")
        n, size = dm["count"], dm["size"]
        if n == size:
            text, colour = f"{n} / {size}  done", GREEN
        elif n > size:
            text, colour = f"{n} / {size}  too many", YELLOW
        else:
            text, colour = f"{n} / {size}", TEXT
        d.text((p, 32), text, font=self.f["big"], fill=colour)
        d.text((self.W - p, 32), _money(v, dm["value"]), font=self.f["big"], fill=TEXT, anchor="ra")
        d.text((p, 68), self._fit(dm["commander"], self.f["small"],
                                  self.W - 2 * p), font=self.f["small"], fill=MUTED)

    def _deck_footer(self, d, buttons, v):
        dm = v["deck_mode"]
        p = 16
        y = self.H - 116
        if dm["kind"] == "commander":
            self._button(d, (p, y, self.W - p, y + 44), "Cancel", "cancel_commander", buttons, icon="no")
            return
        half = (self.W - 2 * p - 6) * 0.62
        self._button(d, (p, y, p + half, y + 44), "See what changed" if dm.get("check") else "Finish", "finish_deck", buttons, primary=True, icon="yes")
        self._button(d, (p + half + 6, y, self.W - p, y + 44), "Pause", "pause_deck", buttons, icon="pause")

    def _footer_buttons(self, d, buttons):
        """The rarer things: a picture with one word under it."""
        p, gap, y = 16, 6, self.H - 64
        items = [("Export", "export", "send"), ("One set", "lock", "lock"), ("New list", "new", "list"),
                 ("Camera", "camera", "camera"), ("Backdrop", "bg_menu", "page")]
        w = (self.W - 2 * p - gap * (len(items) - 1)) / len(items)
        for i, (label, action, icon) in enumerate(items):
            x = p + i * (w + gap)
            d.rounded_rectangle((x, y, x + w, y + 56), radius=10, fill=CARD_BG)
            self._icon(d, x + w / 2, y + 19, icon, 20, TEXT)
            d.text((x + w / 2, y + 42), label, font=self.f["label"], fill=MUTED, anchor="mm")
            buttons.append((int(x), y, int(x + w), y + 56, action))

    def _background_menu(self, img, d, v, buttons, top):
        p = 16
        bg = v.get("bg") or {}
        d.text((p, top), "Background", font=self.f["name"], fill=YELLOW)
        y = top + 34
        state = bg.get("state")
        status = {"ok": ("Learned. All good.", GREEN), "check": ("The table looks different now.", YELLOW),
                  "stale": ("The camera or the box has moved.", YELLOW)}.get(state, ("Not learned yet.", RED))
        d.text((p, y), status[0], font=self.f["body"], fill=status[1])
        y += 40
        for n, line in enumerate(("Take every card out of the box", "Press Learn"), 1):
            d.ellipse((p, y, p + 30, y + 30), fill=BUTTON_HI)
            d.text((p + 15, y + 15), str(n), font=self.f["button"], fill=TEXT, anchor="mm")
            d.text((p + 42, y + 15), line, font=self.f["body"], fill=TEXT, anchor="lm")
            y += 40
        if bg.get("saved_at"):
            d.text((p, y + 4), f"Last learned {bg['saved_at']}", font=self.f["small"], fill=MUTED)
            y += 24
        y += 18
        self._button(d, (p, y, self.W - p, y + 52), "Learn", "bg_learn", buttons, primary=True, icon="camera")
        y += 60
        half = (self.W - 2 * p - 6) / 2
        self._button(d, (p, y, int(p + half), y + 44), "Forget it", "bg_clear", buttons, danger=True)
        self._button(d, (int(p + half + 6), y, self.W - p, y + 44), "Close", "bg_close", buttons)

    def _review(self, img, d, v, buttons, top):
        p = 16
        r = v["review"]
        d.text((p, top), "Which card is it?", font=self.f["name"], fill=YELLOW)
        y = top + 34
        self._paste(img, r["image"], p, y, 110, 153)
        x = p + 122
        for i, c in enumerate(r["choices"][:5]):
            box = (x, y + i * 52, self.W - p, y + i * 52 + 46)
            d.rounded_rectangle(box, radius=8, fill=BUTTON)
            self._paste(img, c["image"], x + 6, box[1] + 3, 28, 40, radius=3)
            d.text((x + 44, box[1] + 23), f"{i + 1}  " + self._fit(c["name"], self.f["row"], self.W - p - x - 72),
                   font=self.f["row"], fill=TEXT, anchor="lm")
            buttons.append((*box, f"pick:{i}"))
        y += 5 * 52 + 6
        half = (self.W - 2 * p - 6) / 2
        self._button(d, (p, y, int(p + half), y + 46), "Type it", "search", buttons, icon="edit")
        self._button(d, (int(p + half + 6), y, self.W - p, y + 46), "Skip", "skip", buttons, icon="no")

    def _typing(self, img, d, v, buttons, top):
        p = 16
        t = v["typing"]
        title = "Type the card name" if t["kind"] == "search" else "Only scan one set (its code)"
        d.text((p, top), title, font=self.f["name"], fill=YELLOW)
        y = top + 34
        d.rounded_rectangle((p, y, self.W - p, y + 38), radius=8, fill=(14, 15, 18), outline=BUTTON_HI)
        d.text((p + 12, y + 19), self._fit(t["text"], self.f["body"], self.W - 2 * p - 30) + "|", font=self.f["body"],
               fill=TEXT, anchor="lm")
        y += 50
        for i, name in enumerate(t["matches"][:5]):
            sel = i == t["sel"]
            box = (p, y, self.W - p, y + 34)
            d.rounded_rectangle(box, radius=8, fill=BUTTON_HI if sel else BUTTON)
            d.text((p + 12, y + 17), self._fit(name, self.f["row"], self.W - 2 * p - 24), font=self.f["row"],
                   fill=GREEN if sel else TEXT, anchor="lm")
            buttons.append((*box, f"sugg:{i}"))
            y += 40
        d.text((p, y + 6), "Enter = OK     Esc = cancel",
               font=self.f["small"], fill=MUTED)

    # ---- main ---------------------------------------------------------------

    def render(self, view, key):
        """view: dict built by the scanner; key: anything that changes when view does."""
        if key == self._key and self._cache is not None:
            return self._cache
        img = Image.new("RGB", (px(self.W), px(self.H)), BG)
        d = SmoothDraw(img)
        buttons = self._buttons = []
        if view.get("deck_mode"):
            self._deck_header(d, view)
        else:
            self._header(d, view)
        top = 90
        if view.get("bg_menu"):
            self._background_menu(img, d, view, buttons, top)
        elif view.get("typing"):
            self._typing(img, d, view, buttons, top)
        elif view.get("review"):
            self._review(img, d, view, buttons, top)
        else:
            y = self._last_card(img, d, view, buttons, top)
            y = self._scan_control(d, view, buttons, y - 4)
            footer_row = view.get("show_destination") or view.get("deck_mode")
            self._recent(img, d, view, y + 4, self.H - 122 if footer_row else self.H - 70)
            if view.get("deck_mode"):
                self._deck_footer(d, buttons, view)
            elif view.get("show_destination"):
                self._view = view
                self._destination(d, buttons)
        self._footer_buttons(d, buttons)
        out = cv2.cvtColor(np.asarray(img), cv2.COLOR_RGB2BGR)
        self._key, self._cache = key, (out, buttons)
        return self._cache
