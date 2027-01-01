"""The web app without your PC: a small website where each person signs in and has their own decks and cards.
It does not ask Claude and plays no test games; those need the PC. sync.py on the PC keeps both copies the same.

    python online.py invite Sam   a link with which Sam picks a password (again for the same name: a new password)
    python online.py load John    put a copy of this PC's decks and cards in John's empty account
    python online.py              try it here, on http://localhost:8780

A Python host runs `application`. Everybody's own file is data/online/<number>.db; the accounts are in data/online/people.db.
"""
import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import sys
import time
import traceback
import zlib
from contextlib import closing
from urllib.parse import parse_qs

import advisor
import brackets
import sync
import userdb
import webapp
from userdb import USER_DB_PATH, UserDB, UserDBError

HOME = os.environ.get("CARDS_ONLINE") or os.path.join(webapp.DATA, "online")
PORT = 8780
DAY = 86400
INVITE_DAYS, STAY_DAYS = 7, 90  # how long a link works; how long you stay signed in without a visit
SHORTEST = 10  # letters in a password
TRIES, TRY_SECONDS = 10, 900  # wrong passwords for one name before it must wait
MAX_COPY = 20_000_000  # bytes, a packed copy from somebody's PC
MAX_SAID = 2000  # bytes, from somebody who is not signed in
DOES = ("scan", "build", "cards", "binders", "wish", "decks", "swap", "no", "undo", "delete", "say", "ask", "weaker", "replace", "test", "check", "edhrec", "prices")  # the buttons of the page
BACKUPS = 3  # kept for each person
FILES = {"/": ("index.html", "text/html; charset=utf-8"), "/app.js": ("app.js", "text/javascript; charset=utf-8"),
         "/print.js": ("print.js", "text/javascript; charset=utf-8"), "/style.css": ("style.css", "text/css; charset=utf-8"), "/icon.png": (os.path.join("..", "web", "icon-192.png"), "image/png")}
HERE = os.path.dirname(os.path.abspath(__file__))
SCANNER_KINDS = dict(html="text/html; charset=utf-8", js="text/javascript; charset=utf-8", css="text/css; charset=utf-8", json="application/json; charset=utf-8",
                     png="image/png", onnx="application/octet-stream", bin="application/octet-stream")
# the scanner's two libraries come from jsdelivr; the page checks their fingerprints. OpenCV cannot start without unsafe-eval
SCANNER_GUARD = {"Content-Security-Policy": "default-src 'self'; script-src 'self' blob: 'unsafe-eval' https://cdn.jsdelivr.net/npm/onnxruntime-web@1.30.0/ "
                 "https://cdn.jsdelivr.net/npm/@techstark/opencv-js@4.12.0-release.1/; connect-src 'self' blob: data: https://cdn.jsdelivr.net https://api.scryfall.com "
                 "https://*.scryfall.io; img-src 'self' blob: data: https://*.scryfall.io; media-src 'self' blob:; worker-src 'self' blob:; "
                 "style-src 'self' 'unsafe-inline'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'"}
SAYS = {200: "200 OK", 400: "400 Bad Request", 401: "401 Unauthorized", 403: "403 Forbidden", 404: "404 Not Found",
        409: "409 Conflict", 500: "500 Internal Server Error"}


UserDB.journal = "DELETE"  # no side files: those need a real local disk, and a website's disk is often a shared one


class No(Exception):
    """Something the person can fix; the page shows the text."""


# shortcut: one folder for everybody, told apart by the number in front of the name
userdb.BACKUP_DIR = os.path.join(HOME, "backups")


