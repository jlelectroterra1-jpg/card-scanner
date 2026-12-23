"""Small drawing toolkit for the app's screens (Pillow, same look as the side panel):
fonts and colours, buttons, chips, text boxes, dropdown lists and pop-up dialogs.
Everything is drawn into images; clickable areas are returned as
[(x0, y0, x1, y1, action)] lists and handled by the caller."""
import os

import cv2
import numpy as np
from PIL import Image, ImageDraw

from panel import (BG, BOLD, ICON_FONT, REGULAR, BUTTON, BUTTON_HI, CARD_BG, EDGE, GOLD, GREEN, MUTED, RARITY, RED, TEXT, YELLOW,  # noqa: F401
                   RawDraw, SmoothDraw, _font, design_size, fit_picture, px)

NAV_BG = (9, 10, 17)
INPUT_BG = (9, 10, 17)
ROW_ALT = (20, 23, 35)
ROW_SEL = (35, 62, 68)
BLUE = (130, 185, 255)
DARK = (14, 20, 24)  # words on a bright button
# One colour per bracket, the same everywhere: green is gentle, red is fierce.
BRACKET = {2: (104, 214, 140), 3: (255, 203, 92), 4: (255, 150, 84), 5: (255, 112, 112), 0: (156, 164, 188)}
# Pictures from Windows' own icon font (Segoe MDL2 Assets).
ICONS = {k: chr(v) for k, v in dict(
    camera=0xE722, collection=0xE8F1, decks=0xE81E, analyse=0xE8AB, brackets=0xE734, swap=0xE8AB, test=0xE768, add=0xE710, search=0xE721,
    print=0xE749, more=0xE712, delete=0xE74D, undo=0xE7A7, edit=0xE70F, yes=0xE73E, no=0xE711, back=0xE72B, why=0xE897,
    get=0xE896, send=0xE898, refresh=0xE72C, settings=0xE713, lock=0xE72E, unlock=0xE785, up=0xE74A, down=0xE74B,
    right=0xE72A, idea=0xEA80, buy=0xE7BF, saved=0xE74E, play=0xE768, stop=0xE71A, pause=0xE769, link=0xE71B, heart=0xEB51, star=0xE735,
    list=0xE8FD, warn=0xE7BA, person=0xE77B, page=0xE774, hand=0xE8B9, copy=0xE8C8, sort=0xE8CB, clock=0xE823, build=0xE90F,
    land=0xE707, shield=0xEA18, combo=0xE71B, chart=0xE9D9, fight=0xE945).items()}

_icon_fonts = {}


class Fonts:
    _cache = None

    @classmethod
    def get(cls):
        if cls._cache is None:
            cls._cache = {
                "title": _font(BOLD, 25), "big": _font(BOLD, 28), "huge": _font(BOLD, 46), "price": _font(BOLD, 20), "name": _font(BOLD, 19),
                "body": _font(REGULAR, 17), "small": _font(REGULAR, 15), "label": _font(BOLD, 14), "button": _font(BOLD, 16),
                "row": _font(REGULAR, 16), "rowb": _font(BOLD, 16), "tab": _font(BOLD, 18),
            }
        return cls._cache


