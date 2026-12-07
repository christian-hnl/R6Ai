"""Standard-Ausrüstung, die jeder Spieler hat: Wurfladung, Richtmine, Annäherungsmelder, Panzerkamera, Nahkampf."""
import math
import os

from r6brain import Layout
from r6brain.interface import Action, EnemyInfo
from r6brain.personality import ATTACK_GADGETS, DEFEND_GADGETS
from r6sim.sim import (ARMOR_CAM_SHOT, C4_DELAY, C4_FULL, C4_REACH, DEVICE_TIME, DT, EMP_TIME, GADGET_COUNT,
                       MELEE_RANGE, MELEE_TIME, MINE_ARM, Round)

CH = Layout.load(os.path.join(os.path.dirname(__file__), "..", "maps", "chalet_approx.json"))


def _put(r, a, room, at=None):
    a.room, a.floor = room, CH.rooms[room].floor
    a.x, a.y = at or r.G.nearest_cell(room, (CH.rooms[room].x, CH.rooms[room].y))
    a.arrive_at = a.busy_until = 0.0
    a.at_spawn = False
    a.transit = None
    return a


def _pair(r):
    """Ein Verteidiger und ein Angreifer in zwei benachbarten Innenräumen mit Tür dazwischen."""
    d = next(x for x in r.agents if x.team == "defend")
    a = next(x for x in r.agents if x.team == "attack")
    for l in CH.adj[d.room]:
        o = CH.other(l, d.room)
        if l.kind == "door" and not CH.rooms[o].outside:
            return d, _put(r, a, o), l
    raise AssertionError("kein Nachbarraum mit Tür")


def _luck(r, value):
    """Zufall festnageln: 0.0 = jede Chance tritt ein, 0.99 = keine."""
    r.rng.random = lambda: value


def test_everyone_carries_one_secondary_gadget():
    assert abs(sum(ATTACK_GADGETS.values()) - 1) < 1e-9 and abs(sum(DEFEND_GADGETS.values()) - 1) < 1e-9
    seen_a, seen_d = set(), set()
    for seed in range(30):
        r = Round(CH, "gold", "gold", seed)
        for x in r.agents:
            fav = x.brain.pers.fav_attack if x.team == "attack" else x.brain.pers.fav_defend
            (seen_a if x.team == "attack" else seen_d).add(fav)
            assert Round._loadout(x.team, x.slot, x.brain.pers)[fav] == GADGET_COUNT.get(fav, 2)
    assert seen_a == set(ATTACK_GADGETS) and seen_d == set(DEFEND_GADGETS)


def test_c4_kills_close_spares_far_and_needs_its_thrower():
    for where, dead in ((0.0, True), (C4_REACH + 0.5, False)):
        r = Round(CH, "champion", "champion", 3)
        d, a, link = _pair(r)
        d.gadgets["c4"] = 1
        r._use_gadget(d, {"type": "c4", "room": a.room})
        assert d.gadgets["c4"] == 0 and d.fire_ready > r.t
        r._c4_at[d.id] = (a.x + where, a.y)
        _luck(r, 0.99)                       # niemand weicht aus
        r.t += C4_DELAY + 0.01
        r._effects()
        assert any(e["type"] == "blast" and e["kind"] == "c4" for e in r.events)
        assert a.alive is not dead
        if dead:
            assert any(e["type"] == "kill" and e["weapon"] == "c4" and e["victim"] == a.id for e in r.events)
    # der Werfer fällt, bevor er zündet: nichts passiert
    r = Round(CH, "champion", "champion", 3)
    d, a, link = _pair(r)
    d.gadgets["c4"] = 1
    r._use_gadget(d, {"type": "c4", "room": a.room})
    d.alive = False
    r.t += C4_DELAY + 0.01
    r._effects()
    assert a.alive and not any(e["type"] == "blast" for e in r.events)
    # nicht weiter als in den Nachbarraum
    r = Round(CH, "champion", "champion", 3)
    d, a, link = _pair(r)
    d.gadgets["c4"] = 1
    far = next(n for n in CH.rooms if n != d.room and n not in CH.neighbors(d.room))
    r._use_gadget(d, {"type": "c4", "room": far})
    assert d.gadgets["c4"] == 1


def test_c4_damage_falls_off_and_dodging_helps():
    r = Round(CH, "champion", "champion", 3)
    d, a, link = _pair(r)
    hp = a.hp
    d.gadgets["c4"] = 2
    r._use_gadget(d, {"type": "c4", "room": a.room})
    r._c4_at[d.id] = (a.x + (C4_FULL + C4_REACH) / 2, a.y)
    _luck(r, 0.99)
    r.t += C4_DELAY + 0.01
    r._effects()
    assert a.alive and 0 < hp - a.hp < 100            # halbe Strecke: angeschlagen, nicht tot
    a.hp = hp
    r._use_gadget(d, {"type": "c4", "room": a.room})
    r._c4_at[d.id] = (a.x + C4_REACH - 2.0, a.y)
    _luck(r, 0.0)                                     # hört das Piepen und springt weg
    r.t += C4_DELAY + 0.01
    r._effects()
    assert a.hp == hp


