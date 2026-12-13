"""Baut maps/chalet_approx.json aus den vom User gelieferten Grundriss-Screenshots
(1600x900 Pixel, eine Datei pro Etage).

Stand 2: Alle Wände, Türen, Fenster, weichen Wände, Luken und Treppen sind einzeln aus den
Bildern abgelesen (Pixelkoordinaten, auf 10 px = 0,5 m gerundet). Maßstab 0,05 m pro Pixel,
geeicht an Auto (4 m), Billardtisch (3 m) und Türbreiten; die erste Fassung war mit
0,07 m/px rund 40 % zu groß.

Unsicher bleiben und sind mit guess=True markiert: einige Raumnamen, welcher Spawn auf
welcher Seite liegt, und ob eine Markierung in der Außenwand Fenster oder Tür ist.
Nur privates Training, nicht in ein verkauftes Produkt übernehmen.

Aufruf: python tools/chalet_from_plans.py
"""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from r6sim.blockout import _poly_cells, CELL  # noqa: E402

PX = 0.05
X0, Y0 = 540, 30
rooms, links, props, voids = [], [], [], []


def mx(x): return round((x - X0) * PX, 2)
def my(y): return round((y - Y0) * PX, 2)
def pt(p): return [mx(p[0]), my(p[1])]


def room(id, name, floor, shape, outside=False, spawn=None, guess=False):
    """shape: (x0, y0, x1, y1) in Pixeln oder Liste von Eckpunkten."""
    if len(shape) == 4 and not isinstance(shape[0], (tuple, list)):
        x0, y0, x1, y1 = shape
        poly = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
        rect = True
    else:
        poly, rect = list(shape), False
    xs, ys = [p[0] for p in poly], [p[1] for p in poly]
    r = {"id": id, "name": name, "floor": floor,
         "x": mx((min(xs) + max(xs)) / 2), "y": my((min(ys) + max(ys)) / 2),
         "w": round((max(xs) - min(xs)) * PX, 2), "d": round((max(ys) - min(ys)) * PX, 2)}
    if not rect:
        r["poly"] = [pt(p) for p in poly]
        # Mittelpunkt muss im Raum liegen (L-Formen): Zelle, die dem Schwerpunkt am nächsten ist
        cells = [((i + 0.5) * CELL, (j + 0.5) * CELL) for i, j in _poly_cells(r["poly"])]
        cx, cy = sum(c[0] for c in cells) / len(cells), sum(c[1] for c in cells) / len(cells)
        r["x"], r["y"] = min(cells, key=lambda c: (c[0] - cx) ** 2 + (c[1] - cy) ** 2)
    if outside: r["outside"] = True
    if spawn: r["spawn"] = spawn
    if guess: r["guess"] = True
    rooms.append(r)


def void(floor, x0, y0, x1, y1):
    voids.append({"floor": floor, "x0": mx(x0), "y0": my(y0), "x1": mx(x1), "y1": my(y1)})


def prop(id, name, room_id, x0, y0, x1, y1, height="low"):
    """Objekt im Raum (Deckung). height: 'low' (ca. 1 m, man schaut drüber) oder 'high' (ca. 1,7 m)."""
    props.append({"id": id, "name": name, "room": room_id, "x": mx((x0 + x1) / 2), "y": my((y0 + y1) / 2),
                  "w": round((x1 - x0) * PX, 2), "d": round((y1 - y0) * PX, 2), "height": height})


def link(a, b, kind, at=None, w=None, tag=None, **kw):
    l = {"a": a, "b": b, "kind": kind}
    if at: l["at"] = pt(at)
    if w: l["w"] = w
    if tag: l["tag"] = tag
    l.update(kw)
    links.append(l)


def stairs(low, high, p_low, p_high):
    link(low, high, "stairs", line=[pt(p_low), pt(p_high)])


def hatch(upper, lower, at):
    link(upper, lower, "hatch", at=at, oneway=True)


