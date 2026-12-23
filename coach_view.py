"""'Get swaps' - the simple side of the Analyse tab. Check the card list, let Claude read the deck
and your free cards (advisor.py), then say yes or no to each swap. Swaps you make are listed as
'trying out' until you say how they played; what you reject is never offered to that deck again.
Nothing in a deck changes until you confirm it, and it can be undone."""
import ctypes
import os
import threading
import time
import webbrowser

import advisor
import analyser
import brackets
import edhrec_paste
from decks import DeckStore
from decks_view import advisor_short, when
from providers import edhrec_url
from ui import BG, BRACKET, BUTTON, BUTTON_HI, CARD_BG, EDGE, GOLD, GREEN, INPUT_BG, MUTED, RED, TEXT, YELLOW, Dialog, _wrap, over
from userdb import UserDB, UserDBError

READ_H, BUY_H, TRY_H, HEAD_H, PER_ROW = 118, 128, 76, 44, 3
SWAP_H = 252  # a row of swaps
RATING = {"core": ("Key card", GREEN), "good": ("Good", TEXT), "ok": ("Okay", MUTED), "weak": ("Weak", RED)}
COUNTS = [("Lands", "lands"), ("Ramp", "ramp"), ("Card Draw", "card draw"), ("Removal", "removal"), ("Board Wipe", "board wipes")]



def clipboard_count():
    """Goes up every time anything is copied. It says nothing about what was copied."""
    return ctypes.windll.user32.GetClipboardSequenceNumber() if os.name == "nt" else 0


def swap_tile(p, card, x, y, w, h, cut, add, reason, on, buttons, note=None):
    """[card going out] -> [card coming in], one short reason and a few buttons.
    card(p, name, x, y, w, h) draws a picture; buttons: (words, action, style, icon); note: (words, colour) at the top."""
    p.d.rounded_rectangle((x, y, x + w, y + h), radius=14, fill=(22, 48, 42) if on else CARD_BG, outline=GREEN if on else EDGE, width=2 if on else 1)
    ph = h - 126
    pw = min(ph * 63 / 88, (w - 70) / 2)
    ph, mid = pw * 88 / 63, x + w / 2
    for name, cx, colour, icon in ((cut, mid - 26 - pw / 2, RED, "no"), (add, mid + 26 + pw / 2, GREEN, "yes")):
        x0, y0 = cx - pw / 2, y + 12
        p.d.rounded_rectangle((x0 - 2, y0 - 2, x0 + pw + 2, y0 + ph + 2), radius=8, fill=colour)
        card(p, name, x0, y0, pw, ph)
        p.d.ellipse((x0 - 10, y0 - 10, x0 + 16, y0 + 16), fill=colour)
        p.icon(x0 + 3, y0 + 4, icon, 14, (14, 20, 24))
    p.icon(mid, y + 12 + ph / 2, "right", 26, TEXT)
    if note:
        p.chip(mid + 26 + pw - p.f["label"].getlength(note[0]) - 16, y + ph - 16, *note)
    p.lines(x + 14, y + ph + 22, reason, "small", width=w - 28, most=2, step=20)
    bw = (w - 24 - 6 * (len(buttons) - 1)) / len(buttons)
    for i, (label, action, style, icon) in enumerate(buttons):
        p.button((x + 12 + i * (bw + 6), y + h - 48, x + 12 + i * (bw + 6) + bw, y + h - 10), label, action, style=style, icon=icon)


