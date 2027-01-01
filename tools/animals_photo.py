"""Coats from photographs for animals_coat.py: a picture of a real animal is bent onto the model by marks set by hand, and what
it does not show gets fur cut out of close pictures, laid the way the hair grows.

The photographs are free (public domain or CC0); SOURCES says where each is from. They lie in models/.animals/photos.
"""
import numpy as np
from numba import njit, prange
from PIL import Image, ImageDraw
from scipy.interpolate import RBFInterpolator
from scipy.ndimage import binary_dilation, binary_erosion, distance_transform_edt, gaussian_filter, map_coordinates, zoom
from scipy.sparse import coo_matrix, diags
from scipy.spatial import cKDTree

from animals_mesh import ROOT, unit

PHOTOS = ROOT / "models/.animals/photos"
COMMONS = "https://commons.wikimedia.org/wiki/File:"
SOURCES = {
    "wolf_run": ("Canis_lupus_baileyi_running.jpg", "Jim Clark, USFWS", "public domain"),
    "wolf_front": ("Front_view_of_a_resting_Canis_lupus_ssp.jpg", "Gary Kramer, USFWS", "public domain"),
    "wolf_fur": ("Canis_lupus_siberia_fur_skin.jpg", "Mickey Bohnacker", "public domain"),
    "hare_oulu": ("Lepus_europaeus_Oulu_20130716.JPG", "Estormiz", "CC0"),
    "hare_field": ("Feldhase,_European_hare,_Lepus_europaeus.jpg", "5snake5", "CC0"),
    "deer_stag": ("Red_deer_stag_(1).jpg", "Nat Edwards", "public domain"),
    "deer_13": ("Cervus_elaphus_13.jpg", "Wikimedia Commons", "public domain"),
    "cow_ceska": ("Cesky_strakaty_krava.jpg", "Josef Kučera", "public domain"),
    "cow_simm": ("Simmental_cattle.jpg", "Titus Tscharntke", "public domain"),
    "cow_hide": ("Cow_hide_(20793787199).jpg", "Rob Mitchell", "CC0"),
    "tabby_side": ("Blotched_tabby_bullseye.jpg", "ContraCircuit", "CC0"),
    "tabby_face": ("Young_tabby_cat_keeping_watch.jpg", "W.carter", "CC0"),
    "ginger_a": ("Ginger_european_cat.jpg", "Lance 94 (Sebastian Rosa)", "CC0"),
    "ginger_face": ("Orange_Tabby,_Staring.jpg", "Whtwtr", "CC0"),
    "bw_top": ("Black_and_white_cat_from_top.jpg", "AnatGutman", "CC0"),
    "bw_kaya": ("Kaya_the_tuxedo_cat.jpg", "Manunitedskm", "public domain"),
}

# ---------------------------------------------------------------- what to take from where
#
# of:      "side" looks along x, marks are ((z, y), (px, py)); "front" along z, marks are ((x, y), (px, py))
# faces:   which way the animal looks in the picture, -1 left, 1 right (side only)
# outline: what of the picture is the animal; holes: what in it is not
# chains:  limbs by the joints of their bones: first joint, and where each joint up to the end is in the picture; "wide" says how
#          many dots a metre across has
# tones:   bones whose plain colour comes from a rectangle
# green:   plants in front are left out by their colour
# like:    rectangles of other pictures whose colours it gets, dark for dark and light for light
# calm:    how far its colours are drawn to the usual ones of the animal, against the blue of shade and the colour noise of small
#          pictures; hue: what those are where it is dark and where it is light, else those of the picture itself; split: from
#          how bright to how bright the one becomes the other
# even:    how much of the light and shade over large parts of it is taken out
# crisp:   its marks have sharp edges, they are not run together where the picture is drawn out
# deep:    how much of the brightness of black hair is true, for pictures taken with a flash
# gain:    how bright the coat truly is beside the picture; sun: how much of the light from above to take out