class Painter:
    """A PIL image plus helpers; collects clickable areas in self.hits."""

    def __init__(self, w, h, bg=BG):
        self.w, self.h = w, h
        self.img = Image.new("RGB", (px(w), px(h)), bg)
        self.d = SmoothDraw(self.img)
        self.f = Fonts.get()
        self.hits = []
        self.zooms = []  # [(x0, y0, x1, y1, scryfall id)]: card pictures that get bigger under the mouse

    def to_bgr(self):
        return cv2.cvtColor(np.asarray(self.img), cv2.COLOR_RGB2BGR)

    def fit(self, text, font, width):
        text = str(text)
        if font.getlength(text) <= width:
            return text
        while text and font.getlength(text + "…") > width:
            text = text[:-1]
        return text + "…"

    def text(self, xy, text, font="body", fill=TEXT, anchor="la", width=None):
        f = self.f[font]
        if width is not None:
            text = self.fit(text, f, width)
        self.d.text(xy, str(text), font=f, fill=fill, anchor=anchor)

    def hit(self, box, action):
        self.hits.append((int(box[0]), int(box[1]), int(box[2]), int(box[3]), action))

    def icon(self, x, y, name, size=18, fill=TEXT):
        """A small picture centred on (x, y)."""
        if size not in _icon_fonts:
            _icon_fonts[size] = _font(ICON_FONT, size)
        self.d.text((x, y), ICONS[name], font=_icon_fonts[size], fill=fill, anchor="mm")

    def button_w(self, label, icon=None, font="button"):
        return self.f[font].getlength(label) + 28 + (26 if icon else 0)

    def button(self, box, label, action, style="normal", font="button", radius=10, icon=None):
        x0, y0, x1, y1 = box
        fill = {"primary": GREEN, "selected": BUTTON_HI, "ghost": CARD_BG}.get(style, BUTTON)
        self.d.rounded_rectangle(box, radius=radius, fill=fill, outline=GREEN if style == "selected" else None, width=2)
        colour = (10, 30, 16) if style == "primary" else (RED if style == "danger" else
                                                          (MUTED if style == "disabled" else TEXT))
        size = min(self.f[font].size + 2, 24)
        extra = size + 8 if icon and label else 0
        label = self.fit(label, self.f[font], x1 - x0 - 10 - extra)
        w = self.f[font].getlength(label) + extra
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        if icon:
            self.icon(cx - w / 2 + size / 2 if label else cx, cy + 1, icon, size, colour)
        self.d.text((cx + extra / 2, cy), label, font=self.f[font], fill=colour, anchor="mm")
        if style != "disabled" and action is not None:
            self.hit(box, action)

    def tick_box(self, box, on, action):
        """A checkbox. The tick is drawn: the app's fonts have no tick character."""
        self.button(box, "", action, style="primary" if on else "normal")
        if on:
            cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
            self.d.line([(cx - 6, cy), (cx - 2, cy + 5), (cx + 6, cy - 5)], fill=(10, 30, 16), width=3)

    def dropdown(self, box, label, action, active=False):
        """A button that opens a list: label + small down-arrow."""
        x0, y0, x1, y1 = box
        self.d.rounded_rectangle(box, radius=10, fill=BUTTON_HI if active else BUTTON)
        self.d.text((x0 + 12, (y0 + y1) / 2), self.fit(label, self.f["button"], x1 - x0 - 30), font=self.f["button"],
                    fill=YELLOW if active else TEXT, anchor="lm")
        cx, cy = x1 - 13, (y0 + y1) / 2
        self.d.polygon([(cx - 4, cy - 2), (cx + 4, cy - 2), (cx, cy + 3)], fill=MUTED)
        self.hit(box, action)

    def chip(self, x, y, text, colour, fill=BUTTON, icon=None):
        dx = 22 if icon else 0
        w = self.f["label"].getlength(text) + 18 + dx
        self.d.rounded_rectangle((x, y, x + w, y + 24), radius=12, fill=fill)
        if icon:
            self.icon(x + 17, y + 13, icon, 14, colour)
        self.d.text((x + 9 + dx, y + 12), text, font=self.f["label"], fill=colour, anchor="lm")
        return x + w + 6

    def badge(self, right, y, number, h=34, left=False):
        """A bracket's number in its own colour, its right edge at `right` (or left=True: its left edge)."""
        from brackets import SHORT
        label = SHORT[number]
        w = max(h + 4, self.f["name"].getlength(label) + 20)
        right += w if left else 0
        self.d.rounded_rectangle((right - w, y, right, y + h), radius=10, fill=BRACKET[number])
        self.d.text((right - w / 2, y + h / 2), label, font=self.f["name"], fill=DARK, anchor="mm")
        return right if left else right - w

    def lines(self, x, y, text, font="body", fill=TEXT, width=400, most=99, step=None):
        """Words over several lines, cut off with ... after `most`. Returns where the next line goes."""
        f = self.f[font]
        step = step or round(f.size * 1.4)
        got = _wrap(str(text), f, width)
        for i, line in enumerate(got[:most]):
            if i == most - 1 and len(got) > most:
                line = self.fit(line + " " + got[most], f, width) if f.getlength(line + " …") > width else line + " …"
            self.d.text((x, y), line, font=f, fill=fill, anchor="la")
            y += step
        return y

    def toast(self, text, colour, x0, x1):
        """A short message at the bottom, between x0 and x1; long ones take two lines."""
        got = _wrap(text, self.f["body"], x1 - x0 - 60)[:3]
        w, h = max(self.f["body"].getlength(t) for t in got) + 40, 24 * len(got) + 18
        x, y = (x0 + x1 - w) / 2, self.h - h - 12
        self.d.rounded_rectangle((x, y, x + w, y + h), radius=16, fill=(46, 52, 75), outline=colour)
        for i, t in enumerate(got):
            self.d.text((x + w / 2, y + 21 + i * 24), t, font=self.f["body"], fill=colour, anchor="mm")

    def input_box(self, box, text, placeholder, focused, action):
        x0, y0, x1, y1 = box
        self.d.rounded_rectangle(box, radius=8, fill=INPUT_BG, outline=YELLOW if focused else BUTTON_HI)
        shown = text if text else placeholder
        colour = TEXT if text else MUTED
        t = self.fit(shown, self.f["body"], x1 - x0 - 26)
        self.d.text((x0 + 10, (y0 + y1) / 2), t + ("|" if focused and text else ""), font=self.f["body"],
                    fill=colour, anchor="lm")
        if focused and not text:
            self.d.text((x0 + 9, (y0 + y1) / 2), "|", font=self.f["body"], fill=TEXT, anchor="lm")
        self.hit(box, action)

    def paste(self, bgr, x, y, w, h, radius=4, card=None):
        if card:
            self.zooms.append((x, y, x + w, y + h, card))
        if bgr is None:
            self.d.rounded_rectangle((x, y, x + w, y + h), radius=radius, fill=BUTTON)
            return
        w, h = px(w), px(h)
        tile = Image.fromarray(cv2.cvtColor(fit_picture(bgr, w, h), cv2.COLOR_BGR2RGB))
        mask = Image.new("L", (w, h), 0)
        ImageDraw.Draw(mask).rounded_rectangle((0, 0, w - 1, h - 1), radius=px(radius), fill=255)
        self.img.paste(tile, (px(x), px(y)), mask)

    def art_banner(self, bgr, box, radius=12):
        """A card's artwork, softened and darkened, filling a box and fading out to the left."""
        x0, y0, x1, y1 = (px(v) for v in box)
        w, h = x1 - x0, y1 - y0
        ih, iw = bgr.shape[:2]
        art = bgr[int(ih * 0.12):int(ih * 0.54), int(iw * 0.08):int(iw * 0.92)]
        ah, aw = art.shape[:2]
        aw_h = min(ah, max(1, int(aw * h / w)))  # crop to the box's shape, a little above the middle (faces)
        top = int((ah - aw_h) * 0.3)
        art = cv2.GaussianBlur(cv2.resize(art[top:top + aw_h], (w, h), interpolation=cv2.INTER_CUBIC), (0, 0), 3)
        fade = np.linspace(0.05, 0.5, w, dtype=np.float32)[None, :, None]
        base = np.asarray(CARD_BG, np.float32)
        out = (cv2.cvtColor(art, cv2.COLOR_BGR2RGB) * fade + base * (1 - fade)).astype(np.uint8)
        mask = Image.new("RGB", (w, h), (0, 0, 0))
        RawDraw(mask).rounded_rectangle((0, 0, w - 1, h - 1), radius=px(radius), fill=(255, 255, 255))
        self.img.paste(Image.fromarray(out), (x0, y0), mask.convert("L"))

    def rarity_dot(self, x, y, rarity):
        self.d.ellipse((x, y, x + 9, y + 9), fill=RARITY.get(rarity or "", MUTED))

    def popup_list(self, x, y, width, items, action_prefix, selected=None, max_rows=12):
        """A dropdown's open list: items = [(value, label)] or [(value, label, icon)]. Draws over everything."""
        items = items[:max_rows]
        step = min(40, (self.h - 60) // max(1, len(items)))
        h = step * len(items) + 8
        y = min(y, self.h - h - 4)
        self.d.rounded_rectangle((x, y, x + width, y + h), radius=10, fill=(31, 35, 52), outline=BUTTON_HI)
        for i, (value, label, *icon) in enumerate(items):
            ry, dx = y + 4 + i * step, 32 if icon else 0
            if value == selected:
                self.d.rounded_rectangle((x + 4, ry, x + width - 4, ry + step - 2), radius=6, fill=BUTTON_HI)
            if icon:
                self.icon(x + 26, ry + step / 2, icon[0], 18, MUTED)
            self.d.text((x + 14 + dx, ry + step / 2 - 1), self.fit(label, self.f["row"], width - 28 - dx), font=self.f["row"],
                        fill=YELLOW if value == selected else TEXT, anchor="lm")
            self.hit((x + 4, ry, x + width - 4, ry + step - 2), (action_prefix, value))
        return (x, y, x + width, y + h)


CARD_MAX = 185  # tallest card picture in a list: easy to see, but still calm


def card_grid(width, height, strip, head=0, gap=10):
    """Card pictures in rows: (columns, row height, picture width, picture height), sized so at least two rows fit in
    `height` under a heading, with `strip` pixels for words under each picture."""
    ph = max(150, min(CARD_MAX, (height - head) // 2 - strip - gap))
    pw = round(ph * 63 / 88)
    cols = max(1, int((width + gap) // (pw + gap)))
    pw = min(round(CARD_MAX * 63 / 88), (width - (cols - 1) * gap) // cols - 6)
    return cols, ph + strip + gap, min(pw, round(ph * 63 / 88)), ph


def highlight(canvas_bgr, box):
    """Lighten a button or row (the one under the mouse), in place, keeping its rounded corners."""
    H, W = canvas_bgr.shape[:2]
    x0, y0, x1, y1 = max(0, px(box[0])), max(0, px(box[1])), min(W, px(box[2]) + 1), min(H, px(box[3]) + 1)
    if x1 - x0 < 4 or y1 - y0 < 4:
        return
    mask = Image.new("RGB", (x1 - x0, y1 - y0), (0, 0, 0))
    RawDraw(mask).rounded_rectangle((0, 0, x1 - x0 - 1, y1 - y0 - 1), radius=px(8), fill=(26, 24, 22))
    canvas_bgr[y0:y1, x0:x1] = cv2.add(canvas_bgr[y0:y1, x0:x1], np.asarray(mask))


def pop_card(canvas_bgr, img, box, top=0):
    """Draw a card picture, big enough to read, beside box (the small picture under the mouse), in place."""
    H, W = design_size(canvas_bgr)
    h, w = design_size(img)
    x = int(box[2]) + 12 if box[2] + 12 + w <= W - 8 else max(8, int(box[0]) - 12 - w)
    y = int(max(top + 8, min((box[1] + box[3] - h) / 2, H - h - 8)))
    p = Painter(1, 1)
    p.img = Image.fromarray(cv2.cvtColor(canvas_bgr, cv2.COLOR_BGR2RGB))
    p.d = SmoothDraw(p.img)
    p.d.rounded_rectangle((x - 4, y - 4, x + w + 3, y + h + 3), radius=22, fill=GOLD)
    p.paste(img, x, y, w, h, radius=19)
    canvas_bgr[:] = p.to_bgr()


# ---------------------------------------------------------------- dialogs

def over(canvas_bgr):
    """(a Painter over the whole window with everything behind it darkened, its width, its height)."""
    H, W = design_size(canvas_bgr)
    p = Painter(1, 1)
    p.w, p.h = W, H
    p.img = Image.fromarray(cv2.cvtColor((canvas_bgr.astype(np.float32) * 0.35).astype(np.uint8), cv2.COLOR_BGR2RGB))
    p.d = SmoothDraw(p.img)
    return p, W, H


class Dialog:
    """A pop-up over the whole window. kind: 'confirm' (buttons), 'input' (a text field
    + buttons) or 'choice' (a list of options). on_done(value, text) is called with the
    chosen button/option value (None = cancelled)."""

    def __init__(self, title, message="", buttons=None, kind="confirm", text="", placeholder="",
                 options=None, on_done=None, numeric=False):
        self.title, self.kind = title, kind
        self.message = message if isinstance(message, (list, tuple)) else [m for m in str(message).split("\n") if m]
        self.buttons = buttons or [("OK", True, "primary")]
        self.text, self.placeholder, self.numeric = text, placeholder, numeric
        self.options = options or []  # [(value, label, style)]
        self.on_done = on_done
        self.hits = []
        self.done = False

    def finish(self, value):
        self.done = True
        if self.on_done:
            self.on_done(value, self.text)

    def draw(self, canvas_bgr):
        """Draw the dialog over a BGR canvas (dimming everything else)."""
        p, W, H = over(canvas_bgr)
        bw = 600
        lines = []
        for m in self.message:  # "## " in front makes a heading
            lines += ["## " + t for t in _wrap(m[3:], p.f["name"], bw - 48)] if m.startswith("## ") else _wrap(m, p.f["body"], bw - 48)
        bh = 76 + 26 * len(lines) + (60 if self.kind == "input" else 0) + 50 * len(self.options) + 74
        x0, y0 = (W - bw) // 2, max(20, (H - bh) // 2)
        p.d.rounded_rectangle((x0, y0, x0 + bw, y0 + bh), radius=14, fill=CARD_BG, outline=BUTTON_HI)
        p.text((x0 + 24, y0 + 20), self.title, font="title", width=bw - 48)
        y = y0 + 64
        for line in lines:
            head = line.startswith("## ")
            p.text((x0 + 24, y + (2 if head else 0)), line[3:] if head else line, font="name" if head else "body", fill=YELLOW if head else TEXT)
            y += 26
        if self.kind == "input":
            y += 6
            p.input_box((x0 + 24, y, x0 + bw - 24, y + 44), self.text, self.placeholder, True, None)
            y += 54
        for value, label, style in self.options:
            p.button((x0 + 24, y, x0 + bw - 24, y + 42), label, ("opt", value), style=style or "normal")
            y += 50
        y = y0 + bh - 60
        bx = x0 + bw - 24
        for label, value, style in reversed(self.buttons):
            w = p.f["button"].getlength(label) + 36
            p.button((bx - w, y, bx, y + 42), label, ("btn", value), style=style)
            bx -= w + 10
        self.hits = p.hits
        return p.to_bgr()

    def click(self, x, y):
        for x0, y0, x1, y1, action in self.hits:
            if x0 <= x <= x1 and y0 <= y <= y1:
                if action and action[0] in ("btn", "opt"):
                    self.finish(action[1])
                return

    def key(self, key):
        if key == 27:
            self.finish(None)
        elif key == 13:
            default = next((v for _, v, s in self.buttons if s == "primary"), self.buttons[-1][1])
            self.finish(default)
        elif self.kind == "input":
            if key == 8:
                self.text = self.text[:-1]
            elif 32 <= key < 127:
                ch = chr(key)
                if not self.numeric or ch in "0123456789.,":
                    self.text += ch


def _wrap(text, font, width):
    words, lines, cur = text.split(), [], ""
    for w in words:
        trial = (cur + " " + w).strip()
        if font.getlength(trial) <= width or not cur:
            cur = trial
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines or [""]


def open_folder(path):
    if os.name == "nt":
        try:
            os.startfile(path)
        except OSError:
            pass
