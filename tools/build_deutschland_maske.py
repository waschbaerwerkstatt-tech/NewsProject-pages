#!/usr/bin/env python3
"""Baut die Welt-minus-Deutschland-Maske fuer das Karten-Frontend.

Eingang  : data/deutschland_land.geojson — die ECHTE deutsche Kuestenlinie
           inkl. Inseln (Quelle: isellsoap/deutschlandGeoJSON 1_deutschland/
           3_mittel.geo.json, vereinigt+gerundet, KEINE Seekaesten).
Ausgang  : data/deutschland_maske.geojson — EIN Polygon, dessen aeusserer Ring
           ein Welt-Rechteck ist und dessen Loecher die sichtbare (un-gedimmte)
           Flaeche ausstanzen: die deutsche Landmasse inklusive der Kuesten-
           gebiete (Inseln, Halligen, Bodden). Der Fill ueberdeckt damit alles
           AUSSERHALB dieser Flaeche.

Standard ist seit Technik 3 (weiche Maske) ein Schnitt ENTLANG der echten
Kuestenlinie. Der frueher noetige Trick, grosszuegige Nord-/Ostsee-Rechtecke
mit dem Land zu vereinigen (sonst wirkte die harte Wasserlinie unschoen),
entfaellt: die vorberechnete Feder (deutschland_maske_feather.geojson) federt
die Kante selbst auf. Die Seekaesten lassen sich mit --with-seas weiterhin
zuschalten (Vergleich), erzeugen dann aber blockige Box-Ecken.

Bewusst weggelassen: die *inneren* Loecher (kleine Seen/Enklaven). Sie liegen
in Deutschland und sollen nicht gedimmt werden.

Aufruf (aus dem Repo-Root):
  .venv/bin/python3 docs/prototypes/karten-frontend/tools/build_deutschland_maske.py
  .venv/bin/python3 docs/prototypes/karten-frontend/tools/build_deutschland_maske.py --with-seas

Build-Abhaengigkeit (nur hier, nicht zur Laufzeit): shapely.
"""
import argparse
import json
import pathlib

from shapely.geometry import box, shape
from shapely.ops import unary_union

# Welt-Rechteck (knapp unter den Polrand-Grenzen der Web-Mercator-Projektion).
WORLD_RING = [[-179.9, -85.0], [179.9, -85.0], [179.9, 85.0], [-179.9, 85.0], [-179.9, -85.0]]

# Grosszuegige Seeflaechen (minlon, minlat, maxlon, maxlat), die mit dem Land
# vereinigt werden. Decken Deutsche Bucht bzw. westliche Ostsee samt Buchten ab;
# bewusst etwas ueber die Kueste hinaus, ohne Kopenhagen/Stettin zu erreichen.
NORTH_SEA = (5.8, 53.3, 8.8, 55.1)    # Nordsee / Deutsche Bucht
BALTIC_SEA = (9.4, 53.85, 14.5, 55.1)  # Ostsee / westliche Ostsee


def round_ring(ring, precision):
    return [[round(x, precision), round(y, precision)] for x, y in ring]


def exterior_rings_of(geom):
    """Aussenringe aller Teilpolygone einer (Multi)Polygon-Shapely-Geometrie."""
    polys = geom.geoms if geom.geom_type == "MultiPolygon" else [geom]
    return [list(p.exterior.coords) for p in polys]


def build(src_path, dst_path, with_seas, precision, simplify=0.0):
    src = json.loads(pathlib.Path(src_path).read_text(encoding="utf-8"))
    feats = src["features"] if src.get("type") == "FeatureCollection" else [src]

    parts = [shape(f.get("geometry", f)) for f in feats]
    if with_seas:
        parts.append(box(*NORTH_SEA))
        parts.append(box(*BALTIC_SEA))

    # Vereinigen -> Land + Seeflaechen verschmelzen, keine ueberlappenden Loecher.
    merged = unary_union(parts)
    if simplify and simplify > 0:
        # Douglas-Peucker; preserve_topology haelt die Flaeche gueltig.
        merged = merged.simplify(simplify, preserve_topology=True)
    holes = [round_ring(r, precision) for r in exterior_rings_of(merged)]

    label = "isellsoap/deutschlandGeoJSON 1_deutschland/3_mittel (echte Kuestenlinie inkl. Inseln)"
    if with_seas:
        label += " + grosszuegige Nord-/Ostsee-Flaechen"
    if simplify and simplify > 0:
        label += f" (vereinfacht {simplify} Grad)"
    label += " (Aussenringe als Loecher)"

    mask = {
        "type": "FeatureCollection",
        "features": [{
            "type": "Feature",
            "properties": {"role": "world-minus-de", "quelle": label},
            "geometry": {"type": "Polygon", "coordinates": [WORLD_RING] + holes},
        }],
    }
    pathlib.Path(dst_path).write_text(
        json.dumps(mask, separators=(",", ":"), ensure_ascii=False), encoding="utf-8")

    pts = sum(len(r) for r in holes)
    print(f"Geschrieben: {dst_path}")
    print(f"  Loecher (Land + Seeflaechen): {len(holes)}  |  Stuetzpunkte gesamt: {pts}")
    print(f"  Groesse: {pathlib.Path(dst_path).stat().st_size // 1024} KB")


if __name__ == "__main__":
    here = pathlib.Path(__file__).resolve().parent
    default_src = here.parent / "data" / "deutschland_land.geojson"
    default_dst = here.parent / "data" / "deutschland_maske.geojson"
    ap = argparse.ArgumentParser()
    ap.add_argument("source", nargs="?", default=str(default_src),
                    help="Land-GeoJSON (Default: data/deutschland_land.geojson, echte Kuestenlinie)")
    ap.add_argument("dest", nargs="?", default=str(default_dst))
    ap.add_argument("--with-seas", action="store_true",
                    help="grosszuegige Nord-/Ostsee-Rechtecke mit dem Land vereinigen (alter Vergleichsmodus)")
    ap.add_argument("--precision", type=int, default=5)
    ap.add_argument("--simplify", type=float, default=0.0,
                    help="Douglas-Peucker-Toleranz in Grad (0 = volle Aufloesung)")
    args = ap.parse_args()
    build(args.source, args.dest, args.with_seas, args.precision, args.simplify)
