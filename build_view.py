"""'Build a deck from my Collection' - the Build side of the Analyse tab.

Left: commander (search or pick one you own), style (Casual / Balanced / High Power),
strategy (detected - Edit to choose your own), what may be used (free cards you own by
default; optionally cards used in other decks, or all cards), Build / Regenerate / Save.
Right: the built deck grouped by card type with lock toggles, curve, roles, mana, issues and
- when the collection can't make a sensible deck - the honest options. Click a card name for
'Why this card is here'. Nothing changes in your collection or decks until Save Deck."""
import threading

import deckbuilder
from decks import DeckStore
from decks_view import COLS, THUMB_H, THUMB_W
from ui import BUTTON, CARD_BG, EDGE, GOLD, GREEN, MUTED, RED, TEXT, YELLOW, Dialog
from userdb import UserDB

STYLES = [("casual", "Casual"), ("balanced", "Balanced"), ("high", "High Power")]
STATUS = {"available": ("You have it", GREEN), "in_use": ("In another deck", YELLOW), "not_owned": ("Not owned", RED),
          "basic": ("Basic land", MUTED)}
THEMES = ["Tokens", "Aristocrats", "Counters", "Proliferate", "Spellslinger", "Artifacts", "Enchantments", "Landfall",
          "Graveyard", "Reanimator", "Lifegain", "Voltron", "Equipment", "Auras", "Combat", "Blink", "Planeswalkers",
          "Creatures", "Tribal", "Control", "Big Mana"]


