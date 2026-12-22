"""AI deck advice: the facts the AI reads (brief), asking Claude (ask), and the rules every swap
has to pass (check). The AI only sees real card text from cards.db, and nothing it suggests
reaches the user without passing check().

Claude is reached through the Claude Code command already on this PC, signed in with your own
Claude plan. API keys are removed from its environment, so it can never bill an API account.

    python advisor.py <deck id>              print the brief
    python advisor.py <deck id> answer.json  check an answer (the format is in PROMPT)"""
import glob
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

import analyser

MAX_SWAPS = 5
TIMEOUT = 420
MODEL = "opus"
POWER = {"casual": "casual", "improve": "focused, mid power", "high": "high power"}
PROMPT = """You are an expert Magic: The Gathering Commander deck builder improving one real deck.

Work out exactly how the commander's own text makes this deck win, step by step, before anything
else. Judge every card by what it does for THAT plan, not by a generic template or keyword
overlap. Look for combos already in the deck and never break one. Rely only on the card text
below, never on memory.

Then suggest swaps. Each "cut" must be a card listed under DECK and each "add" a card listed under
OWNED AND FREE, copied exactly. Never cut a card listed under NEVER CUT. Do not use a card twice.
Prefer few, clearly better swaps over filler, and say so honestly when a swap is a close call.

Write for a player, in plain English, no jargon you do not explain. Answer with ONLY this JSON:
{"plan": "how the deck wins, in exactly two sentences",
 "problems": [{"title": "short name", "detail": "one sentence", "cards": ["cards in the deck this is about"]}],
 "swaps": [{"cut": "name", "add": "name", "fixes": "title of the problem it fixes", "why": "one or two short sentences"}]}
Give the 2 or 3 biggest problems, and up to 8 swaps with the best first."""
COUNTED = ("Ramp", "Card Draw", "Removal", "Board Wipe", "Counterspell", "Protection", "Tutor", "Finisher")


def brief(udb, store, deck_id):
    """The deck, its counts, and EVERY free card you own that is legal in it - no scoring, so
    nothing useful is filtered out before it has been read."""
    cd = analyser.card_data(udb)
    rows = [r for r in store.deck_cards(deck_id) if r["role"] in ("commander", "partner", "main")]
    commanders = [r["card_name"] for r in rows if r["role"] != "main"]
    identity = {c for n in commanders for c in (cd.info(n) or {}).get("color_identity") or ""}
    in_deck = {r["card_name"] for r in rows}
    rejected = {n for n, v in udb.suggestion_feedback(deck_id).items() if v == "not_for_deck"}
    owned = []
    for name, own in analyser.ownership_map(udb, deck_id).items():
        info = cd.info(name)
        if (info and own["free"] > 0 and name not in in_deck and name not in rejected
                and info["legal_commander"] == "legal" and set(info["color_identity"] or "") <= identity):
            owned.append(name)
    counts, curve, unknown = {}, {}, []
    for r in rows:
        info = cd.info(r["card_name"])
        if info is None:
            unknown.append(r["card_name"])
            continue
        if r["role"] != "main":
            continue
        front = info["type_line"].split(" // ")[0]
        roles = ["Lands"] if "Land" in front else [x for x in COUNTED if x in cd.roles.get(info["name"], {})]
        for role in roles:
            counts.setdefault(role, []).extend([r["card_name"]] * r["quantity"])
        if "Land" not in front:
            mv = int(info["cmc"] or 0)
            curve[mv] = curve.get(mv, 0) + r["quantity"]
    return dict(commanders=commanders, identity=identity, main=sorted(in_deck - set(commanders)), counts=counts,
                curve=dict(sorted(curve.items())), size=sum(r["quantity"] for r in rows), unknown=unknown,
                owned=sorted(owned), rejected=rejected, info=cd.info,
                never_cut={n for n, f in udb.card_flags(deck_id).items() if "never_cut" in f})


