"""Gadgets der Verteidiger gegen den harten Durchbruch (Störsender, Strom), EMP und Fallen."""
import os

from r6brain import Layout
from r6brain.interface import Action
from r6sim.sim import DEVICE_DEFEND, EMP_TIME, SHOCK_DMG, STUN_TIME, TRAP_DMG, Round

MAPS = {m: Layout.load(os.path.join(os.path.dirname(__file__), "..", "maps", m + ".json"))
        for m in ("lagerhaus", "chalet_approx")}
CH = MAPS["chalet_approx"]


def _round_with(typ, rank="champion", seeds=range(40)):
    """Runde, in der ein Gerät dieser Art an einer verstärkten Wand (Abwehr) bzw. einem Durchgang (Falle) sitzt."""
    for seed in seeds:
        r = Round(CH, rank, rank, seed)
        for dev in r.devices:
            if dev["type"] == typ and (typ in ("trap", "stun_trap") or dev["link"] in r.reinforced):
                return r, dev
    raise AssertionError("kein passendes Gerät gefunden: " + typ)


def _attacker_at(r, dev, **gadgets):
    a = next(x for x in r.agents if x.team == "attack")
    other = dev["link"][1] if dev["link"][0] == dev["room"] else dev["link"][0]
    a.room, a.floor = other, CH.rooms[other].floor
    a.x, a.y = r.G.nearest_cell(other, r.G.waypoints(other, dev["room"])[0])
    a.arrive_at = a.busy_until = 0.0
    a.gadgets.update(gadgets)
    return a, other


def test_loadouts_have_devices_and_they_get_placed_in_prep():
    r = Round(CH, "champion", "champion", 3)
    for d in (x for x in r.agents if x.team == "defend"):
        if d.slot in DEVICE_DEFEND:
            assert DEVICE_DEFEND[d.slot][0] in Round._loadout("defend", d.slot, d.brain.pers)
    assert any(x.gadgets.get("emp") for x in r.agents if x.team == "attack")
    kinds = set()
    for seed in range(8):
        r = Round(CH, "champion", "champion", seed)
        kinds |= {d["type"] for d in r.devices}
        assert all(not CH.rooms[d["room"]].outside for d in r.devices)
    assert kinds >= {"jammer", "shock", "trap", "stun_trap"}
    assert kinds <= {"jammer", "shock", "trap", "stun_trap", "alarm"}


def test_jammer_blocks_hard_breach_and_keeps_the_charge():
    r, dev = _round_with("jammer")
    a, outer = _attacker_at(r, dev, hard_breach=1)
    link = CH.links[dev["link"]]
    r._try_breach(a, link, dev["room"])
    assert a.breaching is None and a.gadgets["hard_breach"] == 1
    assert dev["link"] not in r.destroyed
    assert dev["link"] in r._denied()                      # das Team weiß es jetzt
    assert any(e["type"] == "breach_denied" and e["how"] == "jammer" for e in r.events)


def test_shock_wire_destroys_the_charge_and_hurts():
    r, dev = _round_with("shock")
    a, outer = _attacker_at(r, dev, hard_breach=1)
    hp = a.hp
    r._try_breach(a, CH.links[dev["link"]], dev["room"])
    assert a.breaching is None and a.gadgets["hard_breach"] == 0 and a.hp == hp - SHOCK_DMG


def test_emp_disables_devices_for_a_while_then_breach_works():
    r, dev = _round_with("jammer")
    a, outer = _attacker_at(r, dev, hard_breach=1, emp=1)
    link = CH.links[dev["link"]]
    r._try_breach(a, link, dev["room"])
    assert dev["link"] in r._denied()
    a.busy_until = r.t
    r._use_gadget(a, {"type": "emp", "room": dev["room"]})
    assert a.gadgets["emp"] == 0 and dev["alive"] and dev["off_until"] == r.t + EMP_TIME
    assert dev["link"] not in r._denied()
    r._try_breach(a, link, dev["room"])
    assert a.breaching == dev["link"] and a.gadgets["hard_breach"] == 0
    # nach Ablauf wirkt das Gerät wieder
    r.t += EMP_TIME + 1
    assert r._device_at(dev["link"], ("jammer",)) is dev


def _cross(r, a, dev, outer):
    act = Action(move_to=dev["room"], path=[outer, dev["room"]], speed="walk")
    for _ in range(80):
        r._move(a, act)
        r.t += 0.25
        if not dev["alive"]:
            return


