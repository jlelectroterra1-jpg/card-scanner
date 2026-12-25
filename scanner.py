"""Webcam MTG card scanner.

    python scanner.py            (use --camera 1 to pick another webcam)

Drag a box on the video where your cards will land, then flip cards through it.
Keys are listed at the bottom of the window.
"""
import argparse
import csv
import json
import os
import queue
import subprocess
import sys
import threading
import time
import unicodedata
from datetime import datetime

import cv2
import numpy as np

from carddb import DB_PATH, CardDB
from currency import display_currency, money as format_money, parse_rate
from deckscan import CommanderPickTarget, DeckScanTarget, SessionTarget
from panel import BG, Panel, Zoom, fit_picture, px
from ui import NAV_BG
from printmatch import IMG_DIR
from recognizer import Recognizer, looks_empty

HERE = os.path.dirname(os.path.abspath(__file__))
SETTINGS_PATH = os.path.join(HERE, "data", "settings.json")
SESSION_PATH = os.path.join(HERE, "data", "session.json")
EXPORT_DIR = os.path.join(HERE, "exports")
BACKGROUND_DIR = os.path.join(HERE, "data", "backgrounds")  # learned empty-box photos, one per camera
USER_DB_PATH = os.path.join(HERE, "data", "user.db")  # permanent collection/deck database (userdb.py)
DECK_SCAN_PATH = os.path.join(HERE, "data", "deck_scan.json")  # unfinished Scan Deck session

VIEW_W, VIEW_H = 960, 540  # camera preview size on screen
PANEL_W = 440
FOOTER_H = 70
POP_W, POP_H = 394, 550  # the readable card picture beside the mouse
POP_DELAY = 0.25         # seconds the mouse rests first, so moving across a list doesn't flash cards
WIN = "Card Scanner"
NAV_H = 52  # tab bar across the top: Scanner | Collection | Decks | Analyse
TABS = [("scanner", "Scanner"), ("collection", "Collection"), ("decks", "Decks"), ("analyse", "Analyse"),
        ("brackets", "Brackets")]
F_KEYS = {0x700000: "scanner", 0x710000: "collection", 0x720000: "decks", 0x730000: "analyse",
          0x740000: "brackets"}  # F1-F5
UP_KEY, DOWN_KEY = 0x260000, 0x280000  # arrow keys from cv2.waitKeyEx on Windows
MIN_ZONE_H = 200  # scan box smaller than this (camera pixels) = card too small to recognise

# Scan trigger tuning (on a 96-px-wide grey thumbnail of the scan zone).
PRESENT_FRAC = 0.20   # this share of the zone must differ from the empty desk
# ONE PHYSICAL PRESENTATION = ONE SCAN. After a card is processed (added, rejected as a deck
# duplicate, sent to review, or failed) the scanner is LOCKED on it. It only unlocks when the
# box shows the empty background again (card removed) or, once things are still, the picture
# model's fingerprint of the box is clearly a different card (next card dropped on top).
# Hands, glare, lighting and small shifts never unlock it. Calibrated on real scans: the same
# card (incl. 21 real accidental re-scans, shifts, light, glare, blur) <= 0.31; different
# cards stacked on top >= 0.455.
NEW_CARD_DIST = 0.40  # fingerprint distance (1 - cosine) above which it's a different card
NEW_CARD_THUMB = 1.9  # same, for the colour-thumbnail fallback when the picture model is missing
LIST_OLD_DAYS, ASK_AGAIN_DAYS = 30, 7  # remind you to update the card list, and how long Later lasts
EMPTY_FRAMES = 2      # frames of empty background needed to count the card as removed
STILL_LEVEL = 4.0     # mean pixel change between frames below this = not moving
STILL_FRAMES = 4      # ~0.13 s at 30 fps

GREEN, YELLOW, RED, WHITE, GREY = (80, 200, 80), (0, 210, 255), (60, 60, 230), (240, 240, 240), (150, 150, 150)
def ascii_text(s):
    return unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode()


