"""Sichtfeld: Bots sehen nur, was vor ihnen liegt; Drehen kostet Zeit; Geräusche lenken den Blick."""
import math
import os

from r6brain import Layout
from r6brain.interface import Action, EnemyInfo
from r6sim.crosshair import Placement
from r6sim.sim import DT, FOV_EDGE, FOV_FULL, TURN_FLICK, Round

L = Layout.load(os.path.join(os.path.dirname(__file__), "..", "maps", "lagerhaus.json"))


class Still:
    """Brain-Ersatz: tut nichts, schaut wohin man es sagt."""
    def __init__(self, brain, face=None):
        self.__dict__["b"] = brain
        self.__dict__["face"] = face

    def __getattr__(self, k):
        return getattr(self.b, k)

    def act(self, obs):
        self.__dict__["obs"] = obs
        return Action(hold=True, still=True, face=self.face)


class _Placed(Placement):
    """Crosshair-Placement mit festem Verhalten: zielt immer (oder nie) auf Durchgänge vor."""
    __slots__ = ("keep",)

    def __init__(self, keep):
        super().__init__()
        self.keep = keep

    def update(self, rng, t, q):
        super().update(rng, t, q)
        self.fix_wall = self.keep


def _duo(seed=3, gap=4.0):
    """Ein Verteidiger und ein Angreifer im selben Raum, gap Meter auseinander auf freier Linie."""
    r = Round(L, "gold", "gold", seed)
    d = next(x for x in r.agents if x.team == "defend")
    a = next(x for x in r.agents if x.team == "attack")
    for x in r.agents:
        x.arrive_at = x.busy_until = 0.0
        if x is not d and x is not a:
            x.alive = False
    room = d.room
    best = None
    cells = r.G.cells[room]
    for p in cells:
        for q in cells:
            if abs(math.dist(p, q) - gap) < 0.6 and r.G.los(p, room, d.floor, q, room, d.floor, r._open(),
                                                            r._bars(), r.D):
                best = (p, q)
                break
        if best:
            break
    assert best, "kein freies Punktepaar im Raum"
    (d.x, d.y), (a.x, a.y) = best
    a.room, a.floor = room, d.floor
    d.brain, a.brain = Still(d.brain), Still(a.brain)
    return r, d, a


def _toward(src, dst):
    return math.atan2(dst.y - src.y, dst.x - src.x)


def test_fov_factor_by_angle():
    r, d, a = _duo()
    base = _toward(d, a)
    d.yaw = base
    assert r._fov(d, a) == 1.0
    d.yaw = base + math.radians(FOV_FULL - 1)
    assert r._fov(d, a) == 1.0
    d.yaw = base + math.radians((FOV_FULL + FOV_EDGE) / 2)
    assert 0.0 < r._fov(d, a) < 1.0
    d.yaw = base + math.radians(FOV_EDGE + 1)
    assert r._fov(d, a) == 0.0
    d.yaw = base + math.pi
    assert r._fov(d, a) == 0.0


def test_enemy_behind_is_not_seen_but_enemy_in_front_is():
    r, d, a = _duo()
    d.yaw = _toward(d, a) + math.pi      # Rücken zum Angreifer
    a.yaw = _toward(a, d) + math.pi      # und der Angreifer schaut auch weg
    for _ in range(40):
        r.step()
    assert a.id not in d.contacts and d.id not in a.contacts
    d.yaw = _toward(d, a)                # jetzt schaut der Verteidiger hin
    for _ in range(40):
        r.step()
        if a.id in d.contacts:
            break
    assert a.id in d.contacts
    assert d.id not in a.contacts or a.hp < a.max_hp   # der andere merkt es erst durch den Treffer


def test_flanked_player_loses_time_turning():
    """Von hinten getroffen: erst umdrehen, dann reagieren. Von vorn getroffen: nur reagieren."""
    out = {}
    for name, back in (("front", 0.0), ("back", math.pi)):
        r, d, a = _duo(seed=5)
        d.hp = d.max_hp = 10 ** 6
        d.yaw = _toward(d, a) + back
        a.yaw = _toward(a, d)
        a.contacts[d.id] = {"react": 0.0, "shots": 0, "expected": False, "seen": 0.0}
        a.holding = True
        a._speed = "walk"
        acts = {x.id: Action() for x in r.agents}
        acts[a.id] = Action(engage=d.id, hold=True)
        r.rng.seed(1)
        d.brain.human.rng.seed(1)
        for _ in range(200):
            r._combat([a, d], acts)
            if a.id in d.contacts:
                break
            r.t += DT
        assert a.id in d.contacts, "nie getroffen"
        out[name] = d.contacts[a.id]["react"] - r.t
        assert abs(d.yaw - _toward(d, a)) < 1e-6      # hat sich zum Schützen gedreht
    assert out["back"] - out["front"] > 0.8 * math.pi / TURN_FLICK - 0.4


def test_action_face_turns_the_view():
    r, d, a = _duo()
    other = next(n for n in L.neighbors(d.room))
    d.brain.__dict__["face"] = other
    a.alive = False
    for _ in range(12):
        r.step()
    wx, wy = r.G.waypoints(d.room, other)[0]
    assert r._off_axis(d, wx, wy) < 10
    # eigener Raum = umsehen: wer nicht auf Durchgänge vorzielt, dreht sich einmal im Kreis. (Ob ein Spieler
    # vorzielt, wird alle paar Sekunden neu gewürfelt; hier festgehalten, sonst hängt der Test am Zufall.)
    d.brain.__dict__["face"] = d.room
    d.xh = _Placed(False)
    seen = set()
    for _ in range(int(2 * math.pi / 2.2 / DT) + 4):
        r.step()
        seen.add(int(math.degrees(d.yaw) // 90))
    assert len(seen) == 4
    # wer vorzielt, checkt stattdessen der Reihe nach die Durchgänge des Raums: der Blick springt von
    # einem zum nächsten und bleibt dazwischen stehen
    d.xh = _Placed(True)
    yaws = []
    for _ in range(int(4.5 / DT)):
        r.step()
        yaws.append(round(d.yaw, 2))
    assert 2 <= len(set(yaws)) < len(yaws) / 2


def test_brain_turns_toward_a_sound():
    from r6brain import make_brain, rank_profile
    from r6brain.interface import AgentView, Observation
    turned = 0
    for seed in range(40):
        b = make_brain(L, "defend", 0, rank_profile("champion"), seed, 1, None, None, False)
        room = L.sites[0]["rooms"][0]
        b.setup(site_rooms=L.sites[0]["rooms"])
        n = L.neighbors(room)[0] if isinstance(L.neighbors(room), list) else next(iter(L.neighbors(room)))
        obs = Observation(t=30.0, time_left=150.0, team="defend", slot=0, me=AgentView(0, room, 100),
                          teammates=[], visible_enemies=[], heard=[EnemyInfo(7, n, 30.0, "heard")], callouts=[],
                          damaged_by=None, destroyed=set(), reinforced=set(), site_rooms=L.sites[0]["rooms"])
        if b.act(obs).face == n:
            turned += 1
    assert turned >= 30
