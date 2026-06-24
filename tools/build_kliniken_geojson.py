#!/usr/bin/env python3
"""Export kliniken.geojson fuer den Karten-Prototyp aus echten Daten.

Read-only Ableitung (operative DBs werden NICHT veraendert):
- Standorte aus bka_hospitals (hospitals.db), gefiltert auf gueltige Koordinaten,
  mit Steckbrief-Feldern (Betten, Notfallstufe, Behandlungsfaelle inkl.
  Schwaerzungs-Skala, Kinderklinik, Sicherstellungsauftrag).
- "Entwicklungen" je Klinik aus article_provider_links (articles.db): die der
  Klinik verlinkten Artikel werden nach Veroeffentlichungsdatum sortiert und
  transitiv verkettet; ein Abstand <= GAP_DAYS Tagen haelt eine Kette zusammen.
  Eine Kette = eine Entwicklung.
- Pro Entwicklung: Datumsspanne, kuratierte Themen (siehe Themen-Heuristik) und
  die Einzelmeldungen ({titel, datum(ISO), quelle, url, teaser}). Die
  Einzelmeldungen speisen Standort-Panel und globalen Feed der Hauptansicht.

Datenmengen sind klein (~830 verlinkte Artikel), darum werden ALLE Entwicklungen
mit ihren Einzelmeldungen ausgespielt (nicht nur die juengsten). Der Client
rechnet daraus pro Filter (Zeitraum + Themen) eine gefilterte Entwicklungs-Zahl
je Standort und baut die Cluster-Source neu auf.

Prototyp-Behelf (klar markiert):
- Themen: die rohen article_labels sind keine saubere Taxonomie (langer,
  verrauschter Tail). Sie werden per BEWUSST EINFACHER Schluesselwort-Heuristik
  auf eine kuratierte Handvoll Themen gemappt; der Rest bleibt
  "Unkategorisiert" (leere Themenliste). Keine Backend-Taxonomie.
- Fachabteilungs-Zahl: kein BKA-Feld, deterministisch aus standort_id/Betten
  erfunden (nicht belastbar).
- Region/Bundesland: real aus providers.bundesland, sonst aus dem PLZ-Praefix
  genaehert (Prototyp-Naeherung).

Aufruf (aus Repo-Root):
  PYTHONPATH=src .venv/bin/python3 \
    docs/prototypes/karten-frontend/tools/build_kliniken_geojson.py
"""
import datetime
import json
import os
import re
import sqlite3
from collections import defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))))
ART_DB = os.path.join(ROOT, "03_output/databases/articles.db")
HOSP_DB = os.path.join(ROOT, "03_output/databases/hospitals.db")
OUT = os.path.join(ROOT, "docs/prototypes/karten-frontend/data/kliniken.geojson")

GAP_DAYS = 3            # Ketten-Fenster: aufeinanderfolgende Artikel <= 3 Tage = 1 Entwicklung
TEASER_WORDS = 16

MONTHS = ["Jan.", "Feb.", "März", "Apr.", "Mai", "Juni",
          "Juli", "Aug.", "Sept.", "Okt.", "Nov.", "Dez."]