def people():
    os.makedirs(HOME, exist_ok=True)
    c = sqlite3.connect(os.path.join(HOME, "people.db"), timeout=10, isolation_level=None)
    c.executescript("""
        CREATE TABLE IF NOT EXISTS people(id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL UNIQUE COLLATE NOCASE, password TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS invites(name TEXT PRIMARY KEY COLLATE NOCASE, code TEXT NOT NULL, until REAL NOT NULL);
        CREATE TABLE IF NOT EXISTS visits(key TEXT PRIMARY KEY, person INTEGER NOT NULL, seen REAL NOT NULL);
        CREATE TABLE IF NOT EXISTS pcs(person INTEGER PRIMARY KEY, key TEXT NOT NULL UNIQUE);
        CREATE TABLE IF NOT EXISTS asks(person INTEGER NOT NULL, deck INTEGER NOT NULL, name TEXT NOT NULL, what TEXT NOT NULL, said TEXT NOT NULL,
            key TEXT NOT NULL, step TEXT NOT NULL DEFAULT '', note TEXT NOT NULL DEFAULT '', answer TEXT, PRIMARY KEY(person, deck, name));
        CREATE TABLE IF NOT EXISTS wrong(name TEXT NOT NULL COLLATE NOCASE, at REAL NOT NULL);""")
    return closing(c)


def mark(key):
    return hashlib.sha256(key.encode()).hexdigest()


def scramble(password, salt=None):
    salt = salt or secrets.token_hex(16)
    return salt + ":" + hashlib.scrypt(password.encode(), salt=salt.encode(), n=2**14, r=8, p=5).hex()


NOBODY = scramble(secrets.token_hex(16))  # checked when the name is unknown, so both answers take as long


def cards_of(person):
    return os.path.join(HOME, f"{int(person)}.db")


def invite(name):
    """The secret part of the link for this name. An older link for the same name stops working."""
    name = " ".join(name.split())
    if not 1 <= len(name) <= 30:
        raise No("A name has 1 to 30 letters.")
    code = secrets.token_urlsafe(24)
    with people() as c:
        c.execute("INSERT OR REPLACE INTO invites VALUES (?, ?, ?)", (name, mark(code), time.time() + INVITE_DAYS * DAY))
    return code


def _come_in(c, person):
    key = secrets.token_urlsafe(32)
    c.execute("DELETE FROM visits WHERE seen < ?", (time.time() - STAY_DAYS * DAY,))
    c.execute("INSERT INTO visits VALUES (?, ?, ?)", (mark(key), person, time.time()))
    return key


def start(code, password):
    """Use an invite: make the account, or give an account you have a new password. Returns the key for the cookie."""
    if not isinstance(password, str) or not SHORTEST <= len(password) <= 200:
        raise No(f"Use at least {SHORTEST} letters.")
    scrambled = scramble(password)
    with people() as c:
        c.execute("BEGIN IMMEDIATE")
        try:
            row = c.execute("DELETE FROM invites WHERE code = ? AND until > ? RETURNING name", (mark(str(code)), time.time())).fetchone()
            if not row:
                raise No("This link is old or was used already. Ask for a new one.")
            c.execute("INSERT INTO people(name, password) VALUES (?, ?) ON CONFLICT(name) DO UPDATE SET password = excluded.password", (row[0], scrambled))
            person = c.execute("SELECT id FROM people WHERE name = ?", row).fetchone()[0]
            c.execute("DELETE FROM visits WHERE person = ?", (person,))  # a new password signs out every phone
            c.execute("DELETE FROM pcs WHERE person = ?", (person,))
            c.execute("DELETE FROM wrong WHERE name = ?", row)
            if not os.path.exists(cards_of(person)):
                UserDB(cards_of(person)).close()
            key = _come_in(c, person)
            c.execute("COMMIT")
            return key
        except BaseException:
            c.execute("ROLLBACK")
            raise


def sign_in(name, password):
    name, now = " ".join(str(name).split())[:30], time.time()
    with people() as c:
        c.execute("DELETE FROM wrong WHERE at < ?", (now - TRY_SECONDS,))
        # counted before the password is checked, so many guesses at once don't slip through
        if not c.execute("INSERT INTO wrong SELECT ?, ? WHERE (SELECT COUNT(*) FROM wrong WHERE name = ?) < ?", (name, now, name, TRIES)).rowcount:
            raise No("Too many tries. Wait 15 minutes.")
        person, kept = c.execute("SELECT id, password FROM people WHERE name = ?", (name,)).fetchone() or (None, NOBODY)
        right = hmac.compare_digest(scramble(str(password)[:200], kept.split(":")[0]), kept)
        if not (person and right):
            raise No("That name or password is wrong.")
        c.execute("DELETE FROM wrong WHERE name = ?", (name,))
        return _come_in(c, person)


