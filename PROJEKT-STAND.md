# Charakter-Netz – Projektstand (Version 2.12)

Diese Datei beschreibt den aktuellen Stand, damit die Arbeit in einem neuen Chat nahtlos weitergehen kann.
**Hier stehen keine Passwörter oder geheimen Schlüssel – und das soll so bleiben (das Repo ist öffentlich).**

## Links
| Was | Link |
|---|---|
| Live-App | https://timgohricke-cpu.github.io/Charakter_Netz/ |
| GitHub-Repo | https://github.com/timgohricke-cpu/Charakter_Netz (Branch `main` wird veröffentlicht) |
| Datenbank-Skript | https://github.com/timgohricke-cpu/Charakter_Netz/blob/main/supabase/schema.sql |
| Skript zum Kopieren (roh) | https://raw.githubusercontent.com/timgohricke-cpu/Charakter_Netz/main/supabase/schema.sql |
| Supabase-Projekt | https://supabase.com/dashboard/project/cecddgekcowcxripwxzi |
| SQL Editor | https://supabase.com/dashboard/project/cecddgekcowcxripwxzi/sql/new |
| Anmelde-Einstellungen | https://supabase.com/dashboard/project/cecddgekcowcxripwxzi/auth/providers |
| Nutzer verwalten | https://supabase.com/dashboard/project/cecddgekcowcxripwxzi/auth/users |
| Bilder (Storage) | https://supabase.com/dashboard/project/cecddgekcowcxripwxzi/storage/buckets |
| GitHub-Pages-Einstellung | https://github.com/timgohricke-cpu/Charakter_Netz/settings/pages |

## Aufbau
Statische PWA ohne Build-Schritt und ohne externe Bibliotheken zur Laufzeit, gehostet auf GitHub Pages (Branch `main`, Ordner `/`).

| Datei | Inhalt |
|---|---|
| `index.html` | Grundgerüst, **Content-Security-Policy** (erlaubt nur die eigene Seite + `https://cecddgekcowcxripwxzi.supabase.co`) |
| `config.js` | Supabase-URL, öffentlicher *publishable key*, `EMAIL_DOMAIN` |
| `app.js` | Gesamte App (ca. 2600 Zeilen, ein IIFE, kein Framework) |
| `style.css` | Design inkl. Hell-/Dunkelmodus über CSS-Variablen (`:root` / `:root[data-theme=light]`) |
| `sw.js` | Service Worker, Cache-Name **`charakter-netz-v12`** – bei jeder Änderung an App-Dateien hochzählen (zusammen mit `APP_VERSION` in `app.js`, aktuell 2.12) |
| `vendor/supabase.js` | `@supabase/supabase-js` 2.119.2, lokal mit esbuild gebündelt (IIFE, global `supabase`) |
| `supabase/schema.sql` | Komplettes Datenbank-Skript; **idempotent** (kann jederzeit erneut ausgeführt werden) |
| `manifest.webmanifest`, Icons | Installation als App |

Bundle neu bauen (falls nötig):
```
npm i @supabase/supabase-js@<version> esbuild
echo "export { createClient } from '@supabase/supabase-js';" > entry.js
npx esbuild entry.js --bundle --minify --format=iife --global-name=supabase --target=es2020 --platform=browser --outfile=vendor/supabase.js
```

