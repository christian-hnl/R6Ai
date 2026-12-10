"""Sichtbare Gegner gehen vor: Bots schauen einen Gegner an, den sie sehen, statt an ihm vorbei
(Geräusch, Gedächtnis, Laufrichtung), und bemerken einen Gegner mitten im Bild schnell."""
import math
import os
import random

from r6brain import Layout, make_brain, rank_profile
from r6brain.human import HumanModel
from r6brain.interface import Action, AgentView, EnemyInfo, Observation
from r6sim.sim import DT, Round

L = Layout.load(os.path.join(os.path.dirname(__file__), "..", "maps", "lagerhaus.json"))


class Fixed:
    """Brain-Ersatz: gibt immer dieselbe Aktion zurück."""
    def __init__(self, brain, act):
        self.__dict__["b"] = brain
        self.__dict__["a"] = act

    def __getattr__(self, k):
        return getattr(self.b, k)

    def act(self, obs):
        return self.a


def _duo(seed=3, gap=6.0):
    r = Round(L, "gold", "gold", seed)
    d = next(x for x in r.agents if x.team == "defend")
    a = next(x for x in r.agents if x.team == "attack")
    for x in r.agents:
        x.arrive_at = x.busy_until = 0.0
        if x is not d and x is not a:
            x.alive = False
    room = d.room
    cells = r.G.cells[room]
    best = next(((p, q) for p in cells for q in cells if abs(math.dist(p, q) - gap) < 0.6
                 and r.G.los(p, room, d.floor, q, room, d.floor, r._open(), r._bars(), r.D)), None)
    assert best
    (d.x, d.y), (a.x, a.y) = best
    a.room, a.floor = room, d.floor
    return r, d, a


def _toward(src, dst):
    return math.atan2(dst.y - src.y, dst.x - src.x)


def test_enemy_in_center_is_spotted_faster_than_from_the_corner():
    h = HumanModel(rank_profile("gold"), random.Random(1))
    edge = h.spot_chance(DT, False, False, False, focus=0.0)
    mid = h.spot_chance(DT, False, False, False, focus=1.0)
    assert mid > 2.5 * edge
    # Deckung und Liegen machen es weiter schwerer, auch mitten im Bild
    assert h.spot_chance(DT, False, False, False, "high", "prone", focus=1.0) < mid


def test_visible_enemy_wins_over_sound_direction():
    """Kontakt da, Brain will aber (z. B. wegen eines Geräuschs) in einen Nachbarraum schauen und nennt
    kein Ziel: der Blick geht trotzdem auf den sichtbaren Gegner, nicht an ihm vorbei."""
    r, d, a = _duo()
    other = L.neighbors(d.room)[0]
    d.yaw = _toward(d, a) + 1.2                      # schaut 70 Grad daneben
    d.contacts[a.id] = {"react": 0.0, "shots": 0, "expected": False, "seen": 0.0}
    act = Action(hold=True, still=True, face=other, watch=other)
    for _ in range(6):
        r._aim_yaw(d, act, d.x, d.y)
    assert r._off_axis(d, a.x, a.y) < 10


def test_brain_engages_the_enemy_in_front_not_the_one_behind():
    b = make_brain(L, "defend", 0, rank_profile("gold"), 4, 1, None, None, False)
    room = L.sites[0]["rooms"][0]
    b.setup(site_rooms=L.sites[0]["rooms"])
    front = EnemyInfo(7, room, 30.0, "seen", dist=4.0, off=3.0)
    behind = EnemyInfo(8, room, 30.0, "seen", dist=3.0, off=150.0)
    obs = Observation(t=30.0, time_left=150.0, team="defend", slot=0, me=AgentView(0, room, 100),
                      teammates=[], visible_enemies=[behind, front], heard=[], callouts=[],
                      damaged_by=None, destroyed=set(), reinforced=set(), site_rooms=L.sites[0]["rooms"])
    assert b.act(obs).engage == 7


def test_bots_rarely_stare_past_a_visible_enemy():
    """Ganze Runden: wer einen Gegner frei vor sich hat (unter 20 Grad, unter 15 m), bemerkt ihn bald
    (Summe der Zeit je Paar und Runde unter 5 s);
    und wer Gegner bemerkt hat, schaut fast nie mehr als 45 Grad an allen vorbei."""
    from r6sim.sim import EYE
    stare, contact, away = {}, 0, 0
    orig = Round._aim_yaw

    def hook(self, ag, act, px, py):
        nonlocal contact, away
        orig(self, ag, act, px, py)
        if ag.down or ag.observing or ag.transit:
            return
        live = [c for c in ag.contacts if self.agents[c].alive]
        if live and not (act.plant or act.defuse):
            contact += 1
            if min(self._off_axis(ag, self.agents[c].x, self.agents[c].y) for c in live) > 45:
                away += 1
        for e in self.enemies(ag):
            if not e.alive or e.id in ag.contacts or self.t < e.arrive_at or self.t < ag.blinded_until \
                    or e.room in self.smoke or self._hidden(ag, e) or not self._los(ag.room, e.room):
                continue
            if self.L.rooms[ag.room].outside != self.L.rooms[e.room].outside and \
                    math.dist((ag.x, ag.y), (e.x, e.y)) > 10:
                # von drinnen nach draußen (oder umgekehrt) auf Distanz sieht man absichtlich schlecht
                # (Hell/Dunkel, kleine Fensteröffnung): seit Halter tiefer im Raum stehen, kommt das öfter vor
                continue
            if self._off_axis(ag, e.x, e.y) < 20 and math.dist((ag.x, ag.y), (e.x, e.y)) < 15 and self.G.los(
                    (ag.x, ag.y), ag.room, ag.floor, (e.x, e.y), e.room, e.floor, self._open(), self._bars(),
                    self.D, EYE.get(ag.stance, 1.6), EYE.get(e.stance, 1.6)):
                k = (self.seed_id, ag.id, e.id)
                stare[k] = stare.get(k, 0.0) + DT

    Round._aim_yaw = hook
    try:
        for s in range(6):
            r = Round(L, "gold", "gold", 1000 + s)
            r.seed_id = s
            r.run()
    finally:
        Round._aim_yaw = orig
    assert contact > 100
    assert away / contact < 0.02
    assert max(stare.values(), default=0.0) < 5.0
