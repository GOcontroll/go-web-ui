import asyncio
import hashlib
import hmac
import json
import logging
import random
import string
import time
from functools import wraps

from microdot import Microdot, Request, Response, redirect, send_file
from microdot.session import Session, with_session

from ModulineWebUI.conf import modify_conf

logger = logging.getLogger(__name__)

current_passkey = ""
tokens = []

DEFAULT_PASS_HASH = hashlib.sha256("Moduline".encode()).hexdigest()
MIN_PASSKEY_LENGTH = 8

# Brute-force protection of /login (v2.2.3; pentest NHL Stenden 2026-10, finding 5.4: unlimited
# guesses without delay). Per client address: every failed attempt waits LOGIN_FAIL_DELAY before
# it is answered; from the LOGIN_FREE_ATTEMPTS-th failure on, the address is locked out for
# LOGIN_LOCKOUT_FIRST seconds, doubling with every further failure up to LOGIN_LOCKOUT_MAX. While
# locked out the passkey is not checked at all. A successful login clears the address; failures
# older than LOGIN_FORGET_AFTER are forgotten. The client address is the TCP peer, never a
# forwarded-for header (that can be forged); behind the Cloudflare tunnel every client is
# 127.0.0.1, which is behind Cloudflare Access.
LOGIN_FREE_ATTEMPTS = 5
LOGIN_FAIL_DELAY = 1.0
LOGIN_LOCKOUT_FIRST = 60
LOGIN_LOCKOUT_MAX = 900
LOGIN_FORGET_AFTER = 3600
LOGIN_MAX_TRACKED = 1024

# client address -> {"failures": int, "last": float, "locked_until": float}
_login_failures = {}


def _client_address(req: Request) -> str:
    try:
        return str(req.client_addr[0])
    except (TypeError, IndexError):
        return "unknown"


def login_locked_for(address: str, now: float) -> int:
    """Seconds the address is still locked out, 0 when it may try."""
    entry = _login_failures.get(address)
    if entry is None:
        return 0
    if now - entry["last"] > LOGIN_FORGET_AFTER:
        del _login_failures[address]
        return 0
    return max(0, int(entry["locked_until"] - now + 0.999))


def register_login_failure(address: str, now: float) -> int:
    """Count a failed attempt; returns the lockout in seconds it starts (0 for none)."""
    if address not in _login_failures and len(_login_failures) >= LOGIN_MAX_TRACKED:
        # Bounded memory: forget the addresses that are not locked out.
        for key in [k for k, v in _login_failures.items() if v["locked_until"] <= now]:
            del _login_failures[key]
    entry = _login_failures.setdefault(address, {"failures": 0, "last": now, "locked_until": 0.0})
    if now - entry["last"] > LOGIN_FORGET_AFTER:
        entry["failures"] = 0
    entry["failures"] += 1
    entry["last"] = now
    lockout = 0
    if entry["failures"] >= LOGIN_FREE_ATTEMPTS:
        lockout = min(LOGIN_LOCKOUT_MAX, LOGIN_LOCKOUT_FIRST * 2 ** (entry["failures"] - LOGIN_FREE_ATTEMPTS))
        entry["locked_until"] = now + lockout
    return lockout


def register_login_success(address: str):
    _login_failures.pop(address, None)


def passkey_matches(passkey: str) -> bool:
    """Compare the hash of the passkey with the configured hash in constant time."""
    candidate = hashlib.sha256(passkey.encode()).hexdigest()
    return hmac.compare_digest(candidate, current_passkey)


def set_passkey(key: str):
    global current_passkey
    current_passkey = key


def get_passkey() -> str:
    global current_passkey
    return current_passkey


def authenticate_token(token: str) -> bool:
    try:
        tokens.index(token)
        return True
    except ValueError:
        return False


def register_token(token: str):
    tokens.append(token)


def remove_token(token: str):
    try:
        tokens.remove(token)
    except ValueError:
        pass


