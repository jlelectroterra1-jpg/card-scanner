"""Reads the text of an EDHREC page that YOU copied in your own browser. The app never contacts EDHREC.

Only real card names and their numbers are kept: how many decks play the card, and its lift (EDHREC's
newer score: 1 = played as often as in any deck that could run it, 5 = five times as often) or, on pages
that still have it, its synergy.
A copied list ("1 Sol Ring" on each line) is read as the average deck."""
import re
import unicodedata

# "+34%" or "0% synergy" is synergy, a plain "52%" is the share of decks
PERCENT = re.compile(r"(?<![\d.])([+\-\u2212\u2013]?)(\d{1,3}(?:\.\d+)?)\s*%([ \t]*synergy)?", re.I)
LIFT = re.compile(r"(-?\d+(?:\.\d+)?)\s*lift\b", re.I)
LINK = re.compile(r"\[([^\]]*)\]\([^)]*\)")  # some programs copy links as [text](address)
MIN_CARDS, MIN_LIST = 10, 30  # fewer than this isn't a whole page


def _key(name):
    t = unicodedata.normalize("NFKD", name.replace("\u2019", "'")).encode("ascii", "ignore").decode()
    return " ".join(t.lower().split())


def _numbers(text):
    decks = synergy = None
    for sign, n, word in PERCENT.findall(text):
        if sign or word:
            synergy = synergy if synergy is not None else float(n) * (-1 if sign and sign != "+" else 1)
        elif decks is None:
            decks = float(n)
    lift = LIFT.search(text)
    return decks, float(lift[1]) if lift else synergy


def read(text, names):
    """names: every real card name. Returns dict(cards={name: [% of decks, score or None]}, score="lift" or
    "synergy", average=[names]); a page fills cards or average, and both are empty when it isn't an EDHREC page."""
    text = LINK.sub(r"\1", text)
    score = "lift" if LIFT.search(text) else "synergy"
    index = {}
    for n in names:
        index[_key(n)] = n
    for n in names:  # EDHREC shows double-faced cards by their front, but a card really called that wins
        index.setdefault(_key(n.split(" // ")[0]), n)
    blocks, listed = [], []
    for line in text.splitlines():
        line = line.strip().removeprefix("* ")
        counted = re.match(r"\d{1,2}x?\s+(.+)", line)
        name, rest = index.get(_key(line)), ""
        if not name and counted:
            name = index.get(_key(counted[1]))
            listed += [name] if name else []
        if not name and (m := re.match(r"(.+?)(?:\s+|(?=\$))([$+\-\u2212]?\d.*)", line)):
            name, rest = index.get(_key(m[1])), m[2]
        if name:
            blocks.append([name, rest])
        elif blocks:
            blocks[-1][1] += "\n" + line
    cards = {}
    for name, after in blocks:  # a card can be on the page more than once, not always with its numbers
        decks, synergy = _numbers(after)
        if (decks is not None or synergy is not None) and (name not in cards or cards[name][1] is None and synergy is not None):
            cards[name] = [decks, synergy]
    if sum(s is not None for _, s in cards.values()) >= MIN_CARDS:
        return dict(cards=cards, score=score, average=[])
    listed = list(dict.fromkeys(listed))
    return dict(cards={}, score=score, average=listed if len(listed) >= MIN_LIST else [])


def mentions(text, commanders):
    """Is this page about these commanders?"""
    page = _key(text)
    return all(_key(c.split(" // ")[0]) in page for c in commanders)


def score_text(page, name):
    """'lift 4.8' or 'synergy +34%', or ''."""
    score = (page.get("cards", {}).get(name) or (None, None))[1]
    return "" if score is None else f"lift {score:g}" if page.get("score") == "lift" else f"synergy {score:+g}%"


def label(page, name):
    """'in 52% of decks, lift 4.8' for one card, or ''."""
    decks, _ = page.get("cards", {}).get(name) or (None, None)
    out = [f"in {decks:g}% of decks"] if decks is not None else []
    out += [score_text(page, name)] if score_text(page, name) else []
    out += ["in the average deck"] if name in page.get("average", []) else []
    return ", ".join(out)
