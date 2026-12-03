"""r6sim: einfacher, grafikloser 5v5-Simulator im Stil eines taktischen Shooters.

Er dient als Trainings- und Testumgebung für r6brain. Die KI spricht nur über
r6brain.interface mit ihm, damit sie in andere Engines übertragbar bleibt.
"""
from .sim import Match, RoundResult, simulate_round

__all__ = ["Match", "RoundResult", "simulate_round"]
