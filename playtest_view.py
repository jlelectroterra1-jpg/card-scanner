"""The Test pop-up on a deck: opening hands, 1,000 quick games, combos and real games against other decks (playtest.py)."""
import math
import random

import playtest
from decks_view import when
from panel import BUTTON, BUTTON_HI, CARD_BG, GREEN, MUTED, RED, TEXT, YELLOW
from ui import BLUE, DARK, Dialog, over

TABS = [("hand", "Opening hand", "hand"), ("solo", "Quick games", "chart"), ("combos", "Combos", "combo"), ("forge", "Real games", "fight")]


def colour(value, good, fair):
    """Green, yellow or red. good < fair means that low is good."""
    if good < fair:
        return GREEN if value <= good else YELLOW if value <= fair else RED
    return GREEN if value >= good else YELLOW if value >= fair else RED


class TestDialog(Dialog):
    __test__ = False  # not a test case, whatever its name says

    def __init__(self, screen, tab="hand"):
        super().__init__("Test")
        self.app, self.store, self.images, self.deck_id = screen.app, screen.store, screen.images, screen.deck_id
        self.name, self.tab, self.scroll, self.error = screen.info["name"], tab, 0, ""
        udb = self.app.userdb
        self.cards, self.leaders = playtest.read_deck(udb, self.store, self.deck_id)
        self.stamp = playtest.advisor.list_stamp(playtest.deck_rows(udb, self.store, self.deck_id))
        self.saved = playtest.load(udb, self.deck_id)
        self.rng, self.taken = random.Random(), -1
        self.new_hand()

    # ---- the hand

    def new_hand(self):
        self.library = self.cards[:]
        self.rng.shuffle(self.library)
        self.hand, self.library = self.library[:7], self.library[7:]
        self.taken, self.turn, self.back = self.taken + 1, 0, 0

    def keep(self):
        self.turn, self.back = 1, max(0, self.taken - 1)  # the first new hand is free

    # ---- drawing

    def fresh(self, kind):
        return (self.saved.get(kind) or {}).get("stamp") == self.stamp

    def run_solo(self):
        try:
            playtest.solo(self.app.userdb, self.store, self.deck_id)
            self.saved, self.error = playtest.load(self.app.userdb, self.deck_id), ""
        except ValueError as e:
            self.error = str(e)

    def draw(self, canvas_bgr):
        if self.tab in ("solo", "combos") and not self.fresh("solo") and not self.error:
            self.run_solo()
        p, W, H = over(canvas_bgr)
        self.box = x0, y0, x1, y1 = 40, 14, W - 40, H - 14
        p.d.rounded_rectangle(self.box, radius=16, fill=CARD_BG, outline=BUTTON_HI)
        p.text((x0 + 26, y0 + 36), f"Test: {self.name}", font="title", anchor="lm", width=x1 - x0 - 120)
        p.button((x1 - 60, y0 + 14, x1 - 16, y0 + 58), "", ("btn", None), icon="no")
        w = (x1 - x0 - 52 - 30) / 4
        for i, (tab, label, icon) in enumerate(TABS):
            x = x0 + 26 + i * (w + 10)
            p.button((x, y0 + 70, x + w, y0 + 120), label, ("tab", tab), style="selected" if tab == self.tab else "normal", font="tab", icon=icon)
        getattr(self, "_" + self.tab)(p, x0 + 26, y0 + 138, x1 - 26, y1 - 18)
        self.hits = p.hits
        return p.to_bgr()

    def _hand(self, p, x0, y0, x1, y1):
        if len(self.hand) < 7 and not self.turn:
            return p.text(((x0 + x1) / 2, (y0 + y1) / 2), "Add more cards first", font="big", fill=MUTED, anchor="mm")
        lands = sum(c["land"] for c in self.hand)
        p.icon(x0 + 14, y0 + 20, "land", 22, YELLOW)
        p.text((x0 + 36, y0 + 20), f"{lands} land{'s' if lands != 1 else ''}", font="title", anchor="lm", fill=colour(abs(lands - 3.5), 1, 1.5) if not self.turn else TEXT)
        said = (f"Tap {self.back} to put back" if self.back else f"Turn {self.turn}") if self.turn else "" if not self.taken else \
            "Free new hand" if self.taken == 1 else f"Keep it and put {self.taken - 1} back"
        p.text(((x0 + x1) / 2, y0 + 20), said, font="title", fill=YELLOW if self.back or self.taken > 1 else TEXT, anchor="mm")
        rows = 1 if len(self.hand) <= 8 else 2
        top, room = y0 + 48, y1 - 66 - y0 - 48
        cols = max(7, math.ceil(len(self.hand) / rows))
        w = min((x1 - x0 - 12 * (cols - 1)) / cols, (room - 12 * (rows - 1)) / rows * 63 / 88)
        h = w * 88 / 63
        for i, c in enumerate(self.hand):
            row = self.hand[i // cols * cols:(i // cols + 1) * cols]
            x = (x0 + x1 - len(row) * (w + 12) + 12) / 2 + i % cols * (w + 12)
            y = top + (room - rows * (h + 12) + 12) / 2 + i // cols * (h + 12)
            p.paste(self.images.small(c["id"], (self.store.card(c["id"]) or {}).get("image_normal"), round(w), round(h)), x, y, round(w), round(h), radius=9)
            if self.back:
                p.hit((x, y, x + w, y + h), ("back", i))
        mid, y = (x0 + x1) / 2, y1 - 52
        if not self.turn:
            p.button((mid - 250, y, mid - 8, y1), "Keep", ("keep",), style="primary", font="tab", icon="yes")
            p.button((mid + 8, y, mid + 250, y1), "New hand", ("new",), font="tab", icon="refresh")
        else:
            p.button((mid - 250, y, mid - 8, y1), "Draw a card", ("draw",) if not self.back else None, style="disabled" if self.back or not self.library else "primary", font="tab", icon="add")
            p.button((mid + 8, y, mid + 250, y1), "Start again", ("restart",), font="tab", icon="refresh")

    def _message(self, p, x0, y0, x1, y1, icon, text, fill=MUTED):
        p.icon((x0 + x1) / 2, (y0 + y1) / 2 - 50, icon, 44, fill)
        p.text(((x0 + x1) / 2, (y0 + y1) / 2 + 10), text, font="title", anchor="mm", width=x1 - x0)

    def _solo(self, p, x0, y0, x1, y1):
        if self.error:
            return self._message(p, x0, y0, x1, y1, "warn", self.error, YELLOW)
        r = self.saved["solo"]
        late = (r["commander"] or 99) - r["commander_cost"]
        tiles = [(f"{r['keep']}%", "good first hands", "hand", colour(r["keep"], 72, 60)),
                 (str(r["lands3"]), "lands on turn 3", "land", colour(r["lands3"], 2.7, 2.4)),
                 (f"{r['stuck']}%", "stuck on lands", "warn", colour(r["stuck"], 10, 20)),
                 (f"{r['colour']}%", "wrong colours", "brackets", colour(r["colour"], 20, 35)),
                 (f"Turn {r['commander']}" if r["commander"] else "Late", "commander", "star", colour(late, 1, 2)) if r["commander_cost"] else
                 (str(r["lands5"]), "lands on turn 5", "land", colour(r["lands5"], 4, 3.5))]
        w, h = (x1 - x0 - 48) / 5, 150
        for i, (big, words, icon, c) in enumerate(tiles):
            x = x0 + i * (w + 12)
            p.d.rounded_rectangle((x, y0, x + w, y0 + h), radius=14, fill=BUTTON)
            p.d.rounded_rectangle((x, y0, x + w, y0 + 8), radius=4, fill=c)
            p.icon(x + w / 2, y0 + 36, icon, 22, c)
            p.text((x + w / 2, y0 + 80), big, font="huge", fill=c, anchor="mm", width=w - 10)
            p.text((x + w / 2, y0 + 126), words, font="tab", anchor="mm", width=w - 12)
        top, mid = y0 + h + 20, x0 + (x1 - x0) * 0.56
        p.text((x0, top + 12), "Mana each turn", font="name", anchor="lm")
        base, most = y1 - 30, max(r["mana"] + [1])
        step = (mid - x0 - 30) / len(r["mana"])
        for i, m in enumerate(r["mana"]):
            x, bar = x0 + i * step, (base - top - 62) * m / most
            p.d.rounded_rectangle((x + 6, base - max(4, bar), x + step - 6, base), radius=6, fill=BLUE)
            p.text((x + step / 2, base - bar - 14), f"{m:.0f}", font="name", anchor="mm")
            p.text((x + step / 2, base + 16), str(i + 1), font="label", fill=MUTED, anchor="mm")
        p.text((mid, top + 12), "Tips", font="name", anchor="lm")
        y = top + 34
        for icon, text in playtest.tips(r):
            p.d.rounded_rectangle((mid, y, x1, y + 62), radius=12, fill=BUTTON)
            p.icon(mid + 30, y + 31, icon, 22, GREEN if icon == "yes" else YELLOW)
            p.text((mid + 58, y + 31), text, font="name", anchor="lm", width=x1 - mid - 70)
            y += 72
        p.text((x1 - 190, y1 - 21), f"{r['games']:,} games, {when(r['when'])}", font="small", fill=MUTED, anchor="rm")
        p.button((x1 - 176, y1 - 42, x1, y1), "Test again", ("solo",), icon="refresh")

    def _combos(self, p, x0, y0, x1, y1):
        if self.error:
            return self._message(p, x0, y0, x1, y1, "warn", self.error, YELLOW)
        r = self.saved["solo"]
        if not r["combos"]:
            return self._message(p, x0, y0, x1, y1, "combo", "No combos in this deck" if r["checked"] else "Combos not looked up yet")
        p.text((x0, y0 + 16), "How often you have all the pieces", font="title", anchor="lm")
        left = x1 - 3 * 130
        for i, t in enumerate(playtest.COMBO_TURNS):
            p.text((left + 130 * i + 65, y0 + 16), f"Turn {t}", font="name", fill=MUTED, anchor="mm")
        rows = ([dict(cards=[], by=r["any_combo"])] if len(r["combos"]) > 1 else []) + r["combos"]
        step, ids = 116, {c["name"]: c["id"] for c in self.cards + self.leaders}
        fit = max(1, int((y1 - 34 - y0 - 40) // step))
        self.scroll = max(0, min(self.scroll, len(rows) - fit))
        y = y0 + 40
        for c in rows[self.scroll:self.scroll + fit]:
            p.d.rounded_rectangle((x0, y, x1, y + step - 10), radius=12, fill=BUTTON)
            x = x0 + 12
            for n in c["cards"]:
                p.paste(self.images.small(ids.get(n), (self.store.card(ids.get(n)) or {}).get("image_normal"), 66, 92), x, y + 7, 66, 92, radius=5, card=ids.get(n))
                x += 74
            p.lines(x + 10, y + (20 if c["cards"] else 38), " + ".join(n.split(" // ")[0] for n in c["cards"]) or "Any of them", font="name", width=left - x - 24, most=3, step=24)
            for i, share in enumerate(c["by"]):
                p.text((left + 130 * i + 65, y + 53), f"{share}%", font="big", fill=GREEN if share >= 25 else YELLOW if share >= 10 else TEXT, anchor="mm")
            y += step
        p.text((x0, y1 - 8), "Tutors count. It does not check if the combo then works.", font="body", fill=MUTED, anchor="lm")
        if len(rows) > fit:
            p.text((x1, y1 - 8), "scroll for more", font="body", fill=MUTED, anchor="rm")

    def _forge(self, p, x0, y0, x1, y1):
        match = playtest.MATCHES.get(self.deck_id)
        if match and match.done and not match.stopped and not match.error and self.saved.get("forge", {}).get("when", "") != getattr(match, "seen", None):
            self.saved = playtest.load(self.app.userdb, self.deck_id)
            match.seen = self.saved.get("forge", {}).get("when", "")
        mid = (x0 + x1) / 2
        if match and not match.done:
            r = match.summary()
            p.text((mid, y0 + 60), "Playing in the background", font="big", anchor="mm")
            self._bar(p, x0 + 80, y0 + 110, x1 - 80, r, match.total)
            p.text((mid, y0 + 186), f"{r['played'] + r['failed']} of {match.total}", font="huge", anchor="mm")
            p.text((mid, y0 + 236), f"{r['won']} won, {r['lost']} lost", font="title", fill=MUTED, anchor="mm")
            p.text((mid, y0 + 290), "You can close this and carry on.", font="tab", fill=MUTED, anchor="mm")
            return p.button((mid - 110, y1 - 60, mid + 110, y1 - 8), "Stop", ("stop",), style="danger", font="tab", icon="stop")
        problem = match.error if match else ""
        r = self.saved.get("forge")
        if not playtest.forge_files() and not r:
            return self._message(p, x0, y0, x1, y1, "warn", "Forge is not on this PC. The other tests work.", YELLOW)
        if not r:
            self._message(p, x0, y0, x1, y1 - 100, "warn" if problem else "fight", problem or f"Play {playtest.OPPONENTS} real games", YELLOW if problem else GREEN)
            p.text((mid, y1 - 130), "About 7 minutes, hidden. The PC plays both decks.", font="tab", fill=MUTED, anchor="mm")
            return p.button((mid - 130, y1 - 74, mid + 130, y1 - 14), "Start", ("start",), style="primary", font="tab", icon="play")
        share = r["won"] / max(1, r["played"])
        p.text((x0, y0 + 34), f"Won {r['won']} of {r['played']}", font="huge", fill=colour(share, 0.5, 0.35), anchor="lm")
        if self.fresh("forge"):
            p.chip(x1 - 120, y0 + 12, when(r["when"]), GREEN, icon="saved")
        else:
            p.chip(x1 - 210, y0 + 12, "Deck changed since", YELLOW, icon="warn")
        self._bar(p, x0, y0 + 74, x1, r, r["played"])
        y, w = y0 + 122, (x1 - x0 - 36) / 4
        for i, (big, words, c) in enumerate([(f"Turn {r['win_turn']}" if r["win_turn"] else "-", "usual win", GREEN), (f"Turn {r['lose_turn']}" if r["lose_turn"] else "-", "usual loss", RED)]):
            p.d.rounded_rectangle((x0, y + i * 112, x0 + w, y + i * 112 + 100), radius=14, fill=BUTTON)
            p.text((x0 + w / 2, y + i * 112 + 38), big, font="big", fill=c, anchor="mm")
            p.text((x0 + w / 2, y + i * 112 + 74), words, font="tab", anchor="mm")
        for i, (title, names, c, icon) in enumerate((("Beat fastest", r["best"], GREEN, "yes"), ("Lost fastest to", r["worst"], RED, "no"))):
            x = x0 + w + 16 + i * ((x1 - x0 - w - 16) / 2 + 4)
            x2 = x + (x1 - x0 - w - 16) / 2 - 4
            p.d.rounded_rectangle((x, y, x2, y + 212), radius=14, fill=BUTTON)
            p.icon(x + 28, y + 30, icon, 20, c)
            p.text((x + 50, y + 30), title, font="tab", fill=c, anchor="lm")
            for j, n in enumerate(names or ["None"]):
                p.text((x + 20, y + 74 + j * 44), n, font="name", anchor="lm", width=x2 - x - 34)
        y += 236
        notes = ["The PC plays both decks, and it plays combos badly.", "Luck can move this by about 7 games."]
        if r["unknown"]:
            notes.append(f"Left out, Forge does not know them: {', '.join(r['unknown'])}")
        for n in notes:
            p.text((x0, y), n, font="body", fill=MUTED, anchor="lm", width=x1 - x0 - 230)
            y += 26
        if problem or self.error:
            p.text((x0, y), problem or self.error, font="body", fill=YELLOW, anchor="lm", width=x1 - x0 - 230)
        p.button((x1 - 210, y1 - 54, x1, y1), "Play again", ("start",), style="normal" if self.fresh("forge") else "primary", font="tab", icon="play")

    def _bar(self, p, x0, y, x1, r, total):
        """Green for won, red for lost, grey for a draw."""
        p.d.rounded_rectangle((x0, y, x1, y + 30), radius=12, fill=BUTTON_HI)
        x = x0
        for n, c in ((r["won"], GREEN), (r["lost"], RED), (r["draws"] + (r["failed"] if total > r["played"] else 0), MUTED)):
            w = (x1 - x0) * n / max(1, total)
            if w >= 1:
                p.d.rounded_rectangle((x, y, x + w, y + 30), radius=min(12, w / 2), fill=c)
                if w > 26:
                    p.text((x + w / 2, y + 15), str(n), font="name", fill=DARK, anchor="mm")
            x += w

    # ---- pressing

    def click(self, x, y):
        action = next((a for x0, y0, x1, y1, a in reversed(self.hits) if x0 <= x <= x1 and y0 <= y <= y1), None)
        if not action:
            return
        what = action[0]
        if what == "btn":
            self.finish(None)
        elif what == "tab":
            self.tab, self.scroll, self.error = action[1], 0, ""
        elif what == "new":
            self.new_hand()
        elif what == "restart":
            self.taken = -1
            self.new_hand()
        elif what == "keep":
            self.keep()
        elif what == "back":
            self.library.append(self.hand.pop(action[1]))
            self.back -= 1
        elif what == "draw":
            self.hand.append(self.library.pop(0))
            self.turn += 1
        elif what == "solo":
            self.run_solo()
        elif what == "stop":
            playtest.MATCHES[self.deck_id].stop()
        elif what == "start":
            self.error = ""
            try:
                name, app = self.name, self.app
                playtest.start_games(app.userdb.path, app.userdb, self.store, self.deck_id,
                                     on_end=lambda m: app.toast(f"{name} won {m.summary()['won']} of {len(m.games)} games. Press Test to see more", GREEN))
            except ValueError as e:
                self.error = str(e)
                self.app.toast(self.error, YELLOW)

    def key(self, key):
        if key == 27:
            self.finish(None)

    def wheel(self, delta):
        self.scroll += -1 if delta > 0 else 1