VIEWS = {
    "vlk": [
        dict(photo="wolf_run", of="side", faces=-1, gain=0.84, sun=0.10, hair=0.010, calm=0.5, hue=((1.24, 1.0, 0.76), (1.12, 1.0, 0.88)),
             outline=[(520, 968), (560, 932), (620, 880), (652, 800), (692, 725), (748, 672), (760, 560), (785, 532), (832, 575), (848, 612), (880, 570), (920, 540), (948, 572), (965, 640), (1060, 668), (1200, 698), (1500, 704), (1900, 702),
                      (2060, 728), (2148, 790), (2245, 900), (2295, 1000), (2315, 1120), (2375, 1205), (2490, 1325), (2555, 1505), (2530, 1512), (2400, 1470), (2250, 1370), (2180, 1275), (2110, 1225), (2050, 1300), (2050, 1460), (1975, 1555), (1885, 1645), (1830, 1715),
                      (1770, 1690), (1805, 1640), (1905, 1560), (1965, 1480), (1935, 1350), (1885, 1250), (1830, 1210), (1780, 1250), (1640, 1262), (1635, 1400), (1605, 1545), (1700, 1580), (1785, 1575), (1795, 1600), (1740, 1620), (1560, 1630), (1535, 1590), (1515, 1400),
                      (1485, 1285), (1340, 1285), (1200, 1225), (1060, 1150), (940, 1090), (860, 1005), (845, 900), (760, 915), (700, 975), (600, 990), (530, 980)],
             holes=[[(700, 820), (725, 808), (760, 815), (755, 840), (715, 845)]],
             marks=[((0.875, 0.617), (525, 965)), ((0.86, 0.645), (570, 925)), ((0.772, 0.724), (730, 830)), ((0.80, 0.745), (672, 780)), ((0.745, 0.80), (740, 690)), ((0.68, 0.80), (870, 690)),
                    ((0.855, 0.603), (580, 988)), ((0.80, 0.61), (700, 962)), ((0.745, 0.63), (800, 895)), ((0.645, 0.645), (905, 905)), ((0.63, 0.60), (880, 1010)),
                    ((0.50, 0.525), (1060, 1150)), ((0.415, 0.55), (1250, 1090)), ((0.43, 0.44), (1210, 1225)), ((0.315, 0.415), (1540, 1230)), ((0.37, 0.41), (1400, 1280)),
                    ((0.60, 0.825), (1010, 655)), ((0.50, 0.82), (1130, 690)), ((0.33, 0.803), (1350, 703)), ((0.10, 0.788), (1600, 702)), ((-0.10, 0.785), (1830, 702)), ((-0.25, 0.745), (2010, 718)), ((-0.33, 0.735), (2160, 815)),
                    ((-0.37, 0.55), (2195, 1090)), ((0.20, 0.42), (1640, 1262)), ((0.10, 0.42), (1698, 1262)), ((-0.13, 0.455), (1830, 1220)), ((-0.245, 0.42), (1930, 1230)), ((-0.255, 0.685), (2050, 880))],
             chains={"hind_": (2, [(1930, 1230), (2015, 1475), (1865, 1635), (1825, 1670), (1785, 1695)], 1200), "fore_": (2, [(1555, 1230), (1570, 1590), (1700, 1603), (1745, 1600), (1785, 1595)], 1250),
                     "tail": (0, [(2225, 1000), (2292, 1150), (2385, 1310), (2520, 1475)], (700, 1150, 1400, 450)), "ear_": (0, [(805, 685), (795, 640), (785, 595), (775, 545)], 900), "jaw": (0, [(905, 880), (790, 850)], 450)}),
        dict(photo="wolf_front", of="front", gain=0.84, sun=0.0, hair=0.006, match=0.6, calm=0.5, hue=((1.18, 1.0, 0.82), (1.11, 1.0, 0.89)),
             outline=[(1500, 600), (1400, 680), (1320, 850), (1280, 1050), (1250, 1350), (1230, 1700), (1180, 2000), (1250, 2400), (1450, 2700), (1750, 2900), (2000, 2990), (2300, 2900), (2600, 2700), (2850, 2450), (2990, 2250), (2950, 1950), (2880, 1650), (2930, 1450),
                      (2975, 1150), (2940, 950), (2870, 810), (2780, 775), (2650, 850), (2480, 1040), (2300, 1100), (2100, 1080), (1900, 1060), (1810, 1000), (1700, 800), (1620, 650)],
             holes=[[(1610, 1830), (1680, 1795), (1750, 1810), (1775, 1900), (1700, 1920), (1640, 1890)], [(2220, 1900), (2260, 1850), (2330, 1840), (2405, 1870), (2370, 1910), (2280, 1950), (2230, 1960)]],
             marks=[((-0.047, 0.728), (1700, 1838)), ((0.047, 0.728), (2265, 1872)), ((0, 0.728), (1990, 1860)), ((0, 0.685), (1975, 2130)), ((-0.02, 0.632), (1782, 2580)), ((0.02, 0.632), (2125, 2580)), ((0, 0.648), (1960, 2450)), ((0, 0.612), (1935, 2745)), ((0, 0.60), (1950, 2800)),
                    ((0, 0.57), (1990, 2890)), ((-0.045, 0.60), (1600, 2560)), ((0.045, 0.60), (2370, 2600)), ((-0.12, 0.71), (1260, 1950)), ((0.12, 0.71), (2850, 1980)), ((-0.085, 0.64), (1370, 2350)), ((0.085, 0.64), (2720, 2400)),
                    ((-0.125, 0.89), (1500, 610)), ((0.125, 0.89), (2785, 785)), ((-0.035, 0.83), (1830, 1060)), ((0.035, 0.83), (2470, 1060)), ((-0.108, 0.79), (1290, 1350)), ((0.108, 0.79), (2920, 1470)), ((0, 0.833), (2140, 1085)), ((0, 0.77), (2070, 1550))]),
    ],
    "krava": [
        dict(photo="cow_ceska", of="side", faces=1, gain=0.84, sun=0.16, hair=0.010, calm=0.5, hue=((1.55, 0.84, 0.61), (1.04, 1.0, 0.96)), crisp=True,
             outline=[(46, 130), (60, 104), (90, 88), (120, 81), (150, 79), (185, 82), (210, 87), (290, 92), (330, 89), (400, 84), (460, 84), (500, 74), (545, 66), (572, 55), (574, 42), (585, 37), (596, 44), (612, 56), (632, 68), (650, 86), (672, 98), (690, 112), (692, 126), (682, 140), (668, 143), (640, 150), (620, 152), (615, 170), (596, 180), (572, 184),
                      (555, 190), (550, 215), (546, 245), (533, 280), (515, 300), (495, 314), (470, 320), (452, 316), (445, 345), (436, 365), (432, 400), (430, 425), (440, 448), (415, 448), (407, 425), (409, 380), (404, 340), (402, 305), (340, 299), (270, 311), (240, 305), (200, 297),
                      (195, 275), (170, 268), (140, 280), (115, 310), (98, 325), (92, 345), (88, 390), (93, 430), (68, 428), (62, 390), (54, 340), (50, 320), (64, 285), (62, 255), (52, 200)],
             holes=[[(541, 62), (556, 62), (580, 86), (612, 104), (623, 106), (632, 92), (643, 74), (664, 88), (650, 102), (640, 118), (637, 130), (637, 174), (625, 174), (620, 130), (606, 118), (574, 104), (572, 165), (555, 172), (551, 95)], [(572, 70), (590, 74), (592, 96), (580, 94)], [(614, 78), (634, 78), (634, 88), (614, 88)]],
             marks=[((-0.72, 1.37), (88, 90)), ((-0.50, 1.40), (140, 80)), ((-0.30, 1.37), (200, 86)), ((0, 1.355), (290, 92)), ((0.25, 1.375), (360, 88)), ((0.58, 1.40), (430, 84)), ((0.87, 1.37), (497, 76)), ((1.08, 1.395), (552, 64)), ((1.33, 1.50), (580, 42)),
                    ((-0.84, 1.10), (46, 165)), ((-0.79, 0.80), (64, 265)), ((-0.78, 0.68), (55, 310)), ((-0.30, 0.635), (200, 296)), ((0, 0.53), (262, 310)), ((0.25, 0.575), (330, 300)), ((0.47, 0.615), (397, 303)), ((0.85, 0.54), (480, 319)), ((0.95, 0.63), (518, 297)), ((1.0, 0.76), (541, 255)), ((1.10, 0.92), (549, 212)),
                    ((-0.42, 0.76), (170, 266)), ((0.645, 0.70), (428, 290)), ((0.73, 0.89), (455, 245)), ((-0.64, 1.055), (100, 170)), ((-0.51, 0.80), (145, 262)),
                    ((1.425, 1.268), (622, 84)), ((1.655, 1.06), (689, 122)), ((1.645, 1.10), (680, 107)), ((1.45, 1.40), (615, 58)), ((1.50, 1.30), (643, 78)), ((1.55, 1.20), (660, 93)), ((1.58, 0.99), (670, 142)), ((1.42, 1.01), (640, 148)), ((1.27, 1.05), (600, 177)), ((1.30, 1.20), (590, 115)), ((1.50, 1.05), (655, 138))],
             chains={"hind_": (2, [(150, 262), (73, 335), (79, 415), (85, 438)], 270), "fore_": (2, [(419, 290), (421, 365), (421, 425), (430, 446)], 290)},
             tones={"ear_": (560, 62, 572, 75), "tail": (60, 120, 90, 150)}),
    ],
    "zajic": [
        dict(photo="hare_oulu", of="side", faces=1, calm=0.55, hue=((1.32, 0.98, 0.70), (1.20, 1.0, 0.80)), gain=1.0, sun=0.08, hair=0.006, green=True,
             outline=[(1660, 800), (1650, 830), (1625, 900), (1600, 1005), (1500, 1065), (1400, 1105), (1250, 1205), (1100, 1305), (1000, 1375), (900, 1445), (800, 1545), (742, 1640), (728, 1750), (742, 1840), (860, 1860), (1000, 1830), (1150, 1800), (1300, 1760), (1330, 1710), (1480, 1665), (1560, 1620), (1550, 1720), (1580, 1860), (1600, 1930), (1630, 1850),
                      (1650, 1720), (1690, 1620), (1790, 1560), (1845, 1450), (1855, 1300), (1835, 1160), (1830, 1105), (1900, 1095), (1945, 1045), (1965, 1000), (1945, 950), (1910, 880), (1860, 825), (1800, 792), (1730, 785), (1735, 650), (1700, 540), (1620, 500), (1585, 530), (1575, 640), (1600, 720), (1650, 780)],
             holes=[[(1745, 870), (1790, 862), (1812, 890), (1795, 925), (1755, 925)]],
             marks=[((0.301, 0.104), (1780, 890)), ((0.285, 0.165), (1800, 792)), ((0.31, 0.135), (1860, 825)), ((0.325, 0.10), (1915, 890)), ((0.336, 0.06), (1960, 992)), ((0.327, 0.04), (1935, 1045)), ((0.30, 0.03), (1870, 1098)), ((0.25, 0.055), (1730, 1060)), ((0.225, 0.058), (1800, 1140)),
                    ((0.235, 0.104), (1660, 930)), ((0.245, 0.153), (1650, 830)), ((0.232, 0.155), (1610, 1000)), ((0.16, 0.197), (1480, 1072)), ((0.07, 0.232), (1290, 1185)), ((-0.03, 0.235), (1080, 1320)), ((-0.10, 0.205), (900, 1447)), ((-0.15, 0.15), (770, 1595)), ((-0.168, 0.10), (733, 1720)), ((-0.15, 0.05), (765, 1840)),
                    ((0.175, 0.05), (1845, 1330)), ((0.13, 0.035), (1750, 1575)), ((0.06, 0.07), (1480, 1660)), ((0.02, 0.10), (1320, 1705)), ((0.123, 0.095), (1700, 1340)), ((-0.125, 0.107), (850, 1700)), ((-0.007, 0.06), (1270, 1745)), ((-0.08, 0.04), (950, 1820))],
             chains={"fore_": (1, [(1700, 1340), (1600, 1520), (1595, 1800), (1605, 1860), (1610, 1900)], 3200), "ear_": (0, [(1690, 770), (1680, 715), (1650, 610), (1620, 510)], 2400)},
             tones={"hind_3": (880, 1700, 1000, 1780), "hind_4": (1570, 1650, 1640, 1780)}),
    ],
    "jelen": [
        dict(photo="deer_13", of="side", faces=-1, gain=0.74, sun=0.05, hair=0.012, even=0.55, calm=0.75, hue=((1.24, 0.98, 0.78), (1.22, 0.99, 0.79)),
             outline=[(124, 490), (130, 470), (150, 452), (165, 434), (180, 421), (200, 413), (215, 425), (245, 445), (270, 465), (300, 468), (358, 461), (425, 456), (470, 472), (497, 497), (506, 540), (508, 590), (520, 625), (540, 690), (547, 728), (536, 730), (527, 700), (505, 635), (480, 600), (455, 582), (437, 564),
                      (400, 573), (367, 598), (316, 615), (290, 614), (275, 640), (258, 680), (232, 728), (212, 760), (202, 758), (218, 722), (244, 672), (258, 625), (250, 607), (213, 582), (183, 548), (170, 508), (150, 502), (130, 498)],
             marks=[((1.455, 1.28), (127, 487)), ((1.40, 1.34), (140, 468)), ((1.30, 1.45), (165, 437)), ((1.24, 1.50), (180, 424)), ((1.17, 1.535), (203, 416)), ((1.41, 1.21), (140, 500)), ((1.30, 1.225), (163, 502)), ((1.15, 1.13), (177, 525)), ((1.08, 0.98), (186, 550)),
                    ((0.98, 0.83), (204, 573)), ((0.80, 0.74), (230, 593)), ((0.68, 0.69), (255, 605)), ((1.225, 1.437), (189, 451)), ((1.05, 1.46), (240, 447)), ((0.90, 1.37), (264, 466)), ((0.65, 1.30), (290, 472)), ((0.50, 1.31), (305, 469)), ((0.20, 1.27), (358, 464)), ((-0.10, 1.275), (425, 459)),
                    ((-0.33, 1.24), (469, 476)), ((-0.45, 1.13), (493, 500)), ((-0.50, 1.0), (503, 535)), ((-0.46, 0.72), (506, 595)), ((0.45, 0.665), (300, 612)), ((0.18, 0.635), (345, 605)), ((0, 0.67), (385, 581)), ((-0.12, 0.72), (425, 565)), ((0.615, 0.955), (262, 545)), ((0.53, 0.70), (278, 600)),
                    ((-0.295, 1.03), (462, 520)), ((-0.25, 0.73), (468, 577))],
             chains={"hind_": (2, [(470, 578), (514, 628), (536, 704), (542, 730)], 230), "fore_": (2, [(278, 600), (252, 674), (224, 727), (210, 756)], 230)},
             tones={"ear_": (245, 470, 265, 500)}),
    ],
}