# ── Themen-Heuristik (Prototyp-Behelf) ───────────────────────────────────────
# Kuratierte Themen = Filter-Dimension der Hauptansicht. Jedes rohe Label wird
# per Substring auf HOECHSTENS eine Kategorie gemappt (erste passende Regel
# gewinnt); die Themen einer Entwicklung sind die Vereinigung ueber ihre Artikel.
# Reihenfolge ist Prioritaet — spezifischere/haertere Kategorien zuerst.
# muss mit TOPICS in hauptansicht.html übereinstimmen (Wert + Reihenfolge).
CURATED_TOPICS = ["Insolvenz", "Investition", "Trägerwechsel", "Personal", "Versorgung", "Reform"]
TOPIC_RULES = [
    ("Insolvenz", ["insolven", "defizit", "schließ", "schliess", "kliniksterb",
                   "pleite", "sanierung", "rettung", "notlage"]),
    ("Trägerwechsel", ["träger", "traeger", "übernahme", "uebernahme", "fusion",
                       "verkauf", "privatisierung", "kommunalisierung"]),
    ("Investition", ["investit", "fördermittel", "foerdermittel", "neubau",
                     "gebäude", "gebaeude", "finanzierung", "modernisierung",
                     "ausbau", "förder", "foerder"]),
    ("Personal", ["personal", "pflege", "mitarbeiter", "stelle", "tarif",
                  "streik", "ärzt", "aerzt", "gewerkschaft", "fachkräfte",
                  "fachkraefte", "personalie"]),
    ("Versorgung", ["versorgung", "ambulant", "leistungsgrupp", "zentralisierung",
                    "notfall", "patientensicher", "medizin", "geburtshilfe",
                    "onkolog", "qualität", "qualitaet"]),
    ("Reform", ["reform", "krankenhausplanung", "gesundheitspolitik", "politik",
                "gesetz", "planung", "krankenhauslandschaft"]),
]


def map_label(label):
    """Rohes Label -> kuratierte Kategorie oder None (erste passende Regel)."""
    low = (label or "").lower()
    for cat, keys in TOPIC_RULES:
        if any(k in low for k in keys):
            return cat
    return None


def ro(path):
    return sqlite3.connect(f"file:{path}?mode=ro", uri=True)


def parse_date(*candidates):
    for s in candidates:
        m = re.match(r"(\d{4})-(\d{2})-(\d{2})", s or "")
        if m:
            return datetime.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    return None


def first_words(text, n=TEASER_WORDS):
    words = re.findall(r"\S+", text or "")
    out = " ".join(words[:n])
    if len(words) > n:
        out += " …"
    return out


def teaser_for(title, teaser, body):
    if teaser and teaser.strip():
        return first_words(teaser)
    if body and body.strip():
        return first_words(body)
    return first_words(title) if title else ""


def fmt_date(d):
    return f"{d.day}. {MONTHS[d.month - 1]} {d.year}"


def date_label(start, end):
    if start == end:
        return fmt_date(end)
    if start.year == end.year and start.month == end.month:
        return f"{start.day}.–{fmt_date(end)}"
    return f"{fmt_date(start)} – {fmt_date(end)}"


# ── Region/Bundesland: PLZ-Praefix-Naeherung (Fallback) ──────────────────────
# Grobe Zuordnung der PLZ-Leitregion (erste zwei Ziffern) zum Bundesland; nur
# Fallback, wenn providers.bundesland fehlt. Bewusste Prototyp-Naeherung.
def _plz_map():
    def rng(a, b, bl):
        return {f"{i:02d}": bl for i in range(a, b + 1)}
    m = {}
    m.update(rng(1, 2, "Sachsen")); m["03"] = "Brandenburg"; m["04"] = "Sachsen"
    m["06"] = "Sachsen-Anhalt"; m["07"] = "Thüringen"; m.update(rng(8, 9, "Sachsen"))
    m.update(rng(10, 13, "Berlin")); m.update(rng(14, 16, "Brandenburg"))
    m.update(rng(17, 19, "Mecklenburg-Vorpommern"))
    m.update(rng(20, 22, "Hamburg")); m.update(rng(23, 25, "Schleswig-Holstein"))
    m.update(rng(26, 27, "Niedersachsen")); m["28"] = "Bremen"; m["29"] = "Niedersachsen"
    m.update(rng(30, 31, "Niedersachsen")); m.update(rng(32, 33, "Nordrhein-Westfalen"))
    m.update(rng(34, 36, "Hessen")); m.update(rng(37, 38, "Niedersachsen")); m["39"] = "Sachsen-Anhalt"
    m.update(rng(40, 48, "Nordrhein-Westfalen")); m["49"] = "Niedersachsen"
    m.update(rng(50, 53, "Nordrhein-Westfalen")); m.update(rng(54, 56, "Rheinland-Pfalz"))
    m.update(rng(57, 59, "Nordrhein-Westfalen"))
    m.update(rng(60, 65, "Hessen")); m["66"] = "Saarland"; m["67"] = "Rheinland-Pfalz"
    m.update(rng(68, 69, "Baden-Württemberg"))
    m.update(rng(70, 79, "Baden-Württemberg"))
    m.update(rng(80, 87, "Bayern")); m["88"] = "Baden-Württemberg"; m["89"] = "Bayern"
    m.update(rng(90, 97, "Bayern")); m.update(rng(98, 99, "Thüringen"))
    return m