# ====================================================================== Außen
# Welche Seite welcher Spawn ist, ist geschätzt: Einfahrt mit Autos im Westen (Front Yard),
# Feuerstellen mit Bänken im Osten (Campfire), Schneemobil-Tor im Süden (Lakeside).
# endet vor der Garageneinfahrt: die Rampe zum Garagentor (Kellerhöhe) liegt frei, nicht unter dem Boden
# Spawns liegen wie im Vorbild 40-60 m vom Haus entfernt: die Außenbereiche reichen weit nach außen
# (vorher 10-20 m, Angreifer standen fast an der Wand).
room("front_yard", "Front Yard", 0, (-500, -300, 720, 455), True, "attack", guess=True)
room("cliffside", "Cliffside", 0, (-500, 470, 540, 1100), True, "attack", guess=True)
room("lakeside", "Lakeside", -1, (550, 870, 1130, 1700), True, "attack", guess=True)
room("campfire", "Campfire", 0, (1200, -300, 2200, 860), True, "attack", guess=True)
room("patio", "Terrasse", 0, (1000, 540, 1130, 860), True)
room("ext_stairs", "Außentreppe zum Keller", -1, (1120, 310, 1200, 470), True)
room("office_balcony", "Office Balcony", 1, (1000, 540, 1075, 615), True, guess=True)

# ====================================================================== Keller (-1)
room("b_garage", "Garage", -1,
     [(850, 40), (1000, 40), (1000, 150), (1020, 150), (1020, 280), (850, 280)])
room("b_garage_closet", "Garagen-Abstellraum", -1, (1000, 40, 1070, 150), guess=True)
# Kellerflur mit der Haupttreppe (850-890 x 320-400); der Block daneben ist massiv
room("b_hall", "Kellerflur / Main Stairs", -1,
     [(930, 280), (990, 280), (990, 460), (850, 460), (850, 320), (890, 320), (890, 400), (930, 400)])
room("b_east_hall", "Kellerflur Ost (Backyard)", -1,
     [(990, 410), (1110, 410), (1110, 610), (1060, 610), (1060, 460), (990, 460)], guess=True)
# "Blue": schmaler Flur mit blauem Boden, läuft nach Westen bis zur Library-Treppe
room("b_blue", "Blue / Library Stairs (Keller)", -1,
     [(560, 520), (640, 520), (640, 560), (820, 560), (820, 460), (860, 460), (860, 610),
      (730, 610), (730, 640), (650, 640), (650, 610), (560, 610)])
room("wine_cellar", "Wine Cellar", -1, (860, 460, 1060, 690))
room("snowmobile", "Snowmobile Garage", -1,
     [(730, 610), (860, 610), (860, 690), (900, 690), (900, 850), (730, 850)])
room("b_storage", "Abstellraum", -1, (900, 690, 980, 810), guess=True)
# frei stehende Trennwände im Weinkeller (I-förmiges Regal, zwei Wandstücke)
void(-1, 960, 530, 1000, 540)
void(-1, 980, 540, 990, 630)
void(-1, 960, 630, 1000, 640)
void(-1, 1030, 530, 1060, 540)
void(-1, 860, 610, 910, 620)
# geschlossener Verschlag in der Schneemobil-Garage
void(-1, 730, 810, 840, 850)

# ====================================================================== EG (0)
room("trophy", "Trophy Room", 0,
     [(850, 40), (1080, 40), (1080, 180), (990, 180), (990, 120), (930, 120), (930, 180), (850, 180)])
void(0, 890, 80, 970, 90)      # Wand um die Trophy-Treppe
void(0, 960, 40, 970, 80)
room("kitchen_hall", "Kitchen Hallway", 0, (930, 120, 990, 300), guess=True)
room("f_lobby", "Main Entrance", 0,
     [(800, 180), (930, 180), (930, 300), (890, 300), (890, 400), (850, 400), (850, 380), (800, 380)])
room("kitchen", "Kitchen", 0, (990, 180, 1130, 380))
room("dining", "Dining Room", 0,
     [(890, 300), (990, 300), (990, 380), (1070, 380), (1070, 530), (900, 530), (900, 400), (890, 400)])