def check(b, answer):
    """(passed swaps, [(swap, why it was thrown out)], problems with only cards really in the deck)."""
    passed, failed, main, owned = [], [], set(b["main"]), set(b["owned"])
    for s in answer.get("swaps") or []:
        cut, add = s.get("cut"), s.get("add")
        why = ("only 5 swaps at a time" if len(passed) >= MAX_SWAPS
               else f"{cut} is not in the deck" if cut not in main
               else f"you said never cut {cut}" if cut in b["never_cut"]
               else f"{cut} is already being cut" if cut in {p["cut"] for p in passed}
               else f"{add} is already being added" if add in {p["add"] for p in passed}
               else f"you rejected {add} for this deck" if add in b["rejected"]
               else f"{add} is not a legal, in-colour card you own with a free copy" if add not in owned
               else "" if s.get("fixes") and s.get("why") else "no reason given")
        failed.append((s, why)) if why else passed.append(s)
    problems = [dict(p, cards=[n for n in dict.fromkeys(p.get("cards") or []) if n in main])
                for p in (answer.get("problems") or [])[:3]]
    return passed, failed, problems


def as_text(b):
    def line(n):
        i = b["info"](n)
        if not i:
            return f"{n} | NOT FOUND"
        text = re.sub(r" \([^)]*\)", "", i["oracle_text"] or "").replace("\n", " / ")  # reminder text only adds length
        pt = f" {i['power']}/{i['toughness']}" if i.get("power") is not None and i.get("toughness") else ""
        return f"{n} | {i['mana_cost'] or '-'} | {i['type_line']}{pt} | {text}"
    out = ["COMMANDER"] + [line(n) for n in b["commanders"]]
    out += [f"\nCOUNTS ({b['size']} cards)", f"mana curve: {b['curve']}"]
    out += [f"{r}: {len(v)} - {', '.join(dict.fromkeys(v))}" for r, v in b["counts"].items()]
    out += [f"\nNEVER CUT: {', '.join(sorted(b['never_cut'])) or 'none'}", f"NOT FOUND: {', '.join(b['unknown']) or 'none'}"]
    out += ["\nDECK"] + [line(n) for n in b["main"]]
    return "\n".join(out + [f"\nOWNED AND FREE ({len(b['owned'])})"] + [line(n) for n in b["owned"]])


# ---------------------------------------------------------------- asking Claude

class AdviceError(Exception):
    pass


class NotSignedIn(AdviceError):
    pass


def find_claude():
    """The Claude Code command: installed on its own, or the copy inside the VS Code extension."""
    found = glob.glob(os.path.expanduser("~/.vscode/extensions/anthropic.claude-code-*/resources/native-binary/claude.exe"))
    return shutil.which("claude") or (max(found, key=os.path.getmtime) if found else None)


def _env():
    return {k: v for k, v in os.environ.items() if not k.upper().startswith(("ANTHROPIC", "CLAUDE"))}


def sign_in():
    """Open Claude's own sign-in (it uses the browser). The app never sees the password."""
    exe = find_claude()
    if not exe:
        raise AdviceError("Claude Code isn't on this PC yet")
    subprocess.Popen([exe, "auth", "login"], env=_env(), creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0))


