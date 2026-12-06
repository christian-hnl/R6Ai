"""r6brain: die portable Bot-KI.

Dieses Paket kennt keinen Simulator. Es bekommt nur ein Layout (Raum-Graph),
Beobachtungen (Observation) und gibt Aktionen (Action) zurück. Eine andere
Engine kann es nutzen, indem sie Observation befüllt und Action ausführt.
"""
import os as _os

# Die Netze sind klein: mehrere BLAS-Threads pro Prozess bremsen nur (vor allem mit mehreren Prozessen)
for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    _os.environ.setdefault(_v, "1")

from .profiles import RankProfile, RANKS, rank_profile, individual_profile
from .layout import Layout
from .interface import Observation, Action, AgentView, EnemyInfo
from .human import HumanModel
from .brain import Brain, make_brain
from .learn import StrategyLearner, ARMS
from .policy import DecisionPolicy, default_policy

__all__ = [
    "RankProfile", "RANKS", "rank_profile", "individual_profile", "Layout",
    "Observation", "Action", "AgentView", "EnemyInfo", "HumanModel",
    "Brain", "make_brain", "StrategyLearner", "ARMS", "DecisionPolicy", "default_policy",
]
