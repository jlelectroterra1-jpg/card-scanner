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
from decks_view import _wrap
from providers import edhrec_url
from ui import BUTTON, CARD_BG, EDGE, GREEN, MUTED, RED, TEXT, YELLOW, Dialog
from userdb import UserDB, UserDBError

SWAP_H, READ_H, BUY_H, TRY_H, HEAD_H = 132, 82, 100, 44, 30
RATING = {"core": ("KEY CARD", GREEN), "good": ("GOOD", TEXT), "ok": ("OKAY", MUTED), "weak": ("WEAK", RED)}
COUNTS = [("Lands", "lands"), ("Ramp", "ramp"), ("Card Draw", "card draw"), ("Removal", "removal"), ("Board Wipe", "board wipes")]



def clipboard_count():
    """Goes up every time anything is copied. It says nothing about what was copied."""
    return ctypes.windll.user32.GetClipboardSequenceNumber() if os.name == "nt" else 0


class CoachPanel:
    def __init__(self, screen):
        self.s = screen
        self.state, self.rows, self.trying, self.facts = {}, [], [], {}
        self.accepted = set()
        self.started = None   # when Claude was asked, while waiting
        self.asking = None    # the deck it was asked about
        self.signed_out = False
        self.scroll = 0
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
        self.accepted, self.scroll, self.signed_out = set(), 0, False
        self.fits = {}   # card you don't play here -> Recommander's score, 0 to 1
        self._mine = {}  # card name -> your version of it (for the pictures)
        self.state, self.rows, self.trying, self.facts, self.pairs = {}, [], [], {}, []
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
        return self.state.get("down") or self.s.profile()["goal"]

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
        if self.state.get("results"):
            return self.state["results"].get(("down" if self.going_down() else "") + str(self.target()))
        return self.state.get("result") if self.target() == self.bracket()[0] else None  # from before you could choose

    def swaps(self):
        names = {r["card_name"] for r in self.rows}
        verdicts, keep = self.udb.suggestion_feedback(self.deck_id), self.udb.protected_cards(self.deck_id)
        return [s for s in (self.result() or {}).get("swaps", [])
                if s["cut"] in names and s["add"] not in names and s["cut"] not in keep
                and verdicts.get(s["add"]) != "not_for_deck"]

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
        stats_on, rows = self.stats_on(), self.rows
        deck_id, path, goal, state = self.deck_id, self.udb.path, self.goal(), self.state
        notes = [f"- {n['card']}: {n['said']}" for n in state.get("notes", [])]
        self.started, self.asking, self.signed_out = time.time(), deck_id, False
        self.step = "Getting player stats" if stats_on else "Reading your deck"

        def step(text):
            self.step = text
            self.s.bump()

        def work():
            db = None
            try:
                db = UserDB(path)
                facts = advisor.brief(db, DeckStore(db), deck_id, advisor.player_stats(rows) if stats_on else None,
                                      state.get("edhrec"))
                result = advisor.ask(facts, goal, state.get("plan_note", ""), "\n".join(notes), step=step)
                results = dict(advisor.load_state(db, deck_id).get("results") or {})
                advisor.save_state(db, deck_id, results=dict(results, **{("down" if result["down"] else "") + str(result["target"]): result}))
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
            n = len(self.swaps())
            self.app.toast(f"{n} swaps ready" if n else "Done - nothing to change for the bracket you have chosen now", GREEN)
        self.s.bump()

    # ---- left: the three things you choose --------------------------------------------------
    def left(self, p, x0, x1, y):
        now, swaps, want = self.bracket()[0], self.swaps(), self.target()
        after = self.bracket(swaps)[0]
        p.text((x0, y), "WHAT SHOULD THE SWAPS DO?", font="label", fill=MUTED)
        y += 18
        for goal, n in advisor.TARGET.items():  # the brackets from where the deck is now, upwards
            if n >= min(now, 4):
                n = max(n, now)
                p.button((x0, y, x1, y + 30), f"Push it up to bracket {n}" if n > now else f"Stronger, but stay bracket {brackets.SHORT[now]}",
                         ("goal", goal), style="selected" if n == want else "ghost", font="label")
                y += 34
        for n in range(min(now, 5) - 1, 1, -1):
            p.button((x0, y, x1, y + 30), f"Weaker: bring it down to bracket {brackets.SHORT[n]}", ("c_down", n),
                     style="selected" if n == want else "ghost", font="label")
            y += 34
        text = f"Now bracket {brackets.SHORT[now]}."
        if swaps:
            text += f" With all {len(swaps)} swaps: {'still ' if after == now else ''}{brackets.SHORT[after]}."
        p.text((x0, y + 2), text, font="small", fill=GREEN if (after <= want if want < now else after >= want) else YELLOW, width=x1 - x0)
        y += 28
        n = len(self.udb.protected_cards(self.deck_id))
        p.button((x0, y, x1, y + 34), f"Cards I won't cut ({n})", ("c_keep", None))
        p.button((x0, y + 42, x1, y + 76), f"Other players' stats: {'ON' if self.stats_on() else 'OFF'}", ("c_stats", None))
        page = self.state.get("edhrec")
        p.button((x0, y + 84, x1, y + 118), f"EDHREC page: added {page['when']}" if page else "Add an EDHREC page", ("c_edhrec", None))
        p.text((x0, y + 128), "Swaps only use cards you own that no other deck is using.", font="small", fill=MUTED, width=x1 - x0)
        by = self.s.H - 120
        chosen = len(self.accepted)
        if self.started:
            p.d.rounded_rectangle((x0, by, x1, by + 48), radius=10, fill=BUTTON)
            p.text(((x0 + x1) / 2, by + 24), f"Working... {self.elapsed() // 60}:{self.elapsed() % 60:02d}", font="button", anchor="mm")
        elif chosen:
            p.button((x0, by, x1, by + 48), f"Put {chosen} swap{'s' if chosen != 1 else ''} in my deck", ("c_apply", None),
                     style="primary", font="name")
        else:
            p.button((x0, by, x1, by + 48), "Get new swaps" if self.result() else "Get swaps", ("c_start", None),
                     style="disabled" if self.state.get("checking") else "primary", font="name")
        undo = self.udb.last_applied(self.deck_id) is not None
        p.button((x0, by + 58, x1, by + 88), "Undo last change", "undo" if undo else None,
                 style="normal" if undo else "disabled", font="label")

    # ---- right --------------------------------------------------------------------------------
    def right(self, p, x0, x1, y):
        if self.deck_id is None:
            return
        cx, cy = (x0 + x1) / 2, self.s.H / 2
        if self.signed_out:
            p.text((cx, cy - 70), "Sign in to Claude once", font="title", anchor="mm")
            p.text((cx, cy - 36), "It uses the Claude plan you already pay for. A window opens and your browser does the rest.",
                   font="body", fill=MUTED, anchor="mm")
            p.button((cx - 210, cy, cx - 5, cy + 44), "Sign in", ("c_signin", None), style="primary", font="name")
            p.button((cx + 5, cy, cx + 210, cy + 44), "I've signed in", ("c_start", None), font="name")
        elif self.started and self.asking == self.deck_id:
            p.text((cx, cy - 20), self.step + "...", font="name", anchor="mm")
            p.text((cx, cy + 12), "It reads every card, then double-checks each swap. This takes several minutes. You can keep using the app.", font="body", fill=MUTED,
                   anchor="mm")
        elif self.state.get("checking"):
            self._check_list(p, x0, x1, y)
        elif self.result() or self.trying:
            self._advice(p, x0, x1, y)
        else:
            if self.going_down():
                return self._way_down(p, x0, x1, y)
            p.text((cx, cy - 84), "Better swaps in three steps", font="title", anchor="mm")
            for i, line in enumerate(("1.  Check the card list is right", "2.  Claude works out what every card does in your deck, "
                                      "then double-checks its swaps", "3.  Say yes or no to each swap")):
                p.text((cx - 220, cy - 40 + i * 30), line, font="name")
            p.text((cx, cy + 74), "Nothing in your deck changes until you say so.", font="body", fill=MUTED, anchor="mm")

    def _way_down(self, p, x0, x1, y):
        """What to take out for a lower bracket. Worked out from the rules, so it needs no waiting."""
        p.text((x0, y + 2), f"To make it a bracket {brackets.SHORT[self.target()]}", font="title")
        y += 46
        for step in self.to_do():
            for i, line in enumerate(_wrap(p, step, "name", x1 - x0 - 24)):
                p.text((x0 + (0 if i == 0 else 16), y), ("- " if i == 0 else "") + line, font="name")
                y += 26
            y += 8
        p.text((x0, y + 8), "Press Get swaps and Claude picks what to put in instead, from cards you own.", font="body", fill=MUTED)
        p.text((x0, y + 30), "Nothing in your deck changes until you say so.", font="body", fill=MUTED)

    def _check_list(self, p, x0, x1, y):
        cards = {}
        for r in self.rows:  # one line per card, whichever printings it is made of
            cards[r["card_name"]] = cards.get(r["card_name"], 0) + r["quantity"]
        n, leaders = sum(cards.values()), {r["card_name"] for r in self.rows if r["role"] != "main"}
        p.text((x0, y + 2), "Is this your deck?", font="title")
        p.text((x0, y + 34), f"{n} cards" + ("" if n == 100 else " - a Commander deck has 100") + ". Click a card to see it.",
               font="body", fill=MUTED if n == 100 else YELLOW)
        p.button((x1 - 330, y + 4, x1 - 180, y + 42), "Fix the list", ("c_fix", None))
        p.button((x1 - 170, y + 4, x1, y + 42), "Yes, it's right", ("c_confirm", None), style="primary")
        top, step = y + 66, 19
        per = max(1, (self.s.H - top - 10) // step)
        cols = max(4, -(-len(cards) // per))
        w = (x1 - x0) / cols
        for i, (name, qty) in enumerate(cards.items()):
            x, yy = x0 + (i // per) * w, top + (i % per) * step
            p.text((x, yy), f"{qty}  {name}", font="small", width=w - 10, fill=YELLOW if name in leaders else TEXT)
            p.hit((x, yy, x + w - 6, yy + step - 1), ("view", name))

    def _advice(self, p, x0, x1, y):
        res, swaps = self.result(), self.swaps()
        if res:
            p.text((x0, y), "HOW THIS DECK WINS", font="label", fill=MUTED)
            p.button((x1 - 130, y - 4, x1, y + 22), "That's not right", ("c_plan", None), font="label")
            y += 20
            for line in _wrap(p, res["plan"], "body", x1 - x0 - 150)[:4]:
                p.text((x0, y), line, font="body")
                y += 20
            c = res.get("counts") or {}
            p.text((x0, y + 2), "   ".join(f"{c.get(k, 0)} {label}" for k, label in COUNTS), font="small", fill=MUTED)
            if res.get("sources"):
                p.text((x1, y + 2), "Player data: " + ", ".join(res["sources"]), font="small", fill=MUTED, anchor="ra")
            y += 26
            p.text((x0, y), "WHAT MAKES IT TOO STRONG" if res.get("down") else "WHAT'S HOLDING IT BACK", font="label", fill=MUTED)
            y += 18
            for pr in res["problems"]:
                n = len(pr["cards"])
                text = f"{pr.get('title', '')}" + (f" ({n} card{'s' if n != 1 else ''})" if n else "")
                p.text((x0, y), text, font="rowb", fill=YELLOW, width=330)
                p.text((x0 + 340, y), pr.get("detail", ""), font="row", width=x1 - x0 - 340)
                y += 21
            y += 8
            read, buy = res.get("cards") or [], self.to_buy()
            x = x0
            for key, label in (("swaps", f"Swaps ({len(swaps)})"), ("cards", f"What each card does ({len(read)})")):
                w = p.f["button"].getlength(label) + 28
                p.button((x, y, x + w, y + 30), label, ("c_view", key), style="selected" if self.view == key else "normal")
                x += w + 8
            label = f"Worth buying ({len(buy)})"  # off to the side: everything else is about cards you own
            w = p.f["button"].getlength(label) + 28
            p.button((x1 - w, y, x1, y + 30), label, ("c_view", "buy"), style="selected" if self.view == "buy" else "ghost")
            y += 38
        view = self.view if res else "swaps"
        if view == "cards":
            rows = [("read", c) for c in read] or [("head", "Press Get new swaps and Claude will explain every card in your deck")]
        elif view == "buy":
            rows = [("buy", b) for b in buy] or [("head", "Nothing here yet" + (
                " - press Get new swaps" if self.stats_on() or self.state.get("edhrec") else
                " - turn on Other players' stats or add an EDHREC page, then press Get new swaps"))]
        else:
            rows = [("swap", s) for s in swaps]
            if res and res.get("down"):
                rows += [("head", f"Still to do: {t}") for t in self.to_do(swaps)]
            if res and not swaps:
                rows.append(("head", "No swaps left here - press Get new swaps when you want more ideas"))
            if self.trying:
                rows.append(("head", "TRYING OUT - play a few games, then tell me how they did"))
                rows += [("try", t) for t in self.trying]
            if res and res.get("dropped"):
                rows.append(("head", f"{len(res['dropped'])} more ideas were thrown out by the double-check"))
        self.scroll = max(0, min(self.scroll, len(rows) - 1))
        height = dict(swap=SWAP_H, read=READ_H, buy=BUY_H, head=HEAD_H, **{"try": TRY_H})
        i = self.scroll
        while i < len(rows) and y + height[rows[i][0]] <= self.s.H - 4:
            kind, row = rows[i]
            if kind == "head":
                p.text((x0, y + 15), row, font="label", fill=MUTED, anchor="lm")
            else:
                dict(swap=self._swap, read=self._read, buy=self._buy, **{"try": self._try})[kind](p, x0, x1, y, row)
            y += height[kind]
            i += 1
        if i < len(rows) or self.scroll:
            p.text((x1, self.s.H - 4), "scroll for more", font="small", fill=MUTED, anchor="rs")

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

    def _swap(self, p, x0, x1, y, s):
        on = s["add"] in self.accepted
        p.d.rounded_rectangle((x0, y, x1, y + SWAP_H - 7), radius=10, fill=CARD_BG, outline=GREEN if on else EDGE)
        self._card(p, s["cut"], x0 + 7, y + 7, 79, 111)
        self._card(p, s["add"], x0 + 93, y + 7, 79, 111)
        tx, right = x0 + 186, x1 - 130
        half = (right - tx) / 2
        out, into = "Take out  " + s["cut"] + self._score(s["cut"]), "Put in  " + s["add"] + self._score(s["add"])
        w = min(half, p.f["rowb"].getlength(out))
        p.text((tx, y + 9), out, font="rowb", fill=RED, width=half)
        p.text((tx + w + 18, y + 9), into, font="rowb", fill=GREEN, width=right - tx - w - 18)
        yy = y + 31
        for label, text, lines in (("Why this" if self.going_down() else "You gain", s["why"], 3), ("You lose", s.get("loss"), 1),
                                   ("Works with", ", ".join(s.get("with") or []), 1)):
            if text:
                p.text((tx, yy), label, font="small", fill=MUTED)
                got = _wrap(p, text, "small", right - tx - 74)
                for i, line in enumerate(got[:lines]):
                    more = " ..." if i == lines - 1 and len(got) > lines else ""
                    p.text((tx + 74, yy), line + more, font="small", width=right - tx - 74)
                    yy += 16
                yy += 3
        p.button((x1 - 114, y + 18, x1 - 12, y + 56), "Yes" if not on else "Chosen", ("c_yes", s["add"]),
                 style="primary" if on else "normal")
        p.button((x1 - 114, y + 66, x1 - 12, y + 104), "No", ("c_no", (s["cut"], s["add"])))

    def _read(self, p, x0, x1, y, c):
        """One card already in the deck: what the AI thinks it does there."""
        p.d.rounded_rectangle((x0, y, x1, y + READ_H - 7), radius=10, fill=CARD_BG, outline=EDGE)
        self._card(p, c["name"], x0 + 7, y + 4)
        tx, right = x0 + 68, x1 - 150
        label, colour = RATING[c["rating"]]
        p.text((tx, y + 7), c["name"], font="rowb", width=right - tx - 420)
        p.text((right - 90, y + 9), self.edhrec(c["name"]), font="small", fill=MUTED, anchor="ra")
        p.text((right, y + 9), label, font="label", fill=colour, anchor="ra")
        lines = _wrap(p, c["does"], "small", right - tx)
        for i, line in enumerate(lines[:2]):
            p.text((tx, y + 27 + i * 16), line, font="small", width=right - tx)
        if c.get("with"):
            p.text((tx, y + 28 + min(2, len(lines)) * 16), "Works with " + ", ".join(c["with"]), font="small", fill=MUTED,
                   width=right - tx)
        p.button((x1 - 134, y + 20, x1 - 12, y + 54), "That's wrong", ("c_wrong", c["name"]), font="label")

    def _buy(self, p, x0, x1, y, b):
        p.d.rounded_rectangle((x0, y, x1, y + BUY_H - 7), radius=10, fill=CARD_BG, outline=EDGE)
        self._card(p, b["add"], x0 + 7, y + 6, 58, 81)
        tx, right = x0 + 80, x1 - 130
        p.text((tx, y + 9), b["add"], font="rowb", width=right - tx)
        p.text((x1 - 14, y + 9), self.s.money(b["price"]) if b.get("price") else "no price", font="price", anchor="ra")
        for i, line in enumerate(_wrap(p, b["why"], "small", right - tx)[:2]):
            p.text((tx, y + 31 + i * 16), line, font="small", width=right - tx)
        extra = [f"Instead of {b['cut']}"] if b.get("cut") else []
        extra += ["Works with " + ", ".join(b["with"])] if b.get("with") else []
        extra += [t for t in (self.recommander(b["add"]), self.edhrec(b["add"])) if t]
        p.text((tx, y + 67), "   ".join(extra), font="small", fill=MUTED, width=x1 - 14 - tx)

    def _try(self, p, x0, x1, y, t):
        p.d.rounded_rectangle((x0, y, x1, y + TRY_H - 6), radius=8, fill=CARD_BG)
        p.text((x0 + 14, y + 19), t["into"], font="rowb", anchor="lm", width=300)
        p.hit((x0, y, x0 + 320, y + TRY_H - 6), ("view", t["into"]))
        p.text((x0 + 330, y + 19), f"replaced {t['out']}", font="small", fill=MUTED, anchor="lm", width=x1 - x0 - 580)
        p.button((x1 - 236, y + 5, x1 - 124, y + 33), "Works well", ("c_good", t["into"]), font="label")
        p.button((x1 - 116, y + 5, x1 - 8, y + 33), "Didn't work", ("c_bad", t["into"]), font="label")

    # ---- input ----------------------------------------------------------------------------------
    def wheel(self, delta):
        self.scroll = max(0, self.scroll + (-1 if delta > 0 else 1))

    def click(self, kind, v):
        if kind == "c_start":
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
            self.save(down=v)
            self.load()
        elif kind == "c_plan":
            self.fix_plan()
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

    def fix_plan(self):
        def done(ok, text):
            if ok and text.strip():
                self.save(plan_note=text.strip())
                self.click("c_start", None)
        self.app.open_dialog(Dialog("How does this deck win?", ["Say it in your own words. Claude will use your version and "
                                                                "look for swaps again."], kind="input",
                                    text=self.state.get("plan_note", ""), placeholder="My deck wins by...",
                                    buttons=[("Cancel", None, "normal"), ("Use this", True, "primary")], on_done=done))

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
            was = self.confirmed()
            self.s.after_change()
            if was:  # you confirmed the old list and every change since is one you just made
                self.save(confirmed=advisor.list_stamp(self.rows))
            self.app.toast("Done. Play a few games, then tell me how they did", GREEN)
        self.app.open_dialog(Dialog(f"Make {len(chosen)} swap{'s' if len(chosen) != 1 else ''}?",
                                    [f"{s['cut']}  ->  {s['add']}" for s in chosen] + ["You can undo this."],
                                    buttons=[("Cancel", None, "normal"), ("Make the swaps", True, "primary")], on_done=done))
