# Card Scanner

A free website for your Magic: The Gathering cards and Commander decks: scan cards with your phone, see your
collection, build decks, and find swaps with cards you already own.

## Start
Open https://zerkie.pythonanywhere.com on the phone or the PC. **Start Web App.bat** opens the same thing on this PC,
and lets this PC do the heavy work for the website (Claude, real test games, new prices).

If Claude is signed out, double-click **Sign In To Claude.bat**. It uses your own Claude plan; API keys are ignored, so it can't bill an API account.

## What is where
- **Decks:** your decks by bracket. When the prices are more than a month old, **Get new prices and sets** appears here. **Update Prices.bat** does the same.
- **A deck, Swaps:** tell Claude what you want. It reads the real text of the deck and of the free cards you own, and a second look argues against every
  swap. `advisor.py` checks each one in code (real, legal, in colour, free, not in the deck). A card you refuse is not offered to that deck again.
  Nothing changes until you press Swap. Your deck list and free cards are sent to Claude.
- **A deck, Tokens:** the tokens and emblems to bring. Tap one to see which cards make it.
- **A deck, Cards:**
  - **Check** compares your real deck with the app: scan every card, then tick what is right. A card that was in another deck is only
    moved when you say so. **Undo** puts both decks back.
  - **Print** makes a Word file with every card at its real size (63 x 88 mm) and one of each token and emblem (or only those), nine to an A4 page. Print at 100%, never Fit to page. Only the exact version in
    the deck is used; a card without a picture is named. For your own play: the pictures are (c) Wizards of the Coast, so never sell them.
  - **Copy the card list** is on the Print page, for ManaBox, Moxfield and others.
- **Without a PC** (friends on the website): **Swaps** copies the question, your own Claude app answers it (a free account will do), and you paste the answer back. The app checks every swap the same way.
- **How players build it:** Get swaps first lets Claude search the web for guides about your commander (never EDHREC) and keeps that for a month, so it
  knows the usual plans. Your own words and your card list still come first. Only the commander's name is searched.
- **EDHREC numbers** (bottom of Swaps): open the page yourself, copy all of it and paste it there. The numbers show next to swaps and go to Claude as
  hints. The app never contacts EDHREC.
