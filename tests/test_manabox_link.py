"""Importing a shared ManaBox deck link. No internet: the page is a small copy of the real layout."""
import html
import json
import os
import sys
import time
import types
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.dirname(HERE), HERE]
import manabox_link  # noqa: E402
from decks_view import DeckImportPreview, DecksScreen  # noqa: E402
from test_decks import DeckBase  # noqa: E402

LINK = "https://manabox.app/decks/AaKduuuZfxe-IxhK4XleZQ"


def page(cards):
    def pack(v):
        if isinstance(v, dict):
            return [0, {k: pack(x) for k, x in v.items()}]
        return [1, [pack(x) for x in v]] if isinstance(v, list) else [0, v]
    props = html.escape(json.dumps({"deck": pack({"name": "My deck", "cards": cards})}))
    return f'<astro-island uid="a" props="{{}}"></astro-island><astro-island uid="b" props="{props}" ssr>'


class LinkTests(DeckBase):
    def entry(self, card, board=3, qty=1, variant="Normal", pic=True):
        url = f"https://cards.scryfall.io/small/front/6/6/{card['id']}.jpg?1"
        return dict(name=card["name"], quantity=qty, boardCategory=board, variant=variant, setId=card["set_code"],
                    collectorNumber=card["collector_number"], images=[{"imageUrlSmall": url}] if pic else [])

    def test_what_counts_as_a_link(self):
        self.assertEqual(manabox_link.deck_link(f" {LINK}?x=1\n"), LINK)
        self.assertEqual(manabox_link.deck_link("My deck: manabox.app/decks/abc_1"), "https://manabox.app/decks/abc_1")
        self.assertIsNone(manabox_link.deck_link("1 Sol Ring\n1 Island"))
        self.assertIsNone(manabox_link.deck_link("https://example.com/decks/abc"))

    def test_exact_printings_and_boards(self):
        old = self.st.printings("Sol Ring")[-1]  # not the one a bare name would give
        foil = next(p for p in self.st.printings("Arcane Signet") if "foil" in (p["finishes"] or "").split(","))
        name, rows = manabox_link.read_page(page([
            self.entry(old), self.entry(foil, variant="Foil", pic=False), self.entry(self.card("Island"), qty=6),
            self.entry(self.card("Ponder"), board=5), self.entry(self.card("Atraxa, Praetors' Voice"), board=0)]))
        got = {r["name"]: r for r in self.st.match_rows(rows)}
        self.assertEqual(name, "My deck")
        self.assertEqual((got["Sol Ring"]["card"]["id"], got["Sol Ring"]["status"]), (old["id"], "id"))
        self.assertEqual((got["Arcane Signet"]["card"]["id"], got["Arcane Signet"]["finish"]), (foil["id"], "foil"))
        self.assertEqual([got[n]["role"] for n in ("Island", "Ponder", "Atraxa, Praetors' Voice")],
                         ["main", "maybe", "commander"])
        self.assertEqual(got["Island"]["quantity"], 6)

    def test_bad_pages_say_so(self):
        for bad in ("<title>Unknown deck</title>", "<html>changed</html>", page([{"nope": 1}])):
            with self.assertRaises(manabox_link.LinkError):
                manabox_link.read_page(bad)

    def test_paste_opens_the_preview(self):
        opened, toasts = [], []
        app = types.SimpleNamespace(userdb=self.db, settings={"currency": "USD"}, dialog=None, money=str,
                                    clipboard_text=lambda: LINK, toast=lambda t, *_: toasts.append(t),
                                    toast_text=lambda: None, pending_deck_scan=lambda: None, open_dialog=opened.append)
        s = DecksScreen(app, 1200, 700, store=self.st)
        rows = manabox_link.read_page(page([self.entry(self.card("Sol Ring"))]))
        for answer in (rows, manabox_link.LinkError("nope")):
            with mock.patch.object(manabox_link, "fetch", side_effect=[answer]):
                s.import_deck()
                opened.pop().finish("clip")
                for _ in range(100):
                    s.render()
                    if not s.linking:
                        break
                    time.sleep(0.02)
            if answer is rows:
                self.assertIsInstance(opened[-1], DeckImportPreview)
        self.assertEqual(toasts[-1], "No deck: nope")
        self.assertEqual(self.st.deck_list(), [])  # nothing saved before Import is pressed


if __name__ == "__main__":
    unittest.main()
