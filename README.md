# P3DITOR — DayZ mini-CAD

Toolchain pro tvorbu a úpravu DayZ MLOD modelů (.p3d) bez Object Builderu:
jednosouborový HTML editor (WebGL) + Python export/bake, a **vozidlový režim**
se serverem, který editoru zpřístupní P:\ a Claudovi dálkové ovládání.

## Vozidlový režim: `py mlod_edit.py serve [model.p3d]` (nebo `P3DITOR.bat`)

```
py mlod_edit.py serve                                  # editor na http://127.0.0.1:8765/
py mlod_edit.py serve C:\repos\...\DZO_Liaz706.p3d     # rovnou s modelem
py p3ditor_ctl.py help                                 # dálkové ovládání (Claude)
```

Server (`p3ditor_server.py`) parsuje celý MLOD (`p3dlib/mlod.py`: všechny LODy,
flagy, normály, selekce i s váhami, `#Mass#`, `#Property#`, `#SharpEdges#`,
neznámé TAGGy syrově), přečte `model.cfg` a `config.cpp` nad modelem
(`p3dlib/cfg.py`: třídy s dědičností, `rad 90`, `#include`), převádí `.paa` na PNG
přes ImageToPAA (`p3dlib/paa.py`, cache v `.cache/tex`), parsuje `.rvmat` a z ODOL
(binarizovaných vanilla p3d) přečte hlavičku s obálkou (`p3dlib/odol.py`).
Cesty `\dz\...`, `\DZO_Vehicles\...` řeší přes P:\ a přes prefixy odvozené z toho,
kde model leží (model otevřený z repa bere textury z repa, ne ze zastaralé kopie
na P:\).

Editor (`editor/veh/*.js`, vkládá se do stránky za sochařský skript) pozná
vozidlo (geometry `class=vehicle`, `wheel_*`/`pos_driver` v paměti, proxy kol
a dveří, animace v model.cfg, `SimulationModule` v configu) a ukáže:

- **LODy** — všechny, přepínání viditelnosti a aktivního LODu (`1–9`, `0` paměť);
  vizuální LOD texturovaně s rvmat stínováním (normálová mapa, spekulár, emise,
  `_ca` průhlednost, `hiddenSelections` z configu, „Světla“ = `*_e.rvmat`),
  geometrické LODy průsvitně barevně po komponentách s hranami, paměťové body
  s popisky, dvoubodové selekce jako osy.
- **Selekce** — seznam, klik na model vybere selekci facy (další klik cykluje,
  Shift přidá), Ctrl+klik sbírá facety/body ručně → nová selekce / přidat /
  odebrat, přejmenovat, smazat, izolovat („Jen výběr“).
- **Proxy** — rámečky (X červená, Y zelená, Z modrá) + načtený mesh proxy modelu
  (MLOD), u vanilla ODOL proxy drátěná obálka; pozice/rotace/cesta k editaci,
  přidat, smazat, kopírovat do jiného LODu. Rotace je **relativní k vozidlu**
  (identita = 0,0,0), takže se čte stejně jako v Object Builderu.
- **Paměťové body** — souřadnice k editaci, přidat bod/osu, duplikovat, zrcadlit X,
  tažení šipkami gizma nebo klávesovými šipkami (Shift 5 cm, Alt 1 mm).
- **Vlastnosti a hmotnost** — `#Property#` tabulka, celková hmotnost, hmotnost
  po komponentách, těžiště.
- **Materiály** — skupiny textura·rvmat, detail rvmatu (stage po stage), změna
  textury/rvmatu facet, tabulka hiddenSelections s indexy (ty, které používá
  `UpdateLights`), kontrola `sections[]` z model.cfg.
- **Animace** — kostra a animace z model.cfg: posuvník na každý zdroj
  (`DoorsDriver`, `wheel*`, `damper*`, `turn*`, `steeringwheel`…), tlačítka
  Otevřít/Zavřít dveře, Točit koly; rotation/rotationX|Y|Z/translation*/direct/
  hide, hierarchie kostí, vážené selekce; proxy (dveře, kola) se hýbou s kostí.
  - E3M s kostrou: pohyby `.e3a` ze složky `anims` vedle modelu se tu přehrají, zastaví i posunou po snímcích, zpomalí na polovinu
    nebo čtvrtinu a dá se k nim ukázat kostra; zem pod chůzí ubíhá tak rychle, jak zvíře jde
- **E3M** — kontrola modelu, stavy, pravidla slotů a význam částí (viz níže)
- **Uložení** — `Uložit` přepíše .p3d (záloha `*.bak_YYYYmmdd_HHMMSS`), `Uložit
  jako` kamkoliv. Nezměněný model se uloží **bajt po bajtu shodně** (hodnoty
  v toleranci JSON zaokrouhlení se přichytí k původním bitům), ověřeno na
  LIAZu, kolech i dveřích.

**Souřadnice** jsou v UI **engine** (+X vpravo, +Y nahoru, +Z vpřed — co vrací
`GetMemoryPointPos`), soubor je totéž otočené o 180° kolem Y; přepínač
v Zobrazení. Zobrazení má +X vpravo a −Z do hloubky, takže dveře řidiče jsou
vlevo, jako ve hře.

### Formát E3M

Editor otevírá a ukládá i `.e3m`, vlastní formát pro zara-engine. Specifikace je v
`C:\repos\zara-engine\formats\e3m\README.md`, zápis a kontrola v `p3dlib/e3m.py`.

- **Převod:** záložka E3M → `Převést na E3M`, zpátky `Uložit jako P3D`. O formátu rozhoduje přípona,
  takže funguje i `Uložit jako`. Pohyby se vezmou z `model.cfg`, klidové hodnoty z `config.cpp`.
