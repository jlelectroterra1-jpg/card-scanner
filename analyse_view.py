"""The Analyse tab: our own Commander deck analyser (analyser.py) with deck selection,
settings, an overview, suggested swaps (with reasons, ownership, cost and confidence),
optional combo checks, apply-with-snapshot and undo. Analysis runs in the background on
its own database connection, so the window never freezes."""
import os
import re
import threading
import webbrowser

import advisor
import analyser
import strategy
from currency import display_currency, money
from decks import DeckStore
from coach_view import SWAP_H, swap_tile
from decks_view import DeckPicker, Images, _wrap, advisor_short, confirm_undo
from providers import CommanderSpellbookProvider, edhrec_url
from ui import (BRACKET, CARD_MAX, over, design_size, SmoothDraw, BG, BUTTON, BUTTON_HI, CARD_BG, GOLD, GREEN, MUTED, RED, TEXT, YELLOW, Dialog, Painter)
from userdb import UserDB, UserDBError

LEFT_W = 340
RX = 16 + LEFT_W + 16
CONF_COLOUR = {"Strong suggestion": GREEN, "Worth considering": YELLOW, "Situational": MUTED,
               "Strategy-dependent": MUTED, "Low confidence": MUTED, "Depends on your intended strategy": MUTED}
STATUS_COLOUR = {"suggested cut": RED, "possible cut": YELLOW, "pinned": GREEN}
OWN_BADGE = {"available": ("Owned & available", GREEN), "in_use": ("Owned - used in another deck", YELLOW),
             "not_owned": ("Not owned", RED)}
OWN_LABEL = {"available": ("You have it", GREEN), "in_use": ("In another deck", YELLOW),
             "not_owned": ("Not owned", RED)}
SHOWN_TIERS = ("EXCELLENT", "STRONG", "WORTH")
TIER_COLOUR = {"EXCELLENT": GREEN, "STRONG": (140, 205, 120), "WORTH": YELLOW, "NICHE": MUTED}
PER_GROUP = 3  # cards shown per purpose before "Show more options" (variety, not a limit)
SWAP_GROUP = {"HIGH": ("Best swaps", GREEN), "GOOD": ("Good swaps", (140, 205, 120)),
              "OPTIONAL": ("Maybe", YELLOW), "USED": ("In another deck", MUTED)}
BUDGETS_ZAR = [0, 250, 500, 1000]
BUDGETS_USD = [0, 15, 30, 60]


