"""Taktik-Netz: gelerntes Spielverständnis für alle Entscheidungen, trainiert mit PPO in einer Self-Play-Liga.

Nachfolger der linearen DecisionPolicy (policy.py), gleiche Schnittstelle, aber:

* **ein gemeinsames neuronales Netz** für alle Entscheidungen (Taktik, Timing, Planten, Duelle,
  Rotation, Retake, Routenwahl) statt einer kleinen Regression pro Option. Es sieht die Merkmale
  der Lage, welche Entscheidung ansteht, welche Option bewertet wird und Merkmale der Option selbst
  (z. B. wie lang und wie offen eine Route ist) und kann so Zusammenhänge zwischen Entscheidungen lernen.
* **Policy-Gradient (PPO) statt Siegchance pro Option**: gelernt wird direkt, wie man die Wahl
  verschieben muss, damit das Team öfter gewinnt; ein Wertnetz (Critic) schätzt die Siegchance der Lage
  als Vergleichswert.

Menschlich bleibt es wie vorher: Gewählt wird aus der Gewohnheit des Rangs (Prior aus den Regeln) plus
einer gelernten Verschiebung, die mit der Rationalität des Rangs skaliert und gedeckelt ist:

    Logit(Option) = log(Prior) + Rationalität × MAX_SHIFT × tanh(Netz(Lage, Entscheidung, Option))

Ein untrainiertes Netz (Ausgabe 0) spielt exakt wie die Regeln: Das ist der Start aus der
"Imitation" der Regel-Experten, von dem aus Self-Play weiterlernt.
"""
from __future__ import annotations

import json
import math
import random
from functools import lru_cache
from pathlib import Path

import numpy as np

from .nn import MLP, softmax
from .policy import N_FEATS

MAX_SHIFT = 2.0
N_OPT_FEATS = 3
# Neue Entscheidungen und Optionen immer HINTEN anhängen: Ältere Gewichtsdateien lassen sich dann ohne
# Verlust übernehmen (siehe _widen), das Netz spielt bei den neuen Entscheidungen zunächst nach dem Prior.
DECISIONS = ("atk_plan", "def_plan", "atk_go", "atk_execute", "plant", "plant_contact", "fight", "def_rotate",
             "roam_return", "def_swing", "retake", "defuse", "route", "face_sound", "emp", "aim", "c4", "claymore", "listen")
OPTIONS = ("rush", "default", "split", "vertical", "fake", "stack", "roam_heavy", "retake", "normal", "frueh",
           "spaet", "hunt", "plant", "wait", "keep", "fight", "duel", "back", "chase", "stay", "rotate", "return",
           "hold", "swing", "go", "clear", "defuse", "r0", "r1", "r2", "turn", "ignore", "throw", "head", "body",
           "place", "creep")
D_IDX = {d: i for i, d in enumerate(DECISIONS)}
O_IDX = {o: i for i, o in enumerate(OPTIONS)}
N_POL_IN = N_FEATS + len(DECISIONS) + len(OPTIONS) + N_OPT_FEATS
N_VAL_IN = N_FEATS + len(DECISIONS)
FILE = Path(__file__).with_name("tactic_weights.json")


def policy_rows(name: str, options: list[str], x: list[float], opt_feats=None) -> np.ndarray:
    k = len(options)
    rows = np.zeros((k, N_POL_IN))
    rows[:, :N_FEATS] = x
    if name in D_IDX:
        rows[:, N_FEATS + D_IDX[name]] = 1.0
    base = N_FEATS + len(DECISIONS)
    for i, o in enumerate(options):
        if o in O_IDX:
            rows[i, base + O_IDX[o]] = 1.0
        if opt_feats is not None:
            rows[i, base + len(OPTIONS):] = opt_feats[i][:N_OPT_FEATS]
    return rows


def value_row(name: str, x: list[float]) -> np.ndarray:
    v = np.zeros(N_VAL_IN)
    v[:N_FEATS] = x
    if name in D_IDX:
        v[N_FEATS + D_IDX[name]] = 1.0
    return v


def _widen(mlp: MLP, old: list[str], new: list[str]) -> MLP | None:
    """Eingangsschicht auf ein größeres Vokabular umsetzen: bekannte Spalten wandern an ihren neuen Platz,
    neue Spalten starten mit Gewicht 0 (ändern die Ausgabe also nicht). None, wenn etwas Altes fehlt."""
    pos = {c: i for i, c in enumerate(new)}
    if len(old) != mlp.W[0].shape[0] or any(c not in pos for c in old):
        return None
    w = np.zeros((len(new), mlp.W[0].shape[1]))
    w[[pos[c] for c in old]] = mlp.W[0]
    out = mlp.copy()
    out.W[0] = w
    out.sizes = [len(new)] + list(mlp.sizes[1:])
    return out


