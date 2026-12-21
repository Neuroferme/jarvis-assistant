# -*- coding: utf-8 -*-
"""Ouvre la fenêtre « code VIP » (lancée par l'icône du bureau ou par la voix : « j'ai un code VIP »)."""
import os, sys
ICI = os.path.dirname(os.path.abspath(__file__))
if ICI not in sys.path:
    sys.path.insert(0, ICI)
import vip_demarrage

if __name__ == "__main__":
    vip_demarrage.reouvrir(os.path.dirname(os.path.dirname(ICI)))
