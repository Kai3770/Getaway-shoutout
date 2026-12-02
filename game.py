# -*- coding: utf-8 -*-
"""Serverseitige Simulation von Fluchtfieber (60 Ticks/s, ohne Netzwerk-Code).

Figuren sind Kreise mit Drehwinkel (Ragdoll-Gefühl): sie können nur nach links/rechts springen,
die Sprungkraft lädt sich durch Halten auf. Schüsse gehen in die Richtung, in die der Körper gerade
gekippt ist – so entsteht das typische Chaos. Wer zuerst das Fluchtfahrzeug erreicht, gewinnt die Runde.
"""
import math
import random

from content import (BODY_R, CHARACTERS, CRATE_ITEMS, CRATE_RESPAWN, DIFFICULTY, ITEMS, MAPS, PHYS, TICK_RATE)

LEFT, RIGHT, ACTION = 1, 2, 4
THROWN = ("bomb", "grenade")       # Projektile mit Zündschnur, die abprallen
COUNTDOWN = 3 * TICK_RATE
FINISH_TICKS = 4 * TICK_RATE
ROUND_TIME = 150 * TICK_RATE


def clamp(v, a, b):
    return a if v < a else b if v > b else v


def lerp(a, b, t):
    return a + (b - a) * t


def closest_on_segment(px, py, ax, ay, bx, by):
    dx, dy = bx - ax, by - ay
    L = dx * dx + dy * dy
    t = 0.0 if L == 0 else clamp(((px - ax) * dx + (py - ay) * dy) / L, 0.0, 1.0)
    return ax + dx * t, ay + dy * t


def seg_intersect(p1, p2, q1, q2):
    """Schnittpunkt-Parameter t auf p1->p2 oder None."""
    rx, ry = p2[0] - p1[0], p2[1] - p1[1]
    sx, sy = q2[0] - q1[0], q2[1] - q1[1]
    den = rx * sy - ry * sx
    if abs(den) < 1e-9:
        return None
    qpx, qpy = q1[0] - p1[0], q1[1] - p1[1]
    t = (qpx * sy - qpy * sx) / den
    u = (qpx * ry - qpy * rx) / den
    if 0 <= t <= 1 and 0 <= u <= 1:
        return t
    return None


def seg_circle_t(p1, p2, c, r):
    """Erster Parameter t, an dem die Strecke p1->p2 den Kreis (c, r) berührt, sonst None."""
    dx, dy = p2[0] - p1[0], p2[1] - p1[1]
    fx, fy = p1[0] - c[0], p1[1] - c[1]
    a = dx * dx + dy * dy
    if a < 1e-9:
        return 0.0 if fx * fx + fy * fy <= r * r else None
    b = 2 * (fx * dx + fy * dy)
    cc = fx * fx + fy * fy - r * r
    disc = b * b - 4 * a * cc
    if disc < 0:
        return None
    s = math.sqrt(disc)
    for t in ((-b - s) / (2 * a), (-b + s) / (2 * a)):
        if 0 <= t <= 1:
            return t
    return 0.0 if cc <= 0 else None


class Runner:
    def __init__(self, rid, name, char, bot=None):
        self.id = rid
        self.name = name
        self.char = char if char in CHARACTERS else "gauner"
        self.bot = bot
        self.brain = None
        self.connected = True
        self.wins = 0
        self.kills = 0
        self.reset((0.0, 0.0))

    def reset(self, pos):
        self.x, self.y = float(pos[0]), float(pos[1])
        self.vx = self.vy = 0.0
        self.ang = 0.0
        self.av = 0.0
        self.facing = 1
        self.contact = 99                  # Ticks seit letztem Bodenkontakt
        self.mover = None                  # Plattform, auf der die Figur steht
        self.charge = 0
        self.charge_dir = 0
        self.buffer = None                 # (richtung, ladung, ticks) – Sprung kurz vor der Landung
        self.stun = 0
        self.item = None
        self.ammo = 0
        self.cd = 0
        self.shield = 0
        self.boots = 0
        self.antigrav = 0
        self.jetpack = 0
        self.dead = 0
        self.hz_cd = 0
        self.ko = 0                         # erschossen: Ragdoll fliegt noch, dann Respawn
        self.invuln = 0
        self.checkpoint = 0
        self.held = 0
        self.prev_held = 0
        self.pending = 0
        self.best_dist = None
        self.last_hit_by = None

    @property
    def alive(self):
        return self.dead == 0

    def give(self, item):
        self.item = item
        self.ammo = ITEMS[item].get("shots", 1) if item else 0
        self.cd = 0


class Projectile:
    def __init__(self, pid, kind, x, y, vx, vy, owner, life, knock=0.0, boom=None, fuse=0):
        self.id, self.kind = pid, kind
        self.x, self.y, self.vx, self.vy = x, y, vx, vy
        self.owner, self.life, self.knock, self.boom, self.fuse = owner, life, knock, boom, fuse
        self.pierce = False
        self.hit = set()


