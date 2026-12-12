# -*- coding: utf-8 -*-
"""Nahled kazetaku se SPRAVNE orientovanymi pohledy (jak by to videl hrac).
front = kamera na +Z (screen-right = -X), back = kamera na -Z (screen-right = +X)."""
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'cone'))
from render_mlod import render

views = [
    ("front(+Z)", lambda p: (-p[0], p[1]), lambda p: p[2]),
    ("back(-Z)",  lambda p: ( p[0], p[1]), lambda p: -p[2]),
    ("right(+X)", lambda p: ( p[2], p[1]), lambda p: p[0]),
    ("top",       lambda p: (-p[0], p[2]), lambda p: p[1]),
    ("3q",        lambda p: (-0.7*p[0]+0.7*p[2], p[1]+0.25*(-0.7*p[0]-0.7*p[2])), lambda p: (p[0]+p[2])),
]
render("DZP_CassettePlayer.p3d", "cassette_player_co.png", "preview_v2.png", views)