### Datenbank (Supabase / Postgres)
- `profiles` (id = auth.users.id, `username`, eindeutig über `lower(username)`), wird per Trigger beim Registrieren angelegt
- `boards` (owner_id, name, map_path/map_w/map_h, **members_can_edit** („Alle Mitglieder dürfen bearbeiten“, seit 2.11), **cover_path** (Titelbild, seit 2.10; Prüfregel: nur `<board-id>/cover-<uuid>.jpg`), **share_token** – nur über Funktion lesbar)
- `characters` (name, short, info, place, image_path, x, y, map_x, map_y, **dead**, **location_id** (Ort, seit 2.12))
- `locations` (seit 2.12: **Orte** – name 1–60 Zeichen, map_x/map_y 0…1 oder beide leer; Fremdschlüssel `(board_id, location_id)` → Ort im selben Board, `on delete set null (location_id)`: Ort gelöscht → Charaktere bleiben, nur ohne Ort; höchstens **500 je Board** (`limit_locations`))
- `links` (a, b, short, long) – beide Charaktere müssen zum selben Board gehören
- `factions` (name, color `#rrggbb`) und `character_factions` (Zuordnung, mehrere je Charakter, `position` = Reihenfolge)
- `board_visits` (wer hat welches geteilte Board besucht → „Mit mir geteilt“; **can_edit** = Bearbeitungsrecht dieses Mitglieds, seit 2.11 – ändert nur der Ersteller, Trigger `protect_visits`)
- `character_notes` (seit 2.11: Notizzettel – character_id, kind `note`/`guess`/`decision`, body 1–280 Zeichen, author_id/author_name/created_at setzt der Trigger `set_note_author`, höchstens **4 je Charakter** (`limit_notes`); nur anheften/entfernen, kein Ändern)
- Funktionen (API): `open_shared_board(board, token)`, `get_share_token`, `reset_share_link(board, remove_visitors)`, `transfer_board_owner(board, new_owner)` (seit 2.8), `delete_my_account` – prüfen selbst, wer angemeldet ist. Der Supabase Security Advisor meldet für diese **5** „Signed-In Users Can Execute SECURITY DEFINER Function“: **gewollt**, die App ruft sie auf.
- Besitzer (`owner_id`) ist für niemanden direkt änderbar (keine Spalten-Berechtigung + Trigger `protect_columns`); nur `transfer_board_owner` setzt dafür kurz `cn.transfer` (wie `cn.rotate` beim Link erneuern)
- Hilfsfunktionen für die Rechte-Regeln liegen im Schema **`private`** (nicht über die API erreichbar): `private.is_board_owner`, `can_read_board`, **`can_edit_board`** (Ersteller oder Mitglied mit `can_edit`/`members_can_edit`, seit 2.11), **`can_write_image`** (Bilder: Ersteller alles, Bearbeiter alles außer `cover-…`), `can_see_profile`, `board_id_from_path`, `board_image_quota_ok`
- Bearbeiter (seit 2.11): `characters`, `links`, `factions`, `character_factions`, `character_notes`, `locations` (seit 2.12) und Bilder über `can_edit_board`; `boards` ändern dürfen sie nur bei Inhaltsspalten (Weltkarte) – Name, Titelbild und `members_can_edit` schützt `protect_columns` (`not_owner`). Teilen, Link erneuern, Mitglieder entfernen, Ersteller übertragen, Board löschen: nur Ersteller.
- Storage-Bucket `board-images` (privat), Pfad `<board-id>/<datei>.jpg`, Auslieferung über signierte URLs (1 h)
- Grenzen: 200 Boards/Konto, 2000 Charaktere, 10 000 Verbindungen, 50 Fraktionen je Board, 10 Fraktionen je Charakter, 4 Notizzettel je Charakter (je ≤ 280 Zeichen), 500 Orte je Board, 3000 Bilder je Board (`board_image_quota_ok`)
- Ändern ist nur bei Inhaltsspalten erlaubt (spaltenweise `grant update`); ID, Board und Zeitstempel sind fest
- Trigger `cn_protect_email` auf `auth.users`: Die Anmelde-Adresse kann nachträglich nicht geändert werden

