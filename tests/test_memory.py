"""Gedächtnis und Geräusche: Bots merken sich, was sie wissen, und richten sich nach dem, was sie hören."""
import os

from r6brain import Layout, make_brain, rank_profile
from r6brain.interface import AgentView, EnemyInfo, Observation
from r6brain.memory import Memory, is_entry, precision
from r6sim.sim import LISTEN, LISTEN_STILL, Round, simulate_round

L = Layout.load(os.path.join(os.path.dirname(__file__), "..", "maps", "lagerhaus.json"))
SITE = L.sites[0]["rooms"]


def _obs(room, t, team="defend", heard=(), seen=(), **kw):
    return Observation(t=t, time_left=180.0 - t, team=team, slot=0, me=AgentView(0, room, 100), teammates=[],
                       visible_enemies=list(seen), heard=list(heard), callouts=[], damaged_by=None,
                       destroyed=set(), reinforced=set(), site_rooms=SITE, **kw)


def _brain(rank, seed=1, team="defend"):
    b = make_brain(L, team, 0, rank_profile(rank), seed, 1, None, None, False)
    b.setup(site_rooms=SITE)
    return b


def test_threat_fades_and_spreads_to_neighbours():
    m = Memory(L, memory_s=15, sound=0.6)
    m.note(EnemyInfo(7, "kueche", 10.0, "seen"))
    now = m.threat(10.0)
    assert now["kueche"] > 0.95 and now.get("flur_eg", 0.0) < 0.05
    later = m.threat(20.0)
    assert later["kueche"] < 0.5 * now["kueche"]                 # verblasst
    assert later["flur_eg"] > 0.05                               # er kann weitergegangen sein
    assert "lager" not in later                                  # aber nicht durch den ganzen Bau
    m.forget(10.0 + 15 * 2.5 + 1)
    assert not m.tracks


def test_checked_room_counts_as_clean_and_dead_enemies_are_dropped():
    m = Memory(L, memory_s=15, sound=0.6)
    m.note(EnemyInfo(7, "kueche", 10.0, "seen"))
    m.note(EnemyInfo(8, "buero", 10.0, "heard", kind="step"))
    before = m.threat(14.0)["kueche"]
    m.look("kueche", 11.0)
    assert m.threat(14.0)["kueche"] == before            # ein Schritt durch die Tür reicht nicht
    m.look("kueche", 13.5)                               # 2,5 s umgesehen: leer
    assert m.threat(14.0)["kueche"] < 0.3 * before
    assert m.hottest(14.0) == "buero"
    m.drop(8)
    assert "buero" not in m.threat(14.0) and not m.sounds


def test_low_ranks_forget_sooner():
    lo, hi = _brain("copper"), _brain("champion")
    for b in (lo, hi):
        b.act(_obs(SITE[0], 10.0, seen=[EnemyInfo(7, L.neighbors(SITE[0])[0], 10.0, "seen", dist=6.0)]))
        b.act(_obs(SITE[0], 30.0))
    assert not lo.mem.tracks and 7 in hi.mem.tracks
    assert 7 not in lo.known


def test_sound_kinds_have_precision_and_entry_flag():
    assert precision("breach") > precision("step") > 0
    assert is_entry("breach") and is_entry("barricade") and not is_entry("step")


def test_weak_players_mislocate_steps_but_not_explosions():
    room = "flur_eg"
    wrong = {}
    for rank in ("copper", "champion"):
        n = 0
        for seed in range(300):
            b = _brain(rank, seed)
            b.act(_obs(room, 20.0, heard=[EnemyInfo(7, "kueche", 20.0, "heard", kind="step")]))
            n += b.known[7].room != "kueche"
            assert b.known[7].room != room                       # nie in den eigenen Raum verlegt
        wrong[rank] = n
    assert wrong["copper"] > 3 * max(1, wrong["champion"])
    for seed in range(60):
        b = _brain("copper", seed)
        b.act(_obs(room, 20.0, heard=[EnemyInfo(7, "kueche", 20.0, "heard", kind="alarm")]))
        assert b.known[7].room == "kueche"