# Cats share pictures, so their marks have names: in the picture and on each of the three.
CAT_SIDE = {
    "nose": (405, 418), "brow": (399, 329), "forehead": (400, 274), "ear_front": (420, 217), "eye": (453, 329), "lip": (428, 444), "jaw_under": (549, 418), "throat": (604, 458), "chest1": (638, 521), "chest2": (672, 617), "chest3": (727, 741),
    "chest4": (809, 823), "nape": (604, 131), "neck1": (713, 192), "neck2": (768, 247), "neck3": (864, 322), "back1": (960, 360), "back2": (1097, 392), "back3": (1235, 412), "back4": (1372, 437), "back5": (1481, 481), "rump": (1550, 550), "buttock": (1600, 741),
    "elbow": (1022, 809), "belly1": (1097, 829), "belly2": (1193, 877), "flank": (1290, 935), "knee": (1420, 830), "hip": (1495, 604), "shoulder": (810, 560), "foreleg": (935, 800)}
CAT_SIDES = {
    "kocka": dict(nose=(0.300, 0.2165), brow=(0.2945, 0.247), forehead=(0.287, 0.277), ear_front=(0.272, 0.291), eye=(0.283, 0.2465), lip=(0.287, 0.206), jaw_under=(0.235, 0.2065), throat=(0.21, 0.208), chest1=(0.185, 0.19), chest2=(0.17, 0.175),
                  chest3=(0.152, 0.158), chest4=(0.14, 0.14), nape=(0.228, 0.297), neck1=(0.195, 0.291), neck2=(0.165, 0.286), neck3=(0.12, 0.29), back1=(0.085, 0.29), back2=(0.04, 0.304), back3=(-0.01, 0.308), back4=(-0.06, 0.302), back5=(-0.11, 0.291),
                  rump=(-0.15, 0.266), buttock=(-0.155, 0.19), elbow=(0.083, 0.125), belly1=(0.055, 0.133), belly2=(0.01, 0.129), flank=(-0.04, 0.119), knee=(-0.065, 0.143), hip=(-0.11, 0.223), shoulder=(0.121, 0.191), foreleg=(0.112, 0.13)),
    "kocka2": dict(nose=(0.283, 0.2195), brow=(0.273, 0.247), forehead=(0.266, 0.272), ear_front=(0.249, 0.284), eye=(0.262, 0.2425), lip=(0.272, 0.208), jaw_under=(0.24, 0.203), throat=(0.212, 0.203), chest1=(0.197, 0.19), chest2=(0.183, 0.17),
                   chest3=(0.162, 0.143), chest4=(0.138, 0.123), nape=(0.215, 0.295), neck1=(0.19, 0.288), neck2=(0.165, 0.277), neck3=(0.13, 0.264), back1=(0.10, 0.264), back2=(0.055, 0.275), back3=(0.005, 0.285), back4=(-0.05, 0.281), back5=(-0.10, 0.263),
                   rump=(-0.135, 0.232), buttock=(-0.137, 0.15), elbow=(0.065, 0.123), belly1=(0.045, 0.119), belly2=(0, 0.12), flank=(-0.035, 0.117), knee=(-0.061, 0.125), hip=(-0.091, 0.205), shoulder=(0.125, 0.178), foreleg=(0.098, 0.12)),
}
# Of a face from the front; what has a left and a right is given as the picture shows it, the animal has both alike.
GINGER = {"eye": ((583, 658), (1296, 617)), "between": (940, 640), "bridge": (860, 860), "nose": ((660, 990), (940, 1000)), "under": (784, 1166), "lip": (830, 1290), "chin": (930, 1460), "pad": ((560, 1230), (1180, 1230)), "cheek": ((315, 680), (1750, 720)),
          "low": ((330, 1010), (1640, 1070)), "ear_in": ((686, 185), (1317, 160)), "ear_out": ((425, 390), (1714, 440)), "top": (1015, 140), "brow": (985, 400), "tip": ((330, -60), (1900, -120))}
