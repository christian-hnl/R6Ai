"""Wer einen Gegner sieht, schießt auch: kein Waffen-Hin-und-her im Gefecht, eine kurze Verdeckung
setzt die Reaktion nicht neu auf, und ein Gegner mitten im Bild fällt auch auf Distanz bald auf."""
import math
import os
import random

from r6brain import Layout, make_brain, rank_profile
from r6brain.human import HumanModel
from r6brain.interface import Action, AgentView, EnemyInfo, Observation
from r6sim.sim import DT, REACQUIRE, Round

L = Layout.load(os.path.join(os.path.dirname(__file__), "..", "maps", "lagerhaus.json"))
ROOM = L.sites[0]["rooms"][0]


def _brain(rank="champion", seed=4):
    b = make_brain(L, "defend", 0, rank_profile(rank), seed, 1, None, None, False)
    b.setup(site_rooms=L.sites[0]["rooms"])
    return b


def _obs(t, seen=(), **kw):
    return Observation(t=t, time_left=150.0, team="defend", slot=0, me=AgentView(0, ROOM, 100),
                       teammates=[], visible_enemies=list(seen), heard=[], callouts=[], damaged_by=None,
                       destroyed=set(), reinforced=set(), site_rooms=L.sites[0]["rooms"], **kw)


def test_shotgun_does_not_swap_to_an_empty_pistol():
    far = EnemyInfo(7, ROOM, 30.0, "seen", dist=15.0, off=2.0)
    for seed in range(20):
        b = _brain(seed=seed)
        a = Action()
        b._weapon_choice(_obs(30.0, [far], weapon="primary", weapon_class="shotgun", ammo=6, mag=7,
                              primary_ammo=6, secondary_ammo=0), a)
        assert a.weapon != "secondary"


def test_shotgun_swaps_to_a_loaded_pistol_at_range():
    far = EnemyInfo(7, ROOM, 30.0, "seen", dist=15.0, off=2.0)
    swapped = 0
    for seed in range(20):
        a = Action()
        _brain(seed=seed)._weapon_choice(_obs(30.0, [far], weapon="primary", weapon_class="shotgun", ammo=6,
                                              mag=7, primary_ammo=6, secondary_ammo=12), a)
        swapped += a.weapon == "secondary"
    assert swapped >= 15


def test_empty_pistol_is_reloaded_after_the_fight():
    b = _brain()
    a = Action()
    b._weapon_choice(_obs(40.0, [], weapon="secondary", weapon_class="pistol", ammo=0, mag=12,
                          primary_ammo=0, secondary_ammo=0), a)
    assert a.reload and a.weapon is None


def test_pistol_stays_in_hand_while_the_enemy_just_ducked_away():
    b = _brain()
    seen = EnemyInfo(7, ROOM, 30.0, "seen", dist=6.0, off=2.0)
    b._weapon_choice(_obs(30.0, [seen], weapon="secondary", weapon_class="pistol", ammo=12, mag=12,
                          primary_ammo=0, secondary_ammo=12), Action())
    a = Action()
    b._weapon_choice(_obs(31.0, [], weapon="secondary", weapon_class="pistol", ammo=12, mag=12,
                          primary_ammo=0, secondary_ammo=12), a)
    assert a.weapon is None                    # eine Sekunde später: kein Wechsel mitten im Duell
    a = Action()
    b._weapon_choice(_obs(36.0, [], weapon="secondary", weapon_class="pistol", ammo=12, mag=12,
                          primary_ammo=0, secondary_ammo=12), a)
    assert a.weapon == "primary"               # Gefecht vorbei: zurück zur Hauptwaffe


def test_far_enemy_in_center_is_not_capped():
    """Entfernung macht das Bemerken langsamer, deckelt es aber nicht: mitten im Bild auf großer
    Distanz ist die Chance pro Sekunde trotzdem hoch."""
    h = HumanModel(rank_profile("gold"), random.Random(1))
    per_s = 1 - (1 - h.spot_chance(DT, False, True, False, focus=1.0, scale=0.35)) ** (1 / DT)
    assert per_s > 0.6
    assert h.spot_chance(DT, False, True, False, focus=1.0, scale=0.35) < h.spot_chance(DT, False, True, False,
                                                                                        focus=1.0)


class Still:
    def __init__(self, brain):
        self.__dict__["b"] = brain

    def __getattr__(self, k):
        return getattr(self.b, k)

    def act(self, obs):
        return Action(hold=True, still=True)


def _occlusion_round():
    r = Round(L, "gold", "gold", 3)
    d = next(x for x in r.agents if x.team == "defend")
    e = next(x for x in r.agents if x.team == "attack")
    for x in r.agents:
        x.arrive_at = x.busy_until = 0.0
        if x is not d and x is not e:
            x.alive = False
    room = d.room
    cells = r.G.cells[room]
    p, q = next((p, q) for p in cells for q in cells if abs(math.dist(p, q) - 6) < 0.6
                and r.G.los(p, room, d.floor, q, room, d.floor, r._open(), r._bars(), r.D))
    (d.x, d.y), (e.x, e.y) = p, q
    e.room, e.floor = room, d.floor
    d.brain, e.brain = Still(d.brain), Still(e.brain)
    d.yaw = math.atan2(e.y - d.y, e.x - d.x)
    return r, d, e


def test_occlusion_does_not_shorten_a_pending_reaction():
    r, d, e = _occlusion_round()
    d.contacts[e.id] = {"react": r.t + 2.0, "shots": 0, "expected": False, "seen": r.t}
    orig = r._hidden
    r._hidden = lambda a, x: True
    r.step()
    r._hidden = orig
    r.step()
    c = d.contacts[e.id]
    assert c["react"] >= 2.0 - 1e-9 and c["expected"] is False


def test_short_occlusion_keeps_the_contact():
    """Gegner kurz verdeckt (ein Tick ohne Sichtlinie): danach ist er sofort wieder Kontakt, mit kurzem
    Nachziehen statt neuer Reaktionszeit."""
    r, d, e = _occlusion_round()
    d.contacts[e.id] = {"react": 0.0, "shots": 3, "expected": False, "seen": 0.0}
    orig = r._hidden
    r._hidden = lambda a, x: True                # ein Tick lang verdeckt
    r.step()
    assert e.id not in d.contacts and e.id in d.lost
    r._hidden = orig
    r.rng.seed(99)
    r.step()
    assert e.id in d.contacts, "nach kurzer Verdeckung sofort wieder da"
    c = d.contacts[e.id]
    assert c["react"] - r.t <= DT + REACQUIRE + 0.2 and c["shots"] == 3