def test_claymore_arms_trips_on_defenders_only_and_can_be_spotted():
    r = Round(CH, "champion", "champion", 3)
    d, a, link = _pair(r)
    r.t = 20.0
    a.gadgets["claymore"] = 2
    r._use_gadget(a, {"type": "claymore", "room": d.room})
    mine = r.devices[-1]
    assert mine["type"] == "claymore" and mine["team"] == "attack" and mine["link"] == link.key
    assert a.gadgets["claymore"] == 1 and a.busy_until == r.t + DEVICE_TIME
    r._use_gadget(a, {"type": "claymore", "room": d.room})       # an derselben Tür liegt schon eine
    assert a.gadgets["claymore"] == 1
    _luck(r, 0.99)                                               # Laser nicht bemerkt
    assert not r._mine_trip(d, link)                             # noch nicht scharf
    r.t += DEVICE_TIME + MINE_ARM + 0.01
    assert not r._mine_trip(a, link)                             # eigene Seite löst nicht aus
    r._emp(a, a.room)                                            # eigenes EMP legt sie nicht lahm
    assert mine["off_until"] < r.t
    hp = d.hp
    assert r._mine_trip(d, link)
    assert not mine["alive"] and (d.hp < hp or d.down or not d.alive)
    assert any(e["type"] == "trap" and e["kind"] == "claymore" and e["victim"] == d.id for e in r.events)
    assert any(i.id == d.id for i in a.heard)                    # der Besitzer weiß, dass jemand kam
    # bemerkt: wegschießen statt reinlaufen
    r = Round(CH, "champion", "champion", 3)
    d, a, link = _pair(r)
    r.t = 20.0
    a.gadgets["claymore"] = 1
    r._use_gadget(a, {"type": "claymore", "room": d.room})
    r.t += DEVICE_TIME + MINE_ARM + 0.01
    _luck(r, 0.0)
    hp = d.hp
    assert r._mine_trip(d, link) and d.hp == hp and not r.devices[-1]["alive"]
    assert any(e["type"] == "device_destroyed" and e["kind"] == "claymore" for e in r.events)


def _round_with_alarm():
    for seed in range(60):
        r = Round(CH, "champion", "champion", seed)
        dev = next((x for x in r.devices if x["type"] == "alarm"), None)
        if dev:
            return r, dev
    raise AssertionError("kein Annäherungsmelder gefunden")


def test_proximity_alarm_warns_defenders_or_gets_shot():
    r, dev = _round_with_alarm()
    assert dev["link"] in CH.links and not CH.rooms[dev["room"]].outside
    link = CH.links[dev["link"]]
    other = CH.other(link, dev["room"])
    a = _put(r, next(x for x in r.agents if x.team == "attack"), other)
    r.t = 20.0
    for x in r.agents:
        x.heard.clear()
    _luck(r, 0.99)                                               # übersehen: er piept
    assert not r._alarm(a, link, dev["room"])
    assert dev["alive"] and dev["id"] in r.dev_known
    assert any(e["type"] == "alarm" and e["victim"] == a.id for e in r.events)
    near = r._hear(dev["room"], 3)
    warned = [x for x in r.agents if x.team == "defend" and x.alive and x.room in near]
    assert warned and all(any(i.id == a.id and i.room == dev["room"] for i in x.heard) for x in warned)
    r2, dev2 = _round_with_alarm()
    a2 = _put(r2, next(x for x in r2.agents if x.team == "attack"), other)
    r2.t = 20.0
    _luck(r2, 0.0)                                               # gesehen: wegschießen, kein Alarm
    assert r2._alarm(a2, CH.links[dev2["link"]], dev2["room"]) and not dev2["alive"]
    assert not any(e["type"] == "alarm" for e in r2.events)


def _round_with_armor_cam():
    for seed in range(80):
        r = Round(CH, "champion", "champion", seed)
        cam = next((c for c in r.cams if c["armored"]), None)
        if cam:
            return r, cam
    raise AssertionError("keine Panzerkamera gefunden")


def _watch(r, cam, steps=240):
    for c in r.cams:
        c["alive"] = c is cam
    a = _put(r, next(x for x in r.agents if x.team == "attack"), cam["room"])
    a.ammo[a.hand] = 0                       # kann die Kamera nicht abschießen
    for x in r.agents:
        if x.team == "attack" and x is not a:
            x.at_spawn = True
    obs = next(x for x in r.agents if x.team == "defend")
    obs.observing = True
    r.t = 20.0
    n0 = len(r.events)
    for _ in range(steps):
        r.t += DT
        r._cams_step()
    return [e for e in r.events[n0:] if e["type"] == "cam_spot"]


