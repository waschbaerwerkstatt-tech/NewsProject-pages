# Thermonuclear Review Log Karten-Hauptansicht

Stand: 2026-06-18

Ziel: Die Hauptseite `hauptansicht.html` maximal sechs Review-/Fix-Durchlaeufe
lang mit der Thermo-Nuclear-Rubrik pruefen und die Arbeit so dokumentieren,
dass keine endlose Ping-Pong-Schleife entsteht.

## Durchlauf 1

Reviewer: Hauptagent + zwei Subagents (`Socrates`, `Goodall`)

Findings:

- Blocker: `hauptansicht.html` war ein 1809-Zeilen-Monolith aus HTML, CSS,
  MapLibre-Setup, State, Rendering, Controls und Bootstrap.
- Blocker: UI-State wurde ueber viele Handler mit eigenen Kombinationen aus
  `renderPanel`, `rebuildSource`, `rebuildUnlessFrozen`, `updateTopicCounts`
  und DOM-Klassen synchronisiert.
- Major: Panel-Rendering und Event-Binding waren ueber Template-Strings,
  implizite Klassen und nachtraegliche `querySelector`-Verdrahtung gekoppelt.
- Major: `styles.js` war ein ungekapseltes generiertes Global-Asset.
- Major: Mehr-Standort-Fixtures (`CURATED_MULTI`) lagen direkt im Runtime-Code.

Massnahmen:

- CSS aus `hauptansicht.html` nach `hauptansicht.css` ausgelagert.
- Runtime-Code in `hauptansicht-map.js`, `hauptansicht-panel.js`,
  `hauptansicht-controls.js` und `hauptansicht-bootstrap.js` getrennt.

Offen fuer Durchlauf 2:

- Deploy-Skript muss die neuen Assets mitnehmen.
- UI-Transitionen muessen zentralisiert werden.
- Panel-Events brauchen explizite `data-action`-Vertraege statt verstreuter
  Einzelverdrahtung.
- `styles.js` und `CURATED_MULTI` brauchen eine klarere Asset-/Fixture-Grenze.

## Durchlauf 2

Reviewer: Subagent `Tesla`

Findings:

- Keine thermo-nuclear Findings.

Massnahmen vor dem Review:

- `scripts/deploy_karten_prototyp_share.sh` kopiert jetzt
  `hauptansicht.css` und alle `hauptansicht-*.js`-Assets in den
  veroeffentlichten Build.
- `commitView()` zentralisiert Panel-Render, Control-Sync, Map-Sync,
  Filter-Popover-Schliessen, Sheet-Stufe und optionales `flyTo`.
- Panel-Interaktionen laufen ueber stabile `data-action`-Attribute an
  `panelHead`/`panelBody`; lokale Einzelverdrahtung bleibt nur fuer
  Karussell-Swipe/-Navigation.
- Mehr-Standort-Prototypdaten liegen in `hauptansicht-fixtures.js`.
- `styles.js` bleibt generiertes Kartenstil-Asset; `hauptansicht-map-style.js`
  kapselt den Zugriff ueber `getMapStyle()` und `getCountryLabelFilter()`.

Verifikation:

- `node --check` fuer `styles.js` und alle `hauptansicht-*.js`: erfolgreich.
- `DRY_RUN=1 bash scripts/deploy_karten_prototyp_share.sh`: erfolgreich; alle
  neuen Hauptseiten-Assets sind im Dry-Run-Output vorhanden.
- Browser Desktop (`http://127.0.0.1:8772/hauptansicht.html`): Karte, Panel,
  Suche, Standortauswahl, Zurueck, Theme-Toggle und Hilfe-Modal ohne
  Konsolenfehler verifiziert.
- Browser Mobile (`390x844`): Karte, Bottom-Sheet, Filterbar-Abstand und
  Top-Pill ohne Konsolenfehler verifiziert.

Ergebnis:

- Schleife nach Durchlauf 2 beendet, weil keine Findings mehr vorhanden sind.
- Maximalgrenze von 6 Durchlaeufen wurde nicht ausgeschoepft.