def _claude(text):
    exe = find_claude()
    if not exe:
        raise AdviceError("Claude Code isn't on this PC yet - install the Claude Code extension in VS Code")
    try:
        r = subprocess.run([exe, "-p", "--output-format", "json", "--model", MODEL, "--tools", "", "--setting-sources", "",
                            "--strict-mcp-config", "--no-session-persistence", "--system-prompt",
                            "You improve Magic decks and answer only with JSON."],
                           input=PROMPT + "\n\n" + text, capture_output=True, text=True, encoding="utf-8", errors="replace",
                           timeout=TIMEOUT, env=_env(), cwd=tempfile.gettempdir(),
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except subprocess.TimeoutExpired:
        raise AdviceError("Claude took too long - try again in a moment") from None
    try:
        out = json.loads(r.stdout)
    except ValueError:
        raise AdviceError((r.stderr or r.stdout or "no answer from Claude").strip()[:200]) from None
    said = str(out.get("result") or "")
    if out.get("is_error"):
        if re.search(r"authenticat|log ?in|oauth|api key", said, re.I):
            raise NotSignedIn("Sign in to Claude first")
        raise AdviceError(said[:200] or "Claude couldn't answer")
    return said


def ask(b, goal="improve", plan_note="", history="", send=_claude):
    """Ask for a plan, problems and swaps, then keep only what passes check()."""
    text = as_text(b) + f"\n\nTABLE POWER LEVEL: {POWER.get(goal, goal)}"
    if plan_note:
        text += f"\nTHE OWNER SAYS ABOUT THE PLAN (this overrides your own reading): {plan_note}"
    if history:
        text += f"\nWHAT THE OWNER THOUGHT OF EARLIER SUGGESTIONS:\n{history}"
    said = send(text)
    try:
        answer = json.loads(said[said.index("{"):said.rindex("}") + 1])
        swaps, failed, problems = check(b, answer)
    except (ValueError, AttributeError, TypeError):
        raise AdviceError("Claude's answer wasn't readable - try again") from None
    return dict(plan=str(answer.get("plan") or ""), problems=problems, swaps=swaps, thrown_out=len(failed),
                counts={r: len(v) for r, v in b["counts"].items()})


# ---------------------------------------------------------------- what the app remembers per deck

def _key(udb, deck_id):
    r = udb.conn.execute("SELECT created_at FROM decks WHERE id = ?", (deck_id,)).fetchone()
    return f"advice:{deck_id}:{r[0] if r else ''}"  # ids are reused after a delete, the creation time isn't


def load_state(udb, deck_id):
    return json.loads(udb.meta_get(_key(udb, deck_id)) or "{}")


def save_state(udb, deck_id, **changes):
    state = dict(load_state(udb, deck_id), **changes)
    udb.meta_set(_key(udb, deck_id), json.dumps(state))
    return state


def list_stamp(rows):
    """Changes whenever the deck's card list does."""
    return hashlib.sha1(repr(sorted((r["card_name"], r["quantity"], r["role"]) for r in rows)).encode()).hexdigest()


def trying(udb, deck_id):
    """Applied swaps still in the deck that you haven't judged yet: [{out, into}]."""
    verdicts = udb.suggestion_feedback(deck_id)
    names = {r[0] for r in udb.conn.execute("SELECT card_name FROM deck_cards WHERE deck_id = ?", (deck_id,))}
    out = {}
    for (swaps,) in udb.conn.execute("SELECT swaps FROM applied_changes WHERE deck_id = ? AND undone_at IS NULL ORDER BY id",
                                     (deck_id,)):
        for s in json.loads(swaps):
            if s["into"] in names and s["into"] not in verdicts:
                out[s["into"]] = s
    return list(out.values())


if __name__ == "__main__":
    from decks import DeckStore
    from userdb import UserDB
    sys.stdout.reconfigure(encoding="utf-8")
    db = UserDB(os.environ["CARDSCAN_DB"]) if os.environ.get("CARDSCAN_DB") else UserDB()
    facts = brief(db, DeckStore(db), int(sys.argv[1]))
    if len(sys.argv) < 3:
        print(as_text(facts))
    else:
        with open(sys.argv[2], encoding="utf-8") as f:
            good, bad, found = check(facts, json.load(f))
        for p in found:
            print(f"{p.get('title')}: {len(p['cards'])} - {', '.join(p['cards'])}")
        for s in good:
            print(f"PASS  -{s['cut']}  +{s['add']}")
        for s, why in bad:
            print(f"FAIL  -{s.get('cut')}  +{s.get('add')}: {why}")
    db.close()
