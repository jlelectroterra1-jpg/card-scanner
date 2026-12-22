"""The Brackets tab: Wizards' rules for each bracket, and every Game Changer with whether you own it."""
import brackets
from decks_view import Images
from ui import BG, BRACKET, DARK, CARD_BG, GOLD, GREEN, MUTED, TEXT, Painter, _wrap, card_grid


class BracketsScreen:
    zooms = ()  # see ui.Painter.zooms

    def __init__(self, app, width, height):
        self.app, self.W, self.H = app, width, height
        self.scroll, self.version, self._key, self._cache = 0, 0, None, None
        self.images = Images(self.bump)
        self.refresh()

    def bump(self):
        self.version += 1

    def refresh(self):
        self.cards = brackets.changer_list(self.app.deck_store.conn)
        self.bump()

    def render(self):
        key = (self.version, self.scroll, self.H)
        if key == self._key:
            return self._cache
        p = Painter(self.W, self.H, BG)
        x, w, y = 16, 420, 14
        p.text((x, y), "The five brackets", font="title")
        y += 44
        p.text((x + w, 30), brackets.RULES_DATE, font="small", fill=MUTED, anchor="ra")
        n_lines = sum(len(_wrap(point, p.f["small"], w - 100)) for v in brackets.RULES.values() for point in v)
        step = max(15, min(21, (self.H - y - 8 - 38 * len(brackets.RULES)) / n_lines))  # roomier when the window is taller
        for n, points in brackets.RULES.items():
            lines = [(i == 0, line) for point in points for i, line in enumerate(_wrap(point, p.f["small"], w - 100))]
            h = 32 + step * len(lines)
            p.d.rounded_rectangle((x, y, x + w, y + h), radius=10, fill=CARD_BG)
            colour = BRACKET[max(n, 2)]
            p.d.rounded_rectangle((x, y, x + 52, y + h), radius=10, fill=colour)
            p.text((x + 26, y + h / 2), str(n), font="big", fill=DARK, anchor="mm")
            p.text((x + 66, y + 6), brackets.NAMES[n], font="rowb", fill=colour)
            for i, (first, line) in enumerate(lines):
                if first:
                    p.d.ellipse((x + 67, y + 35 + i * step, x + 72, y + 40 + i * step), fill=MUTED)
                p.text((x + 80, y + 28 + i * step), line, font="small")
            y += h + 6
        x0, right = x + w + 24, self.W - 16
        p.text((x0, 14), f"Game Changers ({len(self.cards)})", font="title")
        p.text((x0, 46), "Extra-strong cards. Green = you have one free.", font="small", fill=MUTED)
        p.text((right, 46), f"Updated {brackets.updated()}", font="small", fill=MUTED, anchor="ra")
        cols, step, cw, ch = card_grid(right - x0, self.H - 78, 46)
        gap = (right - x0 + 10) / cols
        rows, fit = -(-len(self.cards) // cols), max(1, int((self.H - 78) // step))
        self.scroll = max(0, min(self.scroll, rows - fit))
        for i, c in enumerate(self.cards[self.scroll * cols:(self.scroll + fit) * cols]):
            cx, cy = x0 + i % cols * gap, 74 + i // cols * step
            p.paste(self.images.small(c["id"], c["image_small"]), cx, cy, cw, ch, radius=8, card=c["id"])
            if c["fast"]:
                p.chip(cx + 4, cy + 4, "Fast mana", GOLD)
            p.hit((cx, cy, cx + cw, cy + ch), ("view", c["id"]))
            p.text((cx, cy + ch + 4), c["name"].split(" // ")[0], font="rowb", fill=TEXT, width=gap - 8)
            text, colour = mine(c)
            p.text((cx, cy + ch + 24), text, font="small", fill=colour, width=gap - 8)
        if rows > fit:
            p.text((right, self.H - 4), "scroll for more", font="small", fill=MUTED, anchor="rs")
        self.zooms = p.zooms
        self._key, self._cache = (self.version, self.scroll, self.H), (p.to_bgr(), p.hits)
        return self._cache

    def click(self, x, y, hits):
        card = next((a[1] for x0, y0, x1, y1, a in hits if x0 <= x <= x1 and y0 <= y <= y1), None)
        if card:
            from card_viewer import open_viewer
            open_viewer(self.app, self.app.deck_store.card(card))

    def wheel(self, delta):
        self.scroll = max(0, self.scroll + (-1 if delta > 0 else 1))

    def key(self, key):
        if key in (0x210000, 0x260000, 0x220000, 0x280000):  # Page Up, Up, Page Down, Down
            self.wheel(1 if key in (0x210000, 0x260000) else -1)


def mine(c):
    if c["free"]:
        return "You have one free", GREEN
    if c["decks"]:
        return "In " + ", ".join(c["decks"]), GOLD
    return ("You own it", GOLD) if c["owned"] else ("Not owned", MUTED)
