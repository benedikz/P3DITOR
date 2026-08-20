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
UV z atlasu, import/export .json, **přidání .p3d do scény**, **zrcadlení výběru
a symetrie při sochání**, podlahová mřížka 1 cm.

**UV dump z menu** — v panelu atlasu je `Rozbalit a stáhnout UV` (list / gutter /
úhel). Je to port `tools/uv_pack.py` do JS a dává stejná čísla: na chmelových
hlávkách 174 ostrovů, 9492 vs 9540 texelů/m (rozdíl je granularita binárního
hledání), kontroly nulové, 555 ms. Stáhne `*_uv_layout.png` a `*_uv_mask.png`
a **přepíše UV modelu**.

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
py mlod_edit.py bakenew out.json RPL_BeerHop.p3d 0.01
```

600 trojúhelníků, 696 bodů, 46 × 23 × 70 mm. `TEX_PATH` v generátoru je odhad
cesty v módu a chce zkontrolovat.

### `tools/uv_pack.py` — rozbalit a naskládat UV na čtverec

Model si přinese vlastní UV do hotového atlasu. Když ale chceš texturu
**vygenerovat**, potřebuješ opačně: čistou, hustotně rovnoměrnou a naskládanou
UV mapu na čtvercovém listu, do které se maluje.

```
py tools/uv_pack.py model.json out.json [--size=1024] [--pad=8] [--angle=40]
```

1. **ostrovy** — facy se slepí přes sdílené hrany, dokud se normály nerozejdou
   o víc než `--angle`; rovná šupina zůstane jeden ostrov, zakřivený válec se
   rozpadne na pásy
2. **rozbalení** — projekce do roviny průměrné normály + otočení podle hlavní
   osy (PCA), aby obálka byla nejmenší
3. **hustota** — *všechny* ostrovy dostanou jedno společné měřítko metr → texel,
   takže textura má po celém modelu stejnou hustotu; měřítko se najde binárním
   hledáním jako největší, při kterém se to vejde
4. **skládání** — skyline packer, ostrov smí ležet i na boku
5. **gutter** — `--pad` texelů volno kolem každého ostrova **i u hranice listu**;
   bez toho při mipmapování prosákne barva přes šev

Nekontroluje se okem: žádné UV mimo ⟨0,1⟩, žádný texel nepatří dvěma ostrovům,
a odstup mezi ostrovy je opravdu aspoň `--pad` (měřeno erozí masky). Že ta
kontrola umí selhat, je ověřené — naskládáno s gutterem 1 a testováno na 8 hlásí
109 592 porušení.

Výstup: model s přepsanými UV, `*_uv_layout.png` (ostrovy + drátěný model +
čísla) a `*_uv_mask.png` (bílé ostrovy na černé). Na kazeťákových hlávkách:
174 ostrovů, 0,105 mm na texel, 91,8 % listu obsazeno obálkami.

**Přepsáním UV přestane platit původní atlas** — nový model patří k nové textuře.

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

## Adresáře

- `tools/` — optimalizace a ověření (`planar_remesh.py`, `verify_json.py`,
  `strip_hidden.py`, `optimize_json.py`, `test_planar_remesh.py`), parametrický
  generátor kazeťáku (`make_cassette_p3d.py`), náhledový renderer
  (`render_mlod.py`, `preview.py`), analýza atlasu s detekcí prvků
  (`analyze_atlas.py`, `crop_grid.py`)
- `textures/` — textury kazeťáku (co/nohq/smdi PNG + rvmat)
- `models/` — RPL_CassettePlayer.p3d (aktuální model)
- `editor/` — vygenerovaný kazetak_editor.html (regenerovatelný exportem)