def load_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def save_json(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".part", "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1)
    os.replace(path + ".part", path)


DEBUG_DIR = os.path.join(HERE, "data", "debug")


def save_debug(zone_img, card_img, res):
    """Keep what each scan saw (last 200), so recognition can be tuned on real cards."""
    try:
        os.makedirs(DEBUG_DIR, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")[:-3]
        cv2.imwrite(os.path.join(DEBUG_DIR, f"{stamp}_zone.jpg"), zone_img)
        cv2.imwrite(os.path.join(DEBUG_DIR, f"{stamp}_card.jpg"), res.get("card", card_img))
        top = (res.get("printings") or [{}])[0]
        info = dict(name_text=res.get("name_text"), how=res.get("how"), confident=res.get("confident"),
                    candidates=res.get("candidates", [])[:5], secs=round(res.get("secs", 0), 2),
                    added=top.get("name") if res.get("confident") else None,
                    card_confidence=res.get("card_confidence"),
                    printing=dict(res.get("printing") or {}, selected=f"{top.get('set_code', '')} #{top.get('collector_number', '')}")
                    if res.get("printing") else None)
        with open(os.path.join(DEBUG_DIR, f"{stamp}.json"), "w", encoding="utf-8") as f:
            json.dump(info, f, indent=1)
        files = sorted(os.listdir(DEBUG_DIR))
        for old in files[:-600]:
            os.remove(os.path.join(DEBUG_DIR, old))
    except OSError:
        pass


def beep(ok=True):
    """ok=True: one high beep (added). False: two low beeps (not sure / failed).
    "dup": one short mid beep (duplicate ignored in Scan Deck mode). Silent under the test
    runner (or with CARDSCAN_MUTE=1) - the app itself never imports unittest."""
    if os.environ.get("CARDSCAN_MUTE") or "unittest" in sys.modules:
        return

    def run():
        try:
            import winsound
            if ok == "dup":
                winsound.Beep(900, 60)
            elif ok:
                winsound.Beep(1400, 80)
            else:
                winsound.Beep(600, 120)
                winsound.Beep(600, 120)
        except (ImportError, RuntimeError):
            pass
    threading.Thread(target=run, daemon=True).start()


def price_of(card, finish):
    key = {"foil": "usd_foil", "etched": "usd_etched"}.get(finish, "usd")
    try:
        return float(card.get(key) or card.get("usd") or 0)
    except ValueError:
        return 0.0


class Scanner:
    def __init__(self, args):
        print("Loading card database...")
        self.db = CardDB()
        print("Loading text reader...")
        print("Loading picture recognition...")
        from visual import load_index
        vis = load_index()
        if vis is None:
            print("No picture index yet (run build_visual_index.py) - reading names only.")
        else:
            print(f"  using {type(vis).__name__}")
        self.rec = Recognizer(self.db, vis)
        self.settings = load_json(SETTINGS_PATH, {})
        if args.camera is not None:
            self.settings["camera"] = args.camera
        # Recognised cards go to the active scan target (deckscan.py): the normal scan list,
        # a deck being scanned, or a commander being picked.
        self.normal_target = SessionTarget(SESSION_PATH)
        self.target = self.normal_target
        self.cap = None
        self.open_camera(self.settings.get("camera", 0))

        self.zone = self.settings.get("zone")  # [x0, y0, x1, y1] in camera pixels
        self.bg_menu = False
        self.load_background()  # the learned empty box for this camera + box, if saved earlier
        self.drag = None
        self.prev_small = None
        self.still = 0
        # Physical-presentation lock (see NEW_CARD_DIST): locked on the card last processed.
        self.locked, self.lock_fp, self.lock_kind = False, None, None
        self.lock_checked, self.empty_frames = True, 0
        # Automatic scanning always starts OFF (never saved): nothing is scanned while you
        # set up the camera. Start Scan / P turns it on; SPACE still scans one card any time.
        self.auto_scan = False
        self.busy = False
        self.review = None  # recognition result waiting for the user to choose
        self.typing = None  # {"kind": "search" | "lock", "text", "matches", "sel"} while typing in the window
        self.status, self.status_color = "", WHITE
        self.results = queue.Queue()
        self.last_frame = None
        self.new_list_pressed = 0.0
        self.thumb_cache = {}
        self.body_h = VIEW_H + FOOTER_H  # below the tabs, in design pixels (more in a tall window)
        self.panel = Panel(PANEL_W, self.body_h)
        self.panel_buttons = []
        self.tab = "scanner"
        self.updating = False       # "Update now" was pressed: close, update the card list, open again
        self.looked, self.data_seen = 0, None  # see changed_elsewhere
        self.dialog = None          # pop-up (ui.Dialog) shown over everything
        self._toast = None
        self.collection_screen = None
        self._screen_hits = []
        self._nav_hits = []
        self.mouse, self._cursor = (-1, -1), None
        self._pop = dict(card=None)  # the card picture under the mouse: since when, its viewer, sized image
        self._footer = (None, None)
        self._window = None  # the window's real size, once it is open
        # Permanent collection/deck database (not used by the scanner screen yet). A
        # problem with it must never stop scanning, so failures are only reported.
        self.userdb = None
        try:
            from userdb import UserDB
            self.userdb = UserDB(USER_DB_PATH)
        except Exception as e:  # noqa: BLE001
            print(f"Couldn't open the collection database (data/user.db): {e}")
        self.deck_store = self.decks_screen = self.analyse_screen = self.brackets_screen = None
        self._pending = None
        self._deck_stats = (None, None)
        if self.userdb is not None:
            try:
                from decks import DeckStore
                self.deck_store = DeckStore(self.userdb)
                self._pending = DeckScanTarget.load(DECK_SCAN_PATH)
                self.offer_resume()
            except Exception as e:  # noqa: BLE001
                print(f"Decks unavailable: {e}")

    # The current scan list: the normal session, or the deck being scanned.
    @property
    def entries(self):
        return self.target.entries

    @entries.setter
    def entries(self, value):
        self.target.entries = value

    # ---- app services (dialogs, messages, currency) ------------------------

    def money(self, usd):
        return format_money(usd, self.settings)

    def toast(self, text, colour=None):
        self._toast = (text, colour or (88, 200, 120), time.time())
        self.set_status(text, GREEN)

    def toast_text(self):
        if self._toast and time.time() - self._toast[2] < 4:
            return self._toast[:2]
        return None

    def open_dialog(self, dialog):
        self.dialog = dialog

    @staticmethod
    def export_dir():
        return EXPORT_DIR

    @staticmethod
    def ask_open_file(title, filetypes):
        """Windows' own Open dialog (the only non-OpenCV window in the app)."""
        try:
            import tkinter
            from tkinter import filedialog
            root = tkinter.Tk()
            root.withdraw()
            root.attributes("-topmost", True)
            path = filedialog.askopenfilename(title=title, filetypes=filetypes)
            root.destroy()
            return path or None
        except Exception:  # noqa: BLE001
            return None

    @staticmethod
    def ask_save_file(title, initial_path, filetypes):
        """Windows' own Save As dialog (it asks before replacing a file)."""
        try:
            import tkinter
            from tkinter import filedialog
            root = tkinter.Tk()
            root.withdraw()
            root.attributes("-topmost", True)
            path = filedialog.asksaveasfilename(title=title, initialdir=os.path.dirname(initial_path),
                                                initialfile=os.path.basename(initial_path), filetypes=filetypes,
                                                defaultextension=".docx")
            root.destroy()
            return path or None
        except Exception:  # noqa: BLE001
            return None

    def set_currency(self, cur):
        if cur == "ZAR" and not self.settings.get("usd_zar"):
            return self.edit_rate(then_currency="ZAR")
        self.settings["currency"] = cur
        save_json(SETTINGS_PATH, self.settings)

    def edit_rate(self, then_currency=None):
        from ui import Dialog

        def done(ok, text):
            if not ok:
                return
            try:
                self.settings["usd_zar"] = parse_rate(text)
            except ValueError:
                self.toast("That isn't a usable rate - e.g. 17.25", RED)
                return
            if then_currency:
                self.settings["currency"] = then_currency
            save_json(SETTINGS_PATH, self.settings)
            self.toast(f"1 USD = R{self.settings['usd_zar']:.2f}")
        rate = self.settings.get("usd_zar")
        self.open_dialog(Dialog("Exchange rate", ["How many Rand is 1 US dollar?",
                                                  "Prices are stored in USD; this only changes what's shown."],
                                kind="input", numeric=True, text=f"{rate:.2f}" if rate else "", placeholder="e.g. 17.25",
                                buttons=[("Cancel", None, "normal"), ("Save", True, "primary")], on_done=done))

    # ---- scanned cards -> permanent collection ------------------------------

    def destination_id(self):
        if self.userdb is None:
            return None
        ids = {c["id"] for c in self.userdb.collections()}
        cid = self.settings.get("destination_collection_id")
        return cid if cid in ids else self.userdb.default_collection_id()

    def destination_name(self):
        cid = self.destination_id()
        return next((c["name"] for c in self.userdb.collections() if c["id"] == cid), "Main Collection")

    def pending_entries(self):
        return [e for e in self.normal_target.entries if not e.get("in_collection") and not e.get("skipped")]

    # ---- "do I already have this?" -------------------------------------------------

    def have_info(self, name):
        """What the last scanned loose card is to you: 'new' (you own none), 'spare' (you own a
        copy that's in no deck, so this is probably it) or 'copy' (every copy you own is in a
        deck, or was already matched to a card on this list, so this one is extra)."""
        h = self.userdb.holdings(name)
        same = [e for e in self.entries if (self.db.by_id(e["id"]) or {}).get("name") == name]
        matched = sum(1 for e in same if e.get("in_collection") or (e.get("have") or {}).get("kind") == "spare")
        left = h["spare"] - matched
        kind = "new" if not h["owned"] else "spare" if left > 0 else "copy"
        parts = [f"{left} spare"] if left > 0 else []
        parts += [f"{n} in {deck}" for deck, n in h["decks"]]
        if h["spare"] and left <= 0:
            parts.append(f"{h['spare']} already scanned")
        if not h["owned"] and same:
            parts = ["another one is on this list"]
        return dict(kind=kind, text=", ".join(parts), ids=h["ids"])

    @staticmethod
    def have_text(e):
        """(kind, words) for the label on a scanned card, or None (deck scans, older lists)."""
        have = e.get("have")
        if not have:
            return None
        text = have["text"] or "not in your Collection yet"
        if have["kind"] == "spare" and e["id"] not in have["ids"] and not e.get("printing_uncertain"):
            text += " (another version)"
        return have["kind"], text

    def skipped(self):
        return [e for e in self.normal_target.entries if e.get("skipped")]

    def unskip(self, e):
        """It really is an extra copy: put it on the list after all."""
        e.pop("skipped", None)
        e["have"]["kind"] = "copy"
        self.normal_target.save()
        self.set_status(f"+ {ascii_text((self.db.by_id(e['id']) or {}).get('name', '?'))}", GREEN)

    def toggle_skip(self):
        on = not self.settings.get("skip_owned")
        self.settings["skip_owned"] = on
        save_json(SETTINGS_PATH, self.settings)
        self.set_status("Cards you already have a spare copy of are skipped" if on else "Every card you scan is added", WHITE)

    def choose_destination(self):
        from ui import Dialog
        cols = self.userdb.collections()
        if len(cols) < 2:
            return

        def done(v, _t):
            if v is not None:
                self.settings["destination_collection_id"] = v
                save_json(SETTINGS_PATH, self.settings)
        self.open_dialog(Dialog("Add scanned cards to...", kind="choice", buttons=[("Cancel", None, "normal")],
                                options=[(c["id"], c["name"], "selected" if c["id"] == self.destination_id() else "normal")
                                         for c in cols], on_done=done))

    def add_to_collection(self):
        """Put the scanned cards (not yet added) into the destination collection, in one
        transaction; then offer to clear the scan list (never cleared silently)."""
        from ui import Dialog
        if self.userdb is None:
            self.set_status("The collection database isn't available", RED)
            return
        if self.target is not self.normal_target:
            self.set_status("Finish or pause the deck scan first", YELLOW)
            return
        pending = self.pending_entries()
        if not pending:
            self.set_status("Nothing new to add - every scanned card is already in your collection", GREY)
            return
        skipped = len(self.skipped())
        cid, name = self.destination_id(), self.destination_name()
        try:
            n = self.userdb.import_session(pending, self.db.by_id, cid, mark=True)
        except Exception as e:  # noqa: BLE001 - nothing was written (one transaction)
            self.set_status(f"Couldn't add the cards - nothing was changed: {e}", RED)
            return
        self.save_session()
        if self.collection_screen is not None:
            self.collection_screen.refresh()
        beep(True)
        msg = f"{n} card{'s' if n != 1 else ''} added to {name}"
        unsure = sum(1 for e in pending if e.get("printing_uncertain"))
        if unsure:
            msg += f" ({unsure} with printing unconfirmed - noted on the card)"
        if skipped:
            msg += f", {skipped} skipped (you have {'them' if skipped != 1 else 'it'})"
        self.set_status(msg, GREEN)

        def done(clear, _t):
            if clear:
                if self.entries:
                    self.export(open_folder=False)  # keep a copy of the list, quietly
                self.entries = []
                self.save_session()
                self.set_status(f"{msg} - scan list cleared (a copy is in exports)", GREEN)
        self.open_dialog(Dialog(msg, "Clear the scan list now? (A copy is saved to exports first.)",
                                buttons=[("Keep list", False, "normal"), ("Clear list", True, "primary")], on_done=done))

    # ---- deck scanning ------------------------------------------------------------

    def pending_deck_scan(self):
        """The unfinished deck scan: dict(deck_id, deck_name, entries) or None."""
        if self.target.kind == "deck":
            return dict(deck_id=self.target.deck_id, deck_name=self.target.deck_name, entries=self.target.entries,
                        check=self.target.check)
        return self._pending

    def offer_resume(self):
        from ui import Dialog
        data = self._pending
        if not data:
            return
        if self.userdb.deck(data["deck_id"]) is None:  # the deck was deleted meanwhile
            self.discard_deck_scan()
            return

        def done(v, _t):
            if v == "resume":
                self.resume_deck_scan()
            elif v == "discard":
                self.confirm_discard_deck_scan()
        self.open_dialog(Dialog(f"Resume scanning {data['deck_name']}?",
                                f"{len(data['entries'])} cards were scanned before the app closed.",
                                buttons=[("Discard", "discard", "danger"), ("Later", None, "normal"),
                                         ("Resume", "resume", "primary")], on_done=done))

    def offer_update(self):
        """On opening: say so when the card list is old, because new sets are missing from it."""
        from ui import Dialog
        days = (time.time() - os.path.getmtime(DB_PATH)) / 86400
        asked = (time.time() - self.settings.get("update_asked", 0)) / 86400
        if days < LIST_OLD_DAYS or asked < ASK_AGAIN_DAYS or self.dialog is not None:
            return
        months = round(days / 30)

        def done(v, _t):
            if v:
                self.updating = True
            else:
                self.settings["update_asked"] = time.time()
                save_json(SETTINGS_PATH, self.settings)
        self.open_dialog(Dialog(
            f"Your card list is {months} month{'s' if months > 1 else ''} old",
            ["Cards from newer sets won't be found, and prices are out of date.",
             "Update now closes the app, downloads the new list (about 60 MB) and opens the app again. "
             "Your collection and decks stay as they are."],
            buttons=[("Later", None, "normal"), ("Update now", True, "primary")], on_done=done))

    def start_deck_scan(self, deck_id, check=None):
        """check=True: rescan the whole deck and compare, instead of adding cards to it.
        None carries on with an unfinished scan of this deck, whichever kind it is."""
        from ui import Dialog
        deck = self.userdb.deck(deck_id)
        pending = self.pending_deck_scan()
        if pending and (pending["deck_id"] != deck_id or (check and not pending.get("check"))):
            def done(v, _t):
                if v == "resume":
                    self.resume_deck_scan()
                elif v == "discard":
                    self.discard_deck_scan()
                    self.start_deck_scan(deck_id, check)
            self.open_dialog(Dialog("Another deck scan isn't finished",
                                    f"{pending['deck_name']} has {len(pending['entries'])} scanned cards waiting.",
                                    buttons=[("Cancel", None, "normal"), ("Discard it", "discard", "danger"),
                                             (f"Resume {pending['deck_name']}", "resume", "primary")], on_done=done))
            return
        data = pending or dict(check=check)
        self.target = DeckScanTarget(DECK_SCAN_PATH, deck_id, deck["name"], self.deck_store, data=data)
        self.target.save()
        self._pending = None
        self.switch_tab("scanner")
        self.set_status(f"Checking {deck['name']} - scan every card in it, basic lands too" if self.target.check else
                        f"Scanning into {deck['name']} - feed the cards through the box", YELLOW)

    def resume_deck_scan(self):
        data = self.pending_deck_scan()
        if data:
            self.start_deck_scan(data["deck_id"])

    def pause_deck_scan(self):
        if self.target.kind == "deck":
            self.target.save()
            self._pending = dict(deck_id=self.target.deck_id, deck_name=self.target.deck_name,
                                 entries=self.target.entries, check=self.target.check)
            name = self.target.deck_name
        else:
            name = None
        self.target = self.normal_target
        if name:
            self.set_status(f"Paused scanning {name} - resume it from the Decks tab", YELLOW)

    def discard_deck_scan(self):
        if self.target.kind == "deck":
            self.target.discard()
            self.target = self.normal_target
        else:
            try:
                os.remove(DECK_SCAN_PATH)
            except OSError:
                pass
        self._pending = None
        if self.decks_screen is not None:
            self.decks_screen.bump()

    def confirm_discard_deck_scan(self):
        from ui import Dialog
        data = self.pending_deck_scan()
        if not data:
            return
        self.open_dialog(Dialog(f"Discard the scan of {data['deck_name']}?",
                                f"The {len(data['entries'])} cards scanned so far are thrown away (the deck itself "
                                "and your Collection are not changed).",
                                buttons=[("Keep", None, "normal"), ("Discard", True, "danger")],
                                on_done=lambda v, _t: v and self.discard_deck_scan()))

    def finish_deck_scan(self):
        """Put the scanned cards into the deck, link free collection copies, and ask about
        cards that aren't in the Collection yet."""
        t = self.target
        if t.kind != "deck":
            return
        if t.check:
            return self.compare_deck_scan()
        try:
            rep = self.deck_store.finish_scan(t.deck_id, t.entries)
        except Exception as e:  # noqa: BLE001
            self.set_status(f"Couldn't save the deck scan (it's kept, try again): {e}", RED)
            return
        t.discard()
        self.target, self._pending = self.normal_target, None
        self.switch_tab("decks")
        self.decks_screen.open_deck(t.deck_id)
        msg = f"{rep['added']} cards scanned into {t.deck_name}"
        self.toast(msg)
        not_in = rep["not_in_collection"]
        if not not_in:
            return
        notes = [f"{rep['linked']} cards matched cards already in your Collection and were linked to this deck."]
        if rep["in_use"]:
            notes.append(f"{len(rep['in_use'])} are in your Collection but used by another deck - they're left "
                         "unlinked (open the card to decide).")
        self.offer_collection(t.deck_name, not_in, notes)

    def compare_deck_scan(self):
        """Check my deck: show what differs and change only what the user agrees with. The scan is
        kept until then."""
        from check_view import CheckDeckDialog
        from ui import Dialog
        t = self.target
        if not t.entries:
            return self.set_status("Scan the cards in the deck first", YELLOW)
        found = self.deck_store.compare_scan(t.deck_id, t.entries)

        def done(changes, _t=None):
            if changes is None:
                return self.set_status(f"Still checking {t.deck_name} - keep scanning", YELLOW)
            not_in = []
            if changes:
                try:
                    not_in = self.deck_store.apply_check(t.deck_id, changes)
                except Exception as e:  # noqa: BLE001
                    return self.set_status(f"Nothing changed (the scan is kept, try again): {e}", RED)
            t.discard()
            self.target, self._pending = self.normal_target, None
            self.switch_tab("decks")
            self.decks_screen.open_deck(t.deck_id)
            if self.collection_screen is not None:
                self.collection_screen.refresh()
            self.toast(f"{t.deck_name} updated - More > Undo last change puts it back" if changes else
                       f"{t.deck_name} checked, nothing changed")
            if not_in:
                self.offer_collection(t.deck_name, not_in, ["They're in the deck list now. Add them to your Collection too?"])
        if found["changes"]:
            self.open_dialog(CheckDeckDialog(t.deck_name, found, done))
        else:
            self.open_dialog(Dialog("Your deck matches the app", f"All {found['matched']} scanned cards are in the list.",
                                    buttons=[("Keep scanning", None, "normal"), ("Finish", True, "primary")],
                                    on_done=lambda ok, _t: done([] if ok else None)))

    def offer_collection(self, deck_name, not_in, notes):
        """Ask whether scanned deck cards that aren't in the Collection should be added to it."""
        from ui import Dialog
        n = sum(r["quantity"] for r in map(self.userdb.deck_card, not_in) if r)
        dest = self.destination_name()

        def done(add, _t):
            if add:
                added = self.deck_store.add_to_collection(not_in, self.destination_id())
                self.toast(f"Added {added} cards to {dest} and assigned them to {deck_name}")
            if self.decks_screen is not None:
                self.decks_screen.refresh()
            if self.collection_screen is not None:
                self.collection_screen.refresh()
        self.open_dialog(Dialog(f"{n} scanned card{'s are' if n != 1 else ' is'} not in your Collection", notes,
                                buttons=[("Keep as deck-only", False, "normal"),
                                         (f"Add to {dest} & assign", True, "primary")], on_done=done))

    def start_commander_scan(self, deck_id, partner=False):
        deck = self.userdb.deck(deck_id)
        if self.target.kind == "deck":
            self.pause_deck_scan()
        self.target = CommanderPickTarget(deck_id, deck["name"], partner)
        self.switch_tab("scanner")
        self.set_status(f"Put the {'partner' if partner else 'commander'} for {deck['name']} in the box", YELLOW)

    def ask_commander(self, result):
        from ui import Dialog
        t, card, entry = self.target, result["commander"], result["entry"]
        role = "partner" if t.partner else "commander"

        def done(yes, _t):
            if yes:
                self.deck_store.add_card(t.deck_id, card, entry["finish"], role=role, physical=True, source="scan")
                self.target = self.normal_target
                self.switch_tab("decks")
                self.decks_screen.open_deck(t.deck_id)
                self.toast(f"{card['name']} is now the {role} of {t.deck_name}")
            else:
                self.set_status(f"Not set - put the {role} in the box", YELLOW)
        self.open_dialog(Dialog(f"Set {card['name']} as {role}?", f"For {t.deck_name}",
                                buttons=[("No", False, "normal"), ("Yes", True, "primary")], on_done=done))

    def oracle_text(self, card):
        """Rules text (for "a deck can have any number of cards named ..."), if known."""
        try:
            r = self.db.db.execute("SELECT oracle_text FROM oracle_cards WHERE oracle_id = ?",
                                   (card.get("oracle_id"),)).fetchone()
            return r[0] if r else None
        except Exception:  # noqa: BLE001  (older cards.db without oracle_cards)
            return None

    def deck_mode_view(self):
        t = self.target
        if t.kind == "commander":
            return dict(kind="commander", name=t.deck_name, partner=t.partner)
        if t.kind != "deck":
            return None
        key = (len(t.entries), t.entries[-1]["id"] if t.entries else None, t.entries[-1]["finish"] if t.entries else None)
        if self._deck_stats[0] != key:
            self._deck_stats = (key, t.stats(self.db.by_id))
        st = self._deck_stats[1]
        return dict(kind="deck", name=t.deck_name, count=st["count"], size=100, value=st["value"],
                    unique=st["unique"], commander=st["commander"], check=t.check)

    @staticmethod
    def clipboard_text():
        try:
            import tkinter
            root = tkinter.Tk()
            root.withdraw()
            text = root.clipboard_get()
            root.destroy()
            return text
        except Exception:  # noqa: BLE001
            return ""

    # ---- tabs ------------------------------------------------------------------

    def switch_tab(self, tab):
        if tab == "collection" and self.userdb is not None:
            if self.collection_screen is None:
                from collection_view import CollectionScreen
                self.collection_screen = CollectionScreen(self, VIEW_W + PANEL_W, self.body_h)
            else:
                self.collection_screen.refresh()
        if tab == "decks" and self.deck_store is not None:
            if self.decks_screen is None:
                from decks_view import DecksScreen
                self.decks_screen = DecksScreen(self, VIEW_W + PANEL_W, self.body_h, store=self.deck_store)
            else:
                self.decks_screen.refresh()
        if tab == "analyse" and self.deck_store is not None:
            if self.analyse_screen is None:
                from analyse_view import AnalyseScreen
                self.analyse_screen = AnalyseScreen(self, VIEW_W + PANEL_W, self.body_h, store=self.deck_store)
                self.analyse_screen.mode = "coach"
            else:
                self.analyse_screen.refresh()
        if tab == "brackets" and self.deck_store is not None:
            if self.brackets_screen is None:
                from brackets_view import BracketsScreen
                self.brackets_screen = BracketsScreen(self, VIEW_W + PANEL_W, self.body_h)
            else:
                self.brackets_screen.refresh()
        self.tab = tab

    def changed_elsewhere(self):
        """The web app or the website (sync.py) changed the cards: show them now. Looked at every two seconds."""
        if self.userdb is None or self.dialog is not None or time.time() - self.looked < 2:
            return
        self.looked = time.time()
        now = self.userdb.conn.execute("PRAGMA data_version").fetchone()[0]  # goes up only for changes by others
        if now != self.data_seen:
            first, self.data_seen = self.data_seen is None, now
            if not first and self.tab != "scanner":
                self.switch_tab(self.tab)

    def draw_nav(self, width):
        from ui import GOLD, MUTED as UI_MUTED, Painter
        p = Painter(width, NAV_H, NAV_BG)
        x = 12
        for key, label in TABS:
            w = p.f["tab"].getlength(label) + 62
            active = key == self.tab
            colour = (238, 238, 242) if active else UI_MUTED
            if active:
                p.d.rounded_rectangle((x + 12, NAV_H - 5, x + w - 12, NAV_H - 1), radius=2, fill=GOLD)
            p.icon(x + 28, NAV_H / 2, "camera" if key == "scanner" else key, 22, GOLD if active else UI_MUTED)
            p.text((x + 46, NAV_H / 2), label, font="tab", fill=colour, anchor="lm")
            p.hit((x, 0, x + w, NAV_H), ("tab", key))
            x += w + 4
        cur, rate = display_currency(self.settings)
        xr = width - 12
        rate_label = f"1 USD = R{self.settings['usd_zar']:.2f}" if self.settings.get("usd_zar") else "set USD/ZAR rate"
        w = p.f["small"].getlength(rate_label) + 20
        p.button((xr - w, 9, xr, NAV_H - 9), rate_label, ("rate", None), style="ghost", font="small")
        xr -= w + 8
        for code in ("ZAR", "USD"):
            w = 58
            p.button((xr - w, 9, xr, NAV_H - 9), code, ("currency", code),
                     style="selected" if cur == code else "ghost", font="label")
            xr -= w + 4
        self._nav_hits = p.hits
        return p.to_bgr()

    def draw_placeholder(self, width, height, title):
        from ui import MUTED as UI_MUTED, Painter
        p = Painter(width, height)
        p.text((width / 2, height / 2 - 14), title, font="title", anchor="mm")
        p.text((width / 2, height / 2 + 18), "Coming in a later phase", font="body", fill=UI_MUTED, anchor="mm")
        return p.to_bgr()

    def fit_window(self, w, h):
        """Draw everything as big as the window allows; a tall window also shows more rows."""
        if (w, h) == self._window or w < 300 or h < 200:  # (minimised: keep the last size)
            return
        self._window = (w, h)
        Zoom.k = max(0.5, min(w / (VIEW_W + PANEL_W), h / (NAV_H + VIEW_H + FOOTER_H)))
        self.body_h = int(h / Zoom.k) - NAV_H
        self.panel.H, self.panel._key = self.body_h, None
        self._footer, self._pop = (None, None), dict(card=None)
        for s in (self.collection_screen, self.decks_screen, self.analyse_screen, self.brackets_screen):
            if s is not None:
                s.H = self.body_h
                getattr(s, "thumbs", {}).clear()
                s.bump()

    def show(self, frame):
        """Draw the app at the window's real size and put it on screen."""
        self.fit_window(*cv2.getWindowImageRect(WIN)[2:])
        img = self.draw_window(frame)
        if self._window:
            w, h = self._window
            full = np.full((h, w, 3), BG[::-1], np.uint8)
            place(full, img, 0, 0)
            img = full
        cv2.imshow(WIN, img)

    def draw_window(self, frame):
        width = VIEW_W + PANEL_W
        if self.tab == "collection" and self.collection_screen is not None:
            body, self._screen_hits = self.collection_screen.render()
        elif self.tab == "collection":
            body = self.draw_placeholder(width, self.body_h, "Collection unavailable (see the console)")
        elif self.tab == "decks" and self.decks_screen is not None:
            body, self._screen_hits = self.decks_screen.render()
        elif self.tab == "analyse" and self.analyse_screen is not None:
            body, self._screen_hits = self.analyse_screen.render()
        elif self.tab == "brackets" and self.brackets_screen is not None:
            body, self._screen_hits = self.brackets_screen.render()
        elif self.tab in ("decks", "analyse", "brackets"):
            body = self.draw_placeholder(width, self.body_h, dict(TABS)[self.tab] + " unavailable (see the console)")
        else:
            body = self.draw(frame)
        canvas = np.vstack([self.draw_nav(width), body])
        if self.dialog is not None:
            canvas = self.dialog.draw(canvas)
        if self._cursor and cursor_moved(self._cursor):  # the mouse left the window (OpenCV doesn't say so)
            self.mouse, self._cursor = (-1, -1), None
        box = self.hovered()
        set_pointer("hand" if box else "arrow")
        if box:
            from ui import highlight
            highlight(canvas, box)
        self.draw_pop(canvas)
        return canvas

    def draw_pop(self, canvas):
        """Rest the mouse on a card picture: the same printing shows beside it, big enough to read."""
        screen = {"collection": self.collection_screen, "decks": self.decks_screen,
                  "analyse": self.analyse_screen, "brackets": self.brackets_screen}.get(self.tab)
        x, y = self.mouse[0], self.mouse[1] - NAV_H
        under = next((z for z in getattr(screen, "zooms", ()) if z[0] <= x <= z[2] and z[1] <= y <= z[3]), None)
        if under is None or self.dialog is not None:
            self._pop = dict(card=None)
            return
        if self._pop["card"] != under[4]:
            self._pop = dict(card=under[4], since=time.time(), viewer=None, img=None, sharp=False)
        pop = self._pop
        if time.time() - pop["since"] < POP_DELAY:
            return
        if pop["viewer"] is None:
            card = self.db.by_id(under[4])
            if card is None:
                return
            from card_viewer import CardViewer
            pop["viewer"] = CardViewer(card)
        if not pop["sharp"]:
            img, pop["sharp"] = pop["viewer"].current()
            if img is not None:
                pop["img"] = fit_picture(img, px(POP_W), px(POP_H))
        if pop["img"] is not None:
            from ui import pop_card
            pop_card(canvas, pop["img"], (under[0], under[1] + NAV_H, under[2], under[3] + NAV_H), top=NAV_H)

    def hovered(self):
        """The clickable box under the mouse (the smallest, if they overlap), or None."""
        if self.dialog is not None:
            hits, dx, dy = getattr(self.dialog, "hits", []), 0, 0
        elif self.mouse[1] < NAV_H:
            hits, dx, dy = self._nav_hits, 0, 0
        elif self.tab == "scanner":
            hits, dx, dy = self.panel_buttons, VIEW_W, NAV_H
        else:
            hits, dx, dy = self._screen_hits, 0, NAV_H
        x, y = self.mouse[0] - dx, self.mouse[1] - dy
        under = [h[:4] for h in hits if h[4] is not None and h[0] <= x <= h[2] and h[1] <= y <= h[3]
                 and h[3] - h[1] < 200]  # (not a full-size card picture)
        if not under:
            return None
        x0, y0, x1, y1 = min(under, key=lambda b: (b[2] - b[0]) * (b[3] - b[1]))
        return x0 + dx, y0 + dy, x1 + dx, y1 + dy

    # ---- camera ---------------------------------------------------------

    def open_camera(self, index):
        if self.cap is not None:
            self.cap.release()
        cap = cv2.VideoCapture(index, cv2.CAP_DSHOW)
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, 1920)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 1080)
        if not cap.isOpened():
            cap.release()
            cap = cv2.VideoCapture(index)
        self.cap = cap
        self.settings["camera"] = index
        self.cam_index = index
        self.background = None
        if hasattr(self, "zone"):  # (not yet during start-up; __init__ loads it once the box is known)
            self.load_background()
        ok, frame = cap.read()
        if ok:
            print(f"Camera {index}: {frame.shape[1]}x{frame.shape[0]}")
        else:
            print(f"Camera {index} gives no picture - press C to try the next one.")

    # ---- zone / trigger -------------------------------------------------

    def zone_crop(self, frame):
        x0, y0, x1, y1 = self.zone
        return frame[y0:y1, x0:x1]

    @staticmethod
    def small(zone_img):
        g = cv2.cvtColor(zone_img, cv2.COLOR_BGR2GRAY)
        w = 96
        return cv2.GaussianBlur(cv2.resize(g, (w, max(8, int(w * g.shape[0] / g.shape[1])))), (5, 5), 0).astype(np.int16)

    @staticmethod
    def frac_diff(a, b, level=25):
        return float((np.abs(a - b) > level).mean())

    def capture_background(self, frame):
        """Learn the current (empty) scan box as the background, and remember it on disk."""
        self.background = self.zone_crop(frame).copy()
        self.unlock("background learned")  # learning it means the box is empty
        self.bg_state, self.bg_verified = "ok", True
        try:
            self.save_background(frame)
            self.set_status("Background learned and saved - put a card in the box", GREEN)
        except OSError as e:
            self.set_status(f"Background learned, but couldn't save it to disk: {e}", YELLOW)

    def background_path(self):
        return os.path.join(BACKGROUND_DIR, f"camera{self.cam_index}.png")

    def background_meta(self):
        return (self.settings.get("backgrounds") or {}).get(str(self.cam_index))

    def save_background(self, frame):
        os.makedirs(BACKGROUND_DIR, exist_ok=True)
        path = self.background_path()
        ok, data = cv2.imencode(".png", self.background)
        if not ok:
            raise OSError("couldn't encode the image")
        with open(path + ".part", "wb") as f:
            f.write(data.tobytes())
        os.replace(path + ".part", path)
        h, w = frame.shape[:2]
        self.settings.setdefault("backgrounds", {})[str(self.cam_index)] = dict(
            file=os.path.basename(path), zone=list(self.zone), frame_size=[w, h],
            saved_at=datetime.now().isoformat(timespec="seconds"))
        save_json(SETTINGS_PATH, self.settings)

    def load_background(self):
        """Use the saved background only if it belongs to this camera and this exact box."""
        self.background, self.bg_verified = None, False
        meta = self.background_meta()
        if not self.zone or not meta:
            self.bg_state = None
            return
        x0, y0, x1, y1 = self.zone
        img = cv2.imread(os.path.join(BACKGROUND_DIR, meta.get("file", "")))
        if list(meta.get("zone") or []) != list(self.zone) or img is None or img.shape[:2] != (y1 - y0, x1 - x0):
            self.bg_state = "stale"  # camera or box changed since it was learned
            return
        self.background, self.bg_state = img, "ok"

    def verify_background(self, frame):
        """First frame after loading: is the saved background still plausible?"""
        self.bg_verified = True
        meta = self.background_meta() or {}
        h, w = frame.shape[:2]
        if meta.get("frame_size") and list(meta["frame_size"]) != [w, h]:
            self.background, self.bg_state = None, "stale"
            self.set_status("Camera resolution changed - clear the box and press B to relearn the background", YELLOW)
        elif not looks_empty(self.zone_crop(frame), self.background):
            # A card may simply be lying in the box, so keep using it - but say so.
            self.bg_state = "check"
            self.set_status("Saved background doesn't match the view - if the box is empty, press B to relearn", YELLOW)

    def clear_background(self):
        self.background, self.bg_state = None, None
        (self.settings.get("backgrounds") or {}).pop(str(self.cam_index), None)
        save_json(SETTINGS_PATH, self.settings)
        try:
            os.remove(self.background_path())
        except OSError:
            pass
        self.set_status("Background cleared - auto-scan is off until you learn one (B)", YELLOW)

    def learn_background(self):
        if not self.zone:
            self.set_status("Drag a scan box first", RED)
        elif self.last_frame is not None:
            self.capture_background(self.last_frame)

    def set_auto_scan(self, on):
        """Start / Stop Scan. Stopping only stops automatic triggering: the camera, the
        background, the scan list, the deck session and the destination are untouched."""
        self.auto_scan = bool(on)
        self.still, self.prev_small = 0, None  # stillness is measured afresh after a start
        if not on:
            self.set_status("Scanning stopped - camera stays live. P or Start Scan to resume, SPACE scans one card",
                            GREY)
        elif not self.zone:
            self.set_status("Scanning ON - drag a scan box first", YELLOW)
        elif self.background is None:
            self.set_status("Scanning ON - but no background yet: clear the box and press B", YELLOW)
        else:
            self.set_status("Scanning ON - put a card in the box", GREEN)

    # ---- one physical presentation = one scan ------------------------------------------

    @property
    def armed(self):
        """Ready for a new card (not locked on the last one)."""
        return not self.locked

    def presentation_fp(self, zone_img):
        """Fingerprint of what's in the box: the picture model's embedding (robust to light,
        glare, blur and small shifts), or a colour thumbnail if the model isn't there."""
        model = getattr(self.rec, "visual", None)
        if model is not None and hasattr(model, "embed"):
            return ("emb", model.embed(zone_img).astype(np.float32))
        from visual import colour_thumb
        return ("thumb", colour_thumb(zone_img, 32, 44))

    @staticmethod
    def fp_distance(a, b):
        if a is None or b is None or a[0] != b[0]:
            return 9.0
        if a[0] == "emb":
            return 1.0 - float(a[1] @ b[1])
        from visual import trimmed_distance
        return trimmed_distance(a[1], b[1], 0.7)

    def is_new_card(self, zone_img):
        limit = NEW_CARD_DIST if self.lock_fp is None or self.lock_fp[0] == "emb" else NEW_CARD_THUMB
        return self.fp_distance(self.presentation_fp(zone_img), self.lock_fp) > limit

    def lock(self, zone_img, kind="pending"):
        self.locked, self.lock_kind = True, kind
        self.lock_fp = self.presentation_fp(zone_img)
        self.lock_checked, self.empty_frames = True, 0

    def unlock(self, why=""):
        self.locked, self.lock_fp, self.lock_kind = False, None, None
        self.lock_checked, self.empty_frames = True, 0

    def update_trigger(self, frame):
        """Watch the zone; scan a card once it has settled - but each physical card only once."""
        z = self.zone_crop(frame)
        s = self.small(z)
        moving = False
        if self.prev_small is not None and self.prev_small.shape == s.shape:
            moving = np.abs(s - self.prev_small).mean() > STILL_LEVEL
            self.still = 0 if moving else self.still + 1
        self.prev_small = s
        bg_small = self.small(self.background)
        present = self.frac_diff(s, bg_small) > PRESENT_FRAC
        if present and looks_empty(z, self.background):
            present = False  # same playmat, just lighter/darker than when it was learned
        if not present and self.bg_state == "check" and looks_empty(z, self.background):
            self.bg_state = "ok"  # the saved background matches again
        if self.locked:
            # Tracked even while scanning is stopped, so Stop -> Start never re-scans the card.
            if not present:
                self.empty_frames += 1
                if self.empty_frames >= EMPTY_FRAMES:
                    self.unlock("card removed")
            else:
                self.empty_frames = 0
                if moving:
                    self.lock_checked = False  # something moved: look again once it's still
                elif self.still >= STILL_FRAMES and not self.lock_checked and not self.busy:
                    self.lock_checked = True
                    if self.is_new_card(z):
                        self.unlock("a different card")  # e.g. the next card dropped on top
                    elif self.auto_scan and self.review is None and self.dialog is None:
                        self.set_status("Scanned - waiting for next card (same card still there; "
                                        "R = it's another identical copy)", GREY)
            if self.locked:
                return
        if not self.auto_scan:
            return  # Stop Scan: no automatic scans (SPACE still works)
        if present and self.still >= STILL_FRAMES and not self.busy and self.review is None and self.dialog is None:
            self.start_scan(frame)

    def rescan_copy(self):
        """R: the card in the box really is another identical copy - scan it once more."""
        if self.busy or not self.zone or self.last_frame is None:
            return
        self.unlock("another copy")
        self.start_scan(self.last_frame, manual=True)
        self.set_status("Scanning another copy of the same card...", YELLOW)

    def start_scan(self, frame, manual=False):
        z = self.zone_crop(frame).copy()
        if manual and self.locked and self.lock_kind in ("done", "pending") and not self.is_new_card(z):
            # SPACE on the card that was just scanned: don't add it again.
            self.set_status("Already scanned this card - put the next card in (R = scan another identical copy)",
                            YELLOW)
            return False
        self.busy = True
        self.lock(z)  # this physical presentation is now being processed
        bg = self.background.copy() if self.background is not None else None
        locked = self.settings.get("locked_set")
        self.set_status("Reading card...", YELLOW)

        def work():
            t = time.time()
            if manual:  # SPACE pressed: always try, as before
                card = self.rec.find_card(z, bg)
                if card is None:
                    card = self.rec.find_card(z, None)
                if card is None:
                    card = cv2.resize(z, (630, 880))  # assume the box is snug around the card
            else:
                # Auto-scan: only go on with convincing evidence of a real card (different
                # from the learned background, card-shaped, big enough), so the playmat's
                # own artwork never reaches recognition.
                card, why = self.rec.find_card_checked(z, bg)
                if card is None:
                    self.results.put(dict(candidates=[], printings=[], confident=False, name_text="",
                                          card=None, no_card=True, why=why, manual=False))
                    return
            try:
                res = self.rec.identify(card, locked)
            except Exception as e:  # never let one bad frame kill the scanner
                res = dict(candidates=[], printings=[], confident=False, name_text=f"error: {e}", card=card)
            res["secs"] = time.time() - t
            res["manual"] = manual
            save_debug(z, card, res)
            self.results.put(res)

        threading.Thread(target=work, daemon=True).start()

    # ---- results --------------------------------------------------------

    def handle_result(self, res):
        self.busy = False
        # Whatever happens next, this physical card has been processed: stay locked on it.
        # A failed read only blocks automatic re-scans - SPACE may retry it.
        self.lock_kind = "failed" if (res.get("no_card") or not res.get("candidates")) else "done"
        if not res.get("manual", True) and not self.auto_scan:
            # an automatic scan that was already running when Stop Scan was pressed
            self.lock_kind = "failed"  # not added: SPACE can still scan it
            self.set_status("Scanning stopped - that card was not added", GREY)
            return
        if res.get("no_card"):
            self.set_status("Ready", WHITE)
            return
        if res["confident"] and res["printings"]:
            if os.environ.get("CARDSCAN_DEBUG_PRINTING") or self.settings.get("debug_printing"):
                from printing import describe
                print(describe(res["printings"][0]["name"], res.get("printing") or {}, res["printings"]))
            added = self.add_card(res["printings"], res["card"], res.get("how"), res.get("printing"),
                                  res.get("card_confidence"))
            beep("dup" if added == "duplicate" else True)
        elif res["candidates"]:
            self.review = res
            beep(False)
            self.set_status("Not sure - pick 1-5, S to type the name, X to skip", YELLOW)
        else:
            beep(False)
            if self.zone and self.zone[3] - self.zone[1] < MIN_ZONE_H:
                self.set_status("Couldn't read it - the card is too small in the picture. Move the camera closer.", RED)
            else:
                self.set_status("Couldn't read the name - SPACE to retry, S to type it", RED)

    def choose_candidate(self, i):
        res = self.review
        if res is None or i >= len(res["candidates"]):
            return
        name = res["candidates"][i][0]
        self.set_status("Finding printing...", YELLOW)
        prints, choice = self.rec.printings_for(name, res["card"], res.get("footer_text", ""),
                                                self.settings.get("locked_set"))
        self.review = None
        if prints:
            beep("dup" if self.add_card(prints, res["card"], "picked", choice) == "duplicate" else True)

    def add_card(self, printings, card_img, how=None, printing=None, card_conf=None):
        """printing: the PrintingChoice from printing.py (confidence, uncertain, candidates)."""
        top = printings[0]
        finish = self.settings.get("default_finish", "nonfoil")
        if finish not in (top["finishes"] or "nonfoil").split(","):
            finish = (top["finishes"] or "nonfoil").split(",")[0]
        entry = dict(id=top["id"], finish=finish, alts=[p["id"] for p in printings[:40]], alt_idx=0, how=how,
                     time=datetime.now().isoformat(timespec="seconds"))
        if printing:
            entry.update(printing_conf=printing.get("confidence"), printing_uncertain=bool(printing.get("uncertain")),
                         printing_reason=printing.get("reason"),
                         alt_vis={c["id"]: c["visual"] for c in printing.get("candidates", []) if c.get("visual") is not None})
        if card_conf is not None:
            entry["card_conf"] = card_conf
        card = self.db.by_id(top["id"]) or dict(top)
        if self.target.kind == "deck":
            card = dict(card, oracle_text=self.oracle_text(card))
        if self.target is self.normal_target and self.userdb is not None:
            entry["have"] = self.have_info(card["name"])
            if self.settings.get("skip_owned") and entry["have"]["kind"] == "spare":
                entry["skipped"] = True
        result = self.target.add(self, entry, card)  # session / deck scan / commander pick
        if self.target.kind == "commander":
            self.ask_commander(result)
            return
        if result and result.get("rejected"):
            # Scan Deck: a copy Commander doesn't allow. Not added, no pop-up; the scanner
            # stays locked on it, so it waits for this card to be taken away or covered.
            self.set_status(f"Duplicate ignored: {ascii_text(result['name'])} - already " +
                            ("scanned" if self.target.check else "in the deck"), YELLOW)
            return "duplicate"
        if entry.get("skipped"):
            self.set_status(f"Skipped {ascii_text(top['name'])} - you have it: {ascii_text(entry['have']['text'])}", YELLOW)
        elif entry.get("printing_uncertain"):
            self.set_status(f"+ {ascii_text(top['name'])} - which version? Press Version", YELLOW)
        else:
            self.set_status(f"+ {ascii_text(top['name'])}", GREEN)

    def save_session(self):
        self.target.save()

    def cycle_printing(self, step):
        if not self.entries:
            return
        e = self.entries[-1]
        self.set_printing(e, e["alts"][(e["alt_idx"] + step) % len(e["alts"])], quiet=True)
        card = self.db.by_id(e["id"])
        self.set_status(f"Printing {e['alt_idx'] + 1}/{len(e['alts'])}: {card['set_name']} #{card['collector_number']}", WHITE)

    def set_printing(self, e, card_id, quiet=False):
        """The user picked this printing for a scanned card: it's no longer uncertain."""
        e["id"] = card_id
        if card_id in e["alts"]:
            e["alt_idx"] = e["alts"].index(card_id)
        card = self.db.by_id(card_id) or {}
        finishes = (card.get("finishes") or "nonfoil").split(",")
        if e["finish"] not in finishes:
            e["finish"] = finishes[0]
        e["printing_uncertain"], e["printing_chosen"] = False, True
        self.save_session()
        if not quiet:
            self.set_status(f"Printing set: {card.get('set_name', '')} #{card.get('collector_number', '')}", GREEN)

    def choose_printing(self):
        """Pick the printing of the last scanned card from its likely printings."""
        if not self.entries:
            return
        from printing_view import ChoosePrintingDialog
        self.open_dialog(ChoosePrintingDialog(self, self.entries[-1]))

    def cycle_finish(self):
        if not self.entries:
            return
        e = self.entries[-1]
        card = self.db.by_id(e["id"])
        finishes = (card["finishes"] or "nonfoil").split(",")
        e["finish"] = finishes[(finishes.index(e["finish"]) + 1) % len(finishes)] if e["finish"] in finishes else finishes[0]
        self.save_session()
        self.set_status(f"Finish: {e['finish']}", WHITE)

    # ---- export ---------------------------------------------------------

    def export(self, open_folder=True):
        entries = [e for e in self.entries if not e.get("skipped")]
        if not entries:
            self.set_status("Nothing to export yet", RED)
            return
        os.makedirs(EXPORT_DIR, exist_ok=True)
        counts = {}
        for e in entries:
            counts[(e["id"], e["finish"])] = counts.get((e["id"], e["finish"]), 0) + 1
        stamp = datetime.now().strftime("%Y-%m-%d_%H%M")
        manabox = os.path.join(EXPORT_DIR, f"scan_{stamp}_manabox.csv")
        plain = os.path.join(EXPORT_DIR, f"scan_{stamp}_decklist.txt")
        with open(manabox, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["Name", "Set code", "Set name", "Collector number", "Foil", "Rarity", "Quantity",
                        "Scryfall ID", "Purchase price", "Condition", "Language", "Purchase price currency"])
            for (cid, finish), qty in counts.items():
                c = self.db.by_id(cid)
                foil = {"foil": "foil", "etched": "etched"}.get(finish, "normal")
                w.writerow([c["name"], c["set_code"].upper(), c["set_name"], c["collector_number"], foil, c["rarity"],
                            qty, cid, f"{price_of(c, finish):.2f}", "near_mint", c["lang"], "USD"])
        with open(plain, "w", encoding="utf-8") as f:
            for (cid, finish), qty in counts.items():
                c = self.db.by_id(cid)
                tag = {"foil": " *F*", "etched": " *E*"}.get(finish, "")
                f.write(f"{qty} {c['name']} ({c['set_code'].upper()}) {c['collector_number']}{tag}\n")
        self.set_status(f"Exported {len(entries)} cards to exports\\", GREEN)
        print(f"Exported:\n  {manabox}\n  {plain}")
        if open_folder and os.name == "nt":
            os.startfile(EXPORT_DIR)

    # ---- drawing --------------------------------------------------------

    def set_status(self, text, color=WHITE):
        self.status, self.status_color = text, color

    def thumb(self, card_id, w):
        w = px(w)
        key = (card_id, w)
        if key not in self.thumb_cache:
            img = cv2.imread(os.path.join(IMG_DIR, card_id + ".jpg"))
            if img is None:
                c = self.db.by_id(card_id)
                if c:
                    from printmatch import _fetch
                    _fetch(c)
                    img = cv2.imread(os.path.join(IMG_DIR, card_id + ".jpg"))
            self.thumb_cache[key] = None if img is None else cv2.resize(img, (w, int(w * img.shape[0] / img.shape[1])))
        return self.thumb_cache[key]

    def draw(self, frame):
        fh, fw = frame.shape[:2]
        self.scale = min(VIEW_W / fw, VIEW_H / fh)  # camera -> design pixels
        real = self.scale * Zoom.k
        view = cv2.resize(frame, (int(fw * real), int(fh * real)))
        canvas = np.full((px(self.body_h), px(VIEW_W + PANEL_W), 3), NAV_BG[::-1], np.uint8)
        canvas[:px(VIEW_H)] = 28
        place(canvas, view, 0, 0)

        box = self.drag or self.zone
        if box:
            x0, y0, x1, y1 = [int(v * real) for v in box]
            color = YELLOW if self.busy else (GREEN if self.armed and self.auto_scan else GREY)
            cv2.rectangle(canvas, (x0, y0), (x1, y1), color, 2)
            if self.background is None and not self.drag:
                put(canvas, "Clear the box, then press B", (x0 + px(6), y0 + px(22)), YELLOW, 0.55)
            elif not self.auto_scan and not self.drag:
                put(canvas, "Scanner off", (x0 + px(6), y0 + px(22)), GREY, 0.55)
            elif self.locked and not self.busy and not self.drag:
                put(canvas, "Scanned - waiting for next card", (x0 + px(6), y0 + px(22)), GREY, 0.5)
        else:
            put(canvas, "Drag a box where your cards will land", (20, 40), YELLOW, 0.8)

        place(canvas, self.draw_footer(), 0, px(VIEW_H))
        self.draw_panel(canvas)
        return canvas

    def draw_footer(self):
        """The status line and the keyboard keys under the camera picture (redrawn when the status changes)."""
        key = (self.status, self.status_color)
        if self._footer[0] != key:
            from ui import BUTTON, MUTED as UI_MUTED, Painter
            p = Painter(VIEW_W, FOOTER_H, NAV_BG)
            p.d.ellipse((14, 16, 24, 26), fill=tuple(self.status_color[::-1]))
            p.text((34, 21), self.status, font="name", anchor="lm", width=VIEW_W - 50)
            x = 14
            for k, what in (("P", "Start or stop"), ("Space", "Scan one card"), ("R", "Same card again"), ("Mouse", "Draw a new box")):
                w = p.f["button"].getlength(k) + 20
                p.d.rounded_rectangle((x, 46, x + w, 74), radius=7, fill=BUTTON)
                p.text((x + w / 2, 60), k, font="button", anchor="mm")
                p.text((x + w + 8, 60), what, font="body", fill=UI_MUTED, anchor="lm")
                x += w + 8 + p.f["body"].getlength(what) + 24
            self._footer = (key, p.to_bgr())
        return self._footer[1]

    def draw_panel(self, canvas):
        view, key = self.panel_view()
        img, self.panel_buttons = self.panel.render(view, key)
        place(canvas, img, px(VIEW_W), 0)

    def panel_view(self):
        """Everything the side panel shows, plus a key that changes when it does."""
        def card_info(e):
            c = self.db.by_id(e["id"]) or {}
            return c, price_of(c, e["finish"])

        total = 0.0
        listed = [e for e in self.entries if not e.get("skipped")]
        for e in listed:
            total += card_info(e)[1]
        # Scanning speed over the last 5 minutes.
        rate = 0.0
        recent_times = [e["time"] for e in self.entries[-200:] if e.get("time")]
        if len(recent_times) >= 3:
            ts = [datetime.fromisoformat(t).timestamp() for t in recent_times]
            ts = [t for t in ts if t >= ts[-1] - 300]
            if len(ts) >= 3 and ts[-1] > ts[0]:
                rate = (len(ts) - 1) / (ts[-1] - ts[0]) * 60
        last = None
        if self.entries:
            e = self.entries[-1]
            c, price = card_info(e)
            last = dict(name=c.get("name", "?"), set_name=c.get("set_name", ""), set_code=c.get("set_code", ""),
                        number=c.get("collector_number", ""), rarity=c.get("rarity", ""), finish=e["finish"],
                        price=price, printing=e["alt_idx"] + 1, printings=len(e["alts"]), how=e.get("how"),
                        image=self.thumb(e["id"], 296), uncertain=bool(e.get("printing_uncertain")),
                        card_conf=e.get("card_conf"), printing_conf=e.get("printing_conf"),
                        chosen=bool(e.get("printing_chosen")), have=self.have_text(e), skipped=bool(e.get("skipped")))
        recent = []
        for e in reversed(self.entries[-12:-1]):
            c, price = card_info(e)
            recent.append(dict(name=c.get("name", "?"), set_code=c.get("set_code", ""), finish=e["finish"],
                               price=price, image=self.thumb(e["id"], 40), uncertain=bool(e.get("printing_uncertain")),
                               skipped=bool(e.get("skipped"))))
        review = None
        if self.review is not None:
            choices = []
            for name, score in self.review["candidates"][:5]:
                prints = self.db.printings(name)
                choices.append(dict(name=name, score=score, image=self.thumb(prints[0]["id"], 40) if prints else None))
            review = dict(image=self.review["card"], choices=choices)
        meta = self.background_meta() or {}
        bg = dict(state=self.bg_state, saved_at=(meta.get("saved_at") or "").replace("T", " ")[:16],
                  camera=self.cam_index, zone_text="x".join(str(v) for v in (
                      (meta["zone"][2] - meta["zone"][0], meta["zone"][3] - meta["zone"][1]) if meta.get("zone") else ())))
        view = dict(count=len(listed), total=total, rate=rate, lock=self.settings.get("locked_set"),
                    foil_default=self.settings.get("default_finish") == "foil", camera=self.cam_index,
                    last=last, recent=recent, review=review, typing=self.typing, bg=bg, bg_menu=self.bg_menu,
                    money=self.money, deck_mode=self.deck_mode_view(),
                    show_destination=self.userdb is not None and self.target is self.normal_target,
                    destination=self.destination_name() if self.userdb is not None else None,
                    can_choose_destination=self.userdb is not None and len(self.userdb.collections()) > 1,
                    pending=len(self.pending_entries()), auto_scan=self.auto_scan,
                    skip_owned=bool(self.settings.get("skip_owned")), skipped=len(self.skipped()))
        key = (len(self.entries), round(total, 2), round(rate), view["lock"], view["foil_default"], self.cam_index,
               (self.entries[-1]["id"], self.entries[-1]["finish"], self.entries[-1]["alt_idx"],
                self.entries[-1].get("printing_uncertain")) if self.entries else None,
               id(self.review), repr(self.typing), self.bg_state, self.bg_menu, meta.get("saved_at"),
               display_currency(self.settings), view["destination"], view["can_choose_destination"], view["pending"],
               repr(view["deck_mode"]), self.auto_scan, view["skip_owned"], view["skipped"], last and last["have"])
        return view, key

    def on_panel_click(self, x, y):
        for x0, y0, x1, y1, action in self.panel_buttons:
            if x0 <= x <= x1 and y0 <= y <= y1:
                keys = dict(prev="[", next="]", foil="f", remove="u", export="e", lock="l", new="n", camera="c",
                            search="s", skip="x", choose="o")
                if action == "view_last":
                    if self.entries:
                        from card_viewer import open_viewer
                        open_viewer(self, self.db.by_id(self.entries[-1]["id"]))
                elif action == "scan_toggle":
                    self.set_auto_scan(not self.auto_scan)
                elif action == "skip_owned":
                    self.toggle_skip()
                elif action == "unskip":
                    self.unskip(self.entries[-1])
                elif action == "show_skipped":
                    from skipped_view import SkippedDialog
                    self.open_dialog(SkippedDialog(self))
                elif action == "add_collection":
                    self.add_to_collection()
                elif action == "finish_deck":
                    self.finish_deck_scan()
                elif action == "pause_deck":
                    self.pause_deck_scan()
                    self.switch_tab("decks")
                elif action == "cancel_commander":
                    deck_id = self.target.deck_id
                    self.target = self.normal_target
                    self.switch_tab("decks")
                    self.decks_screen.open_deck(deck_id)
                elif action == "destination":
                    self.choose_destination()
                elif action == "bg_menu":
                    self.bg_menu = not self.bg_menu
                elif action == "bg_learn":
                    self.learn_background()
                    self.bg_menu = False
                elif action == "bg_clear":
                    self.clear_background()
                elif action == "bg_close":
                    self.bg_menu = False
                elif action in keys:
                    self.on_key(ord(keys[action]))
                elif action.startswith("pick:"):
                    self.choose_candidate(int(action[5:]))
                elif action.startswith("sugg:") and self.typing is not None:
                    self.typing["sel"] = int(action[5:])
                    self.finish_typing()
                return

    # ---- input ----------------------------------------------------------

    def on_mouse(self, event, x, y, flags, _):
        x, y = int(x / Zoom.k), int(y / Zoom.k)  # real -> design pixels
        self.mouse, self._cursor = (x, y), cursor_pos()
        if self.dialog is not None:
            if event == cv2.EVENT_LBUTTONDOWN:
                self.dialog.click(x, y)
            elif event == cv2.EVENT_MOUSEWHEEL and hasattr(self.dialog, "wheel"):
                self.dialog.wheel(wheel_delta(flags))
            if self.dialog is not None and self.dialog.done:
                self.dialog = None
            return
        if y < NAV_H:
            if event == cv2.EVENT_LBUTTONDOWN:
                for x0, y0, x1, y1, action in self._nav_hits:
                    if x0 <= x <= x1 and y0 <= y <= y1:
                        if action[0] == "tab":
                            self.switch_tab(action[1])
                        elif action[0] == "currency":
                            self.set_currency(action[1])
                        elif action[0] == "rate":
                            self.edit_rate()
                        break
            return
        y -= NAV_H
        if self.tab == "collection" and self.collection_screen is not None:
            if event == cv2.EVENT_LBUTTONDOWN:
                self.collection_screen.click(x, y, self._screen_hits)
            elif event == cv2.EVENT_MOUSEWHEEL:
                self.collection_screen.wheel(wheel_delta(flags))
            return
        if self.tab == "decks" and self.decks_screen is not None:
            if event == cv2.EVENT_LBUTTONDOWN:
                self.decks_screen.click(x, y, self._screen_hits)
            elif event == cv2.EVENT_MOUSEWHEEL:
                self.decks_screen.wheel(wheel_delta(flags))
            elif event == cv2.EVENT_MOUSEMOVE and flags & cv2.EVENT_FLAG_LBUTTON:
                self.decks_screen.drag(x, y)  # dragging the list's scrollbar
            elif event == cv2.EVENT_LBUTTONUP:
                self.decks_screen.release()
            return
        if self.tab == "brackets" and self.brackets_screen is not None:
            if event == cv2.EVENT_LBUTTONDOWN:
                self.brackets_screen.click(x, y, self._screen_hits)
            elif event == cv2.EVENT_MOUSEWHEEL:
                self.brackets_screen.wheel(wheel_delta(flags))
            return
        if self.tab == "analyse" and self.analyse_screen is not None:
            if event == cv2.EVENT_LBUTTONDOWN:
                self.analyse_screen.click(x, y, self._screen_hits)
            elif event == cv2.EVENT_MOUSEWHEEL:
                self.analyse_screen.wheel(wheel_delta(flags))
            return
        if self.tab != "scanner":
            return
        self.on_scanner_mouse(event, x, y, flags)

    def on_scanner_mouse(self, event, x, y, flags):
        if x >= VIEW_W:
            if event == cv2.EVENT_LBUTTONDOWN:
                self.on_panel_click(x - VIEW_W, y)
            return
        if not hasattr(self, "scale"):
            return
        cx, cy = int(x / self.scale), int(y / self.scale)
        if event == cv2.EVENT_LBUTTONDOWN:
            self.drag = [cx, cy, cx, cy]
        elif event == cv2.EVENT_MOUSEMOVE and self.drag:
            self.drag[2], self.drag[3] = cx, cy
        elif event == cv2.EVENT_LBUTTONUP and self.drag:
            x0, x1 = sorted((self.drag[0], self.drag[2]))
            y0, y1 = sorted((self.drag[1], self.drag[3]))
            self.drag = None
            if x1 - x0 > 40 and y1 - y0 > 40:
                self.zone = [x0, y0, x1, y1]
                self.settings["zone"] = self.zone
                save_json(SETTINGS_PATH, self.settings)
                self.prev_small = None
                if self.last_frame is not None:
                    self.capture_background(self.last_frame)
                    if y1 - y0 < MIN_ZONE_H:
                        self.set_status("Box is small: move the camera closer so the card looks bigger", YELLOW)
                    else:
                        self.set_status("Box set & empty desk saved (press B again if a card was in it)", GREEN)

    def on_key(self, key):
        if self.dialog is not None:
            self.dialog.key(key)
            if self.dialog.done:
                self.dialog = None
            return True
        if key in F_KEYS:
            self.switch_tab(F_KEYS[key])
            return True
        if self.tab == "collection":
            if self.collection_screen is not None:
                self.collection_screen.key(key)
            return True
        if self.tab == "decks":
            if self.decks_screen is not None:
                self.decks_screen.key(key)
            return True
        if self.tab == "analyse":
            if self.analyse_screen is not None:
                self.analyse_screen.key(key)
            return True
        if self.tab == "brackets" and self.brackets_screen is not None:
            self.brackets_screen.key(key)
        if self.tab != "scanner":
            return True
        return self.on_scanner_key(key)

    def on_scanner_key(self, key):
        if self.typing is not None:
            self.on_typing_key(key)
            return True
        if self.bg_menu:
            ch = chr(key).lower() if 0 <= key < 256 else ""
            if ch == "b":
                self.learn_background()
                self.bg_menu = False
            elif ch == "k":
                self.clear_background()
            elif key == 27 or ch == "q":
                self.bg_menu = False
            return True
        if key in (ord("q"), 27):
            return False
        ch = chr(key).lower() if 0 <= key < 256 else ""
        if self.review is not None:
            if ch in "12345" and ch:
                self.choose_candidate(int(ch) - 1)
            elif ch == "x":
                self.review = None
                self.set_status("Skipped", GREY)
            elif ch == "s":
                self.start_typing("search")
            elif key == 13 and self.review["candidates"]:
                self.choose_candidate(0)
            return True
        if ch == "b":
            self.learn_background()
        elif ch == "k":
            self.clear_background()
        elif key == 32 and self.zone and self.last_frame is not None and not self.busy:
            self.start_scan(self.last_frame, manual=True)
        elif ch == "p":
            self.set_auto_scan(not self.auto_scan)
        elif ch == "o":
            self.choose_printing()
        elif ch == "r":
            self.rescan_copy()
        elif ch == "f":
            self.cycle_finish()
        elif ch == "]":
            self.cycle_printing(1)
        elif ch == "[":
            self.cycle_printing(-1)
        elif key in (8, 0x2E0000, 0x7F) or ch == "u":
            if self.entries:
                gone = self.entries.pop()
                self.save_session()
                self.set_status(f"Removed {ascii_text(self.db.by_id(gone['id'])['name'])}", GREY)
        elif ch == "e":
            self.export()
        elif ch == "c":
            self.open_camera((self.cam_index + 1) % 5)
            save_json(SETTINGS_PATH, self.settings)
        elif ch == "l":
            self.start_typing("lock", self.settings.get("locked_set") or "")
        elif ch == "s":
            self.start_typing("search")
        elif ch == "a":
            self.add_to_collection()
        elif ch == "g":
            foil = self.settings.get("default_finish") == "foil"
            self.settings["default_finish"] = "nonfoil" if foil else "foil"
            save_json(SETTINGS_PATH, self.settings)
            self.set_status(f"New cards default to {'non-foil' if foil else 'FOIL'}", WHITE)
        elif ch == "n" and self.target is not self.normal_target:
            self.set_status("Finish or pause the deck scan first", YELLOW)
        elif ch == "n":
            if time.time() - self.new_list_pressed < 3:
                if self.entries:
                    self.export()
                self.entries = []
                self.save_session()
                self.set_status("Started a new list (old one was exported)", GREEN)
            else:
                self.new_list_pressed = time.time()
                self.set_status("Press N again to export and start a new list", YELLOW)
        return True

    # Typing happens in the scanner window itself (never the terminal, which would
    # freeze the window while it waits).
    def start_typing(self, kind, text=""):
        self.typing = dict(kind=kind, text=text, matches=[], sel=0)
        self.set_status("Type the card name, then ENTER" if kind == "search" else "Type a set code, then ENTER", YELLOW)

    def on_typing_key(self, key):
        t = self.typing
        if key == 27:
            self.typing = None
            self.set_status("Cancelled", GREY)
            return
        if key == 13:
            self.finish_typing()
            return
        if key == UP_KEY:
            t["sel"] = max(0, t["sel"] - 1)
        elif key == DOWN_KEY:
            t["sel"] = min(max(0, len(t["matches"]) - 1), t["sel"] + 1)
        elif key == 8:
            t["text"] = t["text"][:-1]
        elif 32 <= key < 127:
            t["text"] += chr(key)
        else:
            return
        if t["kind"] == "search" and key not in (UP_KEY, DOWN_KEY):
            t["matches"] = self.db.search(t["text"], 5) if len(t["text"].strip()) >= 2 else []
            t["sel"] = 0

    def finish_typing(self):
        t, self.typing = self.typing, None
        if t["kind"] == "lock":
            code = t["text"].strip().lower()
            if code and code not in self.db.set_codes:
                self.set_status(f"Unknown set code '{code}' - press L to try again", RED)
                return
            self.settings["locked_set"] = code or None
            save_json(SETTINGS_PATH, self.settings)
            self.set_status(f"Locked to {code.upper()}" if code else "Set unlocked", GREEN)
            return
        if not t["matches"]:
            self.set_status("No card by that name - press S to try again", RED)
            return
        name = t["matches"][t["sel"]]
        card_img = self.review["card"] if self.review is not None else None
        prints, choice = self.rec.printings_for(name, card_img, "", self.settings.get("locked_set"))
        self.review = None
        if prints:
            beep("dup" if self.add_card(prints, card_img, "typed", choice) == "duplicate" else True)

    def refresh(self):
        if self.last_frame is not None:
            self.show(self.last_frame)
            cv2.waitKey(1)

    # ---- main loop ------------------------------------------------------

    def run(self):
        cv2.namedWindow(WIN, cv2.WINDOW_NORMAL | cv2.WINDOW_FREERATIO)
        cv2.resizeWindow(WIN, VIEW_W + PANEL_W, NAV_H + VIEW_H + FOOTER_H)
        maximise(WIN)
        cv2.setMouseCallback(WIN, self.on_mouse)
        if not self.zone:
            self.set_status("Drag a box where cards will land", WHITE)
        elif self.bg_state == "ok":
            self.set_status("Ready - background loaded. Scanner is OFF: press Start Scan (P) when ready", GREEN)
        elif self.bg_state == "stale":
            self.set_status("Background is for a different camera/box - clear the box and press B", YELLOW)
        else:
            self.set_status("No background yet - clear the box and press B (or Background > Learn)", YELLOW)
        fails = 0
        while True:
            ok, frame = self.cap.read()
            if not ok:
                fails += 1
                frame = self.last_frame if self.last_frame is not None else np.zeros((720, 1280, 3), np.uint8)
                if fails == 30:
                    self.set_status(f"Camera {self.cam_index} not giving a picture - press C", RED)
            else:
                fails = 0
                self.last_frame = frame
                if self.zone:
                    h, w = frame.shape[:2]
                    x0, y0, x1, y1 = self.zone
                    if x1 > w or y1 > h:  # camera resolution changed
                        self.zone = None
                    elif self.background is not None and self.tab == "scanner":
                        if not self.bg_verified:
                            self.verify_background(frame)
                        if self.background is not None:
                            self.update_trigger(frame)
            while not self.results.empty():
                self.handle_result(self.results.get())
            self.changed_elsewhere()
            self.show(frame)
            key = cv2.waitKeyEx(1)
            if self.updating or (key != -1 and not self.on_key(key)):
                break
            if cv2.getWindowProperty(WIN, cv2.WND_PROP_VISIBLE) < 1:
                break
        self.save_session()
        save_json(SETTINGS_PATH, self.settings)
        if self.userdb is not None:
            self.userdb.close()
        self.cap.release()
        cv2.destroyAllWindows()
        print(f"Saved {len([e for e in self.entries if not e.get('skipped')])} cards. Press E next time to export, or they'll still be here.")


