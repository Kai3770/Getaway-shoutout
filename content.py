# -*- coding: utf-8 -*-
"""Spielinhalte von Fluchtfieber: Charaktere, Waffen, Power-ups und Maps.

Einheiten: Pixel und Ticks (60 pro Sekunde). y wächst nach unten.
Maps bestehen aus festen Polygonen (solid), durchspringbaren Plattformen (soft: x1, x2, y),
bewegten Plattformen (movers), Startpunkten, Checkpoints, Item-Kisten und dem Fluchtfahrzeug (goal).
"""

TICK_RATE = 60
BODY_R = 22                    # Kollisionsradius einer Figur

PHYS = dict(
    gravity=0.6, max_fall=22.0, air_drag=0.995, ground_friction=0.86, restitution=0.22,
    ang_drag_air=0.995, ang_drag_ground=0.8, upright_spring=0.045,
    # Steuerung wie im Original: Sprungtaste DRÜCKEN springt sofort von den Füßen weg (dorthin, wohin
    # der Körper zeigt), HALTEN dreht die Figur in diese Richtung – am Boden und in der Luft.
    rot_acc=0.004, rot_max=0.07, jump_power=13.5, jump_side=3.2, jump_spin=0.012, jump_keep=0.6,
    charge_max=36, coyote=5, jump_buffer=5, stun=26, respawn_ticks=50, respawn_invuln=70, max_speed=34.0,
    ko_ticks=75,           # so lange fliegt eine erschossene Figur als Ragdoll, dann Respawn am Checkpoint
)

# --------------------------------------------------------------------------- #
# Waffen und Power-ups: ein Gegenstand pro Figur, Aktionstaste benutzt ihn
#   shots: Schüsse/Ladungen   cd: Ticks zwischen Schüssen   speed: Projektiltempo
#   knock: Rückstoß beim Treffer   recoil: Rückstoß für den Schützen   pellets/spread: Schrot
# --------------------------------------------------------------------------- #
ITEMS = {
    "pistol": dict(name="Pistole", kind="gun", shots=6, cd=18, speed=24, knock=8.0, recoil=1.5, life=50),
    "shotgun": dict(name="Schrotflinte", kind="gun", shots=3, cd=34, speed=22, knock=5.5, recoil=9.0, life=24,
                    pellets=5, spread=16),
    "sniper": dict(name="Scharfschützengewehr", kind="gun", shots=2, cd=40, speed=48, knock=17.0, recoil=4.0, life=40,
                   proj="slug"),
    "rocket": dict(name="Raketenwerfer", kind="gun", shots=2, cd=40, speed=13, knock=0.0, recoil=6.0, life=120,
                   boom=dict(r=120, knock=17.0), proj="rocket"),
    "minigun": dict(name="Minigun", kind="gun", shots=36, cd=4, speed=26, knock=3.2, recoil=1.4, life=30, spread=5),
    "bomb": dict(name="Bombe", kind="throw", shots=1, cd=20, speed=13, fuse=95, boom=dict(r=135, knock=18.0)),
    "revolver": dict(name="Revolver", kind="gun", shots=4, cd=28, speed=30, knock=12.0, recoil=4.5, life=45),
    "smg": dict(name="Maschinenpistole", kind="gun", shots=20, cd=6, speed=25, knock=4.2, recoil=0.8, life=35, spread=9),
    "grenade": dict(name="Granatwerfer", kind="throw", shots=3, cd=30, speed=17, fuse=55, boom=dict(r=100, knock=14.0),
                    proj="grenade"),
    "laser": dict(name="Laserkanone", kind="gun", shots=3, cd=36, speed=70, knock=13.0, recoil=2.5, life=30,
                  proj="laser", pierce=True),
    "shield": dict(name="Schutzschild", kind="power", duration=6 * TICK_RATE),
    "boots": dict(name="Raketenstiefel", kind="power", duration=6 * TICK_RATE, jump_mult=1.45),
    "antigrav": dict(name="Schwerelos", kind="power", duration=6 * TICK_RATE, gravity_mult=0.45),
    "jetpack": dict(name="Jetpack", kind="power", duration=int(1.5 * TICK_RATE), thrust=(0.15, 1.0)),
}
CRATE_ITEMS = ["pistol", "shotgun", "sniper", "rocket", "minigun", "bomb", "revolver", "smg", "grenade", "laser",
               "shield", "boots", "antigrav", "jetpack"]