class AnalyseScreen:
    zooms = ()  # see ui.Painter.zooms

    def __init__(self, app, width, height, store=None):
        self.app = app
        self.W, self.H = width, height
        self.store = store or DeckStore(app.userdb)
        self.images = Images(self.bump)
        self.deck_id = None
        self.tab = "overview"
        self.result = self.analysis_id = None
        self.stale = False
        self.selected = set()
        self.scroll = 0
        self.open_dd = None
        self.running = None  # dict(progress, text) while analysing
        self.finding = None  # card being compared by "Find a card to replace"
        self._found = None
        self.combo_state = None  # None / "checking" / error text
        self.community_state = None  # None / "fetching"
        self.mode = "analyse"  # or "coach" (AI swaps) or "build" (build a deck from the collection)
        from build_view import BuildPanel
        self.build = BuildPanel(self)
        from coach_view import CoachPanel
        self.coach = CoachPanel(self)  # "Get swaps": AI advice, the screen the app opens on
        self.show_low = False  # NICHE ideas hidden until "Show lower-confidence ideas"
        self.expanded = set()  # Consider categories showing all their options
        self._fb, self._fb_key = {}, None
        self.version = 0
        self._key = self._cache = None
        self._print = {}
        self.decks = []
        self.refresh()

    # ---- state ------------------------------------------------------------------

    def bump(self):
        self.version += 1

    def refresh(self):
        self.decks = self.store.deck_list()
        if self.deck_id is None or self.deck_id not in {d["deck_id"] for d in self.decks}:
            self.select_deck(self.decks[0]["deck_id"] if self.decks else None)
        else:
            self.check_stale()
            self.coach.load()
        self.bump()

    def select_deck(self, deck_id):
        self.deck_id, self.result, self.analysis_id = deck_id, None, None
        self.scroll, self.tab, self.combo_state = 0, "overview", None
        self.expanded, self.show_low = set(), False
        self.coach.load()
        self.coach.open_saved()
        if deck_id is not None:
            saved = self.app.userdb.latest_analysis(deck_id)
            if saved:
                self.result, self.analysis_id = saved["result"], saved["id"]
                self.selected = set()  # suggestions start unticked: you choose each change
            self.check_stale()
        self.bump()

    def profile(self):
        return self.app.userdb.analysis_profile(self.deck_id) if self.deck_id else None

    def settings(self):
        p = self.profile()
        return dict(mode=p["mode"], goal=p["goal"], tags=p["tags"],
                    budget_usd=None if p["mode"] == "collection" else p["budget_usd"])

    def check_stale(self):
        """The cached analysis is only shown as current while the deck, collection, settings
        and card data are unchanged."""
        if not self.result or self.deck_id is None:
            self.stale = False
            return
        saved = self.app.userdb.latest_analysis(self.deck_id)
        self.stale = not saved or saved["fingerprint"] != analyser.current_fingerprint(
            self.app.userdb, self.deck_id, self.settings())

    def deck(self):
        return next((d for d in self.decks if d["deck_id"] == self.deck_id), None)

    def money(self, usd):
        return money(usd, self.app.settings)

    def deck_printing(self, name):
        """The exact printing of a card IN this deck (else the default printing)."""
        for r in self.store.deck_cards(self.deck_id) if self.deck_id is not None else []:
            if r["card_name"] == name and r.get("scryfall_id"):
                return r["scryfall_id"]
        return self.printing(name)[0]

    def view_card(self, scryfall_id):
        from card_viewer import open_viewer
        open_viewer(self.app, self.store.card(scryfall_id))
        self.bump()

    def printing(self, name):
        if name not in self._print:
            c = self.store.default_printing(name)
            self._print[name] = (c["id"], c.get("image_small")) if c else (None, None)
        return self._print[name]

    # ---- running the analysis -------------------------------------------------------

    def run(self):
        if self.running or self.deck_id is None:
            return
        deck_id, settings, path = self.deck_id, self.settings(), self.app.userdb.path
        self.running = dict(progress=0.0, text="Starting...")

        def progress(p, text):
            self.running = dict(progress=p, text=text)
            self.bump()

        def work():
            db = None
            try:
                db = UserDB(path)  # own connection: the window keeps working meanwhile
                st = DeckStore(db)
                fp = analyser.current_fingerprint(db, deck_id, settings)
                res = analyser.analyse(db, st, deck_id, settings, progress=progress)
                aid = db.save_analysis(deck_id, fp, settings, res)
                self._done = (deck_id, res, aid, None)
            except Exception as e:  # noqa: BLE001
                self._done = (deck_id, None, None, str(e))
            finally:
                if db is not None:
                    db.close()
                self.bump()
        self._done = None
        threading.Thread(target=work, daemon=True).start()

    def poll(self):
        found, self._found = self._found, None
        if found is not None:
            self.finding = None
            if isinstance(found, str):
                self.app.toast(f"Couldn't compare: {found}", RED)
            else:
                self.app.open_dialog(FindCutDialog(self, found))
            self.bump()
        done = getattr(self, "_done", None)
        if done is None:
            return
        self._done = None
        self.running = None
        deck_id, res, aid, err = done
        if err:
            self.app.toast(f"Analysis failed: {err}", RED)
        elif deck_id == self.deck_id:
            self.result, self.analysis_id, self.stale = res, aid, False
            self.selected = set()  # suggestions start unticked: you choose each change
            self.tab = "swaps" if res["swaps"] else "overview"
            self.scroll = 0
            self.app.toast(f"Done. {len(res['swaps'])} swaps found" if res["swaps"] else "Done", GREEN)
        self.bump()

    # ---- drawing ------------------------------------------------------------------------

    def render(self):
        self.poll()
        self.build.poll()
        self.coach.poll()
        toast = self.app.toast_text()
        key = (self.version, self.tab, self.scroll, self.open_dd, toast, tuple(sorted(self.selected)),
               display_currency(self.app.settings), self.running and round(self.running["progress"], 2),
               self.mode, self.build.running and round(self.build.running["progress"], 2), self.coach.elapsed())
        if key == self._key and self._cache is not None:
            return self._cache
        p = Painter(self.W, self.H, BG)
        popup = self._left(p)
        self._right(p)
        if popup:
            popup(p)
        if toast:
            p.toast(*toast, RX, self.W - 16)
        self.zooms = [] if popup else p.zooms
        self._key, self._cache = key, (p.to_bgr(), p.hits)
        return self._cache

    def _seg(self, p, x, y, w, options, current, action):
        bw = (w - 4 * (len(options) - 1)) / len(options)
        for i, (value, label) in enumerate(options):
            p.button((x + i * (bw + 4), y, x + i * (bw + 4) + bw, y + 36), label, (action, value),
                     style="selected" if value == current else "ghost", font="label")

    def _left(self, p):
        x0, x1 = 16, 16 + LEFT_W
        self._seg(p, x0, 10, LEFT_W, [("coach", "Get swaps"), ("analyse", "Details"), ("build", "Build deck")], self.mode,
                  "screen_mode")
        if self.mode == "build":
            self.build.left(p, x0, x1, 52)
            return None
        d = self.deck()
        if not self.decks:
            p.text((x0, 70), "Make a deck on the Decks tab first.", font="body", fill=MUTED)
            return None
        y = 58
        p.d.rounded_rectangle((x0, y, x1, y + 156), radius=12, fill=CARD_BG)
        p.paste(self.images.small(d.get("commander_scryfall_id"), d.get("commander_image")), x0 + 8, y + 8, 100, 140, radius=7,
                card=d.get("commander_scryfall_id"))
        if d.get("commander_scryfall_id"):
            p.hit((x0 + 8, y + 8, x0 + 108, y + 148), ("viewid", d["commander_scryfall_id"]))
        tx = x0 + 122
        yy = p.lines(tx, y + 10, d["name"], "name", width=x1 - tx - 8, most=2, step=24)
        if not d["commander"]:
            p.text((tx, yy + 4), "No commander yet", font="small", fill=YELLOW)
        elif self.coach.rows:  # the bracket now, and after the swaps on screen
            now = self.coach.bracket()[0]
            bx = p.badge(tx, y + 62, now, left=True)
            swaps = self.coach.swaps() if self.mode == "coach" else []
            if swaps:
                p.icon(bx + 20, y + 80, "right", 18, MUTED)
                bx = p.badge(bx + 40, y + 62, self.coach.bracket(swaps)[0], left=True)
                p.text((bx + 8, y + 79), "after", font="small", fill=MUTED, anchor="lm")
        p.button((tx, y + 106, x1 - 8, y + 148), "Change deck", "dd:deck", icon="decks")
        prof = self.profile()
        y = 226
        if self.mode == "coach":
            self.coach.left(p, x0, x1, y)
            if self.open_dd != "coach":
                return None
            items, bottom = self.coach.menu()
            return lambda pp: pp.popup_list(x0, bottom - 40 * len(items) - 10, LEFT_W, items, "c_menu", None)
        def head(text):
            p.text((x0, y), text, font="rowb")
            return y + 24
        self._seg(p, x0, head("Cards from"), LEFT_W, [("collection", "My cards"), ("all", "All cards")], prof["mode"], "mode")
        y += 70
        self._seg(p, x0, head("Bracket"), LEFT_W, analyser.BRACKET_GOALS, prof["goal"], "goal")
        y += 70
        cy, cx = head("Style" + (" (you chose)" if prof["tags"] else "")), x0
        detected = (self.result or {}).get("detected") or {}
        for t in (prof["tags"] or detected.get("primary", []) + detected.get("secondary", [])[:2] or ["Not known yet"])[:5]:
            if cx + p.f["label"].getlength(t) + 20 > x1 - 84:
                break
            cx = p.chip(cx, cy + 4, t, YELLOW if prof["tags"] else TEXT)
        p.button((x1 - 78, cy - 4, x1, cy + 30), "Edit", "tags", font="label", icon="edit")
        y += 66
        if prof["mode"] == "all":
            cur, _ = display_currency(self.app.settings)
            b = prof["budget_usd"]
            rate = self.app.settings.get("usd_zar") or 0
            opts = []
            presets = BUDGETS_ZAR if cur == "ZAR" else BUDGETS_USD
            for amt in presets:
                usd = amt / rate if cur == "ZAR" else amt
                opts.append((round(usd, 4), ("R" if cur == "ZAR" else "$") + f"{amt:,}"))
            opts.append((None, "Any"))
            current = None if b is None else round(b, 4)
            custom = b is not None and all(abs((o[0] or -1) - b) > 0.01 for o in opts if o[0] is not None)
            bw, by = (LEFT_W - 4 * 5) / 6, head("Most to spend")
            for i, (v, label) in enumerate(opts + [("custom", "Other")]):
                on = (v == "custom" and custom) or (v != "custom" and not custom and v == current)
                p.button((x0 + i * (bw + 4), by, x0 + i * (bw + 4) + bw, by + 34),
                         self.money(b) if (v == "custom" and custom) else label, ("budget", v),
                         style="selected" if on else "ghost", font="label")
        # the big button
        by = self.H - 74
        p.button((x0, by - 46, x1, by - 8), "More", "dd:details", icon="more", style="selected" if self.open_dd == "details" else "normal")
        if self.running:
            r = self.running
            p.d.rounded_rectangle((x0, by, x1, by + 60), radius=12, fill=BUTTON)
            p.d.rounded_rectangle((x0, by, x0 + max(24, LEFT_W * r["progress"]), by + 60), radius=12, fill=(40, 120, 84))
            p.text(((x0 + x1) / 2, by + 30), r["text"], font="button", anchor="mm", width=LEFT_W - 20)
        else:
            fresh = self.result is not None and not self.stale
            p.button((x0, by, x1, by + 60), "Check again" if self.result is not None else "Check my deck", "run",
                     style="normal" if fresh else "primary", font="name", icon="refresh" if self.result is not None else "search")
        if self.open_dd != "details":
            return None
        items = [("addcard", "Add a card: what goes out?", "add"), ("pickowned", "Choose from my cards", "collection"),
                 ("combos", "Look up combos", "combo"), ("edhrec", "Open EDHREC", "page")]
        if self.app.userdb.last_applied(self.deck_id) is not None:
            items.append(("undo", "Undo last change", "undo"))
        return lambda pp: pp.popup_list(x0, by - 40 * len(items) - 58, LEFT_W, items, "details", None)

    def _pips(self, p, x, y, identity):
        from decks_view import PIP
        if not identity:
            p.d.ellipse((x, y, x + 18, y + 18), fill=(170, 170, 175))
            p.text((x + 9, y + 9), "C", font="label", fill=(30, 30, 30), anchor="mm")
            return
        for ch in identity:
            p.d.ellipse((x, y, x + 18, y + 18), fill=PIP.get(ch, MUTED))
            p.text((x + 9, y + 9), ch, font="label", fill=(30, 30, 30), anchor="mm")
            x += 22

    def _right(self, p):
        x0, x1 = RX, self.W - 16
        if self.mode == "build":
            return self.build.right(p, x0, x1, 12)
        if self.mode == "coach":
            return self.coach.right(p, x0, x1, 12)
        res = self.result
        n = len(res["swaps"]) if res else 0
        nc = len(self.consider_items(low=False)) if res else 0
        tabs = [("overview", "Overview"), ("swaps", f"Swaps ({n})" if res else "Swaps"),
                ("consider", f"Ideas ({nc})" if res else "Ideas"), ("weakest", "Weakest"),
                ("review", "Every card"), ("combos", "Combos")]
        tx = x0
        for key, label in tabs:
            w = p.f["tab"].getlength(label) + 30
            if key == self.tab:
                p.d.rounded_rectangle((tx, 8, tx + w, 48), radius=10, fill=BUTTON_HI)
            p.text((tx + w / 2, 28), label, font="tab", anchor="mm", fill=TEXT if key == self.tab else MUTED)
            p.hit((tx, 8, tx + w, 48), ("tab", key))
            tx += w + 3
        top = 62
        if not res:
            cx, cy = (x0 + x1) / 2, self.H / 2
            p.icon(cx, cy - 80, "search", 60, MUTED)
            p.text((cx, cy), "Press Check my deck", font="title", anchor="mm")
            p.text((cx, cy + 36), "It takes a few seconds. Your deck does not change.", font="body", fill=MUTED, anchor="mm")
            return
        note = "Out of date. Press Check again." if self.stale else \
            f"Not sure about the style ({res.get('strategy_note')}). Press Edit." \
            if res.get("strategy_uncertain") and self.tab in ("swaps", "consider") else None
        if note:
            p.d.rounded_rectangle((x0, top, x1, top + 36), radius=10, fill=(60, 44, 26))
            p.icon(x0 + 22, top + 19, "warn", 16, YELLOW)
            p.text((x0 + 42, top + 18), note, font="body", fill=YELLOW, anchor="lm", width=x1 - x0 - 60)
            p.hit((x0, top, x1, top + 36), "run" if self.stale else "tags")
            top += 46
        if self.tab == "overview":
            self._overview(p, x0, x1, top)
        elif self.tab == "swaps":
            self._swaps(p, x0, x1, top)
        elif self.tab == "consider":
            self._consider(p, x0, x1, top)
        elif self.tab == "weakest":
            self._weakest(p, x0, x1, top)
        elif self.tab == "review":
            self._review(p, x0, x1, top)
        else:
            self._combos(p, x0, x1, top)

    def _overview(self, p, x0, x1, top):
        res = self.result
        comp, cp = res["composition"], res.get("commander_profile") or {}
        mid = x0 + (x1 - x0) * 0.5
        # ---- left: what the deck does, what the plan needs, what looks thin
        p.d.rounded_rectangle((x0, top, mid - 8, self.H - 12), radius=14, fill=CARD_BG)
        x, y, right = x0 + 16, top + 14, mid - 24
        p.text((x, y), "The plan", font="name")
        p.button((right - 90, y - 4, right, y + 30), "Why?", ("whyplan", None), font="label", icon="why")
        plan = cp.get("primary")
        y = p.lines(x, y + 34, plan if plan and plan != "unclear" else "Not clear yet. Press Edit.", "title", YELLOW, right - x, 2, 30) + 2
        if cp.get("supporting"):
            y = p.lines(x, y, "and " + ", ".join(cp["supporting"][:3]), "body", MUTED, right - x, 2) + 6
        needs = [n for n in cp.get("needs", []) if n.get("have") is not None][:5]
        for need in needs:
            colour = GREEN if need["have"] >= 6 else YELLOW if need["have"] >= 2 else RED
            p.text((x, y + 12), need["label"], font="body", anchor="lm", width=right - x - 50)
            p.text((right, y + 12), str(need["have"]), font="name", fill=colour, anchor="rm")
            y += 28
        y += 10
        p.text((x, y), "Watch out" if res["weaknesses"] else "Nothing to worry about", font="name", fill=TEXT if res["weaknesses"] else GREEN)
        y += 32
        for w in res["weaknesses"]:
            if y > self.H - 62:
                break
            p.icon(x + 8, y + 12, "warn", 15, YELLOW)
            m = re.match(r"(.*?) - target ([\d-]+) for this deck", w["text"])
            y = p.lines(x + 26, y, f"{m[1]}. Good is {m[2]}." if m else w["text"], "body", width=right - x - 26, most=2, step=22) + 8
        # ---- right: how many of each job, against THIS deck's targets
        p.d.rounded_rectangle((mid + 8, top, x1, self.H - 12), radius=14, fill=CARD_BG)
        x, y, right = mid + 24, top + 14, x1 - 16
        p.text((x, y), "What is in it", font="name")
        p.text((right, y + 2), "white line = good amount", font="small", fill=MUTED, anchor="ra")
        y += 36
        targets = res.get("targets") or {}
        most = max([1] + [max(t["target"][1], comp["lands"] if r == "Lands" else comp["core"].get(r, 0)) for r, t in targets.items() if r != "Lands"])
        step = min(34, (self.H - 170 - y) / max(1, len(targets)))
        for role, t in targets.items():
            have = comp["lands"] if role == "Lands" else comp["core"].get(role, 0)
            lo, hi = t["target"]
            colour = GREEN if lo <= have <= hi else YELLOW
            p.text((x, y + 11), "Finishers" if role == "Finisher" else role, font="body", anchor="lm", width=132)
            bx, bw, top_n = x + 140, right - x - 190, most if role != "Lands" else max(have, hi, 45)
            p.d.rounded_rectangle((bx, y + 3, bx + bw, y + 19), radius=8, fill=BUTTON)
            if have:
                p.d.rounded_rectangle((bx, y + 3, bx + max(16, bw * have / top_n), y + 19), radius=8, fill=colour)
            p.d.line([(bx + bw * lo / top_n, y), (bx + bw * lo / top_n, y + 22)], fill=TEXT, width=2)
            p.d.line([(bx + bw * hi / top_n, y), (bx + bw * hi / top_n, y + 22)], fill=TEXT, width=2)
            p.text((right, y + 11), str(have), font="name", fill=colour, anchor="rm")
            y += step
        base, h = self.H - 48, min(90, self.H - 74 - y - 26)
        if h > 24:  # the mana curve
            p.text((x, y + 6), f"Mana cost (average {comp['avg_mv']:.1f})", font="small", fill=MUTED)
            curve = [comp["curve"].get(str(mv), comp["curve"].get(mv, 0)) for mv in range(7)]
            bw = (right - x) / 7
            for mv, count in enumerate(curve):
                bh = h * count / max(curve + [1])
                p.d.rounded_rectangle((x + mv * bw + 6, base - bh, x + (mv + 1) * bw - 6, base), radius=4, fill=(130, 185, 255))
                p.text((x + (mv + 0.5) * bw, base + 14), f"{mv}{'+' if mv == 6 else ''}", font="label", fill=MUTED, anchor="mm")

    def swap_rows(self):
        """('group', tier, n) / ('swap', i) / ('used', j) - swaps grouped HIGH / GOOD / OPTIONAL."""
        res = self.result or {}
        swaps = res.get("swaps") or []
        rows = []
        for tier in ("HIGH", "GOOD", "OPTIONAL"):
            idx = [i for i, sw in enumerate(swaps) if sw.get("tier", "GOOD") == tier]
            if idx:
                rows.append(("group", tier, len(idx)))
                rows += [("swap", i) for i in idx]
        used = res.get("used_elsewhere") or []
        if used:
            rows.append(("group", "USED", len(used)))
            rows += [("used", j) for j in range(len(used))]
        return rows

    def _swaps(self, p, x0, x1, top):
        res = self.result
        swaps = res["swaps"]
        cost = sum((s["ownership"].get("cost") or 0) for i, s in enumerate(swaps) if i in self.selected)
        n_sel = len(self.selected)
        can_apply = n_sel and not self.stale
        if not swaps:
            nc = len(self.consider_items(low=False))
            p.text((x0, top + 10), "No change recommended.", font="title")
            p.text((x0, top + 48), "Nothing you can use is clearly better than what is in the deck.", font="body", fill=MUTED)
            bx = x0
            for label, action, icon in (((f"See {nc} ideas", ("tab", "consider"), "idea"),) if nc else ()) + \
                    (("Weakest cards", ("tab", "weakest"), "down"), ("Add a card", ("addcard", None), "add")):
                w = p.button_w(label, icon)
                p.button((bx, top + 88, bx + w, top + 132), label, action, style="primary" if icon == "idea" else "normal", icon=icon)
                bx += w + 8
            return
        p.text((x0, top + 20), "OUT OF DATE" if self.stale else "Tick the ones you like", font="name", anchor="lm",
               fill=YELLOW if self.stale else TEXT)
        if cost:
            p.text((x0 + 260, top + 20), f"Costs {self.money(cost)}", font="name", fill=GOLD, anchor="lm")
        p.button((x1 - 200, top, x1, top + 42), f"Make {n_sel} swap{'s' if n_sel != 1 else ''}", "apply" if can_apply else None,
                 style="primary" if can_apply else "disabled", icon="yes")
        rows = []  # headings, then three swaps to a row
        for r in self.swap_rows():
            if r[0] == "swap" and rows[-1][0] == "swap" and len(rows[-1][1]) < 3:
                rows[-1][1].append(r[1])
            else:
                rows.append(("swap", [r[1]]) if r[0] == "swap" else r)
        heights = {"group": 34, "swap": SWAP_H, "used": 62}
        self.scroll = max(0, min(self.scroll, len(rows) - 1))
        y, i = top + 52, self.scroll
        while i < len(rows) and y < self.H - 40:  # the last row may be cut off, which shows there is more below
            r = rows[i]
            if r[0] == "group":
                label, colour = SWAP_GROUP[r[1]]
                p.text((x0 + 2, y + 17), label, font="name", fill=colour, anchor="lm")
            elif r[0] == "swap":
                w = (x1 - x0 - 24) / 3
                for k, n in enumerate(r[1]):
                    s, on = swaps[n], n in self.selected
                    own, colour = OWN_LABEL[s["ownership"]["status"]]
                    price = s["ownership"].get("cost")
                    note = None if s["ownership"]["status"] == "available" else (own if price is None else f"{own}, {self.money(price)}", colour)
                    x = x0 + k * (w + 12)
                    swap_tile(p, self._small, x, y, w, heights["swap"] - 12, s["out"], s["into"], ((s.get("why_in") or [""])[0]), on,
                              [("Yes", ("toggle", n), "primary" if on else "normal", "yes"), ("Why?", ("why", n), "ghost", "why")], note)
            else:
                u = res["used_elsewhere"][r[1]]
                p.d.rounded_rectangle((x0, y, x1, y + 54), radius=10, fill=CARD_BG)
                self._small(p, u["name"], x0 + 8, y + 5, 32, 44)
                p.text((x0 + 54, y + 27), f"{u['name']} is in {', '.join(u['used_in'][:2])}. It could replace {u['out']}.",
                       font="body", anchor="lm", width=x1 - x0 - 70)
            y += heights[r[0]]
            i += 1

    def _small(self, p, name, x, y, w, h):
        """A card picture that can be clicked, with its name when there is no picture."""
        sid, url = self.printing(name)
        p.paste(self.images.small(sid, url, round(w), round(h)), x, y, w, h, radius=max(4, w * 0.05), card=sid)
        p.hit((x, y, x + w, y + h), ("view", name))

    def why_swap(self, i):
        s = self.result["swaps"][i]
        lines = []
        for head, items in (("Why out", s.get("why_out")), ("Why in", s.get("why_in")), ("You gain", s.get("gains")),
                            ("You lose", s.get("losses") or ["Nothing we can measure"])):
            lines += [f"## {head}"] + [str(t).lstrip("+- ") for t in (items or [])[:2]] if items else []
        lines += ["## All in all", s["net"]] if s.get("net") else []
        lines += ["Also wanted this slot: " + ", ".join(s["other_ins"][:3])] if s.get("other_ins") else []
        buttons = [("Never cut it", ("pin", s["out"]), "normal")]
        buttons += [("Works with", ("links", i), "normal")] if s.get("in_links_total") else []
        buttons += [] if self.stale or self.finding else [("Other cuts", ("findcut_name", s["into"]), "normal")]
        self.app.open_dialog(Dialog(f"{s['out']} for {s['into']}", lines, buttons=buttons + [("OK", None, "primary")], on_done=self._then))

    def _then(self, action, _text=None):
        """A button in one of the Why? windows does what the same button on the screen would."""
        if action:
            self.click(0, 0, [(0, 0, 1, 1, action)])

    # ---- Consider: need-driven ideas, grouped by purpose ----------------------------------

    def feedback(self):
        """{card: 'good' | 'not_for_deck'} for this deck (read fresh - it changes from this screen)."""
        if self.deck_id is None:
            return {}
        key = (self.deck_id, self.version)
        if self._fb_key != key:
            self._fb, self._fb_key = self.app.userdb.suggestion_feedback(self.deck_id), key
        return self._fb

    def consider_items(self, low=None):
        """Considered cards still worth showing: never a card you marked NOT FOR THIS DECK; the
        NICHE tier only with "Show lower-confidence ideas"."""
        res = self.result or {}
        low = self.show_low if low is None else low
        fb = self.feedback()
        out = []
        for i, c in enumerate(res.get("considered") or []):
            if fb.get(c["name"]) == "not_for_deck":
                continue
            if c.get("tier", "WORTH") not in SHOWN_TIERS and not low:
                continue
            out.append((i, c))
        return out

    def consider_rows(self):
        """Flat list of rows: ('group', title, need, n_more) / ('card', index) / ('more', category, n)."""
        items = self.consider_items()
        by_cat = {}
        for i, c in items:
            by_cat.setdefault(c.get("category") or "OTHER IDEAS", []).append(i)
        rec = (self.result or {}).get("recommendations") or {}
        order = [g["category"] for g in rec.get("groups") or []]
        cats = sorted(by_cat, key=lambda k: order.index(k) if k in order else 999)
        need_of = {g["category"]: g.get("need", "") for g in rec.get("groups") or []}
        rows = []
        for cat in cats:
            idx = by_cat[cat]
            rows.append(("group", cat, need_of.get(cat, ""), len(idx)))
            shown = idx if cat in self.expanded else idx[:PER_GROUP]
            rows += [("card", i) for i in shown]
            if len(idx) > len(shown):
                rows.append(("more", cat, len(idx) - len(shown)))
        return rows

    def _consider(self, p, x0, x1, top):
        res = self.result
        rec = res.get("recommendations") or {}
        rows = self.consider_rows()
        all_items = res.get("considered") or []
        fb = self.feedback()
        n_low = sum(1 for c in all_items if c.get("tier", "WORTH") not in SHOWN_TIERS and fb.get(c["name"]) != "not_for_deck")
        needs = rec.get("needs") or []
        p.text((x0, top + 20), "Needs: " + ", ".join(n["label"].lower().split(": ")[-1] for n in needs[:3]) if needs else "Cards that could fit",
               font="name", anchor="lm", width=x1 - x0 - 400)
        bx = x1
        busy = self.community_state == "fetching"
        buttons = [("Fetching..." if busy else "What others play", None if busy else ("community", None), "disabled" if busy else "normal", "person")]
        if n_low:
            buttons.append(("Fewer ideas" if self.show_low else "More ideas", ("lowconf", None), "selected" if self.show_low else "normal", "idea"))
        if os.environ.get("CARDSCAN_DEBUG_ANALYSER"):
            buttons.append(("Why not?", ("whynot", None), "normal", None))
        for label, action, style, icon in buttons:
            w = p.button_w(label, icon)
            p.button((bx - w, top, bx, top + 40), label, action, style=style, icon=icon)
            bx -= w + 8
        y0 = top + 52
        if not rows:
            mine = (rec.get("mode") or res["settings"].get("mode")) == "collection"
            p.text((x0, y0 + 16), "No strong upgrades found in your cards." if mine else "Nothing clearly better found.", font="title")
            p.text((x0, y0 + 54), "Cards in your other decks are left alone." if mine else "That is good news. The deck is fine.", font="body", fill=MUTED)
            if mine:
                p.button((x0, y0 + 92, x0 + 260, y0 + 140), "Look at all cards", ("explore_all", None), style="primary", icon="search")
            return
        heights = {"group": 36, "card": 132, "more": 48}
        self.scroll = max(0, min(self.scroll, len(rows) - 1))
        y = y0
        i = self.scroll
        while i < len(rows) and y < self.H - 40:  # the last row may be cut off, which shows there is more below
            r = rows[i]
            if r[0] == "group":
                p.text((x0 + 2, y + 18), r[1].capitalize(), font="name", fill=GOLD, anchor="lm")
            elif r[0] == "more":
                p.button((x0, y + 2, x0 + 200, y + 40), f"Show {r[2]} more", ("more", r[1]), icon="down")
            else:
                self._consider_card(p, x0, x1, y, r[1], all_items[r[1]], fb)
            y += heights[r[0]]
            i += 1
        if self.finding:
            p.toast(f"Comparing {self.finding}...", YELLOW, x0, x1)

    def _consider_card(self, p, x0, x1, y, i, c, fb):
        p.d.rounded_rectangle((x0, y, x1, y + 124), radius=12, fill=CARD_BG)
        self._small(p, c["name"], x0 + 10, y + 8, 77, 108)
        tx, bx = x0 + 102, x1 - 240
        p.text((tx, y + 10), c["name"], font="name", width=bx - tx - 14)
        own = c["ownership"]
        badge, colour = OWN_LABEL[own["status"]]
        if own["status"] == "in_use" and own.get("used_in"):
            badge = "In " + ", ".join(own["used_in"][:2])
        elif own["status"] != "available" and own.get("cost") is not None:
            badge += f", {self.money(own['cost'])}"
        cx = p.chip(tx, y + 38, (c.get("tier_label") or "Worth considering").capitalize(), TIER_COLOUR.get(c.get("tier", "WORTH"), MUTED))
        p.chip(cx, y + 38, badge, colour)
        p.lines(tx, y + 72, (c["why"] or [""])[0], "body", width=bx - tx - 14, most=2)
        off = self.stale or self.finding
        p.button((bx, y + 8, x1 - 10, y + 44), "What goes out?", None if off else ("findcut", i), style="disabled" if off else "primary", icon="swap")
        p.button((bx, y + 48, x1 - 10, y + 80), "Works with", ("clinks", i) if c.get("links_total") else None, font="label",
                 style="normal" if c.get("links_total") else "disabled", icon="link")
        good, half = fb.get(c["name"]) == "good", (x1 - 10 - bx - 6) / 2
        p.button((bx, y + 84, bx + half, y + 116), "Good", ("fb", (c["name"], None if good else "good")), font="label",
                 style="selected" if good else "normal", icon="heart")
        p.button((bx + half + 6, y + 84, x1 - 10, y + 116), "No", ("fb", (c["name"], "not_for_deck")), font="label", icon="no")

    def _flag_buttons(self, p, right, y, name, flags):
        """Never cut / Key card / Can go, three buttons ending at `right`."""
        never = "never_cut" in flags or name in (self.result.get("protected") or [])
        core, ni = "core" in flags, "not_important" in flags
        x = right - 372
        for w, label, action, on, icon in ((130, "Never cut", ("unpin" if never else "pin", name), never, "shield"),
                                           (116, "Key card", ("flag", (name, "core", not core)), core, "star"),
                                           (114, "Can go", ("flag", (name, "not_important", not ni)), ni, "no")):
            p.button((x, y, x + w, y + 36), label, action, font="label", style="selected" if on else "normal", icon=icon)
            x += w + 6

    def _card_rows(self, p, x0, x1, top, title, rows):
        """A list of cards in the deck: rows of (name, chip words, chip colour, one line, flags, action of Why?)."""
        p.text((x0, top + 14), title, font="name", anchor="lm")
        y, row_h = top + 38, 104
        vis = max(1, (self.H - y) // row_h)
        self.scroll = max(0, min(self.scroll, max(0, len(rows) - vis)))
        for name, word, colour, line, flags, why in rows[self.scroll:self.scroll + vis + 1]:
            p.d.rounded_rectangle((x0, y, x1, y + row_h - 8), radius=12, fill=CARD_BG)
            self._small(p, name, x0 + 8, y + 6, 60, 84)
            tx = x0 + 82
            p.text((tx, y + 10), name, font="name", width=x1 - tx - 400)
            p.chip(tx, y + 38, word, colour)
            p.lines(tx, y + 68, line, "small", MUTED, x1 - tx - 130, 1)
            self._flag_buttons(p, x1 - 8, y + 8, name, flags)
            p.button((x1 - 100, y + 52, x1 - 10, y + 86), "Why?", why, style="ghost", font="label", icon="why")
            y += row_h

    def _weakest(self, p, x0, x1, top):
        res = self.result
        rows, flags = res.get("weakest") or [], res.get("flags") or {}
        if not rows:
            p.text((x0, top + 14), "Every card matters here.", font="title", fill=GREEN)
            return
        out = []
        for i, w in enumerate(rows):
            level = w.get("flexibility") or ("HIGH" if w.get("expendability", 0) >= 0.7 else "MEDIUM")
            word, colour = {"HIGH": ("Easy to cut", GREEN), "MEDIUM": ("Could go", YELLOW)}.get(level, ("Think first", MUTED))
            jobs = ", ".join(w["functions"][:3] or w["roles"][:3]) or "no clear job"
            out.append((w["name"], word, colour, f"Its job: {jobs}", set(flags.get(w["name"], [])), ("whycard", ("weakest", i))))
        self._card_rows(p, x0, x1, top, "Need room? Start here", out)

    def _reviewed(self):
        order = {"suggested cut": 0, "possible cut": 1, "pinned": 3}
        return sorted(self.result.get("cut_review") or [],
                      key=lambda v: (order.get(v["status"].split(" -")[0], 2), -v["cut_confidence"], v["name"]))

    def _review(self, p, x0, x1, top):
        out = []
        for i, v in enumerate(self._reviewed()):
            verdict = v.get("verdict") or v["status"]
            colour = RED if verdict.startswith("POSSIBLE") else GREEN if "core" in verdict or "protected" in verdict else TEXT
            jobs = ", ".join(v.get("functions", [])[:3] or v.get("roles", [])[:3]) or "no clear job"
            out.append((v["name"], verdict.split(" - ")[0].capitalize(), colour, f"Its job: {jobs}", set(v.get("flags") or []),
                        ("whycard", ("review", i))))
        self._card_rows(p, x0, x1, top, "What each card does here", out)

    def why_card(self, which):
        """Everything the check found out about one card."""
        kind, i = which
        if kind == "weakest":
            w = self.result["weakest"][i]
            name = w["name"]
            lines = ["## Why it could go"] + (w["reasons_to_cut"][:3] or ["Few other cards need it"])
            lines += ["## You would lose"] + ((w.get("losses") or [])[:2] + w["reasons_to_keep"][:2] or ["Nothing special"])
            lines += [f"Works with {w['links']} cards here, {w['strong']} of them closely."]
        else:
            v = self._reviewed()[i]
            name = v["name"]
            lines = ["## Why it could go"] + ([t for t, _ in v["evidence"][:3]] or ["No reason found"])
            lines += ["## Why it stays"] + ([t for t, w in v["protection"][:3] if w > 0] or ["Nothing special"])
            lines += ["## Its jobs", ", ".join(v.get("roles", [])[:3] + v.get("functions", [])[:3]) or "None found",
                      f"Works with your commander: {v.get('commander_synergy', 'none')}. Close links: {v.get('strong', 0)}, others: {v.get('moderate', 0)}."]
            lines += ["Part of: " + ", ".join(v["engines"][:3])] if v.get("engines") else []
        self.app.open_dialog(Dialog(name, lines))

    def _combos(self, p, x0, x1, top):
        combos = (self.result or {}).get("combos") or []
        y = top + 4
        if self.combo_state == "checking":
            p.text((x0, y), "Asking Commander Spellbook...", font="name", fill=YELLOW)
            return
        if isinstance(self.combo_state, str):
            p.text((x0, y), self.combo_state, font="body", fill=RED, width=x1 - x0)
            y += 32
        if not combos:
            p.text((x0, y), "Look for combos", font="title")
            p.text((x0, y + 38), "Your card list goes to Commander Spellbook, once. Nothing else is sent.", font="body", fill=MUTED)
            p.button((x0, y + 76, x0 + 220, y + 124), "Look up combos", "combos", style="primary", icon="combo")
            return
        for c in combos:
            if y > self.H - 40:
                break
            if c.get("error"):
                p.text((x0, y), c["error"], font="body", fill=RED)
                y += 28
                continue
            there = c["status"] == "in_deck"
            p.d.rounded_rectangle((x0, y, x1, y + 72), radius=12, fill=CARD_BG)
            bx = p.chip(x0 + 14, y + 10, "In your deck" if there else "One card away", GREEN if there else YELLOW)
            p.text((bx + 6, y + 10), c["name"], font="rowb", width=x1 - bx - 20)
            extra = "; ".join(c.get("produces") or [])
            if c.get("missing"):
                m = c["missing"][0]
                extra = f"Missing {m} ({c.get('missing_ownership', {}).get(m, {}).get('label', '?').lower()}). " + extra
            p.text((x0 + 14, y + 42), extra, font="body", fill=MUTED, width=x1 - x0 - 28)
            p.hit((x0, y, x1, y + 72), ("combo", c["url"]))
            y += 80
        p.hit((x0, self.H - 20, x1, self.H), "spellbook_site")

    # ---- input ----------------------------------------------------------------------------
    def click(self, x, y, hits):
        action = None
        for x0, y0, x1, y1, a in reversed(hits):
            if x0 <= x <= x1 and y0 <= y <= y1:
                action = a
                break
        self.open_dd = None
        if action is None:
            self.bump()
            return
        udb = self.app.userdb
        if action == "dd:deck":
            self.app.open_dialog(DeckPicker(self, lambda d: d and self.select_deck(d)))
        elif action == "dd:details":
            self.open_dd = "details"
        elif isinstance(action, tuple):
            kind, v = action
            if kind == "details":  # from the More list
                return self.click(0, 0, [(0, 0, 1, 1, (v, None) if v in ("addcard", "pickowned") else v)])
            if kind == "tab":
                self.tab, self.scroll = v, 0
            elif kind == "mode":
                udb.save_analysis_profile(self.deck_id, mode=v)
                self.check_stale()
            elif kind == "goal":
                udb.save_analysis_profile(self.deck_id, goal=v)
                advisor.save_state(udb, self.deck_id, down=None)
                self.coach.show = None
                self.coach.load()
                self.check_stale()
            elif kind == "budget":
                if v == "custom":
                    return self.custom_budget()
                udb.save_analysis_profile(self.deck_id, budget_usd=v)
                self.check_stale()
            elif kind in ("view", "viewid"):
                return self.view_card(v if kind == "viewid" else self.deck_printing(v))
            elif kind == "toggle":
                self.selected ^= {v}
            elif kind in ("pin", "unpin"):
                self.protect(v, kind == "pin")
            elif kind == "flag":
                self.set_flag(*v)
            elif kind == "findcut":
                self.find_cut(self.result["considered"][v]["name"])
            elif kind == "findcut_name":
                self.find_cut(v)
            elif kind == "addcard":
                self.add_card_dialog()
            elif kind == "pickowned":
                self.pick_owned_dialog()
            elif kind == "why":
                self.why_swap(v)
            elif kind == "whyplan":
                self.app.open_dialog(PlanDialog(self.result))
            elif kind == "whycard":
                self.why_card(v)
            elif kind == "links":
                sw = self.result["swaps"][v]
                self.app.open_dialog(InteractionsDialog(self, sw["into"], sw.get("in_links") or [], sw.get("in_links_total", 0),
                                                        sw["out"], sw.get("out_links") or []))
            elif kind == "clinks":
                c = self.result["considered"][v]
                self.app.open_dialog(InteractionsDialog(self, c["name"], c.get("links") or [], c.get("links_total", 0)))
            elif kind == "combo":
                webbrowser.open(v)
            elif kind == "screen_mode":
                self.mode, self.scroll = v, 0
            elif kind.startswith("c_"):
                self.coach.click(kind, v)
            elif kind.startswith("b_"):
                self.build.click(kind, v)
            elif kind == "fb":
                self.suggestion_feedback(*v)
            elif kind == "more":
                self.expanded.add(v)
            elif kind == "lowconf":
                self.show_low = not self.show_low
                self.scroll = 0
            elif kind == "explore_all":
                udb.save_analysis_profile(self.deck_id, mode="all")
                self.app.toast("Exploring All Cards - nothing is bought or changed", GREEN)
                self.run()
            elif kind == "community":
                self.fetch_community()
            elif kind == "whynot":
                self.why_not()
        elif action == "run":
            self.run()
        elif action == "tags":
            self.app.open_dialog(TagDialog(self))
        elif action == "edhrec":
            d = self.deck()
            names = [n for n in (d["commander"], d.get("partner")) if n]
            webbrowser.open(edhrec_url(names))
            self.app.toast("Opened EDHREC in your browser (for reference only)", GREEN)
        elif action == "spellbook_site":
            webbrowser.open("https://commanderspellbook.com")
        elif action == "combos":
            self.check_combos()
        elif action == "apply":
            self.confirm_apply()
        elif action == "undo":
            self.confirm_undo()
        self.bump()

    def wheel(self, delta):
        if self.mode == "build":
            self.build.wheel(delta)
            return self.bump()
        if self.mode == "coach":
            self.coach.wheel(delta)
            return self.bump()
        if self.tab in ("swaps", "consider", "review", "weakest"):
            self.scroll = max(0, self.scroll + (-1 if delta > 0 else 1))
            self.bump()

    def key(self, key):
        if key == 27 and self.open_dd:
            self.open_dd = None
        elif self.mode == "coach" and self.coach.typing is not None and key < 0x10000:
            self.coach.key(key)
        elif key in (0x210000, 0x260000):
            self.wheel(1)
        elif key in (0x220000, 0x280000):
            self.wheel(-1)
        else:
            return False
        self.bump()
        return True

    # ---- actions --------------------------------------------------------------------------

    def set_flag(self, name, flag, on):
        """Core card / Not important feedback for this deck (used by the next analysis)."""
        self.app.userdb.set_card_flag(self.deck_id, name, flag, on)
        res = self.result
        if res:
            flags = res.setdefault("flags", {})
            cur = set(flags.get(name, []))
            (cur.add if on else cur.discard)(flag)
            if on and flag in ("core", "not_important"):
                cur.discard("not_important" if flag == "core" else "core")
            flags[name] = sorted(cur)
            for v in res.get("cut_review") or []:
                if v["name"] == name:
                    v["flags"] = sorted(cur)
        label = {"core": "a core card", "not_important": "not important"}[flag]
        self.app.toast(f"{name} marked as {label} - Re-analyse to use it" if on else f"{name}: mark removed", GREEN)
        self.check_stale()
        self.bump()

    def search_names(self, text, limit=12):
        """Card names for the search box (the scanner's search when available)."""
        db = getattr(self.app, "db", None)
        if db is not None and hasattr(db, "search"):
            return db.search(text, limit)
        self.app.userdb.attach_cards_db()
        q = text.strip()
        rows = self.app.userdb.conn.execute(
            """SELECT name FROM scry.oracle_cards WHERE name LIKE ? ORDER BY name NOT LIKE ?, LENGTH(name), name
               LIMIT ?""", (f"%{q}%", f"{q}%", limit)).fetchall()
        return [r[0] for r in rows]

    def add_card_dialog(self, text="", problem=None):
        """'I want to add a card': search any card by name, then Find a cut for it."""
        if self.deck_id is None:
            return
        msg = ([problem] if problem else []) + ["Type the card's name (part of it is enough). The analyser then "
                                                "compares it against the deck and suggests what to cut."]

        def done(ok, t):
            name = (t or "").strip()
            if not ok or not name:
                return
            matches = self.search_names(name)
            exact = [m for m in matches if m.lower() == name.lower()]
            if exact or len(matches) == 1:
                return self.find_cut((exact or matches)[0])
            if not matches:
                return self.add_card_dialog(name, f'No card called "{name}" found.')
            self.app.open_dialog(Dialog("Which card?", kind="choice", options=[(m, m, "normal") for m in matches],
                                        buttons=[("Cancel", None, "normal")],
                                        on_done=lambda v, _t: v is not None and self.find_cut(v)))
        self.app.open_dialog(Dialog("I want to add a card", msg, kind="input", text=text, placeholder="Card name",
                                    buttons=[("Cancel", None, "normal"), ("Find a cut", True, "primary")],
                                    on_done=done))

    def pick_owned_dialog(self, text=""):
        """'Choose from my Collection': free copies you own (and, marked, copies used in other decks)."""
        if self.deck_id is None:
            return
        own = analyser.ownership_map(self.app.userdb, self.deck_id)
        in_deck = {r["card_name"] for r in self.store.deck_cards(self.deck_id)}

        def done(ok, t):
            if not ok:
                return
            q = (t or "").strip().lower()
            names = sorted(n for n, o in own.items() if n not in in_deck and q in n.lower())
            names.sort(key=lambda n: (own[n]["free"] <= 0, n))
            if not names:
                return self.app.toast(f'Nothing in your collection matches "{t}"', YELLOW)
            opts = [(n, n + ("" if own[n]["free"] > 0 else f"   (used in {', '.join(own[n]['used_in'][:1])})"),
                     "normal") for n in names[:14]]
            self.app.open_dialog(Dialog(f"Your cards matching \"{t}\"" if q else "Your cards", kind="choice",
                                        options=opts, buttons=[("Cancel", None, "normal")],
                                        on_done=lambda v, _t: v is not None and self.find_cut(v)))
        self.app.open_dialog(Dialog("Choose from my Collection", ["Search the cards you own (leave empty to list "
                                                                  "them A-Z). Cards free in your collection come first."],
                                    kind="input", text=text, placeholder="Card name (optional)",
                                    buttons=[("Cancel", None, "normal"), ("Search", True, "primary")], on_done=done))

    def suggestion_feedback(self, name, verdict):
        """GOOD IDEA: a small nudge for similar cards next time (never adds anything).
        NOT FOR THIS DECK: hidden now and never suggested for this deck again."""
        if self.deck_id is None:
            return
        self.app.userdb.set_suggestion_feedback(self.deck_id, name, verdict)
        self._fb_key = None
        if verdict == "not_for_deck":
            self.app.toast(f"{name} won't be suggested for this deck again", GREEN)
        elif verdict == "good":
            self.app.toast(f"Noted - similar cards get a small boost next time (nothing was added)", GREEN)
        self.bump()

    def why_not(self):
        """Debug (CARDSCAN_DEBUG_ANALYSER=1): why is a card (not) suggested for this deck?"""
        deck_id, settings, path = self.deck_id, self.settings(), self.app.userdb.path

        def ask(ok, text):
            name = (text or "").strip()
            if not ok or not name:
                return

            def work():
                import recommend
                db = UserDB(path)
                try:
                    w = recommend.why_not(db, DeckStore(db), deck_id, settings, name)
                    lines = ([f"Recommended: {w['tier']}"] + w["why"][:4]) if w["recommended"] else                         [f"Not suggested: {w['reason']}"]
                    if w.get("signals"):
                        lines.append(", ".join(f"{k} {v}" for k, v in w["signals"].items()))
                except Exception as e:  # noqa: BLE001
                    lines = [f"Couldn't check: {e}"]
                finally:
                    db.close()
                self.app.open_dialog(Dialog(f"Why (not) {name}?", lines, buttons=[("OK", True, "primary")]))
                self.bump()
            threading.Thread(target=work, daemon=True).start()
        self.app.open_dialog(Dialog("Why not? (debug)", "Card name", kind="input", text="",
                                    buttons=[("Cancel", None, "normal"), ("Check", True, "primary")], on_done=ask))

    def fetch_community(self):
        """Optional: ask Recommander (documented public API) once for this commander + deck and
        cache it; the next analysis uses it as a small, labelled signal. Explicit action only."""
        if self.deck_id is None or self.community_state == "fetching":
            return
        rows = self.store.deck_cards(self.deck_id)
        commanders = [r["card_name"] for r in rows if r["role"] in ("commander", "partner")]
        cards = [r["card_name"] for r in rows if r["role"] == "main"]
        if not commanders:
            return self.app.toast("This deck has no commander yet", YELLOW)

        def done(ok, _t):
            if not ok:
                return
            self.community_state = "fetching"
            oids = [r.get("oracle_id") for r in rows if r["role"] in ("commander", "partner")]

            def work():
                import community
                try:
                    n, how = community.RecommanderClient().fetch(community.commander_key(oids), commanders, cards)
                    self.app.toast(f"Community ideas: {n} cards ({'already cached' if how == 'cached' else 'saved'}) "
                                   "- Re-analyse to use them", GREEN)
                except Exception as e:  # noqa: BLE001
                    self.app.toast(f"Couldn't get community ideas: {e}", RED)
                finally:
                    self.community_state = None
                    self.bump()
            threading.Thread(target=work, daemon=True).start()
        self.app.open_dialog(Dialog(
            "Get community ideas?",
            ["Sends this deck's commander and card list ONCE to Recommander (recommander.cards), a free public "
             "recommendation service, and keeps the answer on this computer.",
             "It is only a small extra signal: a card still has to fill a real need in YOUR deck to be suggested. "
             "Data: Recommander - personal use."],
            buttons=[("Cancel", False, "normal"), ("Ask once", True, "primary")], on_done=done))

    def find_cut(self, name):
        """'If this card goes in, what is the safest card to take out?' - in the background."""
        if self.finding or self.deck_id is None:
            return
        self.finding = name
        deck_id, settings, path = self.deck_id, self.settings(), self.app.userdb.path

        def work():
            db = None
            try:
                db = UserDB(path)
                self._found = analyser.find_cuts_for(db, DeckStore(db), deck_id, settings, name)
            except Exception as e:  # noqa: BLE001
                self._found = str(e)
            finally:
                if db is not None:
                    db.close()
                self.bump()
        threading.Thread(target=work, daemon=True).start()
        self.bump()

    def protect(self, name, on=True):
        """'Never cut' / 'Unprotect' a card in this deck."""
        self.app.userdb.protect_card(self.deck_id, name, on)
        res = self.result
        if res:
            if on:
                keep = {res["swaps"][i]["out"] for i in self.selected}
                res["swaps"] = [s for s in res["swaps"] if s["out"] != name]
                self.selected = {i for i, s in enumerate(res["swaps"]) if s["out"] in keep}
            prot = set(res.get("protected") or [])
            (prot.add if on else prot.discard)(name)
            res["protected"] = sorted(prot)
            for v in res.get("cut_review") or []:
                if v["name"] == name:
                    v["status"] = "pinned" if on else "unprotected - analyse again to re-check it"
                    v["verdict"] = "KEEP - you protected it" if on else "unprotected - Re-analyse to re-check it"
            flags = res.setdefault("flags", {})
            cur = set(flags.get(name, []))
            (cur.add if on else cur.discard)("never_cut")
            flags[name] = sorted(cur)
        self.check_stale()
        self.app.toast(f"{name} will never be suggested as a cut" if on else f"{name} is no longer protected", GREEN)
        if getattr(self.app, "decks_screen", None) is not None:
            self.app.decks_screen.bump()
        self.bump()

    def custom_budget(self):
        cur, rate = display_currency(self.app.settings)

        def done(ok, text):
            if not ok:
                return
            try:
                amount = float(text.replace(",", ".").strip().lstrip("R$"))
            except ValueError:
                return self.app.toast("That isn't an amount", RED)
            self.app.userdb.save_analysis_profile(self.deck_id, budget_usd=amount / rate if cur == "ZAR" else amount)
            self.check_stale()
            self.bump()
        self.app.open_dialog(Dialog("Upgrade budget", [f"Total you'd spend on the whole package, in {cur}."],
                                    kind="input", numeric=True, buttons=[("Cancel", None, "normal"),
                                                                         ("Save", True, "primary")], on_done=done))

    def check_combos(self):
        if self.result is None:
            return self.app.toast("Analyse the deck first", YELLOW)
        if self.combo_state == "checking":
            return
        self.combo_state, self.tab = "checking", "combos"
        rows = self.store.deck_cards(self.deck_id)
        commanders = [r["card_name"] for r in rows if r["role"] in ("commander", "partner")]
        oids = [r.get("oracle_id") for r in rows if r["role"] in ("commander", "partner")]
        cards = [r["card_name"] for r in rows if r["role"] == "main"]
        path, deck_id = self.app.userdb.path, self.deck_id

        def work():
            db = None
            try:
                combos = CommanderSpellbookProvider().combos(commanders, cards)
                db = UserDB(path)
                analyser.annotate_combos(db, deck_id, combos)
                try:  # remember one-card-away combo pieces as (small) evidence for Consider
                    import community
                    community.save_combos(community.commander_key(oids), combos)
                except Exception:  # noqa: BLE001 - the cache is optional
                    pass
                self.result["combos"] = combos
                self.combo_state = None
            except Exception as e:  # noqa: BLE001
                self.combo_state = f"Couldn't reach Commander Spellbook: {e}"
            finally:
                if db is not None:
                    db.close()
                self.bump()
        threading.Thread(target=work, daemon=True).start()

    def confirm_single_swap(self, out, into):
        """'Swap this' from Find a card to replace - confirmed first, snapshotted, undoable."""
        def done(ok, _t):
            if not ok:
                return
            try:
                analyser.apply_swaps(self.app.userdb, self.store, self.deck_id, [dict(out=out, into=into)])
            except (UserDBError, ValueError) as e:
                return self.app.toast(f"Nothing changed: {e}", RED)
            self.app.toast(f"Swapped {out} -> {into} (Undo last change puts it back)", GREEN)
            self.after_change()
        self.app.open_dialog(Dialog(f"Swap {out} for {into}?",
                                    [f"OUT: {out}", f"IN: {into}",
                                     "A snapshot of the deck is saved first - Undo last change puts it back."],
                                    buttons=[("Cancel", None, "normal"), ("Swap", True, "primary")], on_done=done))

    def confirm_apply(self):
        if self.stale:
            return self.app.toast("This analysis is out of date - press Re-analyse Deck first", YELLOW)
        chosen = [s for i, s in enumerate(self.result["swaps"]) if i in self.selected]
        if not chosen:
            return
        lines = ["OUT: " + ", ".join(s["out"] for s in chosen), "IN: " + ", ".join(s["into"] for s in chosen),
                 "A snapshot of the deck is saved first - Undo last change puts it back."]
        buy = [s["into"] for s in chosen if s["ownership"]["status"] != "available"]
        if buy:
            lines.append(f"{len(buy)} of these you don't have a free copy of - they go in the deck as 'not owned'.")

        def done(ok, _t):
            if not ok:
                return
            try:
                analyser.apply_swaps(self.app.userdb, self.store, self.deck_id, chosen, self.analysis_id)
            except (UserDBError, ValueError) as e:
                return self.app.toast(f"Nothing changed: {e}", RED)
            self.app.toast(f"Applied {len(chosen)} changes to {self.deck()['name']}", GREEN)
            self.after_change()
        self.app.open_dialog(Dialog(f"Apply {len(chosen)} changes?", lines,
                                    buttons=[("Cancel", None, "normal"), ("Apply", True, "primary")], on_done=done))

    def confirm_undo(self):
        confirm_undo(self.app, self.store, self.deck_id, self.after_change)

    def after_change(self):
        self.decks = self.store.deck_list()
        self.check_stale()
        self.coach.load()
        if getattr(self.app, "decks_screen", None) is not None:
            self.app.decks_screen.refresh()
        if getattr(self.app, "collection_screen", None) is not None:
            self.app.collection_screen.refresh()
        self.bump()


class PlanDialog(Dialog):
    """Why? on the Overview: everything the check worked out about the plan."""

    def __init__(self, res):
        cp, conf, comp = res.get("commander_profile") or {}, res.get("confidence") or {}, res["composition"]
        lines = ["## What the commander does", ", ".join(m["label"] for m in cp.get("mechanics") or []) or "Not clear"]
        lines += ["Step by step: " + ", then ".join(cp["chain"])] if cp.get("chain") else []
        if res.get("engines"):
            lines += ["## Groups that work together", ", ".join(f"{e.replace(' engine', '')} ({v['size']} cards)" for e, v in list(res["engines"].items())[:5])]
        if conf:
            lines += ["## How sure is this?", f"{conf['overall'].capitalize()}. It understood {conf['understood']} of {conf['total']} cards."] + conf.get("reasons", [])[:2]
        if comp["pips"]:
            lines += ["## Colours in the costs", ", ".join(f"{c} {v:g}" for c, v in comp["pips"].items())]
        why = [f"{role}: {'; '.join(t['why'])}" for role, t in (res.get("targets") or {}).items() if t.get("why")]
        lines += ["## Why these amounts"] + why[:3] if why else []
        lines += ["Never cut: " + ", ".join(res["protected"])] if res.get("protected") else []
        super().__init__("The plan", lines)


class TagDialog(Dialog):
    """Pick the deck's goals (strategy tags) - or go back to the detected ones."""

    def __init__(self, screen):
        super().__init__("What is this deck trying to do?")
        self.screen = screen
        prof = screen.profile()
        det = ((screen.result or {}).get("detected") or {})
        self.tags = set(prof["tags"] or det.get("primary", []))
        self.detected = det.get("primary", []) + det.get("secondary", [])

    def draw(self, canvas_bgr):
        p, W, H = over(canvas_bgr)
        bw, bh = 760, 440
        x0, y0 = (W - bw) // 2, (H - bh) // 2
        p.d.rounded_rectangle((x0, y0, x0 + bw, y0 + bh), radius=16, fill=CARD_BG, outline=BUTTON_HI)
        p.text((x0 + 24, y0 + 20), self.title, font="title")
        x, y = x0 + 24, y0 + 72
        for t in strategy.THEME_NAMES:
            w = p.f["button"].getlength(t) + 30
            if x + w > x0 + bw - 24:
                x, y = x0 + 24, y + 50
            p.button((x, y, x + w, y + 42), t, ("tag", t), style="primary" if t in self.tags else "normal")
            x += w + 8
        by = y0 + bh - 66
        p.button((x0 + 24, by, x0 + 230, by + 46), "Choose for me", ("btn", "detected"), icon="search")
        p.button((x0 + bw - 24 - 120, by, x0 + bw - 24, by + 46), "Save", ("btn", "save"), style="primary", icon="yes")
        p.button((x0 + bw - 24 - 250, by, x0 + bw - 24 - 130, by + 46), "Cancel", ("btn", None))
        self.hits = p.hits
        return p.to_bgr()

    def click(self, x, y):
        for x0, y0, x1, y1, a in self.hits:
            if x0 <= x <= x1 and y0 <= y <= y1 and a:
                if a[0] == "tag":
                    self.tags ^= {a[1]}
                elif a[0] == "btn":
                    self.finish(a[1])
                return

    def key(self, key):
        if key == 27:
            self.finish(None)
        elif key == 13:
            self.finish("save")

    def finish(self, value):
        self.done = True
        sc = self.screen
        if value == "save":
            sc.app.userdb.save_analysis_profile(sc.deck_id, tags=sorted(self.tags) or None)
        elif value == "detected":
            sc.app.userdb.save_analysis_profile(sc.deck_id, tags=None)
        if value:
            sc.check_stale()
            sc.bump()


class InteractionsDialog(Dialog):
    """The evidence behind "Works with": each linked card as a picture, and why."""

    def __init__(self, screen, name, links, total, other=None, other_links=()):
        super().__init__(f"{name} works with {total} card{'s' if total != 1 else ''} here")
        self.screen, self.links = screen, list(links)
        self.other, self.other_links = other, list(other_links)

    def draw(self, canvas_bgr):
        p, W, H = over(canvas_bgr)
        x0, y0, x1, y1 = 60, 20, W - 60, H - 20
        p.d.rounded_rectangle((x0, y0, x1, y1), radius=16, fill=CARD_BG, outline=BUTTON_HI)
        p.text((x0 + 24, y0 + 18), self.title, font="title", width=x1 - x0 - 110)
        p.button((x1 - 60, y0 + 12, x1 - 16, y0 + 56), "", ("btn", None), icon="no")
        cols, y = 8, y0 + 74
        gap = (x1 - x0 - 36) / cols
        w = gap - 14
        h = min(CARD_MAX, w * 88 / 63, (y1 - y) / 2 - 62)
        w = h * 63 / 88
        shown = self.links[:cols * 2]
        for i, link in enumerate(shown):
            x, yy = x0 + 24 + i % cols * gap, y + i // cols * (h + 62)
            self.screen._small(p, link["card"], x, yy, w, h)
            if link.get("strength") == "strong":
                p.icon(x + w - 14, yy + 14, "star", 18, GREEN)
            p.lines(x, yy + h + 6, link["why"].split(" - ")[-1], "small", width=gap - 8, most=2, step=19)
        if not shown:
            p.text((x0 + 24, y), "Nothing found.", font="body", fill=MUTED)
        if self.other is not None:
            names = ", ".join(link["card"] for link in self.other_links[:4]) or "nothing here"
            p.text((x0 + 24, y1 - 22), f"{self.other} works with {names}", font="body", fill=MUTED, anchor="lm", width=x1 - x0 - 48)
        self.hits = [a for a in p.hits if a[4][0] == "btn"]
        return p.to_bgr()

    def click(self, x, y):
        for x0, y0, x1, y1, a in self.hits:
            if x0 <= x <= x1 and y0 <= y <= y1:
                self.done = True

    def key(self, key):
        if key in (27, 13):
            self.done = True


class FindCutDialog(Dialog):
    """'Find a cut for this card': the best cuts for one new card (deck before vs after each
    swap), each with why, what improves, what you lose and the net effect - or an honest
    'No safe cut found' with the reasons."""

    def __init__(self, screen, found):
        super().__init__(f"What goes out for {found['into']}?")
        self.screen, self.found, self.open = screen, found, 0  # open: the choice whose reasons show
        self.scroll = 0

    def draw(self, canvas_bgr):
        p, W, H = over(canvas_bgr)
        x0, y0, x1, y1 = 60, 16, W - 60, H - 16
        p.d.rounded_rectangle((x0, y0, x1, y1), radius=16, fill=CARD_BG, outline=BUTTON_HI)
        f, sc = self.found, self.screen
        p.text((x0 + 24, y0 + 18), self.title, font="title", width=x1 - x0 - 110)
        p.button((x1 - 60, y0 + 12, x1 - 16, y0 + 56), "", ("btn", None), icon="no")
        y = y0 + 62
        for line in (f.get("notes") or [])[:1]:
            p.text((x0 + 24, y - 6), line, font="body", fill=YELLOW, width=x1 - x0 - 48)
            y += 24
        opts = f.get("options") or []
        if not opts:
            p.text((x0 + 24, y + 10), f.get("verdict") or "No safe cut found.", font="name")
            y += 48
            for line in (f.get("reasons") or [])[:4]:
                y = p.lines(x0 + 24, y, line, "body", MUTED, x1 - x0 - 48, 2) + 6
            p.text((x0 + 24, y + 10), "Your other cards do more here. You can still swap one yourself.", font="body", width=x1 - x0 - 48)
        self.scroll = max(0, min(self.scroll, len(opts) - 3))
        self.open = min(self.open, max(0, len(opts) - 1))
        w, h = (x1 - x0 - 48 - 24) / 3, SWAP_H - 12
        for n, k in enumerate(range(self.scroll, min(len(opts), self.scroll + 3))):
            o = opts[k]
            words = ((o.get("why_out") or o.get("why_cut") or [""])[0])
            swap_tile(p, sc._small, x0 + 24 + n * (w + 12), y, w, h, o["out"], f["into"], words, k == self.open,
                      [("Swap", None if sc.stale else ("swap", k), "disabled" if sc.stale else "primary", "swap"),
                       ("Keep", ("pin", k), "normal", "shield"), ("Why?", ("why", k), "ghost", None)],
                      ("Best choice", GREEN) if k == 0 else None)
        if opts:  # the reasons for the choice with the green edge
            o, y = opts[self.open], y + h + 16
            p.text((x0 + 24, y), f"{o['out']} for {f['into']}", font="name", fill=YELLOW, width=x1 - x0 - 48)
            y, half = y + 32, (x1 - x0 - 48) / 2
            for i, (head, lines, colour) in enumerate((("You gain", o.get("gains"), GREEN), ("You lose", o.get("losses") or ["Nothing we can measure"], RED),
                                                       ("Why add it", o.get("why_in") or f.get("why_in"), TEXT), ("All in all", [o.get("net") or ""], TEXT))):
                x, yy = x0 + 24 + i % 2 * half, y + i // 2 * 78
                if yy + 60 > y1:
                    break
                p.text((x, yy), head, font="rowb", fill=colour)
                p.lines(x, yy + 24, ". ".join(str(t).lstrip("+- ") for t in (lines or [])[:2]), "small", width=half - 24, most=2, step=20)
        if len(opts) > 3:
            p.text((x1 - 80, y0 + 36), f"{len(opts)} choices, scroll", font="body", fill=MUTED, anchor="rm")
        self.hits = p.hits
        return p.to_bgr()

    def wheel(self, delta):
        self.scroll = max(0, self.scroll + (-1 if delta > 0 else 1))

    def click(self, x, y):
        for x0, y0, x1, y1, a in self.hits:
            if not (x0 <= x <= x1 and y0 <= y <= y1 and a):
                continue
            kind, v = a
            sc = self.screen
            if kind == "btn":
                self.done = True
            elif kind == "view":
                self.done = True
                sc.view_card(sc.deck_printing(v))
            elif kind == "why":
                self.open = v
            elif kind == "pin":
                self.open = 0
                sc.protect(self.found["options"][v]["out"], True)
                self.found["options"].pop(v)
            elif kind == "swap":
                o = self.found["options"][v]
                self.done = True
                sc.confirm_single_swap(o["out"], self.found["into"])
            return

    def key(self, key):
        if key == 27:
            self.done = True
