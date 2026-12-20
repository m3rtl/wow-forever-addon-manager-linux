<div align="center">

# WoW: Forever Addon-Manager für Linux

**Addons für WoW: Forever mit einem Klick installieren und aktuell halten, unter Linux.**<br>
Funktioniert mit Steam/Proton, Lutris, Heroic, Bottles und Wine.

[![Herunterladen](https://img.shields.io/badge/Herunterladen-Linux%20x86__64-e0b44c?style=for-the-badge&logo=linux&logoColor=black)](https://github.com/m3rtl/wow-forever-addon-manager-linux/releases/latest/download/wow-forever-addon-manager-x86_64-linux)

[Alle Downloads](https://github.com/m3rtl/wow-forever-addon-manager-linux/releases/latest) · [Was ist neu?](CHANGELOG.md)

![Hauptfenster](docs/screenshots/main.png)

</div>

## Installation

1. Oben auf **Herunterladen** klicken.
2. Die Datei ausführbar machen: Rechtsklick → **Eigenschaften** → Haken bei **„Als Programm ausführen“** setzen.<br>
   Oder im Terminal: `chmod +x wow-forever-addon-manager-x86_64-linux`
3. Doppelklick auf die Datei. Fertig.

Das Programm aktualisiert sich danach selbst.

> Startet die Datei nicht? Dann ist dein System etwas älter (vor 2022). Starte das Programm dann [aus dem Quellcode](#aus-dem-quellcode-starten).

## Erster Start

1. **WoW-Ordner:** Der Manager sucht deine WoW: Forever-Installation selbst. Findet er sie nicht, wählst du den Ordner **„World of Warcraft“** einmal von Hand aus.
2. **CurseForge-Key:** Die meisten Addons kommen von CurseForge. Dafür brauchst du einen kostenlosen Schlüssel:
   - Auf [console.curseforge.com](https://console.curseforge.com) anmelden und einen API-Key erzeugen.
   - Im Manager unter **☰ → Einstellungen** einfügen.

Danach siehst du alle deine Addons und welche ein Update brauchen.

## Was kann der Manager?

- **Updates mit einem Klick:** Veraltete Addons sind schon angehakt, ein Klick auf „Aktualisieren“ genügt.
- **Neue Addons finden:** Alle Addons für WoW: Forever durchsuchen, nach Kategorie oder Autor eingrenzen und direkt installieren. Mit Strg-Klick wählst du mehrere auf einmal; ein Rechtsklick auf einen Eintrag bietet u. a. „Version wählen …“, „Installieren als“ Beta/Alpha und „Weitere Addons von …“.

  <img src="docs/screenshots/new-addon.png" alt="Neues Addon installieren" width="560">

- **WoW direkt starten:** Der Knopf **▶ WoW starten** oben rechts startet das Spiel über Battle.net, ohne dass du erst Steam, den Launcher und dann „Spielen“ anklicken musst. Über den kleinen Pfeil daneben öffnest du stattdessen nur den Battle.net-Launcher. Der Startweg (Steam/Proton, Lutris, Bottles, Wine) wird erkannt; klappt das nicht, trägst du unter „Startbefehl anpassen …“ einen eigenen Befehl ein.
- **Automatisch vor dem Spielstart aktualisieren:** Einmal einrichten, danach sind deine Addons bei jedem Start aktuell (siehe unten).
- **Im Hintergrund:** Läuft auf Wunsch im Tray und meldet neue Updates.
- **Nichts geht verloren:** Vor jedem Update wird eine Sicherung angelegt. Unter **☰ → Sichern & Wiederherstellen → Backups** holst du alte Versionen zurück.
- **Addons kurz abschalten:** Rechtsklick → „Deaktivieren“, ohne das Addon zu löschen.
- **Mehrere WoW-Installationen** (z. B. Steam und Lutris) in einem Programm.
- **Drei Quellen:** Addons kommen von CurseForge, GitHub oder WoWInterface. Addons, die ihre WoWInterface-Nummer mitbringen, erkennt der Manager selbst; die übrigen ordnest du per Rechtsklick → „Zuordnen …“ zu (auch mit `wi:Nummer` oder der WoWInterface-Adresse).
- **WeakAuras aktuell halten:** Unter **☰ → WeakAuras-Updates …** prüft der Manager deine Auras auf wago.io und legt neue Versionen bereit; im Spiel erscheinen sie nach `/reload` als Update. Funktioniert mit WeakAuras-Versionen für Forever, die den Companion-Weg unterstützen (z. B. Musca Auras).
- **Zwei Rechner, ein Stand:** Unter **☰ → Abgleich zwischen Rechnern …** legt der Manager Addon-Liste und Addon-Einstellungen in einem Ordner ab, den Syncthing, Nextcloud oder Dropbox abgleicht. Auf dem anderen Rechner übernimmst du den Stand mit einem Klick; fehlende Addons werden installiert, vorher wird gesichert.
- **Fehlerwächter:** Wirft ein Addon nach seinem Update plötzlich viele Fehler, meldet der Manager das und bietet „Zurücksetzen und diese Version auslassen“ in einem Schritt an.
- **Wartezeit für neue Versionen:** Auf Wunsch installieren automatische Updates eine neue Version erst nach einigen Stunden, falls sich schnell ein Fehler zeigt.
- **Patch-Übersicht:** Nach einem Spiel-Update siehst du, welche Addons zur neuen Version passen, welche ein Update haben und welche nicht. Veraltete lassen sich vorläufig abschalten und gehen wieder an, sobald sie passen.
- **Addon-Pakete:** Fertige Starterpakete (z. B. für Einsteiger, Heiler, Tank) und Abos für Listen deiner Gilde. Neue Einträge aus einem Abo installiert der Manager nur, wenn du sie vorher bestätigt hast.
- **Begleit-Addon (freiwillig):** Ein kleines Addon, das im Spiel Fehler sowie CPU- und Speicherverbrauch je Addon aufzeichnet. Der Manager zeigt das unter **☰ → Spiel & Leistung …**, z. B. welches Addon bremst oder seit dem Update langsamer ist.
- **Charaktere (Arsenal):** Oben im Fenster schaltest du von **Addons** auf **Charaktere** um (oder mit Strg+2). Dort siehst du deine Charaktere mit Berufen und Ausrüstung und bekommst je Charakter passende Addons empfohlen. Die Daten liefert das Begleit-Addon.

  <img src="docs/screenshots/characters.png" alt="Charaktere im Hauptfenster" width="560">
- **Für Skripte und Steam Deck:** Die Kommandozeile kennt jetzt u. a. `--patchday`, `--packs`, `--starter`, `--companion`, `--chars` und `--status --json` (siehe `--help`).
- Deutsch und Englisch.

Fast alles erreichst du per **Rechtsklick auf ein Addon** oder über das **☰-Menü** oben rechts.

## Addons automatisch vor dem Spielstart aktualisieren

Im Manager unter **☰ → Einstellungen → Hintergrund → „Updates vor dem Spielstart …“** steht der fertige Befehl zum Kopieren.

- **Steam:** Rechtsklick auf das Spiel → Eigenschaften → **Startoptionen** → den kopierten Befehl einfügen.
- **Lutris / Heroic:** Im selben Dialog „Startskript speichern …“ und das Skript als Vorstart-Skript eintragen.

Läuft WoW schon oder fehlt das Internet, startet das Spiel ganz normal.

Oder andersherum: `wow-forever-addon-manager --update --launch` aktualisiert die Addons und startet danach WoW, z. B. als eigener Startmenü-Eintrag.

## Steam Deck

WoW: Forever läuft auf dem Steam Deck über Battle.net als Nicht-Steam-Spiel mit Proton. Die Addons lassen sich dort vor jedem Spielstart aktualisieren, auch im Gaming-Modus, ohne dass ein Fenster aufgeht:

1. Im **Desktop-Modus** den Manager einmal starten, den WoW-Ordner und den CurseForge-Key einrichten.
2. Unter **☰ → Einstellungen → Hintergrund → „Updates vor dem Spielstart …“** den Befehl für Steam kopieren.
3. In Steam: Rechtsklick auf den Battle.net- bzw. WoW-Eintrag → Eigenschaften → **Startoptionen** → einfügen.

Ab dann aktualisiert jeder Start aus dem Gaming-Modus erst die Addons und startet danach das Spiel. Fehlt das Internet oder klappt ein Update nicht, startet das Spiel trotzdem.

## Häufige Fragen

**Mein WoW liegt woanders und wird nicht gefunden.**<br>
Unter **☰ → Einstellungen → Installationen → Hinzufügen … → Anderen Ordner wählen …** den Ordner „World of Warcraft“ auswählen.

**Unter GNOME sehe ich kein Tray-Symbol.**<br>
Installiere die GNOME-Erweiterung „AppIndicator and KStatusNotifierItem Support“.

**Was passiert mit meinen Daten?**<br>
Alles bleibt auf deinem Rechner. Das Programm spricht nur mit CurseForge, GitHub, WoWInterface, wago.io (nur für WeakAuras-Updates) und den Download-Servern der Addons. Keine Telemetrie.
Das Begleit-Addon speichert seine Messwerte nur in den SavedVariables auf deinem Rechner und sendet nichts. Das gilt auch für Statistik, Sitzungen und Heldenbilder (Screenshots aus deinem WoW-Ordner, Kopie im Cache des Managers). Abos rufen nur die Links ab, die du selbst eingetragen hast. Symbole im Charakterfenster werden nur nach deiner Zustimmung von Wowhead geladen (dabei wird nur die Gegenstandsnummer bzw. der Symbolname übertragen).

## Aus dem Quellcode starten

Python 3.10+ sowie `python3-gi`, `python3-gi-cairo` und `gir1.2-gtk-3.0` installieren, den Quellcode laden und `./start.sh` ausführen. Kommandozeile: `./start.sh --help`.

## Hinweis

Inoffizielles Community-Projekt, nicht verbunden mit Blizzard Entertainment, CurseForge/Overwolf, WoWInterface/MMOUI oder wago.io. Alle Marken gehören ihren Inhabern. Titelschrift: [Cinzel](https://github.com/NDISCOVER/Cinzel) (SIL OFL 1.1).

Lizenz: [MIT](LICENSE), © 2026 m3rtl
