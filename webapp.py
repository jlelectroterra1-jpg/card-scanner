"""Your decks as a web app for this PC and your phone (same Wi-Fi). It only looks: nothing here can change your data.

    python webapp.py            (or double-click "Start Web App.bat")

Pages are in phone/. The databases are opened read-only for each request.
"""
import ipaddress
import json
import os
import re
import socket
import sqlite3
import sys
import threading
import time
import traceback
import webbrowser
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

import requests

import brackets
import deckrules
from currency import money
from decks import DeckStore
from userdb import CARDS_DB_PATH, USER_DB_PATH, UserDB

HERE = os.path.dirname(os.path.abspath(__file__))
PAGES = os.path.join(HERE, "phone")
DATA = os.path.join(HERE, "data")
TOKENS_PATH = os.path.join(DATA, "tokens.json")
PORT = 8770
HEADERS = {"User-Agent": "HomeCardScanner/0.8", "Accept": "application/json"}
IN_DECK = ("commander", "partner", "main")
TYPES = ("Land", "Creature", "Planeswalker", "Battle", "Instant", "Sorcery", "Artifact", "Enchantment")

_token_lock = threading.Lock()


class ReadOnlyDB(UserDB):
    def __init__(self, path):  # not UserDB's own: that one may upgrade the file
        self.path = path
        self.conn = sqlite3.connect("file:" + path.replace("\\", "/").replace("%", "%25").replace("#", "%23") + "?mode=ro",
                                    uri=True, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row


def front_type(type_line):
    front = (type_line or "").split(" // ")[0]
    return next((t for t in TYPES if t in front), "Other")


def stats(rows):
    """Mana curve (0 to 7+), average, card types and colours of the costs. rows: qty, type_line, cmc, cost."""
    curve, types, pips, total, spells = [0] * 8, {}, {}, 0.0, 0
    for r in rows:
        t = front_type(r["type_line"])
        types[t] = types.get(t, 0) + r["qty"]
        if t == "Land":
            continue
        curve[min(7, int(r["cmc"]))] += r["qty"]
        total, spells = total + r["cmc"] * r["qty"], spells + r["qty"]
        for symbol in re.findall(r"\{([^}]+)\}", r["cost"]):
            for ch in symbol:
                if ch in "WUBRG":
                    pips[ch] = pips.get(ch, 0) + r["qty"]
    return dict(curve=curve, average=round(total / spells, 2) if spells else 0,
                types=sorted(types.items(), key=lambda t: -t[1]), pips=[(c, pips[c]) for c in "WUBRG" if c in pips])


class Decks:
    def __init__(self, user_db=USER_DB_PATH, cards_db=CARDS_DB_PATH):
        self.db = ReadOnlyDB(user_db)
        self.store = DeckStore(self.db, cards_db)
        try:
            with open(os.path.join(DATA, "settings.json"), encoding="utf-8") as f:
                self.settings = json.load(f)
        except (OSError, ValueError):
            self.settings = {}

    def close(self):
        self.db.close()

    def money(self, usd):
        return money(usd, self.settings, 0 if usd >= 100 else 2)

    def art(self, card):
        return ((card or {}).get("image_normal") or "").replace("/normal/", "/art_crop/")

    def list(self):
        out, found = [], brackets.of_decks(self.db.conn)
        for d in self.store.deck_list():
            card = self.store.card(d.get("commander_scryfall_id")) or {}
            rows = self.db.conn.execute("""SELECT s.color_identity FROM deck_cards dc JOIN scry.cards s ON s.id = dc.scryfall_id
                                           WHERE dc.deck_id = ? AND dc.role IN ('commander', 'partner')""", (d["deck_id"],))
            count = self.db.conn.execute("""SELECT COALESCE(SUM(quantity), 0) FROM deck_cards WHERE deck_id = ?
                                            AND role IN ('commander', 'partner', 'main')""", (d["deck_id"],)).fetchone()[0]
            out.append(dict(id=d["deck_id"], name=d["name"], count=count, value=self.money(d["value"]), art=self.art(card),
                            commander=card.get("name") or "", bracket=self.bracket(found.get(d["deck_id"])), colours=deckrules.colour_identity(*(r[0] for r in rows))))
        return out

    def bracket(self, b):
        b = b or dict(number=0, why=[], explain=[], checked=False, changers=[])
        n = b["number"]
        return dict(number=n, label=brackets.SHORT.get(n, ""), group=brackets.GROUPS[n], why=b["why"], explain=b["explain"], checked=b["checked"],
                    changers=len(b["changers"]), rules=brackets.RULES.get(n, []))

    def shown_combos(self, b, main):
        ids = {r["name"]: r["scryfall_id"] for r in main}
        return [dict(title=brackets.title(c), strong=c["strong"], grade=brackets.STRONG if c["strong"] else brackets.MILD, does=c["does"], needs=c["needs"],
                     how=c["how"].split("\n"), cards=[dict(id=ids[n], name=n) for n in c["cards"] if n in ids]) for c in (b or {}).get("combos", [])]

    def combos(self):
        """Look up the two-card combos of new or changed decks, if the owner said yes to that in the PC app."""
        allowed = self.db.meta_get("player_stats") == "yes"
        return dict(allowed=allowed, done=allowed and brackets.look_up(brackets.of_decks(self.db.conn)))

    def rules(self):
        return dict(date=brackets.RULES_DATE, updated=brackets.updated(),
                    brackets=[dict(number=n, name=brackets.NAMES[n], rules=r) for n, r in brackets.RULES.items()],
                    changers=[{k: c[k] for k in ("id", "name", "fast", "owned", "free", "decks")}
                              for c in brackets.changer_list(self.db.conn)])

    def _cards(self, deck_id):
        rows = self.store.deck_cards(deck_id)
        names = sorted({r["card_name"] for r in rows})
        info = {r["name"]: dict(r) for r in self.db.conn.execute(
            f"SELECT * FROM scry.oracle_cards WHERE name IN ({','.join('?' * len(names))})", names)}
        for r in rows:
            i = info.get(r["card_name"]) or {}
            r.update(name=r["card_name"], qty=r["quantity"], cmc=float(i.get("cmc") or 0), cost=i.get("mana_cost") or "",
                     type_line=r["type_line"] or i.get("type_line"), text=i.get("oracle_text") or "",
                     changer=bool(i.get("game_changer")), oracle_id=i.get("oracle_id") or r["oracle_id"])
        return rows

    def deck(self, deck_id):
        info = self.db.deck(deck_id)
        if not info:
            return None
        rows = self._cards(deck_id)
        main = [r for r in rows if r["role"] in IN_DECK]
        groups = {}
        for r in sorted(rows, key=lambda r: (r["cmc"], r["name"])):
            title = {"commander": "Commander", "partner": "Commander", "sideboard": "Sideboard", "maybe": "Maybe",
                     "companion": "Companion"}.get(r["role"]) or front_type(r["type_line"])
            groups.setdefault(title, []).append(dict(
                id=r["scryfall_id"], name=r["name"], qty=r["qty"], price=self.money(r["price"]) if r["price"] else "",
                foil=r["finish"] in ("foil", "etched"), changer=r["changer"], missing=r["ownership"] == "missing"))
        order = ["Commander", "Companion", "Creature", "Planeswalker", "Battle", "Instant", "Sorcery", "Artifact", "Enchantment",
                 "Other", "Land", "Sideboard", "Maybe"]
        found = brackets.of_decks(self.db.conn, deck_id).get(deck_id)
        leaders = [r for r in main if r["role"] in ("commander", "partner")]
        return dict(id=deck_id, name=info["name"], count=sum(r["qty"] for r in main),
                    value=self.money(sum(r["value"] for r in main)), art=self.art(leaders[0] if leaders else None),
                    colours=deckrules.colour_identity(*(r["color_identity"] for r in leaders)),
                    bracket=self.bracket(found),
                    combos=self.shown_combos(found, main),
                    leaders=[dict(id=r["scryfall_id"], name=r["name"]) for r in leaders],
                    groups=[dict(name=g, count=sum(c["qty"] for c in groups[g]), cards=groups[g]) for g in order if g in groups],
                    **stats(main))

    def tokens(self, deck_id):
        try:
            return dict(tokens=deck_tokens([r for r in self._cards(deck_id) if r["role"] in IN_DECK]))
        except (requests.RequestException, ValueError, KeyError) as e:
            print(f"Tokens: {e}")
            return dict(tokens=None)


def scryfall(ids):
    """Scryfall's documented collection request, 75 cards at a time. ids: [{'id': ...} or {'oracle_id': ...}]"""
    out = []
    for i in range(0, len(ids), 75):
        r = requests.post("https://api.scryfall.com/cards/collection", json=dict(identifiers=ids[i:i + 75]), headers=HEADERS, timeout=20)
        r.raise_for_status()
        out += r.json()["data"]
        time.sleep(0.1)  # Scryfall asks for a short pause between requests
    return out


def deck_tokens(cards):
    """[dict(name, pt, image, made_by)] - the tokens these cards make. Each card is looked up once and remembered."""
    with _token_lock:
        try:
            with open(TOKENS_PATH, encoding="utf-8") as f:
                known = json.load(f)
        except (OSError, ValueError):
            known = {}
        new = sorted({c["oracle_id"] for c in cards if c["oracle_id"]} - set(known))
        if new:
            parts = {o: [] for o in new}
            for c in scryfall([dict(oracle_id=o) for o in new]):
                oid = c.get("oracle_id") or (c.get("card_faces") or [{}])[0].get("oracle_id")
                parts[oid] = [p["id"] for p in c.get("all_parts") or [] if p["component"] == "token"]
            looks = {}
            for t in scryfall([dict(id=i) for i in sorted({i for p in parts.values() for i in p})]):
                face = t if "image_uris" in t else (t.get("card_faces") or [{}])[0]
                looks[t["id"]] = dict(key=t.get("oracle_id") or t["id"], name=t["name"], type=t.get("type_line") or "",
                                      pt=f"{t['power']}/{t['toughness']}" if t.get("power") else "",
                                      image=(face.get("image_uris") or {}).get("normal"))
            known.update({o: [looks[i] for i in p if i in looks] for o, p in parts.items()})
            with open(TOKENS_PATH + ".part", "w", encoding="utf-8") as f:
                json.dump(known, f)
            os.replace(TOKENS_PATH + ".part", TOKENS_PATH)
    out = {}
    for c in cards:
        for t in known.get(c["oracle_id"], []):
            made = out.setdefault(t["key"], dict(t, made_by=[]))["made_by"]
            if c["name"] not in made:
                made.append(c["name"])
    return sorted(out.values(), key=lambda t: (-len(t["made_by"]), t["name"]))


def allowed(client, host):
    """Only this PC and the home network, and only by address (so a website can't reach in through a made-up name)."""
    name = re.sub(r":\d+$", "", host or "").strip("[]")
    try:
        return ipaddress.ip_address(client).is_private and (name == "localhost" or ipaddress.ip_address(name).is_private)
    except ValueError:
        return False


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *a, **k):
        super().__init__(*a, directory=PAGES, **k)

    def log_message(self, *a):
        pass

    def end_headers(self):
        self.send_header("X-Content-Type-Options", "nosniff")
        if not self.path.startswith("/img/"):
            self.send_header("Cache-Control", "no-cache")
        super().end_headers()

    def send(self, body, kind="application/json", status=200, **headers):
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        for k, v in headers.items():
            self.send_header(k.replace("_", "-"), v)
        self.end_headers()
        self.wfile.write(body)

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        if not allowed(self.client_address[0], self.headers.get("Host")):
            return self.send_error(403)
        path = self.path.split("?")[0]
        try:
            if path == "/icon.png":
                with open(os.path.join(HERE, "web", "icon-192.png"), "rb") as f:
                    return self.send(f.read(), "image/png")
            if path == "/qr.png":
                return self.send(qr(address()), "image/png")
            if path == "/api/address":
                return self.send(json.dumps(address()).encode())
            m = re.fullmatch(r"/(img|api)/([\w-]+)(?:/(\d+))?", path)
            if not m:
                return super().do_GET()
            db = Decks()
            try:
                if m[1] == "img":
                    return self.picture(db, m[2])
                deck_id = int(m[3] or 0)
                make = dict(decks=db.list, combos=db.combos, rules=db.rules, deck=lambda: db.deck(deck_id), tokens=lambda: db.tokens(deck_id)).get(m[2])
                data = make and make()
            finally:
                db.close()
            if data is None:
                return self.send(b'{"error": "That deck is not here any more."}', status=404)
            self.send(json.dumps(data).encode())
        except ConnectionError:
            pass  # the phone went away
        except Exception:  # noqa: BLE001
            traceback.print_exc()
            self.send(b'{"error": "Something went wrong on the PC. Its window says what."}', status=500)

    def picture(self, db, card_id):
        """The picture already on this PC, or Scryfall's own address for it."""
        for folder in ("img_large", "img"):
            path = os.path.join(DATA, folder, card_id + ".jpg")
            if os.path.exists(path):
                with open(path, "rb") as f:
                    return self.send(f.read(), "image/jpeg", Cache_Control="max-age=604800")
        url = (db.store.card(card_id) or {}).get("image_normal")
        if not url:
            return self.send_error(404)
        self.send(b"", "text/plain", 302, Location=url)