def test_preaim_follows_remembered_sound_after_known_expired():
    """Gold merkt sich Positionen ~14 s ("known"); das Gedächtnis zieht den Blick auch danach noch dorthin."""
    hits = other = 0
    for seed in range(60):
        b = _brain("gold", seed)
        room = "flur_eg"
        b.act(_obs(room, 20.0, heard=[EnemyInfo(7, "buero", 20.0, "heard", kind="breach")]))
        t = 20.0 + b.p.memory_s + 2.0
        b.act(_obs(room, t))
        assert 7 not in b.known and 7 in b.mem.tracks
        w = b._watch(_obs(room, t))
        hits += w == "buero"
        other += w != "buero"
    assert hits > 1.4 * other


def test_located_direction_is_kept_for_a_while():
    """Die Ortung springt nicht von Tick zu Tick: sonst gäbe es eine Flut falscher Ansagen."""
    for seed in range(40):
        b = _brain("copper", seed)
        rooms = set()
        for i in range(8):
            t = 20.0 + 0.25 * i
            b.act(_obs("flur_eg", t, heard=[EnemyInfo(7, "kueche", t, "heard", kind="step")]))
            rooms.add(b.known[7].room)
        assert len(rooms) == 1
        assert len(b.pending_callouts) <= 1


def test_own_shots_leave_no_foreign_trace():
    b = _brain("champion")
    key = L.link("lobby", "kueche").key
    b.act(_obs("kueche", 20.0, opened=set(), ammo=30))
    b.act(_obs("kueche", 20.25, opened={key}, ammo=27))      # selbst durch die Wand geschossen
    assert not b.mem.marks


def test_killfeed_clears_memory():
    b = _brain("champion")
    b.act(_obs("flur_eg", 20.0, heard=[EnemyInfo(7, "kueche", 20.0, "heard", kind="shot")]))
    assert 7 in b.known
    b.act(_obs("flur_eg", 21.0, dead_enemies={7}))
    assert 7 not in b.known and 7 not in b.mem.tracks


def test_new_hole_next_door_is_remembered():
    b = _brain("champion")
    key = L.link("lobby", "kueche").key
    b.act(_obs("kueche", 20.0, opened=set()))
    b.act(_obs("kueche", 21.0, opened={key}))
    assert b.mem.threat(21.0).get("lobby", 0.0) > 0.2


def test_good_players_stop_and_listen_more_often():
    """Unterwegs Schritte nebenan gehört: gute Spieler bleiben stehen und zielen vor oder schleichen."""
    react = {}
    for rank in ("copper", "champion"):
        n = 0
        for seed in range(200):
            b = _brain(rank, seed)
            b.role, b.goal, b.next_shift, b.roam_opts = "roam", "garage", 999.0, ["garage"]
            a = b.act(_obs("flur_eg", 20.0, heard=[EnemyInfo(7, "kueche", 20.0, "heard", kind="step")]))
            if b.listen[0] == "hold":
                assert a.hold and a.still and a.watch == b.listen[2] and "lauscht" in a.note
            n += b.listen[0] is not None
        react[rank] = n
    assert react["champion"] > 2 * react["copper"] and react["champion"] > 60


def test_standing_still_hears_best():
    r = Round(L, "gold", "gold", 3)
    e = r.agents[0]
    e.contacts.clear()
    e.moving = False
    still = r._listening(e)
    e.moving, e._speed = True, "sprint"
    assert still == LISTEN_STILL > LISTEN["walk"] > r._listening(e) == LISTEN["sprint"]


def test_round_carries_sound_kinds_and_dead_enemies():
    res = simulate_round(L, "gold", "gold", 11, record=True)
    kinds = {k for fr in res.replay["frames"] for p in fr.get("perc", {}).values() for k in p.get("snd", [])}
    assert "step" in kinds and "shot" in kinds
