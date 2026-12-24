#!/bin/bash
# flies the editor's own camera round the mannequin and keeps its pictures: tour_mannequin.sh out_dir [view...]
# engine coordinates of the editor: +X is to the right, so a place of the model has its X turned round
cd "$(dirname "$0")/.."; OUT=$1; shift; mkdir -p "$OUT"
c(){ /opt/homebrew/bin/python3.14 p3ditor_ctl.py "$@"; }
view(){ # name, from, at, text
  c activity "Fotím: $4" >/dev/null
  c fly from=$2 at=$3 ms=700 >/dev/null; sleep .8
  c shot "$OUT/$1.png" 700 900 | grep -E '"error": "|"ok": false'
}
for v in ${@:-front back face profile face34 feet hand}; do case $v in
  front)   view front   1.03,.98,1.60 0,.86,0 "celá zepředu jako v předloze";;
  back)    view back    .52,.98,-1.82 0,.86,0 "celá zezadu jako v předloze";;
  face)    view face    .0,1.58,.75 0,1.55,0 "obličej zepředu";;
  face34)  view face34  .40,1.57,.63 0,1.55,0 "obličej z úhlu předlohy";;
  profile) view profile .78,1.55,.03 0,1.52,.02 "profil a napojení krku";;
  feet)    view feet    .55,.35,.65 0,.09,0 "kotníky a chodidla";;
  heel)    view heel    .35,.25,-.75 0,.09,-.03 "paty";;
  armpit)  view armpit  .45,1.22,-.62 .12,1.2,-.03 "podpaží zezadu";;
  hand)    view hand    .62,.82,.42 .235,.79,0 "pravá ruka";;
  handl)   view handl   -.05,.82,.72 -.25,.79,0 "levá ruka";;
esac; done