KAYA = {"eye": ((549, 284), (668, 281)), "between": (608, 286), "bridge": (606, 325), "nose": ((596, 355), (625, 355)), "under": (613, 374), "lip": (613, 394), "chin": (613, 416), "pad": ((561, 379), (665, 374)), "cheek": ((446, 296), (768, 296)),
        "low": ((465, 352), (760, 343)), "ear_in": ((537, 158), (670, 153)), "ear_out": ((478, 231), (744, 217)), "top": (606, 153), "brow": (606, 212), "tip": ((456, 116), (742, 106))}
CAT_FACES = {
    "kocka": dict(eye=(0.0225, 0.2475), between=0.2475, bridge=0.232, nose=(0.005, 0.219), under=0.213, lip=0.209, chin=0.192, pad=(0.015, 0.213), cheek=(0.05, 0.255), low=(0.04, 0.226), ear_in=(0.018, 0.30), ear_out=(0.05, 0.285), top=0.30, brow=0.275, tip=(0.047, 0.314)),
    "kocka2": dict(eye=(0.0225, 0.2425), between=0.2425, bridge=0.231, nose=(0.005, 0.220), under=0.2145, lip=0.207, chin=0.195, pad=(0.0155, 0.209), cheek=(0.042, 0.245), low=(0.036, 0.222), ear_in=(0.018, 0.293), ear_out=(0.045, 0.265), top=0.295, brow=0.27, tip=(0.043, 0.306)),
    "kocka3": dict(eye=(0.0245, 0.3055), between=0.3055, bridge=0.293, nose=(0.005, 0.281), under=0.276, lip=0.2655, chin=0.255, pad=(0.014, 0.269), cheek=(0.049, 0.31), low=(0.04, 0.285), ear_in=(0.022, 0.353), ear_out=(0.05, 0.325), top=0.353, brow=0.33, tip=(0.05, 0.38)),
}


def faced(on, spots):
    """marks of a face: what is in the middle has one number, what is twice has two"""
    out = []
    for k, v in on.items():
        out += [((-v[0], v[1]), spots[k][0]), (v, spots[k][1])] if np.ndim(v) else [((0, v), spots[k])]
    return out