- **Stavy:** klik na stav ukáže jen jeho části. `Vzít vybrané části` do něj uloží aktuální výběr.
- **Sloty:** co slot přijme, kolik kusů a co musí předtím stát.
- **Kontrola:** běží při každém uložení. Model s chybou se uloží jako koncept, který hra nenačte.
- **Do P3D se nevejdou** stavy, použití, významy a pohyby. Editor to při ukládání připomene.

```
py mlod_edit.py e3m convert <model.p3d> <model.e3m>    # a opačně
py mlod_edit.py e3m convert <model.glb> <model.e3m>    # z Blenderu; rovnou do modu ho dá zara-engine/tools/make_model.py
py mlod_edit.py e3m check <model>
py mlod_edit.py e3m maps <model.e3m>                   # textury pro engine do PNG, jen naše
py mlod_edit.py e3m dump <model>                       # popis v JSON
```

### Most pro Claude: `p3ditor_ctl.py`

Stránka se serveru hlásí (long-poll `/api/poll`); `py p3ditor_ctl.py …` pošle
příkaz a počká na výsledek. Uživatel vidí totéž okno, každý příkaz je v logu
(sekce Claude) a v indikátoru vlevo dole.

```
py p3ditor_ctl.py status | state | shot out.png [1600 900]
py p3ditor_ctl.py open <model.p3d>
py p3ditor_ctl.py cam fit [selekce] | cam yaw=.. pitch=.. dist=.. target=x,y,z | look from=x,y,z at=x,y,z
py p3ditor_ctl.py lod geometry | show 1,geometry --only | hide memory
py p3ditor_ctl.py select dmgZone_front glass | select none
py p3ditor_ctl.py anim DoorsDriver 1 | anim reset | raw anim.doors '{"open":true}'
py p3ditor_ctl.py move [pohyb [rychlost|at=0.4]] | move stop | move bones | move nobones   # pohyby modelu s kostrou
py p3ditor_ctl.py mem set refill 1.2 0.9 -0.6 | mem del jmeno
py p3ditor_ctl.py proxy list | proxy set <sel> pos=x,y,z rot=rx,ry,rz | proxy del <sel>
py p3ditor_ctl.py prop set class vehicle | view labels=0 wire=1 | say "text" | mark x,y,z "popisek"
py p3ditor_ctl.py save [cesta] | eval "<js>" | raw <op> '<json>'
```

`state` vrátí LODy, selekce s těžišti, proxy s pozicemi, paměťové body,
animační zdroje, kameru. `shot` uloží screenshot viewportu (WebGL + popisky).
Operace `raw sel.create/rename/delete/add/remove/move`, `proxy.add/copy`,
`mass.set`, `lod.duplicate/res/delete`, `undo/redo`, `materials`, `pick x y`.

**Meze:** vanilla p3d z PBO jsou ODOL v54 — čte se jen hlavička (rozlišení, obálka),
takže vanilla proxy je drátěná krabice a vanilla vozidlo se zatím neotevře;
zápis je jen MLOD; textury se nezapisují (PNG→PAA umí `p3dlib.paa.png_to_paa`).

## Hlavní nástroj: `mlod_edit.py`

```
py mlod_edit.py export <model.p3d> <textura.png> <out.html>
    # vygeneruje samostatný HTML editor (mesh + textura vloženě, bez závislostí)

py mlod_edit.py bake <original.p3d> <edited.json> <out.p3d>
    # zapeče úpravy z editoru: nový visual LOD (flat normály, oboustranný shell,
    # TAGG selekce per materiál), geometry LODy převezme z originálu

py mlod_edit.py bakenew <edited.json> <out.p3d> [hmotnost_kg] [--smooth[=60]] [--solid]
    # zcela nový model (režim od nuly): geometry LOD = kolizní kvádr z bounding
    # boxu + Component01 + #Mass# + autocenter=0
```

### `--smooth` a `--solid` u `bakenew`

**`--smooth[=60]`** slije normály přes hrany, které se lámou o méně než daný
úhel. Bez toho má každá faca jednu jedinou normálu a **soustružená věc vypadá
facetovaně, i kdyby měla segmentů kolik chce** — na hraně mezi dvěma segmenty
se stínování mění skokem. Slučuje se po skupinách: facy u jednoho vrcholu se
spojí union-findem, když je jejich úhel pod prahem, a každá skupina dá jednu
normálu, takže **ostrá hrana zůstane ostrá**. Vejce: 618 bodů → 618 normál
(dřív by jich bylo 1232, jedna na facu).

**`--solid`** vynechá interior shell. Ten se přidával vždycky — je to obrácená
kopie všeho, tedy dvojnásobek trojúhelníků — a u otevřené sochané skořápky má
smysl. Uzavřené těleso (vejce, láhev) ho nepotřebuje.

Pozor, `--solid` tím **poprvé v životě rozhodne o vinutí**: JSONy z editoru
i z generátorů jsou navinuté pro editor-space a `flipX` při načtení obrací
orientaci, takže uzavřené těleso by mělo normály dovnitř a ve hře by bylo černé.
Se shellem to nikdo nepoznal, protože tam byly oba směry. Bake proto u `--solid`
spočítá **znaménko objemu** (ne polohu vůči těžišti — to platí i pro nekonvexní
těla) a když je záporné, obrátí všechny facy a napíše o tom řádek.

## Editor (HTML)

Sochání (táhnout/vytáhnout/zatlačit/uhladit), CAD operace (extrude, zkosení/zaoblení
hrany, řez náčrtem, CSG vtisk/sloučení koule/válce/kvádru a spojení prolnutých kusů,
zjemnit/zjednodušit síť), výběry (plocha/hrana/celek)
s 3D gizmem a snapem ke mřížce, panel Rozměry (U) s jednotkami mm/cm/m,
elementární tvary (kvádr, válec, koule, deska, kužel, jehlan, klín, trubka,
šestihran), více materiálů = DayZ selekce (hiddenSelections), maskový výběr
UV z atlasu, import/export .json, **přidání .p3d do scény**, **zrcadlení výběru
a symetrie při sochání**, podlahová mřížka 1 cm.