### Anmeldung
Benutzername + Passwort über Supabase Auth mit Pseudo-E-Mail.
- Erlaubte Benutzernamen: 2–24 Zeichen, `A–Z a–z 0–9 . _ -` sowie **Japanisch** (Hiragana, Katakana, Kanji, ー, 々). Gespeichert wird die NFKC-Form (Halbbreiten-Katakana → normale Katakana, Vollbreiten-Buchstaben → ASCII). Regel doppelt: `USERNAME_RE` in `app.js` und `private.cn_username_ok()` in `schema.sql` – **immer beide gleich ändern**.
- Pseudo-E-Mail: reine ASCII-Namen `<name klein>@users.charakter-netz.app` (wie bisher); sonst `u+<erste 40 Hex-Zeichen von SHA-256(name klein)>@users.charakter-netz.app`. Doppelt: `emailFor()` in `app.js` und `private.cn_email_for()` – **müssen übereinstimmen**, sonst schlägt die Registrierung fehl.
In Supabase muss **„Confirm email“ ausgeschaltet** sein. Kein Passwort-Reset per E-Mail möglich (nur im Dashboard unter *Users*).

### Freigabe-Links
Format: `…/Charakter_Netz/#/s/<board-id>/<share-token>`. Nach dem Öffnen wird intern auf `#/b/<board-id>/netz` umgeleitet und der Besuch gespeichert.
Ohne gültiges Token kein Zugriff. „Neuen Link erzeugen“ macht den alten ungültig.

