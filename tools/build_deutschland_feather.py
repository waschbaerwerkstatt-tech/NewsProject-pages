#!/usr/bin/env python3
"""Baut gepufferte Verlaufs-Stufen fuer die weiche Maskenkante (Technik 3).

Ziel: den Uebergang Deutschland -> Ausland-Maske OPTISCH UNAUFFAELLIG machen.
Statt eines dunklen Rings an der Grenze (so wirkt eine Feder, die OBEN auf der
harten Maske liegt) laeuft die Maske selbst nach AUSSEN aus: an der Grenze
Deckkraft ~0, nach aussen hin auf volle Deckkraft.

Methode (static-first, keine Laufzeit-Geometrie im Browser):
  1. Loecher der fertigen Maske (deutschland_maske.geojson) = Deutschland + die
     grosszuegig mit-vereinigten Nord-/Ostsee-Flaechen. Diese werden vereinigt.
  2. In Web-Mercator projizieren, damit die Federbreite auf dem SCHIRM
     gleichmaessig ist (Grad-Puffer waere N-S ~1/cos(lat) breiter als O-W).
  3. N nach aussen wachsende Puffer berechnen (d_i = i * STEP_M Mercator-Meter).
  4. Pro Puffer ein Feature "Welt-Rechteck minus Puffer_i" (Puffer als Loch)
     ablegen, getaggt mit step=i. Im Frontend werden die ersten k dieser
     Features als gleich-deckende Fill-Layer GESTAPELT; durch die Ueberlagerung
     entsteht ein Verlauf von 0 (Grenze) auf das Ziel (aussen). k steuert die
     Federbreite (Preset Schmal/Mittel/Breit), die Per-Layer-Deckkraft wird im
     Frontend aus dem Ziel berechnet: a = 1 - (1-ziel)**(1/k).

Aufruf (aus dem Repo-Root):
  .venv/bin/python3 docs/prototypes/karten-frontend/tools/build_deutschland_feather.py
  .venv/bin/python3 docs/prototypes/karten-frontend/tools/build_deutschland_feather.py --steps 12 --step-m 8000

Abhaengigkeit: shapely (im .venv vorhanden). Kein pyproj noetig — die
Mercator-Projektion ist hier direkt ausgerechnet.
"""
import argparse
import json
import math
import pathlib
import sys

from shapely.geometry import mapping, shape
from shapely.ops import transform, unary_union

# --- Konfiguration -------------------------------------------------------
# STEPS = Anzahl gebackener Pufferstufen in der Datei. Das Frontend stapelt zur
# Laufzeit die ersten k davon (Stufen-Slider) -> der Slider aendert die Datei
# NICHT, nur STEPS hier tut das. STEPS sollte also >= dem Slider-Maximum sein.
STEPS = 16          # Anzahl Pufferstufen (Slider stapelt 1..STEPS davon)
STEP_M = 6000.0     # Mercator-Meter pro Stufe (Federbreite ~ k * STEP_M)
SIMPLIFY_M = 1200.0 # Douglas-Peucker-Toleranz in Mercator-Metern (Punkte sparen)
PRECISION = 5
QUAD_SEGS = 4       # Rundungssegmente je Viertelkreis (weiche, punktarme Ecken)

WORLD_RING = [[-179.9, -85.0], [179.9, -85.0], [179.9, 85.0], [-179.9, 85.0], [-179.9, -85.0]]

R = 6378137.0  # Web-Mercator-Erdradius


def to_merc(x, y):
    """lon/lat (Grad) -> Web-Mercator (Meter)."""
    lat = max(min(y, 85.05112878), -85.05112878)
    mx = math.radians(x) * R
    my = math.log(math.tan(math.pi / 4 + math.radians(lat) / 2)) * R
    return mx, my


def to_lonlat(mx, my):
    """Web-Mercator (Meter) -> lon/lat (Grad)."""
    lon = math.degrees(mx / R)
    lat = math.degrees(2 * math.atan(math.exp(my / R)) - math.pi / 2)
    return lon, lat


def _map_xy(fn, geom):
    return transform(lambda xs, ys, z=None: tuple(zip(*[fn(x, y) for x, y in zip(xs, ys)])), geom)


def round_ring(ring):
    return [[round(x, PRECISION), round(y, PRECISION)] for x, y in ring]


def exterior_rings_of(geom):
    if geom.is_empty:
        return []
    polys = list(geom.geoms) if geom.geom_type == "MultiPolygon" else [geom]
    return [list(p.exterior.coords) for p in polys]


def build(src_path, dst_path, steps, step_m):
    src = json.loads(src_path.read_text(encoding="utf-8"))
    feats = src["features"] if src.get("type") == "FeatureCollection" else [src]
    geom_data = feats[0].get("geometry", feats[0])
    rings = geom_data["coordinates"]
    if len(rings) < 2:
        print("FEHLER: Maske ohne Loecher.", file=sys.stderr)
        sys.exit(1)

    # Loecher (rings[1:]) = sichtbare DE+See-Flaeche -> als Polygone vereinigen
    de = unary_union([shape({"type": "Polygon", "coordinates": [r]}) for r in rings[1:]])
    de_merc = _map_xy(to_merc, de)

    features = []
    for i in range(1, steps + 1):
        d = i * step_m
        buf = de_merc.buffer(d, quad_segs=QUAD_SEGS)
        if SIMPLIFY_M > 0:
            buf = buf.simplify(SIMPLIFY_M, preserve_topology=True)
        buf_ll = _map_xy(to_lonlat, buf)
        holes = [round_ring(r) for r in exterior_rings_of(buf_ll)]
        features.append({
            "type": "Feature",
            "properties": {"role": "de-feather", "step": i, "dist_merc_m": d},
            "geometry": {"type": "Polygon", "coordinates": [WORLD_RING] + holes},
        })
        print(f"  Stufe {i:2d}: d={d:7.0f} m  Pufferringe={len(holes)}  "
              f"Punkte={sum(len(r) for r in holes)}")

    fc = {
        "type": "FeatureCollection",
        "properties": {"role": "de-feather-stack", "steps": steps, "step_merc_m": step_m,
                       "quelle": "deutschland_maske.geojson (Loecher), Web-Mercator-Puffer"},
        "features": features,
    }
    out = json.dumps(fc, separators=(",", ":"), ensure_ascii=False)
    dst_path.write_text(out, encoding="utf-8")
    print(f"\nGeschrieben: {dst_path}  ({dst_path.stat().st_size // 1024} KB, {steps} Stufen)")


if __name__ == "__main__":
    here = pathlib.Path(__file__).resolve().parent
    default_src = here.parent / "data" / "deutschland_maske.geojson"
    default_dst = here.parent / "data" / "deutschland_maske_feather.geojson"
    ap = argparse.ArgumentParser(description="Baut gepufferte Verlaufs-Stufen fuer die weiche Maskenkante.")
    ap.add_argument("--src", default=str(default_src))
    ap.add_argument("--dst", default=str(default_dst))
    ap.add_argument("--steps", type=int, default=STEPS)
    ap.add_argument("--step-m", type=float, default=STEP_M)
    args = ap.parse_args()

    src_path = pathlib.Path(args.src)
    if not src_path.exists():
        print(f"FEHLER: Quelle nicht gefunden: {src_path}", file=sys.stderr)
        sys.exit(1)
    print(f"Quelle: {src_path}")
    print(f"Stufen: {args.steps}  |  Schritt: {args.step_m} Mercator-m  |  Simplify: {SIMPLIFY_M} m")
    print("Berechne Puffer:")
    build(src_path, pathlib.Path(args.dst), args.steps, args.step_m)