**UV dump z menu** — v panelu atlasu je `Rozbalit a stáhnout UV` (list / gutter /
úhel). Je to **stejný algoritmus jako `tools/uv_pack.py`** (řez do disku, LSCM,
dělení dlouhých pásů, skládání podle tvaru, hledání meze poměru stran) včetně
všech kontrol. Stáhne `*_uv_layout.png`, `*_uv_mask.png`, `*_uv_key.png`
a `*_uv_brief.md` a **přepíše UV modelu**. Na drtičce běží ~1 s.

Sparse least squares řeší v JS **CGLS** místo scipy `lsqr`. CGLS kvadruje
podmíněnost, takže na zamáčknutém konci jointu 600 iterací nestačilo a vyšel
jiný tvar — je jich proto 4000, stejně jako `iter_lim` u `lsqr`. Ověřeno node
harnessem proti Pythonu: `g_body.json` i `g_lid.json` vyjdou na desetinu texelu
stejně (7251,2 a 7806,5 texelů/m). Na jointu se výsledek liší o jeden ostrov
a ~3 % hustoty — dělení se rozhoduje podle prahů (poměr stran, překryv)
a u kusu, který leží těsně na prahu, spadne každá implementace jinam. Obě
varianty projdou všemi kontrolami, jen nejsou bit-identické.

**Výběr celého objektu** (`Celý objekt`) jde po blízkosti *vrcholů*, ne po
sdílených hranách — šupiny hlávky jsou samostatné klapky, takže po hranách by
vyšlo jen tělo (98 z 600 facet). Tolerance je vidět v UI, protože **spolehlivé to
není vždy**: když je mezera uvnitř objektu srovnatelná s mezerou mezi objekty,
žádná tolerance je nerozdělí. U tří hlávek je šupina 1,3 mm od svého těla
a hlávky 5 mm od sebe → do 1 mm vyjdou samotná těla, při 2 mm se dva kusy slijí,
při 4 mm taky. Počet vybraných facet je proto ve stavovém řádku, ať je hned
poznat, co klik vzal. Na jednoobjektový model je jistější `Vybrat vše`.

**`Výběr na (0,0,0)`** posune výběr tak, aby střed jeho obálky sedl na počátek —
poslední krok před bake, protože geometry LOD má `autocenter=0`.

**Panely jde zasunout** — jazýček s chevronem na hraně obrazovky (uprostřed
výšky panelu). Jsou `position:fixed` a ne uvnitř panelu, protože `#ui` má
`overflow-y:auto` a jazýček by scroloval s obsahem; polohu jim dopočítává
`placeTabs()` z geometrie panelu, protože atlas mění šířku podle náhledu.

**Start je prázdná plocha.** Materiály a textura se z exportu načtou, mesh ne —
vložený model je pořád v souboru, jen se na něj musí kliknout (`Vložený model`).
Přiloží se do scény jako `Přidat .p3d`, tedy vybraný a připravený k posunutí.

### Zrcadlení

`Zrcadlit výběr` zkopíruje vybrané facy přes rovinu danou osou a jednou
souřadnicí (střed modelu / střed výběru / min / max / nula). Zrcadlená kopie
zůstane vybraná, takže `Sloučit výběr (CSG)` je na jedno kliknutí, kdyby se
půlky překrývaly. Zrcadlení obrací orientaci, takže se `v` a `uv` prohodí zpět.

Zaškrtávátko `symetrie při sochání` zrcadlí tahy štětců. Jde to snadno proto, že
`applyBrush` je celý polohový — váží podle vzdálenosti od bodu zásahu — takže
symetrie je „udělej to ještě raz u zrcadleného bodu" a **nepotřebuje párování
vrcholů mezi půlkami**. Zrcadlí se ale *tah, ne topologie*: na hrubší straně
zabere méně vrcholů. Gizmo, extrude, zkosení, škálování, rotace, CSG ani panel
Rozměry symetrii nemají — každá je vlastní operace.

### Přidání .p3d do scény

`Přidat .p3d + textury` naparsuje MLOD přímo v prohlížeči (stejný binární průchod jako
`parse_lods` v Pythonu), vezme první LOD, zahodí interior shell jako
`strip_interior`, neguje X a **přiloží kus do scény** — nenahradí ji. Materiály
se spárují podle cesty k textuře, nové se přidají.

**Ve stejném výběru můžeš přiložit i textury** (`.png/.jpg/.tga`) — napárují se
k materiálům podle jména souboru bez přípony: faca v p3d nese
`...\beerhop_co.paa`, soubor se jmenuje `beerhop_co.png`, takže sedí. Celý paket
se tím načte jednou akcí. Přiložený kus zůstane vybraný, dá se hned posunout
gizmem.

**Čte jen MLOD**, tedy zdrojový formát — v mod projektu to tak je, binarizuje se
až Addon Builderem při zabalení. p3d vytažené z PBO je ODOL a odmítne se
s vysvětlením. Textury módu jsou `.paa`, na obrázek v editoru je potřeba PNG.

## Klíčové konvence

- **flipX**: DayZ je levotočivý, WebGL pravotočivý — export neguje X, bake
  neguje zpět (flag `flipX: true` v JSON). Jinak by editor zrcadlil.
- **Materiály = selekce**: každá faca nese index materiálu {name, path};
  bake zapíše per-face texturu + rvmat (path `_co.paa` → `.rvmat`) a TAGG
  selekci se jménem materiálu. Jména ASCII.