PLZ2_BL = _plz_map()


# providers.bundesland speichert zwei Werte in Umschrift -> korrekte Schreibweise.
BL_FIX = {"Baden-Wuerttemberg": "Baden-Württemberg", "Thueringen": "Thüringen"}


def region_for(zip_code, real_bl):
    if real_bl and real_bl.strip():
        bl = real_bl.strip()
        return BL_FIX.get(bl, bl)
    z = re.sub(r"\D", "", zip_code or "")[:2]
    return PLZ2_BL.get(z, "Deutschland")   # leerer/kurzer Key matcht nie -> Default


# ── Fachabteilungs-Zahl: erfunden (kein BKA-Feld), deterministisch ───────────
def str_hash(s):
    h = 0
    for ch in str(s):
        h = (h * 31 + ord(ch)) & 0xFFFFFFFF
    return h


def fake_abteilungen(standort_id, beds):
    base = 6 + (str_hash(standort_id) % 7)          # 6..12 Grundstock
    by_beds = round((beds or 0) / 110)              # ~1 Abteilung je 110 Betten
    return max(4, min(34, base + by_beds))


def build_developments(items, labels, src_name):
    """items: list of dicts -> Liste Entwicklungen, juengste zuerst.

    Jede Entwicklung traegt die kuratierten Themen (Vereinigung der gemappten
    Labels) und ihre Einzelmeldungen.
    """
    dated = []
    for it in items:
        d = parse_date(it["published_at"], it["ingested_at"])
        if d is not None:
            dated.append((d, it))
    dated.sort(key=lambda x: x[0])

    chains, cur, prev = [], [], None
    for d, it in dated:
        if prev is None or (d - prev).days <= GAP_DAYS:
            cur.append((d, it))
        else:
            chains.append(cur)
            cur = [(d, it)]
        prev = d
    if cur:
        chains.append(cur)

    devs = []
    for ch in chains:
        start, end = ch[0][0], ch[-1][0]
        topics = []
        for _, it in ch:
            for lab in labels.get(it["article_id"], []):
                cat = map_label(lab)
                if cat and cat not in topics:
                    topics.append(cat)
        topics.sort(key=lambda c: CURATED_TOPICS.index(c))
        meldungen = []
        for d, it in sorted(ch, key=lambda x: x[0], reverse=True):
            meldungen.append({
                "titel": it["title"] or "(ohne Titel)",
                "datum": d.isoformat(),
                "quelle": src_name.get(it["source_id"], it["source_id"] or "Quelle"),
                "url": it["url"] or it["raw_url"] or "",
                "teaser": teaser_for(it["title"], it["teaser"], it["body_text"]),
            })
        devs.append({
            "start": start, "end": end,
            "topics": topics,
            "items": meldungen,
        })
    devs.sort(key=lambda x: x["end"], reverse=True)
    return devs


