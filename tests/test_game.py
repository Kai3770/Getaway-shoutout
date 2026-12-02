import json
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest  # noqa: E402

import content as C  # noqa: E402
import game as Gm  # noqa: E402
from game import ACTION, LEFT, RIGHT  # noqa: E402


def make(n=2, map_id="daecher", wins=3, chars=("gauner", "polizist")):
    rs = [Gm.Runner("p%d" % i, "P%d" % i, chars[i % len(chars)]) for i in range(n)]
    g = Gm.Game(rs, map_order=[map_id] if isinstance(map_id, str) else map_id, wins_needed=wins, seed=1)
    return g, rs


def go(g):
    while g.phase == "countdown":
        g.tick()


def settle(g, n):
    for _ in range(n):
        g.tick()


def stand(g, r, x, ground_y=None):
    """Figur auf den Boden der Map an Position x stellen."""
    r.x, r.y, r.vx, r.vy, r.ang, r.av = float(x), float(ground_y if ground_y is not None else 300), 0.0, 0.0, 0.0, 0.0
    r.stun = r.invuln = 0
    for _ in range(120):
        g.physics(r)
        if r.contact == 0 and abs(r.vy) < 1:
            break


def hold_and_release(g, r, bit, ticks):
    g.set_input(r.id, bit, bit)
    for _ in range(ticks):
        g.tick()
    g.set_input(r.id, 0, 0)
    g.tick()


def test_content_consistent():
    for mid, m in C.MAPS.items():
        assert m["start"] and m["checkpoints"] and m["crates"] and m["goal"]["w"] > 0, mid
        for poly in m["solid"]:
            assert len(poly) >= 3
    for cid, ch in C.CHARACTERS.items():
        assert ch["start"] in C.ITEMS, cid
    assert all(c in C.CHARACTERS for c in C.START_CHARACTERS)
    for k in C.CRATE_ITEMS:
        assert k in C.ITEMS


def test_countdown_then_race():
    g, (a, b) = make()
    assert g.phase == "countdown"
    g.set_input(a.id, RIGHT, RIGHT)
    settle(g, 20)
    x0 = a.x
    settle(g, 20)
    assert abs(a.x - x0) < 5
    go(g)
    assert g.phase == "race" and any(e["k"] == "go" for e in g.events)


def test_runners_stand_on_ground_and_wobble_upright():
    g, (a, b) = make()
    go(g)
    stand(g, a, 300)
    assert a.contact == 0
    a.ang = 0.9
    a.av = 0.0
    for _ in range(240):
        g.physics(a)
    assert abs(a.ang) < 0.3                          # richtet sich wieder auf


def test_longer_charge_jumps_farther():
    def dist(ticks):
        g, (a, b) = make()
        go(g)
        stand(g, a, 200)
        x0 = a.x
        hold_and_release(g, a, RIGHT, ticks)
        for _ in range(200):
            g.tick()
            if a.contact == 0 and a.vy == 0:
                break
        return a.x - x0
    short, long_ = dist(3), dist(34)
    assert long_ > short * 1.6 > 0


def test_tap_jump_and_no_double_jump_in_air():
    g, (a, b) = make()
    go(g)
    stand(g, a, 200)
    g.set_input(a.id, 0, LEFT)
    g.tick()
    assert a.vy < -5 and a.facing == -1
    settle(g, 5)
    vy = a.vy
    g.set_input(a.id, 0, LEFT)
    g.tick()
    assert a.vy > vy                                 # kein zweiter Sprung in der Luft


def test_jump_buffer_before_landing():
    g, (a, b) = make()
    go(g)
    stand(g, a, 200)
    a.y -= 40
    a.vy = 3.0
    a.contact = 99
    g.set_input(a.id, 0, RIGHT)
    g.tick()
    assert a.buffer is not None
    settle(g, 8)
    assert a.vy < 0 or a.buffer is None


def test_stun_blocks_jump():
    g, (a, b) = make()
    go(g)
    stand(g, a, 200)
    a.stun = 30
    g.set_input(a.id, 0, RIGHT)
    g.tick()
    assert a.vy >= 0


def test_soft_platform_one_way():
    g, (a, b) = make()
    go(g)
    x1, x2, y = g.map["soft"][0]
    a.x, a.y, a.vy, a.vx = (x1 + x2) / 2, y + 60, -12.0, 0.0
    g.physics(a)
    g.physics(a)
    assert a.y < y + 40                              # von unten durch
    a.x, a.y, a.vy, a.vx = (x1 + x2) / 2, y - 60, 0.0, 0.0
    for _ in range(40):
        g.physics(a)
    assert abs(a.y - (y - C.BODY_R)) < 2 and a.contact == 0