def test_armored_camera_looks_out_sees_through_smoke_and_emp_blinds_it():
    r, cam = _round_with_armor_cam()
    assert cam["at"] != cam["room"] and cam["room"] in CH.neighbors(cam["at"])
    assert ARMOR_CAM_SHOT < 0.22 / 3
    assert any(e["type"] == "device" and e["kind"] == "armor_cam" for e in r.events)
    r.smoke[cam["room"]] = 1e9
    assert _watch(r, cam)                                        # sieht durch Rauch
    r, cam = _round_with_armor_cam()
    cam["armored"] = False
    r.smoke[cam["room"]] = 1e9
    assert not _watch(r, cam)                                    # eine normale Kamera nicht
    r, cam = _round_with_armor_cam()
    a = next(x for x in r.agents if x.team == "attack")
    r.t = 20.0
    r._emp(a, cam["at"])
    assert cam["off_until"] == r.t + EMP_TIME
    assert not _watch(r, cam, steps=int(EMP_TIME / DT) - 90)     # während des EMP kein Bild


def _duel(r, dist):
    d, a, link = _pair(r)
    _put(r, d, a.room, (a.x + dist, a.y))
    r.t = 20.0
    a.ammo[a.hand] = 0
    a.contacts[d.id] = {"react": r.t, "shots": 0, "expected": False, "seen": r.t}
    acts = {x.id: Action() for x in r.agents}
    acts[a.id] = Action(engage=d.id, melee=d.id)
    alive = [x for x in r.agents if x.alive]
    for _ in range(int(MELEE_TIME / DT) + 2):
        r._combat(alive, acts)
        r.t += DT
    return a, d


def test_melee_kills_at_arms_length_even_with_an_empty_gun():
    a, d = _duel(Round(CH, "champion", "champion", 3), MELEE_RANGE - 0.4)
    assert not d.alive
    r = Round(CH, "champion", "champion", 3)
    a, d = _duel(r, MELEE_RANGE + 1.0)
    assert d.alive
    assert not any(e["type"] == "kill" and e.get("weapon") == "melee" for e in r.events)


def test_bots_use_the_new_gadgets_in_real_rounds():
    seen = {"c4": 0, "claymore": 0, "alarm": 0, "armor_cam": 0}
    kills = 0
    for seed in range(24):
        r = Round(CH, "gold", "gold", 500 + seed, record=True)
        r.run()
        for e in r.events:
            if e["type"] == "gadget" and e["gadget"] == "c4":
                seen["c4"] += 1
            elif e["type"] == "device" and e["kind"] in seen:
                seen[e["kind"]] += 1
            elif e["type"] == "kill" and e.get("weapon") == "c4":
                kills += 1
    assert all(seen.values()), seen
    assert kills <= 0.6 * seen["c4"]             # eine Wurfladung ist kein sicherer Kill


def test_suppressor_is_heard_less_far_and_hides_the_hit_direction():
    from r6sim.weapons import SUPPRESSOR_BLIND, SUPPRESSOR_LOUD, WEAPONS, suppressed_for
    assert suppressed_for("smg", 0.9) and not suppressed_for("smg", 0.3) and not suppressed_for("shotgun", 0.9)
    n = tot = 0
    for seed in range(20):
        r = Round(CH, "gold", "gold", seed)
        for x in r.agents:
            tot += 1
            n += x.suppressed
            assert x.suppressed == suppressed_for(WEAPONS[x.weapon].klass, x.brain.pers.sneaky)
    assert 0.15 < n / tot < 0.5
    r = Round(CH, "champion", "champion", 3)
    d, a, link = _pair(r)
    a.suppressed = True
    assert Round._shot_loud(a) == SUPPRESSOR_LOUD < 2
    a.hand = "secondary"
    assert Round._shot_loud(a) == 2                              # die Pistole hat keinen
    a.hand = "primary"
    # von hinten getroffen: mit Schalldämpfer findet das Opfer den Schützen später
    react = {}
    for supp in (False, True):
        r = Round(CH, "champion", "champion", 3)
        d, a, link = _pair(r)
        _put(r, d, a.room, (a.x + 3.0, a.y))
        d.yaw = 0.0                                              # schaut weg vom Schützen
        d.contacts.clear()
        a.suppressed = supp
        r.t = 20.0
        d.brain.human.reaction_time = lambda: 0.2
        r.G.los = lambda *k, **kw: True
        r._hit(a, d, "hit", a.gun(), 3.0, 0.1, False, r.t, {})
        react[supp] = d.contacts[a.id]["react"]
        assert d.contacts[a.id]["flick"] > 3.0                   # der Schwenk selbst bleibt gleich groß
    assert abs(react[True] - react[False] - SUPPRESSOR_BLIND) < 1e-9
