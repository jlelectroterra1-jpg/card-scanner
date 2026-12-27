"""Keeps this PC's decks and cards and the ones on the website (online.py) the same.

The web app on the PC does it, in the background: it remembers what both sides looked like when they last matched.
Only one side changed since: the other side gets a copy. Both changed: nothing is touched, and a page asks which one is right.
The card list (cards.db: prices and sets, made by Update Prices) only goes from the PC to the website.
Each write first checks, inside the same transaction, that the side being written still is what it was thought to be.
"""
import hashlib
import json
import os
import threading
import time
import urllib.error
import urllib.request
import zlib
from collections import Counter
from contextlib import closing

import userdb
from userdb import CARDS_DB_PATH, UserDB, UserDBError

SITE = os.environ.get("CARDS_SITE") or "https://zerkie.pythonanywhere.com"
PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "website.json")  # holds the key: never in Git
OWN = {"card_role_cache", "schema_migrations"}  # each side makes these itself
OWN_META = "role_cache_stamp"
LOOK, REST = 5, 60  # seconds between looks at this PC's file, and at the website
KEEP = 10  # backups made before the website changed this PC
MOST = 100_000_000  # bytes, unpacked
PIECE = 2_000_000  # bytes of the packed card list sent at once
TRY_AGAIN = 3600  # seconds, when sending the card list did not work


# ---- one side's cards and decks as text (used here and on the website)

