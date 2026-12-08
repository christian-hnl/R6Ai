"""Gedächtnis eines Bots: was er über die Runde weiß und wie sicher er sich noch ist.

Ein Spieler merkt sich mehr als "Gegner 3 war eben in der Küche": wo er wen zuletzt gesehen oder
gehört hat, was für ein Geräusch das war, welche Räume er selbst geprüft hat und wo plötzlich ein
Loch in der Wand oder eine Barrikade weg ist. Alles verblasst mit der Zeit, bei schwachen Spielern
schneller (profiles.memory_s). Aus alldem entsteht eine Gefahrenkarte pro Raum, an der sich Blick,
Vorzielen, Laufwege und Rotation ausrichten.

Das Gedächtnis sieht nur, was in der Observation steht, nie die echte Lage. Alle Zahlen sind
Schätzungen [S].
"""
from __future__ import annotations

import math
from dataclasses import dataclass

from .interface import EnemyInfo
from .layout import Layout

KEEP = 2.5        # Spuren bleiben so viele memory_s im Kopf (zuletzt nur noch blass)
MOVE_S = 10.0     # nach so vielen Sekunden steht ein Gegner eher nicht mehr dort, wo er war
SOUND_S = 12.0    # so lange bleibt ein einzelnes Geräusch abrufbar
LOOK_S = 2.0      # so lange braucht man, um einen Raum wirklich abzusuchen
CHECKED = 0.12    # Rest-Gefahr eines Raums, den man nach der Info selbst leer gesehen hat
MARK = 0.4        # Gewicht einer frischen Veränderung (neues Loch, Barrikade weg)
# Wie verlässlich die Quelle ist
CONF = {"seen": 1.0, "intel": 0.85, "hit": 0.7, "heard": 0.7, "callout": 0.55}
# Geräusche: wie genau man sie ortet (1 = eindeutig) und ob sie "da kommt jemand rein" bedeuten
SOUNDS = {
    "step": (0.55, False), "crawl": (0.45, False), "climb": (0.7, True), "rappel": (0.75, True),
    "shot": (0.9, False), "melee": (0.7, False), "barricade": (0.85, True), "breach": (0.95, True),
    "hole": (0.8, True), "wire": (0.75, True), "trap": (0.95, True), "alarm": (1.0, True),
    "gadget": (0.7, False), "build": (0.7, False), "noise": (0.7, False),
}


def precision(kind: str) -> float:
    return SOUNDS.get(kind, SOUNDS["noise"])[0]


def is_entry(kind: str) -> bool:
    """Geräusche, die bedeuten, dass sich gerade jemand Zugang verschafft."""
    return SOUNDS.get(kind, SOUNDS["noise"])[1]


@dataclass
class Trace:
    id: int
    room: str
    t: float
    source: str
    kind: str = ""
    conf: float = 1.0