class BuildPanel:
    def __init__(self, screen):
        self.s = screen
        self.commander = None
        self.style = "balanced"
        self.tags = None          # None = the detected strategy
        self.scope = "free"
        self.locked = set()
        self.bias = None
        self.seed = 0
        self.fill_weaker = False
        self.pad_lands = False
        self.plan = None
        self.result = None
        self.running = None
        self._done = None
        self.scroll = 0
        self.visible = []

    @property
    def app(self):
        return self.s.app

    def settings(self):
        return dict(style=self.style, tags=self.tags, scope=self.scope, locked=sorted(self.locked), bias=self.bias,
                    seed=self.seed, fill_weaker=self.fill_weaker, pad_lands=self.pad_lands)

    # ---- background build ------------------------------------------------------------------
    def run(self):
        if self.running or not self.commander:
            return
        path, cmd, settings = self.app.userdb.path, self.commander, self.settings()
        self.running = dict(progress=0.0, text="Starting...")

        def progress(p, text):
            self.running = dict(progress=p, text=text)
            self.s.bump()

        def work():
            db = None
            try:
                db = UserDB(path)
                self._done = (deckbuilder.build(db, DeckStore(db), cmd, settings, progress), None)
            except Exception as e:  # noqa: BLE001
                self._done = (None, str(e))
            finally:
                if db is not None:
                    db.close()
                self.s.bump()
        threading.Thread(target=work, daemon=True).start()

    def poll(self):
        done, self._done = self._done, None
        if done is None:
            return
        self.running = None
        res, err = done
        if err:
            self.app.toast(f"Couldn't build: {err}", RED)
        else:
            self.result, self.scroll = res, 0
            self.plan = res["plan"]
            self.app.toast(f"Built {res['total']} cards for {res['commander']}" if res["complete"] else
                           f"Only {res['total']} cards - see the options on the right", GREEN if res["complete"]
                           else YELLOW)
        self.s.bump()

    # ---- left panel ------------------------------------------------------------------------
    def left(self, p, x0, x1, y):
        y += 6
        p.d.rounded_rectangle((x0, y, x1, y + 156), radius=12, fill=CARD_BG)
        if self.commander:
            cid, cimg = self.s.printing(self.commander)
            p.paste(self.s.images.small(cid, cimg), x0 + 8, y + 8, 100, 140, radius=7, card=cid)
            p.hit((x0 + 8, y + 8, x0 + 108, y + 148), ("view", self.commander))
        else:
            p.d.rounded_rectangle((x0 + 8, y + 8, x0 + 108, y + 148), radius=7, fill=BUTTON)
            p.icon(x0 + 58, y + 78, "person", 36, MUTED)
        tx = x0 + 122
        p.lines(tx, y + 10, self.commander or "Pick a commander", "name", TEXT if self.commander else YELLOW, x1 - tx - 8, 2, 24)
        p.button((tx, y + 64, x1 - 8, y + 102), "Search", ("b_cmd", None), icon="search")
        p.button((tx, y + 108, x1 - 8, y + 146), "My cards", ("b_cmd_owned", None), icon="collection")
        y += 170

        def head(text):
            p.text((x0, y), text, font="rowb")
            return y + 24
        self.s._seg(p, x0, head("How strong?"), x1 - x0, STYLES, self.style, "b_style")
        y += 70
        cy, cx = head("Style" + (" (you chose)" if self.tags else "")), x0
        for t in (self.tags or ((self.plan or {}).get("primary", []) + (self.plan or {}).get("secondary", [])[:2]) or ["Found for you"])[:4]:
            if cx + p.f["label"].getlength(t) + 20 > x1 - 84:
                break
            cx = p.chip(cx, cy + 4, t, YELLOW if self.tags else TEXT)
        p.button((x1 - 78, cy - 4, x1, cy + 30), "Edit", ("b_tags", None), font="label", icon="edit")
        y += 66
        self.s._seg(p, x0, head("Use"), x1 - x0, [("free", "Free cards"), ("used", "All I own"), ("all", "Any card")], self.scope, "b_scope")
        y += 66
        by = self.s.H - 74
        note = {"used": "Your other decks keep their cards.", "all": "This can include cards to buy."}.get(self.scope)
        if note and y < by - 72:
            p.text((x0, y), note, font="small", fill=MUTED, width=x1 - x0)
        has = self.result is not None and not self.running
        if self.running:
            r = self.running
            p.d.rounded_rectangle((x0, by, x1, by + 60), radius=12, fill=BUTTON)
            p.d.rounded_rectangle((x0, by, x0 + max(24, (x1 - x0) * r["progress"]), by + 60), radius=12, fill=(40, 120, 84))
            p.text(((x0 + x1) / 2, by + 30), r["text"], font="button", anchor="mm", width=x1 - x0 - 20)
        else:
            p.button((x0, by, x1, by + 60), "Build again" if self.result else "Build my deck",
                     ("b_build", None) if self.commander else None, icon="build", font="name",
                     style="disabled" if not self.commander else "normal" if self.result else "primary")
        if has:
            can_save, w = self.result["complete"], (x1 - x0 - 12) / 3
            for i, (label, action, style, icon) in enumerate((("Save", "b_save" if can_save else None, "primary" if can_save else "disabled", "saved"),
                                                              ("Mix", "b_regen", "normal", "refresh"), ("Print", "b_print", "normal", "print"))):
                p.button((x0 + i * (w + 6), by - 50, x0 + i * (w + 6) + w, by - 8), label, action and (action, None), style=style, icon=icon)

    # ---- right panel -------------------------------------------------------------------------
    def rows(self):
        res = self.result
        rows, last = [], None
        for c in res["cards"]:
            if c["section"] != last:
                n = sum(x["qty"] for x in res["cards"] if x["section"] == c["section"])
                rows.append(("section", c["section"], n))
                last = c["section"]
            if rows[-1][0] == "cards" and len(rows[-1][1]) < COLS:
                rows[-1][1].append(c)
            else:
                rows.append(("cards", [c]))
        return rows

    def right(self, p, x0, x1, top):
        res = self.result
        if self.running:
            p.text(((x0 + x1) / 2, self.s.H / 2), self.running["text"], font="name", anchor="mm")
            return
        if not res:
            cx, cy = (x0 + x1) / 2, self.s.H / 2
            p.icon(cx, cy - 90, "build", 60, MUTED)
            p.text((cx, cy - 10), "Build a deck from your cards", font="title", anchor="mm")
            p.text((cx, cy + 28), "1. Pick a commander.   2. Press Build my deck.", font="body", anchor="mm")
            p.text((cx, cy + 58), "Nothing is saved until you press Save.", font="body", fill=MUTED, anchor="mm")
            return
        plan, rc = res["plan"], res["role_counts"]
        n_free = res["owned"].get("available", 0) + res["owned"].get("basic", 0)
        x = x0
        for value, label in ((f"{res['total']}", "cards"), (self.s.money(res["value"]), "worth"), (f"{res['avg_mv']:.1f}", "average cost"),
                             (res["lands"]["lands"], "lands"), (rc["Ramp"], "ramp"), (rc["Card Draw"], "draw"), (rc["Removal"] + rc["Board Wipe"], "removal"),
                             (n_free, "free to use")):
            p.text((x, top + 2), str(value), font="name", fill=GOLD if label == "worth" else TEXT)
            p.text((x, top + 28), label, font="small", fill=MUTED)
            x += max(p.f["name"].getlength(str(value)), p.f["small"].getlength(label)) + 26
        y = top + 58
        style = ", ".join((plan["primary"] or []) + plan["secondary"][:2] + ([plan["tribe"]] if plan.get("tribe") else []))
        p.text((x0, y), f"Style: {style or 'not clear'}", font="rowb", fill=YELLOW, width=x1 - x0)
        y += 28
        if not res["complete"]:
            p.d.rounded_rectangle((x0, y, x1, y + 86), radius=12, fill=(60, 44, 26))
            p.text((x0 + 14, y + 10), f"Only {res['total']} of 100 cards so far. Fill it with:", font="rowb", fill=YELLOW)
            bx = x0 + 14
            for label, action in (("Weaker cards I own", "b_weaker"), ("Basic lands", "b_basics"),
                                  ("Cards in my decks", "b_used"), ("Any card", "b_all")):
                w = p.button_w(label)
                p.button((bx, y + 38, bx + w, y + 76), label, (action, None))
                bx += w + 8
            y += 94
        for i in res["issues"][:2]:
            p.icon(x0 + 9, y + 11, "warn", 15, RED if i["level"] == "error" else YELLOW)
            p.text((x0 + 26, y), i["text"], font="body", fill=RED if i["level"] == "error" else YELLOW, width=x1 - x0 - 26)
            y += 24
        if res["shortfalls"]:
            p.text((x0, y), "You have few: " + ", ".join(s["stage"].lower() for s in res["shortfalls"][:5]), font="body", fill=MUTED, width=x1 - x0)
            y += 24
        y += 4
        rows = self.rows()
        heights = {"section": 34, "cards": THUMB_H + 16}
        self.scroll = max(0, min(self.scroll, max(0, len(rows) - 1)))
        w = (x1 - x0 - 8 * (COLS - 1)) // COLS
        self.visible = []  # card names drawn this frame (only these load a picture)
        i = self.scroll
        while i < len(rows) and y < self.s.H - 40:  # the last row may be cut off, which shows there is more below
            r = rows[i]
            h = heights[r[0]]
            if r[0] == "section":
                p.text((x0 + 2, y + 17), f"{r[1]} ({r[2]})", font="name", fill=GOLD, anchor="lm")
            else:
                for k, c in enumerate(r[1]):
                    self.visible.append(c["name"])
                    self._card_tile(p, c, x0 + k * (w + 8), y, w)
            y += h
            i += 1
        if len(rows) > i - self.scroll:
            p.text((x1, self.s.H - 4), "scroll for more", font="small", fill=MUTED, anchor="rs")

    def _card_tile(self, p, c, x, y, w):
        """[picture] name, mana value and role, whose copy it is, Lock button."""
        p.d.rounded_rectangle((x, y, x + w, y + THUMB_H + 8), radius=10, fill=CARD_BG, outline=EDGE)
        sid = c.get("scryfall_id")
        p.paste(self.s.images.small(sid, c.get("image_small"), THUMB_W, THUMB_H), x + 4, y + 4, THUMB_W, THUMB_H, radius=5,
                card=sid)
        if sid:
            p.hit((x + 4, y + 4, x + 4 + THUMB_W, y + 4 + THUMB_H), ("viewid", sid))
        tx, right = x + THUMB_W + 16, x + w - 12
        p.text((tx, y + 9), c["name"] if c["qty"] == 1 else f"{c['qty']} x {c['name']}", font="name", width=right - tx)
        p.hit((tx, y + 6, right, y + 32), ("b_why", c["name"]))
        p.text((tx, y + 38), "Land" if c["section"] == "Lands" else f"Costs {int(c['cmc'])}. {c['stage']}",
               font="small", fill=MUTED, width=right - tx)
        label, colour = STATUS.get(c["status"], ("", MUTED))
        p.text((tx, y + 60), c["label"] if c["status"] == "in_use" else label, font="small", fill=colour, width=right - tx)
        locked = c["name"] in self.locked or c["locked"]
        if c["section"] != "Lands" or c["qty"] == 1:
            p.button((tx, y + 86, tx + 96, y + 118), "Locked" if locked else "Lock", ("b_lock", c["name"]), font="label",
                     style="selected" if locked else "normal", icon="lock" if locked else "unlock")

    # ---- input ---------------------------------------------------------------------------
    def click(self, kind, v):
        if kind == "b_cmd":
            self.choose_commander()
        elif kind == "b_cmd_owned":
            self.choose_owned_commander()
        elif kind == "b_style":
            self.style = v
        elif kind == "b_scope":
            self.scope = v
        elif kind == "b_tags":
            self.edit_tags()
        elif kind == "b_build":
            self.run()
        elif kind == "b_regen":
            self.regenerate()
        elif kind == "b_save":
            self.save()
        elif kind == "b_print":
            self.print_deck()
        elif kind == "b_lock":
            self.locked ^= {v}
        elif kind == "b_why":
            self.why(v)
        elif kind == "b_weaker":
            self.fill_weaker = True
            self.run()
        elif kind == "b_basics":
            self.pad_lands = True
            self.run()
        elif kind == "b_used":
            self.scope = "used"
            self.run()
        elif kind == "b_all":
            self.scope = "all"
            self.run()
        self.s.bump()

    def wheel(self, delta):
        self.scroll = max(0, self.scroll + (-1 if delta > 0 else 1))

    def set_commander(self, name):
        if not name:
            return
        self.commander, self.result, self.locked, self.seed, self.bias = name, None, set(), 0, None
        self.fill_weaker = self.pad_lands = False
        try:
            self.plan = deckbuilder.strategy_for(self.app.userdb, self.s.store, name, self.settings())
        except deckbuilder.BuildError as e:
            self.commander, self.plan = None, None
            self.app.toast(str(e), RED)
        self.s.bump()

    def choose_commander(self, text="", problem=None):
        def done(ok, t):
            name = (t or "").strip()
            if not ok or not name:
                return
            matches = self.s.search_names(name)
            exact = [m for m in matches if m.lower() == name.lower()]
            if exact or len(matches) == 1:
                return self.set_commander((exact or matches)[0])
            if not matches:
                return self.choose_commander(name, f'No card called "{name}" found.')
            self.app.open_dialog(Dialog("Which commander?", kind="choice", options=[(m, m, "normal") for m in matches],
                                        buttons=[("Cancel", None, "normal")],
                                        on_done=lambda v, _t: v is not None and self.set_commander(v)))
        self.app.open_dialog(Dialog("Choose a commander", ([problem] if problem else []) + ["Type its name."],
                                    kind="input", text=text, placeholder="Commander name",
                                    buttons=[("Cancel", None, "normal"), ("Choose", True, "primary")], on_done=done))

    def choose_owned_commander(self):
        owned = deckbuilder.owned_commanders(self.app.userdb, self.s.store)

        def done(ok, t):
            if not ok:
                return
            q = (t or "").strip().lower()
            names = [n for n in owned if q in n.lower()][:14]
            if not names:
                return self.app.toast(f'None of your legendary creatures match "{t}"', YELLOW)
            self.app.open_dialog(Dialog("Your commanders", kind="choice", options=[(n, n, "normal") for n in names],
                                        buttons=[("Cancel", None, "normal")],
                                        on_done=lambda v, _t: v is not None and self.set_commander(v)))
        self.app.open_dialog(Dialog("Choose from my Collection", [f"You own {len(owned)} cards that can be a "
                                                                  "commander. Search (leave empty for A-Z)."],
                                    kind="input", text="", placeholder="Name (optional)",
                                    buttons=[("Cancel", None, "normal"), ("Search", True, "primary")], on_done=done))

    def edit_tags(self):
        cur = ", ".join(self.tags or ((self.plan or {}).get("primary", []) + (self.plan or {}).get("secondary", [])))

        def done(ok, t):
            if not ok:
                return
            chosen = [x.strip().title() for x in (t or "").split(",") if x.strip()]
            chosen = [next((th for th in THEMES if th.lower() == c.lower()), c) for c in chosen]
            self.tags = [c for c in chosen if c in THEMES] or None
            self.s.bump()
        self.app.open_dialog(Dialog("Strategy", ["Themes in priority order, separated by commas (first = primary). "
                                                 "Leave empty to use the detected strategy.",
                                                 "Choose from: " + ", ".join(THEMES)],
                                    kind="input", text=cur, buttons=[("Cancel", None, "normal"), ("Use", True, "primary")],
                                    on_done=done))

    def regenerate(self):
        opts = [("same", "Same strategy", "normal")] + [(k, v, "normal") for k, v in deckbuilder.BIASES.items()]

        def done(v, _t):
            if v is None:
                return
            self.bias = None if v == "same" else v
            self.seed += 1
            self.run()
        self.app.open_dialog(Dialog("Regenerate (locked cards stay)", kind="choice", options=opts,
                                    buttons=[("Cancel", None, "normal")], on_done=done))

    def why(self, name):
        c = next((x for x in self.result["cards"] if x["name"] == name), None)
        if c is None:
            return
        lines = [f"Chosen for: {c['stage']}"] + [("- " + w) for w in c["why"][:5]]
        if c["roles"]:
            lines.append("Jobs: " + ", ".join(c["roles"][:4]))
        lines.append(c["label"])
        self.app.open_dialog(Dialog(f"Why {name} is here", lines, buttons=[("OK", True, "primary")]))

    def print_deck(self):
        """Print the BUILT deck (the commander + the printings the builder chose), not a saved one."""
        import printdeck
        from print_view import PrintDialog
        items = printdeck.items_from_build(self.s.store, self.result)
        self.app.open_dialog(PrintDialog(self.app, items, self.result["commander"].split(",")[0] + " (built)"))

    def save(self):
        res = self.result

        def done(ok, t):
            name = (t or "").strip()
            if not ok or not name:
                return
            try:
                deck = deckbuilder.save(self.app.userdb, self.s.store, res, name)
            except Exception as e:  # noqa: BLE001
                return self.app.toast(f"Not saved: {e}", RED)
            self.app.toast(f"Saved {name} - free collection copies were linked", GREEN)
            self.s.refresh()
            self.s.select_deck(deck)
        self.app.open_dialog(Dialog("Save as a new deck", ["Creates a new deck and links FREE copies from your "
                                                           "collection (never copies other decks use). Your "
                                                           "collection itself doesn't change."],
                                    kind="input", text=f"{res['commander'].split(',')[0]} (built)",
                                    buttons=[("Cancel", None, "normal"), ("Save", True, "primary")], on_done=done))
