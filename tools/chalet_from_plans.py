"""Baut maps/chalet_approx.json aus Rechtecken, die von den vom User gelieferten
Grundriss-Screenshots abgelesen wurden (Pixel 1600x900, ca. 0,07 m pro Pixel).
Raumnamen sind teilweise geraten, siehe 'guess' in der JSON. Nur privates Training."""
import json

PX = 0.07
X0, Y0 = 540, 30
rooms, links, props = [], [], []


def room(id, name, floor, x0, y0, x1, y1, outside=False, spawn=None, guess=False):
    r = {"id": id, "name": name, "floor": floor,
         "x": round(((x0 + x1) / 2 - X0) * PX, 1), "y": round(((y0 + y1) / 2 - Y0) * PX, 1),
         "w": round((x1 - x0) * PX, 1), "d": round((y1 - y0) * PX, 1)}
    if outside: r["outside"] = True
    if spawn: r["spawn"] = spawn
    if guess: r["guess"] = True
    rooms.append(r)


def prop(id, name, room_id, x0, y0, x1, y1, height):
    """Objekt im Raum (Deckung). height: 'low' (ca. 1 m, man schaut drüber) oder 'high' (ca. 1,7 m)."""
    props.append({"id": id, "name": name, "room": room_id,
                  "x": round(((x0 + x1) / 2 - X0) * PX, 1), "y": round(((y0 + y1) / 2 - Y0) * PX, 1),
                  "w": round((x1 - x0) * PX, 1), "d": round((y1 - y0) * PX, 1), "height": height})


def link(a, b, kind, **kw):
    l = {"a": a, "b": b, "kind": kind}
    l.update(kw)
    links.append(l)


# --- Außen (Namen der Spawns zugeordnet nach Lage, geraten)
room("front_yard", "Front Yard", 0, 300, 120, 700, 420, True, "attack", guess=True)
room("campfire", "Campfire", 0, 120, 600, 480, 860, True, "attack", guess=True)
room("lakeside", "Lakeside", -1, 700, 860, 1100, 900, True, "attack", guess=True)
room("cliffside", "Cliffside", 0, 1250, 150, 1600, 600, True, "attack", guess=True)
room("patio", "Terrasse", 0, 990, 530, 1130, 800, True, guess=True)
room("roof_w", "Dach West", 1, 545, 460, 715, 525, True)

# --- Keller (-1)
room("b_garage", "Garage", -1, 845, 55, 1005, 275)
room("b_garage_closet", "Garagen-Abstellraum", -1, 1005, 55, 1070, 150, guess=True)
room("b_hall", "Kellerflur", -1, 920, 280, 990, 460)
room("b_stairs", "Kellertreppe", -1, 845, 325, 918, 410)
room("b_east_hall", "Kellerflur Ost", -1, 990, 410, 1110, 460)
room("b_ext_stairs", "Außentreppe", -1, 1115, 305, 1200, 465)
room("wine_cellar", "Wine Cellar", -1, 865, 460, 985, 690)
room("wine_stock", "Wine Stock", -1, 985, 460, 1063, 690, guess=True)
room("b_west_hall", "Kellerflur West", -1, 640, 560, 862, 612)
room("b_west_stairs", "Treppe West", -1, 565, 530, 640, 605)
room("snowmobile", "Snowmobile Garage", -1, 735, 615, 900, 855)
room("b_storage", "Abstellraum", -1, 900, 690, 980, 800, guess=True)

# --- EG (0)
room("f_north", "Nordflur / Mudroom", 0, 845, 40, 1075, 180, guess=True)
room("f_hall", "Flur Nord", 0, 930, 125, 990, 305)
room("f_lobby", "Main Entrance", 0, 795, 180, 925, 375, guess=True)
room("kitchen", "Kitchen", 0, 990, 180, 1125, 375)
room("f_pantry", "Küchendurchgang", 0, 890, 305, 990, 375, guess=True)
room("dining", "Dining Room", 0, 905, 380, 1070, 525)
room("f_stairs", "Haupttreppe EG", 0, 790, 380, 905, 580)
room("bar_stock", "Bar Stock", 0, 560, 465, 705, 525, guess=True)
room("gaming_hall", "Gaming Room Hallway", 0, 550, 530, 905, 600)
room("gaming", "Gaming Room", 0, 550, 605, 690, 800)
room("bar", "Bar", 0, 690, 585, 845, 805)
room("great_room", "Great Room / Fireplace", 0, 845, 525, 990, 810)
room("trophy", "Trophy Room", 0, 550, 810, 720, 860, guess=True)
room("f_south", "Südflur", 0, 720, 810, 990, 860, guess=True)

