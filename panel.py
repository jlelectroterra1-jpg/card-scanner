"""The scanner's side panel ("dashboard"), drawn with Pillow for proper fonts.

Panel.render(view) returns the panel as a BGR image plus clickable areas
[(x0, y0, x1, y1, action)]. It only redraws when what it shows has changed."""
import os

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

FONT_DIR = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")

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


class Panel:
    def __init__(self, width, height):
        self.W, self.H = width, height
        reg, semi, bold = ["segoeui.ttf", "arial.ttf"], ["seguisb.ttf", "arialbd.ttf"], ["segoeuib.ttf", "arialbd.ttf"]
        self.f = {
            "big": _font(bold, 27), "price": _font(bold, 30), "name": _font(semi, 19), "body": _font(reg, 15),
            "small": _font(reg, 13), "label": _font(semi, 12), "button": _font(semi, 14), "row": _font(reg, 14),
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

    def _button(self, d, box, label, action, buttons, primary=False, danger=False):
        x0, y0, x1, y1 = box
        d.rounded_rectangle(box, radius=8, fill=GREEN if primary else BUTTON)
        colour = (10, 30, 16) if primary else (RED if danger else TEXT)
        tw = self.f["button"].getlength(label)
        d.text(((x0 + x1 - tw) / 2, (y0 + y1) / 2), label, font=self.f["button"], fill=colour, anchor="lm")
        buttons.append((x0, y0, x1, y1, action))

    def _chip(self, d, x, y, text, colour):
        w = self.f["label"].getlength(text) + 14
        d.rounded_rectangle((x, y, x + w, y + 20), radius=10, fill=BUTTON)
        d.text((x + 7, y + 10), text, font=self.f["label"], fill=colour, anchor="lm")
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
        d.text((p, 14), f"{v['count']} card{'s' if v['count'] != 1 else ''}", font=self.f["big"], fill=TEXT)
        total = _money(v, v['total'])
        d.text((self.W - p, 14), total, font=self.f["big"], fill=GOLD if v["total"] >= 100 else TEXT, anchor="ra")
        x = self._scan_chip(d, p, 46, v)
        if v["rate"] and v.get("auto_scan"):
            sub = f"{v['rate']:.0f} cards/min"
            d.text((x, 56), sub, font=self.f["small"], fill=MUTED, anchor="lm")
            x += self.f["small"].getlength(sub) + 10
        if v.get("lock"):
            x = self._chip(d, x, 46, f"SET {v['lock'].upper()}", YELLOW)
        if v.get("foil_default"):
            x = self._chip(d, x, 46, "FOIL", YELLOW)
        bg = v.get("bg") or {}
        label, colour = {"ok": ("BG OK", GREEN), "check": ("CHECK BG", YELLOW),
                         "stale": ("RELEARN BG", YELLOW)}.get(bg.get("state"), ("NO BG", RED))
        x = self._chip(d, x, 46, label, colour)
        cam = f"camera {v['camera']}"
        d.text((self.W - p, 56), cam, font=self.f["small"], fill=MUTED, anchor="rm")
        d.line((p, 76, self.W - p, 76), fill=BUTTON, width=1)

    def _scan_chip(self, d, x, y, v):
        """SCANNING (green dot) / SCANNER OFF (red dot) - always visible in the header."""
        on = v.get("auto_scan")
        text = "SCANNING" if on else "SCANNER OFF"
        w = self.f["label"].getlength(text) + 30
        d.rounded_rectangle((x, y, x + w, y + 20), radius=10, fill=(30, 70, 44) if on else BUTTON)
        d.ellipse((x + 8, y + 6, x + 16, y + 14), fill=GREEN if on else RED)
        d.text((x + 22, y + 10), text, font=self.f["label"], fill=GREEN if on else TEXT, anchor="lm")
        return x + w + 6

    def _scan_control(self, d, v, buttons, top):
        """The Start / Stop Scan button, between the last card and the recent list."""
        p = 16
        on = v.get("auto_scan")
        box = (p, top, p + 190, top + 40)
        if on:
            d.rounded_rectangle(box, radius=10, fill=BUTTON_HI, outline=RED, width=2)
            d.text(((box[0] + box[2]) / 2, top + 20), "Stop Scan  (P)", font=self.f["button"], fill=TEXT, anchor="mm")
        else:
            d.rounded_rectangle(box, radius=10, fill=GREEN)
            d.text(((box[0] + box[2]) / 2, top + 20), "Start Scan  (P)", font=self.f["button"], fill=(10, 30, 16),
                   anchor="mm")
        buttons.append((*box, "scan_toggle"))
        if v.get("show_destination"):  # (the header already says whether it's scanning)
            skip = v.get("skip_owned")
            b = (box[2] + 8, top, self.W - p, top + 40)
            d.rounded_rectangle(b, radius=10, fill=(30, 70, 44) if skip else BUTTON, outline=GREEN if skip else EDGE)
            d.text(((b[0] + b[2]) / 2, top + 20), f"Skip cards I have: {'ON' if skip else 'OFF'}", font=self.f["button"],
                   fill=GREEN if skip else TEXT, anchor="mm")
            buttons.append((*b, "skip_owned"))
            return top + 50
        x = box[2] + 14
        d.ellipse((x, top + 9, x + 10, top + 19), fill=GREEN if on else RED)
        d.text((x + 16, top + 14), "Scanning: ON" if on else "Scanning: OFF", font=self.f["button"],
               fill=GREEN if on else TEXT, anchor="lm")
        d.text((x, top + 32), "scans when a card holds still" if on else "SPACE scans one card",
               font=self.f["small"], fill=MUTED, anchor="lm")
        return top + 50

    def _last_card(self, img, d, v, buttons, top):
        p = 16
        last = v["last"]
        if last is None:
            d.rounded_rectangle((p, top, self.W - p, top + 250), radius=12, fill=CARD_BG, outline=EDGE)
            d.text((self.W / 2, top + 95), "Put a card in the box", font=self.f["name"], fill=TEXT, anchor="mm")
            for i, line in enumerate(["Press Start Scan, then it scans by itself" if not v.get("auto_scan") else
                                      "It scans by itself when the card holds still.",
                                      "Take it away (or drop the next one on top)",
                                      "and keep going."]):
                d.text((self.W / 2, top + 130 + i * 20), line, font=self.f["small"], fill=MUTED, anchor="mm")
            return top + 262
        d.rounded_rectangle((p, top, self.W - p, top + 250), radius=12, fill=CARD_BG, outline=EDGE)
        iw, ih = 148, 206
        self._paste(img, last["image"], p + 10, top + 10, iw, ih)
        buttons.append((p + 10, top + 10, p + 10 + iw, top + 10 + ih, "view_last"))  # click = large viewer
        x = p + 10 + iw + 14
        width = self.W - p - 10 - x
        y = top + 12
        for line in self._wrap2(last["name"], self.f["name"], width):
            d.text((x, y), line, font=self.f["name"], fill=TEXT)
            y += 25
        d.text((x, y + 2), self._fit(last["set_name"], self.f["small"], width), font=self.f["small"], fill=MUTED)
        y += 22
        rc = RARITY.get(last["rarity"], MUTED)
        d.ellipse((x, y + 5, x + 9, y + 14), fill=rc)
        d.text((x + 15, y), f"{last['set_code'].upper()} #{last['number']} · {last['rarity']}", font=self.f["small"], fill=MUTED)
        y += 26
        foil = last["finish"] != "nonfoil"
        cx = self._chip(d, x, y, last["finish"].upper() if foil else "NON-FOIL", YELLOW if foil else MUTED)
        uncertain = last.get("uncertain")
        if uncertain:
            self._chip(d, cx, y, "PRINTING UNCERTAIN", YELLOW)
        y += 32
        price = last["price"]
        # An uncertain printing's price is provisional ("~"): the cheapest regular printing was assumed.
        ptxt = ("~" if uncertain else "") + _money(v, price)
        d.text((x, y), ptxt, font=self.f["price"], fill=YELLOW if uncertain else (GOLD if price >= HIGH_VALUE else TEXT))
        y += 42
        parts = []
        if last.get("card_conf") is not None:
            parts.append(f"card {last['card_conf']:.0%}")
        if last.get("chosen"):
            parts.append("printing chosen by you")
        elif last.get("printing_conf") is not None:
            parts.append(f"printing {last['printing_conf']:.0%}")
        elif last["printings"] > 1:
            parts.append(f"printing {last['printing']} of {last['printings']}")
        if parts:
            d.text((x, y), self._fit(" · ".join(parts), self.f["small"], width), font=self.f["small"],
                   fill=YELLOW if uncertain else MUTED)
        if last.get("how"):
            d.text((x, y + 18), f"recognised by {last['how']}", font=self.f["small"], fill=MUTED)
        # Buttons along the bottom of the card block, under the picture.
        labels = [("‹ Print", "prev", False, False), ("Print ›", "next", False, False),
                  ("Choose", "choose", False, bool(uncertain)), ("Foil", "foil", False, False),
                  ("Remove", "remove", True, False)]
        bx, by = p + 10, top + 224
        n = len(labels)
        bw = (self.W - 2 * p - 20 - (n - 1) * 6) / n
        for i, (label, action, danger, primary) in enumerate(labels):
            x0 = bx + i * (bw + 6)
            self._button(d, (int(x0), by, int(x0 + bw), by + 22), label, action, buttons, danger=danger,
                         primary=primary)
        return self._have(d, last, buttons, top + 256) if last.get("have") else top + 262

    def _have(self, d, last, buttons, top):
        """NEW / YOU HAVE IT / EXTRA COPY, straight under the last card."""
        p = 16
        kind, text = last["have"]
        title, colour, fill = {"new": ("NEW", GREEN, (22, 62, 44)), "spare": ("YOU HAVE IT", YELLOW, (70, 56, 24)),
                               "copy": ("EXTRA COPY", (130, 185, 255), (28, 48, 84))}[kind]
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
        d.text((p, top), "RECENT", font=self.f["label"], fill=MUTED)
        if v.get("skipped") and v.get("show_destination"):
            label = f"{v['skipped']} skipped - show"
            w = self.f["label"].getlength(label) + 20
            self._button(d, (int(self.W - p - w), top - 4, self.W - p, top + 16), label, "show_skipped", self._buttons)
        y = top + 20
        row_h = 30
        for r in v["recent"]:
            if y + row_h > bottom:
                break
            self._paste(img, r["image"], p, y, 20, 28, radius=3)
            price = r["price"]
            ptxt = _money(v, price)
            pw = self.f["row"].getlength(ptxt)
            name = ("Skipped: " if r.get("skipped") else "") + r["name"] + (f" ({r['finish']})" if r["finish"] != "nonfoil" else "") + \
                (" - printing?" if r.get("uncertain") else "")
            d.text((p + 30, y + 14), self._fit(name, self.f["row"], self.W - 2 * p - 30 - pw - 60), font=self.f["row"],
                   fill=TEXT, anchor="lm")
            d.text((self.W - p - pw - 10, y + 14), r["set_code"].upper(), font=self.f["small"], fill=MUTED, anchor="rm")
            d.text((self.W - p, y + 14), ptxt, font=self.f["row"], fill=GOLD if price >= HIGH_VALUE else MUTED, anchor="rm")
            y += row_h
        if not v["recent"]:
            d.text((p, y + 4), "Nothing yet", font=self.f["small"], fill=MUTED)

    def _destination(self, d, buttons):
        """Where 'Add to Collection' puts the scanned cards, and the button itself."""
        dest = self.f
        p = 16
        y = self.H - 90
        v = self._view
        pending = v.get("pending", 0)
        name = v.get("destination") or "Main Collection"
        label = f"To: {name}"
        lw = self.W - 2 * p - 190
        box = (p, y, p + lw, y + 34)
        d.rounded_rectangle(box, radius=8, fill=BUTTON if v.get("can_choose_destination") else CARD_BG)
        d.text((p + 10, y + 17), self._fit(label, dest["button"], lw - 30), font=dest["button"], fill=TEXT, anchor="lm")
        if v.get("can_choose_destination"):
            cx, cy = p + lw - 14, y + 17
            d.polygon([(cx - 4, cy - 2), (cx + 4, cy - 2), (cx, cy + 3)], fill=MUTED)
            buttons.append((*box, "destination"))
        bx = p + lw + 6
        self._button(d, (bx, y, self.W - p, y + 34), f"Add {pending} to Collection" if pending else "Add to Collection",
                     "add_collection", buttons, primary=bool(pending))

    def _deck_header(self, d, v):
        """Scan Deck / Scan Commander mode: what we're scanning into, and progress."""
        dm = v["deck_mode"]
        p = 16
        if dm["kind"] == "commander":
            self._chip(d, p, 10, "SCAN THE " + ("PARTNER" if dm.get("partner") else "COMMANDER"), YELLOW)
            d.text((p, 38), self._fit(dm["name"], self.f["name"], self.W - 2 * p), font=self.f["name"], fill=TEXT)
            d.text((p, 64), "Put the commander in the box", font=self.f["small"], fill=MUTED)
            d.line((p, 84, self.W - p, 84), fill=BUTTON, width=1)
            return
        chip_x = self.W - p - (self.f["label"].getlength("SCANNING" if v.get("auto_scan") else "SCANNER OFF") + 30)
        self._scan_chip(d, chip_x, 8, v)
        x = self._chip(d, p, 8, "CHECKING DECK" if dm.get("check") else "SCANNING DECK", YELLOW)
        d.text((x + 4, 18), self._fit(dm["name"], self.f["button"], chip_x - x - 14), font=self.f["button"],
               fill=TEXT, anchor="lm")
        n, size = dm["count"], dm["size"]
        if n == size:
            text, colour = f"{n} / {size}  complete", GREEN
        elif n > size:
            text, colour = f"{n} / {size}  too many", YELLOW
        else:
            text, colour = f"{n} / {size}", TEXT
        d.text((p, 34), text, font=self.f["big"], fill=colour)
        d.text((self.W - p, 34), _money(v, dm["value"]), font=self.f["big"], fill=TEXT, anchor="ra")
        d.text((p, 68), self._fit(f"Commander: {dm['commander']}  -  {dm['unique']} unique", self.f["small"],
                                  self.W - 2 * p), font=self.f["small"], fill=MUTED)
        d.line((p, 86, self.W - p, 86), fill=BUTTON, width=1)

    def _deck_footer(self, d, buttons, v):
        dm = v["deck_mode"]
        p = 16
        y = self.H - 90
        if dm["kind"] == "commander":
            self._button(d, (p, y, self.W - p, y + 34), "Cancel", "cancel_commander", buttons)
            return
        half = (self.W - 2 * p - 6) * 0.62
        self._button(d, (p, y, p + half, y + 34), "See what changed" if dm.get("check") else "Finish scan", "finish_deck", buttons, primary=True)
        self._button(d, (p + half + 6, y, self.W - p, y + 34), "Pause", "pause_deck", buttons)

    def _footer_buttons(self, d, buttons):
        p, gap = 16, 6
        y = self.H - 46
        items = [("Export", "export", True), ("Lock set", "lock", False), ("New list", "new", False),
                 ("Camera", "camera", False), ("Background", "bg_menu", False)]
        widths = [self.f["button"].getlength(label) + 16 for label, _, _ in items]
        extra = (self.W - 2 * p - gap * (len(items) - 1) - sum(widths)) / len(items)
        x0 = p
        for (label, action, primary), w in zip(items, widths):
            w += extra
            self._button(d, (int(x0), y, int(x0 + w), y + 32), label, action, buttons, primary=primary)
            x0 += w + gap

    def _background_menu(self, img, d, v, buttons, top):
        p = 16
        bg = v.get("bg") or {}
        d.text((p, top), "Background", font=self.f["name"], fill=YELLOW)
        y = top + 34
        state = bg.get("state")
        status = {"ok": ("Learned - empty playmat is ignored.", GREEN),
                  "check": ("Saved background doesn't match what the camera sees now.", YELLOW),
                  "stale": ("Saved background is for a different camera or scan box.", YELLOW)}.get(
            state, ("No background learned - auto-scan is off.", RED))
        d.text((p, y), status[0], font=self.f["body"], fill=status[1])
        y += 24
        if bg.get("saved_at"):
            d.text((p, y), f"Learned {bg['saved_at']}  ·  camera {bg.get('camera')}  ·  box {bg.get('zone_text', '')}",
                   font=self.f["small"], fill=MUTED)
            y += 22
        for line in ["Take every card out of the scan box, then press Learn.",
                     "The scanner remembers it (also after restarting) and won't",
                     "treat the empty playmat as a card. Relearn if the camera,",
                     "the box, the playmat or the lighting changes a lot."]:
            d.text((p, y + 6), line, font=self.f["small"], fill=TEXT)
            y += 20
        y += 18
        self._button(d, (p, y, self.W - p, y + 36),
                     "Relearn background (B)" if state else "Learn background (B)", "bg_learn", buttons, primary=True)
        y += 44
        half = (self.W - 2 * p - 6) / 2
        self._button(d, (p, y, int(p + half), y + 34), "Clear background (K)", "bg_clear", buttons, danger=True)
        self._button(d, (int(p + half + 6), y, self.W - p, y + 34), "Close", "bg_close", buttons)

    def _review(self, img, d, v, buttons, top):
        p = 16
        r = v["review"]
        d.text((p, top), "Which card is it?", font=self.f["name"], fill=YELLOW)
        y = top + 34
        self._paste(img, r["image"], p, y, 110, 153)
        x = p + 122
        for i, c in enumerate(r["choices"][:5]):
            box = (x, y + i * 40, self.W - p, y + i * 40 + 34)
            d.rounded_rectangle(box, radius=8, fill=BUTTON)
            self._paste(img, c["image"], x + 6, box[1] + 3, 20, 28, radius=3)
            d.text((x + 34, box[1] + 17), f"{i + 1}  " + self._fit(c["name"], self.f["row"], self.W - p - x - 90),
                   font=self.f["row"], fill=TEXT, anchor="lm")
            d.text((self.W - p - 10, box[1] + 17), f"{c['score']:.0f}%", font=self.f["small"], fill=MUTED, anchor="rm")
            buttons.append((*box, f"pick:{i}"))
        y += 5 * 40 + 6
        half = (self.W - 2 * p - 6) / 2
        self._button(d, (p, y, int(p + half), y + 32), "Type the name (S)", "search", buttons)
        self._button(d, (int(p + half + 6), y, self.W - p, y + 32), "Skip (X)", "skip", buttons)

    def _typing(self, img, d, v, buttons, top):
        p = 16
        t = v["typing"]
        title = "Type the card name" if t["kind"] == "search" else "Lock to a set (code, empty = any)"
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
        d.text((p, y + 6), "ENTER = ok    ESC = cancel" + ("    Up / Down = choose" if t["kind"] == "search" else ""),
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
            self._recent(img, d, view, y + 4, self.H - 96 if footer_row else self.H - 56)
            if view.get("deck_mode"):
                self._deck_footer(d, buttons, view)
            elif view.get("show_destination"):
                self._view = view
                self._destination(d, buttons)
        self._footer_buttons(d, buttons)
        out = cv2.cvtColor(np.asarray(img), cv2.COLOR_RGB2BGR)
        self._key, self._cache = key, (out, buttons)
        return self._cache
