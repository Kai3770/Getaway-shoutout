#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""FLUCHTFIEBER – wackeliges Physik-Rennen mit Waffen fürs LAN.

Starten:   pip install -r requirements.txt
           python app.py
Spielen:   http://localhost:5000 – Freunde im selben Netz öffnen die angezeigte LAN-Adresse.
           Pro Browser können 1 bis 3 Leute spielen (W/E/R, I/O/P und Pfeiltasten an einer Tastatur).

Aufbau
    content.py    Maps, Waffen, Charaktere, Physik-Zahlen
    game.py       Simulation (60 Ticks/s), Runden, Bots
    app.py        Server: Lobby, Socket.IO, Profile mit Münzen (profiles.json, atomar geschrieben)
"""
import json
import logging
import os
import re
import secrets
import socket
import tempfile
import threading
import time

from flask import Flask, jsonify, render_template, request
from flask_socketio import SocketIO, join_room

import content as C
import game as Gm

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_FILE = os.environ.get("FLUCHT_DB", os.path.join(BASE_DIR, "profiles.json"))
HOST = os.environ.get("HOST", "0.0.0.0")
PORT = int(os.environ.get("PORT", "5000"))
ROOM = "rennen"
MAX_RUNNERS = 8
MAX_LOCAL = 3                  # Spieler pro Browser/Tastatur
RESULTS_SECONDS = 15
NAME_RE = re.compile(r"^[A-Za-z0-9_\-. äöüÄÖÜß]{2,16}$")
PROTOCOL = dict(
    client_to_server=["join", "pick", "buy", "settings", "add_bot", "remove_bot", "start", "input", "to_lobby"],
    server_to_client=["welcome", "lobby", "profiles", "start", "snap", "results", "error_msg"],
)

log = logging.getLogger("fluchtfieber")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")


# --------------------------------------------------------------------------- #
# Profile (Münzen, freigeschaltete Charaktere) – thread-sicher, atomar gespeichert
# --------------------------------------------------------------------------- #
class Profiles:
    def __init__(self, path):
        self.path = path
        self.lock = threading.RLock()
        self.data = {"players": {}}
        self.load()

    def load(self):
        with self.lock:
            try:
                with open(self.path, "r", encoding="utf-8") as fh:
                    raw = json.load(fh)
                if not isinstance(raw, dict) or not isinstance(raw.get("players"), dict):
                    raise ValueError("Format")
                self.data = {"players": {}}
                for k, p in raw["players"].items():
                    fixed = self.fix(p)
                    if fixed:
                        self.data["players"][k] = fixed
            except FileNotFoundError:
                self.data = {"players": {}}
            except (OSError, ValueError) as err:
                backup = "%s.defekt-%d" % (self.path, int(time.time()))
                log.error("profiles.json defekt (%s) – gesichert als %s", err, backup)
                try:
                    os.replace(self.path, backup)
                except OSError:
                    pass
                self.data = {"players": {}}

    @staticmethod
    def fix(p):
        if not isinstance(p, dict) or not isinstance(p.get("name"), str) or not isinstance(p.get("token"), str):
            return None
        out = dict(name=p["name"], token=p["token"], coins=C.COINS["start"], unlocked=list(C.START_CHARACTERS),
                   char=C.START_CHARACTERS[0], stats=dict(matches=0, match_wins=0, rounds_won=0, kills=0))
        if isinstance(p.get("coins"), int) and not isinstance(p.get("coins"), bool) and p["coins"] >= 0:
            out["coins"] = p["coins"]
        if isinstance(p.get("unlocked"), list):
            out["unlocked"] = sorted({c for c in p["unlocked"] if c in C.CHARACTERS} | set(C.START_CHARACTERS))
        if p.get("char") in out["unlocked"]:
            out["char"] = p["char"]
        st = p.get("stats") if isinstance(p.get("stats"), dict) else {}
        for k in out["stats"]:
            if isinstance(st.get(k), int) and st[k] >= 0:
                out["stats"][k] = st[k]
        return out

    def save(self):
        with self.lock:
            folder = os.path.dirname(self.path) or "."
            os.makedirs(folder, exist_ok=True)
            fd, tmp = tempfile.mkstemp(prefix=".profiles-", suffix=".tmp", dir=folder)
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as fh:
                    json.dump(self.data, fh, ensure_ascii=False, indent=1)
                    fh.flush()
                    os.fsync(fh.fileno())
                os.replace(tmp, self.path)
            except Exception:
                try:
                    os.unlink(tmp)
                except OSError:
                    pass
                log.exception("profiles.json konnte nicht geschrieben werden")

    @staticmethod
    def public(p):
        return {k: v for k, v in p.items() if k != "token"}

    def login(self, name, token):
        """Gibt (profil, neues_token_oder_None) zurück. Neue Namen werden angelegt."""
        name = (name or "").strip()
        if not NAME_RE.match(name):
            raise ValueError("Name: 2–16 Zeichen (Buchstaben, Zahlen, Leerzeichen, _ - .).")
        key = name.lower()
        with self.lock:
            p = self.data["players"].get(key)
            if p is None:
                tok = secrets.token_urlsafe(16)
                p = self.fix(dict(name=name, token=tok))
                self.data["players"][key] = p
                self.save()
                return self.public(p), tok
            if not isinstance(token, str) or not secrets.compare_digest(token, p["token"]):
                raise ValueError("Der Name „%s“ gehört schon jemand anderem." % p["name"])
            return self.public(p), None

    def get(self, name):
        with self.lock:
            p = self.data["players"].get(name.lower())
            return self.public(p) if p else None

    def buy(self, name, char):
        with self.lock:
            p = self.data["players"][name.lower()]
            if char not in C.CHARACTERS:
                raise ValueError("Diesen Charakter gibt es nicht.")
            if char in p["unlocked"]:
                raise ValueError("Schon freigeschaltet.")
            price = C.CHARACTERS[char]["price"]
            if p["coins"] < price:
                raise ValueError("Dir fehlen %d Münzen." % (price - p["coins"]))
            p["coins"] -= price
            p["unlocked"].append(char)
            p["char"] = char
            self.save()
            return self.public(p)

    def pick(self, name, char):
        with self.lock:
            p = self.data["players"][name.lower()]
            if char not in p["unlocked"]:
                raise ValueError("Diesen Charakter hast du noch nicht.")
            p["char"] = char
            self.save()
            return self.public(p)

    def award(self, name, coins=0, **stats):
        with self.lock:
            p = self.data["players"].get(name.lower())
            if not p:
                return None
            p["coins"] += max(0, int(coins))
            for k, v in stats.items():
                p["stats"][k] = p["stats"].get(k, 0) + int(v)
            self.save()
            return self.public(p)

    def board(self, n=10):
        with self.lock:
            rows = sorted(self.data["players"].values(), key=lambda p: (-p["stats"]["match_wins"], -p["stats"]["rounds_won"]))
            return [dict(name=p["name"], wins=p["stats"]["match_wins"], rounds=p["stats"]["rounds_won"]) for p in rows[:n]]


PROFILES = Profiles(DB_FILE)


# --------------------------------------------------------------------------- #
# Lobby (eine pro Server)
# --------------------------------------------------------------------------- #
class Lobby:
    def __init__(self):
        self.lock = threading.RLock()
        self.clients = {}              # sid -> [name, name2?]
        self.bots = []
        self.host = None
        self.phase = "lobby"           # lobby | game | results
        self.game = None
        self.results = None
        self.results_until = 0.0
        self.bot_seq = 0
        self.settings = dict(maps="mix", wins=3)

    def runners_count(self):
        return sum(len(n) for n in self.clients.values()) + len(self.bots)

    def local_players(self):
        out = []
        for sid, names in self.clients.items():
            for slot, name in enumerate(names):
                prof = PROFILES.get(name)
                out.append(dict(id="%s#%d" % (sid, slot), sid=sid, slot=slot, name=name,
                                char=prof["char"] if prof else "gauner"))
        return out

    def view(self):
        return dict(phase=self.phase, host=self.host, settings=dict(self.settings), players=self.local_players(),
                    bots=list(self.bots), max=MAX_RUNNERS, board=PROFILES.board())

    def add(self, sid, names):
        if self.runners_count() + len(names) > MAX_RUNNERS:
            while self.bots and self.runners_count() + len(names) > MAX_RUNNERS:
                self.bots.pop()
            if self.runners_count() + len(names) > MAX_RUNNERS:
                raise ValueError("Das Rennen ist voll (%d Fahrer)." % MAX_RUNNERS)
        taken = {n.lower() for ns in self.clients.values() for n in ns}
        for n in names:
            if n.lower() in taken:
                raise ValueError("„%s“ ist schon in der Lobby." % n)
        self.clients[sid] = list(names)
        if self.host is None:
            self.host = sid

    def remove(self, sid):
        names = self.clients.pop(sid, None)
        if names is None:
            return
        if self.game and not self.game.over:
            for slot in range(len(names)):
                self.game.remove("%s#%d" % (sid, slot))
        if self.host == sid:
            self.host = next(iter(self.clients), None)
        if not self.clients:
            self.game = None
            self.phase = "lobby"

    def start(self):
        if self.runners_count() < 1:
            raise ValueError("Niemand da.")
        rs = [Gm.Runner(p["id"], p["name"], p["char"]) for p in self.local_players()]
        for b in self.bots:
            rs.append(Gm.Runner(b["id"], b["name"], b["char"], bot=b["level"]))
        maps = list(C.MAPS)
        seed = int(time.time() * 1000) & 0xFFFFFFFF
        if self.settings["maps"] == "mix":
            import random
            random.Random(seed).shuffle(maps)
        else:
            maps = [self.settings["maps"]]
        self.game = Gm.Game(rs, map_order=maps, wins_needed=self.settings["wins"], seed=seed)
        self.phase = "game"
        self.results = None
        return self.start_payload()

    def start_payload(self):
        return dict(roster=self.game.roster(), wins=self.game.wins_needed)

    def human_name(self, rid):
        sid, _, slot = rid.partition("#")
        names = self.clients.get(sid)
        if names and slot.isdigit() and int(slot) < len(names):
            return sid, names[int(slot)]
        return None, None


LOBBY = Lobby()

app = Flask(__name__, template_folder=os.path.join(BASE_DIR, "templates"), static_folder=os.path.join(BASE_DIR, "static"))
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", secrets.token_hex(16))
socketio = SocketIO(app, async_mode="threading", cors_allowed_origins="*", ping_interval=10, ping_timeout=20)


def client_config():
    return dict(tick_rate=C.TICK_RATE, body_r=C.BODY_R, maps=C.MAPS, items=C.ITEMS, characters=C.CHARACTERS,
                start_characters=C.START_CHARACTERS, coins=C.COINS, charge_max=C.PHYS["charge_max"],
                difficulties=list(C.DIFFICULTY), max_runners=MAX_RUNNERS, countdown=Gm.COUNTDOWN,
                bits=dict(left=Gm.LEFT, right=Gm.RIGHT, action=Gm.ACTION), protocol=PROTOCOL)


def err(sid, msg):
    socketio.emit("error_msg", dict(message=msg), to=sid)


def send_profiles(sid):
    names = LOBBY.clients.get(sid, [])
    socketio.emit("profiles", [PROFILES.get(n) for n in names], to=sid)


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/api/config")
def api_config():
    return jsonify(client_config())


@app.route("/api/health")
def api_health():
    return jsonify(ok=True, phase=LOBBY.phase)


@app.after_request
def no_cache(resp):
    resp.headers["Cache-Control"] = "no-store"
    return resp


@socketio.on("connect")
def on_connect(auth=None):
    ensure_loop()


@socketio.on("disconnect")
def on_disconnect(reason=None):
    sid = request.sid
    with LOBBY.lock:
        known = sid in LOBBY.clients
        LOBBY.remove(sid)
        v = LOBBY.view() if known else None
    if v:
        socketio.emit("lobby", v, to=ROOM)


def guarded(fn):
    def wrapper(data=None):
        sid = request.sid
        try:
            data = data if isinstance(data, dict) else {}
            with LOBBY.lock:
                if fn.__name__ != "on_join" and sid not in LOBBY.clients:
                    return err(sid, "Bitte zuerst beitreten.")
                return fn(sid, data)
        except ValueError as e:
            err(sid, str(e))
        except Exception:
            log.exception("Fehler in %s", fn.__name__)
            err(sid, "Interner Serverfehler.")
    wrapper.__name__ = fn.__name__
    return wrapper


@socketio.on("join")
@guarded
def on_join(sid, data):
    """data: {players: [{name, token}, ...]} – 1 bis MAX_LOCAL Spieler an diesem Browser."""
    if sid in LOBBY.clients:
        return
    entries = data.get("players")
    if not isinstance(entries, list) or not 1 <= len(entries) <= MAX_LOCAL:
        raise ValueError("Bitte 1 bis %d Spieler angeben." % MAX_LOCAL)
    names, tokens = [], {}
    for e in entries:
        e = e if isinstance(e, dict) else {}
        prof, tok = PROFILES.login(e.get("name"), e.get("token"))
        if prof["name"].lower() in (n.lower() for n in names):
            raise ValueError("Jeder Spieler braucht einen eigenen Namen.")
        names.append(prof["name"])
        if tok:
            tokens[prof["name"]] = tok
    LOBBY.add(sid, names)
    join_room(ROOM)
    socketio.emit("welcome", dict(sid=sid, ids=["%s#%d" % (sid, i) for i in range(len(names))], names=names,
                                  tokens=tokens, config=client_config()), to=sid)
    send_profiles(sid)
    if LOBBY.phase == "game" and LOBBY.game:
        socketio.emit("start", dict(LOBBY.start_payload(), spectator=True), to=sid)
    socketio.emit("lobby", LOBBY.view(), to=ROOM)


def slot_name(sid, data):
    slot = data.get("slot", 0)
    names = LOBBY.clients[sid]
    if not isinstance(slot, int) or isinstance(slot, bool) or not 0 <= slot < len(names):
        raise ValueError("Unbekannter Spieler.")
    return names[slot]


@socketio.on("pick")
@guarded
def on_pick(sid, data):
    if LOBBY.phase == "game":
        raise ValueError("Während des Rennens geht das nicht.")
    PROFILES.pick(slot_name(sid, data), data.get("char"))
    send_profiles(sid)
    socketio.emit("lobby", LOBBY.view(), to=ROOM)


@socketio.on("buy")
@guarded
def on_buy(sid, data):
    PROFILES.buy(slot_name(sid, data), data.get("char"))
    send_profiles(sid)
    socketio.emit("lobby", LOBBY.view(), to=ROOM)


def host_only(sid):
    if sid != LOBBY.host:
        raise ValueError("Das darf nur der Host.")
    if LOBBY.phase == "game":
        raise ValueError("Während des Rennens geht das nicht.")


@socketio.on("settings")
@guarded
def on_settings(sid, data):
    host_only(sid)
    st = LOBBY.settings
    if data.get("maps") == "mix" or data.get("maps") in C.MAPS:
        st["maps"] = data["maps"]
    w = data.get("wins")
    if isinstance(w, int) and not isinstance(w, bool) and 1 <= w <= 7:
        st["wins"] = w
    socketio.emit("lobby", LOBBY.view(), to=ROOM)


@socketio.on("add_bot")
@guarded
def on_add_bot(sid, data):
    host_only(sid)
    if LOBBY.runners_count() >= MAX_RUNNERS:
        raise ValueError("Höchstens %d Fahrer." % MAX_RUNNERS)
    level = data.get("level") if data.get("level") in C.DIFFICULTY else "normal"
    LOBBY.bot_seq += 1
    chars = list(C.CHARACTERS)
    LOBBY.bots.append(dict(id="bot-%d" % LOBBY.bot_seq, name="%s (Bot)" % C.BOT_NAMES[(LOBBY.bot_seq - 1) % len(C.BOT_NAMES)],
                           char=chars[(LOBBY.bot_seq * 3) % len(chars)], level=level))
    socketio.emit("lobby", LOBBY.view(), to=ROOM)


@socketio.on("remove_bot")
@guarded
def on_remove_bot(sid, data):
    host_only(sid)
    LOBBY.bots = [b for b in LOBBY.bots if b["id"] != data.get("id")]
    socketio.emit("lobby", LOBBY.view(), to=ROOM)


@socketio.on("start")
@guarded
def on_start(sid, data):
    host_only(sid)
    payload = LOBBY.start()
    socketio.emit("start", payload, to=ROOM)
    socketio.emit("lobby", LOBBY.view(), to=ROOM)


@socketio.on("input")
def on_input(data=None):
    """data: {h: [held0, held1, held2], p: [pressed0, ...]} – je lokaler Spieler."""
    if not isinstance(data, dict):
        return
    h, p = data.get("h"), data.get("p")
    if not isinstance(h, list) or not isinstance(p, list) or len(h) > MAX_LOCAL or len(p) > MAX_LOCAL:
        return
    sid = request.sid
    with LOBBY.lock:
        g = LOBBY.game
        if not g or LOBBY.phase != "game":
            return
        for slot in range(min(len(h), len(p))):
            hv, pv = h[slot], p[slot]
            if isinstance(hv, int) and isinstance(pv, int) and not isinstance(hv, bool) and not isinstance(pv, bool):
                g.set_input("%s#%d" % (sid, slot), hv, pv)


@socketio.on("to_lobby")
@guarded
def on_to_lobby(sid, data):
    if sid != LOBBY.host:
        raise ValueError("Das darf nur der Host.")
    if LOBBY.phase == "results":
        LOBBY.phase = "lobby"
        LOBBY.game = None
        socketio.emit("lobby", LOBBY.view(), to=ROOM)


# --------------------------------------------------------------------------- #
# Spiel-Schleife
# --------------------------------------------------------------------------- #
def reward(g, events, out):
    """Münzen für Rundensieg/Teilnahme und Matchsieg (nur Menschen)."""
    for e in events:
        if e["k"] == "round_end":
            touched = set()
            for rid in g.order:
                sid, name = LOBBY.human_name(rid)
                if not name:
                    continue
                won = rid == e["winner"]
                PROFILES.award(name, C.COINS["per_round"] + (C.COINS["round_win"] if won else 0),
                               rounds_won=1 if won else 0)
                touched.add(sid)
            for sid in touched:
                out.append(("profiles", [PROFILES.get(n) for n in LOBBY.clients.get(sid, [])], sid))
        elif e["k"] == "kill" and e.get("by"):
            sid, name = LOBBY.human_name(e["by"])
            if name:
                PROFILES.award(name, C.COINS["kill"], kills=1)
                out.append(("profiles", [PROFILES.get(n) for n in LOBBY.clients.get(sid, [])], sid))
        elif e["k"] == "match_end":
            for rid in g.order:
                sid, name = LOBBY.human_name(rid)
                if name:
                    won = rid == e["winner"]
                    PROFILES.award(name, C.COINS["match_win"] if won else 0, matches=1, match_wins=1 if won else 0)
                    out.append(("profiles", [PROFILES.get(n) for n in LOBBY.clients.get(sid, [])], sid))


def step(now):
    out = []
    with LOBBY.lock:
        g = LOBBY.game
        if LOBBY.phase == "game" and g:
            g.tick()
            snap = g.snapshot()
            events = g.events
            g.events = []
            out.append(("snap", snap, ROOM))
            reward(g, events, out)
            if g.over:
                LOBBY.results = g.results()
                LOBBY.results["board"] = PROFILES.board()
                LOBBY.phase = "results"
                LOBBY.results_until = now + RESULTS_SECONDS
                out.append(("results", LOBBY.results, ROOM))
                out.append(("lobby", LOBBY.view(), ROOM))
        elif LOBBY.phase == "results" and now >= LOBBY.results_until:
            LOBBY.phase = "lobby"
            LOBBY.game = None
            out.append(("lobby", LOBBY.view(), ROOM))
    return out


_loop = dict(started=False)
_loop_lock = threading.Lock()


def game_loop():
    dt = 1.0 / C.TICK_RATE
    nxt = time.perf_counter()
    while True:
        nxt += dt
        try:
            for ev, payload, to in step(time.time()):
                socketio.emit(ev, payload, to=to)
        except Exception:
            log.exception("Fehler in der Spiel-Schleife")
        delay = nxt - time.perf_counter()
        if delay < -0.25:
            nxt = time.perf_counter()
            delay = 0
        socketio.sleep(max(0.0, delay))


def ensure_loop():
    with _loop_lock:
        if not _loop["started"]:
            _loop["started"] = True
            socketio.start_background_task(game_loop)


def lan_ip():
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except OSError:
        return "deine-IP"


if __name__ == "__main__":
    print("\n  FLUCHTFIEBER läuft!")
    print("  Auf diesem PC:   http://localhost:%d" % PORT)
    print("  Im LAN:          http://%s:%d\n" % (lan_ip(), PORT))
    ensure_loop()
    socketio.run(app, host=HOST, port=PORT, allow_unsafe_werkzeug=True)