def who(environ):
    """(id, name) of the person this browser belongs to, or None."""
    found = re.search(r"(?:^|; )in=([\w-]+)", environ.get("HTTP_COOKIE") or "")
    if not found:
        return None
    with people() as c:
        now, key = time.time(), mark(found[1])
        row = c.execute("SELECT p.id, p.name, v.seen FROM visits v JOIN people p ON p.id = v.person WHERE v.key = ? AND v.seen > ?",
                        (key, now - STAY_DAYS * DAY)).fetchone()
        if row and row[2] < now - DAY:
            c.execute("UPDATE visits SET seen = ? WHERE key = ?", (now, key))
        return row and row[:2]


def load(name, source=USER_DB_PATH):
    """Copy this PC's decks and cards into somebody's account, only while that is still empty."""
    with people() as c:
        row = c.execute("SELECT id FROM people WHERE name = ?", (name,)).fetchone()
    if not row:
        raise No(f"There is no account called {name} yet. Make a link first: python online.py invite {name}")
    with closing(sqlite3.connect(cards_of(row[0]))) as c:
        if c.execute("SELECT (SELECT COUNT(*) FROM decks) + (SELECT COUNT(*) FROM collection_items)").fetchone()[0]:
            raise No(f"{name} has decks or cards online already. Nothing was changed.")
    part = cards_of(row[0]) + ".part"
    if os.path.exists(part):
        os.remove(part)
    with closing(sqlite3.connect(f"file:{source}?mode=ro", uri=True)) as a, closing(sqlite3.connect(part)) as b:
        a.backup(b)
        b.execute("PRAGMA journal_mode = DELETE")
    os.replace(part, cards_of(row[0]))


def deck_list(person):
    """The front page. Adding up every deck is slow on a website's disk, so it is kept until a file it is made from changes."""
    now = []
    for path in (cards_of(person), userdb.CARDS_DB_PATH, brackets.COMBOS_PATH, os.path.join(webapp.DATA, "settings.json")):
        try:
            st = os.stat(path)
            now.append((path, st.st_mtime_ns, st.st_size, st.st_ino))
        except FileNotFoundError:
            now.append(path)
    kept = SEEN.get(("decks", person))
    if not kept or kept[0] != now:  # the files were looked at before reading: a change in between only means adding up again
        with closing(webapp.Decks(cards_of(person))) as db:
            kept = SEEN["decks", person] = now, db.list()
    return kept[1]


def look(what, number, ask, person):
    if what == "decks":
        return deck_list(person)
    db = webapp.Decks(cards_of(person))
    try:
        make = dict(deck=lambda: db.deck(number), collection=lambda: db.collection(ask), download=lambda: db.download(ask), sets=db.sets, set=lambda: db.set(ask), rules=db.rules, commanders=db.commanders,
                    find=lambda: db.find(ask), versions=lambda: db.versions(ask), trade=lambda: db.trade(ask), wishes=db.wishes, tokens=lambda: db.tokens(number), test=lambda: db.test(number),
                    prices=lambda: dict(days=webapp.prices_age(), ready=owner(person) and has_pc(person), job=asked(person, 0).get("prices")),
                    jobs=lambda: db.jobs(number, asked(person, number))).get(what)
        data = make and make()
        if what == "deck" and data:
            data.update(jobs=db.jobs(number, asked(person, number)), pc=has_pc(person))
        if what == "test" and data:
            games = asked(person, number).get("games") or {}
            data.update(ready=has_pc(person), error=games.get("error") or "", playing=None if not games.get("busy") else
                        json.loads(games["step"]) if not games["waiting"] else dict(waiting=True, note=games["note"]))
        return data
    finally:
        db.close()


def has_pc(person):
    with people() as c:
        return bool(c.execute("SELECT 1 FROM pcs WHERE person = ?", (person,)).fetchone())