def _columns(decisions, options, with_options: bool = True) -> list[str]:
    cols = [f"x{i}" for i in range(N_FEATS)] + [f"d:{d}" for d in decisions]
    if with_options:
        cols += [f"o:{o}" for o in options] + [f"f{i}" for i in range(N_OPT_FEATS)]
    return cols


class TacticNet:
    """Gleiche Schnittstelle wie DecisionPolicy (probs, choose) plus choose_ex für das Training."""

    def __init__(self, pol: MLP | None = None, val: MLP | None = None, meta: dict | None = None, hidden: int = 128,
                 seed: int = 0):
        self.pol = pol or MLP([N_POL_IN, hidden, hidden, 1], seed=seed, out_scale=0.001)
        self.val = val or MLP([N_VAL_IN, hidden, 1], seed=seed + 1, out_scale=0.01)
        self.meta = meta or {}

    @property
    def n_params(self) -> int:
        return self.pol.n_params + self.val.n_params

    def shift(self, rows: np.ndarray) -> np.ndarray:
        return MAX_SHIFT * np.tanh(self.pol.forward(rows)[:, 0])

    def probs(self, name: str, options: list[str], priors: list[float], x: list[float], rationality: float,
              opt_feats=None) -> list[float]:
        lp = np.log(np.maximum(np.asarray(priors, dtype=np.float64), 1e-4))
        lp -= np.log(np.exp(lp).sum())
        logits = lp + rationality * self.shift(policy_rows(name, options, x, opt_feats))
        return softmax(logits).tolist()

    def choose_ex(self, name: str, options: list[str], priors: list[float], x: list[float], rationality: float,
                  rng: random.Random, explore: float = 0.0, opt_feats=None) -> tuple[int, float]:
        pr = self.probs(name, options, priors, x, rationality, opt_feats)
        if explore > 0:
            n = len(options)
            pr = [(1 - explore) * p + explore / n for p in pr]
        r = rng.random()
        for i, p in enumerate(pr):
            r -= p
            if r <= 0:
                return i, p
        return len(options) - 1, pr[-1]

    def choose(self, name, options, priors, x, rationality, rng, explore: float = 0.0, opt_feats=None) -> str:
        return options[self.choose_ex(name, options, priors, x, rationality, rng, explore, opt_feats)[0]]

    def value(self, name: str, x: list[float]) -> float:
        """Geschätzter Rundenausgang aus Sicht des Bots (-1 verloren .. +1 gewonnen)."""
        return float(np.tanh(self.val.forward(value_row(name, x)[None])[0, 0]))

    # ----------------------------------------------------------- Persistenz
    def to_dict(self) -> dict:
        return {"version": 2, "kind": "tactic_net", "n_feats": N_FEATS, "decisions": DECISIONS, "options": OPTIONS,
                "meta": self.meta, "pol": self.pol.to_dict(), "val": self.val.to_dict()}

    @classmethod
    def from_dict(cls, d: dict) -> "TacticNet | None":
        if d.get("kind") != "tactic_net" or d.get("n_feats") != N_FEATS:
            return None
        dec, opt = tuple(d.get("decisions", ())), tuple(d.get("options", ()))
        pol, val = MLP.from_dict(d["pol"]), MLP.from_dict(d["val"])
        if dec != DECISIONS or opt != OPTIONS:
            # Datei mit kleinerem (älterem) Vokabular: übernehmen, Neues startet beim Prior
            pol = _widen(pol, _columns(dec, opt), _columns(DECISIONS, OPTIONS))
            val = _widen(val, _columns(dec, opt, False), _columns(DECISIONS, OPTIONS, False))
            if pol is None or val is None:
                return None
        return cls(pol, val, d.get("meta", {}))

    def copy(self) -> "TacticNet":
        return TacticNet(self.pol.copy(), self.val.copy(), dict(self.meta))

    def save(self, path=FILE):
        Path(path).write_text(json.dumps(self.to_dict(), ensure_ascii=False), encoding="utf-8")

    @classmethod
    def load(cls, path=FILE) -> "TacticNet | None":
        return cls.from_dict(json.loads(Path(path).read_text(encoding="utf-8")))


@lru_cache(maxsize=1)
def default_tactic() -> TacticNet | None:
    return TacticNet.load(FILE) if FILE.exists() else None


# ------------------------------------------------------------------ PPO
def advantages(values: np.ndarray, R: np.ndarray, ep: np.ndarray, lam: float = 0.9) -> np.ndarray:
    """Vorteil je Entscheidung mit GAE über die Entscheidungsfolge eines Bots in einer Runde.

    Statt jeder Entscheidung nur das Rundenergebnis gutzuschreiben (sehr verrauscht: zehn Bots, viele
    Entscheidungen, ein Ergebnis), zählt vor allem, wie sich die geschätzte Siegchance bis zu den nächsten
    Entscheidungen desselben Bots verändert: delta_i = V(nächste Lage) - V(Lage), am Ende Ergebnis - V.
    lam = 1 wäre wieder das reine Rundenergebnis minus V."""
    adv = np.zeros(len(values))
    run = 0.0
    for i in range(len(values) - 1, -1, -1):
        last = i == len(values) - 1 or ep[i + 1] != ep[i]
        delta = (R[i] if last else values[i + 1]) - values[i]
        run = delta if last else delta + lam * run
        adv[i] = run
    return adv


