"""Netzwerk-Test mit echtem Flask-SocketIO-Server und echten Socket.IO-Clients."""
import json
import os
import socket
import sys
import tempfile
import threading
import time

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ["FLUCHT_DB"] = os.path.join(tempfile.mkdtemp(), "profiles.json")
socketio_client = pytest.importorskip("socketio")
import app as A  # noqa: E402
import content as C  # noqa: E402
import game as Gm  # noqa: E402


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


PORT = free_port()
URL = "http://127.0.0.1:%d" % PORT


@pytest.fixture(scope="module", autouse=True)
def server():
    threading.Thread(target=lambda: A.socketio.run(A.app, host="127.0.0.1", port=PORT, allow_unsafe_werkzeug=True,
                                                   log_output=False), daemon=True).start()
    for _ in range(50):
        try:
            socket.create_connection(("127.0.0.1", PORT), timeout=0.2).close()
            break
        except OSError:
            time.sleep(0.1)
    A.ensure_loop()
    yield


class Client:
    def __init__(self, players):
        self.players = players
        self.sio = socketio_client.Client(reconnection=False)
        self.got, self.snaps, self.errors = {}, [], []
        for ev in A.PROTOCOL["server_to_client"]:
            self.sio.on(ev, self.handler(ev))

    def handler(self, ev):
        def h(d):
            if ev == "snap":
                self.snaps.append((time.time(), d))
            if ev == "error_msg":
                self.errors.append(d["message"])
            self.got[ev] = d
        return h

    def connect(self):
        self.sio.connect(URL, transports=["websocket"])
        self.sio.emit("join", {"players": self.players})
        return self

    def wait(self, ev, cond=lambda d: True, timeout=6.0):
        end = time.time() + timeout
        while time.time() < end:
            d = self.got.get(ev)
            if d is not None and cond(d):
                return d
            time.sleep(0.02)
        raise AssertionError("kein %s (Fehler: %s)" % (ev, self.errors))


def reset():
    with A.LOBBY.lock:
        A.LOBBY.__init__()


def test_handlers_registered():
    for ev in A.PROTOCOL["client_to_server"]:
        assert ev in A.socketio.server.handlers["/"], ev


def test_two_local_players_shop_race_rewards_disconnect():
    reset()
    a = Client([{"name": "Anna"}, {"name": "Ben"}]).connect()
    w = a.wait("welcome")
    assert len(w["ids"]) == 2 and set(w["tokens"]) == {"Anna", "Ben"}
    profs = a.wait("profiles")
    assert profs[0]["coins"] == C.COINS["start"] and "token" not in profs[0]
    # Name geschützt
    x = Client([{"name": "anna", "token": "falsch"}]).connect()
    time.sleep(0.4)
    assert x.errors and "gehört" in x.errors[0]
    x.sio.disconnect()
    # Shop: zu teuer, dann mit Münzen
    a.sio.emit("buy", {"slot": 1, "char": "pirat"})
    time.sleep(0.3)
    assert any("fehlen" in e for e in a.errors)
    A.PROFILES.award("Ben", 2000)
    a.sio.emit("buy", {"slot": 1, "char": "pirat"})
    p = a.wait("profiles", lambda d: d[1]["char"] == "pirat")
    assert "pirat" in p[1]["unlocked"] and p[1]["coins"] == C.COINS["start"] + 2000 - 1500
    a.sio.emit("pick", {"slot": 0, "char": "cowboy"})       # nicht freigeschaltet
    time.sleep(0.3)
    assert any("noch nicht" in e for e in a.errors)
    a.sio.emit("settings", {"maps": "daecher", "wins": 1})
    a.sio.emit("add_bot", {"level": "hard"})
    a.wait("lobby", lambda d: len(d["bots"]) == 1 and d["settings"]["wins"] == 1)
    a.sio.emit("start")
    st = a.wait("start")
    assert len(st["roster"]) == 3 and any(r["char"] == "pirat" for r in st["roster"])
    time.sleep(1.2)
    times = [t for t, _ in a.snaps]
    assert len(times) > 50 and (len(times) - 1) / (times[-1] - times[0]) > 45
    a.wait("snap", lambda s: s["ph"] == "race", timeout=5)
    # Spieler 2 (Slot 1) hüpft nach rechts
    rid = w["ids"][1]
    x0 = next(q for q in a.snaps[-1][1]["p"] if q[0] == rid)[1]
    a.sio.emit("input", {"h": [0, Gm.RIGHT], "p": [0, Gm.RIGHT]})
    time.sleep(0.4)
    a.sio.emit("input", {"h": [0, 0], "p": [0, 0]})
    time.sleep(0.8)
    x1 = next(q for q in a.snaps[-1][1]["p"] if q[0] == rid)[1]
    assert x1 - x0 > 40
    for junk in (None, 1, {"h": 5}, {"h": [1, 2, 3], "p": [0]}, {"h": ["a"], "p": [1]}, {"h": [True], "p": [1]}):
        a.sio.emit("input", junk)
    # Anna gewinnt: direkt ins Ziel setzen
    with A.LOBBY.lock:
        g = A.LOBBY.game
        r = g.runners[w["ids"][0]]
        gl = g.map["goal"]
        r.x, r.y = gl["x"] + gl["w"] / 2, gl["y"] + gl["h"] / 2
    res = a.wait("results", timeout=10)
    assert res["winner"] == w["ids"][0]
    prof = json.load(open(os.environ["FLUCHT_DB"]))["players"]
    assert prof["anna"]["stats"]["match_wins"] == 1
    assert prof["anna"]["coins"] == C.COINS["start"] + C.COINS["per_round"] + C.COINS["round_win"] + C.COINS["match_win"]
    assert prof["ben"]["coins"] == C.COINS["start"] + 2000 - 1500 + C.COINS["per_round"]
    a.sio.emit("to_lobby")
    a.wait("lobby", lambda d: d["phase"] == "lobby")
    a.sio.disconnect()
    time.sleep(0.3)
    assert not A.LOBBY.clients