def asked(person, deck):
    """What your PC does or did for a deck because you asked here. Looks like webapp.JOBS."""
    with people() as c:
        rows = c.execute("SELECT name, step, note, answer FROM asks WHERE person = ? AND deck = ?", (person, deck)).fetchall()
    return {name: json.loads(answer) if answer else dict(busy=True, waiting=not step, step=step or "Waiting for your PC", note=note) for name, step, note, answer in rows}


def ask_pc(person, deck, what, said):
    """Keep work for the PC: Claude and the real games only run there. It gets it through match(), the next time it looks."""
    with people() as c:
        if said.get("cancel") or said.get("do") == "stop":
            c.execute("DELETE FROM asks WHERE person = ? AND deck = ? AND name = ? AND (step = '' OR name = 'games')", (person, deck, str(said.get("cancel") or "games")))
            return {}
        if what == "say":
            name, said = "say", dict(text=str(said["text"]).strip()[:500])
            if not said["text"]:
                raise No("Type what you want first.")
        elif what == "weaker":
            name, said = f"down:{int(said['bracket'])}", dict(bracket=int(said["bracket"]))
        elif what == "replace":
            name, said = f"card:{str(said['card'])[:200]}", dict(card=str(said["card"])[:200])
        elif what == "prices":
            if not owner(person):
                raise No("Only the owner of this website can do that.")
            deck, name, said = 0, "prices", {}
        elif what == "build":
            said = dict(do="ask", commander=str(said["commander"])[:200], style=str(said["style"])[:20])
            deck, name = 0, webapp.build_key(said)
        elif said.get("do") == "start":
            name, said = "games", dict(do="start")
        else:
            raise ValueError("no such button")
        if not has_pc(person):
            raise No("Match your PC with this website first.")
        if asked(person, deck).get(name, {}).get("busy"):
            raise No("Your PC is already asked to do that.")
        with closing(UserDB(cards_of(person))) as db:
            if what not in ("prices", "build") and not any(r["role"] == "commander" for r in db.deck_cards(deck)):
                raise No("Choose this deck's commander first: tap it on the Cards page.")
        c.execute("INSERT OR REPLACE INTO asks(person, deck, name, what, said, key) VALUES (?, ?, ?, ?, ?, ?)",
                  (person, deck, name, what, json.dumps(said), secrets.token_hex(8)))
    return {}


def asks(person, said=None):
    """The PC's side: the work still open, or how far it is with one of them. key: the same thing asked anew is another one."""
    with people() as c:
        if said is None:
            return [dict(deck=d, what=w, said=json.loads(s), key=k, note=n) for d, w, s, k, n in c.execute(
                "SELECT deck, what, said, key, note FROM asks WHERE person = ? AND answer IS NULL ORDER BY rowid", (person,))]
        done = said.get("answer")
        c.execute("UPDATE asks SET step = ?, note = ?, answer = ? WHERE person = ? AND key = ?",
                  (str(said.get("step") or "")[:3000], str(said.get("note") or "")[:300], json.dumps(done)[:50000] if done else None, person, str(said["key"])))


def change(what, number, said, person):
    """A button. Backups are made by the same code as on the PC, in a folder of this website."""
    if what in ("say", "weaker", "replace", "prices") or what == "test" and said.get("do") != "solo" or what == "build" and said.get("do") == "ask":
        return ask_pc(person, number, what, said)
    data = webapp.act(cards_of(person), what, number, said)
    if what == "build" and said.get("do") == "look":
        data.update(job=asked(person, 0).get(webapp.build_key(said)), pc=has_pc(person))
    if what == "build" and said.get("do") == "save":
        with people() as c:  # those cards are in a deck now
            c.execute("DELETE FROM asks WHERE person = ? AND deck = 0 AND name = ?", (person, webapp.build_key(said)))
    if what == "delete":
        with people() as c:  # deck numbers are used again
            c.execute("DELETE FROM asks WHERE person = ? AND deck = ?", (person, number))
    tidy(person)
    return data