## Funktionen
**Konto:** Registrieren, Anmelden, „Angemeldet bleiben“ (an: localStorage, aus: sessionStorage), Abmelden, Passwort ändern (mit altem Passwort), Konto löschen (mit Benutzername + Passwort, löscht Bilder, Boards, alles).
**Titelbild (seit 2.10):** Auf der eigenen Board-Karte „🖼 Titelbild“ → Bild wählen (wird auf max. 1600 px verkleinert, als JPEG neu kodiert, Datei `<board-id>/cover-<uuid>.jpg`), ersetzen oder entfernen (alte Datei wird gelöscht). Erscheint oben auf der Board-Karte (16:9) – auch bei Besuchern unter „Mit mir geteilt“. Export/Import enthalten das Titelbild.
**Dialoge sperren den Hintergrund (seit 2.10):** Solange ein Dialog offen ist (`html.modal-open`), scrollt/zoomt nichts dahinter; Dialog-Inhalt und Vorschlagslisten reichen das Wischen nicht an den Hintergrund weiter (`overscroll-behavior: contain`); Viewport `interactive-widget=resizes-content` (Tastatur verschiebt die Seite nicht).
**Handy-Größen (seit 2.10, ≤ 720 px oder Touch ≤ 1024 px):** Grundschrift 16 px, Eingabefelder 16 px (das iPhone zoomt sonst beim Antippen heran), Knöpfe mindestens 38–42 px hoch; Netz startet auf dem Handy mit Zoom ≥ 0,6 um den Charakter mit den meisten Verbindungen (statt alles winzig einzupassen, „Alles zeigen“ passt weiterhin alles ein), Namen auf dem Handy mindestens ca. 12 px.
**Startseite:** „Meine Boards“ (Teilen, Titelbild, Umbenennen, Exportieren, Löschen), „Mit mir geteilt“ („nur ansehen“ bzw. „✏️ darf bearbeiten“, aus Liste entfernen), Import, Banner zur Übernahme lokaler V1-Boards.
**Ersteller übertragen (seit 2.8, nur Ersteller):** Im Teilen-Dialog unter „Mitglieder – wer hat Zugriff?“ steht oben man selbst („👑 Ersteller (du)“), darunter jeder Besucher mit Knopf „👑 Zum Ersteller machen“. Rückfrage mit Häkchen „Ich habe verstanden …“ (erst dann klickbar), „Abbrechen“ führt zurück zum Teilen-Dialog. Der neue Ersteller muss das Board schon über den Link geöffnet haben (steht in `board_visits`). Danach: neuer Ersteller kann alles (bearbeiten, teilen, Bilder, löschen) und steht nicht mehr in der Besucherliste; der bisherige Ersteller wird Besucher (Nur-Lesen, „Mit mir geteilt“) und kann es nicht selbst zurückholen. Bilder, Freigabe-Link und übrige Besucher bleiben. Der Server prüft alles (`transfer_board_owner`): Fehler `not_owner`, `invalid_new_owner`, `new_owner_no_access`, `limit_boards_new_owner` (200 Boards) → deutsche Meldungen.
**Teilen / Einladen (nur Ersteller):** Knopf „📤 Board teilen“ in der Kopfleiste und „📤 Einladen“ auf der Board-Karte. Dialog mit „Teilen …“ (Teilen-Menü des Geräts: WhatsApp, Discord, Telegram, Mail … – `navigator.share`) und direkten Knöpfen WhatsApp, Telegram, Discord (Link kopieren + Discord öffnen, Discord hat keinen Teilen-Link), E-Mail, SMS (nur Handy), Link kopieren; Besucherliste; Link erneuern (optional alle Besucher entfernen). Besucher sehen keinen Teilen-Knopf, der Server gibt den Schlüssel nur dem Ersteller.
**App weiterempfehlen (alle):** 📣 in der Kopfleiste (Startseite und Anmeldeseite) teilt nur den Link zur App, ohne Board.
**Update-Hinweis:** erscheint nur, wenn auf dem Server wirklich eine andere `APP_VERSION` liegt.
**Rechte (seit 2.11 mit Bearbeitungsrechten):** Neue Mitglieder sehen ein Board nur an („👁 Nur ansehen · von …“). Der Ersteller kann im Teilen-Dialog unter „Mitglieder – wer hat Zugriff?“ **„✏️ Alle Mitglieder dürfen bearbeiten“** einschalten (gilt auch für künftige Mitglieder) oder **je Mitglied „✏️ Bearbeiten“** an-/ausschalten. Bearbeiter (Kopfleiste „✏️ Bearbeiten · von …“, auf der Startseite „✏️ darf bearbeiten“) können Charaktere, Verbindungen, Fraktionen, Bilder, Weltkarte, Anordnen und Notizzettel bearbeiten – Teilen/Einladen, Umbenennen, Titelbild, Mitglieder verwalten, Ersteller übertragen und Löschen bleiben beim Ersteller. In `app.js`: `isOwner()` (Ersteller) und `canEdit()` (Ersteller oder Bearbeiter). Durchgesetzt per Row Level Security auf dem Server.
**Notizzettel (seit 2.11):** In der Infokarte eines Charakters Abschnitt „📝 Notizzettel (n/4)“: „+ Zettel anheften“ (Art 💭 Vermutung / ✅ Entscheidung / 📝 Notiz, Text bis 280 Zeichen mit Zähler), jeder Zettel zeigt Art, Text, Verfasser und Datum; „✕“ → „Entfernen?“ → entfernt (zwei Klicks). Höchstens 4 je Charakter. Im Netz hängen die Zettel oben rechts am Kreis (2 × 2, leicht schräg, Pinnnadel, Farbe je Art, Text auf 3 Zeilen gekürzt); Antippen/Enter öffnet den Zettel (mit „Zum Charakter“); sie wandern beim Verschieben mit, werden bei der Auswahl mit abgeblendet, aus der Ferne nur als farbige Zettel ohne Text gezeigt; Linienbeschriftungen und Namen unter Zetteln werden ausgeblendet; „Alles zeigen“ passt die Zettel mit ein. Schalter „📝 Zettel“ (nur wenn es Zettel gibt; an/aus gemerkt: `localStorage cn-notes`). Anheften/Entfernen: Ersteller und Bearbeiter; sehen: alle Mitglieder. Export/Import enthalten die Zettel (beim Import wird man selbst Verfasser).
**Orte (seit 2.12) – örtliche Zusammenfassung, getrennt von Fraktionen:** Ein Ort fasst Charaktere zusammen, die auf der Weltkarte nur als **ein Punkt** erscheinen sollen. Jeder Charakter gehört zu höchstens einem Ort.
- *Anlegen im Netz* (Ersteller/Bearbeiter): Knopf „📍 Neuer Ort“ → Wähl-Modus (Leiste „Kreise anklicken (nochmal = wieder entfernen) · n gewählt · Weiter → · Abbrechen“, andere Werkzeuge solange ausgeblendet). Klick/Antippen/Enter auf einen Kreis fügt hinzu, erneut nimmt ihn wieder heraus; gewählte Kreise haben nur in diesem Modus einen blauen Ring. „Weiter“ → Dialog „📍 Neuer Ort“ (Name, Liste der gewählten, Hinweis wenn jemand den Ort wechselt) → „Weiter: Position auf der Karte →“ → auf die Weltkarte klicken → gespeichert (Ort + Zuordnungen). Ohne Weltkarte wird ohne Position gespeichert. „Abbrechen“ beim Platzieren führt zurück zum Dialog.
- *Weltkarte:* Ein Punkt je Ort mit der Anzahl und „📍 Name“; die Position des Ortes **überdeckt** die Kartenpositionen seiner Mitglieder (die gespeichert bleiben und zurückkommen, wenn der Ort gelöscht wird oder sie ihn verlassen). Maus darüber, Tastatur-Fokus oder (Handy) erstes Antippen fächert die Mitglieder **halbdurchsichtig** (Deckkraft 0,45) in Ringen um den Punkt auf, der Name rutscht unter den Fächer; Mitglied anklicken → Infokarte; Punkt anklicken (Handy: zweites Antippen) / Enter → Ort-Dialog. Tippen auf freie Karte schließt den Fächer. Knopf „📍 Orte (n)“ listet alle Orte. „Noch nicht auf der Karte“ zählt Ortsmitglieder als platziert.
- *Ort-Dialog:* Name, Mitglieder (anklickbar), „🔍 Im Netz zeigen“, „Auf Weltkarte zeigen“; Bearbeiter: „Bearbeiten“ (Name, „← Charaktere im Netz wählen“ mit vorgewählten Mitgliedern, „Position ändern“) und „Löschen“ (Rückfrage).
- *Nur diese zeigen (wie Fraktionen):* Legende im Netz hat unter „Orte“ einen Eintrag je Ort (📍, ohne Farbe; Klick = nur seine Charaktere, erneut = aufheben); im Auswahl-Fenster Abschnitt „Orte“ mit eigenem Schalter „Mit ihren Verbindungen“. Das Aussehen der Charaktere im Netz ändert sich durch Orte nicht.
- *Charakter-Formular:* unter „Standort“ Auswahl „Ort (optional)“ (auch für neue Charaktere); Infokarte zeigt „📍 Ort“ (anklickbar), „Auf Weltkarte zeigen“ öffnet den Ort aufgefächert mit hervorgehobenem Charakter. Tabelle: Standort-Spalte „📍 Ort · Beschreibung“, Suche findet Ortsnamen.
- Export/Import enthalten Orte (`locations: [{id, name, mapPos}]`, je Charakter `location`); Import prüft Name (≤ 60), Position (0…1), unbekannte Bezüge → ohne Ort.
**Charakternetz:** Linien leicht gebogen (Bogen ≤ 36 px), in der Farbe der gemeinsamen Fraktion (sonst grau); Linienbeschriftung rückt zum weniger verbundenen Ende (64 %); Kreise frei setzen (Modus „＋ Charakter“), ziehen, verbinden (Modus „🔗 Verbinden“), Linienbeschriftung (Kurzbeschreibung) über den Kreisen, Klick → Infokarte bzw. lange Beschreibung; Zoom (Mausrad, Pinch), „Alles zeigen“.
**Fraktionen:** keine, eine oder mehrere je Charakter; Eingabe mit Vorschlägen und „+ Neue Fraktion anlegen“ (Vorschlag wird erst beim Antippen/Klicken gewählt, nicht schon beim Berühren – die Liste lässt sich auf dem Handy wischen; seit 2.9); Rand und Name in Farbabschnitten; ohne Fraktion neutral (dunkel: weiß); Verwaltung über „🎨 Fraktionen“ (Farbe, Name, Löschen); Legende oben rechts (Fraktion anklicken = nur ihre Mitglieder zeigen, erneut klicken = aufheben).
**Verstorben:** behalten ihre Fraktionsfarben, werden aber verblasst/halbdurchsichtig dargestellt (Netz: Deckkraft 0,5; Karte, Tabelle, Infokarte ebenso), „†“ hinter dem Namen, Bild schwarz-weiß. Legende: „Verstorben † (verblasst)“.
**Übersicht im Netz (seit 2.7):**
- *Beschriftungen ohne Überlappung:* Linienbeschriftungen, die eine wichtigere Beschriftung oder einen Kreis überdecken würden, werden ausgeblendet (Klasse `culled`); Namen ebenso (`name-off`, Wichtigere zuerst). Beim Darüberfahren, Tastatur-Fokus und in der Auswahl erscheinen sie.
- *Hover (Maus):* Kreis + Verbundene + ihre Linien hervorgehoben, Rest abgeblasst (0,3 bzw. 0,12); die Beschriftungen der Verbindungen erscheinen (untereinander überlappungsfrei).
- *Detailstufen* (`data-lod` am Netz): nah (Zoom ≥ 0,55) alles; mittel (≥ 0,3) keine Linienbeschriftungen, Namen nur für Rang a/b (Top 40 %); fern nur Rang a (Top 15 %, mind. 8), ohne Initialen. Namen werden beim Herauszoomen mitvergrößert (`--name-scale`, bis ×5), damit sie lesbar bleiben.
- *Fraktionsinseln* (🏝, an/aus wird im Browser gemerkt: `localStorage cn-islands`): zarte Fläche um alle Charaktere mit dieser **Hauptfraktion** (= erste Fraktion in ihrer Liste; seit 2.8 – vorher nur Charaktere mit genau einer Fraktion), jeder Charakter gehört höchstens zu einer Insel; verzweigt entlang des kürzesten Verbindungsbaums; Mitglieder weiter als 430 px auseinander bilden eigene Teilinseln; Fraktionsname über jeder Teilinsel. Im Charakter-Formular steht der Hinweis „Die erste Fraktion ist die Hauptfraktion …“.
- *„✨ Anordnen“* (nur Ersteller, mit Rückfrage, seit 2.8 **nach Fraktionsinseln**): jede Fraktion wird genau **eine** Insel (Zuordnung nach Hauptfraktion), Sonnenblumen-Muster mit den Wichtigsten in der Mitte; Charaktere mit weiteren Fraktionen bekommen die äußeren Plätze auf der Seite, die zu diesen Fraktionen zeigt. Inseln werden als Kreise dicht gepackt, verwandte Inseln (Verbindungen, gemeinsame Mitglieder) nebeneinander; ohne Fraktion = eigene Gruppe. Danach Kräfte-Simulation ohne Überlappung (Abstand ≥ 64 px); der Zug der Verbindungen wird durch √(Verbindungszahl) geteilt, damit Viel-Verbundene auf ihrer Insel bleiben. Kein Zufall. Speichert alle Positionen (6 parallel); „↶ Rückgängig“ stellt die vorige Anordnung wieder her (nur bis zum Neuladen). Funktion `autoLayout()` in `app.js` (für Tests als `window.__cnLayout`).
**Auswahl im Netz (seit 2.6):** Knopf „🔍 Auswahl“ (für Ersteller und Besucher) öffnet ein Fenster: Fraktionen (mehrere) und einzelne Charaktere (Liste mit Suche) auswählen, jeweils mit eigenem Schalter „Mit ihren Verbindungen“ (Fraktionen: aus, Charaktere: an), Status „Beide“ (Standard) / „Lebende“ / „Verstorbene“, „Alles zurücksetzen“. Solange das Fenster offen ist, wählt ein Klick auf einen Kreis ihn aus/ab. Abkürzungen: Fraktion in der Legende anklicken; Infokarte „🔍 Im Netz hervorheben“ (Charakter + alle Verbundenen). Darstellung: Ausgewählte mit gestricheltem Leuchtring, ihre Verbindungen dicker in Akzentfarbe, alle nicht Gezeigten nur minimal sichtbar (Deckkraft 0,08), sichtbare Verstorbene moderat (0,5). Der Knopf zeigt „🔍 Auswahl · sichtbar/gesamt“, daneben „✕ Auswahl aufheben“. Die Auswahl gilt je Board und bleibt beim Wechsel der Ansicht, nicht nach Neuladen (`focusStates` in `app.js`).
**Wichtigkeit:** Kreisradius 32 + 4,5·√(Verbindungen), höchstens 52.
**Weltkarte:** Kartenbild hochladen, Charaktere platzieren (auch aus „Noch nicht auf der Karte“), Pins in Fraktionsfarben.
**Tabelle:** Suche (auch nach Fraktion / „verstorben“), Sortierung (auch per Tastatur), Fraktions-Spalte.
**Tastatur:** Kreise und Linienbeschriftungen im Netz sind per Tab erreichbar, Enter öffnet sie.
**Hell-/Dunkelmodus:** ☀️/🌙 in der Kopfleiste, wird gespeichert, Start nach Systemeinstellung.
**Import/Export:** JSON (Format-Version 2, inkl. Bilder als Data-URL, Fraktionen, Status); alte V1-Dateien werden weiter angenommen.
**Installation:** Abfrage „Desktop-Symbol erstellen?“ (einmal je Browser), Knopf „⬇ App installieren“, Anleitung für iPhone und für den WhatsApp-Browser („Im Browser öffnen“).
**Updates:** Nie neu installieren nötig. Der Service Worker lädt immer zuerst vom Server (`updateViaCache: 'none'`, Prüfung beim Zurückkehren in die App und alle 30 min). Läuft im offenen Fenster noch die alte Fassung, erscheint „Eine neue Version ist da – Jetzt aktualisieren“. **Nie ändern:** `id`, `start_url`, `scope` im Manifest und den Pfad `/Charakter_Netz/` – sonst sehen Browser es als neue App.
**Einladungen:** Freigabe-Link abgemeldet geöffnet → Einladung wird 2 Tage in `localStorage` (`cn-invite`) gemerkt (überlebt Installation, Browser und installierte App teilen sich den Speicher; auf dem iPhone nicht – dort zuerst Konto im Browser anlegen). Einladungsseite mit Schritten: 1. App installieren (Knopf, wenn der Browser es anbietet), 2. Konto erstellen (Reiter „Registrieren“ vorausgewählt) oder anmelden, 3. Board wird automatisch angehängt und geöffnet („… wurde zu ‚Mit mir geteilt‘ hinzugefügt“). Ist man beim Start schon angemeldet und eine Einladung wartet, wird sie sofort eingelöst. Manifest: `handle_links: preferred`, `launch_handler` + `launchQueue` öffnen Links in der laufenden App.
**Japanisch:** Alle Texte erlauben beliebige Zeichen. Suche ignoriert Groß/klein, Voll-/Halbbreite und Hiragana/Katakana; Sortierung mit `Intl.Collator(['de','ja'])`; Enter während der IME-Umwandlung löst nichts aus; Beschriftungsbreite rechnet breite Zeichen doppelt; japanische Schriften in der Font-Liste.