class Memory:
    def __init__(self, layout: Layout, memory_s: float, sound: float):
        self.L = layout
        self.tau = max(2.0, memory_s)          # so schnell verblasst eine Spur
        self.keep = self.tau * KEEP
        self.sound = max(0.0, min(1.0, sound))
        self.tracks: dict[int, Trace] = {}     # je Gegner die jüngste Spur
        self.sounds: list[Trace] = []          # die letzten Geräusche
        self.checked: dict[str, float] = {}    # Raum -> wann zuletzt selbst leer gesehen
        self.marks: dict[str, float] = {}      # Raum -> wann dort etwas aufging (Loch, Barrikade weg)
        self._opened: set | None = None
        self._bars: set = set()
        self._me: str | None = None
        self._cache: tuple = (None, {})

    # ------------------------------------------------------------ Eingang
    def note(self, e: EnemyInfo, conf: float | None = None):
        """Neue Info zu einem Gegner (gesehen, gehört, angesagt, Drohne)."""
        kind = getattr(e, "kind", "") or ""
        c = CONF.get(e.source, 0.5) if conf is None else conf
        if e.source == "heard":
            c *= 0.6 + 0.4 * precision(kind)
            self.sounds.append(Trace(e.id, e.room, e.t, e.source, kind, c))
        self._cache = (None, {})
        old = self.tracks.get(e.id)
        if old is None or e.t >= old.t:
            self.tracks[e.id] = Trace(e.id, e.room, e.t, e.source, kind, c)

    def drop(self, eid: int):
        """Der Gegner ist tot (Killfeed): raus aus dem Kopf."""
        self._cache = (None, {})
        self.tracks.pop(eid, None)
        self.sounds = [s for s in self.sounds if s.id != eid]

    def look(self, room: str, now: float):
        """Diesen Raum hat man gerade selbst leer gesehen."""
        self.checked[room] = now
        self._cache = (None, {})

    def changes(self, me: str, opened: set, barricades: set, full: bool) -> list:
        """Was hat sich seit dem letzten Blick verändert? Neue Löcher und fehlende Barrikaden am eigenen
        Raum oder gleich nebenan (Link-Keys bzw. ("floor", Raum)). full: man sieht alle Barrikaden des
        Hauses (Verteidiger), sonst nur die am eigenen Raum."""
        out = []
        if self._opened is not None:
            near = set(self.L.neighbors(me)) | {me}
            out = [k for k in opened - self._opened if any(r in near for r in k[:2])]
            if full or me == self._me:
                out += [k for k in self._bars - barricades if (any(r in near for r in k[:2]) if full else me in k[:2])]
        self._opened, self._bars, self._me = set(opened), set(barricades), me
        return out

    def mark(self, room: str, now: float):
        """Dort hat sich gerade jemand Zugang verschafft (neues Loch, Barrikade weg)."""
        if room in self.L.rooms:
            self.marks[room] = now
            self._cache = (None, {})

    def forget(self, now: float):
        for eid in [i for i, tr in self.tracks.items() if now - tr.t > self.keep]:
            del self.tracks[eid]
        if self.sounds and now - self.sounds[0].t > SOUND_S:
            self.sounds = [s for s in self.sounds if now - s.t <= SOUND_S]
        for d in (self.checked, self.marks):
            for r in [r for r, t in d.items() if now - t > self.keep]:
                del d[r]

    # ------------------------------------------------------------ Abfragen
    def threat(self, now: float) -> dict[str, float]:
        """Gefahrenkarte: pro Raum, wie sehr man dort (noch) einen Gegner vermutet. Eine frische Sichtung
        zählt 1, sie verblasst und verteilt sich mit der Zeit auf die Nachbarräume (er kann weitergegangen
        sein). Ein Raum, den man danach selbst leer gesehen hat, ist fast sauber."""
        if self._cache[0] == now:
            return self._cache[1]
        out: dict[str, float] = {}
        for tr in self.tracks.values():
            age = max(0.0, now - tr.t)
            w = tr.conf * math.exp(-age / self.tau)
            if w < 0.02 or tr.room not in self.L.rooms:
                continue
            stay = math.exp(-age / MOVE_S)
            here = stay * CHECKED if self.checked.get(tr.room, -1e9) > tr.t + LOOK_S else stay
            out[tr.room] = out.get(tr.room, 0.0) + w * here
            nb = [n for n in self._walk(tr.room) if self.checked.get(n, -1e9) <= tr.t + LOOK_S]
            for n in nb:
                out[n] = out.get(n, 0.0) + w * (1.0 - stay) / max(2, len(nb))
        for r, t in self.marks.items():
            if self.checked.get(r, -1e9) <= t + LOOK_S:
                out[r] = out.get(r, 0.0) + MARK * math.exp(-(now - t) / self.tau)
        self._cache = (now, out)
        return out

    def _walk(self, room: str) -> list[str]:
        return [self.L.other(l, room) for l in self.L.adj[room] if l.kind != "hard_wall"]

    def hottest(self, now: float, rooms=None, floor: float = 0.1) -> str | None:
        """Der Raum mit der größten vermuteten Gefahr (optional nur unter diesen Räumen)."""
        th = self.threat(now)
        cands = [(v, r) for r, v in th.items() if v >= floor and (rooms is None or r in rooms)]
        return max(cands)[1] if cands else None

    def last_sound(self, now: float, rooms, max_age: float, kinds=None) -> Trace | None:
        """Das jüngste Geräusch aus diesen Räumen."""
        for s in reversed(self.sounds):
            if now - s.t > max_age:
                break
            if s.room in rooms and (kinds is None or s.kind in kinds):
                return s
        return None

    def checked_ago(self, room: str, now: float) -> float | None:
        t = self.checked.get(room)
        return None if t is None else now - t

    def summary(self, now: float, top: int = 3) -> list:
        """Für Replay und Fehlersuche: die Räume mit der größten vermuteten Gefahr."""
        th = sorted(((round(v, 2), r) for r, v in self.threat(now).items() if v >= 0.1), reverse=True)
        return [[r, v] for v, r in th[:top]]