# --- OG (1)
room("f2_north", "Schlafzimmer Nord", 1, 845, 30, 1080, 170, guess=True)
room("master_bath", "Master Bathroom", 1, 795, 175, 930, 310)
room("f2_closet", "Walk-in Closet", 1, 930, 245, 990, 310, guess=True)
room("master_bed", "Master Bedroom", 1, 930, 175, 1130, 375)
room("f2_hall", "Bedroom Hallway", 1, 795, 315, 990, 525)
room("office", "Office", 1, 905, 380, 1075, 610)
room("f2_west_hall", "Flur West OG", 1, 545, 535, 905, 610, guess=True)
room("library", "Library", 1, 540, 615, 750, 820)
room("mezzanine", "Mezzanine", 1, 750, 610, 830, 870)
room("galerie", "Galerie über Great Room", 1, 830, 610, 990, 685, guess=True)
room("piano", "Piano Room", 1, 830, 700, 990, 870, guess=True)
room("solarium", "Solarium", 1, 995, 535, 1075, 790)

# --- Verbindungen Keller
link("front_yard", "b_garage", "door")              # Garagentor (aufbrechbar)
link("b_garage", "b_garage_closet", "door")
link("b_garage", "b_hall", "door")
link("b_stairs", "b_hall", "door")
link("b_hall", "b_east_hall", "door")
link("b_east_hall", "b_ext_stairs", "door")
link("b_ext_stairs", "cliffside", "stairs")
link("b_hall", "wine_cellar", "soft_wall")
link("b_east_hall", "wine_stock", "door")
link("wine_cellar", "wine_stock", "door")
link("wine_cellar", "b_west_hall", "door")
link("wine_cellar", "snowmobile", "soft_wall")
link("wine_cellar", "b_storage", "door")
link("b_storage", "snowmobile", "door")
link("b_west_hall", "snowmobile", "door")
link("b_west_hall", "b_west_stairs", "door")
link("b_west_stairs", "campfire", "window")
link("snowmobile", "lakeside", "door")
link("lakeside", "snowmobile", "soft_wall")

# --- Verbindungen EG
link("front_yard", "f_north", "door")
link("front_yard", "f_lobby", "door")
link("f_north", "f_hall", "door")
link("f_north", "f_lobby", "soft_wall")
link("f_north", "kitchen", "soft_wall")
link("f_hall", "f_lobby", "door")
link("f_hall", "kitchen", "soft_wall")
link("f_hall", "f_pantry", "door")
link("f_pantry", "kitchen", "door")
link("f_pantry", "dining", "door")
link("kitchen", "dining", "door")
link("kitchen", "cliffside", "window")
link("dining", "cliffside", "window")
link("f_lobby", "f_stairs", "door")
link("f_stairs", "dining", "soft_wall")
link("f_stairs", "gaming_hall", "door")
link("f_stairs", "b_stairs", "stairs")
link("bar_stock", "gaming_hall", "door")
# Treppe West kommt im Grundriss unter dem Gaming-Room-Flur an (dort liegt sie darunter)
link("gaming_hall", "b_west_stairs", "stairs")
link("gaming_hall", "campfire", "door")
link("gaming_hall", "gaming", "door")
link("gaming_hall", "bar", "soft_wall")
link("gaming_hall", "great_room", "door")
link("gaming", "bar", "soft_wall")
link("gaming", "trophy", "door")
link("gaming", "campfire", "window")
link("bar", "great_room", "door")
link("bar", "f_south", "soft_wall")
link("dining", "great_room", "door")
link("great_room", "patio", "door")
link("great_room", "f_south", "door")
link("trophy", "f_south", "door")
link("f_south", "lakeside", "door")
link("patio", "cliffside", "door")
link("patio", "solarium", "ladder")

# --- Verbindungen OG
link("f2_north", "master_bed", "door")
link("f2_north", "master_bath", "soft_wall")
link("master_bath", "f2_hall", "door")
link("f2_closet", "master_bed", "door")
link("f2_closet", "master_bath", "soft_wall")
link("master_bed", "f2_hall", "door")
link("master_bed", "office", "soft_wall")
link("f2_hall", "office", "door")
link("f2_hall", "f_stairs", "stairs")
link("f2_hall", "f2_west_hall", "door")
link("office", "solarium", "door")
link("office", "galerie", "soft_wall")
link("f2_west_hall", "library", "door")
link("f2_west_hall", "mezzanine", "door")
link("f2_west_hall", "roof_w", "window")
link("roof_w", "campfire", "ladder")
link("library", "mezzanine", "door")
link("mezzanine", "galerie", "door")
link("mezzanine", "piano", "door")
link("galerie", "piano", "door")
link("piano", "solarium", "door")
link("mezzanine", "great_room", "overlook", oneway=True)
link("galerie", "great_room", "overlook", oneway=True)