- Visual LOD je oboustranný (interior shell) — řeší průhlednost pod úhlem
  u runtime-MLOD; geometry LOD jednostranný.

## Optimalizace sítě

### `tools/planar_remesh.py` — rovné plochy na minimum trojúhelníků

Rozdělí síť na maximální **rovinné záplaty** (stejná rovina, materiál,
orientace, a UV jako jediná afinní funkce polohy — pak je jakákoli triangulace
pixelově totožná), z každé nechá jen obrysové smyčky včetně děr, a
natrianguluje je od nuly. Rozsekaná čtvercová stěna skončí na dvou
trojúhelnících bez ohledu na to, jak jemně ji CSG rozdrobilo.

Nevznikají nové vrcholy: výstupní trojúhelníky používají původní souřadnice a
původní UV. Souřadnice se kvantizují na nanometry, takže orientace, kolinearita
i plocha jsou **celočíselné a přesné** — každá záplata musí doložit, že nová
triangulace pokrývá stejnou plochu a reprodukuje stejné obrysové hrany, jinak
zůstane tak, jak byla. Vrchol dělící rovnou hranu zmizí jen tehdy, když se na
tom shodnou *všechny* záplaty, které se ho dotýkají — proto se nemůže otevřít
spára. Posun je omezen na 1 nm proti tětivě (pod kvantizací float32, ve kterém
P3D souřadnice ukládá) a rozpočet z těchto posunů dává limit pro kontrolu
objemu a plochy. Průchody se opakují, dokud přinášejí víc než 1 %.

```
py tools/snap_planes.py vstup.json snap.json --snap=1e-6   # volitelný předkrok
py tools/planar_remesh.py snap.json vystup.json [--simplify=1e-6]
py tools/test_planar_remesh.py          # triangulátor + kostka 8x8 -> 12 tri
```

**`--simplify` = o kolik se smí posunout obrys**, když se maže nadbytečný vrchol.
Zvyšovat se dá bezpečně, protože geometrii jen *posouvá*, nikdy nemaže: každý
posun se měří proti tětivě včetně všech dřív pohlcených vrcholů (aby dlouhý
řetěz neujel) a vrchol zmizí jen se souhlasem všech záplat, takže síť zůstane
uzavřená. `SLIVER_H` k tomu **není** připojený — jeho zvýšení facety maže, a to
je jiná operace se slabší zárukou (viz níže).

### `tools/snap_planes.py` — přitáhnout plochy, co CSG nechalo o vlásek mimo

Booleovský řez posadí rovinu zlomek mikronu vedle stěny, se kterou měla být
zarovno, a ty dvě se pak nikdy nesloučí — jsou to opravdu různé roviny. Tenhle
krok posune *vrcholy* na jednu rovinu: jedna rovina = průmět na ni, dvě = na
jejich průsečnici, tři = do společného bodu. Vrchol, jehož roviny si odporují
nebo by musel cestovat dál než `--snap`, zůstane — a pak se ty plochy prostě
nesloučí, což je bezpečný výsledek. Pojistka odmítne zapsat, pokud by se
převrátila facета silnější než `--snap`.

Ty nanometrové tolerance **nejsou opatrný default, který by šel povolit** za
větší úsporu — drží celou metodu. Uvolnění `PLANE_TOL` prohlásí za součást roviny
i facety, které jsou od ní skutečně odkloněné; takové po promítnutí vyjde nulová
plocha a zahodí se jako tříska, čímž vznikne skutečná díra. Naměřeno: při
`PLANE_TOL` 1,5 µm spadla síť z 21 919 na 14 607 trojúhelníků a `verify_json`
našel paprsky mimo o **5 cm**. Slučovat plochy, které CSG nechalo o mikron mimo
rovinu, se vyplatí, ale musí se jim nejdřív přitáhnout vrcholy na jednu rovinu.

Když se rovinné plochy sloučit nedají, je to skoro vždy proto, že obrys má
skutečné rohy — u kazeťáku 12 520 z 13 120. Pak už polygony nežerou triangulace,
ale sama geometrie detailu (drážky mřížky, segmenty knoflíků, plytké výřezy).

### `tools/make_beerhop.py` + `tools/xsect.py` — chmelové hlávky

Tři hlávky ležící vedle sebe, každá jinak velká, jinak otočená a s rozhozenými
šupinami. Atlas `beerhop_co.png` je fotografický a **RGB bez alfy**, takže
listeny nelze vystřihnout jako billboardy — z každé kartičky by byl zelený
obdélník. Hlávka je proto uzavřené vřeteno a na něm šupiny jako šindele; každá
nese celý listen (stopkou nahoru), obdélníkové pozadí se neprozradí, protože je
stejně zelené, a tělo je namapované na tmavší čisté pozadí, takže mezery čtou
jako stín. **Albedo v atlasu končí na v = 0,6507** — níž je normálová mapa a dvě
grayscale; generátor to kontroluje a odmítne zapsat.

`xsect.py` testuje, že se **žádné dvě šupiny neprotínají** (trojúhelník-trojúhelník
na všech párech bez sdíleného vrcholu). Na pohled to nepoznáš a v DayZ se prolnuté
hrany projeví blikáním. Klíčové je `FLARE` — rozevřený volný okraj nemůže
proseknout šupinu pod sebou — a rozestup kusů; obojí je vyladěné na nulu.

```
py tools/make_beerhop.py out.json && py tools/xsect.py out.json
py mlod_edit.py bakenew out.json DZP_BeerHop.p3d 0.01
```

600 trojúhelníků, 696 bodů, 46 × 23 × 70 mm. `TEX_PATH` v generátoru je odhad
cesty v módu a chce zkontrolovat.

### `tools/uv_pack.py` — rozbalit a naskládat UV na čtverec

