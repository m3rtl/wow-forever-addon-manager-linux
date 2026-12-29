# Culprit veroeffentlichen

## Listing texts (English, for CurseForge, Wago and WoWInterface)

**Name:** Culprit

**Summary:** Errors or stutter? Culprit names the addon behind it and lets you switch it off.

**Description:**

Your game suddenly throws Lua errors or stutters, and you have no idea which of your addons it is. Culprit tells you in plain words, for example "Since the update yesterday, Some Addon has caused 40 errors.", and offers a button to switch that addon off.

- Reads the whole call stack: shared libraries are skipped and the addon that called them is named.
- Notices new addon versions between two logins by itself.
- Records blocked and tainted actions that the game attributes to an addon.
- Spots addons that freeze frames for more than 50 ms with the game's own profiler, without doing any work each frame.
- Disable and re-enable with one click, never during combat.
- States how sure it is: certain, likely or unclear.
- Works next to BugSack/BugGrabber and Blizzard's error window.
- English, German, French, Spanish, Portuguese (Brazil), Russian, Italian, Korean, Chinese (simplified and traditional). Translations are not yet reviewed by native speakers.
- Everything stays on your computer.

Type `/culprit` to open the window. `/culprit help` lists the commands.

It can be wrong: an error may be caused by an addon that leaves no trace in the call stack.

Made by the author of the WoW: Forever Addon Manager for Linux: https://github.com/m3rtl/wow-forever-addon-manager-linux

**Category:** Development Tools / Bug Fixes. **Licence:** MIT. **Game version:** WoW: Forever (16001).

## Schritt fuer Schritt

1. ZIP bauen: `python3 tools/release_addons.py` erzeugt `dist/Culprit-<Version>.zip`.
2. Vorher im Spiel testen: ZIP nach `Interface/AddOns` entpacken, anmelden, `/culprit` oeffnen; mit `/run error("test")` einen Fehler ausloesen; ein Addon ueber den Knopf abschalten, neu laden, wieder einschalten.
3. Zwei Screenshots machen (Fenster mit einem Eintrag, Fenster "alles ruhig"). Ohne Bilder laden deutlich weniger Leute herunter. Ein Logo (400x400) wird auf allen drei Seiten verlangt oder empfohlen.
4. CurseForge: Konto unter https://www.curseforge.com anlegen, "Start a project" -> World of Warcraft -> Addons, Texte von oben einfuegen, Lizenz MIT, ZIP unter "Files" hochladen, Spielversion Forever waehlen, Release-Typ Beta.
5. Wago: Konto unter https://addons.wago.io, Developer-Bereich, neues Projekt, gleiche Texte, ZIP hochladen.
6. WoWInterface: Konto unter https://www.wowinterface.com, "Upload new addon", Beschreibung einfuegen, ZIP hochladen. Die Freischaltung geschieht von Hand und kann dauern.
7. Verguetungsprogramm (optional): im CurseForge-Autorenbereich aktivieren.
8. Webseite: in den GitHub-Einstellungen unter "Pages" den Ordner `docs/` des Hauptzweigs veroeffentlichen; die Seite liegt dann unter `/culprit/`.
9. Erst hochladen, wenn du Ja sagst. Den Namen vorher auf allen drei Seiten suchen (bisher nur per Websuche geprueft).