def test_trap_hurts_who_misses_it_and_can_be_shot_by_who_sees_it():
    hit = shot = 0
    for seed in range(60):
        try:
            r, dev = _round_with("trap", seeds=[seed])
        except AssertionError:
            continue
        if CH.links[dev["link"]].kind != "door":
            continue
        r.barricades.pop(dev["link"], None)
        a, outer = _attacker_at(r, dev)
        hp = a.hp
        _cross(r, a, dev, outer)
        assert not dev["alive"]
        if any(e["type"] == "trap" and e["id"] == dev["id"] for e in r.events):
            hit += 1
            ev = [e for e in r.events if e["type"] in ("trap", "device_destroyed")]
            assert a.hp == hp - TRAP_DMG or a.down or not a.alive, (seed, dev, ev, hp, a.hp)
        else:
            shot += 1
            assert a.hp == hp
            assert any(e["type"] == "device_destroyed" and e["id"] == dev["id"] for e in r.events)
    assert hit >= 2 and shot >= 2


def test_stun_trap_blinds_and_known_traps_are_almost_always_cleared():
    r, dev = _round_with("stun_trap", rank="copper")
    r.barricades.pop(dev["link"], None)
    a, outer = _attacker_at(r, dev)
    a.brain.p = a.brain.p.__class__(**{**a.brain.p.__dict__, "spot": 0.0})
    a._speed = "sprint"
    import random
    for s in range(50):
        r.rng = random.Random(s)
        if r.rng.random() >= 0.1 * 0.6:      # dieser Seed übersieht die Falle
            r.rng = random.Random(s)
            break
    assert r._trap(a, CH.links[dev["link"]])
    assert a.blinded_until >= r.t + STUN_TIME - 1e-6
    # von der Drohne gesehen: fast immer weggeschossen
    cleared = 0
    for s in range(40):
        dev["alive"] = True
        r.dev_known.add(dev["id"])
        r.rng = random.Random(s)
        n = len(r.events)
        r._trap(a, CH.links[dev["link"]])
        cleared += r.events[-1]["type"] == "device_destroyed" and len(r.events) > n
    assert cleared >= 15


def _hard_wall_setup(slot, seed=5):
    from r6brain import make_brain, rank_profile
    b = make_brain(CH, "attack", slot, rank_profile("champion"), seed, 1, None, None, False)
    site = CH.sites[0]["rooms"]
    b.setup(intel=[], site_rooms=site)
    b.lone, b.strat, b.hw_play = False, "default", True
    b.executed = True
    b.go_time = 0.0
    return b, site


def _obs(b, site, room, slot, reinforced, denied, gadgets, mates):
    from r6brain.interface import AgentView, Observation
    return Observation(t=60.0, time_left=120.0, team="attack", slot=slot, me=AgentView(5 + slot, room, 100, slot=slot),
                       teammates=[AgentView(5 + s, r, 100, slot=s) for s, r in mates], visible_enemies=[], heard=[],
                       callouts=[], damaged_by=None, destroyed=set(), reinforced=reinforced, site_rooms=site,
                       gadgets=gadgets, denied=denied)


def test_hard_breach_is_team_play_breacher_waits_emp_player_clears_the_wall():
    b2, site = _hard_wall_setup(2)
    walls = {l.key for s in site for l in CH.adj[s] if l.kind == "soft_wall" and CH.other(l, s) not in site}
    o = _obs(b2, site, "x", 2, walls, set(), {"hard_breach": 2}, [])
    outer, sr, key = b2._hard_wall(o)
    assert key in walls and sr in site
    # an der Wand, nichts im Weg: genau diese Wand öffnen (nicht die Tür daneben)
    act = b2.act(_obs(b2, site, outer, 2, walls, set(), {"hard_breach": 2}, [(3, outer)]))
    assert act.via == key and act.path == [outer, sr]
    # Abwehr bekannt und ein EMP-Spieler lebt: an der Wand warten
    act = b2.act(_obs(b2, site, outer, 2, walls, {key}, {"hard_breach": 2}, [(3, outer)]))
    assert act.hold and "EMP" in act.note and act.via is None
    # der EMP-Spieler daneben wirft das EMP in den Site-Raum hinter der Wand
    b3, _ = _hard_wall_setup(3)
    thrown = 0
    for _ in range(10):
        b3.next_gadget_t = 0.0
        act = b3.act(_obs(b3, site, outer, 3, walls, {key}, {"emp": 2}, [(2, outer)]))
        thrown += bool(act.gadget and act.gadget == {"type": "emp", "room": sr})
    assert thrown >= 7
    # ohne EMP-Spieler gibt der Breacher diese Wand auf und nimmt die nächste oder einen anderen Weg
    b2b, _ = _hard_wall_setup(2, seed=6)
    act = b2b.act(_obs(b2b, site, outer, 2, walls, {key}, {"hard_breach": 2}, []))
    assert key in b2b.hw_given_up and act.via != key