def test_slope_standing_canyon():
    g, (a, b) = make(map_id="canyon")
    go(g)
    stand(g, a, 600 * C.MAP_STRETCH)
    assert a.contact == 0 and a.y < 700


def test_mover_carries_runner():
    g, (a, b) = make(map_id="canyon")
    go(g)
    m = g.movers[0]
    xs = [x for x, _ in m["poly"]]
    top = min(y for _, y in m["poly"])
    a.x, a.y, a.vx, a.vy = (min(xs) + max(xs)) / 2 + m["off"][0], top - C.BODY_R - 5, 0.0, 0.0
    b.x = 0
    positions = []
    for _ in range(120):
        g.tick()
        positions.append(a.x)
    assert max(positions) - min(positions) > 60 and a.alive


def test_fall_respawns_at_checkpoint_without_item():
    g, (a, b) = make()
    go(g)
    a.checkpoint = 2
    a.give("sniper")
    a.y = g.map["death_y"] + 10
    g.tick()
    assert a.dead and a.item is None
    settle(g, C.PHYS["respawn_ticks"] + 1)
    cx, cy = g.map["checkpoints"][2]
    assert a.alive and abs(a.x - cx) < 30 and a.invuln > 0


def test_checkpoint_progress():
    g, (a, b) = make()
    go(g)
    stand(g, a, g.map["checkpoints"][1][0] + 30, 400)
    g.track_progress(a)
    assert a.checkpoint == 1


def test_start_item_from_character():
    g, (a, b) = make(chars=("cowboy", "astro"))
    assert a.item == "shotgun" and a.ammo == C.ITEMS["shotgun"]["shots"] and b.item == "boots"


def test_pistol_hits_with_knockback_and_wall_stops():
    g, (a, b) = make()
    go(g)
    stand(g, a, 200)
    stand(g, b, 420)
    a.facing, a.ang = 1, 0.0
    a.give("pistol")
    g.set_input(a.id, 0, ACTION)
    vx0 = b.vx
    settle(g, 15)
    assert b.vx > vx0 + 3 and b.last_hit_by == a.id and a.ammo == 5
    p = Gm.Projectile(99, "bullet", 1000 * C.MAP_STRETCH, 560, 0, 30, a.id, 30, knock=5)
    g.projectiles.append(p)
    settle(g, 3)
    assert p not in g.projectiles


def test_aim_follows_body_tilt():
    g, (a, b) = make()
    a.facing, a.ang = 1, -math.pi / 2
    ax, ay = g.aim(a)
    assert abs(ax) < 1e-6 and ay == pytest.approx(-1)          # nach oben gekippt -> schießt nach oben
    a.facing = -1
    a.ang = 0
    assert g.aim(a)[0] == -1


def test_shotgun_pellets_and_recoil():
    g, (a, b) = make()
    go(g)
    stand(g, a, 200)
    b.x = 2000
    a.facing, a.ang = 1, 0.0
    a.give("shotgun")
    g.set_input(a.id, 0, ACTION)
    g.tick()
    assert len(g.projectiles) == 5 and a.vx < -5


def test_rocket_explosion_pushes_everyone_including_owner():
    g, (a, b) = make()
    go(g)
    stand(g, a, 300)
    stand(g, b, 420)
    p = Gm.Projectile(1, "rocket", 360, a.y, 0, 0, a.id, 10, boom=C.ITEMS["rocket"]["boom"])
    g.explode(p)
    assert a.vx < -5 and b.vx > 5 and a.vy < 0 and b.vy < 0


def test_bomb_bounces_and_explodes_after_fuse():
    g, (a, b) = make()
    go(g)
    stand(g, a, 200)
    b.x = 3000
    a.facing, a.ang = 1, 0.0
    a.give("bomb")
    g.set_input(a.id, 0, ACTION)
    g.tick()
    assert g.projectiles and g.projectiles[0].kind == "bomb" and a.item is None
    settle(g, C.ITEMS["bomb"]["fuse"] + 2)
    assert not g.projectiles


def test_shield_reduces_knockback():
    g, (a, b) = make()
    go(g)
    stand(g, a, 300)
    g.push(a, 20, -5)
    plain = a.vx
    stand(g, a, 300)
    a.shield = 100
    g.push(a, 20, -5)
    assert a.vx < plain * 0.3


