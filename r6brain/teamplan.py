"""Angriffsplan des Teams: von welchen Seiten auf die Site gepusht wird.

Echte Teams gehen ab Gold aufwärts selten alle durch dieselbe Tür. Sie teilen sich auf (zwei, bei guten
Teams auch drei Gruppen), jede Gruppe stellt sich an einem eigenen Eingang bereit, drohnt den Raum
dahinter und alle gehen auf ein gemeinsames Kommando rein. Die Verteidiger müssen dann in zwei
Richtungen schauen (Kreuzfeuer der Angreifer), statt eine Tür zu halten. [B: Grundprinzip "Execute von
mehreren Seiten", R6-Guides; S: Zahlen geschätzt]

Der Plan entsteht in jedem Bot einzeln, aber aus demselben Team-Zufall: so kommt im ganzen Team
derselbe Plan heraus, ohne dass die Bots Zustand teilen (wie eine Absprache in der Vorbereitungsphase).
"""
from __future__ import annotations

import math
import random

from .layout import CROSS_COST, RAPPEL_COST, Layout

LANE_KINDS = ("door", "window", "open", "stairs")   # Eingänge, die ohne Sprengladung offen sind


def lane_candidates(L: Layout, site: list[str]) -> list[dict]:
    """Alle Eingänge in die Site: Bereitstellungsraum davor, Site-Raum, Durchgang, Richtung und Weg vom
    nächsten Spawn (Räume). Zwischengespeichert pro Map und Site."""
    cache = L.__dict__.setdefault("_lane_cache", {})
    key = tuple(site)
    if key in cache:
        return cache[key]
    spawns = L.spawns()
    cx = sum(L.rooms[r].x for r in site) / len(site)
    cy = sum(L.rooms[r].y for r in site) / len(site)
    out = []
    seen = set()
    for sr in site:
        for l in L.adj[sr]:
            o = L.other(l, sr)
            if o in site or l.kind not in LANE_KINDS or (l.oneway and l.a != o) or (o, sr) in seen:
                continue
            costs = []
            for sp in spawns:
                p = L.path(sp, o, "attack", set(), set(), can_breach=True, danger={r: 50.0 for r in site})
                if p and not any(r in site for r in p):
                    costs.append(_travel(L, p))
            if not costs:
                continue
            seen.add((o, sr))
            ro = L.rooms[o]
            out.append({"stage": o, "room": sr, "link": l.key, "kind": l.kind, "floor": ro.floor,
                        "ang": math.atan2(ro.y - cy, ro.x - cx), "cost": min(costs) + _travel(L, [o, sr]),
                        "outside": ro.outside})
    cache[key] = out
    return out


def _travel(L: Layout, p: list[str]) -> float:
    """Laufzeit (s) über einen Weg aus Räumen, mit Durchgängen (Fenster, Abseilen, Treppen)."""
    t = 0.0
    for a, b in zip(p, p[1:]):
        l = L.link(a, b)
        t += L.dist(a, b) / 4.0 + (CROSS_COST.get(l.kind, 0.5) + (RAPPEL_COST if L.rappel(l) else 0.0) if l else 0.0)
    return t


def _ang_diff(a: float, b: float) -> float:
    d = abs(a - b) % (2 * math.pi)
    return min(d, 2 * math.pi - d) / math.pi      # 0 = gleiche Richtung, 1 = entgegengesetzt


def pick_lanes(L: Layout, site: list[str], n: int, skill: float, rng: random.Random) -> list[dict]:
    """n Eingänge, möglichst aus verschiedenen Richtungen oder Etagen und nicht zu weit vom Spawn. Gute
    Teams wählen sauber (weit auseinander), schwache eher zufällig."""
    cands = lane_candidates(L, site)
    if not cands:
        return []
    noise = 0.5 + 2.5 * (1 - skill)
    first = min(cands, key=lambda c: c["cost"] + rng.random() * noise)
    lanes = [first]
    while len(lanes) < n:
        best, best_u = None, -1e9
        for c in cands:
            if any(c["stage"] == x["stage"] for x in lanes):
                continue
            spread = min(_ang_diff(c["ang"], x["ang"]) for x in lanes)
            floors = any(c["floor"] != x["floor"] for x in lanes)
            u = 3.0 * spread + 1.5 * floors - 0.12 * (c["cost"] - first["cost"]) + rng.random() * noise
            if u > best_u:
                best, best_u = c, u
        if best is None:
            break
        lanes.append(best)
    return lanes


def groups_for(n: int) -> list[list[int]]:
    """Plätze je Gruppe. Platz 0 und 3 sind Entry-Spieler, 2 trägt den harten Durchbruch."""
    if n <= 1:
        return [[0, 1, 2, 3, 4]]
    if n == 2:
        return [[0, 1, 2], [3, 4]]
    return [[0, 1], [3, 4], [2]]


def n_groups(strat: str, skill: float, teamplay: float, split: bool, r: float) -> int:
    """Wie viele Gruppen pushen? Schwache Teams gehen meist als Pulk durch eine Tür, gute teilen sich
    auf. Rush: meist eine Gruppe, gute Teams rushen auch von zwei Seiten. [S]"""
    if strat == "rush":
        return 2 if r < 0.1 + 0.45 * skill else 1
    if strat == "split" or split:
        return 3 if skill > 0.6 and r < 0.45 else 2
    return 2 if r < 0.2 + 0.45 * teamplay + 0.25 * skill else 1
