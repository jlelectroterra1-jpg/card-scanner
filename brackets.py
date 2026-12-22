"""Commander brackets, as Wizards published them on 14 December 2026 (a beta: check when they change them).
https://magic.wizards.com/en/news/announcements/commander-brackets-beta-update-december-14-2026"""
import hashlib
import json
import os
import re
import threading
import time

from decks import plain_first

NAMES = {1: "Exhibition", 2: "Battlecruiser", 3: "Clash", 4: "High-Power", 5: "Unlimited"}
RULES_DATE = "14 December 2026"
_LOW = ["No Game Changers", "No two-card combos on purpose", "No plan to take extra turns in a row", "No cards that wreck everyone's lands"]
RULES = {
    1: ["You can play about 9 turns before losing"] + _LOW,
    2: ["You can play about 8 turns before losing"] + _LOW,
    3: ["You can play about 7 turns before losing", "Up to 3 Game Changers, but none that are fast mana"] + _LOW[1:],
    4: ["You can play about 5 turns before losing", "Up to 6 Game Changers, and up to 3 of those can be fast mana",
        "Two-card combos and extra turns are fine", _LOW[3]],
    5: ["No limits at all. Tournament decks (cEDH) are here too"]}
GROUPS = {2: "Bracket 1-2", 3: "Bracket 3: Clash", 4: "Bracket 4: High-Power", 5: "Bracket 5: Unlimited", 0: "No commander yet"}
SHORT = {2: "1-2", 3: "3", 4: "4", 5: "5"}  # nothing on a card shows whether a deck is a 1 or a 2
COMBOS_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "deck_combos.json")
IN_DECK = "('commander', 'partner', 'main')"
_lock, _asking = threading.Lock(), threading.Lock()
FAST_MANA = {"Ancient Tomb", "Chrome Mox", "Gaea's Cradle", "Gemstone Caverns", "Grim Monolith", "Lion's Eye Diamond",
             "Mana Vault", "Mishra's Workshop", "Mox Amber", "Mox Diamond", "Mox Opal", "Serra's Sanctum"}
# shortcut: well-known land-denial cards plus "destroy all lands"; add names here when one is missed
LAND_DENIAL = {"Armageddon", "Ravages of War", "Catastrophe", "Ruination", "Sunder", "Winter Orb", "Static Orb", "Stasis",
               "Blood Moon", "Magus of the Moon", "Back to Basics", "Rising Waters", "Hokori, Dust Drinker", "Jokulhaups",
               "Obliterate", "Decree of Annihilation", "Boom // Bust", "Impending Disaster", "Wildfire",
               "Burning of Xinye", "Destructive Force", "Contamination", "Winter Moon"}


STRONG, MILD = "Strong: can end a game", "Mild: won't win alone"


def pairs(combos):
    """The real two-card combos (Commander Spellbook's answer) among the complete and one-card-away ones."""
    return [dict(cards=c["cards"], strong=c.get("strong", True)) for c in combos if len(c["cards"]) == 2 and not c.get("also_needs")]


def title(combo):
    return " + ".join(n.split(" // ")[0] for n in combo["cards"])


def bracket(cards, two_card, before=None):
    """(number, reasons) for cards [dict(name, text, changer)]. two_card: from pairs(); those not in the deck don't count.
    Wizards' rule is about combos you MEANT to play. Ones that just happen to be in a deck don't make it a 4, but a strong
    one makes it at least a 3 (our own choice: it can end a game out of nowhere). before: the deck before some swaps;
    a combo those swaps would add is on purpose, so that is a 4."""
    here = {c["name"] for c in cards}
    two_card = [c for c in two_card if set(c["cards"]) <= here]
    meant = [c for c in two_card if before is not None and not set(c["cards"]) <= set(before)]
    strong = [c for c in two_card if c["strong"] or c in meant]
    changers = [c["name"] for c in cards if c["changer"]]
    fast = [n for n in changers if n in FAST_MANA]
    denial = [c["name"] for c in cards if c["name"] in LAND_DENIAL or re.search(r"destroy all (nonbasic )?lands", c["text"], re.I)]
    turns = [c["name"] for c in cards if re.search(r"\btakes? (an|two|three|that many|x) extra turns?\b", c["text"], re.I)]
    n = 2
    if changers or strong:
        n = 3
    if len(changers) > 3 or fast or meant or len(turns) > 1:
        n = 4
    if len(changers) > 6 or len(fast) > 3 or denial:
        n = 5
    why = [f"{len(changers)} Game Changer{'s' if len(changers) > 1 else ''}: {', '.join(changers)}"] if changers else ["No Game Changers"]
    why += [f"Fast mana: {', '.join(fast)}"] if fast else []
    if strong:
        why += ["Strong two-card combos: " + "; ".join(title(c) for c in strong[:3]) + (f"; and {len(strong) - 3} more" if len(strong) > 3 else "")]
        why += ["If you play to win with those combos, call it bracket 4"] if n < 4 else []
    mild = len(two_card) - len(strong)
    why += [f"{mild} mild two-card combo{'s' if mild > 1 else ''} that won't win alone"] if mild else []
    why += [f"Extra turns: {', '.join(turns)}"] if len(turns) > 1 else []
    why += [f"Hurts everyone's lands: {', '.join(denial)}"] if denial else []
    return n, why


# ---------------------------------------------------------------- your decks (both apps use these)