def tidy(person):
    folder = userdb.BACKUP_DIR
    mine = sorted(f for f in (os.listdir(folder) if os.path.isdir(folder) else []) if f.startswith(f"{int(person)}-"))
    for old in mine[:-BACKUPS]:
        os.remove(os.path.join(folder, old))


def pc_key(person):
    """The key with which this person's PC may read and replace their cards. An older PC stops matching."""
    key = secrets.token_urlsafe(32)
    with people() as c:
        c.execute("INSERT OR REPLACE INTO pcs VALUES (?, ?)", (person, mark(key)))
    return key


REAL_LIST = 50_000  # printings: fewer is a broken card list


def list_mark():
    """Which card list (cards.db) the website has"""
    st = os.stat(userdb.CARDS_DB_PATH)
    if SEEN.get("list", (0,))[0] != (st.st_mtime_ns, st.st_size):
        SEEN["list"] = (st.st_mtime_ns, st.st_size), sync.file_mark(userdb.CARDS_DB_PATH)
    return SEEN["list"][1]


def owner(person):
    """Everybody uses the same card list; only the first account's PC may replace it."""
    with people() as c:
        return c.execute("SELECT MIN(id) FROM people").fetchone()[0] == person


def take_list(ask, piece):
    """One piece of a new card list, in order. After the last one it is checked, and only then used."""
    name, at, size, made = ask["mark"], int(ask["at"]), int(ask["all"]), int(ask["made"])
    if not re.fullmatch(r"[0-9a-f]{64}", name) or not 0 < size <= 60_000_000 or not piece or len(piece) > sync.PIECE:
        raise ValueError("not a card list")
    part, new = userdb.CARDS_DB_PATH + ".part", userdb.CARDS_DB_PATH + ".new"
    with open(part, "ab" if at else "wb") as f:
        if f.tell() != at or at + len(piece) > size:
            raise No("A piece is missing.")
        f.write(piece)
    if at + len(piece) < size:
        return
    try:
        z = zlib.decompressobj()
        with open(part, "rb") as a, open(new, "wb") as b:
            while more := z.unconsumed_tail or a.read(1 << 20):
                b.write(z.decompress(more, 1 << 22))
                if b.tell() > 200_000_000:
                    raise No("That card list is too big.")
            b.write(z.flush())
        if sync.file_mark(new) != name:
            raise No("The card list did not arrive in one piece.")
        with closing(sqlite3.connect(f"file:{new}?mode=ro", uri=True)) as b, closing(sqlite3.connect(f"file:{userdb.CARDS_DB_PATH}?mode=ro", uri=True)) as a:
            columns = lambda c: {(t, r[1]) for t in ("cards", "names", "oracle_cards") for r in c.execute(f"PRAGMA table_info({t})")}  # noqa: E731
            if (b.execute("SELECT 1 FROM sqlite_master WHERE type NOT IN ('table', 'index')").fetchone() or columns(a) - columns(b)
                    or b.execute("PRAGMA quick_check").fetchone()[0] != "ok" or b.execute("SELECT COUNT(*) FROM cards").fetchone()[0] < REAL_LIST):
                raise No("That is not a whole card list.")
        os.utime(new, (made, made))  # the pages show how old the prices are
        os.replace(new, userdb.CARDS_DB_PATH)
        SEEN.pop("list", None)
    finally:
        for f in (part, new):
            if os.path.exists(f):
                os.remove(f)


SEEN = {}  # person -> (their file's time and size, what /api/match/0 says): the PC asks every minute; also "list" and ("decks", person)


