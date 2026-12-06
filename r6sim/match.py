"""Ganzes Match im Ranglisten-Format: zwei feste Teams, Seitenwechsel, Punkte bis zum Sieg,
Verlängerung. Format nach dem Vorbild [P], Details der Verlängerung und der Site-Sperre vereinfacht [S].

    from r6sim.match import play_match
    res = play_match(layout, "gold", "platinum", seed=1)
"""
from __future__ import annotations

import random
from dataclasses import dataclass, field

from r6brain import Layout
from r6brain.personality import sample_personality
from r6sim.sim import simulate_round

WIN_ROUNDS = 4        # so viele Runden gewinnt man regulär [P]
SWAP_AFTER = 3        # Seitenwechsel nach so vielen Runden [P]
OVERTIME_ROUNDS = 3   # bei Gleichstand: höchstens so viele Runden Verlängerung [P]


@dataclass
class MatchResult:
    winner: str | None            # "A" | "B" | None (nur wenn die Verlängerung unentschieden endet)
    score: dict                   # {"A": 4, "B": 2}
    overtime: bool
    rounds: list = field(default_factory=list)   # je Runde: dict(attack=Team, site, winner=Team, reason, duration)


def _update_tilt(pers: list, won: bool, first_dead: set, kills: dict):
    for aid, p in pers:
        if won:
            p.tilt *= 0.5
        else:
            p.tilt = min(1.0, p.tilt + 0.12 * p.tilt_sensitivity)
        if aid in first_dead:
            p.tilt = min(1.0, p.tilt + 0.15 * p.tilt_sensitivity)
        if kills.get(aid, 0) >= 2:
            p.tilt *= 0.6


def play_match(layout: Layout, rank_a: str, rank_b: str, seed: int = 0, record: bool = False,
               policies: dict | None = None) -> MatchResult:
    """Team A greift zuerst an. Dieselben zehn Spieler über das ganze Match (Persönlichkeit bleibt,
    Tilt baut sich auf und ab). Eine Site, auf der ein Team gerade verteidigt und gewonnen hat, darf es
    nicht sofort wieder wählen."""
    rng = random.Random(seed * 7907 + 13)
    pers = {t: [sample_personality(rng) for _ in range(5)] for t in "AB"}
    ranks = {"A": rank_a, "B": rank_b}
    score = {"A": 0, "B": 0}
    locked: dict[str, int | None] = {"A": None, "B": None}
    res = MatchResult(None, score, False)
    n_sites = len(layout.sites)

    def play(attack: str, i: int):
        defend = "B" if attack == "A" else "A"
        sites = [s for s in range(n_sites) if s != locked[defend]] or list(range(n_sites))
        site = rng.choice(sites)
        # Agent-IDs im Simulator: 0-4 Verteidiger, 5-9 Angreifer
        ids = {defend: list(range(5)), attack: list(range(5, 10))}
        pmap = {aid: pers[t][k] for t in "AB" for k, aid in enumerate(ids[t])}
        r = simulate_round(layout, ranks[attack], ranks[defend], seed * 100003 + i, record=record,
                           site_index=site, personalities=pmap, policies=policies)
        win = attack if r.winner == "attack" else defend
        score[win] += 1
        locked[defend] = site if win == defend else None
        first_dead = {k[3] for k in r.kills[:1]}
        kills = {a[0]: a[3] for a in r.agents}
        for t in "AB":
            _update_tilt(list(zip(ids[t], pers[t])), win == t, first_dead, kills)
        res.rounds.append({"attack": attack, "site": layout.sites[site]["name"], "winner": win,
                           "reason": r.reason, "duration": r.duration, "score": dict(score),
                           "replay": r.replay})

    i = 0
    while max(score.values()) < WIN_ROUNDS and i < 2 * SWAP_AFTER:
        play("A" if i < SWAP_AFTER else "B", i)
        i += 1
    if score["A"] == score["B"]:
        # Verlängerung: Seiten wechseln jede Runde, wer zuerst zwei mehr hat oder nach drei Runden vorn liegt
        res.overtime = True
        start = rng.choice("AB")
        for k in range(OVERTIME_ROUNDS):
            play(start if k % 2 == 0 else ("B" if start == "A" else "A"), i)
            i += 1
            if abs(score["A"] - score["B"]) >= 2:
                break
    if score["A"] != score["B"]:
        res.winner = max(score, key=score.get)
    return res
