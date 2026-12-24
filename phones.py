"""Who may use the web app: this PC, and the phones you let in with a code that only this PC shows.

data/phones.json keeps a fingerprint of each phone's key, never the key itself.
"""
import hashlib
import hmac
import json
import os
import secrets
import shutil
import subprocess
import threading
import time

CODE_SECONDS, TRIES = 600, 5
FORGET_DAYS = 180  # a phone that stays away this long must ask again
DAY = 86400

_lock = threading.Lock()
_code = dict(code="", until=0, tries=0)
_away = dict(at=0, url="")


def _print(key):
    return hashlib.sha256(key.encode()).hexdigest()


def load(path):
    try:
        with open(path, encoding="utf-8") as f:
            return [p for p in json.load(f) if p["seen"] > time.time() - FORGET_DAYS * DAY]
    except (OSError, ValueError, KeyError, TypeError):
        return []  # nobody gets in by a broken file


def _save(path, phones):
    with open(path + ".part", "w", encoding="utf-8") as f:
        json.dump(phones, f)
    os.replace(path + ".part", path)


def new_code():
    """A number for one phone, good for 10 minutes, 5 tries and one use."""
    with _lock:
        _code.update(code=f"{secrets.randbelow(10**6):06d}", until=time.time() + CODE_SECONDS, tries=TRIES)
        return _code["code"]


def current_code():
    return _code["code"] if time.time() < _code["until"] else ""


def join(path, code, name):
    """The new phone's key, or None when the code is wrong, old or used."""
    with _lock:
        if not current_code():
            return None
        if not hmac.compare_digest(_code["code"].encode(), str(code).encode()):
            _code["tries"] -= 1
            if _code["tries"] <= 0:
                _code["code"] = ""
            return None
        _code["code"] = ""
        key, now = secrets.token_urlsafe(32), time.time()
        _save(path, load(path) + [dict(id=secrets.token_hex(4), name=name, key=_print(key), added=now, seen=now)])
        return key


def known(path, key):
    """Is this the key of a phone you let in?"""
    if not key:
        return False
    with _lock:
        phones, mark = load(path), _print(key)
        phone = next((p for p in phones if hmac.compare_digest(p["key"], mark)), None)
        if phone and phone["seen"] < time.time() - DAY:
            phone["seen"] = time.time()
            _save(path, phones)
        return bool(phone)


def remove(path, phone_id):
    with _lock:
        _save(path, [p for p in load(path) if p["id"] != phone_id])


def kind(agent):
    """A name for the list: iPhone, iPad, Android or Computer."""
    return next((k for k in ("iPhone", "iPad", "Android") if k in (agent or "")), "Computer")


def tailscale():
    """Where Tailscale is on this PC, or None."""
    usual = os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"), "Tailscale", "tailscale.exe")
    return shutil.which("tailscale") or (usual if os.path.exists(usual) else None)


def away(port):
    """The address that works anywhere, once "Use Anywhere.bat" has run; else ""."""
    if time.time() - _away["at"] < 20:
        return _away["url"]
    url, exe = "", tailscale()
    if exe:
        try:
            out = subprocess.run([exe, "serve", "status", "--json"], capture_output=True, timeout=5, text=True, encoding="utf-8",
                                 creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
            for site, says in (json.loads(out or "{}").get("Web") or {}).items():
                if (says.get("Handlers") or {}).get("/", {}).get("Proxy", "").endswith(f":{port}") and site.endswith(".ts.net:443"):
                    url = "https://" + site[:-len(":443")]
        except (OSError, ValueError, AttributeError, subprocess.SubprocessError):
            pass
    _away.update(at=time.time(), url=url)
    return url