def match(environ, number):
    """The PC's side of sync.py: 0 = what is here, 1 = all of it (GET) or replace it (POST), 2 = a piece of the card list, 3 = work for the PC, 4 = the combos of the decks. (body, kind), or None: unknown key."""
    with people() as c:
        row = c.execute("SELECT p.id, p.name FROM pcs JOIN people p ON p.id = pcs.person WHERE pcs.key = ?", (mark(environ["HTTP_X_KEY"]),)).fetchone()
    if not row:
        return None
    person, path = row[0], cards_of(row[0])
    if environ["REQUEST_METHOD"] == "POST":
        size = environ.get("CONTENT_LENGTH") or ""
        if number == 0 or not size.isdigit() or int(size) > MAX_COPY:
            raise ValueError("not a copy")
        if number == 2:
            if not owner(person):
                raise No("Only the owner of this website can do that.")
            take_list({k: v[0] for k, v in parse_qs(environ.get("QUERY_STRING") or "").items()}, environ["wsgi.input"].read(int(size)))
            return b"{}", "application/json"
        if number == 3:
            asks(person, json.loads(environ["wsgi.input"].read(int(size))))
            return b"{}", "application/json"
        if number == 4:
            if not owner(person):
                raise No("Only the owner of this website can do that.")
            brackets.take_known(json.loads(environ["wsgi.input"].read(int(size))))
            return b"{}", "application/json"
        said = json.loads(sync.unpack(environ["wsgi.input"].read(int(size))))
        with closing(UserDB(path)) as db:
            if said["keep"]:  # there were changes here that the PC never had
                db.backup("before-pc")
                tidy(person)
            sync.write(db, said["was"], said["text"])
        return b"{}", "application/json"
    if number == 3:
        return json.dumps(asks(person)).encode(), "application/json"
    if number in (2, 4):
        raise ValueError("not here")
    st, now_all = os.stat(path), dict(name=row[1], owner=owner(person), list=list_mark())
    if number == 0 and SEEN.get(person, (0,))[0] == (st.st_mtime_ns, st.st_size):
        return json.dumps(dict(SEEN[person][1], **now_all)).encode(), "application/json"
    with closing(UserDB(path)) as db:
        now, text = sync.read(db)
        version = db.version
    if number == 1:
        return sync.pack(text), "application/octet-stream"
    SEEN[person] = (st.st_mtime_ns, st.st_size), dict(mark=now, version=version, **sync.about(text))
    return json.dumps(dict(SEEN[person][1], **now_all)).encode(), "application/json"


def answer(environ):
    """(status, kind, body, cookie or None)"""
    path, host = environ.get("PATH_INFO") or "/", environ.get("HTTP_HOST") or ""
    here = re.sub(r":\d+$", "", host) in ("localhost", "127.0.0.1")
    page = lambda data, status=200, cookie=None: (status, "application/json", json.dumps(data).encode(), cookie)  # noqa: E731
    cookie = lambda key, days: f"in={key}; Path=/; Max-Age={days * DAY}; HttpOnly; SameSite=Strict{'' if here else '; Secure'}"  # noqa: E731
    m = re.fullmatch(r"/api/match/([0-4])", path)
    if m and environ.get("HTTP_X_KEY"):  # a PC, not a browser: no cookie, so no page elsewhere can do this for you
        found = match(environ, int(m[1]))
        return (200, found[1], found[0], None) if found else page(dict(error="This PC is not known here."), 401)
    if environ["REQUEST_METHOD"] == "POST":
        size = environ.get("CONTENT_LENGTH") or ""
        if (environ.get("HTTP_ORIGIN") != f"http{'' if here else 's'}://{host}" or environ.get("CONTENT_TYPE") != "application/json"
                or not size.isdigit() or int(size) > webapp.MAX_SAID):
            return page(dict(error="That did not come from this website."), 403)
        m = re.fullmatch(r"/api/([a-z]+)/(\d{1,9})", path)
        person = who(environ) if m else None
        if not person and (m or int(size) > MAX_SAID):
            return page(dict(error="Sign in first."), 401)
        said = json.loads(environ["wsgi.input"].read(int(size)))
        if not isinstance(said, dict):
            raise ValueError("not an answer from our page")
        if path == "/api/in":
            return page({}, cookie=cookie(sign_in(said.get("name"), said.get("password")), 400))
        if path == "/api/new":
            return page({}, cookie=cookie(start(said.get("code"), said.get("password")), 400))
        if path == "/api/out":
            found = re.search(r"(?:^|; )in=([\w-]+)", environ.get("HTTP_COOKIE") or "")
            if found:
                with people() as c:
                    c.execute("DELETE FROM visits WHERE key = ?", (mark(found[1]),))
            return page({}, cookie=cookie("", 0))
        if path == "/api/match/0":
            return page(dict(key=pc_key(person[0])))
        data = change(m[1], int(m[2]), said, person[0]) if m and m[1] in DOES else None
        return page(dict(error="That only works with the web app on your PC."), 404) if data is None else page(data)
    if environ["REQUEST_METHOD"] not in ("GET", "HEAD"):
        return page(dict(error="There is no such page."), 404)
    if path in FILES:
        name, kind = FILES[path]
        with open(os.path.join(webapp.PAGES, name), "rb") as f:
            body = f.read()
        return 200, kind, body.replace(b"<html ", b'<html class="online" ', 1) if path == "/" else body, None
    m = re.fullmatch(r"/scanner/((?:models/|data/)?[\w-]+\.(js|css|json|png|onnx|bin))?", path)
    if m:  # the camera scanner: the same files as in web/, nothing of anybody in them
        try:
            with open(os.path.join(HERE, "web", m[1] or "index.html"), "rb") as f:
                return 200, SCANNER_KINDS[m[2] or "html"], f.read(), None
        except FileNotFoundError:
            return page(dict(error="There is no such page."), 404)
    m = re.fullmatch(r"/api/([a-z]+)(?:/(\d{1,9}))?", path)
    if not m:
        return page(dict(error="There is no such page."), 404)
    person = who(environ)
    if not person:
        return page(dict(error="Sign in first."), 401)
    ask = {k: v[0] for k, v in parse_qs(environ.get("QUERY_STRING") or "").items()}
    data = dict(name=person[1]) if m[1] == "me" else look(m[1], int(m[2] or 0), ask, person[0])
    return page(dict(error="That is not here."), 404) if data is None else page(data)