CRATE_RESPAWN = 8 * TICK_RATE

# --------------------------------------------------------------------------- #
# Charaktere: rein optisch + Start-Ausrüstung (wie im Original). Preis in Münzen.
# --------------------------------------------------------------------------- #
CHARACTERS = {
    "gauner": dict(name="Gauner", color="#4b5563", accent="#f59e0b", hat="beanie", start="pistol", price=0),
    "polizist": dict(name="Polizistin", color="#1d4ed8", accent="#facc15", hat="cap", start="shield", price=0),
    "cowboy": dict(name="Cowboy", color="#92400e", accent="#fde68a", hat="cowboy", start="shotgun", price=300),
    "astro": dict(name="Astronautin", color="#e5e7eb", accent="#38bdf8", hat="helmet", start="boots", price=500),
    "oma": dict(name="Oma Erna", color="#be185d", accent="#f9a8d4", hat="bun", start="bomb", price=500),
    "ninja": dict(name="Ninja", color="#111827", accent="#ef4444", hat="mask", start="sniper", price=800),
    "koch": dict(name="Koch", color="#f8fafc", accent="#ef4444", hat="chef", start="pistol", price=800),
    "robo": dict(name="Robo-7", color="#64748b", accent="#22d3ee", hat="antenna", start="minigun", price=1200),
    "pirat": dict(name="Piratin", color="#7f1d1d", accent="#fbbf24", hat="pirate", start="rocket", price=1500),
    "agentin": dict(name="Agentin", color="#1f2937", accent="#e5e7eb", hat="fedora", start="revolver", price=1000),
    "sportler": dict(name="Sportler", color="#16a34a", accent="#fef08a", hat="headband", start="jetpack", price=1000),
    "alien": dict(name="Alien", color="#7c3aed", accent="#a3e635", hat="alien", start="laser", price=2000),
}
START_CHARACTERS = ["gauner", "polizist"]

COINS = dict(round_win=50, match_win=150, per_round=10, kill=5, start=200)


def R(x1, y1, x2, y2):
    """Rechteck als Polygon."""
    return [(x1, y1), (x2, y1), (x2, y2), (x1, y2)]