def place(canvas, img, x, y):
    """Copy img onto canvas at (x, y); whatever sticks out (rounding) is cut off."""
    h, w = min(img.shape[0], canvas.shape[0] - y), min(img.shape[1], canvas.shape[1] - x)
    canvas[y:y + h, x:x + w] = img[:h, :w]


def maximise(title):
    """Open the window over the whole screen (Windows)."""
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes
        u = ctypes.WinDLL("user32")
        u.FindWindowW.argtypes, u.FindWindowW.restype = [wintypes.LPCWSTR, wintypes.LPCWSTR], wintypes.HWND
        u.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
        u.ShowWindow(u.FindWindowW("Main HighGUI class", title), 3)  # SW_MAXIMIZE


def cursor_pos():
    """Where the mouse is on the whole screen (Windows), or None."""
    if os.name != "nt":
        return None
    import ctypes
    from ctypes import wintypes
    pt = wintypes.POINT()
    return (pt.x, pt.y) if ctypes.windll.user32.GetCursorPos(ctypes.byref(pt)) else None


def cursor_moved(old, far=60):
    """True if the mouse is far from where the window last heard of it."""
    now = cursor_pos()
    return now is not None and max(abs(now[0] - old[0]), abs(now[1] - old[1])) > far


def set_pointer(kind, _now=[None]):
    """The mouse pointer over the app's window: 'arrow' or 'hand' (OpenCV's own is a cross). Windows only."""
    if os.name != "nt" or _now[0] == kind:
        return
    import ctypes
    from ctypes import wintypes
    u = ctypes.WinDLL("user32")
    u.FindWindowW.argtypes, u.FindWindowW.restype = [wintypes.LPCWSTR, wintypes.LPCWSTR], wintypes.HWND
    u.GetWindow.argtypes, u.GetWindow.restype = [wintypes.HWND, wintypes.UINT], wintypes.HWND
    u.LoadCursorW.argtypes, u.LoadCursorW.restype = [wintypes.HINSTANCE, ctypes.c_void_p], ctypes.c_void_p
    set_class = getattr(u, "SetClassLongPtrW", u.SetClassLongW)  # (32-bit Windows only has the second)
    set_class.argtypes, set_class.restype = [wintypes.HWND, ctypes.c_int, ctypes.c_void_p], ctypes.c_void_p
    frame = u.FindWindowW("Main HighGUI class", WIN)
    picture = frame and u.GetWindow(frame, 5)  # GW_CHILD: the part OpenCV draws in
    if not picture:
        return  # no window yet: try again on the next frame
    cursor = u.LoadCursorW(None, {"arrow": 32512, "hand": 32649}[kind])
    for w in (frame, picture):
        set_class(w, -12, cursor)  # GCLP_HCURSOR
    _now[0] = kind