def _tables(c):
    return {t: [r[1] for r in c.execute(f"PRAGMA table_info({t})")] for (t,) in
            c.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name").fetchall() if t not in OWN}


def dump(c):
    rows = {t: [list(r) for r in c.execute(f"SELECT {', '.join(cols)} FROM {t} ORDER BY rowid")] for t, cols in _tables(c).items()}
    rows["meta"] = [r for r in rows["meta"] if r[0] != OWN_META]
    return json.dumps(dict(version=c.execute("PRAGMA user_version").fetchone()[0], rows=rows), separators=(",", ":"))


def mark(text):
    return hashlib.sha256(text.encode()).hexdigest()


def read(db):
    """(mark, text) of the whole file at one moment"""
    db.conn.execute("BEGIN")
    try:
        text = dump(db.conn)
    finally:
        db.conn.execute("COMMIT")
    return mark(text), text


def about(text):
    """What the page shows about one side"""
    rows = json.loads(text)["rows"]
    # collection_items columns: the 11th is the quantity
    return dict(cards=sum(r[10] for r in rows["collection_items"]), decks=len(rows["decks"]))


def _seen(db_columns, text):
    """What a person would call the cards and decks: {(what, name, ...): how many}, without dates, prices and history"""
    rows, out = json.loads(text)["rows"], Counter()
    of = lambda t: [dict(zip(db_columns[t], r)) for r in rows[t]]  # noqa: E731
    for r in of("collection_items"):
        out["card", r["card_name"], r["scryfall_id"], r["finish"], r["condition"], r["language"], r["collection_id"]] += r["quantity"]
    names = {r["id"]: r["name"] for r in of("decks")}
    for i, name in names.items():
        out["deck", name, i] += 1
    for r in of("deck_cards"):
        out["deck", names[r["deck_id"]], r["deck_id"], r["card_name"], r["scryfall_id"], r["finish"], r["role"]] += r["quantity"]
    for r in of("collections"):
        out["binder", r["name"], r["id"]] += 1
    for card, finish, n in json.loads(dict(rows["meta"]).get("wishlist") or "[]"):
        out["wish", card, finish] += n
    return out


def only_in(columns, a, b):
    """What a has and b has not, in words"""
    more = _seen(columns, a) - _seen(columns, b)
    cards, decks = Counter(), sorted({k[1] for k in more if k[0] == "deck"})
    for k, n in more.items():
        if k[0] == "card":
            cards[k[1]] += n
    out = [f"{n} × {name}" for name, n in sorted(cards.items())] + [f"deck {name}" for name in decks]
    out += [f"binder {k[1]}" for k in sorted(k for k in more if k[0] == "binder")]
    wishes = sum(n for k, n in more.items() if k[0] == "wish")
    out += [f"{wishes} on the wishlist"] if wishes else []
    return out[:6] + ([f"{len(out) - 6} more"] if len(out) > 6 else [])


def write(db, was, text):
    """Make this side the same as text, but only if it still is what it was. All or nothing."""
    said = json.loads(text)
    with db.transaction() as c:
        if mark(dump(c)) != was:
            raise UserDBError("the cards changed in the meantime. Try again")
        tables = _tables(c)
        if said["version"] != db.version or set(said["rows"]) != set(tables):
            raise UserDBError("the PC and the website run different versions of the app")
        c.execute("PRAGMA defer_foreign_keys = ON")
        triggers = c.execute("SELECT name, sql FROM sqlite_master WHERE type = 'trigger'").fetchall()  # they would change the dates
        for name, _ in triggers:
            c.execute(f"DROP TRIGGER {name}")
        for t in tables:
            c.execute(f"DELETE FROM {t}" + (f" WHERE key != '{OWN_META}'" if t == "meta" else ""))
        for t, cols in tables.items():
            c.executemany(f"INSERT INTO {t} ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})", said["rows"][t])
        for _, sql in triggers:
            c.execute(sql)
        if dump(c) != text:
            raise UserDBError("the copy was not exact, so nothing was changed")


def pack(text):
    return zlib.compress(text.encode())


def unpack(data):
    z = zlib.decompressobj()
    text = z.decompress(data, MOST)
    if z.unconsumed_tail or not z.eof:
        raise ValueError("too big, or cut off")
    return text.decode()


# ---- the PC's side

LOCK = threading.RLock()


def load():
    try:
        with open(PATH, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return {}


def save(s):
    part = PATH + ".part"
    with open(part, "w", encoding="utf-8") as f:
        json.dump(s, f)
    os.replace(part, PATH)


def call(key, what, body=None):
    ask = urllib.request.Request(f"{SITE}/api/match/{what}", data=body, headers={"X-Key": key, "User-Agent": "CardScanner", "Content-Type": "application/octet-stream"})
    try:
        with urllib.request.urlopen(ask, timeout=60) as r:
            return r.read(MOST)
    except urllib.error.HTTPError as e:
        if e.code == 401:
            raise UserDBError("the website does not know this PC any more. Match them again") from e
        try:
            said = json.loads(e.read())["error"]
        except (ValueError, KeyError, TypeError):
            said = "the website has a problem. It tries again by itself"
        raise UserDBError(said) from e
    except OSError as e:
        raise UserDBError("no internet, or the website is off. It tries again by itself") from e


def _backup(path):
    userdb.backup_database(path, "before-website")
    old = sorted(f for f in os.listdir(userdb.BACKUP_DIR) if "-before-website" in f)
    for f in old[:-KEEP]:
        os.remove(os.path.join(userdb.BACKUP_DIR, f))


def step(path, keep=None):
    """Match once. keep: "pc" or "website", the answer to "which one is right?". Returns what happened."""
    with LOCK:
        s = load()
        if not s.get("key"):
            return None
        there, chosen = json.loads(call(s["key"], 0)), keep
        with closing(UserDB(path)) as db:
            here, text = read(db)
            mine = about(text)
            known = {s.get("base"), s.get("sent")}
            if here == there["mark"]:
                did = "same"
            elif there["version"] != db.version:
                raise UserDBError("the PC and the website run different versions of the app")
            else:
                to = "website" if there["mark"] in known else "pc" if here == s.get("base") else None  # the side that gets a copy
                if to and not keep:  # most of the cards gone at once is more likely a fault than a wish
                    new, old = (mine, there) if to == "website" else (there, mine)
                    if new["cards"] * 2 < old["cards"] or new["decks"] * 2 < old["decks"]:
                        to = None
                if keep:
                    to = "website" if keep == "pc" else "pc"
                if not to:
                    theirs, columns = unpack(call(s["key"], 1)), _tables(db.conn)
                    mine["only"], more = only_in(columns, text, theirs), only_in(columns, theirs, text)
                    if not mine["only"] and not more:  # only dates or history differ: nothing to ask, the PC knows most
                        to, keep = "website", "pc"
                if not to:
                    s.update(ask=dict(pc=mine, website=dict(cards=there["cards"], decks=there["decks"], only=more), marks=[here, there["mark"]]), error=None)
                    save(s)
                    return "ask"
                if chosen and [here, there["mark"]] != (s.get("ask") or {}).get("marks"):
                    step(path)  # the page then shows how it is now
                    raise UserDBError("something changed just now. Look again and choose")
                if to == "website":
                    s["sent"] = here  # if the answer gets lost, we still know what we sent
                    save(s)
                    call(s["key"], 1, pack(json.dumps(dict(was=there["mark"], keep=bool(keep), text=text))))
                else:
                    text = unpack(call(s["key"], 1))
                    if mark(text) != there["mark"]:
                        raise UserDBError("the website changed in the meantime. It tries again by itself")
                    _backup(path)
                    write(db, here, text)
                    here = there["mark"]
                did = to
        s.update(base=here, sent=None, ask=None, error=None, at=time.time())
        save(s)
        return did


LIST = dict(stamp=None, mark=None, wait=0.0, says=None)  # this PC's cards.db as last seen, and what the page says about it


def file_mark(path):
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def send_list(cards_db=CARDS_DB_PATH):
    """After Update Prices: the website gets the same card list. Returns True when it was sent."""
    key = load().get("key")
    if not key or time.monotonic() < LIST["wait"] or not os.path.exists(cards_db):
        return False
    LIST["wait"] = time.monotonic() + TRY_AGAIN  # taken back below when all is well
    try:
        there = json.loads(call(key, 0))
        st = os.stat(cards_db)
        if LIST["stamp"] != (st.st_mtime_ns, st.st_size):
            LIST.update(stamp=(st.st_mtime_ns, st.st_size), mark=file_mark(cards_db))
        sent = bool(there["owner"] and there["list"] != LIST["mark"])
        if sent:
            LIST["says"] = "sending"
            with open(cards_db, "rb") as f:
                data = f.read()
            name, packed = hashlib.sha256(data).hexdigest(), zlib.compress(data)
            pieces = range(0, len(packed), PIECE)
            for i in pieces:
                call(key, f"2?mark={name}&at={i}&all={len(packed)}&made={int(st.st_mtime)}", packed[i:i + PIECE])
        LIST.update(wait=0.0, says=None)
        return sent
    except Exception as e:  # noqa: BLE001
        LIST["says"] = "failed"
        print(f"Sending the card list: {e}")
        return False


def list_is_there(cards_db=CARDS_DB_PATH):
    """The website has the card list of this PC (send_list ran after the last change)."""
    st = os.stat(cards_db)
    return LIST["stamp"] == (st.st_mtime_ns, st.st_size) and LIST["says"] is None


def state():
    s = load()
    return dict(list=LIST["says"], on=bool(s.get("key")), name=s.get("name"), site=SITE, ask=s.get("ask"), error=s.get("error"), at=s.get("at"))


def page(path, said):
    """The buttons on the Website page."""
    do = said.get("do")
    if do in ("who", "connect"):
        key = str(said.get("key"))
        who = json.loads(call(key, 0))["name"]
        if do == "who":
            return dict(name=who)
        with LOCK:
            save(dict(key=key, name=who))
        tried(path)
    elif do == "stop":
        with LOCK:
            save({})
    elif do == "keep":
        if said.get("side") not in ("pc", "website"):
            return None
        step(path, said["side"])
    elif do == "now":
        tried(path)
    elif do != "state":
        return None
    return state()


def tried(path):
    """step(), with what went wrong kept for the page. Returns False then."""
    try:
        step(path)
        return True
    except Exception as e:  # noqa: BLE001
        if not isinstance(e, UserDBError):
            import traceback
            traceback.print_exc()
        text = str(e) if isinstance(e, UserDBError) else "something went wrong. It tries again by itself"
        with LOCK:
            s = load()
            if s.get("key"):
                s["error"] = text[:1].upper() + text[1:]
                save(s)
        return False


def _stamp(path):
    out = []
    for f in (path, path + "-wal"):
        try:
            st = os.stat(f)
            out.append((st.st_mtime_ns, st.st_size))
        except FileNotFoundError:
            out.append(None)
    return out


def run(path, also):
    done, last, before, busy = None, 0.0, None, False
    while True:
        now = _stamp(path)
        # a change here goes out once the file is quiet; the website is looked at every minute
        if time.monotonic() - last > (LOOK if busy else REST) or (now != done and now == before and time.monotonic() - last > LOOK):
            tried(path)
            send_list()
            busy = also(path)  # Claude at work for the website: match more often, so its answer never meets an older copy
            done, last = _stamp(path), time.monotonic()
        before = now
        time.sleep(LOOK)


def start(path, also=lambda path: False):
    threading.Thread(target=run, args=(path, also), daemon=True).start()