TABBY_SIDE = dict(photo="tabby_face", of="side", faces=-1, sun=0.05, hair=0.006, even=0.5, calm=0.8, hue=((1.12, 0.98, 0.90), (1.17, 1.0, 0.83)),
                  outline=[(405, 420), (397, 390), (395, 300), (417, 224), (440, 206), (411, 120), (440, 127), (530, 152), (604, 134), (660, 148), (713, 194), (768, 249), (815, 287), (864, 324), (960, 363), (1097, 395), (1235, 415), (1372, 440), (1481, 484), (1550, 553), (1589, 631), (1600, 741), (1592, 850), (1640, 900),
                           (1720, 950), (1800, 1020), (1800, 1043), (1650, 1043), (1560, 1010), (1510, 960), (1490, 990), (1440, 1070), (1400, 1103), (1340, 1098), (1325, 1050), (1370, 980), (1317, 946), (1276, 929), (1193, 874), (1097, 826), (1022, 809), (1003, 900), (993, 1060), (985, 1160), (950, 1203), (870, 1193), (852, 1150),
                           (882, 1080), (852, 950), (811, 825), (729, 741), (674, 617), (640, 521), (602, 455), (549, 418), (473, 438), (430, 443)],
                  holes=[[(775, 268), (832, 290), (802, 342), (702, 488), (650, 502), (642, 602), (612, 602), (606, 448)], [(425, 308), (475, 308), (475, 352), (425, 352)]], tones={"ear_": (560, 150, 640, 200)})
TABBY_LIMBS = {"hind_": (2, [(1435, 735), (1495, 945), (1385, 1080), (1335, 1085)], 2500), "fore_": (2, [(935, 800), (940, 1070), (905, 1160), (870, 1185)], 2800), "tail": (0, [(1577, 830), (1580, 950), (1646, 993), (1728, 1012), (1800, 1032)], 2300)}
GINGER_FACE = dict(photo="ginger_face", of="front", sun=0.0, hair=0.004,
                   outline=[(300, 10), (400, 10), (560, 100), (690, 180), (850, 140), (1050, 125), (1200, 140), (1320, 150), (1450, 60), (1550, 10), (1890, 10), (1790, 300), (1720, 460), (1755, 700), (1735, 830), (1635, 1080), (1570, 1280), (1350, 1400), (1050, 1465), (900, 1475), (700, 1390), (500, 1270), (360, 1130), (325, 900), (320, 650), (425, 400), (350, 200)],
                   holes=[[(470, 560), (600, 570), (690, 650), (680, 740), (560, 720), (480, 670)], [(1120, 640), (1250, 530), (1400, 495), (1470, 560), (1430, 690), (1240, 735), (1140, 710)]])
GINGER_COAT = [("ginger_face", (200, 1480, 800, 1900)), ("ginger_face", (330, 760, 600, 950)), ("ginger_face", (1150, 820, 1600, 960)), ("ginger_face", (1000, 1500, 1400, 1850))]
VIEWS["kocka"] = [
    dict(TABBY_SIDE, gain=1.18, marks=[(CAT_SIDES["kocka"][k], CAT_SIDE[k]) for k in CAT_SIDE], chains=dict(TABBY_LIMBS, jaw=(0, [(560, 395), (445, 438)], 1200))),
    dict(GINGER_FACE, gain=1.0, match=1.0, calm=0.6, hue=((1.12, 0.98, 0.90), (1.17, 1.0, 0.83)), marks=faced(CAT_FACES["kocka"], GINGER), like=[("tabby_face", (420, 200, 720, 300)), ("tabby_face", (460, 350, 620, 420)), ("tabby_face", (420, 300, 560, 400))])]
VIEWS["kocka2"] = [
    dict(TABBY_SIDE, gain=1.0, marks=[(CAT_SIDES["kocka2"][k], CAT_SIDE[k]) for k in CAT_SIDE], chains={**TABBY_LIMBS, "fore_": (2, [(1010, 800), (940, 1070), (905, 1160), (870, 1185)], 2800)}, like=GINGER_COAT, calm=0, tint=(1.10, 1.0, 0.86)),
    dict(GINGER_FACE, gain=1.0, match=0.5, calm=0.6, hue=((1.50, 0.92, 0.58), (1.12, 1.0, 0.88)), split=(0.42, 0.66), marks=faced(CAT_FACES["kocka2"], GINGER))]
VIEWS["kocka3"] = [
    dict(photo="bw_kaya", of="front", gain=0.95, sun=0.0, hair=0.004, deep=0.5, calm=0.95, hue=((1.08, 0.99, 0.93), (1.04, 1.0, 0.96)), marks=faced(CAT_FACES["kocka3"], KAYA),
         outline=[(454, 114), (480, 117), (537, 160), (606, 154), (670, 155), (738, 104), (755, 107), (755, 150), (744, 215), (768, 290), (760, 345), (745, 420), (690, 445), (613, 462), (540, 445), (475, 400), (463, 352), (445, 300), (465, 235), (443, 150)],
         holes=[[(515, 268), (552, 256), (580, 282), (565, 306), (530, 303)], [(638, 285), (662, 254), (698, 268), (694, 296), (660, 305)]])]

# Close pictures of fur: the rectangle, which way its hair lies in the picture, and how many dots a metre has.
# How strong the hair stands out beside what the photograph shows of it.
STRONG = {"kocka3": 1.1, "kocka": 1.6, "kocka2": 1.2, "jelen": 0.6}
FUR = {
    "vlk": [("wolf_fur", (480, 620, 800, 1060), (0, 1), 1500), ("wolf_fur", (430, 1000, 640, 1500), (0.1, 1), 1500), ("wolf_run", (1020, 720, 1300, 860), (0.9, 0.35), 1250)],
    "krava": [("cow_hide", (680, 420, 1050, 900), (0.05, 1), 2100), ("cow_hide", (1000, 250, 1300, 640), (-0.3, 1), 2100)],
    "jelen": [("cow_hide", (680, 420, 1050, 900), (0.05, 1), 2600), ("cow_hide", (1000, 250, 1300, 640), (-0.3, 1), 2600)],
    "kocka": [("tabby_face", (1000, 480, 1450, 760), (1, 0.35), 2570), ("tabby_side", (700, 100, 1800, 700), (1, 0.05), 15000)],
    "kocka2": [("tabby_side", (700, 100, 1800, 700), (1, 0.05), 15000), ("ginger_a", (1450, 1850, 1850, 2150), (0.9, 0.35), 13000)],
    "kocka3": [("bw_top", (760, 610, 1180, 800), (1, 0.05), 2000), ("tabby_side", (700, 100, 1800, 700), (1, 0.05), 15000)],
    "zajic": [("hare_oulu", (1210, 1300, 1530, 1620), (-0.7, 0.7), 3200)],
}