## Sicherheit
- Row Level Security auf allen Tabellen und im Storage, anon-Rolle ohne Tabellenrechte
- Freigabe-Token nur für den Ersteller lesbar; Benutzernamen nur sichtbar, wenn man ein Board teilt
- Strenge CSP, kein CDN, kein `innerHTML` mit Nutzertexten, Import wird geprüft
- Clickjacking-Schutz: In einem fremden `<iframe>` startet die App nicht (GitHub Pages kann `frame-ancestors` nicht als Header setzen)
- Interne Trigger-Funktionen sind für `authenticated` nicht aufrufbar
- Signierte Bildadressen (1 h) werden bei lange offenen Boards automatisch erneuert; nach Entzug des Zugriffs bleiben bereits ausgegebene Adressen höchstens 1 h gültig
- Supabase-Einstellung: „Minimum password length“ = 8 (Auth → Providers → Email)
- Bilder werden neu kodiert (entfernt GPS/EXIF), privat gespeichert
- Der *publishable key* in `config.js` ist öffentlich gedacht. **Niemals** den `service_role`/secret key oder das Datenbank-Passwort ins Repo oder in einen Chat geben.

## Tests
**`bash tests/run_all.sh`** – statische Prüfungen, Datenbank (lokales Postgres, frisch + Upgrade + doppelt) und Oberfläche (Chrome headless mit nachgebautem Supabase). Am Ende muss „ALLE TESTS BESTANDEN“ stehen. Details und Live-Prüfliste: `tests/README.md`.
Stand 04.12.2026 (Version 2.12): 29 statische + 1237 Datenbank- + 381 Oberflächen-Prüfungen (1647), alle bestanden.