Model si přinese vlastní UV do hotového atlasu. Když ale chceš texturu
**vygenerovat** (třeba AI), potřebuješ opačně: čistou, hustotně rovnoměrnou
a naskládanou UV mapu na čtvercovém listu, do které se maluje.

```
py tools/uv_pack.py model.json out.json [--size=1024] [--pad=8] [--angle=40]
                                        [--max-aspect=N] [--planar] [--no-split]
                                        [--bbox-pack] [--no-key]
```

1. **ostrovy** — facy se slepí přes sdílené hrany, dokud se normály nerozejdou
   o víc než `--angle`. Zakřivený povrch (bok válce) zůstane **jeden** ostrov;
   s křivostí se vypořádá rozbalení.
2. **řez** — ostrov musí být topologicky disk, jinak ho do roviny nesložíš.
   Prstenec (bok válce má dva okraje) se rozstřihne po cestě mezi okraji. Řez se
   hledá jako *cut graph*: kostra duálního grafu určí, co se nestříhá, zbytek
   hran je šev, a slepé větve švu se oříznou. Střih se dělá zdvojením rohů
   (union-find nad rohy facet), takže se nemusí řešit, co je „na které straně".
3. **rozbalení** — **LSCM** (least squares conformal maps): na každý trojúhelník
   jedna Cauchy-Riemannova podmínka, dva vrcholy přibité, zbytek nejmenší
   čtverce. Bok válce se rozvine do obdélníku. Plochý kroužek naopak zůstane
   kroužkem — konformně to jinak nejde a je to správně, jen to žere obálku.
4. **dělení** — ostrov, který po rozbalení leží sám na sobě, nebo je moc dlouhý
   a úzký, se rozpůlí a zkusí znovu. Řeže se **po čtvercích sítě** (páry
   trojúhelníků sdílející úhlopříčku), jinak vyjde hranice zubatá — a zuby jsou
   stabilní, vyhlazování je neodstraní, protože každý zub má dva ze tří sousedů
   na své straně.
5. **hustota** — *všechny* ostrovy dostanou jedno společné měřítko metr → texel,
   takže textura má po celém modelu stejnou hustotu; měřítko se najde binárním
   hledáním jako největší, při kterém se to vejde.
6. **skládání** — podle **skutečného tvaru**, ne podle obdélníkové obálky, takže
   malý ostrov zaleze do díry ve velkém. Volné pozice se hledají korelací
   obsazenosti listu s maskou ostrova přes FFT (nula = vejde se). `--bbox-pack`
   vrátí starý skyline packer nad obálkami.
7. **gutter** — `--pad` texelů volno kolem každého ostrova **i u hranice listu**;
   bez toho při mipmapování prosákne barva přes šev.

Dlouhý pás určuje měřítko celé textury a pod ním zůstane prázdno, rozdělený se
skládá líp — ale každý řez je další šev. Proto se zkusí několik mezí poměru
stran (bez dělení, 4, 2.5, 1.6) a vezme se **ta nejmenší, která je na 95 %
nejlepší hustoty**: pár procent hustoty nestojí za hrst švů. `--max-aspect=N`
hledání přeskočí a vynutí jednu mez.

Nekontroluje se okem: žádné UV mimo ⟨0,1⟩, žádný texel nepatří dvěma ostrovům,
**žádný ostrov neleží sám na sobě**, žádný převrácený trojúhelník, a odstup mezi
ostrovy je opravdu aspoň `--pad` (měřeno erozí masky). Že ta kontrola umí
selhat, je ověřené — naskládáno s gutterem 1 a testováno na 8 hlásí 109 592
porušení.

**Kontrola „leží sám na sobě" je tam proto, že to dřív bylo rozbité a nikdo si
toho nevšiml.** Planární projekce složí bok válce sám do sebe a stará sada
kontrol to nechytla, protože testovala jen překryv *mezi* ostrovy. Změřeno na
modelech v repu (`--planar --no-split --bbox-pack` = staré chování):

| model | dřív | teď |
|---|---|---|
| `g_body.json` | 2 z 5 ostrovů přeložených, nejhorší **100 %** plochy dvakrát | 0 z 11, měřítko 7251 texelů/m, 52 % listu |
| `g_lid.json` | 2 z 5, nejhorší **100 %** | 0 z 11, 7807 texelů/m, 54 % listu |
| `joint4.json` | 1 ze 7, nejhorší **46 %** | 1 z 9 (0,34 %), 16 430 texelů/m, 64 % listu |

Sto procent znamená, že *každý* texel toho ostrova patřil dvěma trojúhelníkům —
na takový pás nešlo namalovat nic použitelného.

Výstup:

- `out.json` — model s přepsanými UV (bake přes `mlod_edit.py` funguje dál)
- `out_uv_layout.png` — **šablona k malování**: ostrovy barevně, drátěný model,
  čísla
- `out_uv_mask.png` — bílé ostrovy na černé, jako maska
- `out_uv_key.png` — tři pohledy na model obarvené **stejnými barvami jako
  ostrovy**; podle nich se pozná, který ostrov je která část věci. Čísluje se jen
  tam, kde je ostrov v daném pohledu opravdu vidět (přes přivrácené facy vážené
  promítnutou plochou).
- `out_uv_brief.md` — tabulka ostrovů (kam kouká, rozměr na listu, plocha,
  facet) plus hustota a gutter. **Tohle se hodí AI spolu s layoutem** — z obrázku
  samotného nepozná, že ostrov 5 je dno a ostrov 0 bok.

**Přepsáním UV přestane platit původní atlas** — nový model patří k nové textuře.

#### Póly: vějíř facet do jednoho bodu