class Game:
    """Ein komplettes Match über mehrere Runden. Die Map wechselt jede Runde."""

    def __init__(self, runners, map_order=None, wins_needed=3, seed=None):
        self.rng = random.Random(seed)
        self.runners = {r.id: r for r in runners}
        self.order = [r.id for r in runners]
        self.map_order = list(map_order or MAPS)
        self.wins_needed = wins_needed
        self.round = 0
        self.events = []
        self.over = False
        self.match_winner = None
        self.seq = 0
        for r in runners:
            if r.bot:
                r.brain = Brain(r.bot, self.rng.random())
        self.start_round()

    # -- Runden ----------------------------------------------------------------------
    def start_round(self):
        self.round += 1
        self.map_id = self.map_order[(self.round - 1) % len(self.map_order)]
        self.map = MAPS[self.map_id]
        self.t = 0
        self.phase = "countdown"
        self.phase_t = COUNTDOWN
        self.round_winner = None
        self.projectiles = []
        self.crates = [dict(x=x, y=y, item=self.rng.choice(CRATE_ITEMS), wait=0) for x, y in self.map["crates"]]
        self.static_segs = []
        self.poly_segs(self.map["solid"], self.static_segs)
        self.movers = [dict(m, off=(0.0, 0.0), vel=(0.0, 0.0)) for m in self.map["movers"]]
        self.update_movers()
        self.hazards = [dict(h, pos=(h["px"], h["py"] + h["len"]), vel=(0.0, 0.0)) for h in self.map.get("hazards", [])]
        self.update_hazards()
        starts = list(self.map["start"])
        self.rng.shuffle(starts)
        for i, rid in enumerate(self.order):
            r = self.runners[rid]
            r.reset(starts[i % len(starts)])
            if r.brain:
                r.brain.reset()
            r.give(CHARACTERS[r.char]["start"])
        self.emit("round", n=self.round, map=self.map_id)

    @staticmethod
    def poly_segs(polys, out, tag=None):
        for poly in polys:
            for i in range(len(poly)):
                a, b = poly[i], poly[(i + 1) % len(poly)]
                out.append((a[0], a[1], b[0], b[1], tag))

    def update_movers(self):
        self.mover_segs = []
        for i, m in enumerate(self.movers):
            sn = math.sin(2 * math.pi * self.t / m["period"] + m.get("phase", 0.0))
            m["rawv"] = sn - m.get("raw", sn)
            m["raw"] = sn
            dw = m.get("dwell", 0.0)                        # >0: hält an beiden Enden kurz an (Bus, Fahrstuhl)
            if dw:
                sn = max(-1.0, min(1.0, sn * (1 + dw)))
            m["s"] = sn
            ox, oy = m["ax"] * sn, m["ay"] * sn
            m["vel"] = (ox - m["off"][0], oy - m["off"][1])
            m["off"] = (ox, oy)
            poly = [(x + ox, y + oy) for x, y in m["poly"]]
            if m.get("oneway"):                             # Plattform (Bus, Fahrstuhl): nur von oben begehbar
                xs = [p[0] for p in poly]
                m["top"] = (min(xs), max(xs), min(p[1] for p in poly))
            else:
                self.poly_segs([poly], self.mover_segs, i)

    def update_hazards(self):
        """Abrissbirnen: Pendel, die Figuren wegschubsen (nicht tödlich)."""
        for h in self.hazards:
            th = h["amp"] * math.sin(2 * math.pi * self.t / h["period"] + h.get("phase", 0.0))
            x, y = h["px"] + h["len"] * math.sin(th), h["py"] + h["len"] * math.cos(th)
            h["vel"] = (x - h["pos"][0], y - h["pos"][1])
            h["pos"] = (x, y)

    def step_hazards(self):
        for h in self.hazards:
            hx, hy = h["pos"]
            for r in self.runners.values():
                if not r.alive or r.invuln or r.hz_cd:
                    continue
                dx, dy = r.x - hx, r.y - hy
                d = math.hypot(dx, dy)
                if d < h["r"] + BODY_R:
                    nx, ny = (dx / d, dy / d) if d > 1e-6 else (0.0, -1.0)
                    k = h["knock"]
                    self.push(r, nx * k + h["vel"][0] * 0.8, ny * k - 4 + h["vel"][1] * 0.5, stun=30)
                    r.hz_cd = 30

    def emit(self, _kind, **data):
        data["k"] = _kind
        self.events.append(data)

    def set_input(self, rid, held, pressed):
        r = self.runners.get(rid)
        if r and not r.bot:
            r.held = int(held) & 7
            r.pending |= int(pressed) & 7

    def remove(self, rid):
        r = self.runners.pop(rid, None)
        if r:
            self.order.remove(rid)
            self.emit("left", id=rid)
            if not self.runners:
                self.over = True

    # -- Hauptschleife -------------------------------------------------------------------
    def tick(self):
        if self.over:
            return
        self.t += 1
        self.update_movers()
        self.update_hazards()
        if self.phase == "countdown":
            self.phase_t -= 1
            for r in self.runners.values():
                r.pending = 0
                self.physics(r)
            if self.phase_t <= 0:
                self.phase = "race"
                self.phase_t = ROUND_TIME
                self.emit("go")
            return
        if self.phase == "finish":
            for r in self.runners.values():
                r.pending = 0
                r.held = 0 if not r.bot else r.held
                if r.alive:
                    self.physics(r)
            self.phase_t -= 1
            if self.phase_t <= 0:
                if self.match_winner:
                    self.over = True
                    self.emit("match_end", winner=self.match_winner)
                else:
                    self.start_round()
            return
        # Rennen
        self.phase_t -= 1
        for rid in list(self.order):
            r = self.runners[rid]
            if r.brain and r.alive:
                r.brain.update(self, r)
            self.step_runner(r)
        self.step_projectiles()
        self.step_crates()
        self.step_hazards()
        if self.phase == "race":
            self.check_goal()
        if self.phase == "race" and self.phase_t <= 0:
            best = min(self.runners.values(), key=self.goal_dist, default=None)
            self.finish_round(best, "time")

    # -- Figuren -------------------------------------------------------------------------
    def step_runner(self, r):
        if r.dead:
            r.dead -= 1
            if r.ko:                                     # Ragdoll-Flug nach einem Treffer
                r.ko -= 1
                self.physics(r)
            if r.dead == 0:
                self.respawn(r)
            return
        pressed, r.pending = r.pending, 0
        held = r.held
        if r.stun:
            r.stun -= 1
        if r.hz_cd:
            r.hz_cd -= 1
        if r.invuln:
            r.invuln -= 1
        if r.cd:
            r.cd -= 1
        if r.shield:
            r.shield -= 1
        if r.boots:
            r.boots -= 1
        if r.antigrav:
            r.antigrav -= 1
        if r.jetpack:
            r.jetpack -= 1
        # Wie im Original: Taste halten = Figur dreht sich in diese Richtung, loslassen = Sprung
        dirs = {LEFT: -1, RIGHT: 1}
        if r.charge_dir:
            bit = LEFT if r.charge_dir < 0 else RIGHT
            if held & bit:
                r.charge = min(PHYS["charge_max"], r.charge + 1)
                if not r.stun:                           # neigt sich IMMER in die gedrückte Richtung
                    tgt = r.charge_dir * min(PHYS["lean_max"], 0.12 + r.charge * PHYS["lean_rate"])
                    r.ang += (tgt - r.ang) * PHYS["lean_snap"]
                    r.av = 0.0
            else:
                self.try_jump(r, r.charge_dir, r.charge)
                r.charge_dir, r.charge = 0, 0
        else:
            for bit, d in dirs.items():
                if held & bit:
                    r.charge_dir, r.charge = d, 1
                    r.facing = d
                    if not r.stun:                       # sofort in die neue Richtung neigen
                        r.ang += (d * 0.12 - r.ang) * PHYS["lean_snap"]
                        r.av = 0.0
                    break
                if pressed & bit:                        # sehr kurz getippt
                    r.facing = d
                    self.try_jump(r, d, 0)
                    break
        if r.buffer:
            d, c, n = r.buffer
            if self.can_jump(r):
                r.buffer = None
                self.jump(r, d, c)
            elif n <= 1:
                r.buffer = None
            else:
                r.buffer = (d, c, n - 1)
        if pressed & ACTION:
            self.use_item(r)
        r.prev_held = held
        self.physics(r)
        self.track_progress(r)

    def can_jump(self, r):
        return r.contact <= PHYS["coyote"] and not r.stun

    def try_jump(self, r, d, charge):
        if self.can_jump(r):
            self.jump(r, d, charge)
        else:
            r.buffer = (d, charge, PHYS["jump_buffer"])

    def jump(self, r, d, charge):
        """Sprung entlang der Körperachse: aufrecht = hoch, schräg = weit, fast liegend = flach und schnell."""
        mult = ITEMS["boots"]["jump_mult"] if r.boots else 1.0
        # Der Sprung geht immer in die gedrückte Richtung – Neigung bestimmt nur, wie flach/weit
        lean = clamp(r.ang * d, 0.0, PHYS["lean_max"])
        up_x, up_y = d * math.sin(lean), -math.cos(lean)
        p = PHYS["jump_power"] * mult
        keep = r.vx * 0.35 if r.vx * d > 0 else 0.0      # alter Schwung gegen die Richtung zählt nicht
        r.vx = keep + up_x * p + d * PHYS["jump_side"]
        r.vy = min(r.vy, 0) * 0.3 + up_y * p
        r.ang, r.av = d * lean, d * PHYS["jump_spin"]
        r.facing = d
        r.contact = 99
        r.mover = None
        c = clamp(charge / PHYS["charge_max"], 0.0, 1.0)
        self.emit("jump", id=r.id, c=round(c, 2))

    def physics(self, r):
        g = PHYS["gravity"] * (ITEMS["antigrav"]["gravity_mult"] if r.antigrav else 1.0)
        r.vy = min(r.vy + g, PHYS["max_fall"])
        if r.jetpack and r.alive:                       # Jetpack: schiebt nach oben und in Blickrichtung
            fx, fy = ITEMS["jetpack"]["thrust"]
            r.vx += r.facing * fx
            r.vy = max(r.vy - fy, -7.0)
        sp = math.hypot(r.vx, r.vy)
        if sp > PHYS["max_speed"]:
            r.vx, r.vy = r.vx / sp * PHYS["max_speed"], r.vy / sp * PHYS["max_speed"]
        if r.mover is not None and r.contact == 0:      # auf bewegter Plattform mitfahren
            mv = self.movers[r.mover]["vel"]
            r.x += mv[0]                                # waagerecht mitnehmen; senkrecht über die Geschwindigkeit
        r.contact += 1
        r.mover = None
        steps = max(1, min(5, int(math.ceil(math.hypot(r.vx, r.vy) / (BODY_R * 0.5)))))
        for _ in range(steps):
            prev_y = r.y
            r.x += r.vx / steps
            r.y += r.vy / steps
            self.collide(r, prev_y)
        if r.contact == 0:
            r.vx *= PHYS["ground_friction"]
            if not (r.charge_dir and r.alive):          # beim Halten nicht gegen das Neigen arbeiten
                r.av *= 0.5                              # am Boden ruhig wieder aufrichten, ohne Überschwingen
                r.ang -= r.ang * PHYS["upright_rate"]
        else:
            r.vx *= PHYS["air_drag"]
            r.av *= PHYS["ang_drag_air"]
        r.ang += r.av
        if r.ang > math.pi:
            r.ang -= 2 * math.pi
        elif r.ang < -math.pi:
            r.ang += 2 * math.pi
        if r.y > self.map["death_y"] or r.x < self.map["bounds"][0] - 300 or r.x > self.map["bounds"][1] + 300:
            self.fall(r)

    def collide(self, r, prev_y):
        R = BODY_R
        segs = self.static_segs + self.mover_segs
        for ax, ay, bx, by, tag in segs:
            if max(ax, bx) < r.x - R or min(ax, bx) > r.x + R or max(ay, by) < r.y - R or min(ay, by) > r.y + R:
                continue
            qx, qy = closest_on_segment(r.x, r.y, ax, ay, bx, by)
            dx, dy = r.x - qx, r.y - qy
            d2 = dx * dx + dy * dy
            if d2 >= R * R or d2 < 1e-9:
                continue
            d = math.sqrt(d2)
            nx, ny = dx / d, dy / d
            self.resolve(r, nx, ny, R - d, self.movers[tag]["vel"] if tag is not None else (0.0, 0.0), tag)
        for x1, x2, y in self.map["soft"]:
            if x1 <= r.x <= x2 and r.vy >= 0 and prev_y + R <= y + 2 and r.y + R > y:
                self.resolve(r, 0.0, -1.0, r.y + R - y, (0.0, 0.0), None)
        for i, m in enumerate(self.movers):
            if not m.get("oneway"):
                continue
            x1, x2, y = m["top"]
            vx, vy = m["vel"]
            if x1 <= r.x <= x2 and r.vy >= vy - 1.0 and prev_y + R <= y - vy + 3 and r.y + R > y:
                self.resolve(r, 0.0, -1.0, r.y + R - y, (vx, vy), i)

    def resolve(self, r, nx, ny, pen, pvel, mover):
        r.x += nx * pen
        r.y += ny * pen
        rvx, rvy = r.vx - pvel[0], r.vy - pvel[1]
        vn = rvx * nx + rvy * ny
        if vn < 0:
            e = PHYS["restitution"] if vn < -4 else 0.0
            rvx -= (1 + e) * vn * nx
            rvy -= (1 + e) * vn * ny
            # Aufprall dreht den Körper etwas (Ragdoll)
            r.av += (rvx * ny - rvy * nx) * 0.001
        r.vx, r.vy = rvx + pvel[0], rvy + pvel[1]
        if ny < -0.45:                                  # Boden (Normale zeigt nach oben)
            r.contact = 0
            if mover is not None:
                r.mover = mover

    def track_progress(self, r):
        cps = self.map["checkpoints"]
        while (r.checkpoint + 1 < len(cps) and r.contact == 0 and self.cp_reached(r, cps[r.checkpoint + 1])):
            r.checkpoint += 1
            self.emit("checkpoint", id=r.id, n=r.checkpoint)

    @staticmethod
    def cp_reached(r, cp):
        x, y = cp[0], cp[1]
        if len(cp) > 2 and cp[2] < 0:                  # Checkpoint auf einem Weg nach links
            return r.x <= x and r.y <= y + 200
        return r.x >= x and r.y <= y + 200

    def goal_dist(self, r):
        g = self.map["goal"]
        return math.hypot(r.x - (g["x"] + g["w"] / 2), r.y - (g["y"] + g["h"] / 2))

    def fall(self, r):
        r.ko = 0
        r.dead = PHYS["respawn_ticks"]
        r.item, r.ammo = None, 0
        r.charge_dir, r.charge, r.buffer = 0, 0, None
        self.emit("fall", id=r.id, x=round(r.x), y=round(min(r.y, self.map["death_y"])))

    def respawn(self, r):
        x, y = self.map["checkpoints"][r.checkpoint][:2]
        cp = r.checkpoint
        held = r.held
        wins = r.wins
        r.reset((x + self.rng.randint(-20, 20), y - 40))
        r.checkpoint = cp
        r.wins = wins
        r.held = held
        r.prev_held = held
        r.invuln = PHYS["respawn_invuln"]
        if r.brain:
            r.brain.wp, r.brain.best = 0, None
        self.emit("respawn", id=r.id)

    # -- Gegenstände --------------------------------------------------------------------
    def aim(self, r):
        return r.facing * math.cos(r.ang), r.facing * math.sin(r.ang)

    def use_item(self, r):
        if not r.item or r.cd:
            return
        it = ITEMS[r.item]
        kind = it["kind"]
        if kind == "power":
            setattr(r, r.item, it["duration"])            # shield / boots / antigrav / jetpack
            self.emit("power", id=r.id, item=r.item)
            r.give(None)
            return
        ax, ay = self.aim(r)
        mx, my = r.x + ax * (BODY_R + 8), r.y + ay * (BODY_R + 8) - 6
        if kind == "throw":
            self.seq += 1
            self.projectiles.append(Projectile(self.seq, it.get("proj", "bomb"), mx, my, ax * it["speed"] + r.vx * 0.5,
                                               ay * it["speed"] - 5 + r.vy * 0.3, r.id, 9999, boom=it["boom"],
                                               fuse=it["fuse"]))
        else:
            n = it.get("pellets", 1)
            for i in range(n):
                spread = it.get("spread", 0)
                off = (i - (n - 1) / 2) * spread / max(1, n - 1) * 2 if n > 1 else self.rng.uniform(-spread, spread) / 2
                a = math.atan2(ay, ax) + math.radians(off)
                self.seq += 1
                pr = Projectile(self.seq, it.get("proj", "bullet"), mx, my, math.cos(a) * it["speed"],
                                math.sin(a) * it["speed"], r.id, it["life"], knock=it["knock"], boom=it.get("boom"))
                pr.pierce = bool(it.get("pierce"))
                self.projectiles.append(pr)
            r.vx -= ax * it["recoil"]
            r.vy -= ay * it["recoil"]
        r.cd = it["cd"]
        self.emit("shot", id=r.id, item=r.item)
        r.ammo -= 1
        if r.ammo <= 0:
            r.give(None)

    def push(self, r, ix, iy, stun=None, by=None, lethal=False):
        """Treffer: Rückstoß + Drall. Tödliche Treffer erledigen die Figur (Ragdoll, dann Respawn am Checkpoint).
        Der Schild fängt Kugeln ab und schluckt den Großteil des Rückstoßes."""
        if not r.alive or r.invuln:
            return False
        k = 0.15 if r.shield else 1.0
        r.vx += ix * k
        r.vy += iy * k
        r.av += (self.rng.random() - 0.5) * 0.25 * k + (ix * 0.006)
        r.contact = 99
        r.mover = None
        r.charge_dir, r.charge, r.buffer = 0, 0, None
        r.last_hit_by = by
        self.emit("hit", id=r.id, by=by, x=round(r.x), y=round(r.y), f=round(math.hypot(ix, iy) * k, 1),
                  shield=bool(r.shield))
        if lethal and not r.shield:
            self.kill(r, by)
        else:
            r.stun = max(r.stun, int((stun or PHYS["stun"]) * k))
        return True

    def kill(self, r, by):
        r.dead = r.ko = PHYS["ko_ticks"]
        r.item, r.ammo, r.stun = None, 0, 0
        r.av += (self.rng.random() - 0.5) * 0.6
        r.vy = min(r.vy, 0) - 3
        killer = self.runners.get(by) if by != r.id else None
        if killer:
            killer.kills += 1
        self.emit("kill", id=r.id, by=killer.id if killer else None, x=round(r.x), y=round(r.y))

    def explode(self, p):
        bm = p.boom
        self.emit("boom", x=round(p.x), y=round(p.y), r=bm["r"])
        for r in self.runners.values():
            dx, dy = r.x - p.x, r.y - p.y
            d = math.hypot(dx, dy)
            if d > bm["r"] + BODY_R:
                continue
            f = bm["knock"] * (1 - 0.5 * clamp(d / bm["r"], 0, 1))
            if d < 1e-6:
                dx, dy, d = 0.0, -1.0, 1.0
            nx, ny = dx / d, dy / d - 0.6                # Explosionen schleudern immer etwas nach oben
            n = math.hypot(nx, ny)
            self.push(r, nx / n * f, ny / n * f, stun=34, by=p.owner, lethal=d < bm["r"] * 0.7)

    def step_projectiles(self):
        segs = self.static_segs + self.mover_segs
        for p in list(self.projectiles):
            p.life -= 1
            if p.kind in THROWN:
                p.vy = min(p.vy + 0.5, 18)
                ox, oy = p.x, p.y
                p.x += p.vx
                p.y += p.vy
                for ax, ay, bx, by, _ in segs:
                    t = seg_intersect((ox, oy), (p.x, p.y), (ax, ay), (bx, by))
                    if t is not None:
                        ex, ey = bx - ax, by - ay
                        L = math.hypot(ex, ey) or 1
                        nx, ny = -ey / L, ex / L
                        if nx * p.vx + ny * p.vy > 0:
                            nx, ny = -nx, -ny
                        vn = p.vx * nx + p.vy * ny
                        p.vx = (p.vx - 1.5 * vn * nx) * 0.8
                        p.vy = (p.vy - 1.5 * vn * ny) * 0.8
                        p.x, p.y = ox + (p.x - ox) * t + nx * 2, oy + (p.y - oy) * t + ny * 2
                        break
                for x1, x2, y in self.map["soft"]:
                    if x1 <= p.x <= x2 and oy <= y <= p.y and p.vy > 0:
                        p.y, p.vy, p.vx = y - 2, -p.vy * 0.4, p.vx * 0.8
                p.fuse -= 1
                if p.fuse <= 0:
                    self.projectiles.remove(p)
                    self.explode(p)
                elif p.y > self.map["death_y"]:
                    self.projectiles.remove(p)
                continue
            p1 = (p.x, p.y)
            p2 = (p.x + p.vx, p.y + p.vy)
            best_t, hit_r = None, None
            for ax, ay, bx, by, _ in segs:
                t = seg_intersect(p1, p2, (ax, ay), (bx, by))
                if t is not None and (best_t is None or t < best_t):
                    best_t, hit_r = t, None
            for r in self.runners.values():
                if r.id == p.owner or not r.alive or r.id in p.hit:
                    continue
                t = seg_circle_t(p1, p2, (r.x, r.y), BODY_R)
                if t is not None and (best_t is None or t < best_t):
                    best_t, hit_r = t, r
            if best_t is None:
                p.x, p.y = p2
                if p.life <= 0 or p.y > self.map["death_y"]:
                    self.projectiles.remove(p)
                continue
            if hit_r is not None and p.pierce:          # Laser geht durch Figuren hindurch
                sp = math.hypot(p.vx, p.vy) or 1
                self.push(hit_r, p.vx / sp * p.knock, p.vy / sp * p.knock - p.knock * 0.3, by=p.owner, lethal=True)
                p.hit.add(hit_r.id)
                p.x, p.y = p2
                if p.life <= 0:
                    self.projectiles.remove(p)
                continue
            p.x, p.y = p1[0] + (p2[0] - p1[0]) * best_t, p1[1] + (p2[1] - p1[1]) * best_t
            self.projectiles.remove(p)
            if p.boom:
                self.explode(p)
            elif hit_r is not None:
                sp = math.hypot(p.vx, p.vy) or 1
                self.push(hit_r, p.vx / sp * p.knock, p.vy / sp * p.knock - p.knock * 0.3, by=p.owner, lethal=True)
            else:
                self.emit("spark", x=round(p.x), y=round(p.y))

    def step_crates(self):
        for c in self.crates:
            if c["wait"]:
                c["wait"] -= 1
                if c["wait"] == 0:
                    c["item"] = self.rng.choice(CRATE_ITEMS)
                continue
            for r in self.runners.values():
                if r.alive and not r.item and abs(r.x - c["x"]) < BODY_R + 18 and abs(r.y - c["y"]) < BODY_R + 18:
                    r.give(c["item"])
                    c["wait"] = CRATE_RESPAWN
                    self.emit("pickup", id=r.id, item=c["item"])
                    break

    # -- Ziel ----------------------------------------------------------------------------
    def check_goal(self):
        g = self.map["goal"]
        for rid in self.order:
            r = self.runners[rid]
            if not r.alive:
                continue
            cx, cy = clamp(r.x, g["x"], g["x"] + g["w"]), clamp(r.y, g["y"], g["y"] + g["h"])
            if (r.x - cx) ** 2 + (r.y - cy) ** 2 <= BODY_R ** 2:
                self.finish_round(r, "goal")
                return

    def finish_round(self, winner, reason):
        self.phase = "finish"
        self.phase_t = FINISH_TICKS
        self.round_winner = winner.id if winner else None
        if winner:
            winner.wins += 1
            if winner.wins >= self.wins_needed:
                self.match_winner = winner.id
        self.emit("round_end", winner=self.round_winner, reason=reason, round=self.round)

    def results(self):
        rows = sorted(self.runners.values(), key=lambda r: -r.wins)
        return dict(winner=self.match_winner, rounds=self.round,
                    rows=[dict(id=r.id, name=r.name, char=r.char, bot=bool(r.bot), wins=r.wins, kills=r.kills,
                               won=r.id == self.match_winner) for r in rows])

    # -- Netz-Darstellung ------------------------------------------------------------------
    def snapshot(self):
        ps = []
        for rid in self.order:
            r = self.runners[rid]
            flags = ((1 if r.stun else 0) | (2 if r.shield else 0) | (4 if r.boots else 0) | (8 if r.invuln else 0)
                     | (16 if r.contact <= 1 else 0) | (32 if r.dead else 0) | (64 if r.antigrav else 0)
                     | (128 if r.jetpack else 0) | (256 if r.ko else 0))
            ps.append([r.id, round(r.x, 1), round(r.y, 1), round(r.ang, 3), r.facing, r.charge * r.charge_dir,
                       r.item or "", r.ammo, flags, r.wins, round(r.vx, 1), round(r.vy, 1)])
        prs = [[p.id, p.kind, round(p.x, 1), round(p.y, 1), round(p.vx, 1), round(p.vy, 1), p.fuse] for p in self.projectiles]
        crates = [[c["item"] if not c["wait"] else ""] for c in self.crates]
        movers = [[round(m["off"][0], 1), round(m["off"][1], 1)] for m in self.movers]
        return dict(t=self.t, ph=self.phase, pt=max(0, self.phase_t), rd=self.round, map=self.map_id, p=ps, pr=prs,
                    c=crates, m=movers, h=[[round(h['pos'][0], 1), round(h['pos'][1], 1)] for h in self.hazards],
                    w=self.round_winner, e=self.events)

    def roster(self):
        return [dict(id=r.id, name=r.name, char=r.char, bot=bool(r.bot)) for r in self.runners.values()]