def test_three_local_players_and_limit():
    reset()
    a = Client([{"name": "Ari"}, {"name": "Bo"}, {"name": "Cy"}]).connect()
    w = a.wait("welcome")
    assert len(w["ids"]) == 3 and w["ids"][2].endswith("#2")
    x = Client([{"name": "D1"}, {"name": "D2"}, {"name": "D3"}, {"name": "D4"}]).connect()
    time.sleep(0.4)
    assert x.errors and "1 bis 3" in x.errors[0]
    x.sio.disconnect()
    a.sio.emit("start")
    a.wait("start")
    a.sio.emit("input", {"h": [0, 0, 2], "p": [0, 0, 2]})
    time.sleep(0.3)
    with A.LOBBY.lock:
        assert A.LOBBY.game.runners[w["ids"][2]].held == 2
    a.sio.disconnect()
    time.sleep(0.3)


def test_disconnect_mid_race_and_spectator_join():
    reset()
    a = Client([{"name": "Host"}]).connect()
    a.wait("welcome")
    a.sio.emit("add_bot", {})
    a.sio.emit("add_bot", {})
    a.wait("lobby", lambda d: len(d["bots"]) == 2)
    a.sio.emit("start")
    a.wait("start")
    late = Client([{"name": "Spaet"}]).connect()
    st = late.wait("start")
    assert st.get("spectator")
    late.wait("snap")
    a.sio.disconnect()
    time.sleep(0.5)
    lob = late.wait("lobby", lambda d: d["host"] == late.got["welcome"]["sid"])
    n = len(late.snaps)
    time.sleep(0.3)
    assert len(late.snaps) > n + 10
    late.sio.disconnect()


def test_profiles_corrupt_and_concurrent(tmp_path):
    p = tmp_path / "p.json"
    p.write_text("{kaputt")
    pr = A.Profiles(str(p))
    assert pr.data == {"players": {}}
    pr.login("Zoe", None)
    ts = [threading.Thread(target=lambda: [pr.award("Zoe", 1, rounds_won=1) for _ in range(25)]) for _ in range(6)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    d = json.loads(p.read_text())["players"]["zoe"]
    assert d["coins"] == C.COINS["start"] + 150 and d["stats"]["rounds_won"] == 150
    assert any(x.name.startswith("p.json.defekt") for x in tmp_path.iterdir())