Soustružená věc končí **vějířem facet do jednoho bodu** (hrot vejce, dno láhve,
kopulka víčka, ústí). Cylindrické mapování z takového vějíře udělá **řadu tenkých
jehliček** u kraje listu — do těch se nedá nic namalovat, hustota je tam
rozhozená a **průměrná hustota to ještě nadhodnotí**, protože jehličky žerou
texely, které se pak počítají do průměru (autorská mapa vejce hlásila 0,084 mm
na texel, ale tělo mělo reálně 0,12 mm).

Dvě řešení, obě funkční, liší se v tom, co zachovají:

1. **Kotouč ve vyhrazeném pruhu listu** (co dělají generátory) — vějíř se mapuje
   radiálně jako kotouč s koláčovými výseky. **Zachová `u` = jedno obtočení**,
   takže pás kolem dokola (kraslice) i etiketa na láhvi drží v jednom kuse.
   Vejce: 3 ostrovy, 0,091 mm na texel, 82 % listu. Láhev: 5 ostrovů,
   0,230 mm na texel, 81 % listu — a **pás s etiketou (v = 0..0,78) zůstal
   nedotčený**, pruh na kotouče se vzal z pásu víčka.
2. **Nechat rozbalit `uv_pack.py`** (LSCM) — z čepičky udělá kotouč sám a vyjde
   o pár procent vyšší hustota (vejce 0,109 mm na texel), ale mapování je jiné:
   vejce se rozpadne na 4 „pomerančové plátky", takže pás kolem dokola už se
   nedá namalovat jako pás. Pro věci bez obtáčeného motivu (drtička, joint) je
   tohle ta správná cesta.

Jinými slovy: **pás kolem dokola je cennější než pár procent hustoty.** Kdo maluje
kraslici nebo etiketu, chce variantu 1; kdo maluje šum a špínu, variantu 2.

#### `--seam-tol=5` — kolik hustoty dát za ušetřený šev

Ze všech variant se bere ta s **nejmenším počtem ostrovů**, která je ještě
v toleranci od nejlepší hustoty. Kolik ta tolerance má být, je vlastnost
předmětu: na láhvi jde etiketa kolem dokola a každý další šev ji přestřihne
(`--seam-tol=15` → 4 ostrovy místo 8 za 3 % hustoty), na vejci jsou to pihy
a šev nikdo nepozná (nech 5).

#### Šev jde po meridiánu, ne klikatě

Prstenec (plášť láhve, bok válce) se dá rozstřihnout kdekoliv a kostra duálního
grafu ho střihne, kde jí to vyjde — klikatě. Když má ostrov **přesně dva
okrajové cykly**, řez se proto nahradí **nejkratší cestou mezi nimi** (Dijkstra
po hranách, délka v metrech), což je na soustružené věci meridián. Na láhvi to
zvedlo hustotu z 3598 na 3832 texelů/m a zaplnění z 55 na 62 %, protože přímý
šev dá obdélníkový ostrov, který se skládá lépe.

#### Osa dělení: hledá se, protože jednoznačná není

Půlí se buď podle **světové osy s největším rozpětím** (deterministické, Python
i JS port dojdou ke stejnému řezu), nebo podle **hlavní osy z kovariance**.
Druhá často dělí lépe (čepička vejce 9163 vs 8334 texelů/m), ale polokoule ani
plný prstenec jednoznačnou hlavní osu **nemají** — dvě vlastní čísla jsou stejná
a výsledek pak závisí na zaokrouhlení. Zkusí se obě a vezme se lepší; proto se
taky na takovém tvaru může Python a JS rozejít.

#### `--keep-uv` — šablona z UV, které model už má

UV **nepřepisuje**: rozdělí stávající UV na ostrovy podle švů (facy patří k sobě,
když sdílí hranu se stejnými UV na obou koncích) a udělá z nich tu samou šablonu
a ty samé kontroly. Na to jsou dva důvody:

- U některých věcí je **autorské mapování lepší než cokoliv, co vymyslí automat**.
  Vejce je uzavřená plocha a klasická „mapa světa" (u = úhel kolem osy,
  v = skutečná délka po obrysu) dá jeden ostrov, jeden šev na spodku a 96 %
  listu; LSCM by ho rozřezal podél kostry vrcholů na roztřepený ostrov.
  Stejně tak láhev chce `u` = jedno obtočení kolem osy, aby se etiketa dala
  malovat bez zkreslení.
- Jde to použít jako **revizi ručního mapování** — projede stejné kontroly
  (překryv, gutter, převrácené facy, ostrov sám na sobě).

V tomhle režimu je „měřítko" jen převod UV → texel, takže se hustota počítá
zvlášť, z vyplněné plochy listu a povrchu modelu (vejce: 0,084 mm na texel).

### `tools/make_bottle.py` — skleněná láhev s korunkovým víčkem

    py tools/make_bottle.py glassbottle.json
    py mlod_edit.py bakenew glassbottle.json DZP_GlassBottle.p3d 0.36 --smooth=55 --solid
    py tools/uv_pack.py glassbottle.json glassbottle_uv.json --keep-uv

1107 bodů, 2097 trojúhelníků, 63,3 × 241,7 × 63,3 mm. Silueta je z fotky
(sodovková láhev: krátké hrdlo a **dlouhý přímý kónus** na tělo, ne pivní
vypoulená ramena). Z fotky ale šel vyčíst jen **poměr**, ne rozměry — je
272 × 800 px, rozmazaná a láhve se na ní dotýkají, takže automatické měření
obrysu prosakovalo do sousedních lahví a do etikety. Absolutní rozměry proto
drží původní `glassbottle.json`, aby se měřítko vůči jointu nezměnilo, a poměry
se ověřily překryvem obrysu na fotku ve měřítku 3,63 px/mm (hrdlo i kónus sedí).

