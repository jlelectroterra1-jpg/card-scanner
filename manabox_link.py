"""Read the user's own shared ManaBox deck from its link: one page load each time they paste one.
Only the card list is read; pictures and prices come from the app's own Scryfall data."""
import html
import json
import re

import requests

HEADERS = {"User-Agent": "HomeCardScanner/0.9 (personal deck import)"}
LINK = re.compile(r"(?:https?://)?(?:www\.)?manabox\.app/decks/([\w-]+)", re.I)
BOARDS = {0: "commander", 1: "commander", 2: "main", 3: "main", 4: "sideboard", 5: "maybe"}  # ManaBox's own numbers


class LinkError(Exception):
    pass


def deck_link(text):
    """The full deck link if that's what was copied (alone or in a short message), else None."""
    m = LINK.search(text) if len(text.strip().splitlines()) <= 3 else None
    return f"https://manabox.app/decks/{m.group(1)}" if m else None


def fetch(link):
    """(deck name, rows for DeckStore.match_rows). Raises LinkError with a plain message."""
    try:
        r = requests.get(link, headers=HEADERS, timeout=20)
        r.raise_for_status()
    except requests.RequestException:
        raise LinkError("couldn't reach ManaBox - check the internet and try again") from None
    r.encoding = "utf-8"
    return read_page(r.text)


def _plain(v):
    """Undo the page's packing: [0, value] is a value, [1, [...]] is a list."""
    if isinstance(v, dict):
        return {k: _plain(x) for k, x in v.items()}
    if isinstance(v, list) and len(v) == 2:
        return [_plain(x) for x in v[1]] if v[0] == 1 else _plain(v[1])
    return v


def read_page(page):
    if "<title>Unknown deck</title>" in page:
        raise LinkError("ManaBox says that deck doesn't exist - check the link")
    try:
        packed = next(p for p in re.findall(r'<astro-island[^>]*? props="([^"]*)"', page) if "&quot;cards&quot;" in p)
        deck = _plain(json.loads(html.unescape(packed)))["deck"]
        rows = []
        for c in deck["cards"]:
            pic = re.search(r"/([0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})\.", json.dumps(c.get("images")))
            rows.append(dict(name=str(c["name"]), quantity=max(1, int(c["quantity"])),
                             role=BOARDS.get(c.get("boardCategory"), "main"),
                             finish={"Foil": "foil", "Etched": "etched"}.get(c.get("variant"), "nonfoil"),
                             set_code=str(c.get("setId") or ""), number=str(c.get("collectorNumber") or ""),
                             scryfall_id=pic.group(1) if pic else None))
        return str(deck.get("name") or "Imported deck"), rows
    except (StopIteration, ValueError, KeyError, TypeError, AttributeError):
        raise LinkError("couldn't read that ManaBox page - export the deck as a file instead") from None
