<div align="center">

# WoW: Forever Addon-Manager für Linux

**Addons mit einem Klick aktuell halten und deine Charaktere samt Ausrüstung, Taschen und Bank auf einen Blick.**<br>
Funktioniert mit Steam/Proton, Lutris, Heroic, Bottles und Wine.

[![Herunterladen](https://img.shields.io/badge/Herunterladen-Linux%20x86__64-187a95?style=for-the-badge&logo=linux&logoColor=white)](https://github.com/m3rtl/wow-forever-addon-manager-linux/releases/latest/download/wow-forever-addon-manager-x86_64-linux)

[Alle Downloads](https://github.com/m3rtl/wow-forever-addon-manager-linux/releases/latest) · [Was ist neu?](CHANGELOG.md)

![Charakteransicht mit Arsenal-Bild und Ausrüstung](docs/screenshots/characters.png)

</div>

**Inhalt:** [Installation](#installation) · [Erster Start](#erster-start) · [Addons](#addons) · [Charaktere](#charaktere) · [Begleit-Addon](#begleit-addon) · [Vor dem Spielstart aktualisieren](#vor-dem-spielstart-aktualisieren) · [Häufige Fragen](#häufige-fragen) · [Datenschutz](#datenschutz) · [Kommandozeile und Quellcode](#kommandozeile-und-quellcode)

## Installation

1. Oben auf **Herunterladen** klicken.
2. Die Datei ausführbar machen: Rechtsklick → **Eigenschaften** → Haken bei **„Als Programm ausführen“** setzen.<br>
   Oder im Terminal: `chmod +x wow-forever-addon-manager-x86_64-linux`
3. Doppelklick auf die Datei. Fertig.

Das Programm aktualisiert sich danach selbst.

> Startet die Datei nicht? Dann ist dein System etwas älter (vor 2022). Starte das Programm dann [aus dem Quellcode](#kommandozeile-und-quellcode).

## Erster Start

1. **WoW-Ordner:** Der Manager sucht deine WoW: Forever-Installation selbst. Findet er sie nicht, wählst du den Ordner **„World of Warcraft“** einmal von Hand aus.
2. **Starterpaket wählen:** Die meisten Addons daraus kommen direkt von ihren Autoren, ohne Anmeldung.
3. **CurseForge-Key (freiwillig):** Manche Addons gibt es nur bei CurseForge. Mit einem kostenlosen Schlüssel lädt der Manager auch sie:
   - Auf [console.curseforge.com](https://console.curseforge.com) anmelden und einen API-Key erzeugen.
   - Im Manager unter **☰ → Einstellungen** einfügen.
4. **Begleit-Addon (freiwillig):** Der Manager bietet es beim ersten Start an. Du brauchst es für die [Charakteransicht](#charaktere).

## Addons

![Addon-Liste](docs/screenshots/main.png)

Fast alles erreichst du per **Rechtsklick auf ein Addon** oder über das **☰-Menü** oben rechts.

**Aktualisieren und installieren**

- **Updates mit einem Klick:** Veraltete Addons sind schon angehakt, ein Klick auf „Aktualisieren“ genügt.
- **Neue Addons finden:** Nach Kategorie oder Autor suchen und direkt installieren, mit Strg-Klick auch mehrere auf einmal. Per Rechtsklick wählst du eine bestimmte Version oder Beta/Alpha.
- **Drei Quellen:** CurseForge, GitHub und WoWInterface. Was der Manager nicht selbst erkennt, ordnest du per Rechtsklick → „Zuordnen …“ zu.
- **Addon-Pakete:** Fertige Starterpakete (z. B. für Einsteiger, Heiler, Tank) und Abos für Listen deiner Gilde. Neue Einträge aus einem Abo installiert der Manager nur, wenn du sie bestätigt hast.
- **WeakAuras:** Unter **☰ → WeakAuras-Updates …** prüft der Manager deine Auras auf wago.io; im Spiel erscheinen neue Versionen nach `/reload`. Das klappt mit WeakAuras-Versionen für Forever, die den Companion-Weg unterstützen (z. B. Musca Auras).

<img src="docs/screenshots/new-addon.png" alt="Neues Addon installieren" width="560">

**Wenn etwas schiefgeht**

- **Sicherung vor jedem Update:** Alte Versionen holst du unter **☰ → Sichern & Wiederherstellen → Backups** zurück.
- **Fehlerwächter:** Wirft ein Addon nach seinem Update plötzlich viele Fehler, meldet der Manager das und setzt es auf Wunsch zurück.
- **Patch-Übersicht:** Nach einem Spiel-Update siehst du, welche Addons passen und welche nicht. Veraltete lassen sich vorläufig abschalten.
- **Patch-Vorhersage (Beta):** Zeigt vor einem Spiel-Patch, welche Addons wegfallende Funktionen nutzen. Eine Vorwarnung, keine Garantie.
- **Wartezeit:** Automatische Updates installieren eine neue Version auf Wunsch erst nach einigen Stunden.

**Rund ums Spiel**

- **WoW direkt starten:** **▶ WoW starten** öffnet das Spiel über Battle.net. Der Startweg wird erkannt; sonst trägst du unter „Startbefehl anpassen …“ einen eigenen Befehl ein.
- **Im Hintergrund:** Läuft auf Wunsch im Tray und meldet neue Updates.
- **Mehrere Installationen und Rechner:** Mehrere WoW-Installationen in einem Programm; den Stand zweier Rechner gleichst du über einen Ordner von Syncthing, Nextcloud oder Dropbox ab.

## Charaktere

Oben im Fenster schaltest du von **Addons** auf **Charaktere** um (oder mit Strg+2). Die Daten liefert das [Begleit-Addon](#begleit-addon).

- **Dein Charakter im Bild:** Der Manager zeigt ihn so, wie er in Blizzards Online-Arsenal steht, mit seiner echten Ausrüstung. Das klappt ab Stufe 10 und ohne Anmeldung. Ein eigenes Bild oder ein Screenshot geht auch.
- **Tooltips wie im Spiel:** Fahr mit der Maus über einen Gegenstand und du siehst Werte, Verzauberung, Zufallswerte („des Tigers“) und Setboni. Die Angaben kommen von Wowhead.
- **Inventar:** Taschen, Bank und Kontobank, mit Suche. Die Bank erscheint, sobald du sie im Spiel einmal geöffnet hast.
- **Gold:** Stand je Charakter und die Summe über alle Charaktere samt Kontobank.
- **Tipps:** Was sich als Nächstes lohnt, zum Beispiel stärkere Teile in den Taschen, fehlende Verzauberungen oder ausgereizte Berufe. Eigene Aufgaben notierst du gleich daneben.
- **Beste Ausrüstung:** Welche Teile aus Taschen, Banken und von deinen anderen Charakteren besser sind und was dabei verloren geht. Die Punkte sind Richtwerte.
- **Statistik und Berufe:** Spielzeit, Tempo je Stufe, Sitzungen mit Highlights, Berufsstufen und passende Addon-Empfehlungen.
- **Alle Charaktere:** Vergleichstabelle, Berufe auf dem Konto und eine Suche über alle Taschen und Banken.
- **Deine Reihenfolge:** Karten mit der Maus ziehen oder nach Stufe, Gold, Spielzeit und mehr sortieren. Ein Rechtsklick blendet einen Charakter aus.

<img src="docs/screenshots/overview.png" alt="Übersicht über alle Charaktere mit Tipps und Vergleich" width="760">

<img src="docs/screenshots/inventory.png" alt="Inventar mit Tooltip" width="760">

## Begleit-Addon

Ein kleines Addon, das der Manager auf Wunsch einrichtet, aktuell hält und wieder entfernt. WoW schreibt seine Daten erst, wenn du dich **abmeldest** oder `/reload` eingibst; danach zeigt der Manager sie an.

| Was es erfasst | Wo du es siehst |
| --- | --- |
| Ausrüstung, Berufe, Taschen, Bank, Kontobank, Gold | Ansicht **Charaktere** |
| Spielzeit, Sitzungen, Quests, Beute | Charaktere → **Statistik** |
| Lua-Fehler, CPU und Speicher je Addon, FPS | **☰ → Spiel & Leistung …** |

Im Spiel öffnet `/wfa` die Einstellungen, `/wfa bild` macht ein Heldenbild.

## Weitere Addons (Beta)

Beide sind bisher nur außerhalb des Spiels getestet. Die ZIP-Dateien liegen bei jedem [Release](https://github.com/m3rtl/wow-forever-addon-manager-linux/releases/latest) und laufen ohne den Manager.

- **Forever Peril** schätzt vor dem Kampf, wie gefährlich ein Gegner für deinen Charakter ist. Einrichten und Gefahrenliste unter **☰ → Werkzeuge → Todesgefahr**. Die Todeszahlen stammen aus Classic Hardcore. Lizenz: GPL-3.0.
- **Culprit** nennt bei Fehlern und Rucklern das wahrscheinlich verantwortliche Addon und schaltet es auf Wunsch ab.

## Vor dem Spielstart aktualisieren

Unter **☰ → Einstellungen → Hintergrund → „Updates vor dem Spielstart …“** steht der fertige Befehl zum Kopieren.

- **Steam:** Rechtsklick auf das Spiel → Eigenschaften → **Startoptionen** → den Befehl einfügen.
- **Lutris / Heroic:** Im selben Dialog „Startskript speichern …“ und das Skript als Vorstart-Skript eintragen.
- **Steam Deck:** Den Manager einmal im **Desktop-Modus** einrichten und den Steam-Befehl beim Battle.net- bzw. WoW-Eintrag einfügen. Danach werden die Addons auch im Gaming-Modus bei jedem Start aktualisiert, ohne dass ein Fenster aufgeht.

Läuft WoW schon, fehlt das Internet oder klappt ein Update nicht, startet das Spiel ganz normal.

## Häufige Fragen

**Mein WoW liegt woanders und wird nicht gefunden.**<br>
Unter **☰ → Einstellungen → Installationen → Hinzufügen … → Anderen Ordner wählen …** den Ordner „World of Warcraft“ auswählen.

**Mein Charakter hat kein Bild.**<br>
Das Online-Arsenal zeigt Charaktere erst ab Stufe 10 und braucht nach dem Abmelden manchmal etwas Zeit. Prüfe außerdem unter **Bild und Symbole** (unten in der Charakteransicht), ob das Arsenal-Bild eingeschaltet ist.

**Taschen oder Bank sind leer.**<br>
Dafür braucht es das Begleit-Addon ab Version 1.3.0, das der Manager selbst aktualisiert. Spiele danach einmal mit dem Charakter, öffne für den Bankinhalt die Bank und melde dich ab.

**Das dunkle Theme gefällt mir nicht.**<br>
Unter **☰ → Einstellungen** lässt es sich abschalten; dann gelten die Farben deines Systems.

**Unter GNOME sehe ich kein Tray-Symbol.**<br>
Installiere die GNOME-Erweiterung „AppIndicator and KStatusNotifierItem Support“.

## Datenschutz

Keine Telemetrie, kein Konto. Was das Begleit-Addon erfasst, bleibt in den Spieldateien auf deinem Rechner. Das Programm spricht nur mit diesen Diensten:

| Dienst | Wofür | Was gesendet wird |
| --- | --- | --- |
| CurseForge, GitHub, WoWInterface | Addons suchen und laden, Patch-Vorhersage (GitHub) | Addon-Kennungen, dein CurseForge-Key an CurseForge |
| wago.io | WeakAuras-Updates | Kennungen deiner Auras |
| Blizzard (Online-Arsenal und Bilderserver) | Charakterbild, Symbole im Inventar | Region und Charaktername, Bildnummern |
| Wowhead | Symbole und Tooltips, **erst nach deiner Zustimmung** | Nummern von Gegenstand, Verzauberung und Bonus |
| Links deiner Abos | Addon-Pakete | nur der Abruf selbst |

Arsenal-Bild und Wowhead schaltest du in der Charakteransicht unter **Bild und Symbole** ein und aus. Die Symbole im Inventar hängen am selben Schalter wie Wowhead.

## Kommandozeile und Quellcode

Nützlich für Skripte: `--update`, `--update --launch` (aktualisieren und danach WoW starten), `--status --json`, `--chars`, `--gear`, `--peril`, `--patchday`, `--patchcheck`, `--packs`, `--starter` und `--companion`. Alles Weitere zeigt `--help`.

Im Ordner [`decky`](decky/README.md) liegt der Quellcode eines Plugins für das Schnellmenü des Steam Decks. Es ist noch nicht auf einem echten Gerät erprobt.

Aus dem Quellcode: Python 3.10+ sowie `python3-gi`, `python3-gi-cairo` und `gir1.2-gtk-3.0` installieren, den Quellcode laden und `./start.sh` ausführen.

## Hinweis

Inoffizielles Community-Projekt, nicht verbunden mit Blizzard Entertainment, CurseForge/Overwolf, WoWInterface/MMOUI, Wowhead oder wago.io. Alle Marken und Spielbilder gehören ihren Inhabern. Titelschrift: [Cinzel](https://github.com/NDISCOVER/Cinzel) (SIL OFL 1.1).

Lizenz: [MIT](LICENSE), © 2026 m3rtl