def test_boots_jump_higher():
    def peak(boots):
        g, (a, b) = make()
        go(g)
        stand(g, a, 200)
        a.boots = 300 if boots else 0
        y0 = a.y
        hold_and_release(g, a, RIGHT, 30)
        top = y0
        for _ in range(60):
            g.tick()
            top = min(top, a.y)
        return y0 - top
    assert peak(True) > peak(False) * 1.3


def test_crate_pickup_and_respawn():
    g, (a, b) = make()
    go(g)
    a.give(None)
    c = g.crates[0]
    a.x, a.y = c["x"], c["y"]
    g.step_crates()
    assert a.item and c["wait"] == C.CRATE_RESPAWN
    a.give(None)
    g.step_crates()
    assert a.item is None
    a.x = -5000                                       # weggehen, sonst nimmt sie die neue Kiste sofort
    for _ in range(C.CRATE_RESPAWN):
        g.step_crates()
    assert c["wait"] == 0 and c["item"] in C.CRATE_ITEMS


def test_power_up_activates():
    g, (a, b) = make()
    go(g)
    a.give("shield")
    g.set_input(a.id, 0, ACTION)
    g.tick()
    assert a.shield > 0 and a.item is None


def test_goal_wins_round_then_next_map_and_match_end():
    g, (a, b) = make(map_id=["daecher", "canyon"], wins=2)
    go(g)
    gl = g.map["goal"]
    a.x, a.y = gl["x"] + gl["w"] / 2, gl["y"] + gl["h"] / 2
    g.tick()
    assert g.phase == "finish" and g.round_winner == a.id and a.wins == 1
    settle(g, Gm.FINISH_TICKS + 1)
    assert g.round == 2 and g.map_id == "canyon" and g.phase == "countdown" and a.wins == 1
    go(g)
    gl = g.map["goal"]
    a.x, a.y = gl["x"] + gl["w"] / 2, gl["y"] + gl["h"] / 2
    g.tick()
    assert g.match_winner == a.id
    settle(g, Gm.FINISH_TICKS + 1)
    assert g.over and g.results()["rows"][0]["won"]


def test_timeout_closest_wins():
    g, (a, b) = make()
    go(g)
    g.phase_t = 1
    gl = g.map["goal"]
    a.x = gl["x"] - 200
    b.x = 100
    g.tick()
    assert g.round_winner == a.id


def test_remove_runner_keeps_game_running():
    g, (a, b) = make()
    go(g)
    g.remove(b.id)
    settle(g, 10)
    assert b.id not in [p[0] for p in g.snapshot()["p"]] and not g.over


def test_snapshot_json():
    g, rs = make(3)
    settle(g, 5)
    s = g.snapshot()
    json.dumps(s)
    json.dumps(g.roster())
    assert len(s["p"]) == 3 and len(s["c"]) == len(g.map["crates"])


def test_deterministic():
    def run():
        rs = [Gm.Runner("b%d" % i, "B", "gauner", bot="normal") for i in range(3)]
        g = Gm.Game(rs, map_order=["canyon"], wins_needed=1, seed=9)
        for _ in range(1500):
            g.tick()
            g.events = []
        return [(round(r.x, 3), round(r.y, 3)) for r in rs]
    assert run() == run()


@pytest.mark.parametrize("map_id", list(C.MAPS))
def test_bots_finish_every_map(map_id):
    rs = [Gm.Runner("b%d" % i, "B", "gauner", bot="normal") for i in range(4)]
    g = Gm.Game(rs, map_order=[map_id], wins_needed=1, seed=4)
    reason = None
    while not g.over:
        g.tick()
        for e in g.events:
            if e["k"] == "round_end":
                reason = e["reason"]
        g.events = []
    assert reason == "goal"


def test_laser_pierces_through_several_runners():
    g, rs = make(n=3)
    a, b, c = rs
    go(g)
    stand(g, a, 200)
    stand(g, b, 400)
    stand(g, c, 560)
    a.facing, a.ang = 1, 0.0
    a.give("laser")
    g.set_input(a.id, 0, ACTION)
    settle(g, 8)
    assert b.last_hit_by == a.id and c.last_hit_by == a.id and a.ammo == 2


