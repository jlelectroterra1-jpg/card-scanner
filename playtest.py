"""Test my deck: practice hands, 1,000 quick solo games, how often a combo comes together, and real games by Forge.

Everything runs on this PC: no AI, no internet. The solo games are simple on purpose: one land a turn, the commander as
soon as it can be paid, then ramp, then the biggest spell. They show how smoothly the deck runs, not how well it wins.
Forge (free, in data/forge) plays whole games against other decks, hidden, with its own computer player on both sides.
"""
import atexit
import json
import math
import os
import random
import re
import subprocess
import tempfile
import threading
import time
import zipfile
from collections import Counter
from datetime import datetime, timezone

import advisor
import brackets
import cardroles
import synergy
from userdb import UserDB

HERE = os.path.dirname(os.path.abspath(__file__))
FORGE = os.path.join(HERE, "data", "forge")
GAMES, TURNS, OPPONENTS = 1000, 10, 50
COMBO_TURNS = (5, 8, 10)
NUMBERS = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7}


# ---- what the solo games need to know about a card -----------------------------------------

def _front(info):
    return info["type_line"].split(" // ")[0]


def makes(info, identity):
    """The mana one use of this card gives: a list of sets of colours, one per mana. Only what it gives turn after turn."""
    line, land = info["type_line"], "Land" in info["type_line"]
    text = re.sub(r'\([^)]*\)|"[^"]*"', "", info["text"])  # not what a token or another card gets
    if land and re.search(r"search your library for (?:a|an|up to one|up to two)[^.]*(?:basic|Plains|Island|Swamp|Mountain|Forest)", text, re.I):
        return [frozenset(identity)]
    if not land and (re.search("Instant|Sorcery", line) or "doesn't untap" in text):
        return []
    also = re.search(r"Each land is an? (\w+) in addition", text)
    basics = line + (" " + also[1] if also else "")
    options = [[frozenset(c for t, c in zip(("Plains", "Island", "Swamp", "Mountain", "Forest"), "WUBRG") if t in basics)]] if land else []
    for price, said in re.findall(r"^([^:\n]*\{T\}[^:\n]*): Add ([^.\n]*)", text, re.M):
        if "Sacrifice" in price:
            continue
        if re.search(r"any (?:one )?(?:color|type|combination)|chosen color|commander's color", said):
            amount = next((n for w, n in NUMBERS.items() if n > 1 and re.search(rf"\b{w} mana", said)), 1)
            got = [frozenset(identity)] * amount
        else:
            runs = re.findall(r"(?:\{[WUBRGC]\})+", said)
            if not runs:
                continue
            got = [frozenset(c for r in runs for c in r if c in "WUBRG")] * max(len(r) // 3 for r in runs)
        options.append(got[1:] if re.search(r"\{\d\}", price) and len(got) > 1 else got)
    if not options:
        return []
    most = max(map(len, options))
    return [frozenset().union(*(o[0] for o in options if len(o) == most))] * most


def read_card(info, identity, roles=()):
    """info: name, type_line, text, cost."""
    pips, generic, front = [], 0, _front(info)
    for s in re.findall(r"\{([^}]+)\}", info["cost"].split(" // ")[0]):
        colours = frozenset(c for c in s if c in "WUBRG")
        if colours and "P" not in s and "2" not in s:
            pips.append(colours)
        else:
            generic += int(s) if s.isdigit() else 2 if s.startswith("2/") else 0 if s in "XYZ" else 1
    text = info["text"]
    ramp = re.search(r"search your library for [^.]*\bland[^.]*(?:onto the battlefield|on the battlefield)", text) if "Land" not in front else None
    draw = re.search(r"[Dd]raw (\w+) cards?", text) if re.search("Instant|Sorcery", front) else None
    if "Land" in front:
        cost = None
    else:
        cost = (generic, tuple(pips))
    tutor = synergy.functions(dict(info, oracle_text=text), roles).get("Tutor", []) if "Tutor" in roles else []
    return dict(name=info["name"], id=info.get("id"), land="Land" in front, back_land="Land" in info["type_line"] and "Land" not in front,
                cost=cost, value=generic + len(pips), makes=makes(info, identity),
                slow="you don't" not in text and bool(re.search(r"enters (?:the battlefield )?tapped(?! unless)", text) or "Land" in front and "onto the battlefield tapped" in text),
                creature="Creature" in front, lands=(2 if re.search(r"up to two[^.]*put them onto the battlefield", text) else 1) if ramp else 0,
                draws=min(NUMBERS.get(draw[1], 1), 4) if draw else 0, tutor=[t.split(" tutor")[0] for t in tutor], type_line=info["type_line"])


def pay(units, cost):
    """What is left of the mana after paying, or None. units: one set of colours per mana."""
    generic, pips = cost
    if len(units) < generic + len(pips):
        return None
    left = sorted(units, key=len)  # the pickiest mana first
    for pip in sorted(pips, key=lambda p: sum(bool(p & u) for u in left)):
        got = next((u for u in left if pip & u), None)
        if got is None:
            return None
        left.remove(got)
    return left[generic:]


# ---- solo games ----------------------------------------------------------------------------

def lands_in(hand):
    return sum(c["land"] or c["back_land"] for c in hand)


def keepable(hand):
    return 2 <= lands_in(hand) <= 5


def opening(deck, rng):
    """(hand, library, new hands taken). The first new hand is free, as in Commander; later ones cost a card each."""
    first = None
    for taken in range(4):
        cards = deck[:]
        rng.shuffle(cards)
        hand, library = cards[:7], cards[7:]
        first = keepable(hand) if first is None else first
        if keepable(hand) or taken == 3:
            for _ in range(taken - 1):  # put back what helps least: a spare land, or the dearest card
                worst = max(hand, key=lambda c: (c["land"] if lands_in(hand) > 3 else not c["land"], c["value"]))
                hand.remove(worst)
                library.append(worst)
            return hand, library, taken, first


def play(deck, leaders, rng, combos=()):
    hand, library, taken, first = opening(deck, rng)
    seen, sources, fresh = {c["name"] for c in hand}, [], []
    waiting = list(leaders)
    out = dict(first=first, taken=taken, lands=[], mana=[], commander=None, colour=set(), colour_trouble=False, combos={}, drawn=sum(c["land"] for c in hand))
    in_play = turn = 0

    def draw(n=1):
        for _ in range(min(n, len(library))):
            hand.append(library.pop(0))
            seen.add(hand[-1]["name"])
            if turn <= 6:
                out["drawn"] += hand[-1]["land"]

    for turn in range(1, TURNS + 1):
        sources += fresh  # what came in tapped, or a creature, works from now on
        fresh = []
        draw()
        have = {c for units in sources for u in units for c in u}
        lands = [c for c in hand if c["land"]] or [c for c in hand if c["back_land"]]
        if lands:
            need = {x for c in hand + waiting if c["cost"] for p in c["cost"][1] for x in p if not p & have}
            land = max(lands, key=lambda c: (len(need & {x for u in c["makes"] for x in u}), len(c["makes"]), c["slow"] == (turn == 1)))
            hand.remove(land)
            in_play += 1
            (fresh if land["slow"] else sources).append(land["makes"] or [frozenset()])
        units = [u for s in sources for u in s]
        out["lands"].append(in_play)
        out["mana"].append(len(units))
        if turn == 4:
            for c in hand + waiting:
                if c["cost"] and c["value"] <= len(units) and pay(units, c["cost"]) is None:
                    out["colour_trouble"] = True
                    for p in c["cost"][1]:
                        if not any(p & u for u in units):
                            out["colour"] |= p
        while True:
            can = [c for c in waiting if pay(units, c["cost"]) is not None] or [c for c in hand if c["cost"] and pay(units, c["cost"]) is not None]
            if not can:
                break
            c = max(can, key=lambda c: (c in waiting, turn < 7 and bool(c["makes"] or c["lands"]), c["draws"] > 0, c["value"]))
            units = pay(units, c["cost"])
            if c in waiting:
                waiting.remove(c)
                out["commander"] = turn if out["commander"] is None else out["commander"]
            else:
                hand.remove(c)
            if c["makes"] and not c["back_land"]:
                if c["creature"] or c["slow"]:
                    fresh.append(c["makes"])
                else:
                    sources.append(c["makes"])
                    units += c["makes"]
            for _ in range(c["lands"]):
                got = next((x for x in library if x["land"]), None)
                if got:
                    library.remove(got)
                    fresh.append(got["makes"] or [frozenset()])
                    in_play += 1
            draw(c["draws"])
        for i, combo in enumerate(combos):
            if i not in out["combos"] and found(combo, seen, turn):
                out["combos"][i] = turn
    return out


def found(combo, seen, turn):
    """Every piece drawn, or a tutor drawn that can fetch it. combo: dict(pieces={name: type line}, tutors=[card])."""
    missing = [t for n, t in combo["pieces"].items() if n not in seen]
    if not missing:
        return True
    tutors = [c for c in combo["tutors"] if c["name"] in seen and c["value"] <= turn]
    if len(missing) > len(tutors):
        return False
    for line in missing:
        hit = next((c for c in sorted(tutors, key=lambda c: "unrestricted" in c["tutor"]) if fetches(c, line)), None)
        if hit is None:
            return False
        tutors.remove(hit)
    return True


def fetches(tutor, type_line):
    return any(t in ("unrestricted", "tutor") or t in type_line.lower() for t in tutor["tutor"])


def goldfish(cards, leaders, combos=(), games=GAMES, seed=None):
    """cards: read_card() of the 99. leaders: of the commanders. combos: [[card names]]. Percentages are of all games."""
    rng = random.Random(seed)
    lines, own = {c["name"]: c["type_line"] for c in cards}, {c["name"] for c in leaders}
    tutors = list({c["name"]: c for c in cards if c["tutor"]}.values())
    looked = []
    for c in combos:
        pieces = {n: lines.get(n, "") for n in c if n not in own}
        looked.append(dict(pieces=pieces, tutors=[t for t in tutors if t["name"] not in pieces]))
    runs = [play(cards, leaders, rng, looked) for _ in range(games)]

    def share(test):
        return round(100 * sum(map(test, runs)) / games)
    cast = sorted(r["commander"] or 99 for r in runs)
    colours = Counter(c for r in runs for c in r["colour"])
    return dict(games=games, keep=share(lambda r: r["first"]), lands3=round(sum(r["lands"][2] for r in runs) / games, 1), lands5=round(sum(r["lands"][4] for r in runs) / games, 1),
                stuck=share(lambda r: r["lands"][3] < 3), flooded=share(lambda r: r["drawn"] >= 8), colour=share(lambda r: r["colour_trouble"]),
                worst=colours.most_common(1)[0][0] if colours else "", commander=cast[games // 2] if cast[games // 2] < 99 else None,
                commander_cost=min((c["value"] for c in leaders), default=0),
                mana=[round(sum(r["mana"][t] for r in runs) / games, 1) for t in range(TURNS)],
                combos=[dict(cards=list(c), by=[share(lambda r: r["combos"].get(i, 99) <= t) for t in COMBO_TURNS]) for i, c in enumerate(combos)],
                any_combo=[share(lambda r: min(r["combos"].values(), default=99) <= t) for t in COMBO_TURNS] if combos else None)


def exactly(total, hits, drawn, k):
    """The chance of exactly k hits in `drawn` cards (the real odds, to check the games against)."""
    return math.comb(hits, k) * math.comb(total - hits, drawn - k) / math.comb(total, drawn)


COLOUR = dict(W="white", U="blue", B="black", R="red", G="green")


def tips(r):
    """At most three short hints: (icon, words)."""
    out = []
    if r["stuck"] >= 15:
        out.append(("warn", "Short of lands. Try 1 or 2 more."))
    if r["colour"] > 20 and r["worst"]:
        out.append(("warn", f"{'Often' if r['colour'] > 35 else 'Sometimes'} no {COLOUR[r['worst']]} mana. Add {COLOUR[r['worst']]} lands."))
    if r["flooded"] >= 15:
        out.append(("warn", "Too many lands. Try 1 or 2 fewer."))
    if r["commander_cost"] and (r["commander"] or 99) > r["commander_cost"] + 1:
        out.append(("star", "Commander comes late. Add cheap ramp."))
    return out[:3] or [("yes", "Runs smoothly. Nothing to fix.")]


# ---- your deck -----------------------------------------------------------------------------

def deck_rows(udb, store, deck_id):
    return [r for r in store.deck_cards(deck_id) if r["role"] in ("commander", "partner", "main")]


def read_deck(udb, store, deck_id):
    """(the cards to shuffle, the commanders), one entry per copy."""
    rows = deck_rows(udb, store, deck_id)
    facts = {n: (cost or "", line or "", text or "") for n, cost, line, text in udb.conn.execute(
        """SELECT name, mana_cost, type_line, oracle_text FROM scry.oracle_cards
           WHERE name IN (SELECT card_name FROM deck_cards WHERE deck_id = ?)""", (deck_id,))}
    identity = "".join(sorted({c for r in rows if r["role"] != "main" for c in r["color_identity"] or "" if c in "WUBRG"})) or "".join(
        sorted({c for r in rows for c in r["color_identity"] or "" if c in "WUBRG"}))
    cards, leaders = [], []
    for r in rows:
        cost, line, text = facts.get(r["card_name"], ("", r["type_line"] or "", ""))
        info = dict(name=r["card_name"], id=r["scryfall_id"], type_line=line, text=text, cost=cost)
        roles = cardroles.classify(dict(name=r["card_name"], type_line=line, oracle_text=text, mana_cost=cost))
        card = read_card(info, identity, roles)
        (leaders if r["role"] != "main" and not card["land"] else cards).extend([card] * r["quantity"])
    return cards, leaders


def load(udb, deck_id):
    return advisor.load_state(udb, deck_id).get("test") or {}


def save(udb, deck_id, rows, **parts):
    """parts: solo=... or forge=.... Each remembers which card list it was about and when."""
    stamp = dict(stamp=advisor.list_stamp(rows), when=datetime.now(timezone.utc).isoformat())
    advisor.save_state(udb, deck_id, test=dict(load(udb, deck_id), **{k: dict(v, **stamp) for k, v in parts.items()}))


def solo(udb, store, deck_id, games=GAMES, seed=None):
    """Plays the solo games and keeps the answer with the deck."""
    cards, leaders = read_deck(udb, store, deck_id)
    if len(cards) < 40:
        raise ValueError("Add more cards first. A test needs a whole deck.")
    known = brackets.of_decks(udb.conn, deck_id).get(deck_id) or dict(combos=[], checked=False)
    result = goldfish(cards, leaders, [c["cards"] for c in known["combos"] if len(c["cards"]) > 1], games, seed)
    result.update(checked=known["checked"], size=len(cards) + len(leaders))
    save(udb, deck_id, deck_rows(udb, store, deck_id), solo=result)
    return result


# ---- real games by Forge -------------------------------------------------------------------

def forge_files():
    """(java, the Forge jar) or None when Forge is not on this PC."""
    def first(folder, *names):
        for root, _dirs, files in os.walk(folder):
            for n in files:
                if re.fullmatch(names[0], n):
                    return os.path.join(root, n)
    java, jar = first(os.path.join(FORGE, "java"), r"java\.exe|java"), first(os.path.join(FORGE, "app"), r"forge-gui-desktop-.*-jar-with-dependencies\.jar")
    return (java, jar) if java and jar else None


def forge_names():
    """{our name in small letters: Forge's name for it}, read once from Forge's own card files."""
    kept, source = os.path.join(FORGE, "names.json"), os.path.join(FORGE, "app", "res", "cardsfolder", "cardsfolder.zip")
    try:
        if os.path.getmtime(kept) > os.path.getmtime(source):
            with open(kept, encoding="utf-8") as f:
                return json.load(f)
    except (OSError, ValueError):
        pass
    out = {}
    with zipfile.ZipFile(source) as z:
        for n in z.namelist():
            if n.endswith(".txt"):
                text = z.read(n).decode("utf-8", "replace")
                faces = re.findall(r"^Name:(.+?)\s*$", text, re.M)
                if faces:
                    both = " // ".join(faces[:2])
                    out[both.lower()] = out[faces[0].lower()] = both if re.search(r"^AlternateMode:\s*Split", text, re.M) else faces[0]
    with open(kept + ".part", "w", encoding="utf-8") as f:
        json.dump(out, f)
    os.replace(kept + ".part", kept)
    return out


def dck(title, cards, names):
    """(the text of a Forge deck file, the cards Forge does not know). cards: [(how many, name, is commander)]."""
    unknown, parts = [], {True: [], False: []}
    for n, name, leader in cards:
        known = names.get(name.lower()) or names.get(name.split(" // ")[0].lower())
        if known:
            parts[bool(leader)].append(f"{n} {known}")
        else:
            unknown.append(name)
    return "\n".join(["[metadata]", f"Name={title}", "[Commander]", *parts[True], "[Main]", *parts[False], ""]), unknown


def precons():
    folder = os.path.join(FORGE, "app", "res", "quest", "commanderprecons")
    return [os.path.join(folder, f) for f in sorted(os.listdir(folder)) if f.endswith(".dck")]


def read_game(text):
    """dict(won: True/False/None for a draw or a game that took too long, turn) from what Forge prints. Our deck is called ME."""
    turn = re.search(r"Game Outcome: Turn (\d+)", text)
    won = set(re.findall(r"Game Outcome: Ai\(\d+\)-(\S+) has won", text))
    if not turn and not won:
        return None
    return dict(won="ME" in won if len(won) == 1 else None, turn=int(turn[1]) if turn else 0)  # out of time: Forge says everyone won


_running, _closing = set(), threading.Event()


@atexit.register
def _close():
    _closing.set()
    for p in list(_running):
        p.kill()


def _with_us(process):
    """Windows ends the game too if this app is closed the hard way."""
    if os.name != "nt":
        return
    import ctypes
    from ctypes import wintypes
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateJobObjectW.restype = wintypes.HANDLE
    if not hasattr(_with_us, "job"):
        _with_us.job = k.CreateJobObjectW(None, None)  # kept open for as long as the app runs
        limits = (ctypes.c_byte * 144)()  # JOBOBJECT_EXTENDED_LIMIT_INFORMATION on 64-bit; the flags are at byte 16
        ctypes.c_uint32.from_buffer(limits, 16).value = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        k.SetInformationJobObject(wintypes.HANDLE(_with_us.job), 9, limits, ctypes.sizeof(limits))
    k.AssignProcessToJobObject(wintypes.HANDLE(_with_us.job), wintypes.HANDLE(int(process._handle)))


def _forge(folder, files, on_start=lambda process: None, clock=120):
    """One hidden game. Returns what Forge printed."""
    if _closing.is_set():
        return ""
    java, jar = forge_files()
    opens = [f"--add-opens=java.{m}=ALL-UNNAMED" for m in ("base/java.lang", "base/java.util", "desktop/java.awt")]
    quiet = (subprocess.CREATE_NO_WINDOW | subprocess.BELOW_NORMAL_PRIORITY_CLASS) if os.name == "nt" else 0
    p = subprocess.Popen([java, "-Xmx1500m", "-XX:+UseSerialGC", "-XX:ActiveProcessorCount=2", "-Djava.awt.headless=true", *opens, "-jar", jar,
                          "sim", "-D", folder + os.sep, "-d", *files, "-f", "commander", "-n", "1", "-c", str(clock), "-q"],
                         cwd=os.path.dirname(jar), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                         encoding="utf-8", errors="replace", creationflags=quiet)
    _running.add(p)
    on_start(p)
    _with_us(p)
    try:
        return p.communicate(timeout=clock + 90)[0]
    except subprocess.TimeoutExpired:
        p.kill()
        return p.communicate()[0]
    finally:
        _running.discard(p)


class Match:
    """Your deck against `total` others, one game each, a few at a time in the background."""

    AT_ONCE = 3

    def __init__(self, mine, others, on_done=lambda match: None, run=_forge):
        """mine: [(how many, name, is commander)]. others: [(name to show, a .dck path or cards like mine)]."""
        self.total, self.games, self.unknown, self.failed = len(others), [], [], 0
        self.stopped, self.done, self.error, self.started = False, False, "", time.time()
        self._mine, self._others, self._run, self._on_done = mine, list(enumerate(others)), run, on_done
        self._lock, self._processes = threading.Lock(), []
        threading.Thread(target=self._go, daemon=True).start()

    def stop(self):
        self.stopped = True
        for p in list(self._processes):
            p.kill()

    def _started(self, process):
        self._processes.append(process)
        if self.stopped:
            process.kill()

    def _go(self):
        try:
            with tempfile.TemporaryDirectory(prefix="deck_test_", ignore_cleanup_errors=True) as folder:
                self._folder, self._names = folder, forge_names()
                text, self.unknown = dck("ME", self._mine, self._names)
                if len(self.unknown) > 10:
                    raise ValueError(f"Forge does not know {len(self.unknown)} of your cards yet, so real games would not be fair.")
                self._write("me.dck", text)
                workers = [threading.Thread(target=self._work, daemon=True) for _ in range(self.AT_ONCE)]
                for w in workers:
                    w.start()
                for w in workers:
                    w.join()
            if not self.games and not self.stopped:
                self.error = "Forge could not play this deck."
        except (OSError, ValueError, zipfile.BadZipFile) as e:
            self.error = str(e)
        try:
            self._on_done(self)
        finally:
            self.done = True

    def _write(self, name, text):
        with open(os.path.join(self._folder, name), "w", encoding="utf-8") as f:
            f.write(text)

    def _work(self):
        while not self.stopped:
            with self._lock:
                if not self._others:
                    return
                i, (name, deck) = self._others.pop(0)
            try:
                if isinstance(deck, str):
                    with open(deck, encoding="utf-8", errors="replace") as f:
                        text = re.sub(r"^Name=.*$", f"Name=D{i}", f.read(), count=1, flags=re.M)
                else:
                    text = dck(f"D{i}", deck, self._names)[0]
                self._write(f"d{i}.dck", text)
                pair = ["me.dck", f"d{i}.dck"]  # who sits first takes turns
                game = read_game(self._run(self._folder, pair if i % 2 else pair[::-1], self._started) or "")
            except OSError as e:
                print(f"Forge: {e}")
                game = None
            if self.stopped:
                return
            with self._lock:
                if game:
                    self.games.append(dict(game, name=name, mine=not isinstance(deck, str)))
                else:
                    self.failed += 1

    def summary(self):
        def middle(turns):
            return sorted(turns)[len(turns) // 2] if turns else None
        won, lost = ([g for g in self.games if g["won"] is w] for w in (True, False))
        return dict(played=len(self.games), won=len(won), lost=len(lost), draws=len(self.games) - len(won) - len(lost), failed=self.failed,
                    win_turn=middle([g["turn"] for g in won]), lose_turn=middle([g["turn"] for g in lost]), unknown=self.unknown,
                    best=[g["name"] for g in sorted(won, key=lambda g: g["turn"])[:3]], worst=[g["name"] for g in sorted(lost, key=lambda g: g["turn"])[:3]],
                    games=self.games)


def opponents(udb, store, deck_id, n=OPPONENTS):
    """[(name, deck)]: your own other decks, then ready-made Commander decks. The same ones every time, so two tests can be compared."""
    out = []
    for d in store.deck_list():
        rows = deck_rows(udb, store, d["deck_id"]) if d["deck_id"] != deck_id else []
        if sum(r["quantity"] for r in rows) >= 95 and any(r["role"] != "main" for r in rows):
            out.append((d["name"], as_list(rows)))
    ready = random.Random(1).sample(precons(), max(0, min(n - len(out), len(precons()))))
    return (out + [(re.sub(r" \[.*", "", os.path.basename(p)[:-4]), p) for p in ready])[:n]


MATCHES = {}  # deck id -> Match, so it goes on while you look at something else


def start_games(path, udb, store, deck_id, n=OPPONENTS, run=_forge, on_end=lambda match: None):
    """Real games in the background. The answer is saved with the deck, unless you stop them."""
    if not forge_files():
        raise ValueError("Forge is not on this PC, so there are no real games. The other tests work.")
    if any(not m.done for m in MATCHES.values()):
        raise ValueError("Another deck is still playing. Wait for it, or stop it.")
    rows = deck_rows(udb, store, deck_id)
    if sum(r["quantity"] for r in rows) < 60 or all(r["role"] == "main" for r in rows):
        raise ValueError("The deck needs a commander and more cards first.")

    def finished(match):
        if match.games and not match.stopped:
            db = UserDB(path)
            try:
                save(db, deck_id, rows, forge=match.summary())
            finally:
                db.close()
            on_end(match)
    MATCHES[deck_id] = Match(as_list(rows), opponents(udb, store, deck_id, n), on_done=finished, run=run)
    return MATCHES[deck_id]


def as_list(rows):
    return [(r["quantity"], r["card_name"], r["role"] != "main") for r in rows]