def wheel_delta(flags):
    """Mouse-wheel amount from an OpenCV mouse event (+ = away from you / up). OpenCV 5's
    Python module no longer has cv2.getMouseWheelDelta, so decode the high 16 bits
    (a signed number) ourselves."""
    if hasattr(cv2, "getMouseWheelDelta"):
        return cv2.getMouseWheelDelta(flags)
    d = (int(flags) >> 16) & 0xFFFF
    return d - 0x10000 if d >= 0x8000 else d


def put(img, text, org, color, scale):
    """Text on a dark box, so it stays readable over the camera picture."""
    scale *= Zoom.k
    (w, h), base = cv2.getTextSize(text, cv2.FONT_HERSHEY_SIMPLEX, scale, 1)
    x, y = org
    cv2.rectangle(img, (x - 3, y - h - 4), (x + w + 3, y + base + 2), (28, 28, 28), -1)
    cv2.putText(img, text, org, cv2.FONT_HERSHEY_SIMPLEX, scale, color, 1, cv2.LINE_AA)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Webcam MTG card scanner")
    ap.add_argument("--camera", type=int, help="webcam number (0, 1, 2...)")
    app = Scanner(ap.parse_args())
    app.offer_update()
    app.run()
    if app.updating:  # in its own window, because the list can't be replaced while this program has it open
        subprocess.Popen([sys.executable, os.path.join(HERE, "update_db.py"), "--open-app"],
                         creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0))