def test_grenade_launcher_three_bouncing_grenades():
    g, (a, b) = make()
    go(g)
    stand(g, a, 200)
    b.x = 3000
    a.facing, a.ang = 1, 0.0
    a.give("grenade")
    g.set_input(a.id, 0, ACTION)
    g.tick()
    assert g.projectiles[0].kind == "grenade" and a.ammo == 2
    settle(g, C.ITEMS["grenade"]["fuse"] + 2)
    assert not [p for p in g.projectiles if p.kind == "grenade"]


def test_antigrav_and_jetpack():
    g, (a, b) = make()
    go(g)
    stand(g, a, 200)
    stand(g, b, 420)
    for r, item in ((a, "antigrav"), (b, "jetpack")):
        r.give(item)
        g.set_input(r.id, 0, ACTION)
    g.tick()
    assert a.antigrav and b.jetpack and not a.item and not b.item
    y0 = b.y
    settle(g, 40)
    assert b.y < y0 - 60                                    # Jetpack hebt ab
    assert g.snapshot()["p"][0][8] & 64


def test_all_maps_have_eight_starts_and_valid_goal():
    for mid, m in C.MAPS.items():
        assert len(m["start"]) >= 8, mid
        assert m["bounds"][0] < m["goal"]["x"] < m["bounds"][1], mid


# --- Steuerung wie im Original & tödliche Waffen ---------------------------------------
def test_holding_rotates_body_and_jump_follows_tilt():
    g, (a, b) = make()
    go(g)
    stand(g, a, 200)
    g.set_input(a.id, RIGHT, RIGHT)
    settle(g, 14)
    assert a.ang > 0.2 and a.contact <= 1            # hält: Figur kippt nach rechts, steht noch
    g.set_input(a.id, 0, 0)
    g.tick()
    assert a.vy < -5 and a.vx > 4                    # loslassen: Sprung schräg nach rechts oben
    stand(g, a, 200)
    g.set_input(a.id, LEFT, LEFT)
    settle(g, 14)
    assert a.ang < -0.2


def test_bullet_kills_then_respawn_at_checkpoint():
    g, (a, b) = make()
    go(g)
    stand(g, a, 200)
    stand(g, b, 420)
    a.facing, a.ang = 1, 0.0
    a.give("pistol")
    b.give("shotgun")
    g.set_input(a.id, 0, ACTION)
    kills = []
    for _ in range(20):
        g.tick()
        kills += [e for e in g.events if e["k"] == "kill"]
        g.events = []
    assert kills and kills[0]["id"] == b.id and kills[0]["by"] == a.id
    assert not b.alive and b.ko and b.item is None and a.kills == 1
    snap = g.snapshot()
    flags = [p for p in snap["p"] if p[0] == b.id][0][8]
    assert flags & 32 and flags & 256                # tot, aber als Ragdoll sichtbar
    settle(g, C.PHYS["ko_ticks"] + 2)
    cx = g.map["checkpoints"][b.checkpoint][0]
    assert b.alive and abs(b.x - cx) < 40 and b.invuln


def test_shield_blocks_kill():
    g, (a, b) = make()
    go(g)
    stand(g, a, 200)
    stand(g, b, 420)
    a.facing, a.ang = 1, 0.0
    a.give("sniper")
    b.shield = 300
    g.set_input(a.id, 0, ACTION)
    settle(g, 15)
    assert b.alive and b.last_hit_by == a.id


def test_explosion_core_kills_even_owner():
    g, (a, b) = make()
    go(g)
    stand(g, a, 200)
    p = Gm.Projectile(1, "rocket", a.x + 20, a.y, 0, 0, a.id, 10, boom=dict(r=120, knock=17.0))
    g.explode(p)
    assert not a.alive and a.ko


def test_press_right_always_goes_right_even_when_tilted_left():
    g, (a, b) = make()
    go(g)
    stand(g, a, 200)
    a.ang, a.vx = -0.8, -4.0                         # liegt noch schief nach links und rutscht nach links
    g.set_input(a.id, RIGHT, RIGHT)
    g.tick()
    assert a.ang > -0.6                              # neigt sich sofort Richtung rechts
    settle(g, 6)
    assert a.ang > 0
    g.set_input(a.id, 0, 0)
    g.tick()
    assert a.vx > 3 and a.facing == 1


def test_landing_does_not_flip_direction():
    g, (a, b) = make()
    go(g)
    stand(g, a, 200)
    hold_and_release(g, a, RIGHT, 14)
    for _ in range(200):
        g.tick()
        if a.contact == 0:
            break
    settle(g, 30)
    assert a.ang >= -0.05 and a.facing == 1