void(0, 970, 370, 990, 380)    # Wandstück Küche/Dining ragt in den Durchgang
room("main_hall", "Main Hallway", 0, (850, 400, 900, 580), guess=True)
room("gaming_hall", "Gaming Room Hallway", 0,
     [(550, 530), (850, 530), (850, 580), (710, 580), (690, 600), (690, 690), (650, 690),
      (650, 600), (550, 600)])
room("mudroom", "Mudroom", 0, (560, 470, 700, 530), guess=True)
room("gaming", "Gaming Room", 0,
     [(550, 600), (650, 600), (650, 690), (690, 690), (690, 810), (550, 810)])
room("bar", "Bar", 0, [(710, 580), (850, 580), (850, 810), (690, 810), (690, 600)])
room("great_room", "Great Room / Fireplace", 0,
     [(900, 530), (990, 530), (990, 860), (720, 860), (720, 810), (850, 810), (850, 580), (900, 580)])
void(0, 890, 800, 940, 810)
room("bar_stock", "Bar Stock", 0, (550, 810, 720, 860), guess=True)

# ====================================================================== OG (1)
room("f2_north", "Schlafzimmer Nord / Trophy Stairs", 1, (850, 40, 1080, 180), guess=True)
room("master_bath", "Master Bathroom", 1, (800, 180, 930, 310))
room("master_bed", "Master Bedroom", 1,
     [(930, 180), (1130, 180), (1130, 380), (990, 380), (990, 250), (930, 250)])
room("f2_closet", "Walk-in Closet", 1, (930, 250, 990, 310), guess=True)
room("f2_hall", "Bedroom Hallway", 1, (800, 310, 990, 380))
room("piano", "Piano Room", 1, (800, 380, 900, 530))
room("office", "Office", 1,
     [(900, 380), (1070, 380), (1070, 530), (990, 530), (990, 610), (900, 610)])
room("f2_west_hall", "Library Hallway", 1, (550, 530, 900, 610))
room("reading", "Reading Room", 1, (650, 610, 750, 690), guess=True)
room("library", "Library", 1,
     [(550, 610), (650, 610), (650, 690), (750, 690), (750, 810), (550, 810)])
room("mezzanine", "Mezzanine", 1,
     [(750, 610), (990, 610), (990, 690), (850, 690), (850, 860), (750, 860)])
room("solarium", "Solarium", 1, (850, 690, 990, 860), guess=True)

# ====================================================================== Verbindungen Keller
link("front_yard", "b_garage", "soft_wall", at=(850, 92), w=3.0)              # Garagentor, zwei Felder
link("front_yard", "b_garage", "soft_wall", at=(850, 160), w=3.0, tag="2")
link("b_garage", "b_garage_closet", "door", at=(1000, 105), w=1.2)
link("front_yard", "b_garage_closet", "window", at=(1034, 40), w=1.4, guess=True)
link("b_garage", "b_hall", "door", at=(948, 280), w=1.6)
link("b_hall", "b_east_hall", "open", at=(990, 435))
link("b_east_hall", "ext_stairs", "door", at=(1110, 435), w=1.2)
# Außentreppe: vom Garten hinunter zur Kellertür (im Bild als Holztreppe zu sehen)
link("ext_stairs", "campfire", "stairs", line=[pt((1150, 450)), pt((1190, 330))])
link("b_hall", "wine_cellar", "soft_wall", at=(955, 460), w=3.0)
link("b_east_hall", "wine_cellar", "door", at=(1026, 460), w=1.3)
link("b_east_hall", "wine_cellar", "soft_wall", at=(1060, 573), w=3.0, tag="2")
link("b_blue", "wine_cellar", "door", at=(860, 485), w=1.4)
link("b_blue", "snowmobile", "door", at=(787, 610), w=1.4)
link("wine_cellar", "snowmobile", "soft_wall", at=(860, 655), w=3.0)
link("wine_cellar", "snowmobile", "soft_wall", at=(880, 690), w=1.6, tag="2")
link("wine_cellar", "b_storage", "door", at=(937, 690), w=1.2)
link("snowmobile", "b_storage", "door", at=(900, 743), w=1.3)
link("lakeside", "snowmobile", "soft_wall", at=(865, 850), w=2.8)             # Schneemobil-Tor

