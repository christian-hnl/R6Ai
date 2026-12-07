"""Feines Kampfmodell: Fadenkreuz, Rückstoß, Trefferzonen und Schüsse auf einer feinen Zeitachse."""
import os
import random

from r6brain import Layout
from r6brain.interface import Action
from r6sim import sim as S
from r6sim.aim import BODY_AIM, TRADE_WINDOW, Aim, aim_point, hit_zone, zones
from r6sim.sim import DT, Round

L = Layout.load(os.path.join(os.path.dirname(__file__), "..", "maps", "lagerhaus.json"))


def _rates(acc, cr, bias, dist, n=3000, shots=8, stance="stand", cover=None, seed=1):
    rng = random.Random(seed)
    zs = zones(stance, cover)
    hit = head = 0
    for _ in range(n):
        a = Aim(rng, acc, cr, False, 0.5)
        ax, az = aim_point(zs, bias)
        for k in range(shots):
            dx, dz = a.fire(rng, k * 0.09, dist, acc, 1.0)
            z = hit_zone(zs, ax + dx, az + dz)
            hit += z is not None
            head += z == "head"
    return hit / (n * shots), head / (n * shots)


def test_visible_zones_shrink_with_stance_cover_and_lean():
    def area(zs):
        return sum((x1 - x0) * (z1 - z0) for _, x0, x1, z0, z1 in zs)
    stand = area(zones("stand"))
    assert area(zones("crouch")) < stand and area(zones("prone")) < area(zones("crouch"))
    assert area(zones("stand", "low")) < stand and area(zones("stand", "high")) < area(zones("stand", "low"))
    assert area(zones("stand", None, 1)) < stand
    assert [z[0] for z in zones("stand", "high")][0] == "head"
    # der Zielpunkt liegt immer auf etwas Sichtbarem
    for st in ("stand", "crouch", "prone"):
        for cov in (None, "low", "high"):
            for bias in (BODY_AIM, 0.0, 0.5, 0.9):
                zs = zones(st, cov)
                if zs:
                    assert hit_zone(zs, *aim_point(zs, bias)) is not None, (st, cov, bias)


def test_hit_rate_matches_rank_profiles_at_8m_and_falls_with_distance():
    c_hit, c_head = _rates(0.22, 0.15, 0.0, 8)
    ch_hit, ch_head = _rates(0.36, 0.50, 0.45, 8)
    assert 0.19 <= c_hit <= 0.30 and 0.30 <= ch_hit <= 0.48      # wie die bisherigen Profile (0,22 / 0,36 plus Kopf)
    assert ch_head > 2 * c_head
    near, _ = _rates(0.28, 0.3, 0.0, 3)
    mid, _ = _rates(0.28, 0.3, 0.0, 10)
    far, _ = _rates(0.28, 0.3, 0.0, 25)
    assert near > 1.5 * mid > 2.0 * far


def test_aiming_for_the_head_trades_hits_for_headshots():
    b_hit, b_head = _rates(0.30, 0.35, BODY_AIM, 8)
    h_hit, h_head = _rates(0.30, 0.35, 0.9, 8)
    assert h_head > 2 * b_head and h_hit < b_hit


def test_recoil_lifts_the_crosshair_and_good_players_pull_it_down():
    def climb(acc):
        rng = random.Random(3)
        tot = 0.0
        for _ in range(400):
            a = Aim(rng, acc, 0.3, True)
            z0 = a.ez
            for k in range(15):
                a.fire(rng, k * 0.09, 8, acc, 1.2)
            tot += a.ez - z0
        return tot / 400
    assert climb(0.22) > 2 * climb(0.36) > 0


def test_cover_makes_the_target_harder_to_hit():
    open_hit, _ = _rates(0.30, 0.35, 0.2, 8)
    low_hit, _ = _rates(0.30, 0.35, 0.2, 8, cover="low")
    high_hit, _ = _rates(0.30, 0.35, 0.2, 8, cover="high")
    assert open_hit > low_hit > high_hit


def _duel(react_a, react_d, monkeypatch):
    r = Round(L, "gold", "gold", 2)
    a = next(x for x in r.agents if x.team == "attack")
    d = next(x for x in r.agents if x.team == "defend")
    a.room, a.x, a.y, a.floor = d.room, d.x + 3, d.y, d.floor
    a.hp = d.hp = 1
    for x, y, t in ((a, d, react_a), (d, a, react_d)):
        x.contacts[y.id] = {"react": t, "shots": 0, "expected": False, "seen": 0.0}
        x.holding, x._speed = True, "walk"
    monkeypatch.setattr(S, "hit_zone", lambda zs, x, z, pad=0.0: "torso")
    acts = {x.id: Action() for x in r.agents}
    acts[a.id] = Action(engage=d.id, hold=True)
    acts[d.id] = Action(engage=a.id, hold=True)
    r._combat([x for x in r.agents if x.alive], acts)
    out = lambda x: x.down or not x.alive
    return a, d, out


def test_first_shot_wins_within_one_tick(monkeypatch):
    # beide würden im selben Tick schießen; früher starben dann beide, jetzt gewinnt der Schnellere
    a, d, out = _duel(0.05, 0.05 + TRADE_WINDOW + 0.05, monkeypatch)
    assert out(d) and not out(a)
    assert d.shots_total == 0 and a.shots_total >= 1


def test_trade_only_when_the_bullet_was_already_on_its_way(monkeypatch):
    a, d, out = _duel(0.05, 0.05 + TRADE_WINDOW * 0.5, monkeypatch)
    assert out(d) and out(a)


def test_fire_rate_holds_across_ticks():
    r = Round(L, "gold", "gold", 2)
    a = next(x for x in r.agents if x.team == "attack")
    d = next(x for x in r.agents if x.team == "defend")
    a.room, a.x, a.y, a.floor = d.room, d.x + 3, d.y, d.floor
    d.hp = d.max_hp = 10 ** 6
    a.contacts[d.id] = {"react": 0.0, "shots": 0, "expected": False, "seen": 0.0}
    a.holding, a._speed = True, "walk"
    acts = {x.id: Action() for x in r.agents}
    acts[a.id] = Action(engage=d.id, hold=True)
    gun = a.gun()
    for _ in range(8):
        r._combat([a, d], acts)
        r.t += DT
    assert abs(a.shots_total - gun.rpm / 60 * 8 * DT) <= 1


def test_brain_chooses_head_or_body_per_enemy():
    from r6brain import make_brain, rank_profile
    from r6brain.interface import AgentView, EnemyInfo, Observation
    def share(rank):
        n = 0
        for seed in range(60):
            b = make_brain(L, "defend", 0, rank_profile(rank), seed, 1, None, None, False)
            room = L.sites[0]["rooms"][0]
            b.setup(site_rooms=L.sites[0]["rooms"])
            obs = Observation(t=30.0, time_left=150.0, team="defend", slot=0, me=AgentView(0, room, 100),
                              teammates=[], visible_enemies=[EnemyInfo(7, room, 30.0, "seen", dist=6.0)], heard=[],
                              callouts=[], damaged_by=None, destroyed=set(), reinforced=set(),
                              site_rooms=L.sites[0]["rooms"])
            act = b.act(obs)
            assert act.engage == 7 and act.aim in ("head", "body")
            assert b.act(obs).aim == act.aim          # bleibt für diesen Gegner
            n += act.aim == "head"
        return n / 60
    assert share("champion") > share("copper") + 0.2