def application(environ, start_response):
    try:
        status, kind, body, cookie = answer(environ)
    except No as e:
        status, kind, body, cookie = 409, "application/json", json.dumps(dict(error=str(e))).encode(), None
    except (advisor.AdviceError, UserDBError) as e:
        text = str(e)
        status, kind, body, cookie = 409, "application/json", json.dumps(dict(error=text[:1].upper() + text[1:])).encode(), None
    except (ValueError, KeyError, TypeError):
        traceback.print_exc()
        status, kind, body, cookie = 400, "application/json", b'{"error": "That did not work. Reload the page and try again."}', None
    except Exception:  # noqa: BLE001
        traceback.print_exc()
        status, kind, body, cookie = 500, "application/json", b'{"error": "Something went wrong. Try again in a minute."}', None
    headers = [("Content-Type", kind), ("Content-Length", str(len(body))), ("Cache-Control", "no-store" if kind == "application/json" else "no-cache"),
               ("Strict-Transport-Security", "max-age=31536000"), *(webapp.GUARD | (SCANNER_GUARD if (environ.get("PATH_INFO") or "").startswith("/scanner/") else {})).items()]
    if cookie:
        headers.append(("Set-Cookie", cookie))
    start_response(SAYS[status], headers)
    return [b"" if environ["REQUEST_METHOD"] == "HEAD" else body]


if __name__ == "__main__":
    try:
        if len(sys.argv) == 3 and sys.argv[1] == "invite":
            print(f"Send this to {sys.argv[2]}. It works once, for {INVITE_DAYS} days. Put your website's address in front:\n\n  /#/new/{invite(sys.argv[2])}\n")
        elif len(sys.argv) == 3 and sys.argv[1] == "load":
            load(sys.argv[2])
            print(f"{sys.argv[2]}'s account now has a copy of this PC's decks and cards.")
        elif len(sys.argv) == 1:
            from wsgiref.simple_server import make_server
            print(f"Try it on http://localhost:{PORT}")
            make_server("127.0.0.1", PORT, application).serve_forever()
        else:
            sys.exit(__doc__)
    except No as e:
        sys.exit(str(e))