Dvě skořápky v jednom meshi: láhev (24 segmentů) a víčko (63 = 3 na vroubek,
aby vroubek nebyl trojúhelníkový). Vroubky jsou
`r(uhel) = R - A*(1+cos(21*uhel))/2`, tedy 21 svislých žlábků po plášti, a
amplituda vyhasne u kopulky — právě tam se plech ohýbá dovnitř. Ústí je
zavřené plochým kotoučem: pod víčkem ho nikdo neuvidí.

UV: **z `uv_pack.py --seam-tol=15`** — 4 ostrovy, 0,261 mm na texel, 62 % listu:
plášť v jednom kuse s **meridiánovým švem** (etiketa se přes něj naváže) a tři
kotouče (dno, kopulka víčka, ústí). Proti tomuhle layoutu je namalovaná
`textures/bottle_zlutazgrynda_co.png`, ostrov po ostrovu.

Generátor sám umí i cylindrické mapování s kotouči pólů (pás těla `v = 0..0,78`,
pás víčka, kotouče v `v = 0,855..1,0`) — hodí se, když by etiketa musela sedět
na obtočení přesně; `uv_pack.py --keep-uv` z něj udělá šablonu. Do hry jde
varianta z LSCM.

### `tools/make_egg.py` — slepičí vejce

    py tools/make_egg.py egg.json [--poles=band]
    py mlod_edit.py bakenew egg.json DZP_Egg.p3d 0.058 --smooth=70 --solid
    py tools/uv_pack.py egg.json egg_uv.json --keep-uv

618 bodů, 1232 trojúhelníků, 57 × 43,5 mm, 55,7 cm³ (skutečné vejce téhle
velikosti má ~56,5 cm³, 58 g). Nejširší místo **není v půlce** — leží na 43 %
délky od tupého konce, a právě tím vejce vypadá jako vejce a ne jako citron.
Profil jsou proto dvě různé poloviny elipsoidu, které se v nejširším místě
potkají s vodorovnou tečnou (dR/dz = 0 z obou stran), takže přechod není vidět.
Exponent je 0,48 na tupém konci (o kousek plnější než elipsa) a 0,52 na
špičatém — čistá elipsa má tupý konec příliš ostrý.

Na skořápce není žádná geometrie navíc: všechny pihy patří textuře. Bake **musí**
být s `--smooth`, jinak je vejce facetované ať má segmentů kolik chce.