# --------------------------------------------------------------------------- #
# Maps
# --------------------------------------------------------------------------- #
MAPS = {
    "daecher": dict(
        name="Über den Dächern", theme="city", vehicle="heli",
        solid=[
            R(-200, 600, 700, 1500), R(840, 560, 1360, 1500), R(1500, 640, 1920, 1500),
            R(2060, 520, 2520, 1500), R(2240, 470, 2290, 520),
            [(2660, 600), (2900, 560), (3400, 560), (3400, 1500), (2660, 1500)],
            R(1050, 500, 1110, 560),
        ],
        soft=[(1330, 1520, 600), (1880, 2090, 580), (2500, 2680, 560)],
        movers=[],
        start=[(80, 560), (150, 560), (220, 560), (290, 560), (360, 560), (430, 560)],
        checkpoints=[(200, 560), (1000, 520), (1650, 600), (2150, 480), (2780, 540)],
        crates=[(600, 560), (1200, 520), (1720, 600), (2400, 480), (2950, 520)],
        goal=dict(x=3180, y=470, w=150, h=95),
        death_y=1350, bounds=(-200, 3400),
    ),
    "canyon": dict(
        name="Wüstencanyon", theme="desert", vehicle="car",
        solid=[
            [(-200, 700), (380, 700), (560, 640), (700, 650), (820, 720), (980, 720), (1100, 660),
             (1260, 640), (1400, 700), (1500, 760), (1500, 1500), (-200, 1500)],
            [(1720, 760), (1850, 700), (2000, 690), (2000, 1500), (1720, 1500)],
            [(2380, 700), (2520, 660), (2700, 680), (2900, 620), (3100, 640), (3600, 640), (3600, 1500), (2380, 1500)],
            R(2760, 560, 2830, 680),
        ],
        soft=[(1520, 1700, 740)],
        movers=[dict(poly=R(2040, 700, 2200, 724), ax=110, ay=0, period=4 * TICK_RATE)],
        start=[(60, 660), (130, 660), (200, 660), (270, 660), (340, 660), (20, 660)],
        checkpoints=[(150, 660), (1000, 680), (1850, 660), (2550, 620), (3000, 590)],
        crates=[(520, 600), (1180, 610), (1900, 650), (2620, 630), (3150, 600)],
        goal=dict(x=3380, y=560, w=170, h=80),
        death_y=1350, bounds=(-200, 3600),
    ),
    "baustelle": dict(
        name="Baustelle", theme="construction", vehicle="heli",
        solid=[
            R(-200, 760, 900, 1500), R(900, 820, 1700, 1500),
            R(1080, 700, 1240, 820), R(1380, 620, 1700, 820),
            R(1700, 540, 2000, 1500), R(2160, 470, 2440, 1500),
            R(2600, 400, 3000, 1500),
        ],
        soft=[(520, 760, 660), (760, 980, 560), (1240, 1380, 700), (2000, 2160, 520), (2440, 2600, 450)],
        movers=[dict(poly=R(260, 600, 420, 622), ax=0, ay=110, period=5 * TICK_RATE)],
        start=[(60, 720), (130, 720), (200, 720), (270, 720), (340, 720), (410, 720)],
        checkpoints=[(150, 720), (1000, 780), (1500, 580), (2250, 430), (2700, 360)],
        crates=[(640, 620), (1160, 660), (1820, 500), (2300, 430), (2760, 360)],
        goal=dict(x=2820, y=300, w=150, h=100),
        death_y=1350, bounds=(-200, 3000),
    ),
    "zug": dict(
        name="Güterzug", theme="train", vehicle="loco",
        solid=[
            R(-200, 900, 3800, 1500),                                         # Gleisbett (kein Absturz, aber langsam)
            R(0, 640, 520, 880), R(640, 600, 1180, 880), R(1300, 660, 1800, 880),
            R(1920, 600, 2400, 880), R(2520, 640, 3000, 880), R(3120, 580, 3600, 880),
            R(3380, 480, 3600, 580),
            # Kisten auf dem Gleis als Stufen zurück auf die Waggons
            R(545, 800, 615, 900), R(1205, 800, 1275, 900), R(1825, 800, 1895, 900),
            R(2425, 800, 2495, 900), R(3025, 800, 3095, 900),
        ],
        soft=[(520, 640, 710), (1180, 1300, 710), (1800, 1920, 710), (2400, 2520, 710), (3000, 3120, 710)],
        movers=[],
        start=[(80, 600), (150, 600), (220, 600), (290, 600), (360, 600), (430, 600)],
        checkpoints=[(200, 600), (900, 560), (1550, 620), (2150, 560), (2750, 600)],
        crates=[(450, 600), (1100, 560), (1700, 620), (2300, 560), (2900, 600)],
        goal=dict(x=3390, y=380, w=200, h=100),
        death_y=1350, bounds=(-200, 3800),
    ),
    "hafen": dict(
        name="Hafen", theme="harbor", vehicle="boat",
        solid=[
            R(-200, 760, 620, 1500), R(400, 660, 600, 760),                      # Kai + Container
            [(760, 740), (1500, 740), (1440, 900), (820, 900)], R(950, 640, 1250, 740),   # Frachter
            R(1640, 720, 2140, 1500), R(1800, 600, 2000, 720),
            R(2420, 700, 3500, 1500), R(2700, 600, 2950, 700),
        ],
        soft=[(620, 760, 745), (1500, 1640, 725)],
        movers=[dict(poly=R(2200, 660, 2360, 684), ax=0, ay=70, period=5 * TICK_RATE)],     # Kranhaken
        start=[(80, 720), (150, 720), (220, 720), (290, 720), (360, 720), (20, 720)],
        checkpoints=[(200, 720), (1100, 600), (1850, 560), (2600, 660), (3050, 660)],
        crates=[(500, 620), (1380, 700), (1900, 560), (2560, 660), (3150, 660)],
        goal=dict(x=3270, y=600, w=180, h=100),
        death_y=1350, bounds=(-200, 3500),
    ),
    "gipfel": dict(
        name="Gipfelsturm", theme="snow", vehicle="plane",
        solid=[
            [(-200, 800), (500, 800), (800, 720), (1100, 700), (1100, 1500), (-200, 1500)],
            [(1280, 700), (1500, 640), (1700, 570), (1900, 550), (1900, 1500), (1280, 1500)],
            [(2150, 560), (2400, 520), (2700, 520), (2900, 480), (3600, 480), (3600, 1500), (2150, 1500)],
            R(2500, 460, 2560, 522),
        ],
        soft=[(1100, 1280, 705)],                                                 # Seilbrücke
        movers=[dict(poly=R(1950, 560, 2100, 584), ax=40, ay=0, period=4 * TICK_RATE)],   # Gondel
        start=[(80, 760), (150, 760), (220, 760), (290, 760), (360, 760), (430, 760)],
        checkpoints=[(200, 760), (950, 660), (1600, 560), (2300, 500), (2950, 440)],
        crates=[(600, 720), (1350, 640), (1800, 510), (2650, 460), (3150, 420)],
        goal=dict(x=3300, y=380, w=200, h=100),
        death_y=1350, bounds=(-200, 3600),
    ),
    "bergwerk": dict(
        name="Bergwerk", theme="mine", vehicle="cart",
        solid=[
            R(-200, 780, 720, 1500), R(810, 740, 1300, 1500), R(1050, 650, 1150, 740),
            R(1560, 620, 1900, 1500), R(2200, 560, 2600, 1500), R(2400, 490, 2460, 560),
            R(2800, 620, 3500, 1500),
        ],
        soft=[(1900, 2050, 600), (2050, 2200, 570)],                             # Holzgerüst
        movers=[dict(poly=R(1360, 680, 1500, 704), ax=0, ay=110, period=5 * TICK_RATE),   # Förderkorb
                dict(poly=R(2620, 600, 2760, 624), ax=50, ay=0, period=4 * TICK_RATE)],   # Lore auf Schiene
        start=[(80, 740), (150, 740), (220, 740), (290, 740), (360, 740), (430, 740)],
        checkpoints=[(200, 740), (1000, 700), (1700, 580), (2300, 520), (2950, 580)],
        crates=[(550, 740), (1250, 700), (1800, 580), (2430, 450), (3050, 580)],
        goal=dict(x=3200, y=530, w=180, h=90),
        death_y=1350, bounds=(-200, 3500),
    ),
}


