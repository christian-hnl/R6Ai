"""R6-Mechaniken im Simulator: Waffen, Magazin, Körperbau, am Boden liegen, Wiederbeleben."""
import os

from r6brain import Layout
from r6brain.interface import Action
from r6sim.sim import BLEED_TIME, DOWN_HP, DT, REVIVE_TIME, Round
from r6sim.weapons import BUILDS, WEAPONS, build_for

L = Layout.load(os.path.join(os.path.dirname(__file__), "..", "maps", "lagerhaus.json"))


def test_damage_falls_off_with_distance():
    for w in WEAPONS.values():
        assert w.falloff(0) == 1.0
        assert w.falloff(w.drop_end + 5) == w.min_factor
        mid = w.falloff((w.drop_start + w.drop_end) / 2)
        assert w.min_factor < mid < 1.0
    # Schrot ist nah tödlich und weit fast wirkungslos, das Schützengewehr hält den Schaden
    sg, dmr = WEAPONS["shotgun"], WEAPONS["dmr"]
    assert sg.damage * sg.falloff(3) > 100 and sg.damage * sg.falloff(15) < 20
    assert dmr.falloff(30) == 1.0


def test_builds_trade_health_for_speed():
    light, heavy = BUILDS["light"], BUILDS["heavy"]
    assert light.hp < heavy.hp and light.speed > heavy.speed and light.loud < heavy.loud
    assert build_for("anchor").id == "heavy" and build_for("roamer").id == "light"
    r = Round(L, "gold", "gold", 1)
    assert all(a.hp == a.max_hp == BUILDS[a.build].hp for a in r.agents)


def _pair(r):
    a = next(x for x in r.agents if x.team == "attack")
    d = next(x for x in r.agents if x.team == "defend")
    return a, d


def test_magazine_runs_empty_and_reloads():
    r = Round(L, "gold", "gold", 2)
    a, d = _pair(r)
    gun = a.gun()
    a.room, a.x, a.y, a.floor = d.room, d.x + 2, d.y, d.floor
    d.hp = d.max_hp = 10 ** 6
    a.contacts[d.id] = {"react": 0.0, "shots": 0, "expected": False}
    act = {x.id: Action() for x in r.agents}
    act[a.id] = Action(engage=d.id, hold=True)
    a.holding = True
    a._speed = "walk"
    ticks = 0
    while a.reload_until is None and ticks < 400:
        r._combat([a, d], act)
        r.t += DT
        ticks += 1
    assert a.ammo["primary"] == 0 and a.shots_total == gun.mag
    # so lange wie Magazin / Feuerrate, plus ein Tick
    assert abs(ticks * DT - gun.mag / (gun.rpm / 60)) <= 1.0
    until = a.reload_until
    assert until is not None and abs(until - r.t - gun.reload_s) <= 2 * DT
    while a.reload_until is not None:
        r._hands(a, Action())
        r.t += DT
    assert a.ammo["primary"] == gun.mag and r.t >= until


def test_swap_to_pistol_cancels_reload():
    r = Round(L, "gold", "gold", 3)
    a, _ = _pair(r)
    a.ammo["primary"] = 0
    r._reload(a)
    assert a.reload_until is not None
    r._hands(a, Action(weapon="secondary"))
    assert a.hand == "secondary" and a.reload_until is None and a.gun().klass == "pistol"
    assert a.fire_ready > r.t


def test_down_bleed_and_revive():
    r = Round(L, "gold", "gold", 4)
    a, d = _pair(r)
    mate = next(x for x in r.agents if x.team == "defend" and x.id != d.id)
    r._down(a, d)
    assert d.down and d.alive and d.hp == DOWN_HP
    # Mitspieler steht daneben und hebt ihn auf
    mate.room, mate.x, mate.y, mate.floor = d.room, d.x + 0.5, d.y, d.floor
    mate.busy_until = 0
    for _ in range(int(REVIVE_TIME / DT) + 2):
        r._move(mate, Action(revive=d.id))
        r.t += DT
    assert not d.down and d.alive and d.hp == DOWN_HP
    assert any(e["type"] == "revive" for e in r.events)
    # zweites Mal gibt es kein Am-Boden-Liegen mehr; ohne Hilfe verblutet man
    assert d.was_down
    r._down(a, d)
    r.t += BLEED_TIME + 1
    r._bleed()
    assert not d.alive and a.kills == 1


def test_last_player_down_ends_round():
    r = Round(L, "gold", "gold", 5)
    a, _ = _pair(r)
    defs = [x for x in r.agents if x.team == "defend"]
    for x in defs[1:]:
        r._kill(a, x, True)
    r._down(a, defs[0])
    r._bleed()
    assert not defs[0].alive
    assert r.outcome() == ("attack", "eliminated")


def test_rounds_use_new_mechanics_and_stay_deterministic():
    seen = set()
    for seed in range(6):
        x = Round(L, "gold", "gold", seed, record=True)
        res = x.run()
        y = Round(L, "gold", "gold", seed).run()
        assert (res.winner, res.reason, res.kills) == (y.winner, y.reason, y.kills)
        seen |= {e["type"] for e in x.events}
        assert all("down" in f and "ammo" in f for f in res.replay["frames"])
        assert all(lo["build"] in BUILDS for lo in res.replay["loadouts"].values())
    assert {"down", "reload"} <= seen


def test_cameras_report_and_can_be_destroyed():
    assert 3 <= len(L.cameras) <= 6
    seen = set()
    for seed in range(8):
        x = Round(L, "platinum", "platinum", seed, record=True)
        res = x.run()
        seen |= {e["type"] for e in x.events}
        # die festen Kameras der Map, dazu höchstens eine Panzerkamera je Verteidiger
        cams = res.replay["cameras"]
        assert [c["room"] for c in cams[:len(L.cameras)]] == list(L.cameras)
        assert len(L.cameras) <= len(cams) <= len(L.cameras) + 5
    assert {"cam_spot", "camera_destroyed"} <= seen
    # ein toter Verteidiger sagt an, was er auf der Kamera sieht
    r = Round(L, "champion", "champion", 1)
    a, d = _pair(r)
    d.alive = False
    cam = r.cams[0]
    for c in r.cams[1:]:
        c["alive"] = False
    a.room, a.arrive_at, a.at_spawn = cam["room"], 0.0, False
    mate = next(x for x in r.agents if x.team == "defend" and x.alive)
    for _ in range(200):
        r._cams_step()
        r.t += DT
        if not cam["alive"] or any(i.id == a.id for i in mate.inbox):
            break
    assert any(i.id == a.id and i.source == "intel" for i in mate.inbox) or not cam["alive"]


def test_match_format_swaps_sides_and_ends():
    from r6sim.match import SWAP_AFTER, WIN_ROUNDS, play_match
    m = play_match(L, "gold", "gold", seed=3)
    assert m.winner in ("A", "B")
    assert max(m.score.values()) >= WIN_ROUNDS and 4 <= len(m.rounds) <= 9
    assert all(r["attack"] == "A" for r in m.rounds[:SWAP_AFTER])
    if not m.overtime and len(m.rounds) > SWAP_AFTER:
        assert all(r["attack"] == "B" for r in m.rounds[SWAP_AFTER:])
    # klar besseres Team gewinnt fast immer, egal auf welcher Seite es anfängt
    wins = sum(play_match(L, "diamond", "silver", seed=s).winner == "A" for s in range(4))
    wins += sum(play_match(L, "silver", "diamond", seed=s).winner == "B" for s in range(4))
    assert wins >= 7
