"""Kompatibilität: der Generator liegt jetzt in r6sim/blockout.py."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from r6sim.blockout import *  # noqa: F401,F403,E402
from r6sim.blockout import build_boxes, Builder  # noqa: F401,E402