## Testboards
- `tests/data/silber.json` (erzeugt von `tests/data/make_silber.py`): „Silber – Die Trilogie der Träume“ (Kerstin Gier), Stand Ende Band 3: 81 Charaktere (auch Nebenfiguren ohne Verbindung, z. B. Lehrkräfte), 167 Verbindungen (feste Fakten wie Familie bleiben, Beziehungen zeigen den letzten Stand, Verlauf in der langen Beschreibung), 15 Fraktionen, viele Mehrfach-Fraktionen – über „Importieren“ in ein Konto laden (liegt im Konto test_ersteller). Gedacht für „✨ Anordnen“/Inseln und als Board für „Ersteller übertragen“ (test_ersteller → test_besucher und zurück). Nebenfiguren, über die die Quellen wenig sagen, sind ausdrücklich so beschrieben.

## Arbeitsweise / Hinweise für Claude
- Supabase ist aus der Cloud-Arbeitsumgebung von Claude **nicht erreichbar** (Proxy). Getestet wird im **Browser-Fenster der Claude-Desktop-App** auf der Live-Seite oder einer Testkopie (z. B. Unterordner `v2-test/` auf `main`, danach wieder löschen).
- Änderungen an `supabase/schema.sql` muss **Tim selbst** im SQL Editor ausführen (Skript komplett einfügen → Run). Vorher lokal mit Postgres + nachgebautem `auth`/`storage`-Schema testen (frische Installation **und** Upgrade).
- Nach Änderungen an App-Dateien den Cache-Namen in `sw.js` hochzählen. GitHub Pages cacht Dateien 10 Minuten; der Service Worker fragt mit `cache: 'no-cache'` nach.
- PostgREST-Einbettungen zwischen `boards` und `profiles` brauchen den Fremdschlüsselnamen (`profiles!boards_owner_id_fkey`), weil es zwei Wege gibt.
- `boards` hat spaltenweise Rechte: nie `select('*')` auf `boards` verwenden.
- Commit-Nachrichten auf Deutsch.
- **Schreibzugriff:** Seit 22.11.2026 schreibt Claude mit Tims Zustimmung direkt ins Repo (GitHub-Verbindung der Sitzung, Commits auf `main`, Ordnerstruktur sauber). Gibt es keine Verbindung: ZIP liefern; beim Hochladen über die GitHub-Webseite **ganze Ordner** ins Fenster ziehen, sonst landen Dateien im Hauptordner. SQL führt immer Tim aus – **vor** den App-Dateien, wenn die neue App das neue SQL braucht (Claude lädt App-Dateien erst danach hoch).
- Jede Lieferung enthält die aktualisierten Tests (`tests/`) und diese Datei.
- Lokale Tests: `supabase/schema.sql` gegen Postgres 16 mit nachgebautem `auth`/`storage`-Schema (Rollen anon/authenticated, `auth.uid()` aus `request.jwt.claim.sub`); Oberfläche mit Playwright/Chrome und einem In-Memory-Nachbau des Supabase-Clients.