# ====================================================================== Verbindungen EG
link("trophy", "kitchen_hall", "door", at=(930, 155), w=1.2)
link("trophy", "kitchen_hall", "door", at=(990, 153), w=1.2, tag="2")
link("trophy", "f_lobby", "soft_wall", at=(890, 180), w=3.6)
link("trophy", "kitchen", "soft_wall", at=(1035, 180), w=4.2)
link("campfire", "trophy", "window", at=(1080, 104), w=1.1)
link("kitchen_hall", "f_lobby", "door", at=(930, 234), w=1.4)
link("kitchen_hall", "kitchen", "door", at=(990, 208), w=1.2)
link("kitchen_hall", "kitchen", "soft_wall", at=(990, 270), w=2.8, tag="2")
link("kitchen_hall", "dining", "soft_wall", at=(960, 300), w=2.6)
link("f_lobby", "dining", "door", at=(909, 300), w=1.1)
link("front_yard", "f_lobby", "door", at=(818, 380), w=1.4)                   # Haupteingang
link("front_yard", "f_lobby", "window", at=(800, 204), w=1.1, tag="2")
link("kitchen", "dining", "door", at=(1025, 380), w=1.5)
link("kitchen", "dining", "soft_wall", at=(990, 340), w=3.2, tag="2")
link("main_hall", "dining", "door", at=(900, 432), w=1.4)
link("main_hall", "dining", "soft_wall", at=(900, 495), w=3.0, tag="2")
link("dining", "great_room", "soft_wall", at=(945, 530), w=4.0)
link("main_hall", "gaming_hall", "open", at=(850, 555))
link("main_hall", "great_room", "door", at=(900, 555), w=1.4)                 # im Bild eine schräge Wand
link("mudroom", "gaming_hall", "door", at=(685, 530), w=1.2)
link("front_yard", "mudroom", "window", at=(586, 470), w=1.4)
link("front_yard", "mudroom", "window", at=(660, 470), w=1.2, tag="2")
link("front_yard", "mudroom", "window", at=(560, 495), w=1.0, tag="3")
link("gaming_hall", "gaming", "door", at=(667, 690), w=1.2)
link("gaming_hall", "bar", "door", at=(776, 580), w=1.5)
link("gaming_hall", "bar", "soft_wall", at=(731, 580), w=1.8, tag="2")
link("gaming_hall", "bar", "soft_wall", at=(815, 580), w=2.2, tag="3")
link("gaming", "bar", "soft_wall", at=(690, 750), w=5.5)
link("gaming", "bar_stock", "door", at=(568, 810), w=1.2)
link("gaming", "bar_stock", "soft_wall", at=(646, 810), w=4.4, tag="2")
link("cliffside", "gaming", "window", at=(550, 632), w=1.7)
link("bar", "great_room", "door", at=(850, 767), w=1.3)
link("bar", "bar_stock", "door", at=(706, 810), w=1.1)
link("bar_stock", "great_room", "soft_wall", at=(720, 835), w=2.0)
link("great_room", "patio", "door", at=(990, 643), w=2.4)
link("great_room", "lakeside", "door", at=(865, 860), w=1.3)
link("patio", "campfire", "open")
# Die Seeseite liegt ein Stockwerk tiefer: Treppe von der Terrasse hinunter
link("lakeside", "patio", "stairs", line=[pt((1060, 950)), pt((1060, 862))])