def ppo_update(net: TacticNet, samples: list[tuple], epochs: int = 4, lr: float = 3e-4, clip: float = 0.2,
               batch: int = 512, l2_shift: float = 0.004, seed: int = 0, explore: float = 0.0,
               lam: float = 0.9) -> dict:
    """Ein PPO-Schritt auf gesammelten Entscheidungen.

    samples: (name, options, priors, x, opt_feats, gewählt, p_alt, rationalität, ergebnis ±1, folge-id),
    in zeitlicher Reihenfolge je Folge (ein Bot in einer Runde). explore: Anteil zufälliger Wahl beim
    Sammeln; p_alt enthält ihn, also muss ihn auch die neue Wahrscheinlichkeit enthalten.
    """
    rng = np.random.default_rng(seed)
    V = np.array([value_row(s[0], s[3]) for s in samples])
    R = np.array([s[8] for s in samples], dtype=np.float64)
    ep = np.array([s[9] if len(s) > 9 else i for i, s in enumerate(samples)])
    vpred = np.tanh(net.val.forward(V)[:, 0])
    adv = advantages(vpred, R, ep, lam)
    adv = (adv - adv.mean()) / (adv.std() + 1e-8)
    by_k: dict[int, list[int]] = {}
    for i, s in enumerate(samples):
        by_k.setdefault(len(s[1]), []).append(i)
    groups = {}
    for k, idx in by_k.items():
        rows = np.stack([policy_rows(samples[i][0], samples[i][1], samples[i][3], samples[i][4]) for i in idx])
        lp = np.log(np.maximum(np.array([samples[i][2] for i in idx], dtype=np.float64), 1e-4))
        lp -= np.log(np.exp(lp).sum(1, keepdims=True))
        groups[k] = (np.array(idx), rows, lp, np.array([samples[i][7] for i in idx]),
                     np.array([samples[i][5] for i in idx]), np.array([samples[i][6] for i in idx]))
    stats = {"clipped": 0, "n": 0, "kl_prior": 0.0, "vloss": 0.0}
    for ep_i in range(epochs):
        for k, (idx, rows, lp, rat, act, oldp) in groups.items():
            order = rng.permutation(len(idx))
            for s in range(0, len(idx), max(1, batch // k)):
                j = order[s:s + max(1, batch // k)]
                n = len(j)
                flat = rows[j].reshape(n * k, -1)
                f, hs = net.pol.forward(flat, keep=True)
                th = np.tanh(f[:, 0]).reshape(n, k)
                logits = lp[j] + rat[j][:, None] * MAX_SHIFT * th
                pi = softmax(logits)
                pa = pi[np.arange(n), act[j]]
                pmix = (1 - explore) * pa + explore / k
                ratio = pmix / np.maximum(oldp[j], 1e-6)
                A = adv[idx[j]]
                active = ~(((A > 0) & (ratio > 1 + clip)) | ((A < 0) & (ratio < 1 - clip)))
                onehot = np.zeros_like(pi)
                onehot[np.arange(n), act[j]] = 1
                # d(-ratio*A)/dlogit = -A * (1-explore) * pa / p_alt * (onehot - pi)
                gl = -(A * (1 - explore) * pa / np.maximum(oldp[j], 1e-6) * active)[:, None] * (onehot - pi)
                gth = gl * rat[j][:, None] * MAX_SHIFT + l2_shift * 2 * MAX_SHIFT * th * MAX_SHIFT
                gf = (gth * (1 - th ** 2)).reshape(n * k, 1) / n
                net.pol.adam(net.pol.backward(hs, gf), lr=lr)
                if ep_i == epochs - 1:
                    stats["clipped"] += int((~active).sum())
                    stats["n"] += n
                    p0 = softmax(lp[j])
                    stats["kl_prior"] += float((pi * (np.log(pi + 1e-9) - np.log(p0 + 1e-9))).sum())
    # Wert-Netz: Ergebnis vorhersagen (MSE auf tanh-Ausgabe)
    for ep_i in range(epochs):
        order = rng.permutation(len(V))
        for s in range(0, len(V), batch):
            j = order[s:s + batch]
            out, hs = net.val.forward(V[j], keep=True)
            y = np.tanh(out[:, 0])
            g = (2 * (y - R[j]) * (1 - y ** 2))[:, None] / len(j)
            net.val.adam(net.val.backward(hs, g), lr=lr * 3)
            if ep_i == epochs - 1:
                stats["vloss"] += float(((y - R[j]) ** 2).sum())
    stats["kl_prior"] /= max(1, stats["n"])
    stats["vloss"] /= max(1, len(V))
    stats["clip_frac"] = stats.pop("clipped") / max(1, stats["n"])
    return stats