def address():
    """Where the phone finds this PC. (Connecting a UDP socket sends nothing; it only picks the network card.)"""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("192.0.2.1", 9))
            ip = s.getsockname()[0]
        except OSError:
            ip = "127.0.0.1"
    return f"http://{ip}:{PORT}"


def qr(text):
    import cv2
    code = cv2.QRCodeEncoder.create().encode(text)
    code = cv2.resize(cv2.copyMakeBorder(code, 2, 2, 2, 2, cv2.BORDER_CONSTANT, value=255), None, fx=8, fy=8,
                      interpolation=cv2.INTER_NEAREST)
    return cv2.imencode(".png", code)[1].tobytes()


class Server(ThreadingHTTPServer):
    allow_reuse_address = False  # on Windows, reuse would let two copies run on one port
    daemon_threads = True


if __name__ == "__main__":
    here = f"http://localhost:{PORT}"
    quiet = "--no-browser" in sys.argv
    try:
        server = Server(("0.0.0.0", PORT), Handler)
    except OSError:
        print("The web app is already running. Opening it.")
        if not quiet:
            webbrowser.open(here)
        sys.exit()
    print(f"Your decks are open.\n\n  On this PC:     {here}\n  On your phone:  {address()}   (same Wi-Fi)\n\n"
          "Keep this window open while you use it. Close it to stop.")
    if not quiet:
        webbrowser.open(here)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