# ====================================================================== Verbindungen OG
link("f2_north", "master_bath", "door", at=(875, 180), w=1.4)
link("f2_north", "master_bed", "door", at=(1050, 180), w=1.4)
link("f2_north", "master_bed", "soft_wall", at=(961, 180), w=2.8, tag="2")
link("front_yard", "f2_north", "window", at=(1030, 40), w=1.8)
link("master_bath", "master_bed", "soft_wall", at=(930, 215), w=3.0)
link("master_bath", "f2_closet", "soft_wall", at=(930, 280), w=2.6)
link("master_bath", "f2_hall", "door", at=(815, 310), w=1.4)
link("front_yard", "master_bath", "window", at=(800, 262), w=1.2)
link("f2_closet", "master_bed", "door", at=(966, 250), w=1.1)
link("f2_closet", "f2_hall", "soft_wall", at=(960, 310), w=2.6)
link("master_bed", "f2_hall", "door", at=(990, 342), w=1.2)
link("master_bed", "office", "soft_wall", at=(1032, 380), w=3.6)
link("campfire", "master_bed", "window", at=(1130, 347), w=1.7)
link("f2_hall", "piano", "open", at=(870, 380))
link("piano", "office", "door", at=(900, 453), w=1.4)
link("piano", "f2_west_hall", "door", at=(876, 530), w=2.2)
link("front_yard", "piano", "window", at=(800, 502), w=1.2)
link("office", "office_balcony", "door", at=(1052, 530), w=1.6)
# Aufstieg von der Terrasse auf den Balkon: so ist das OG auch zu Fuß von außen erreichbar
# Leiter steht steil (gut 70 Grad): Fuß gut 1 m vor der Balkonkante, oben direkt an der Kante
link("patio", "office_balcony", "ladder", line=[pt((1040, 634)), pt((1040, 612))])
link("office", "f2_west_hall", "soft_wall", at=(900, 570), w=3.6)
link("office", "mezzanine", "soft_wall", at=(948, 610), w=4.0)
link("front_yard", "f2_west_hall", "window", at=(750, 530), w=1.2)
link("f2_west_hall", "reading", "door", at=(698, 610), w=1.3)
link("f2_west_hall", "mezzanine", "door", at=(781, 610), w=2.2)
link("reading", "library", "door", at=(701, 690), w=1.1)
link("reading", "library", "soft_wall", at=(669, 690), w=1.6, tag="2")
link("reading", "library", "soft_wall", at=(733, 690), w=1.4, tag="3")
link("reading", "mezzanine", "soft_wall", at=(750, 650), w=3.4)
link("library", "mezzanine", "door", at=(750, 782), w=2.0)
link("library", "mezzanine", "soft_wall", at=(750, 727), w=3.2, tag="2")
link("cliffside", "library", "window", at=(550, 637), w=1.6)
link("lakeside", "library", "window", at=(612, 810), w=1.2)
link("mezzanine", "patio", "window", at=(990, 644), w=2.0)
link("mezzanine", "solarium", "door", at=(850, 790), w=1.3, guess=True)
link("lakeside", "solarium", "window", at=(920, 860), w=2.0, guess=True)
link("patio", "solarium", "window", at=(990, 775), w=2.0, guess=True)

# ====================================================================== Treppen
# Main Stairs: nur EG <-> Keller. Ins OG führen nur Library Stairs (West) und Trophy Stairs (Nord).
stairs("b_hall", "f_lobby", (870, 395), (870, 335))
# Library Stairs (West): im Spiel ein Treppenhaus mit Wendepodest an der Westwand, man betritt es auf
# jeder Etage vom Flur im Osten. Hier ein gerader Lauf je Etage, darum liegt der Antritt im EG für
# beide Läufe am Flur (Osten). Andersherum (Antritt am Podest im Westen) kam man im EG nur quer über
# das Treppenloch oder durch den anderen Lauf an die Treppe.
stairs("b_blue", "gaming_hall", (570, 581), (632, 581))
stairs("gaming_hall", "f2_west_hall", (645, 548), (575, 548))
stairs("trophy", "f2_north", (865, 60), (950, 60))

# ====================================================================== Luken (nur nach unten)
hatch("trophy", "b_garage_closet", (1045, 70))
hatch("great_room", "b_storage", (955, 771))
hatch("master_bed", "kitchen", (1049, 343))
hatch("library", "gaming", (567, 700))
hatch("reading", "bar", (730, 633))