def _stamp(names):
    return "v2-" + hashlib.sha1("|".join(sorted(set(names))).encode()).hexdigest()[:16]  # v2: with what each combo does


def _known():
    try:
        with open(COMBOS_PATH, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def known_pairs(names):
    """The two-card combos remembered for this card list (some need one more card), or None if not looked up."""
    found = _known().get(_stamp(names))
    return None if found is None else pairs(found)


def remember(names, combos):
    """Keep the combos found for exactly this card list; an edited deck is looked up again."""
    with _lock:
        known = {k: v for k, v in _known().items() if k.startswith("v2-")}
        # shortcut: lists of old deck versions stay in the file (a few KB each)
        known[_stamp(names)] = [c if c["status"] == "in_deck" else dict(cards=c["cards"], strong=c.get("strong", True), status=c["status"])
                                for c in combos if c["status"] == "in_deck" or pairs([c])]
        os.makedirs(os.path.dirname(COMBOS_PATH), exist_ok=True)
        with open(COMBOS_PATH + ".part", "w", encoding="utf-8") as f:
            json.dump(known, f)
        os.replace(COMBOS_PATH + ".part", COMBOS_PATH)


def of_decks(conn, deck_id=None):
    """{deck id: dict(number, why, changers, combos, checked, names, leaders)} worked out on this PC. number 0 = no commander.
    combos: the complete ones, strongest first. checked: they have been looked up. conn: the collection database with cards.db attached as scry."""
    decks, known = {}, _known()
    for d, name, role, text, changer in conn.execute(
            f"""SELECT dc.deck_id, dc.card_name, dc.role, o.oracle_text, o.game_changer FROM deck_cards dc
                LEFT JOIN scry.oracle_cards o ON o.name = dc.card_name
                WHERE dc.role IN {IN_DECK} AND (? IS NULL OR dc.deck_id = ?) ORDER BY dc.card_name""", (deck_id, deck_id)):
        deck = decks.setdefault(d, dict(cards={}, leaders=[]))
        deck["cards"][name] = dict(name=name, text=text or "", changer=bool(changer))
        if role != "main" and name not in deck["leaders"]:
            deck["leaders"].append(name)
    out = {}
    for d, deck in decks.items():
        found = known.get(_stamp(deck["cards"]))
        number, why = bracket(list(deck["cards"].values()), pairs(found or []))
        out[d] = dict(number=number if deck["leaders"] else 0, why=why, checked=found is not None, leaders=deck["leaders"],
                      changers=[n for n, c in deck["cards"].items() if c["changer"]],
                      combos=sorted((dict(c, does=[re.sub(r"\bETB\b", "entering", re.sub(r"\bLTB\b", "leaving", x)) for x in c.get("does", [])])
                                     for c in found or [] if c["status"] == "in_deck"), key=lambda c: (not c["strong"], len(c["cards"]))), names=list(deck["cards"]))
    return out


def look_up(decks, on_each=lambda: None):
    """Ask Commander Spellbook about the decks whose combos aren't known yet, one at a time. Only call this when the
    owner said yes to "Other players' stats". Returns False if the site didn't answer."""
    from providers import CommanderSpellbookProvider
    with _asking:
        known, site = _known(), CommanderSpellbookProvider()
        for d in decks.values():
            if not d["leaders"] or _stamp(d["names"]) in known:
                continue
            try:
                remember(d["names"], site.combos(d["leaders"], [n for n in d["names"] if n not in d["leaders"]]))
            except Exception as e:  # noqa: BLE001 - tried again next time; the bracket says it wasn't checked
                print(f"Commander Spellbook: {e}")
                return False
            on_each()
            time.sleep(0.5)
    return True


def changer_list(conn):
    """Every Game Changer: dict(name, id, image_small, image_normal, fast, owned, free, decks), pictured as its plain base printing."""
    have = {n.lower(): (q, a) for n, q, a in conn.execute(
        "SELECT card_name, SUM(quantity), SUM(MAX(available, 0)) FROM collection_item_availability GROUP BY card_name COLLATE NOCASE")}
    decks, looks = {}, {}
    for name, deck in conn.execute(f"""SELECT DISTINCT dc.card_name, d.name FROM deck_cards dc JOIN decks d ON d.id = dc.deck_id
                                       WHERE dc.role IN {IN_DECK} ORDER BY d.name COLLATE NOCASE"""):
        decks.setdefault(name.lower(), []).append(deck)
    prints = {}
    for r in conn.execute("""SELECT c.* FROM scry.cards c JOIN scry.oracle_cards o ON o.name = c.name
                             WHERE o.game_changer = 1 AND c.image_normal IS NOT NULL"""):
        prints.setdefault(r["name"], []).append(r)
    for name, rows in prints.items():
        look = plain_first(conn, rows)[0]
        looks[name] = dict(id=look["id"], image_small=look["image_small"], image_normal=look["image_normal"])
    return [dict(look, name=name, fast=name in FAST_MANA, owned=have.get(name.lower(), (0, 0))[0], free=have.get(name.lower(), (0, 0))[1],
                 decks=decks.get(name.lower(), [])) for name, look in sorted(looks.items())]


def updated():
    """The day the card list (and so the Game Changers list) was last updated: '22 December 2026'."""
    from userdb import CARDS_DB_PATH
    return time.strftime("%d %B %Y", time.localtime(os.path.getmtime(CARDS_DB_PATH))).lstrip("0")