# --- Floor-Traps (Luken, nur von oben nach unten)
link("master_bed", "kitchen", "hatch", oneway=True)
link("library", "gaming", "hatch", oneway=True)
link("library", "bar", "hatch", oneway=True)
link("f_north", "b_garage_closet", "hatch", oneway=True)
link("f_south", "snowmobile", "hatch", oneway=True)

# --- Objekte (aus den Grundriss-Bildern abgelesen, Lage ca. ±1 m)
prop("car", "Auto", "b_garage", 865, 135, 925, 175, "high")
prop("garage_shelf", "Regal", "b_garage", 850, 230, 870, 270, "high")
prop("snowmobile_1", "Schneemobil", "snowmobile", 825, 740, 870, 790, "low")
prop("boat", "Boot", "snowmobile", 738, 625, 768, 700, "low")
prop("wine_racks", "Weinregal", "wine_cellar", 935, 525, 985, 545, "high")
prop("storage_shelf", "Regal", "b_storage", 925, 700, 970, 725, "high")
prop("kitchen_island", "Kücheninsel", "kitchen", 1030, 265, 1065, 330, "low")
prop("kitchen_counter", "Küchenzeile", "kitchen", 1100, 200, 1120, 300, "low")
prop("dining_table", "Esstisch", "dining", 950, 430, 1020, 490, "low")
prop("pool_table", "Billardtisch", "gaming", 595, 695, 640, 755, "low")
prop("bar_counter", "Theke", "bar", 800, 615, 840, 700, "low")
prop("bar_couch", "Sofa", "bar", 745, 690, 800, 735, "low")
prop("great_couch", "Sofas", "great_room", 890, 640, 945, 730, "low")
prop("lobby_table", "Tisch", "f_lobby", 835, 235, 880, 280, "low")
prop("master_bed", "Bett", "master_bed", 1060, 240, 1110, 310, "low")
prop("north_bed", "Bett", "f2_north", 1020, 45, 1075, 110, "low")
prop("north_tv", "TV-Möbel", "f2_north", 890, 70, 950, 100, "high")
prop("office_desk", "Schreibtische", "office", 940, 415, 1000, 460, "low")
prop("library_shelves", "Bücherregal", "library", 720, 700, 745, 770, "high")
prop("library_couch", "Sessel", "library", 585, 735, 640, 770, "low")
prop("piano", "Flügel", "piano", 845, 695, 895, 745, "low")
prop("bath_tub", "Badewanne", "master_bath", 800, 180, 850, 230, "low")

data = {
    "name": "Chalet (ungefährer Nachbau)",
    "note": ("NUR FÜR PRIVATES TRAINING. Raumlage und -größe von Grundriss-Screenshots abgelesen, die der "
             "User geliefert hat (ca. 0,07 m/px, ungenau). Räume mit guess=true: Name geraten. "
             "Türen/Verbindungen teils geschätzt. Nicht in ein verkauftes Produkt übernehmen."),
    "rooms": rooms, "links": links, "props": props,
    "sites": [{"name": "2F Master Bedroom / Office", "rooms": ["master_bed", "office"]},
              {"name": "1F Bar / Gaming Room", "rooms": ["bar", "gaming"]},
              {"name": "1F Dining / Kitchen", "rooms": ["dining", "kitchen"]},
              {"name": "B Wine Cellar / Snowmobile Garage", "rooms": ["wine_cellar", "snowmobile"]}],
}
ids = {r["id"] for r in rooms}
assert len(ids) == len(rooms)
for pr in props:
    assert pr["room"] in ids, pr
for l in links:
    assert l["a"] in ids and l["b"] in ids, l
# doppelte Paare zusammenführen (erste gewinnt)
seen, uniq = set(), []
for l in links:
    k = tuple(sorted((l["a"], l["b"])))
    if k not in seen:
        seen.add(k); uniq.append(l)
data["links"] = uniq
with open("maps/chalet_approx.json", "w", encoding="utf-8") as f:
    json.dump(data, f, ensure_ascii=False, indent=1)
print(len(rooms), "Räume,", len(uniq), "Verbindungen")