def picture(name):
    f = PHOTOS / f"{name}.jpg"
    if not f.exists():
        raise SystemExit(f"{f} is missing: get it from {COMMONS}{SOURCES[name][0]}")
    return np.asarray(Image.open(f).convert("RGB"), np.float32) / 255


def over(mask, img):
    """the picture with what is not the animal filled from what is beside it"""
    out, left = img * mask[..., None], ~mask
    for s in (1.5, 3, 6, 12, 24, 48, 96, 192):
        if not left.any():
            break
        k = max(int(s / 3), 1)
        m = gaussian_filter(mask[::k, ::k].astype(np.float32), s / k)
        i = np.stack([gaussian_filter((img[..., c] * mask)[::k, ::k], s / k) for c in range(3)], -1) / np.maximum(m, 1e-6)[..., None]
        at = np.nonzero(left)
        q = np.stack(at).astype(np.float32) / k
        ok = map_coordinates(m, q, order=1, mode="nearest") > (0.10 if s < 190 else 1e-5)
        at = tuple(a[ok] for a in at)
        out[at] = np.stack([map_coordinates(i[..., c], q[:, ok], order=1, mode="nearest") for c in range(3)], -1)
        left[at] = False
    return out


def alike(img, mask, like):
    """the picture in the colours of another coat: its darkest as dark as the darkest there, and so on"""
    there = np.concatenate([np.stack([gaussian_filter(picture(n)[y0:y1, x0:x1, c], 3) for c in range(3)], -1).reshape(-1, 3) for n, (x0, y0, x1, y1) in like])
    steps = np.linspace(0, 1, 65)
    grey = there.mean(1)
    there = there[np.argsort(grey)]
    ramp = np.array([there[int(a * (len(there) - 1)):int(b * (len(there) - 1)) + 1].mean(0) for a, b in zip(np.clip(steps - 0.02, 0, 1), np.clip(steps + 0.02, 0, 1))])
    own = img.mean(-1)
    at = np.interp(own, np.quantile(own[mask], steps), steps)
    return np.stack([np.interp(at, steps, ramp[:, c]) for c in range(3)], -1).astype(np.float32)


def softer(b, rounds=14):
    """weights of the bones run together more than they move, so nothing breaks at a joint"""
    if not hasattr(b, "softer"):
        _, same = np.unique(np.round(b.p, 5), axis=0, return_inverse=True)
        same = same.ravel()
        e = np.unique(np.sort(same[b.lods[0]][:, [0, 1, 1, 2, 2, 0]].reshape(-1, 2), 1), axis=0)
        n = same.max() + 1
        m = coo_matrix((np.ones(len(e) * 2), (np.r_[e[:, 0], e[:, 1]], np.r_[e[:, 1], e[:, 0]])), (n, n)).tocsr()
        m = diags(1 / np.maximum(np.asarray(m.sum(1)).ravel(), 1)) @ m
        w = np.zeros((n, b.w.shape[1]))
        w[same] = b.w
        for _ in range(rounds):
            w = 0.5 * w + 0.5 * (m @ w)
        b.softer = w[same].astype(np.float32)
    return b.softer


def tip(b, name):
    """the end of a bone; of a last one without any, the farthest skin it holds"""
    if name in b.ends or any(b.up[k] == name for k in b.names):
        return b.end(name)
    a = b.at[name]
    q = b.p[b.w[:, b.i(name)] > 0.4]
    if not len(q):
        return b.end(name)
    e = unit(a - b.at[b.up[name]])
    far = (q - a) @ e
    return q[far >= np.percentile(far, 97)].mean(0)