- **Cards**, **Scan** and **Build:** your collection (press a binder to see only its cards; press it again for all; make, rename or remove a binder and move cards between them; **Download** saves the cards you see as a ManaBox CSV file; **Sets** shows how much of each set you have and which cards are missing, each card counted once; **Trade** puts what you give against what you get at today's prices; **Wishlist** keeps the cards you want and what they cost, and opens a card in the search of WZRD TCG or Big Bang Shop; **Worth buying** in a deck shows the cards Claude would buy for it), the phone scanner, and decks made from your free cards (**Let Claude build it** reads every free card and picks the whole deck, in about 7 minutes; needs your PC).

## Test my deck (playtest.py)
Press **Test** on a deck. No AI and no internet needed. The real games run on the PC.

- **Opening hand:** draw 7, keep or take a new hand (the first new one is free, later ones cost a card), then draw turn by turn.
- **Quick games:** 1,000 simple solo games in under a second: good first hands, lands, wrong colours, the commander's turn, mana.
- **Combos:** how often you have all the pieces by turn 5, 8 and 10, counting tutors. It does not check that the combo works.
- **Real games:** one hidden game against each of 50 decks (your own others, then ready-made Commander decks) with
  [Forge](https://github.com/Card-Forge/forge). It takes about 7 minutes in the background. Its computer player is weaker than
  a person, most of all with combos, so compare two tests of your own rather than trusting one number.

Forge is optional and not part of this project: unpack Forge into `data/forge/app` and Java 17 or newer into `data/forge/java`,
and put `userDir=../user/` and `cacheDir=../cache/` in `data/forge/app/forge.profile.properties`. Games are one against one:
games with four computer players often ran out of time.

## Your decks on your phone (phone/, webapp.py)
Double-click **Start Web App.bat**. Your decks open in the browser; **On my phone** lets a phone in: scan the square
or type the number (PC on, window left open). It shows each deck's cards, bracket estimate, mana curve, card types, colours
and tokens. Tap a card for **Find a replacement** (the app looks) or **Swap with my own card** (your free cards that fit the deck; type a name to reach any other card), or open a deck's **Swaps** page: it shows the swaps already found, a box to **tell Claude what you want** (it looks again with your words), and **Make it weaker**. Claude looks on the PC, and the
deck only changes when you press a Swap button (Undo appears straight after). **Cards** is your whole collection: search it, pick a colour or type, and see which deck a card is in. **What can I build?** builds a deck from your free cards for a commander you own; nothing is saved until you press **Save**. **Delete deck** (bottom of a deck's page) keeps its cards or removes them too, and backs up `data/user.db` first. **Scan** opens the phone scanner below; **Send to my PC**
brings the list back, and nothing goes into your collection until you press **Add**. The same scan is never added twice.
**Add** (on Cards) finds a card by name, or adds a ManaBox CSV file. Tap one of your cards to change how many you have. **New deck** takes a pasted list;
in a deck's **Cards**, add a card, take one out or choose the commander, each with Undo.

**Start by itself:** put a shortcut to **Start Web App Hidden.vbs** in the Startup folder (Windows key + R, `shell:startup`). It runs without a window
when you sign in to Windows; problems are written in data/webapp.log. Delete the shortcut to turn it off.

**Who gets in:** this PC, and phones you connected with a number that only this PC shows (one use, 10 minutes, 5 tries). **On my phone**
lists them, with **Remove** for a lost one. A phone not used for 180 days must connect again. Only fingerprints of the phones' keys are kept, in data/phones.json.

**Anywhere, not just at home:** install [Tailscale](https://tailscale.com/download) (free for personal use) on the PC and the phone, sign in to the same account on
both, then double-click **Use Anywhere.bat** once. **On my phone** then shows a private https address; connect the phone again with it.
Only devices signed in to your Tailscale can reach that address, and they still need to be connected. Don't use Tailscale *Funnel*, router port forwarding or another public
tunnel for this app. The PC must be on and awake. The plain home address is not encrypted, so use the https one once you have it, at home too.

**As a website, without your PC (online.py, on PythonAnywhere):** everybody signs in with a name and password and has only their own decks
and cards. It does everything the web app does, and the scanner is part of it (/scanner/).
New swaps, *Make it weaker*, *Find a replacement* and the real test games are done by the PC that is matched with it: they wait there until the PC is on, and the answer comes back by itself.
**Matching with the PC (sync.py):** on the PC, open the website and press **Match with my PC**. While the web app runs on the PC, a change on one side shows
on the other within about a minute. If both changed, nothing is touched until you choose which one is right (Website, on the decks page); a backup is made first. After **Update Prices**, the new prices and
sets go to the website too (only from the PC of the first account, because everybody on the website uses the same card list). `python online.py invite Sam` makes a link with which Sam picks a
password (again for the same name: a new password); `python online.py load Sam` copies this PC's decks and cards into that account while it is still empty;
`python online.py` tries it on http://localhost:8780. Accounts and everybody's cards are in data/online (never in Git); passwords are kept scrambled.

- A combo that just happens to be in a deck is listed with what it does but does not make it a 4 (the rule is about combos you
  mean to play); a strong one makes it at least a 3. Strong or mild is Commander Spellbook's own grade.
- Decks are grouped by bracket. The **Brackets** page has the rules of 14 December 2026 (typed
  into brackets.py) and every Game Changer (from Scryfall, refreshed by Update Prices). Two-card combos come from Commander
  Spellbook (only when the owner allowed it) and are remembered in data/deck_combos.json.
- Tokens come from Scryfall once per card and are remembered in data/tokens.json.
- If the phone can't connect: Windows must allow Python through the firewall for the kind of network the Wi-Fi is set to.

## Phone scanner (web/)
The `web/` folder is the same scanner as a web page for iPhone/Android: the camera,
card finding (OpenCV.js) and name reading (the PP-OCRv5 English model via onnxruntime-web)
all run on the phone; card data and prices come straight from Scryfall. Opened from the web app's Scan page, it can send the list to your PC
(the camera needs a secure page, which the web app on your own Wi-Fi is not, so the two hand over through the address).
It's deployed to GitHub Pages automatically on every push (see `.github/workflows/pages.yml`).

To try it locally: `python -m http.server 8765 --directory web` and open http://localhost:8765.
After `update_db.py`, run `python web/build_data.py` to refresh the phone's name list.

## For developers
- `userdb.py`, `collection.py`, `decks.py`: the database (`data/user.db`). Upgrades run in a transaction, after a backup in `data/backups/`.
- `update_db.py`: Scryfall's card list, in `data/cards.db`.
- `cardroles.py`, `strategy.py`, `synergy.py`, `enablement.py`, `commander.py`, `analyser.py`, `recommend.py`, `cutfinder.py`, `deckbuilder.py`: what cards do and
  what a deck needs, without AI. The website uses them for the deck builder and as hints for Claude.
- `train_model.py` (`train.bat`, an hour or two on an NVIDIA GPU): the picture model of the phone scanner. Then run `python web/build_data.py`.
- Tests: `python -m unittest discover tests`. They use temporary databases, never your cards.

The old PC scanner app was removed on 25 December 2026. It is still in Git: `git show d363917`.