def _fill_starts(m, n=8):
    """Genug Startplätze für alle Fahrer (bis zu 8)."""
    st = list(m["start"])
    while len(st) < n:
        x, y = st[len(st) % len(m["start"])]
        st.append((x + 35, y))
    m["start"] = st


def _stretch(m, sx):
    """Streckt eine Map in x-Richtung (Höhen bleiben) – so bleiben Lücken und Hügel proportional."""
    X = lambda x: x * sx
    m["solid"] = [[(X(x), y) for x, y in poly] for poly in m["solid"]]
    m["soft"] = [(X(a), X(b), y) for a, b, y in m["soft"]]
    m["movers"] = [dict(mv, poly=[(X(x), y) for x, y in mv["poly"]], ax=mv["ax"] * sx) for mv in m["movers"]]
    m["start"] = [(x, y) for x, y in m["start"]]                    # Startaufstellung bleibt eng
    m["checkpoints"] = [(X(x), y) for x, y in m["checkpoints"]]
    m["crates"] = [(X(x), y) for x, y in m["crates"]]
    g = m["goal"]
    m["goal"] = dict(g, x=X(g["x"] + g["w"] / 2) - g["w"] / 2)
    m["bounds"] = (X(m["bounds"][0]), X(m["bounds"][1]))


MAP_STRETCH = 1.6
for _m in MAPS.values():
    _fill_starts(_m)
    _stretch(_m, MAP_STRETCH)
    # Wand am Startende (wie im Original): rückwärts kann man nicht aus der Map fallen
    _b0 = _m["bounds"][0]
    _m["solid"].append(R(_b0 - 120, -1500, _b0, 1500))

BOT_NAMES = ["Flitzer", "Wackel-Willi", "Hüpf-Hanna", "Turbo-Toni", "Zappel-Zoe", "Kipp-Klaus", "Purzel-Paul", "Schleuder-Susi"]
DIFFICULTY = {
    "easy": dict(think=22, aim=0.85, shoot=0.25, charge=(0.3, 0.75)),
    "normal": dict(think=14, aim=0.92, shoot=0.5, charge=(0.4, 0.9)),
    "hard": dict(think=8, aim=0.96, shoot=0.8, charge=(0.5, 1.0)),
}