def project(b, d, v, of):
    """(low, fine, sees) of each dot from one photograph: its plain colour, its detail as a logarithm, how well it was seen"""
    side = v["of"] == "side"
    ax = (lambda q: np.stack([q[..., 2], q[..., 1]], -1)) if side else (lambda q: np.stack([q[..., 0], q[..., 1]], -1))
    p2 = ax(d.p).astype(np.float64)
    a, px = (np.array([m[i] for m in v["marks"]], np.float64) for i in (0, 1))
    bend = RBFInterpolator(a, px, kernel="thin_plate_spline", smoothing=1e-6)
    lo, hi = p2.min(0) - 0.01, p2.max(0) + 0.01
    n = 260
    g = np.stack(np.meshgrid(np.linspace(lo[0], hi[0], n), np.linspace(lo[1], hi[1], n), indexing="ij"), -1).reshape(-1, 2)
    g = bend(g).reshape(n, n, 2)
    u = ((p2 - lo) / (hi - lo) * (n - 1)).T
    at = np.stack([map_coordinates(g[..., k], u, order=1, mode="nearest") for k in range(2)], -1)
    # Limbs go by their own bones, for they stand otherwise in the picture.
    f = v.get("faces", 1)
    gone = softer(b)
    metre = np.sqrt(np.ptp(px[:, 0]) * np.ptp(px[:, 1]) / (np.ptp(a[:, 0]) * np.ptp(a[:, 1])))
    drawn = np.zeros(len(p2), np.float32)
    sum_, moved = np.zeros(len(p2), np.float32), np.zeros((len(p2), 2), np.float64)
    for head, (first, spots, wide) in v.get("chains", {}).items():
        for s in ("l", "r") if head.endswith("_") else ("",):
            bones = sorted(k for k in b.names if k.startswith(head + s))
            for k, name in enumerate(bones[first:]):
                j = min(k, len(spots) - 2)
                a0, a1 = ax(b.at[name]), ax(tip(b, name))
                e0, e1 = np.array(spots[j], float), np.array(spots[j + 1], float)
                e, t = a1 - a0, (e1 - e0) * (1, -1)
                # Short last bones keep the run of the one before.
                long_, e, far, t = np.linalg.norm(e), unit(e), np.linalg.norm(t), unit(t)
                q = p2 - a0
                x, y = q @ e, q @ np.array([-e[1], e[0]])
                w = d.of(gone[:, b.i(name)])
                x = x / max(long_, 1e-3)
                across = np.interp(j + np.clip(x, 0, 1), np.arange(len(spots)), wide) if np.ndim(wide) else wide
                to = e0 + (x * far)[:, None] * (t * (1, -1)) + (y * across * f)[:, None] * (np.array([-t[1], t[0]]) * (1, -1))
                moved += to * w[:, None]
                sum_ += w
                # Drawn out too long it has no hair to show.
                drawn += w * np.clip((0.65 - far / max(long_ * metre, 1e-6)) / 0.35, 0, 1)
    much = np.clip(sum_, 0, 1)
    at = at * (1 - much)[:, None] + moved / np.maximum(sum_, 1e-6)[:, None] * much[:, None]

    img = picture(v["photo"])
    mask = Image.new("L", (img.shape[1], img.shape[0]))
    draw = ImageDraw.Draw(mask)
    draw.polygon([tuple(q) for q in v["outline"]], fill=1)
    for h in v.get("holes", []):
        draw.polygon([tuple(q) for q in h], fill=0)
    mask = np.asarray(mask) > 0
    if v.get("green"):
        soft_ = np.stack([gaussian_filter(img[..., c], 1.5) for c in range(3)], -1)
        mask &= ~binary_dilation(soft_[..., 1] > soft_[..., 0] * 0.97, iterations=5)
    # How many dots of the photograph one dot of the coat takes.
    x0, y0 = (np.array(v["outline"]).min(0) - 30).clip(0).astype(int)
    x1, y1 = (np.array(v["outline"]).max(0) + 30).astype(int)
    img, mask = img[y0:y1, x0:x1], mask[y0:y1, x0:x1]
    k = min(1.15 / (metre * d.dot), 1.0) if metre * d.dot > 1.3 else 1.0
    if k < 1:
        img = np.stack([zoom(gaussian_filter(img[..., c], 0.42 / k), k, order=1) for c in range(3)], -1)
        mask = zoom(mask.astype(np.float32), k, order=1) > 0.9
    mask = binary_erosion(mask, iterations=max(int((0.018 if v.get("crisp") else 0.004) * metre * k), 1))
    if "like" in v:
        img = alike(img, mask, v["like"]) * np.array(v.get("tint", (1, 1, 1)), np.float32)
    if v.get("calm"):
        grey = img.mean(-1, keepdims=True) + 0.01
        hue = img / grey
        # Of bright places and dark ones apart: white stays white.
        a_, b_ = v.get("split", (0.10, 0.45))
        level = np.clip((grey[..., 0] - a_) / (b_ - a_), 0, 1)
        if v.get("crisp"):
            # Red and white are told apart by their colour, not by the sun on them.
            level = gaussian_filter(np.clip((1.9 - (img[..., 0] + 0.01) / (img[..., 2] + 0.01)) / 0.5, 0, 1), 0.6)
        dim, bright = (np.array([np.average(hue[mask][:, c], weights=w + 1e-6) for c in range(3)]) for w in (1 - level[mask], level[mask]))
        dim, bright = v.get("hue", (dim, bright))
        usual = np.array(dim) + (np.array(bright) - dim) * level[..., None]
        img = (grey * (hue + (usual - hue) * v["calm"])).astype(np.float32)
    if "even" in v:
        part = 0.14 * b.size * metre * k
        grey = img.mean(-1)
        broad = gaussian_filter(grey * mask, part) / np.maximum(gaussian_filter(mask.astype(np.float32), part), 1e-3)
        img = img * (np.clip(grey[mask].mean() / np.maximum(broad, 0.02), 0.4, 2.5) ** v["even"])[..., None]
    full = img[tuple(distance_transform_edt(~mask, return_distances=False, return_indices=True))] if v.get("crisp") else over(mask, img)
    wide = max(v["hair"] * metre * k, 1.2)
    low = np.stack([gaussian_filter(full[..., c], wide) for c in range(3)], -1)
    fine = np.log((full + 0.02) / (low + 0.02))
    q = ((at - (x0, y0)) * k)[:, ::-1].T
    get = lambda i: map_coordinates(i, q, order=1, mode="nearest")  # noqa: E731
    # Where the picture is drawn out, as on what turns away, its colour stays and its streaks go.
    slow = [np.gradient(d.image(at[:, c].astype(np.float32))) for c in range(2)]
    (ax_, ay_), (bx, by) = ([i[d.on] for i in s_] for s_ in slow)
    one, two = ax_**2 + ay_**2 + bx**2 + by**2, np.abs(ax_ * by - ay_ * bx)
    least = np.sqrt(np.maximum((one - np.sqrt(np.maximum(one**2 - 4 * two**2, 0))) / 2, 0)) / (metre * d.dot)
    streak = gaussian_filter(d.image(np.clip((0.34 - least) / 0.18, 0, 1).astype(np.float32)), 6)[d.on]
    broad = max(4 * wide, 0.05 * b.size * metre * k)
    low, fine, even = (np.stack([get(i[..., c]) for c in range(3)], -1) for i in (low, fine, np.stack([gaussian_filter(full[..., c], broad) for c in range(3)], -1)))
    if not v.get("crisp"):
        low += (even - low) * streak[:, None]
    if "deep" in v:
        low *= v["deep"] + (1 - v["deep"]) * np.clip((low.mean(1, keepdims=True) - 0.10) / 0.30, 0, 1)
    drawn = np.maximum(drawn, streak)
    sees = get(binary_erosion(mask, iterations=2).astype(np.float32)) * (1 - np.clip(drawn, 0, 1))
    # A small picture has no hair to show either.
    sees *= np.clip((metre * d.dot - 0.35) / 0.45, 0, 1)
    for head, (a0, b0, a1, b1) in v.get("tones", {}).items():
        t = img[int((b0 - y0) * k):int((b1 - y0) * k), int((a0 - x0) * k):int((a1 - x0) * k)].reshape(-1, 3).mean(0)
        w = np.clip(sum(of(k_) for k_ in b.names if k_.startswith(head) or (k_[:5] == head[:5] and k_.endswith(head[-2:]) and head[-1].isdigit())), 0, 1)
        low += (t - low) * w[:, None]
        sees *= 1 - w
    # White hair gives back four fifths of the light at most, whatever the film says.
    grey = low.max(1, keepdims=True)
    low *= np.where(grey > 0.66, 0.66 + 0.16 * (1 - np.exp(-np.maximum(grey - 0.66, 0) / 0.16)), grey) / np.maximum(grey, 1e-3)
    low *= v["gain"] / (1 + v["sun"] * d.n[:, 1:2])
    look = np.abs(d.n[:, 0]) if side else d.n[:, 2]
    t = np.clip((look - 0.30) / 0.35, 0, 1)
    print("  ", v["photo"], "%.1f dots of it to one of the coat, %.0f %% seen" % (metre * d.dot, 100 * (sees * t).mean()))
    return low, fine, sees * t * t * (3 - 2 * t)