UV: **mapa světa + dva kotouče na hroty**, 3 ostrovy, 0,091 mm na texel,
82 % listu. `u` je jedno obtočení, takže **pás kolem dokola (kraslice) drží
v jednom kuse**; hroty jsou kotouče v pruhu `v = 0,88..1,0`, ne jehličky.
Tady se LSCM z `uv_pack.py` **nepoužívá** — rozpadl by vejce na čtyři plátky
a pás kolem dokola by se nedal namalovat jako pás (viz „Póly" u `uv_pack.py`).
`--poles=band` vrátí původní mapu bez kotoučů.

### `tools/refit_egg_uv.py` — přepočet textury na nové UV

Textury vejce namalované proti staré mapě světa (`textures/egg_kraslice_*`,
`egg_white`, `egg_orange`, `egg_dirty`) sedí na nové UV po přepočtu:

    py tools/refit_egg_uv.py textures/egg_kraslice_01_co.png ...

Pás se svisle stlačí na 88 %, takže motiv kolem dokola zůstane na stejném místě
na vejci, a **kotouče hrotů se dopočítají radiálním resamplem z toho samého
pásu jehlicek** — obsah hrotu se zachová, jen přestane být rozmazaný. Zbytek
vyhrazeného pruhu se vyplní průměrnou barvou skořápky u příslušného pólu, aby
při mipmapování neprosákla černá. Originály se odkládají do
`textures/_pre_uvfix/`.

### `tools/verify_json.py` — nezávislé ověření, že se nic nezměnilo

Nevěří účetnictví optimalizátoru. Vystřelí 40 000 náhodných paprsků zvenku
(první zásah musí být na stejné vzdálenosti) a vykreslí oba modely texturované
se z-bufferem z osmi směrů. Jednopixelový dither na hranách je při jiné
triangulaci nevyhnutelný, takže verdikt padá na *tvaru* rozdílů: maska se
eroduje, vlásečnice zmizí, skutečná plošná změna přežije.

```
py tools/verify_json.py a.json b.json textures/cassette_player_co.png --out=diff.png
```

### `tools/engrave.py` — gravírování do normálové mapy (**`flatten` nefunguje**)

Drobné popisky vyryté milimetr do panelů stály na kazeťáku ~37 % trojúhelníků
a pokrývaly 1,2 % povrchu. Barevný atlas ta písmena už kreslí, takže geometrie
zdvojovala; nesla jen hloubku — a `_nohq` byla úplně nevyužitá (přesně
128,128,255), takže hloubka měla kam jít zdarma.

```
py tools/engrave.py find    model.json
py tools/engrave.py bake    model.json nohq_in.png nohq_out.png [--flip-green]
py tools/engrave.py flatten model.json out.json    # pak pusť planar_remesh
```

**Pozor: `flatten` neprojde `verify_json` a nesmí se použít.** Tři pokusy, tři
selhání: klasifikace po vrcholech nezaručí, že placatí *uzavřený* výřez, takže
trhá povrch (bez limitu velikosti 1166 rozporů paprsků a 17241 plošných pixelů,
s limitem 6 mm ještě 122 a 3590). `find` a `bake` použitelné jsou — bake jen čte
hloubky. Korektní cesta by byla po dírách (smazat uzavřený výřez, obrubu
zatriangulovat), ta ale potřebuje sledování smyček nosných ploch, což na téhle
síti padalo u většiny rovin.

Zapékat se musí **první** — zplacatění tu geometrii zničí.

Klasifikace je **po vrcholech, ne po prvcích**: hledat výřezy jako spojité
ostrůvky na téhle síti nefunguje, protože písmena vyrytá do dvou panelů 2 mm od
sebe splynou v jeden ostrůvek přes schod mezi nimi, a ten ostrůvek není výřezem
ani jedné roviny. Každý vrchol se místo toho ptá, za kterou nosnou plochou leží
nejblíž; vrcholy patřící nosné ploše nebo dotýkající se facety na jiné vypadnou.
Tím zůstanou schody i všechny skutečné otvory. „Nosná" plocha se přitom pozná
podle největšího *spojitého* kusu, ne podle součtu — dna čtyřiceti písmen leží
v jedné rovině a dohromady mají větší plochu než panel.

Zplacatění pak vrcholy jen posune na jejich rovinu: dna splynou s panelem, kolmé
stěny se srazí na nulu a remesh je zahodí. Nic se nemaže, takže se síť nemůže
rozpadnout. Zkosené stěny se nesrazí — vyplní prstenec mezi obrubou a dnem — a
polovina jich vyjde obráceně, proto se jim srovná orientace podle panelu.

**Co odsud ověřit nejde:** jestli Arma čte tangentové Y nahoru nebo dolů. Na tom
záleží, jestli se gravírování jeví zapuštěné nebo vystouplé, a je to padesát na
padesát, dokud se na to někdo nepodívá ve hře. Proto `--flip-green`.

### `tools/verify_nohq.py` — stíná zapečená mapa jako geometrie?

`verify_json` na to nestačí: porovnává albedo, a zplacatělé gravírování má přesně
to albedo, co mělo — o tom zapékání je. Tohle vykreslí oba modely **osvětlené**,
originál s geometrickými normálami a zplacatělý s normálami ohnutými podle nohq.
Srovnání je záměrně volné: normálová mapa skutečný výřez pod ostrým úhlem
nenapodobí (žádná paralaxa, žádné zaclonění).

### `tools/optimize_json.py` — starší, opatrnější úklid po CSG

Maže vrcholy jeden po druhém uvnitř dokonale rovinné oblasti se shodným UV.
U CSG sítě se zastaví na každé T-junction, kterých je tam plno, takže celé
stěny nechá na stovkách trojúhelníků — `planar_remesh.py` ho nahrazuje.

---

### `tools/make_animals.py` — zvířata pro engine

    py tools/make_animals.py zajic [--shape] [--move]

Z cizích modelů v `models/<jméno>/src` udělá zvířata pro Velvet Engine: jednu síť s kostrou, čtyři úrovně detailu, váhy,
srst jako vrstvu v teple, pohyby a graf, který je střídá podle nálady. Bez přepínačů udělá všechno.

- `animals_mesh.py`: tabulka `ANIMALS` (kde má které zvíře klouby), síť, váhy, UV a úrovně (zjednodušuje je `tools/simplify`,
  poprvé `cargo build --release` v té složce)
- `animals_pose.py`, `animals_move.py`: pohyby. Co přišlo s modelem, se použije, zbytek je z klíčových póz; nohy drží na zemi
  a klouby v mezích dopočet končetin, a co by přesto zajelo do země, zvedne `dry`. Ven jde `anims/*.e3a`, graf `<jméno>.json` a `body.json` s rozměry a rychlostmi
  V pohybech jsou značky (`step`, `tear`, `chew`, `cud`, `gnaw`, `shake`, `rustle`): kdy dopadne noha, trhne se tráva nebo sklapnou
  čelisti; co je u nich slyšet, říká `marks` v `tools/make_fauna.py`
- `animals_mouth.py`: tlama, která se dá otevřít: řez mezi pysky, patro, jazyk a zuby
- `animals_iron.py`: vyžehlí z vah záhyby, do kterých by se kůže skládala v pohybu; síť sama o záhyby a obrácené normály přijde
  v `unfolded` a `righted` z `animals_mesh.py`
- `animals_check.py`: projde každý snímek a vypíše, co se boří do země nebo do těla, kde se kůže trhá a kde sebou kloub škubne
- `animals_photo.py`: srst z fotografií skutečných zvířat. Tabulka `VIEWS` má u každého zvířete fotku, obrys a ručně označené
  body na fotce i na modelu, podle nich se fotka ohne na tělo; co na ní není vidět, dostane kousky srsti ze záběrů zblízka (`FUR`)
- `animals_coat.py`: textury. Poskládá srst z fotek a dokreslí oči, čumáky, kopyta, rohy a místa, která fotka nemá

Do hry je dá `tools/make_fauna.py` v repozitáři enginu; tam jsou i povahy. Mezivýsledky jsou v `models/.animals`, smazat se můžou,
kromě složek `photos` a `sounds`: v nich jsou stažené fotky a nahrávky. Fotky jsou volné (volné dílo nebo CC0), odkud která je,
říká `SOURCES` v `animals_photo.py`; nahrávky má na starosti `tools/make_animal_sounds.py` v repozitáři enginu.

## Adresáře

- `tools/` — optimalizace a ověření (`planar_remesh.py`, `verify_json.py`,
  `strip_hidden.py`, `optimize_json.py`, `test_planar_remesh.py`), parametrický
  generátor kazeťáku (`make_cassette_p3d.py`), náhledový renderer
  (`render_mlod.py`, `preview.py`), analýza atlasu s detekcí prvků
  (`analyze_atlas.py`, `crop_grid.py`)
- `textures/` — textury kazeťáku (co/nohq/smdi PNG + rvmat)
- `models/` — DZP_CassettePlayer.p3d (aktuální model)
- `editor/` — vygenerovaný kazetak_editor.html (regenerovatelný exportem)
