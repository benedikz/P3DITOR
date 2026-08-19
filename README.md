# P3DITOR — DayZ mini-CAD

Toolchain pro tvorbu a úpravu DayZ MLOD modelů (.p3d) bez Object Builderu:
jednosouborový HTML editor (WebGL) + Python export/bake.

## Hlavní nástroj: `mlod_edit.py`

```
py mlod_edit.py export <model.p3d> <textura.png> <out.html>
    # vygeneruje samostatný HTML editor (mesh + textura vloženě, bez závislostí)

py mlod_edit.py bake <original.p3d> <edited.json> <out.p3d>
    # zapeče úpravy z editoru: nový visual LOD (flat normály, oboustranný shell,
    # TAGG selekce per materiál), geometry LODy převezme z originálu

py mlod_edit.py bakenew <edited.json> <out.p3d> [hmotnost_kg]
    # zcela nový model (režim od nuly): geometry LOD = kolizní kvádr z bounding
    # boxu + Component01 + #Mass# + autocenter=0
```

## Editor (HTML)

Sochání (táhnout/vytáhnout/zatlačit/uhladit), CAD operace (extrude, zkosení/zaoblení
hrany, řez náčrtem, CSG vtisk/sloučení koule/válce/kvádru a spojení prolnutých kusů,
zjemnit/zjednodušit síť), výběry (plocha/hrana/celek)
s 3D gizmem a snapem ke mřížce, panel Rozměry (U) s jednotkami mm/cm/m,
elementární tvary (kvádr, válec, koule, deska, kužel, jehlan, klín, trubka,
šestihran), více materiálů = DayZ selekce (hiddenSelections), maskový výběr
UV z atlasu, import/export .json, podlahová mřížka 1 cm.

## Klíčové konvence

- **flipX**: DayZ je levotočivý, WebGL pravotočivý — export neguje X, bake
  neguje zpět (flag `flipX: true` v JSON). Jinak by editor zrcadlil.
- **Materiály = selekce**: každá faca nese index materiálu {name, path};
  bake zapíše per-face texturu + rvmat (path `_co.paa` → `.rvmat`) a TAGG
  selekci se jménem materiálu. Jména ASCII.
- Visual LOD je oboustranný (interior shell) — řeší průhlednost pod úhlem
  u runtime-MLOD; geometry LOD jednostranný.

## `tools/optimize_json.py` — úklid po CSG

Bezztrátově sloučí koplanární třísky, které po sobě nechává booleovský vtisk
(BSP dělí trojúhelníky podél řezných rovin). Maže jen vrcholy uvnitř dokonale
rovinné oblasti (2 nm tolerance) se shodným UV mapováním; hranice dutin, zkosení
a silueta zůstávají netknuté. Odmítne zapsat výstup, pokud by se objem nebo
povrch změnily o víc než 1e-9 relativně.

```
py tools/optimize_json.py vstup.json vystup.json
```

---

## Adresáře

- `tools/` — pomocné skripty: parametrický generátor kazeťáku
  (`make_cassette_p3d.py`), náhledový renderer (`render_mlod.py`, `preview.py`),
  analýza atlasu s detekcí prvků (`analyze_atlas.py`, `crop_grid.py`)
- `textures/` — textury kazeťáku (co/nohq/smdi PNG + rvmat)
- `models/` — RPL_CassettePlayer.p3d (aktuální model)
- `editor/` — vygenerovaný kazetak_editor.html (regenerovatelný exportem)