class CoachPanel:
    def __init__(self, screen):
        self.s = screen
        self.state, self.rows, self.trying, self.facts = {}, [], [], {}
        self.accepted = set()
        self.saved = []       # advisor.saved_swaps: every answer still useful, newest first
        self.show = None      # the goal whose saved swaps are open, when it isn't the one you chose last
        self.started = None   # when Claude was asked, while waiting
        self.asking = None    # the deck it was asked about
        self.signed_out = False
        self.scroll = 0
        self.typing = None    # what you are typing to Claude, while the type bar is open
        self.view = "swaps"   # swaps | cards (what each card does) | buy
        self.step = ""        # what Claude is busy with
        self._done = None
        self._waiting = None  # the "waiting for your copy" pop-up, while it is open

    @property
    def app(self):
        return self.s.app

    @property
    def udb(self):
        return self.s.app.userdb

    @property
    def deck_id(self):
        return self.s.deck_id

    # ---- state -------------------------------------------------------------------------
    def load(self):
        """Read this deck's saved advice, hiding swaps that no longer apply."""
        self.accepted, self.scroll, self.signed_out, self.typing = set(), 0, False, None
        self.fits = {}   # card you don't play here -> Recommander's score, 0 to 1
        self._mine = {}  # card name -> your version of it (for the pictures)
        self.state, self.rows, self.trying, self.facts, self.pairs, self.saved = {}, [], [], {}, [], []
        if self.deck_id is None:
            return
        self.state = advisor.load_state(self.udb, self.deck_id)
        self.rows = [r for r in self.s.store.deck_cards(self.deck_id) if r["role"] in ("commander", "partner", "main")]
        self.trying = advisor.trying(self.udb, self.deck_id)
        self.fits = advisor.saved_scores(self.rows) if self.stats_on() else {}
        names = [r["card_name"] for r in self.rows] + [s["add"] for res in self.results() for s in res.get("swaps", [])]
        self.pairs = (brackets.known_pairs(r["card_name"] for r in self.rows) or []) + [c for res in self.results() for c in res.get("pairs") or [] if isinstance(c, dict)]
        self.facts = {n: dict(name=n, text=t or "", changer=bool(g)) for n, t, g in self.udb.conn.execute(
            f"SELECT name, oracle_text, game_changer FROM scry.oracle_cards WHERE name IN ({','.join('?' * len(names))})", names)}
        self.saved = advisor.saved_swaps(self.udb, self.deck_id, self.bracket()[0], self.rows)
        self.s.bump()

    def open_saved(self):
        """Coming (back) to a deck: show the swaps Claude found last, whichever bracket they were for."""
        self.show = None
        if self.saved and (self.entry() is None or not self.entry()["swaps"]):
            self.show = self.saved[0]["goal"]
        self.s.bump()

    def bracket(self, swaps=()):
        """(number, reasons) of the deck now, or with these swaps made."""
        out = {s["cut"] for s in swaps}
        names = [r["card_name"] for r in self.rows if r["card_name"] not in out] + [s["add"] for s in swaps]
        return brackets.bracket([self.facts[n] for n in dict.fromkeys(names) if n in self.facts], self.pairs,
                                [r["card_name"] for r in self.rows])

    def results(self):
        """Every saved answer: one per bracket you asked for, or the single one from before that was a choice."""
        return list((self.state.get("results") or {}).values()) or [r for r in [self.state.get("result")] if r]

    def goal(self):
        """What you chose: the bracket to bring the deck down to, else the usual goal."""
        return self.show or self.state.get("down") or self.s.profile()["goal"]

    def target(self):
        return advisor.target_for(self.goal(), self.bracket()[0])

    def going_down(self):
        return self.target() < self.bracket()[0]

    def to_do(self, swaps=()):
        """What still has to come out for the lower bracket you chose, once these swaps are made."""
        if self.bracket(swaps)[0] <= self.target():
            return []
        out = {s["cut"] for s in swaps}
        names = {r["card_name"] for r in self.rows if r["card_name"] not in out} | {s["add"] for s in swaps}
        return brackets.steps([self.facts[n] for n in sorted(names) if n in self.facts], self.pairs, self.target())

    def result(self):
        """The answer for the bracket you have chosen now."""
        return (self.entry() or {}).get("result")

    def entry(self):
        key = ("down" if self.going_down() else "") + str(self.target())
        return next((s for s in self.saved if s["key"] == key), None)

    def swaps(self):
        names = {r["card_name"] for r in self.rows}
        return advisor.still_possible(self.udb, self.deck_id, names, (self.result() or {}).get("swaps", []))

    def to_buy(self):
        names, verdicts = {r["card_name"] for r in self.rows}, self.udb.suggestion_feedback(self.deck_id)
        return [b for b in (self.result() or {}).get("buy") or []
                if b["add"] not in names and verdicts.get(b["add"]) != "not_for_deck"]

    def confirmed(self):
        return self.state.get("confirmed") == advisor.list_stamp(self.rows)

    def stats_on(self):
        """Ask the two player-data sites too? None until you've been asked."""
        return {"yes": True, "no": False}.get(self.udb.meta_get("player_stats"))

    def ask_stats(self, then=lambda: None):
        def done(v, _t):
            if v is not None:
                self.udb.meta_set("player_stats", "yes" if v else "no")
                self.fits = advisor.saved_scores(self.rows) if v else {}
                self.s.bump()
                then()
        self.app.open_dialog(Dialog("Use other players' stats too?", [
            "Each time you press Get swaps, this sends your commander and the deck's card names (nothing else) to two free "
            "sites: Recommander (cards that suit your deck) and Commander Spellbook (combos).",
            "Claude uses the answers as a hint. You need this for the Worth buying list."],
            buttons=[("Cancel", None, "normal"), ("No, without", False, "normal"), ("Yes, use them", True, "primary")], on_done=done))

    def elapsed(self):
        return int(time.time() - self.started) if self.started else None

    def save(self, **changes):
        self.state = advisor.save_state(self.udb, self.deck_id, **changes)
        self.s.bump()

    # ---- asking Claude, in the background -------------------------------------------------
    def run(self):
        if self.started or self.deck_id is None:
            return
        if not any(r["role"] == "commander" for r in self.rows):
            return self.app.toast("Choose this deck's commander on the Decks tab first", YELLOW)
        if self.stats_on() is None:
            return self.ask_stats(self.run)
        deck_id, path, goal = self.deck_id, self.udb.path, self.goal()
        self.started, self.asking, self.signed_out = time.time(), deck_id, False
        self.step = "Reading your deck"

        def step(text):
            self.step = text
            self.s.bump()

        def work():
            db = None
            try:
                db = UserDB(path)
                advisor.get_swaps(db, DeckStore(db), deck_id, goal, step)
                self._done = (deck_id, None)
            except Exception as e:  # noqa: BLE001
                self._done = (deck_id, e)
            finally:
                if db is not None:
                    db.close()
                self.s.bump()
        threading.Thread(target=work, daemon=True).start()

    def poll(self):
        self.watch_copy()
        done, self._done = self._done, None
        if done is None:
            return
        self.started = self.asking = None
        deck_id, err = done
        if isinstance(err, advisor.NotSignedIn):
            self.signed_out = True
        elif err and not isinstance(err, (advisor.AdviceError, UserDBError)):
            print(f"Get swaps: {err!r}")
            self.app.toast("Something went wrong in the app, so Claude couldn't look at your deck. Your deck is fine", RED)
        elif err:
            self.app.toast(f"No swaps this time: {err}", RED)
        elif deck_id == self.deck_id:
            self.load()
            if self.result() is None or not self.swaps():
                self.open_saved()
            n = len(self.swaps())
            self.app.toast(f"{n} swap{'s' if n != 1 else ''} ready. They are saved" if n else "Done. Nothing better found for this bracket", GREEN)
        else:
            self.app.toast(f"The swaps for {self.udb.deck(deck_id)['name']} are ready and saved" if self.udb.deck(deck_id) else "Done", GREEN)
        self.s.bump()

    # ---- left: the deck, and what the swaps should do -----------------------------------------
    def left(self, p, x0, x1, y):
        now, want = self.bracket()[0], self.target()
        found = {s["key"]: len(s["swaps"]) for s in self.saved}
        p.text((x0, y), "What do you want?", font="name")
        y += 32
        rows, bottom = [], self.s.H - 74
        for goal, n in advisor.TARGET.items():  # the brackets from where the deck is now, upwards
            if n >= min(now, 4):
                n = max(n, now)
                rows.append((n, str(n), ("goal", goal), f"Go up to {n}" if n > now else "Stronger, same bracket", "up" if n > now else "star"))
        rows += [(n, f"down{n}", ("c_down", n), f"Weaker, down to {brackets.SHORT[n]}", "down") for n in range(min(now, 5) - 1, 1, -1)]
        step = min(50, (bottom - 8 - y - 44) // len(rows))
        for n, key, action, label, icon in rows:
            on = n == want
            p.d.rounded_rectangle((x0, y, x1, y + step - 6), radius=10, fill=BUTTON_HI if on else CARD_BG, outline=GREEN if on else None, width=2)
            p.icon(x0 + 22, y + step / 2 - 2, icon, 18, BRACKET[n])
            p.text((x0 + 42, y + step / 2 - 3), label, font="button", anchor="lm")
            if found.get(key):
                w = p.f["label"].getlength(str(found[key])) + 36
                p.chip(x1 - w - 10, y + step / 2 - 15, str(found[key]), GREEN, fill=(24, 58, 44), icon="saved")
            p.hit((x0, y, x1, y + step - 6), action)
            y += step
        p.button((x0, y + 2, x1, y + 40), "More", ("c_more", None), icon="more", style="selected" if self.s.open_dd == "coach" else "normal")
        self._more_y = y
        chosen, by = len(self.accepted), bottom
        if self.started:
            other = "" if self.asking == self.deck_id else f"{(self.udb.deck(self.asking) or {'name': ''})['name']}: "
            p.d.rounded_rectangle((x0, by, x1, by + 60), radius=12, fill=BUTTON)
            p.icon(x0 + 30, by + 31, "clock", 22, YELLOW)
            p.text((x0 + 54, by + 30), f"{other}working {self.elapsed() // 60}:{self.elapsed() % 60:02d}", font="name", anchor="lm", width=x1 - x0 - 64)
        elif chosen:
            p.button((x0, by, x1, by + 60), f"Make {chosen} swap{'s' if chosen != 1 else ''}", ("c_apply", None), style="primary", font="name", icon="yes")
        else:  # with fresh swaps saved there is no need to ask again
            entry = self.entry()
            fresh = entry and entry["fresh"] and entry["swaps"]
            p.button((x0, by, x1, by + 60), "Look again" if self.result() else "Get swaps", ("c_start", None),
                     style="disabled" if self.state.get("checking") else "normal" if fresh else "primary", font="name", icon="refresh" if self.result() else "swap")

    def menu(self):
        """The More list on the left: (items, where its bottom goes)."""
        page = self.state.get("edhrec")
        items = [("c_keep", f"Never cut these cards ({len(self.udb.protected_cards(self.deck_id))})", "shield"),
                 ("c_stats", f"Player stats: {'on' if self.stats_on() else 'off'}", "person"),
                 ("c_edhrec", f"EDHREC page ({page['when']})" if page else "Add an EDHREC page", "page")]
        if self.udb.last_applied(self.deck_id) is not None:
            items.append(("undo", "Undo last change", "undo"))
        return items, self._more_y

    # ---- right --------------------------------------------------------------------------------
    def right(self, p, x0, x1, y):
        if self.deck_id is None:
            return
        cx, cy = (x0 + x1) / 2, self.s.H / 2
        if self.signed_out:
            p.icon(cx, cy - 130, "person", 60, MUTED)
            p.text((cx, cy - 70), "Sign in to Claude once", font="title", anchor="mm")
            p.text((cx, cy - 34), "It uses the plan you already pay for.", font="body", fill=MUTED, anchor="mm")
            p.button((cx - 210, cy, cx - 5, cy + 56), "Sign in", ("c_signin", None), style="primary", font="name")
            p.button((cx + 5, cy, cx + 210, cy + 56), "I've signed in", ("c_start", None), font="name")
        elif self.started and self.asking == self.deck_id:
            self._leader(p, cx, cy - 240, 160)
            p.text((cx, cy + 20), self.step + "...", font="title", anchor="mm")
            p.d.rounded_rectangle((cx - 220, cy + 50, cx + 220, cy + 62), radius=6, fill=BUTTON)
            p.d.rounded_rectangle((cx - 220, cy + 50, cx - 220 + 440 * min(0.95, 0.04 + self.elapsed() / 400), cy + 62), radius=6, fill=GREEN)
            p.text((cx, cy + 92), "This takes about 5 minutes.", font="body", fill=MUTED, anchor="mm")
            p.text((cx, cy + 118), "You can do other things. The swaps are saved for you.", font="body", fill=MUTED, anchor="mm")
        elif self.state.get("checking"):
            self._check_list(p, x0, x1, y)
        elif self.result() or self.trying:
            self._advice(p, x0, x1, y)
        elif self.going_down():
            self._way_down(p, x0, x1, y)
        else:
            self._leader(p, cx, cy - 235, 150)
            p.text((cx, cy + 10), "Find better cards you already own", font="title", anchor="mm")
            for i, (icon, line) in enumerate((("list", "Check the list"), ("clock", "Wait 5 minutes"), ("yes", "Say yes or no"))):
                bx = cx - 330 + i * 230
                p.d.rounded_rectangle((bx, cy + 50, bx + 200, cy + 150), radius=14, fill=CARD_BG)
                p.icon(bx + 100, cy + 84, icon, 30, GREEN)
                p.text((bx + 100, cy + 124), line, font="rowb", anchor="mm")
            p.text((cx, cy + 184), "Your deck only changes when you say so.", font="body", fill=MUTED, anchor="mm")

    def _leader(self, p, cx, y, w):
        name = next((r["card_name"] for r in self.rows if r["role"] == "commander"), None)
        if name:
            self._card(p, name, cx - w / 2, y, w, w * 88 / 63)

    def _way_down(self, p, x0, x1, y):
        """What to take out for a lower bracket. Worked out from the rules, so it needs no waiting."""
        bx = p.badge(x0, y + 4, self.bracket()[0], 44, left=True)
        p.icon(bx + 26, y + 27, "right", 22, MUTED)
        bx = p.badge(bx + 52, y + 4, self.target(), 44, left=True)
        p.text((bx + 16, y + 26), "Take these out", font="title", anchor="lm")
        y += 70
        names = brackets.forcing(list(self.facts.values()), self.pairs, self.target()) & {r["card_name"] for r in self.rows}
        for i, n in enumerate(sorted(names)[:8]):
            self._card(p, n, x0 + i * 126, y, 118, 165)
        y += 184 if names else 0
        for step in self.to_do():
            p.icon(x0 + 10, y + 13, "no", 16, RED)
            y = p.lines(x0 + 30, y, step, "body", width=x1 - x0 - 40) + 8
        p.lines(x0, y + 8, "Press Get swaps. Claude picks what to put in instead, from cards you own.", "body", MUTED, x1 - x0)

    def _check_list(self, p, x0, x1, y):
        cards = {}
        for r in self.rows:  # one picture per card, whichever printings it is made of
            cards[r["card_name"]] = cards.get(r["card_name"], 0) + r["quantity"]
        n = sum(cards.values())
        p.text((x0, y + 22), "Is this your deck?", font="title", anchor="lm")
        p.text((x0 + 250, y + 23), f"{n} cards" + ("" if n == 100 else " (should be 100)"), font="name", fill=GREEN if n == 100 else YELLOW, anchor="lm")
        p.button((x1 - 330, y, x1 - 196, y + 48), "Fix it", ("c_fix", None), icon="edit")
        p.button((x1 - 186, y, x1, y + 48), "Yes, go", ("c_confirm", None), style="primary", icon="yes", font="name")
        top, w = y + 62, 110  # as big as fits without scrolling
        while w > 40 and -(-len(cards) // int((x1 - x0 + 6) // (w + 6))) * (w * 88 / 63 + 6) > self.s.H - top - 8:
            w -= 2
        cols, h = int((x1 - x0 + 6) // (w + 6)), w * 88 / 63
        for i, (name, qty) in enumerate(cards.items()):
            x, yy = x0 + i % cols * (w + 6), top + i // cols * (h + 6)
            self._card(p, name, x, yy, w, h)
            if qty > 1:
                p.d.rounded_rectangle((x + w - 34, yy + h - 26, x + w - 3, yy + h - 3), radius=8, fill=(14, 16, 25))
                p.text((x + w - 18, yy + h - 15), f"x{qty}", font="label", anchor="mm")

    def _advice(self, p, x0, x1, y):
        res, swaps, entry = self.result(), self.swaps(), self.entry()
        read, buy = [], []
        if res:
            p.button((x1 - 190, y, x1, y + 44), "How it wins", ("c_wins", None), icon="why")
            p.lines(x0, y, res["plan"], "body", width=x1 - x0 - 220, most=2)
            y += 58
            read, buy = res.get("cards") or [], self.to_buy()
            x = x0
            for key, label, icon in (("swaps", f"Swaps ({len(swaps)})", "swap"), ("cards", "Every card", "list"), ("buy", f"Buy ({len(buy)})", "buy")):
                w = p.button_w(label, icon)
                p.button((x, y, x + w, y + 40), label, ("c_view", key), style="selected" if self.view == key else "ghost", icon=icon)
                x += w + 8
            found = f"{when(entry['when'])}" if entry["when"] else ""
            text, colour = ((f"Saved {found}".strip(), GREEN) if entry["fresh"] else ("Deck changed. Look again?", YELLOW))
            p.chip(x1 - p.f["label"].getlength(text) - 42, y + 8, text, colour, icon="saved" if entry["fresh"] else "warn")
            y += 52
        view = self.view if res else "swaps"
        if view == "cards":
            rows = [("read", c) for c in read] or [("head", "Press Look again to see what every card does")]
        elif view == "buy":
            rows = [("buy", b) for b in buy] or [("head", "Nothing here yet. Press Look again." if self.stats_on() or self.state.get("edhrec") else
                                                  "Turn on Player stats under More, then press Look again.")]
        else:
            rows = [("swap", swaps[i:i + PER_ROW]) for i in range(0, len(swaps), PER_ROW)]
            if res and res.get("down"):
                rows += [("head", f"Still to do: {t}") for t in self.to_do(swaps)]
            if res and not swaps:
                rows.append(("head", "No swaps left. Press Look again for new ideas."))
            if self.trying:
                rows.append(("head", "Trying out. How did they play?"))
                rows += [("try", t) for t in self.trying]
        self.scroll = max(0, min(self.scroll, len(rows) - 1))
        lines = _wrap(self.typing if self.typing is not None else self.state.get("plan_note", ""), p.f["body"], x1 - x0 - 210)[-4:]
        bottom = self.s.H - (34 + 24 * len(lines) if res else 0)  # the type bar grows with what you type
        room = bottom - y - 6
        height = dict(swap=SWAP_H, read=READ_H, buy=BUY_H, head=HEAD_H, **{"try": TRY_H})
        i, top = self.scroll, y
        while i < len(rows) and y < bottom - 40:  # the last row may be cut off, which shows there is more below
            kind, row = rows[i]
            if kind == "head":
                p.text((x0, y + 24), row, font="name", fill=YELLOW, anchor="lm", width=x1 - x0)
            elif kind == "swap":
                w = (x1 - x0 - 12 * (PER_ROW - 1)) / PER_ROW
                for k, s in enumerate(row):
                    self._swap(p, x0 + k * (w + 12), y, w, SWAP_H - 12, s)
            else:
                dict(read=self._read, buy=self._buy, **{"try": self._try})[kind](p, x0, x1, y, row)
            y += height[kind]
            i += 1
        if self.scroll or y > bottom:  # a thin bar at the edge shows where you are
            h = max(30, room * room / max(room, sum(height[k] for k, _ in rows)))
            at = top + (room - h) * self.scroll / max(1, len(rows) - 1)
            p.d.rounded_rectangle((x1 + 5, at, x1 + 11, at + h), radius=3, fill=BUTTON_HI)
        if res:
            self._type_bar(p, x0, x1, bottom, lines)

    def _type_bar(self, p, x0, x1, y, lines):
        """Tell Claude what the deck should be, in your own words. It is kept for this deck."""
        on, h = self.typing is not None, self.s.H
        p.zooms[:] = [(a, b, c, min(d, y), card) for a, b, c, d, card in p.zooms if b < y]  # nothing pops up from behind the bar
        p.d.rounded_rectangle((x0 - 4, y, self.s.W, h), radius=0, fill=BG)
        p.d.rounded_rectangle((x0, y + 6, x1 - 130, h - 6), radius=10, fill=INPUT_BG, outline=GREEN if on else BUTTON_HI, width=2)
        p.icon(x0 + 24, y + 28, "edit", 20, GREEN)
        if lines == [""]:
            p.text((x0 + 46, y + 17), "|" if on else "Not right? Tell Claude what you want", font="body", fill=TEXT if on else MUTED)
        for i, line in enumerate(lines if lines != [""] else []):
            p.text((x0 + 46, y + 17 + i * 24), line + ("|" if on and i == len(lines) - 1 else ""), font="body")
        p.hit((x0 - 4, y, self.s.W, h), ("c_type", None))
        p.button((x1 - 120, h - 50, x1, h - 6), "Send", ("c_say", None), style="primary" if on else "normal", icon="send")

    def mine(self, name):
        """(id, picture link) of your own version: the one in the deck, else one you own, else any."""
        if name not in self._mine:
            sid = next((r["scryfall_id"] for r in self.rows if r["card_name"] == name and r["scryfall_id"]), None) \
                or next((o["scryfall_id"] for o in self.udb.printings_owned(name) if o["available"] > 0), None)
            row = sid and self.udb.conn.execute("SELECT image_small FROM scry.cards WHERE id = ?", (sid,)).fetchone()
            self._mine[name] = (sid, row[0]) if row else self.s.printing(name)
        return self._mine[name]

    def edhrec(self, name):
        """'EDHREC: in 52% of decks, lift 4.8' from the page you pasted, or ''."""
        seen = edhrec_paste.label(self.state.get("edhrec") or {}, name)
        return f"EDHREC: {seen}" if seen else ""

    def recommander(self, name):
        """'Recommander 7.2/10', or '' for a card it didn't score (it never scores cards already in the deck)."""
        return f"Recommander {round(self.fits[name] * 10, 1):g}/10" if name in self.fits else ""

    def _score(self, name):
        s = ["Game Changer"] if self.facts.get(name, {}).get("changer") else []
        s += [t for t in (edhrec_paste.score_text(self.state.get("edhrec") or {}, name), self.recommander(name)) if t]
        return f"  ({', '.join(s)})" if s else ""

    def _card(self, p, name, x, y, w=48, h=67):
        sid, url = self.mine(name)
        p.paste(self.s.images.small(sid, url), x, y, w, h, radius=4, card=sid)
        p.hit((x, y, x + w, y + h), ("view", name))

    def scores(self, name):
        """The numbers other players' data gives a card, in words."""
        return ", ".join((["Game Changer"] if self.facts.get(name, {}).get("changer") else [])
                         + [t for t in (self.recommander(name), self.edhrec(name)) if t])

    def _swap(self, p, x, y, w, h, s):
        """[card going out] -> [card coming in], one short reason, and Yes / No / Why."""
        on = s["add"] in self.accepted
        swap_tile(p, self._card, x, y, w, h, s["cut"], s["add"], s.get("short") or advisor_short(s["why"]), on,
                  [("Yes", ("c_yes", s["add"]), "primary" if on else "normal", "yes"), ("No", ("c_no", (s["cut"], s["add"])), "normal", "no"),
                   ("Why?", ("c_why", s["add"]), "ghost", None)])

    def _read(self, p, x0, x1, y, c):
        """One card already in the deck: what the AI thinks it does there."""
        p.d.rounded_rectangle((x0, y, x1, y + READ_H - 8), radius=12, fill=CARD_BG, outline=EDGE)
        self._card(p, c["name"], x0 + 8, y + 7, 68, 95)
        tx = x0 + 92
        label, colour = RATING[c["rating"]]
        p.text((tx, y + 10), c["name"], font="name", width=x1 - tx - 300)
        p.chip(tx + min(x1 - tx - 300, p.f["name"].getlength(c["name"])) + 12, y + 9, label, colour)
        p.lines(tx, y + 40, c["does"], "body", width=x1 - tx - 150, most=2)
        p.button((x1 - 118, y + 34, x1 - 12, y + 74), "Wrong?", ("c_wrong", c["name"]), icon="edit", font="label")

    def _buy(self, p, x0, x1, y, b):
        p.d.rounded_rectangle((x0, y, x1, y + BUY_H - 8), radius=12, fill=CARD_BG, outline=EDGE)
        self._card(p, b["add"], x0 + 8, y + 7, 76, 106)
        tx = x0 + 100
        p.text((tx, y + 12), b["add"], font="name", width=x1 - tx - 150)
        p.text((x1 - 16, y + 10), self.s.money(b["price"]) if b.get("price") else "no price", font="big", fill=GOLD, anchor="ra")
        yy = p.lines(tx, y + 42, b["why"], "body", width=x1 - tx - 40, most=2)
        extra = [f"Instead of {b['cut']}"] if b.get("cut") else []
        extra += [t for t in (self.recommander(b["add"]), self.edhrec(b["add"])) if t]
        p.text((tx, yy + 2), "   ".join(extra), font="small", fill=MUTED, width=x1 - 14 - tx)

    def _try(self, p, x0, x1, y, t):
        p.d.rounded_rectangle((x0, y, x1, y + TRY_H - 8), radius=12, fill=CARD_BG)
        self._card(p, t["into"], x0 + 10, y + 5, 41, 57)
        p.text((x0 + 66, y + 22), t["into"], font="name", anchor="lm", width=x1 - x0 - 420)
        p.text((x0 + 66, y + 46), f"replaced {t['out']}", font="small", fill=MUTED, anchor="lm", width=x1 - x0 - 420)
        p.button((x1 - 316, y + 12, x1 - 176, y + 56), "Good", ("c_good", t["into"]), icon="heart")
        p.button((x1 - 166, y + 12, x1 - 12, y + 56), "Didn't work", ("c_bad", t["into"]), icon="no")

    # ---- input ----------------------------------------------------------------------------------
    def wheel(self, delta):
        self.scroll = max(0, self.scroll + (-1 if delta > 0 else 1))

    def key(self, key):
        """Typing in the bar under the swaps."""
        if key == 13:
            self.say()
        elif key == 27:
            self.typing = None
        elif key == 8:
            self.typing = self.typing[:-1]
        elif 32 <= key < 127 and len(self.typing) < 500:
            self.typing += chr(key)

    def say(self):
        """Keep what you typed for this deck and look for swaps again with it."""
        said = (self.typing if self.typing is not None else self.state.get("plan_note", "")).strip()
        if not said:
            if self.state.get("plan_note"):
                self.app.toast("Removed. Claude will work out the plan by itself", GREEN)
                self.save(plan_note="")
                self.typing = None
            else:
                self.typing = ""
            return
        self.save(plan_note=said)
        self.typing = None
        if self.started:
            return self.app.toast("Saved. Claude is busy with another deck. Press Look again after that", YELLOW)
        self.click("c_start", None)

    def click(self, kind, v):
        if kind == "c_type":
            if self.typing is None:
                self.typing = self.state.get("plan_note", "")
        elif kind == "c_say":
            self.say()
        elif kind == "c_start":
            self.signed_out = False
            if self.confirmed():
                self.run()
            else:
                self.save(checking=True)
        elif kind == "c_confirm":
            self.save(checking=False, confirmed=advisor.list_stamp(self.rows))
            self.run()
        elif kind == "c_fix":
            self.save(checking=False)
            self.app.switch_tab("decks")
            self.app.decks_screen.open_deck(self.deck_id)
            self.app.toast("Click a card to change or remove it, then press Get swaps", GREEN)
        elif kind == "c_signin":
            try:
                advisor.sign_in()
            except (advisor.AdviceError, OSError) as e:
                self.app.toast(str(e), RED)
        elif kind == "c_down":
            self.show = None
            self.save(down=v)
            self.load()
        elif kind == "c_more":
            self.s.open_dd = "coach"
        elif kind == "c_menu":
            if v == "undo":
                return self.s.confirm_undo()
            self.click(v, None)
        elif kind == "c_why":
            self.app.open_dialog(SwapDialog(self, v))
        elif kind == "c_wins":
            self.how_it_wins()
        elif kind == "c_keep":
            self.keep_card()
        elif kind == "c_view":
            self.view, self.scroll = v, 0
        elif kind == "c_stats":
            self.ask_stats()
        elif kind == "c_edhrec":
            self.edhrec_page()
        elif kind == "c_wrong":
            self.correct(v)
        elif kind == "c_yes":
            self.accepted ^= {v}
        elif kind == "c_no":
            self.reject(*v)
        elif kind == "c_apply":
            self.apply()
        elif kind == "c_good":
            self.judge(v, "good", "played well")
        elif kind == "c_bad":
            self.ask_why(f"What went wrong with {v}?", lambda why: self.judge(v, "not_for_deck", f"tried it, didn't work: {why}"))

    def how_it_wins(self):
        res = self.result()
        c = res.get("counts") or {}
        lines = [res["plan"], "## " + ("What makes it too strong" if res.get("down") else "What holds it back")]
        lines += [f"{pr.get('title', '')}: {pr.get('detail', '')}" for pr in res["problems"]]
        lines += ["## What is in it", ", ".join(f"{c.get(k, 0)} {label}" for k, label in COUNTS)]
        lines += ["Player stats from " + " and ".join(res["sources"])] if res.get("sources") else []
        lines += [f"The second check threw out {len(res['dropped'])} more ideas."] if res.get("dropped") else []
        self.app.open_dialog(Dialog("How this deck wins", lines, buttons=[("That's not right", "fix", "normal"), ("OK", None, "primary")],
                                    on_done=lambda v, _t: v and (self.click("c_type", None), self.s.bump())))

    def judge(self, card, verdict, said):
        self.udb.set_suggestion_feedback(self.deck_id, card, verdict)
        self.accepted.discard(card)
        self.save(notes=[n for n in self.state.get("notes", []) if n["card"] != card] + [dict(card=card, said=said)])
        self.trying = advisor.trying(self.udb, self.deck_id)
        if verdict == "not_for_deck":
            self.app.toast(f"{card} won't be suggested for this deck again", GREEN)

    def correct(self, card):
        """Your own words about a card in the deck; Claude has to follow them from now on."""
        def done(ok, text):
            if ok and text.strip():
                self.save(notes=[n for n in self.state.get("notes", []) if n["card"] != card]
                          + [dict(card=card, said=f"in the deck; what it really does here: {text.strip()}")])
                self.app.toast(f"Got it. Claude will use that about {card} next time you press Get new swaps", GREEN)
        self.app.open_dialog(Dialog(f"What does {card} do in this deck?", ["Say it in your own words."], kind="input",
                                    placeholder="It gets bigger every time I...",
                                    buttons=[("Cancel", None, "normal"), ("Save", True, "primary")], on_done=done))

    def edhrec_page(self):
        """You open EDHREC and copy the page yourself; the app only reads what you copied."""
        leaders = [r["card_name"] for r in self.rows if r["role"] != "main"]
        if not leaders:
            return self.app.toast("Choose this deck's commander on the Decks tab first", YELLOW)
        have = self.state.get("edhrec")

        def done(v, _t):
            if v == "open":
                webbrowser.open(edhrec_url(leaders))
                self.wait_for_copy(leaders)
            elif v == "remove":
                self.save(edhrec=None)
                self.app.toast("EDHREC numbers removed from this deck", GREEN)
        self.app.open_dialog(Dialog("Add an EDHREC page", [
            "Your commander's page opens in your browser. Press Ctrl+A, then Ctrl+C, and come back. That's all: the app "
            "notices the copy by itself. You only do this once per deck."],
            buttons=[("Cancel", None, "normal")] + ([("Remove the numbers", "remove", "normal")] if have else [])
            + [("Open the page", "open", "primary")], on_done=done))

    def wait_for_copy(self, leaders):
        """Looks at what you copy only while this pop-up is open; anything that isn't an EDHREC page is ignored."""
        self._copied, self._copied_at = clipboard_count(), None
        self._waiting = Dialog("Waiting for your copy...", ["On the EDHREC page, press Ctrl+A, then Ctrl+C."],
                               buttons=[("Cancel", None, "normal"), ("I've copied it", True, "normal")],
                               on_done=lambda ok, _t: ok and self.take_copy(leaders))
        self._leaders = leaders
        self.app.open_dialog(self._waiting)

    def watch_copy(self):
        if self._waiting is None:
            return
        if self._waiting.done or self.app.dialog is not self._waiting:
            self._waiting = None
            return
        count = clipboard_count()
        if count != self._copied:
            self._copied, self._copied_at = count, time.time()
        elif self._copied_at and time.time() - self._copied_at > 0.3:  # a browser copies in several steps
            self._copied_at = None
            self.take_copy(self._leaders)

    def take_copy(self, leaders):
        text = self.app.clipboard_text() or ""
        names = [r[0] for r in self.udb.conn.execute("SELECT name FROM scry.oracle_cards WHERE legal_commander != 'not_legal'")]
        got = edhrec_paste.read(text, names)
        if not (got["cards"] or got["average"]):
            self.wait_for_copy(leaders)
            self._waiting.message.insert(0, "Nothing was copied yet." if not text.strip() else
                                         "That copy had no EDHREC card numbers in it. Click an empty spot on the page first.")
            return
        for n in leaders:
            got["cards"].pop(n, None)
        if edhrec_paste.mentions(text, leaders):
            return self.keep_copy(got)
        self.app.open_dialog(Dialog("Is this the right page?", [f"It doesn't mention {' and '.join(leaders)}."],
                                    buttons=[("Cancel", None, "normal"), ("Use it anyway", True, "primary")],
                                    on_done=lambda ok, _t: ok and self.keep_copy(got)))

    def keep_copy(self, got):
        old = self.state.get("edhrec") or {}  # a copied average deck and the commander's page are kept side by side
        page = dict(cards=got["cards"] or old.get("cards", {}), score=got["score"] if got["cards"] else old.get("score"),
                    average=got["average"] or old.get("average", []), when=time.strftime("%d %b").lstrip("0"))
        self.save(edhrec=page)
        if got["cards"]:
            best = sorted((n for n, (_, s) in got["cards"].items() if s is not None), key=lambda n: -got["cards"][n][1])
            lines = [f"Read {len(got['cards'])} cards. They work best with your commander:"]
            lines += [f"{n}: {edhrec_paste.label(got, n)}" for n in best[:4]]
            if len(got["cards"]) < 100:
                lines.append("That's fewer than usual. Scroll to the bottom of the page and copy again to get them all.")
        else:
            lines = [f"Read an average deck with {len(got['average'])} different cards."]
        self.app.open_dialog(Dialog("Got it", lines, buttons=[("Done", None, "normal"), ("Get new swaps", True, "primary")],
                                    on_done=lambda ok, _t: ok and self.click("c_start", None)))

    def ask_why(self, title, then):
        self.app.open_dialog(Dialog(title, ["A few words help the next swaps fit you better. You can leave it empty."],
                                    kind="input", placeholder="Why?",
                                    buttons=[("Cancel", None, "normal"), ("Save", True, "primary")],
                                    on_done=lambda ok, text: ok and then(text.strip() or "no reason given")))

    def reject(self, cut, add):
        def done(v, _t):
            if v == "keep":
                self.udb.protect_card(self.deck_id, cut)
                self.accepted.discard(add)
                self.app.toast(f"{cut} stays. It won't be suggested as a cut again", GREEN)
                self.s.bump()
            elif v == "other":
                self.ask_why(f"Why not {add}?", lambda why: self.judge(add, "not_for_deck", f"rejected: {why}"))
            elif v:
                self.judge(add, "not_for_deck", f"rejected: {v}")
        self.app.open_dialog(Dialog("Why not?", [f"{cut} out, {add} in"], kind="choice",
                                    options=[("keep", f"I want to keep {cut}", "normal"),
                                             ("doesn't fit how I play this deck", f"{add} doesn't fit this deck", "normal"),
                                             ("I don't like playing it", f"I don't like playing {add}", "normal"),
                                             ("other", "Something else...", "normal")],
                                    buttons=[("Cancel", None, "normal")], on_done=done))

    def keep_card(self):
        keep = sorted(self.udb.protected_cards(self.deck_id))

        def flip(name):
            on = name not in keep
            self.udb.protect_card(self.deck_id, name, on)
            self.app.toast(f"{name} will never be cut" if on else f"{name} can be cut again", GREEN)
            self.s.bump()

        def done(ok, text):
            t = text.strip().lower()
            if not ok or not t:
                return
            found = [r["card_name"] for r in self.rows if r["role"] == "main" and t in r["card_name"].lower()]
            found = [n for n in found if n.lower() == t] or list(dict.fromkeys(found))
            if len(found) == 1:
                flip(found[0])
            elif found:
                self.app.open_dialog(Dialog("Which card?", kind="choice", options=[(n, n, "normal") for n in found[:8]],
                                            buttons=[("Cancel", None, "normal")], on_done=lambda n, _t: n and flip(n)))
            else:
                self.app.toast("That card isn't in this deck", YELLOW)
        self.app.open_dialog(Dialog("Cards I won't cut", ["Now: " + (", ".join(keep) or "none"),
                                                          "Type a card in this deck to protect it. Type it again to let it go."],
                                    kind="input", placeholder="Card name",
                                    buttons=[("Close", None, "normal"), ("Save", True, "primary")], on_done=done))

    def apply(self):
        chosen = [s for s in self.swaps() if s["add"] in self.accepted]
        if not chosen:
            return

        def done(ok, _t):
            if not ok:
                return
            try:  # the collection may have changed since Claude answered
                _, bad, _ = advisor.check(advisor.brief(self.udb, self.s.store, self.deck_id), dict(swaps=chosen))
                if bad:
                    return self.app.toast(f"Nothing changed: {bad[0][1]}", RED)
                analyser.apply_swaps(self.udb, self.s.store, self.deck_id, [dict(out=s["cut"], into=s["add"]) for s in chosen])
            except (UserDBError, ValueError) as e:
                return self.app.toast(f"Nothing changed: {e}", RED)
            rows = [r for r in self.s.store.deck_cards(self.deck_id) if r["role"] in ("commander", "partner", "main")]
            advisor.list_changed(self.udb, self.deck_id, rows, advisor.list_stamp(self.rows))
            self.s.after_change()
            if not self.swaps():
                self.open_saved()
            self.app.toast("Done. Play a few games, then tell me how they did", GREEN)
        self.app.open_dialog(Dialog(f"Make {len(chosen)} swap{'s' if len(chosen) != 1 else ''}?",
                                    [f"{s['cut']}  ->  {s['add']}" for s in chosen] + ["You can undo this."],
                                    buttons=[("Cancel", None, "normal"), ("Make the swaps", True, "primary")], on_done=done))


class SwapDialog(Dialog):
    """Why? on a swap: both cards big, and the whole reason beside them."""

    def __init__(self, panel, add):
        super().__init__("Why this swap?")
        self.panel, self.swap = panel, next(s for s in panel.swaps() if s["add"] == add)

    def draw(self, canvas_bgr):
        p, W, H = over(canvas_bgr)
        s, c = self.swap, self.panel
        ph = min(400, H - 200)
        pw = ph * 63 / 88
        bw, bh = min(W - 60, 1240), ph + 116
        x0, y0 = (W - bw) / 2, (H - bh) / 2
        p.d.rounded_rectangle((x0, y0, x0 + bw, y0 + bh), radius=16, fill=CARD_BG, outline=BUTTON_HI)
        for name, x, colour, word in ((s["cut"], x0 + 24, RED, "Out"), (s["add"], x0 + 72 + pw, GREEN, "In")):
            p.text((x + pw / 2, y0 + 26), word, font="title", fill=colour, anchor="mm")
            p.d.rounded_rectangle((x - 4, y0 + 44, x + pw + 4, y0 + 52 + ph), radius=16, fill=colour)
            sid, url = c.mine(name)
            card = c.s.store.card(sid) or {}
            p.paste(c.s.images.large(sid, card.get("image_normal"), url), x, y0 + 48, pw, ph, radius=13)
            nums = c.scores(name)
            if nums:
                p.text((x + pw / 2, y0 + ph + 72), nums, font="small", fill=MUTED, anchor="mm", width=pw + 36)
        p.icon(x0 + 48 + pw, y0 + 48 + ph / 2, "right", 30, TEXT)
        tx, right, y = x0 + 2 * pw + 108, x0 + bw - 24, y0 + 24
        for head, text, colour in (("Why" if c.going_down() else "You gain", s["why"], GREEN), ("You lose", s.get("loss"), RED),
                                   ("Works with", ", ".join(s.get("with") or []), YELLOW)):
            if text and y < y0 + bh - 130:
                p.text((tx, y), head, font="name", fill=colour)
                y = p.lines(tx, y + 28, text, "body", width=right - tx, most=int(max(2, (y0 + bh - 100 - y) // 26))) + 12
        w = (right - tx - 16) / 3
        for i, (label, value, style, icon) in enumerate((("Yes", "yes", "primary", "yes"), ("No", "no", "normal", "no"), ("Close", None, "normal", None))):
            p.button((tx + i * (w + 8), y0 + bh - 66, tx + i * (w + 8) + w, y0 + bh - 18), label, ("btn", value), style=style, icon=icon)
        self.hits = p.hits
        return p.to_bgr()

    def finish(self, value):
        self.done = True
        if value == "yes":
            self.panel.accepted.add(self.swap["add"])
        elif value == "no":
            self.panel.reject(self.swap["cut"], self.swap["add"])
        self.panel.s.bump()