def main():
    hosp = ro(HOSP_DB)
    hospitals = hosp.execute("""
        SELECT standort_id, name, city, zip, traeger, hospital_url, beds_number, notfall_stufe,
               behandlungsfaelle, behandlungsfaelle_skala,
               is_kinderklinik, sicherstellungsauftrag, latitude, longitude
        FROM bka_hospitals
        WHERE latitude IS NOT NULL AND longitude IS NOT NULL
    """).fetchall()

    art = ro(ART_DB)
    prov = dict(art.execute("SELECT provider_id, standort_id FROM providers").fetchall())
    # Reales Bundesland je Standort (erste nicht-leere Angabe).
    real_bl = {}
    for sid, bl in art.execute("SELECT standort_id, bundesland FROM providers WHERE bundesland IS NOT NULL AND bundesland<>''"):
        real_bl.setdefault(sid, bl)
    # Publisher-Name je Source (publisher -> title -> source_id).
    src_name = {}
    for sid, pub, title in art.execute("SELECT source_id, publisher, title FROM sources"):
        src_name[sid] = (pub or title or sid)

    labels = defaultdict(list)
    for aid, lab in art.execute("SELECT article_id, label FROM article_labels"):
        labels[aid].append(lab)

    by_standort = defaultdict(list)
    for row in art.execute("""
        SELECT l.provider_id, a.article_id, a.published_at, a.ingested_at,
               a.title, a.teaser, a.body_text, a.url, a.raw_url, a.source_id
        FROM article_provider_links l JOIN articles a USING(article_id)
    """):
        standort = prov.get(row[0])
        if not standort:
            continue
        by_standort[standort].append({
            "article_id": row[1], "published_at": row[2], "ingested_at": row[3],
            "title": row[4], "teaser": row[5], "body_text": row[6],
            "url": row[7], "raw_url": row[8], "source_id": row[9],
        })

    features, dist, n_with, total_devs = [], [], 0, 0
    for (standort_id, name, city, zip_code, traeger, hospital_url, beds, notfall, faelle,
         faelle_skala, kinder, sicherstellung, lat, lon) in hospitals:
        devs = build_developments(by_standort.get(standort_id, []), labels, src_name) if standort_id in by_standort else []
        _w = (hospital_url or "").strip()
        website = (_w if _w.startswith(("http://", "https://")) else ("https://" + _w if _w else None))
        props = {
            "standort_id": standort_id,
            "name": name, "city": city,
            "region": region_for(zip_code, real_bl.get(standort_id)),
            "traeger": traeger,
            "website": website,
            "beds": beds, "notfall": notfall,
            "faelle": faelle, "faelle_skala": faelle_skala,
            "kinder": kinder, "sicherstellung": sicherstellung,
            "abteilungen": fake_abteilungen(standort_id, beds),   # erfunden
            "entwicklungen": len(devs),   # Gesamtzahl; auch von varianten/cluster-alle-kliniken.html genutzt
        }
        if devs:
            n_with += 1
            total_devs += len(devs)
            props["developments"] = [
                {
                    "end": d["end"].isoformat(),
                    "datum": date_label(d["start"], d["end"]),
                    "topics": d["topics"],
                    "items": d["items"],
                }
                for d in devs
            ]
        dist.append(len(devs))
        features.append({
            "type": "Feature",
            "geometry": {"type": "Point", "coordinates": [round(lon, 5), round(lat, 5)]},
            "properties": props,
        })

    fc = {"type": "FeatureCollection", "features": features}
    with open(OUT, "w", encoding="utf-8") as fh:
        json.dump(fc, fh, ensure_ascii=False, separators=(",", ":"))

    # Kalibrierungs-Hilfe: Verteilung der Entwicklungen je Klinik
    nz = sorted(x for x in dist if x > 0)

    def q(p):
        return nz[min(len(nz) - 1, int(p * len(nz)))] if nz else 0

    size_kb = os.path.getsize(OUT) / 1024
    print(f"geschrieben: {OUT}  ({size_kb:.0f} KB)")
    print(f"  Kliniken gesamt: {len(features)}")
    print(f"  davon mit Entwicklungen: {n_with}")
    print(f"  Entwicklungen gesamt: {total_devs}")
    print(f"  je Klinik (nur >0): max={nz[-1] if nz else 0} p99={q(0.99)} p90={q(0.90)} median={q(0.50)}")
    print(f"  Vorschlag STOPS_PT (Einzelklinik): [0, {q(0.50)}, {q(0.85)}, {q(0.97)}, {nz[-1] if nz else 0}]")


if __name__ == "__main__":
    main()