# ====================================================================== Objekte (Deckung)
prop("car", "Auto", "b_garage", 867, 142, 945, 173, "high")
prop("garage_boxes", "Kisten", "b_garage", 855, 237, 885, 272)
prop("garage_case", "Koffer", "b_garage", 922, 203, 948, 220)
prop("closet_table", "Tisch", "b_garage_closet", 1042, 85, 1057, 117)
prop("laundry", "Wäscheständer", "b_hall", 957, 330, 983, 390)
prop("boat", "Boot", "snowmobile", 737, 622, 767, 703)
prop("snowmobile_1", "Schneemobil", "snowmobile", 820, 752, 870, 777)
prop("snow_crates", "Kisten", "snowmobile", 737, 768, 773, 803)
prop("wine_table", "Tisch", "wine_cellar", 935, 495, 975, 520)
prop("storage_shelf", "Regal", "b_storage", 932, 710, 975, 745, "high")
prop("trophy_case", "Vitrine", "trophy", 1000, 98, 1030, 118)
prop("lobby_table", "Tisch", "f_lobby", 838, 235, 883, 292)
prop("kitchen_island", "Kücheninsel", "kitchen", 1030, 273, 1062, 335)
prop("kitchen_counter", "Küchenzeile", "kitchen", 1100, 243, 1125, 360)
prop("dining_table", "Esstisch", "dining", 952, 435, 1018, 490)
prop("mud_washer", "Waschmaschine", "mudroom", 672, 483, 697, 512)
prop("gaming_sofa", "Sofaecke", "gaming", 585, 613, 632, 650)
prop("pool_table", "Billardtisch", "gaming", 605, 703, 650, 765)
prop("bar_counter", "Theke", "bar", 720, 703, 738, 773)
prop("bar_couch", "Sofas", "bar", 805, 617, 837, 673)
prop("stock_counter", "Tresen", "bar_stock", 582, 838, 693, 855)
prop("fireplace", "Kamin", "great_room", 855, 673, 888, 727, "high")
prop("great_couch", "Sofa", "great_room", 937, 675, 953, 728)
prop("great_couch_2", "Sofa", "great_room", 902, 752, 935, 768)
prop("north_bed", "Bett", "f2_north", 1013, 45, 1075, 120)
prop("bath_tub", "Badewanne", "master_bath", 805, 185, 855, 240)
prop("master_sofa", "Sofa", "master_bed", 957, 202, 987, 223)
prop("master_bed", "Bett", "master_bed", 1053, 243, 1118, 320)
prop("piano", "Flügel", "piano", 810, 425, 853, 477)
prop("office_desk", "Schreibtisch", "office", 952, 422, 990, 453)
prop("library_tv", "TV-Möbel", "library", 705, 778, 742, 803)
prop("library_sofa", "Sessel", "library", 578, 760, 610, 790)
prop("solarium_cabinet", "Schrank", "solarium", 855, 695, 890, 735, "high")
prop("solarium_sofa", "Sofa", "solarium", 902, 752, 935, 768)

data = {
    "name": "Chalet (ungefährer Nachbau)",
    "note": ("NUR FÜR PRIVATES TRAINING. Wände, Türen, Fenster, weiche Wände, Luken und Treppen einzeln von "
             "den Grundriss-Screenshots des Users abgelesen (0,05 m/px, Raster 0,5 m). guess=true: Name oder "
             "Art der Öffnung geschätzt. Nicht in ein verkauftes Produkt übernehmen."),
    "exact": True,
    "rooms": rooms, "links": links, "props": props, "voids": voids,
    "sites": [{"name": "2F Master Bedroom / Office", "rooms": ["master_bed", "office"]},
              {"name": "1F Bar / Gaming Room", "rooms": ["bar", "gaming"]},
              {"name": "1F Dining / Kitchen", "rooms": ["dining", "kitchen"]},
              {"name": "B Wine Cellar / Snowmobile Garage", "rooms": ["wine_cellar", "snowmobile"]}],
}

if __name__ == "__main__":
    ids = {r["id"] for r in rooms}
    assert len(ids) == len(rooms)
    for l in links:
        assert l["a"] in ids and l["b"] in ids, l
    for pr in props:
        assert pr["room"] in ids, pr
    out = os.path.join(ROOT, "maps", "chalet_approx.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    print(len(rooms), "Räume,", len(links), "Verbindungen,", len(props), "Objekte")
