"""Kleines neuronales Netz (MLP) in NumPy: Vorwärts, Rückwärts, Adam, Speichern als JSON.

Bewusst ohne Framework (kein PyTorch nötig): Die Bot-KI soll in jede Engine portierbar bleiben,
und die Netze sind klein genug (einige zehntausend Gewichte), dass NumPy auf der CPU reicht.
"""
from __future__ import annotations

import numpy as np


class MLP:
    """Voll verbundenes Netz mit tanh-Zwischenschichten und linearer Ausgabe."""

    def __init__(self, sizes: list[int], seed: int = 0, out_scale: float = 0.01):
        rng = np.random.default_rng(seed)
        self.sizes = list(sizes)
        self.W, self.b = [], []
        for i, (a, b) in enumerate(zip(sizes[:-1], sizes[1:])):
            last = i == len(sizes) - 2
            scale = out_scale if last else np.sqrt(1.0 / a)
            self.W.append((rng.standard_normal((a, b)) * scale).astype(np.float64))
            self.b.append(np.zeros(b))
        self._adam = None

    @property
    def n_params(self) -> int:
        return int(sum(w.size + b.size for w, b in zip(self.W, self.b)))

    def forward(self, x: np.ndarray, keep: bool = False):
        hs = [x]
        h = x
        for i, (w, b) in enumerate(zip(self.W, self.b)):
            z = h @ w + b
            h = z if i == len(self.W) - 1 else np.tanh(z)
            hs.append(h)
        if keep:
            return h, hs
        return h

    def backward(self, hs: list, gout: np.ndarray) -> list:
        """Gradienten aller Parameter für dLoss/dAusgabe = gout (gleiche Form wie die Ausgabe)."""
        grads = []
        g = gout
        for i in range(len(self.W) - 1, -1, -1):
            grads.append((hs[i].T @ g, g.sum(axis=0)))
            if i:
                g = (g @ self.W[i].T) * (1.0 - hs[i] ** 2)
        return grads[::-1]

    def adam(self, grads: list, lr: float = 1e-3, b1: float = 0.9, b2: float = 0.999, clip: float = 1.0,
             l2: float = 0.0):
        if self._adam is None:
            self._adam = {"t": 0, "m": [(np.zeros_like(w), np.zeros_like(b)) for w, b in zip(self.W, self.b)],
                          "v": [(np.zeros_like(w), np.zeros_like(b)) for w, b in zip(self.W, self.b)]}
        st = self._adam
        st["t"] += 1
        t = st["t"]
        norm = np.sqrt(sum(float((gw ** 2).sum() + (gb ** 2).sum()) for gw, gb in grads))
        f = min(1.0, clip / (norm + 1e-12))
        for i, (gw, gb) in enumerate(grads):
            gw = gw * f + l2 * self.W[i]
            gb = gb * f
            (mw, mb), (vw, vb) = st["m"][i], st["v"][i]
            mw *= b1; mw += (1 - b1) * gw
            mb *= b1; mb += (1 - b1) * gb
            vw *= b2; vw += (1 - b2) * gw * gw
            vb *= b2; vb += (1 - b2) * gb * gb
            c1, c2 = 1 - b1 ** t, 1 - b2 ** t
            self.W[i] -= lr * (mw / c1) / (np.sqrt(vw / c2) + 1e-8)
            self.b[i] -= lr * (mb / c1) / (np.sqrt(vb / c2) + 1e-8)
        return norm

    # ----------------------------------------------------------- Persistenz
    def to_dict(self) -> dict:
        return {"sizes": self.sizes,
                "W": [np.round(w, 6).tolist() for w in self.W],
                "b": [np.round(b, 6).tolist() for b in self.b]}

    @classmethod
    def from_dict(cls, d: dict) -> "MLP":
        m = cls(d["sizes"])
        m.W = [np.asarray(w, dtype=np.float64) for w in d["W"]]
        m.b = [np.asarray(b, dtype=np.float64) for b in d["b"]]
        return m

    def copy(self) -> "MLP":
        m = MLP(self.sizes)
        m.W = [w.copy() for w in self.W]
        m.b = [b.copy() for b in self.b]
        return m


def softmax(z: np.ndarray, axis: int = -1) -> np.ndarray:
    z = z - z.max(axis=axis, keepdims=True)
    e = np.exp(z)
    return e / e.sum(axis=axis, keepdims=True)