# --------------------------------------------------------------------------- #
# Bot-KI: lädt Sprünge Richtung Ziel, schießt, wenn ein Gegner vor dem Lauf ist
# --------------------------------------------------------------------------- #
class Brain:
    def __init__(self, level, seed):
        self.cfg = DIFFICULTY.get(level, DIFFICULTY["normal"])
        self.rng = random.Random(seed)
        self.reset()

    def reset(self):
        self.wait = 20
        self.hold = 0
        self.dir = 0
        self.best = None
        self.stuck = 0
        self.wp = 0

    def target(self, g, r):
        """Nächster Wegpunkt der Map (für Strecken, die nach oben oder zurück führen), sonst das Ziel."""
        route = g.map.get("route", [])
        if self.wp == 0 and r.checkpoint and route:          # nach Respawn: passenden Wegpunkt wählen
            self.wp = min(range(len(route)), key=lambda i: math.hypot(route[i]["x"] - r.x, route[i]["y"] - r.y))
        if 0 < self.wp < len(route) and r.contact <= 1 and r.y > route[self.wp]["y"] + 220:
            for j in range(self.wp - 1, -1, -1):              # runtergefallen: zurück zum passenden Wegpunkt
                if abs(route[j]["y"] - r.y) < 120:
                    self.wp, self.best = j, None
                    break
        while self.wp < len(route):
            w = route[self.wp]
            if "ride" in w:
                return w["x"], w["y"], w
            px = route[self.wp - 1]["x"] if self.wp else g.map["start"][0][0]
            dirw = (1 if w["x"] > px else -1) if abs(w["x"] - px) > 60 else 0
            passed = dirw and (r.x - w["x"]) * dirw > 0
            if (abs(r.x - w["x"]) < 90 or passed) and r.y <= w["y"] + 60 and r.contact <= 1:
                self.wp += 1
                self.best = None
                continue
            return w["x"], w["y"], None
        gl = g.map["goal"]
        return gl["x"] + gl["w"] / 2, gl["y"] + gl["h"] / 2, None

    def update(self, g, r):
        # Schießen / Power-ups
        if r.item and not r.cd:
            it = ITEMS[r.item]
            if it["kind"] == "power":
                r.pending |= ACTION
            else:
                ax, ay = g.aim(r)
                for e in g.runners.values():
                    if e is r or not e.alive:
                        continue
                    dx, dy = e.x - r.x, e.y - r.y
                    d = math.hypot(dx, dy)
                    if 40 < d < (320 if it["kind"] == "throw" else 750) and (ax * dx + ay * dy) / d > self.cfg["aim"]:
                        if self.rng.random() < self.cfg["shoot"]:
                            r.pending |= ACTION
                        break
        # Sprung laden und loslassen
        if self.hold > 0:
            self.hold -= 1
            r.held = LEFT if self.dir < 0 else RIGHT
            if self.hold == 0:
                r.held = 0
                self.wait = self.cfg["think"] + self.rng.randint(0, 10)
            return
        r.held = 0
        if self.wait > 0:
            self.wait -= 1
            return
        if r.contact > PHYS["coyote"] or r.stun:
            return
        if abs(r.ang) > 0.4 and self.rng.random() < 0.85:   # erst wieder aufrichten lassen
            return
        tx, ty, ride = self.target(g, r)
        if ride is not None:                         # Bus/Fahrstuhl: einsteigen, mitfahren, aussteigen
            m = g.movers[ride["ride"]]
            pxs = [p[0] + m["off"][0] for p in m["poly"]]
            ptop = min(p[1] for p in m["poly"]) + m["off"][1]
            on = r.mover == ride["ride"] or (min(pxs) - 5 <= r.x <= max(pxs) + 5 and abs(r.y + BODY_R - ptop) < 30)
            if ride.get("zone"):                         # Fahrstuhl: reinstellen und warten
                on = min(pxs) + 8 <= r.x <= max(pxs) - 8 and (on or abs(r.y - ride["y"]) < 60)
                if not on:
                    tx, ty = (min(pxs) + max(pxs)) / 2, ride["y"]
                    ride = dict(ride, x=tx)
            if on:
                if m["s"] * ride["exit"] < 0.98:
                    self.wait = 4
                    return
                self.wp += 1
                tx, ty, ride = self.target(g, r)
            elif ride.get("zone"):
                pass
            elif abs(r.x - ride["x"]) < 60 and abs(r.y - ride["y"]) < 90:
                if m["s"] * ride["board"] < 0.98 or m["rawv"] * ride["board"] < 0:   # nur am Anfang des Halts
                    self.wait = 3
                    return
                xs = [p[0] + m["off"][0] for p in m["poly"]]
                mcx = (min(xs) + max(xs)) / 2
                self.dir = 1 if mcx > r.x else -1
                dist = abs(mcx - r.x)                        # Sprungweite passend zur Mitte der Plattform
                self.hold = 2 if dist < 110 else min(10, 2 + int((dist - 100) / 32))
                self.best = None
                return
            else:
                tx, ty = ride["x"], ride["y"]
        if ride is not None and ride.get("zone") and abs(tx - r.x) < 450:
            c0 = 0.0 if abs(tx - r.x) < 160 else 0.15     # zum Fahrstuhl: kleine Sprünge, nicht drüber hinaus
        else:
            c0 = None
        d = math.hypot(tx - r.x, ty - r.y)
        if self.best is None or d < self.best - 30:
            self.best, self.stuck = d, 0
        else:
            self.stuck += 1
        self.dir = 1 if tx > r.x else -1
        lo, hi = self.cfg["charge"]
        c = self.rng.uniform(lo, hi)
        if ty < r.y - 90 and self.rng.random() < 0.6:
            c = min(c, 0.35)                         # Ziel liegt höher: steiler springen
        if ty < r.y - 90 and abs(tx - r.x) < 140:
            c = min(c, 0.05)                         # direkt darüber: gerade hoch
        if self.stuck > 3:                            # festgefahren: meist mit voller Kraft, manchmal anders
            c = self.rng.uniform(0.85, 1.0) if self.rng.random() < 0.7 else self.rng.uniform(0.2, 0.8)
            if self.rng.random() < 0.3:
                self.dir = -self.dir
            if self.stuck > 8:
                self.stuck = 0
                self.best = None
        if abs(tx - r.x) < 160:
            c = min(c, 0.3)
        if ride is not None:                          # zum Einstieg: nur kleine Hüpfer, nicht in die Lücke
            c = min(c, 0.25 if abs(tx - r.x) > 200 else 0.0)
        if c0 is not None:
            c = c0
        # Halten dreht die Figur: kurz = steil nach oben, länger = flach und weit (über ~20 Ticks kippt sie zu sehr)
        self.hold = max(2, int(2 + c * 17))