@njit(parallel=True, cache=True)
def _lay(p, n, near, cp, cn, cs, cl, mid, turn, which, src, dims, scale, wide, want):
    """pieces of fur over each other: each dot asks the pieces round it"""
    out = np.zeros((len(p), 3), np.float32)
    for i in prange(len(p)):
        s0 = s1 = s2 = ww = 0.0
        for j in near[i]:
            dx, dy, dz = p[i, 0] - cp[j, 0], p[i, 1] - cp[j, 1], p[i, 2] - cp[j, 2]
            a = (dx * cl[j, 0] + dy * cl[j, 1] + dz * cl[j, 2]) * scale
            c = (dx * cs[j, 0] + dy * cs[j, 1] + dz * cs[j, 2]) * scale
            r = np.sqrt(a * a + c * c) / (wide * scale)
            g = n[i, 0] * cn[j, 0] + n[i, 1] * cn[j, 1] + n[i, 2] * cn[j, 2]
            if r >= 1.0 or g <= 0.1:
                continue
            k = which[j]
            x = min(max(mid[j, 0] + a * turn[k, 0] - c * turn[k, 1], 0.0), dims[k, 1] - 1.01)
            y = min(max(mid[j, 1] + a * turn[k, 1] + c * turn[k, 0], 0.0), dims[k, 0] - 1.01)
            yi, xi = int(y), int(x)
            fy, fx = y - yi, x - xi
            m = (1 - r) ** 2 * g * g
            v0 = (src[k, yi, xi] * (1 - fx) + src[k, yi, xi + 1] * fx) * (1 - fy) + (src[k, yi + 1, xi] * (1 - fx) + src[k, yi + 1, xi + 1] * fx) * fy
            # Light hairs lie over dark ones at the edge of a piece.
            m = m * m * np.exp(want * (v0[0] + v0[1] + v0[2]))
            s0 += m * v0[0]
            s1 += m * v0[1]
            s2 += m * v0[2]
            ww += m * m
        if ww > 0:
            q = 1 / np.sqrt(ww)
            out[i, 0], out[i, 1], out[i, 2] = s0 * q, s1 * q, s2 * q
    return out


def fur(name, d, lay):
    """detail of real fur over the whole animal as a logarithm, laid along the hair"""
    hair = min(VIEWS[name][0]["hair"], 0.012)
    many, turn = [], []
    for photo, (x0, y0, x1, y1), way, metre in FUR[name]:
        i = picture(photo)[y0:y1, x0:x1]
        k = min(1 / (metre * d.dot), 2.5)
        i = np.stack([zoom(gaussian_filter(i[..., c], 0.42 / k if k < 1 else 0), k, order=1) for c in range(3)], -1)
        i = np.log(i + 0.03)
        i -= np.stack([gaussian_filter(i[..., c], max(hair / d.dot, 2.0)) for c in range(3)], -1)
        # Flash and shade make single dots stand out.
        i = np.clip(i / i.std(), -3, 3)
        grey = i.mean(-1, keepdims=True)
        many.append((grey + (i - grey) * 0.35).astype(np.float32))
        turn.append(unit(np.array(way, float)))
    dims = np.array([i.shape[:2] for i in many])
    src = np.stack([np.pad(i, ((0, dims[:, 0].max() - i.shape[0]), (0, dims[:, 1].max() - i.shape[1]), (0, 0))) for i in many])
    r = min(0.48 * dims.min(), hair * 8 / d.dot)
    wide = r * d.dot
    rng = np.random.default_rng(5)
    left = rng.choice(len(d.p), min(len(d.p), 90000), replace=False)
    tree, free, picks = cKDTree(d.p[left]), np.ones(len(left), bool), []
    for i in range(len(left)):
        if free[i]:
            picks.append(left[i])
            q = np.array(tree.query_ball_point(d.p[left[i]], wide * 0.45))
            free[q[(d.n[left[q]] @ d.n[left[i]]) > 0.5]] = False
    c = np.array(picks)
    cn, cl = d.n[c], unit(lay[c] - d.n[c] * (lay[c] * d.n[c]).sum(1, keepdims=True))
    near = cKDTree(d.p[c]).query(d.p, k=min(14, len(c)), workers=-1)[1]
    which = rng.integers(0, len(src), len(c))
    mid = np.stack([rng.uniform(r, np.maximum(dims[which, 1 - k] - r, r + 0.01)) for k in range(2)], 1)
    f = np.float32
    out = _lay(d.p.astype(f), d.n, near.astype(np.int64), d.p[c].astype(f), cn.astype(f), np.cross(cl, cn).astype(f), cl.astype(f), mid.astype(f), np.array(turn, f), which, src, dims, 1 / d.dot, wide, 0.25)
    print("   fur:", len(c), "pieces of %.0f mm, %.0f dots" % (wide * 2000, r * 2))
    return out / max(out.std(), 1e-6)


def coloured(b, d, of):
    """(colour, detail, how well seen, how far its colour is known) from all photographs of an animal"""
    head = np.clip(sum(of(k) for k in b.names if k.startswith(("head", "nose", "mouth", "lid", "eye", "ear_", "jaw"))), 0, 1)
    low, fine, sees = np.zeros((len(d.p), 3), np.float32), np.zeros((len(d.p), 3), np.float32), np.zeros(len(d.p), np.float32)
    known = np.zeros(len(d.p), np.float32)
    for v in VIEWS[b.name]:
        l2, f2, s2 = project(b, d, v, of)
        if v["of"] == "front":
            t = np.clip((d.n[:, 2] - 0.30) / 0.40, 0, 1)
            w = head * t * t * (3 - 2 * t)
            both = (w > 0.3) & (sees > 0.5) & (s2 > 0.3)
            if both.sum() > 500 and v.get("match"):
                l2 = l2 * np.exp(v["match"] * np.median(np.log((low[both] + 0.02) / (l2[both] + 0.02)), axis=0))
        elif known.any():
            # A second picture from the side is for the other side.
            t = np.clip(0.5 - d.p[:, 0] / (0.10 * b.size) * 0.5, 0, 1)
            w = t * t * (3 - 2 * t)
        else:
            w = np.ones(len(d.p), np.float32)
        low, fine, sees, known = low + (l2 - low) * w[:, None], fine + (f2 - fine) * w[:, None], sees + (s2 - sees) * w, known + (1 - known) * w
    return low, fine, sees, known