def auth(func):
    @wraps(func)
    async def wrapper(req: Request, session: Session, *args, **kwargs):
        if not authenticate_token(session.get("token")):
            return redirect("/")
        return await func(req, session, *args, **kwargs)

    return wrapper


app = Microdot()
Session(
    app,
    secret_key="".join(
        random.SystemRandom().choice(string.ascii_uppercase + string.digits)
        for _ in range(10)
    ),
)  # generate new session key when the server is restarted
Response.default_content_type = "text/html"


@app.get("/")
@with_session
async def index(req: Request, session: Session):
    token = session.get("token")
    if token is None or not authenticate_token(token):
        return send_file("ModulineWebUI/login.html")
    elif authenticate_token(token):
        return redirect("/static/home.html")


@app.post("/login")
@with_session
async def login(req: Request, session: Session):
    address = _client_address(req)
    locked = login_locked_for(address, time.monotonic())
    if locked:
        # Not even checked: a locked-out client learns nothing about the passkey.
        return json.dumps({"err": f"Too many failed attempts, try again in {locked} s"}), 429
    passkey = req.json
    if not isinstance(passkey, str):
        return json.dumps({"err": "Incorrect password"}), 400
    if passkey_matches(passkey):
        register_login_success(address)
        token = "".join(
            random.SystemRandom().choice(string.ascii_uppercase + string.digits)
            for _ in range(10)
        )  # generate new token for every new authorized session
        session["token"] = token
        register_token(token)
        session.save()
        return json.dumps("success")
    lockout = register_login_failure(address, time.monotonic())
    if lockout:
        logger.warning("web UI login: failed attempt from %s, locked out for %d s", address, lockout)
    else:
        logger.warning("web UI login: failed attempt from %s", address)
    await asyncio.sleep(LOGIN_FAIL_DELAY)
    return json.dumps({"err": "Incorrect password"})


@app.post("/logout")
@with_session
async def logout(req: Request, session: Session):
    remove_token(session.get("token"))
    session.delete()
    return redirect("/")


@app.post("/api/set_passkey")
@with_session
@auth
async def set_passkey_route(req: Request, session: Session):
    data: dict = req.json
    new_passkey = data.get("passkey") if isinstance(data, dict) else None
    if not isinstance(new_passkey, str) or len(new_passkey) < MIN_PASSKEY_LENGTH:
        return json.dumps(
            {"err": f"Could not change password: use at least {MIN_PASSKEY_LENGTH} characters."}
        )
    pass_hash = hashlib.sha256(new_passkey.encode())
    passkey = pass_hash.hexdigest()
    if passkey == DEFAULT_PASS_HASH:
        return json.dumps(
            {"err": "Could not change password: the factory default password is not allowed."}
        )
    try:
        modify_conf("pass_hash", passkey)
    except (FileNotFoundError, PermissionError, OSError) as ex:
        return json.dumps(
            {
                "err": "Could not save the new password, password unchanged",
                "deets": f"{ex}",
            }
        )
    set_passkey(passkey)
    return json.dumps({})


#########################################################################################################

# file hosting


@app.route("/static/<path:path>")
@with_session
@auth
async def static(req: Request, session: Session, path: str):
    if ".." in path:
        return "Not allowed", 404
    return send_file("ModulineWebUI/static/" + path)


@app.route("/style/<path:path>")
async def style(req: Request, path):
    if ".." in path:
        return "Not allowed", 404
    return send_file("ModulineWebUI/style/" + path)


@app.route("/js/<path:path>")
async def js(request: Request, path):
    if ".." in path:
        return "Not allowed", 404
    return send_file("ModulineWebUI/js/" + path)


@app.route("/assets/<path:path>")
async def assets(request: Request, path):
    if ".." in path:
        return "Not allowed", 404
    return send_file("ModulineWebUI/assets/" + path)


@app.get("/favicon.ico")
async def favicon(request: Request):
    return send_file("ModulineWebUI/favicon.ico")
