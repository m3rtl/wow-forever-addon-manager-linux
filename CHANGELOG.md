# Changelog

Alle nennenswerten Änderungen am WoW: Forever Addon-Manager. Die Abschnitte dienen zugleich als Text der GitHub-Releases.

## 1.1.2 – 2026-12-29

### Behoben

- **Zertifikatsfehler** (`CERTIFICATE_VERIFY_FAILED`): Auf Systemen ohne `/usr/lib/ssl` kam die Release-Datei nicht ins Netz. Sie benutzt jetzt die Zertifikate des Systems, `SSL_CERT_DIR` muss nicht mehr gesetzt werden (#2).
- **Links öffnen**: Auf manchen Distributionen passierte nichts, im Terminal stand `/bin/sh: symbol lookup error`. Browser und andere Programme starten jetzt mit den Bibliotheken des Systems (#3).
- **Schon heruntergeladene Zip-Dateien** werden beim Browser-Download erkannt: Liegt die angebotene Version bereits im Download-Ordner, nimmt der Manager sie, statt auf einen neuen Download zu warten (#4).

Danke an [ckorn](https://github.com/ckorn) für die drei Fehlerberichte, jetzt auch unter ☰ → Über genannt.

## 1.1.1 – 2026-12-29

### Behoben

- **Ruckler alle 15 Minuten**: Das Begleit-Addon hielt das Spiel beim Messen des Addon-Speichers kurz an, je nach Addons bis zu einer halben Sekunde. Es misst jetzt erst beim Abmelden oder Neuladen (Begleit-Addon 1.4.1, aktualisiert sich von selbst).
- **Beste Ausrüstung**: Teile von deinen anderen Charakteren und aus der Kontobank wurden nie vorgeschlagen, weil der Manager einen Realm-Namen erwartete. In Forever gibt es keinen.
- Talente wurden nicht erkannt, wenn in einem Talentbaum noch kein Punkt steckt.

## 1.1.0 – 2026-12-29

### Neu

- **Ohne CurseForge-Schlüssel loslegen**: Beim ersten Start wählst du ein Starterpaket, der Schlüssel ist jetzt freiwillig. 36 der 52 Starter-Addons kommen direkt von ihren Autoren. Bei den übrigen bietet der Manager den Download im Browser oder, wo es einen gibt, einen Ersatz an. Auch „Neues Addon …“ zeigt ohne Schlüssel eine Auswahl.
- **Beste Ausrüstung**: In der Charakteransicht siehst du, welche Teile aus Taschen, Bank, Kontobank oder von deinen anderen Charakteren besser sind, wer sie verschicken kann und was dabei verloren geht. Die Punkte sind Richtwerte und auf Stufe 60 ausgelegt; darunter empfiehlt der Manager nur klare Verbesserungen. Auch als `--gear NAME`.
- **Todesgefahr (Beta)**: ☰ → Werkzeuge → Todesgefahr zeigt je Charakter gefährliche Gegner, Gebiete und Quests und richtet auf Wunsch das Addon „Forever Peril“ ein. Es schätzt im Spiel vor dem Kampf, wie gefährlich ein Gegner ist. Die Todeszahlen stammen aus Classic Hardcore, nicht aus Forever. Verlass dich nicht allein darauf. Auch als `--peril`.
- **Patch-Vorhersage (Beta)**: ☰ → Werkzeuge → Patch-Vorhersage prüft vor einem Spiel-Patch, ob deine Addons Funktionen nutzen, die wegfallen, mit Datei und Zeile. Das ist eine Vorwarnung, keine Garantie: Viele Brüche lassen sich vorab nicht erkennen. In wenigen eindeutigen Fällen kann der Manager die Stelle absichern, mit Vorschau, Sicherung und Zurücknehmen. Auch als `--patchcheck`.
- **Culprit (Beta)**: Ein eigenständiges Addon für Windows, Mac und Linux. Es nennt bei Fehlern und Rucklern das wahrscheinlich verantwortliche Addon und schaltet es auf Wunsch ab. Es liegt als ZIP bei diesem Release und ist wie Forever Peril bisher nur außerhalb des Spiels getestet.

### Geändert

- Der Tipp „Bessere Ausrüstung liegt schon bereit“ nennt jetzt das Teil und den Grund.
- Das Begleit-Addon 1.4.0 merkt sich zusätzlich Bindung, Charakterwerte, Talente und Rezepte. Es aktualisiert sich von selbst. Melde dich danach mit jedem Charakter einmal an und öffne Bank und Berufefenster.
- Vor dem Installieren aus zweiten Quellen prüft der Manager, ob wirklich das erwartete Addon im Download steckt.

### Behoben

- Addons mit der Forever-Dateiendung „Camelot“ werden erkannt.
- Forever wird auch ab Spielversion 1.70 erkannt.
- Ein ausgelassenes Update blieb nach einem Wechsel der Quelle dauerhaft verborgen.

## 1.0.6 – 2026-12-24

### Neu

- **Charaktere sortieren**: Die Karten links lassen sich mit der Maus ziehen, mit Alt+↑ und Alt+↓ verschieben oder nach letztem Spielen, Stufe, Name, Klasse, Gegenstandsstufe, Gold oder Spielzeit ordnen. Per Rechtsklick kannst du einen Charakter ausblenden oder seinen Steckbrief kopieren.
- **Tipps**: Ein neuer Reiter zeigt, was sich bei einem Charakter lohnt, zum Beispiel stärkere Teile in den Taschen, leere Plätze, fehlende Verzauberungen, ausgereizte Berufe, volle Taschen oder Material, das ein anderer Charakter brauchen kann. Jeder Tipp lässt sich ausblenden. Eigene Aufgaben kannst du dort ebenfalls notieren.
- **Alle Gegenstände**: Unter „Alle Charaktere“ durchsuchst du Ausrüstung, Taschen und Banken aller Charaktere auf einmal.
- **Übersicht über alle Charaktere**: Anstehendes, eine sortierbare Vergleichstabelle, die Berufe auf dem Konto und die Spielzeit der letzten 7 Tage.
- **Statistik**: Tempo je Stufe, Quests und Gold je Stunde sowie eine Schätzung bis zur nächsten runden Stufe. Frühere Sitzungen lassen sich aufklappen.

### Geändert

- Die Charakteransicht ist aufgeräumt: „Berufe“ und „Addons“ sind ein Reiter, Kacheln ohne Aussage und doppelte Angaben sind weg, und die Fußleiste erscheint nur noch, wo sie gebraucht wird.
- `--chars NAME` nennt zusätzlich die Tipps.

### Behoben

- Im Sitzungsverlauf fehlten manche Stufenaufstiege, obwohl sie in der Summe mitgezählt waren. Das Begleit-Addon 1.3.1 hält sie jetzt fest, für ältere Sitzungen ergänzt sie der Manager. Das Begleit-Addon aktualisiert sich von selbst.
- Nach einem Stufenaufstieg zeigte der Manager bis zum nächsten Einloggen noch die alte Stufe.

## 1.0.5 – 2026-12-23

### Geändert

- **„Neues Addon …“ ist hervorgehoben** und trägt ein Plus-Symbol. Einen zweiten Plus-Knopf gibt es oben in der Leiste; er ist auch in der Ansicht „Charaktere“ erreichbar.
- „Im Browser laden …“ steht jetzt rechts, direkt neben „Neues Addon …“.
- In der oberen Leiste steht der Knopf zum Aktualisieren der Liste jetzt links vom Logo.

### Behoben

- Knöpfe unter der Addon-Liste sind nur noch anklickbar, wenn sie etwas bewirken: „Alle Updates markieren“ nur bei noch nicht markierten Updates, „Deinstallieren …“ nur mit mindestens einem Häkchen und „Im Browser laden …“ nur mit einer gewählten Zeile. Sonst nennt der Tooltip den Grund.

## 1.0.4 – 2026-12-22

### Neu

- **Neues Aussehen**: Das ganze Programm hat ein neues Theme in den Farben von WoW: Forever (dunkle Lagune, Sand und Bronze). Banner, Ornamente und Goldrahmen sind weg, dafür ist mehr Platz für den Inhalt. Wer lieber die Farben des Systems möchte, schaltet das Theme in den Einstellungen ab.
- **Charakterbild aus dem Arsenal**: Die Charakterseite zeigt deinen Charakter mit seiner echten Ausrüstung vor der Landschaft seines Volkes, so wie in Blizzards Online-Arsenal. Das geht ohne Anmeldung und ab Stufe 10; nach einer Spielsitzung holt der Manager das Bild neu. Gesendet werden nur Region und Charaktername. Abschalten lässt es sich unter „Bild und Symbole“. Ein eigenes Bild hat weiter Vorrang.
- **Tooltips wie im Spiel**: Beim Überfahren der Ausrüstung erscheinen alle Werte, Verzauberung, Zufallswerte („des Tigers“), Setteile mit Setboni und der Verkaufspreis. Die Angaben kommen von Wowhead, das jetzt auch die Gegenstände aus WoW: Forever kennt. Auch deren Symbole erscheinen damit endlich.
- **Inventar**: Neuer Reiter mit Taschen, Bank und Kontobank, mit Anzahl, Tooltip und Suche. Den Inhalt sammelt das Begleit-Addon 1.3.0, das der Manager automatisch aktualisiert. Die Bank erscheint, sobald du sie im Spiel einmal geöffnet hast; danach bleibt der letzte Stand sichtbar.
- **Gold**: Der Goldstand steht groß im Kopf der Charakterseite. „Alle Charaktere“ zeigt das gesamte Gold samt Kontobank und die Verteilung je Charakter.

### Geändert

- Der Hinweisbalken „Spiel-Daten: letzte Sitzung …“ nach jedem Spielen ist weg. Die Angaben stehen weiter unter ☰ → „Spiel & Leistung“. Balken erscheinen nur noch, wenn es etwas zu tun gibt.
- `--chars NAME` nennt zusätzlich den Füllstand von Taschen und Bank.
- README neu gegliedert.

### Behoben

- `--chars`, `--status`, `--json`, `--patchday`, `--packs`, `--starter`, `--companion` und `--no-wait` öffneten auf dem Desktop das Programmfenster, statt ihr Ergebnis im Terminal auszugeben.

## 1.0.3 – 2026-12-20

### Neu

- **Charakterauswahl wie beim Spielstart**: Links stehen jetzt Karten in Klassenfarbe mit Wappen (oder Heldenbild), Name, Stufe, Volk, Klasse und Ort; die gewählte Karte leuchtet golden. Ganz oben die Karte **„Alle Charaktere“** mit Gesamtspielzeit, Spielzeit je Charakter und je Tag der letzten zwei Wochen.
- **Statistik und Highlights**: Neuer Reiter „Statistik“ mit Spielzeit, Sitzungen, Stufenaufstiegen, Quests, Toden, Erfolgen, verdientem Gold, epischer Beute und bester Gegenstandsstufe, dazu die letzte Sitzung mit ihren Highlights (z. B. „Stufe 33 → 34“, neuer Erfolg, epische Beute), der Sitzungsverlauf und ein Diagramm der Spielzeit je Tag. Gesammelt wird ab dem Begleit-Addon 1.2.0, das der Manager automatisch aktualisiert.
- **Heldenbild**: Im Spiel `/wfa bild` eingeben (oder der Knopf auf der Einstellungsseite des Begleit-Addons): Die Oberfläche verschwindet kurz, WoW macht einen Screenshot, und der Manager zeigt ihn als Hintergrund hinter deinem Helden. Alternativ ein eigenes Bild wählen. Auf Wunsch macht das Addon bei jedem Stufenaufstieg ein Bild (Einstellung, standardmäßig aus).
- Gesamtspielzeit: Das Begleit-Addon merkt sich die Antwort, wenn du `/played` eingibst; auf Wunsch fragt es sie beim Anmelden selbst ab (Einstellung, standardmäßig aus, weil WoW dabei zwei Zeilen in den Chat schreibt).

### Geändert

- Charaktere-Seite im klassischen Theme aufgeräumt: kein schwarzer Kasten mehr um den Umschalter „Addons | Charaktere“, kein dicker Trennbalken, Knöpfe im Stil der restlichen App, Listen ragen nicht mehr über abgerundete Ecken. Reiter jetzt: Charakter, Statistik, Berufe, Addons.

## 1.0.2 – 2026-12-20

### Behoben

- **Charakterfenster im fertigen Programm leer**: Ausrüstungsplätze, Klassenwappen und Berufssymbole wurden in der heruntergeladenen Programmdatei nicht gezeichnet (nur Namen und Werte waren zu sehen). Die nötige Zeichenbibliothek ist jetzt im Programm enthalten; fehlt sie trotzdem einmal, erscheinen einfache Rahmen mit Anfangsbuchstaben statt leerer Flächen. Ein neuer Selbsttest beim Bauen verhindert, dass das wieder unbemerkt passiert.
- Meldet das Spiel als Spezialisierung nur den Klassennamen, steht dort nicht mehr doppelt „Priester – Priester“, sondern nur die Rolle.
- Das Klassenwappen bleibt gezeichnet in Klassenfarbe; das Bild von Wowhead passte nicht zur Klasse.
- Hinweis: Gegenstände, die es nur in WoW: Forever gibt, kennt Wowhead nicht; sie zeigen weiter den Anfangsbuchstaben im Qualitätsrahmen.

## 1.0.1 – 2026-12-20

### Geändert

- **Charaktere als zweite Hauptansicht**: Oben im Fenster gibt es jetzt den Umschalter **Addons | Charaktere** (Strg+1 und Strg+2). Die Charaktere erscheinen direkt im Hauptfenster statt in einem Extra-Dialog; ☰ → „Charaktere“ und „Im Arsenal ansehen …“ schalten dorthin um. Der Manager startet immer bei den Addons, merkt sich aber den zuletzt gewählten Charakter. Neue Spieldaten werden automatisch gelesen, sobald du die Ansicht zeigst oder zum Fenster zurückkehrst.
- Ohne Begleit-Addon erklärt die Charakteransicht jetzt freundlich, was fehlt, und bietet das Einrichten gleich an.

## 1.0.0 – 2026-12-20

### Neu

- **Fehlerwächter**: Wirft ein Addon kurz nach seinem Update auffallend viele neue Fehler, zeigt der Manager einen Hinweis unter der Addon-Liste (und auf Wunsch im Tray). In der Fehleranalyse gibt es dazu „Zurücksetzen und diese Version auslassen“: Das Addon geht auf die vorherige Version zurück, und genau die fehlerhafte Version wird nicht wieder angeboten. Als Fehlerquelle dient !BugGrabber oder das neue Begleit-Addon.
- **Wartezeit für neue Versionen**: Unter ☰ → Einstellungen lässt sich einstellen, dass automatische Updates (`--update`, vor dem Spielstart, im Hintergrund) eine neue Version erst nach 0 bis 168 Stunden installieren. Wartende Updates stehen mit Zeitpunkt in der Liste; „Aktualisieren“ von Hand wirkt sofort.
- **Patch-Übersicht**: ☰ → „Patch-Übersicht …“ zeigt nach einem Spiel-Update, welche Addons zur neuen Version passen, welche ein Update haben und welche veraltet sind. Veraltete lassen sich vorläufig abschalten (nur dort, wo sie an waren; mit Sicherung, nie bei laufendem WoW) und gehen automatisch wieder an, sobald sie passen. Dazu ein Schalter „Veraltete Addons trotzdem laden“ (wirkt beim nächsten Spielstart).
- **Addon-Pakete**: ☰ → „Addon-Pakete …“. Acht Starterpakete (Einsteiger, Gruppe und Raid, Heiler, Tank, Schaden, Berufe und Handel, Quests und Karte, Oberfläche) und Abos: Eine Liste von Addons und WeakAuras, die jemand (z. B. deine Gilde) unter einem Link bereitstellt. Der Manager zeigt, was fehlt, und installiert es auf Klick. Automatisch geschieht das nur für Einträge, die du vorher bestätigt hast; Neues und alles von GitHub fragt immer erst nach. WeakAuras aus Paketen werden wie die WeakAuras-Updates fürs Spiel bereitgestellt.
- **Begleit-Addon „WFACompanion“** (freiwillig, ☰ → „Spiel & Leistung …“): Ein kleines Addon, das der Manager auf Wunsch einrichtet und wieder entfernt. Es zeichnet Lua-Fehler, den CPU- und Speicherverbrauch je Addon, FPS je Sitzung und deine Charaktere auf. Der Manager zeigt daraus, welche Addons bremsen oder seit einem Update langsamer wurden und welche lange nicht geladen waren. Umgekehrt zeigt das Addon beim Anmelden, welche Updates bereitliegen, und kann Wünsche (z. B. „Alle Updates installieren“) an den Manager weitergeben, die dieser prüft und erst dann ausführt. Alles bleibt lokal auf deinem Rechner, nichts wird gesendet.
- **Charaktere (Arsenal)**: ☰ → „Charaktere (Arsenal) …“ zeigt deine Charaktere wie das Charakterfenster im Spiel: Ausrüstungsplätze mit Rahmen in Qualitätsfarbe rund um Name, Klasse, Spezialisierung und Gegenstandsstufe, dazu Gold, Gilde und Erfolgspunkte; die Reiter „Berufe“ und „Addons“ zeigen Berufe mit Fortschritt und passende Addons. Symbole für Gegenstände, Berufe und Klassen lädt der Manager auf Wunsch von Wowhead (er fragt vorher; ohne Zustimmung erscheinen gezeichnete Platzhalter). Zu jedem Charakter nennt der Manager passende Addons und sagt, welche davon noch fehlen; sie lassen sich auf Klick installieren. Die Daten kommen vom Begleit-Addon (sie erscheinen nach dem ersten Spielen und Abmelden). Im Dialog „Spiel & Leistung“ öffnet „Im Arsenal ansehen …“ den gewählten Charakter direkt.
- **Neue Kommandozeilen-Optionen**:
  - `--no-wait` (mit `--update`): Wartezeit übergehen.
  - `--patchday [--apply]`: Patch-Übersicht als Tabelle, mit `--apply` die veralteten Addons abschalten.
  - `--packs [status|apply]`: Stand der Abos zeigen bzw. fehlende, bereits bestätigte Pflicht-Addons installieren.
  - `--starter [NAME] [--yes]`: Starterpakete auflisten, Inhalt zeigen, mit `--yes` installieren.
  - `--companion status|install|remove|perf`: Begleit-Addon verwalten und die Leistungsübersicht ausgeben.
  - `--chars [NAME]`: Charaktere mit Berufen auflisten; mit NAME Details und noch fehlende Empfehlungen.
  - `--status --json`: Gesamtstand (Updates, Verdachtsfälle, Patch-Stand, Pakete, Begleit-Addon) maschinenlesbar, z. B. für ein Steam-Deck-Plugin. Der Stand wird dafür frisch online geprüft; ohne Netz stehen die betroffenen Addons ohne Update da.

### Geändert

- `--errors` liest jetzt auch die Aufzeichnungen des Begleit-Addons und meldet „Keine Fehlerquelle installiert“ nur, wenn weder !BugGrabber noch das Begleit-Addon da ist.
- `--apply` gilt jetzt auch für `--patchday`, `--yes` auch für `--starter NAME` (erlaubt bleiben die bisherigen Paare).
- Der Ordner des Begleit-Addons (WFACompanion) gilt im Manager nirgends mehr als gewöhnliches Addon (nicht in Listen, Zuordnung oder Aufräumen).
- Neue Module im Programm: Fehlerwächter, Patch-Übersicht, Addon-Pakete, Begleit-Addon und Charaktere (Arsenal) (nur für Paketierer wichtig).

## 0.9.1 – 2026-12-13

### Geändert

- **Übersichtlicheres ☰-Menü**: Statt einer langen Liste gibt es jetzt neun Einträge in klaren Gruppen:
  - oben die häufigen Aufgaben: „Neues Addon …“, „WeakAuras-Updates …“, „Abgleich zwischen Rechnern …“ und „Addon-Liste“ (Exportieren/Importieren),
  - „Sichern & Wiederherstellen“ mit Backups, Gesamtständen und Verlauf,
  - „Werkzeuge“ mit Addons je Charakter und Sets, Aufräumen, Fehleranalyse und Protokoll,
  - „Einstellungen …“, „Hilfe“ (Neuigkeiten, Programm-Updates, Startmenü-Eintrag, Über) und „Beenden“.
- **Werkzeuge immer sichtbar**: Addons je Charakter und Sets, Aufräumen und Fehleranalyse waren bisher hinter der Einstellung „Erweiterte Funktionen anzeigen“ versteckt. Die Einstellung entfällt, die Werkzeuge stehen für alle im Menü.
- **Tastenkürzel**: Strg+N (Neues Addon), Strg+, (Einstellungen) und Strg+Q (Beenden); sie stehen auch im Menü.

## 0.9.0 – 2026-12-13

### Neu

- **WoWInterface als dritte Quelle**: Neben CurseForge und GitHub lassen sich Addons von WoWInterface zuordnen, prüfen, installieren und aktualisieren. Addons, die ihre WoWInterface-Nummer im TOC tragen, werden automatisch erkannt; sonst per Rechtsklick → „Zuordnen …“ (Vorschläge nach Ordnernamen, `wi:Nummer` oder WoWInterface-Adresse). Direkt-Eingabe im Dialog „Neues Addon“ und Addon-Listen verstehen `wi:Nummer`. Jede WoWInterface-Datei wird vor dem Installieren geprüft: Ist sie nicht für WoW: Forever gedacht oder würde sie Ordner eines anderen Addons überschreiben, wird nichts installiert.
- **WeakAuras-Updates von wago.io**: ☰ → „WeakAuras-Updates …“ liest deine WeakAuras, prüft sie auf wago.io und legt neue Versionen so bereit wie der offizielle WeakAuras Companion; im Spiel erscheinen sie nach `/reload` oder beim nächsten Anmelden als Update. Auf Wunsch geschieht das automatisch nach jedem Addon-Update. Unterstützt werden WeakAuras-Versionen für Forever mit Companion-Unterstützung (z. B. Musca Auras). Kommandozeile: `--weakauras [--apply]`.
- **Abgleich zwischen Rechnern**: ☰ → „Abgleich zwischen Rechnern …“ legt Addon-Liste und Addon-Einstellungen (SavedVariables) in einem Ordner ab, den ein Sync-Programm (Syncthing, Nextcloud, Dropbox …) abgleicht. Auf dem anderen Rechner zeigt der Manager einen neueren Stand an und übernimmt ihn auf Wunsch: fehlende Addons werden installiert, Einstellungen zurückgespielt, vorher wird gesichert, nie bei laufendem WoW. Tastenbelegungen, Makros und Spieleinstellungen bleiben unberührt (die gleicht Blizzard selbst ab). Optional automatisch nach Updates und beim Beenden. Kommandozeile: `--sync status|export|import [--yes]`.

### Geändert

- `--apply` gilt jetzt für `--cleanup` und `--weakauras`.
- Die Kommandozeile lehnt mehrere Aktionen in einem Aufruf ab, statt still nur eine auszuführen (erlaubt bleiben `--update --run`, `--update --launch`, `--cleanup --apply`, `--weakauras --apply`, `--sync import --yes`).
- Vor dem Spielstart (`--update --run` bzw. `--update --launch`) laufen die WeakAuras-Prüfung höchstens wenige Sekunden und kein Abgleich; der Spielstart wird nie aufgehalten.

## 0.8.2 – 2026-12-13

### Neu

- **Schnellfilter**: Über der Addon-Liste filtert ein Suchfeld nach Name oder Ordner (Strg+F springt hinein, Esc leert es). Daneben schränkt eine Auswahl die Liste ein: Updates, festgehaltene/ausgelassene, deaktivierte Addons, Addons mit Problemen (fehlende Abhängigkeit, verwaist, Konflikt) oder ohne Quelle. Haken in ausgeblendeten Zeilen bleiben erhalten; der Knopf „Aktualisieren“ nennt dann, wie viele davon ausgeblendet sind. Einfaches Lostippen in der Liste springt nicht mehr zu einem Addon; dafür ist jetzt das Suchfeld da.
- **Neuerungen der Updates**: Rechtsklick → „Neuerungen der Updates …“ oder der Knopf „Was ist neu?“ zeigt die Changelogs aller anstehenden Updates untereinander in einem Fenster (bei angehakten Addons nur deren). Fehlende Changelogs werden im Hintergrund nachgeladen.
- **Steam Deck**: Die README beschreibt, wie die Addons im Gaming-Modus vor jedem Spielstart aktualisiert werden (über die Startoptionen, ohne Fenster).

### Behoben

- **Updates vor dem Spielstart mit Proton**: `--update --run %command%` brach ab, wenn Steam den Spielbefehl über die Steam Linux Runtime startet (der Befehl enthält dann eigene Optionen und `--`). Der Befehl wird jetzt unverändert weitergereicht.

### Entfernt

- **WoW ohne Battle.net starten (experimentell)** aus 0.8.1: Battle.net wird für die Anmeldung gebraucht. Eine gespeicherte Einstellung fällt auf „WoW direkt starten“ zurück; `--launch game` gibt es nicht mehr.

## 0.8.1 – 2026-12-12

### Neu

- **WoW ohne Battle.net starten (experimentell)**: Neue Startart im Pfeil-Menü des Start-Knopfs (und `--launch game`). Sie startet `_forever_/Wow.exe` direkt im selben Prefix, ohne Battle.net. Ob der Client ohne Battle.net-Anmeldung bis zur Charakterauswahl kommt, entscheidet Blizzard; klappt es nicht, zurück auf „WoW direkt starten“ stellen. Tipp für den normalen Weg: In Battle.net unter Einstellungen → „Beim Spielstart“ die Option zum vollständigen Beenden wählen, dann schließt sich der Launcher, sobald WoW läuft.

### Geändert

- **Schnellerer Start**: Die Addon-Liste erscheint direkt nach dem Einlesen des AddOns-Ordners; die Spalten „Verfügbar“ und „Status“ füllt die Online-Prüfung danach („Prüfe …“).
- **Start-Knopf**: „WoW starten“ und der Pfeil daneben sehen in beiden Themes wie ein zusammengehöriger Knopf aus (dezente Trennlinie statt Lücke bzw. dunkler Kante).

## 0.8.0 – 2026-12-12

### Geändert

- **Schnellere Update-Prüfung**: Anfragen an CurseForge und GitHub nutzen offene Verbindungen weiter, statt für jede Anfrage eine neue verschlüsselte Verbindung aufzubauen, und die Antworten kommen komprimiert (rund 85 % weniger Daten). Die Prüfung ist dadurch etwa zwei- bis viermal so schnell. Mit eingestelltem Proxy bleibt alles beim bisherigen Weg.
- **Mehrere Downloads gleichzeitig**: „Alle aktualisieren“, Mehrfachinstallation und Addon-Listen laden bis zu drei Pakete parallel (auch `--update` und `--import` auf der Kommandozeile). Die Fortschrittsleiste zeigt den Gesamtfortschritt und wie viele Downloads gerade gleichzeitig laufen; „Abbrechen“ stoppt alle.
- **Schnellere Schnappschüsse**: Gesamtstände werden mit schnellerer Kompression gepackt, etwa viermal so schnell bei rund 5 % größeren Archiven.
- **Cache wird aufgeräumt**: Übrig gebliebene Entpack-Ordner abgebrochener Downloads (älter als ein Tag) werden beim Start entfernt, ebenso Vorschaubilder des Addon-Browsers, die 90 Tage nicht gebraucht wurden; der Bild-Cache bleibt unter 100 MB.

## 0.7.0 – 2026-12-07

### Neu

- **WoW starten**: Oben rechts startet der Knopf **▶ WoW starten** das Spiel direkt über Battle.net (`--exec="launch WoWF"`). Der Umweg über Steam → Battle.net-Launcher → „Spielen“ entfällt; läuft Battle.net schon, startet WoW darüber.
  - Über den Pfeil daneben: „WoW direkt starten“ oder „Battle.net-Launcher starten“ (öffnet nur den Launcher, bei Steam über den Steam-Eintrag). Die gewählte Startart merkt sich der Knopf.
  - Der Startweg wird aus dem Ordner der Installation erkannt: Steam (Nicht-Steam-Spiel mit Proton, samt Steam Linux Runtime; Steam muss dafür nicht laufen), Lutris, Bottles, umu/Heroic und Wine.
  - „Startbefehl anpassen …“ zeigt den erkannten Befehl und nimmt je Installation einen eigenen an.
  - Bricht der Start ab, zeigt der Manager die letzten Ausgaben; das vollständige Protokoll liegt in `launch.log` im Cache-Ordner.
  - Auch im Tray-Menü und auf der Kommandozeile: `--launch` (bzw. `--launch launcher`), mit `--update --launch` erst nach dem Update.

## 0.6.0 – 2026-12-05

### Neu

- **Addon-Browser** (☰ → „Neues Addon …“, Tab „Addons“) stark erweitert:
  - **Rechtsklick-Menü pro Eintrag** (auch Menütaste bzw. Umschalt+F10): „Installieren“ (bei installierten Addons „Aktualisieren“ oder „Erneut installieren“), „Installieren als“ Release/Beta/Alpha, „Version wählen …“ (auch für noch nicht installierte Addons, mit Festhalten/Auslassen), „Im Browser herunterladen …“, „In der Hauptliste zeigen“, „Projektseite öffnen“, „Screenshots“, „Weitere Addons von …“, „Kategorie zeigen“, „Ähnliche suchen“ und „Kopieren“ (Link, Projekt-ID, Kurzangabe `cf:ID`, Name).
  - **Mehrfachauswahl** mit Strg- oder Umschalt-Klick: „N installieren“ spielt alle gewählten Addons in einem Durchgang ein. Im Rechtsklick-Menü lassen sie sich auch als Links oder als Addon-Liste (`WFA1 cf:… cf:…`) kopieren, die „Addon-Liste importieren“ versteht.
  - **Kategorien**: Auswahlfeld neben der Suche (CurseForge-Kategorien, Unterkategorien als „Eltern › Kind“).
  - **Autor-Filter**: „Weitere Addons von …“ zeigt nur Addons dieses Autors; der Filter steht als Chip über der Liste und lässt sich mit ✕ aufheben.
  - **Sortierrichtung** umschaltbar (Knopf neben der Sortierung).
  - **Filter und Ansicht** (⋮-Knopf): „Installierte ausblenden“, „Addons ohne Forever-Datei ausblenden“ (gelten für die angezeigte Seite, die Statuszeile nennt die Zahl der ausgeblendeten) und „Details anzeigen“.
  - **Detailbereich** unter der Liste mit großem Logo, Beschreibung, Kategorien, anklickbaren Screenshots sowie „Version wählen …“ und „Projektseite“. Ohne Detailbereich bleibt der bisherige Tooltip.
  - Die Statusspalte unterscheidet „✓ installiert“ und „↑ Update verfügbar“; Addons ohne Forever-Datei sind abgeblendet.
  - Sortierung, Richtung, Filter, Detailbereich und dessen Höhe werden gemerkt.
  - Tastatur: <kbd>Strg</kbd>+<kbd>F</kbd> springt in die Suche, <kbd>Alt</kbd>+<kbd>←</kbd>/<kbd>→</kbd> blättert.

### Behoben

- Die Meldung bei mehrdeutiger Direkt-Eingabe verwies auf einen Tab „Suchen“, den es nicht gibt; jetzt „Addons“.

## 0.5.4 – 2026-11-29

### Behoben

- ☰ → „Neuigkeiten …“ zeigte in der Release-Datei nur „Der Changelog liegt dieser Installation nicht bei.“ Der Changelog ist jetzt in der Datei enthalten.

## 0.5.3 – 2026-11-28

### Behoben

- Installieren und Aktualisieren schlug seit 0.5.0 mit „Unerwarteter Fehler: App.apply_plans() missing 2 required positional arguments“ ab. Betroffen waren Updates und Neuinstallationen aus dem Programmfenster sowie die automatischen Updates im Hintergrund. Die Updates vor dem Spielstart über die Kommandozeile (`--update`) liefen weiter.

## 0.5.2 – 2026-11-27

### Neu

- **Addons vorübergehend deaktivieren**: Rechtsklick auf ein Addon → „Deaktivieren (alle Charaktere)“, zurück mit „Wieder aktivieren“. Das Addon wird in der AddOns.txt aller vorhandenen Charaktere ausgeschaltet; die bisherigen Dateien werden vorher gesichert. Die Liste zeigt „⏸ deaktiviert“, die Summenzeile zählt mit. Bei laufendem WoW wird nichts geschrieben, weil WoW die Änderung beim Beenden überschreiben würde.
- **Neuigkeiten**: ☰ → „Neuigkeiten …“ zeigt den Changelog des Managers.

### Behoben

- Nach dem Einschalten von „Erweiterte Funktionen anzeigen“ klappte ☰ → „Erweitert“ ein leeres Untermenü aus.

## 0.5.1 – 2026-11-27

### Geändert

- **Einstellungen in Kategorien**: Der Dialog hat links eine Seitenleiste mit den Reitern „Allgemein“ (Sprache, Darstellung, Erweiterte Funktionen, Programm-Updates), „Installationen“ (WoW-Installationen, Download-Ordner), „Addons“ (CurseForge-API-Key, Downloads, Hinweise), „Sicherungen“ (SavedVariables, automatische Gesamtstände) und „Hintergrund“ (Tray, Update-Prüfung, Updates vor dem Spielstart). Kurze Erklärungen stehen direkt unter den Optionen.
- Der CurseForge-Key lässt sich über das Augen-Symbol im Feld sichtbar machen; „Gespeicherten Key löschen“ sperrt das Eingabefeld.
- „Programm-Updates automatisch installieren“ ist nur wählbar, wenn die Suche nach Programm-Updates eingeschaltet ist.
- Die Kopfzeile zeigt keinen Programmtitel und keinen Pfad mehr. Der Pfad der aktiven Installation steht im Tooltip des Installations-Umschalters.

## 0.5.0 – 2026-11-27

### Neu

- **Updates vor dem Spielstart**: `--update` aktualisiert veraltete Addons ohne Rückfragen (nicht bei laufendem WoW; Exit-Code 0 ok, 1 Fehler, 2 übersprungen), `--quiet` zeigt nur Zusammenfassung und Fehler, `--run CMD` startet danach das Spiel und impliziert `--update`. Der Lauf ist zeitlich begrenzt, damit er den Spielstart nicht aufhält. Der Dialog unter ☰ → Einstellungen → „Hintergrund“ → „Updates vor dem Spielstart …“ zeigt fertige Zeilen zum Kopieren und speichert ein Startskript („Startskript speichern …“):
  - **Steam**, Startoptionen: `<Programm> --update --quiet --run %command%`
  - **Lutris**: „Pre-launch script“ auf das Startskript setzen und „Wait for pre-launch script completion“ einschalten. **Heroic**: Skript vor dem Start im Reiter Erweitert.
  - **Flatpak**: `flatpak run io.github.m3rtl.WowForeverAddonManager --update --quiet ; %command%`, ohne `--run`.
- **Automatische Gesamtstände**: vor einem Update ab 5 Addons und bei neuer WoW-Version (☰ → Einstellungen → „Automatische Gesamtstände“, Standard an). Es bleiben die letzten 2 automatischen Stände, eigene werden nie verdrängt. Nach einem Client-Update weist ein Hinweis darauf hin.
- **Fehleranalyse** (☰ → Erweitert → „Fehleranalyse …“, `--errors [ADDON]`): wertet !BugGrabber aus, gruppiert nach Addon und zeigt Fehler seit dem letzten Update. „Zurücksetzen …“ stellt das Backup des Updates her.
- **Addon-Sets** (Dialog „Addons je Charakter und Sets …“, `--sets`, `--set NAME`, `--char NAME-REALM`): Zusammenstellungen speichern und auf einen oder alle Charaktere anwenden; Abhängigkeiten werden mit eingeschaltet.
- **Hinweise**: „⚠ verwaist“ (CurseForge-Projekt inaktiv, aufgegeben oder gelöscht, GitHub-Repo archiviert), „◷ lange kein Update“ (seit 180 Tagen keine neue Forever-Datei und TOC älter als der Client; Einstellung „Hinweis „lange kein Update“ nach“, 0 = aus) und Konflikte (geteilte oder doppelte Ordner, „⚠“ am Namen) mit Tooltip und Zählung in der Summenzeile. Doppelte Ordner lassen sich unter „Aufräumen …“ entfernen.
- **Mehrere Installationen**: Umschalter in der Kopfzeile (ab zwei Installationen), Verwaltung unter ☰ → Einstellungen → „Installationen“ („Hinzufügen …“, „Umbenennen …“, „Entfernen“, „Aktivieren“). Kommandozeile: `--installations`, `--use NAME|PFAD`, Taste `i` im Menü.

### Geändert

- „Gesamtstände …“ steht jetzt im ☰-Hauptmenü statt unter „Erweitert“, weil automatische Stände für alle entstehen. Der Dialog hat die Spalte „Art“ (manuell/automatisch).
- Der Menüeintrag „Addons je Charakter“ heißt jetzt „Addons je Charakter und Sets …“.
- „AddOns-Ordner“ in den Einstellungen ist jetzt der Abschnitt „Installationen“ (statt „Ändern …“ jetzt „Hinzufügen …“).
- Backups, SavedVariables-Sätze, Gesamtstände und Papierkorb merken sich die Installation; alte Sätze gehören zur bisherigen Installation. Die Listen zeigen nur Sätze der aktiven Installation.
- CurseForge-Projektstatus und GitHub-Archivstatus werden höchstens einmal am Tag abgefragt.

### Behoben

- Die Erkennung „WoW läuft“ schließt jetzt den eigenen Prozess und dessen Eltern aus. Bei Startoptionen, deren Kommandozeile `Wow.exe` enthält (`--update --run …/Wow.exe`), galt WoW sonst fälschlich als gestartet.

## 0.4.0 – 2026-11-27

### Neu

- **Englische Oberfläche**: Die Sprache richtet sich nach der Systemsprache (Deutsch bei deutscher Locale, sonst Englisch). Unter ☰ → Einstellungen → „Sprache“ lässt sie sich fest einstellen; das wirkt nach einem Neustart. `WFA_LANG=de|en` überschreibt beides.
- **Erweiterte Funktionen** (☰ → Einstellungen → „Erweiterte Funktionen anzeigen“, Standard aus). Danach gibt es unter ☰ das Untermenü „Erweitert“:
  - **Addons je Charakter**: Addons pro Charakter oder für alle Charaktere an- und ausschalten, ohne sie zu deinstallieren (`AddOns.txt` in `WTF`). Vor dem Schreiben wird die alte Datei gesichert.
  - **Aufräumen**: zeigt die Speicherbelegung und findet Einstellungen deinstallierter Addons, verschachtelte Ordner (`AddOns/Foo/Foo/`) und Ordner ohne TOC. Aufgeräumtes landet im Papierkorb (letzte 5 Sätze) und lässt sich zurücklegen.
  - **Gesamtstände**: sichert alle Addons samt `WTF/Account` als einen Satz (letzte 3) und stellt ihn mit einem Klick wieder her, z. B. vor einem großen Client-Patch. Vor dem Wiederherstellen wird der aktuelle Stand automatisch gesichert.
  - Alles, was in `AddOns` oder `WTF` schreibt, geht nur bei beendetem WoW.
- Kommandozeile: `--snapshot [BEZEICHNUNG]`, `--snapshots`, `--restore-snapshot ID`, `--cleanup` (nur auflisten) und `--cleanup --apply`.
- **AUR-Paket** `wow-forever-addon-manager`: nutzt Python und GTK des Systems, damit entfällt die glibc-2.35-Vorgabe der Release-Datei. Startmenü-Eintrag und Icon bringt das Paket mit; Programm-Updates kommen über die Paketverwaltung.
- **Flatpak** (`io.github.m3rtl.WowForeverAddonManager`, GNOME-Runtime 51), als Bundle am Release. Zugriff nur auf die üblichen Wine/Proton-Orte (Steam, Lutris, Bottles, Heroic, Wine, umu, Faugus, `~/Games`); andere Orte über das Datei-Portal (Ordner „World of Warcraft“ wählen) oder `flatpak override`. Nicht freigegebene Steam-Bibliotheken nennt der Auswahldialog samt Befehl.
- Release-Datei, AUR-Paket und Flatpak nutzen dieselben Einstellungen, Backups und denselben Verlauf; ein Wechsel übernimmt alles.
- Als Ordner lässt sich jetzt auch „World of Warcraft“ wählen; der Manager nimmt dann `_forever_/Interface/AddOns`.

### Geändert

- Unter der Haube: `wfa_core.py` ist in thematische Module aufgeteilt (`wfa_base`, `wfa_paths`, `wfa_http`, `wfa_toc`, `wfa_sources`, `wfa_files`, `wfa_manager` und weitere); `wfa_core` bleibt als Sammelmodul erhalten. Neu sind eine Testsuite (`python3 -m unittest discover -s tests`) und ein CI-Workflow, der sie bei jedem Push ausführt.
- Datei- und Ordnerwahl laufen über `Gtk.FileChooserNative` (im Flatpak das Datei-Portal).
- Flatpak: Autostart über das Hintergrund-Portal; Tray meldet sich mit dem eindeutigen D-Bus-Namen an. Ist nicht erkennbar, ob WoW läuft, meldet der Tray Updates nur, statt sie still zu installieren, und vor dem Wiederherstellen von SavedVariables kommt eine Rückfrage.

### Behoben

- `--export` und `--import` starteten bei vorhandenem Display die GUI statt der Kommandozeile.

## 0.3.0 – 2026-11-26

### Neu

- **Andere Version installieren**: Rechtsklick → „Andere Version …“ lädt die verfügbaren Versionen zur Auswahl. Danach lässt sich die Version festhalten, bis du es aufhebst, oder es werden nur die jetzt neueren Versionen ausgelassen. „Festhalten aufheben“ bzw. „Auslassen aufheben“ macht beides rückgängig.
- **Kanal pro Addon**: Rechtsklick → „Kanal“ (Standard, Nur Release, Beta, Alpha). Beta- und Alpha-Versionen sind in der Liste mit β bzw. α gekennzeichnet.
- **Fehlende Pflicht-Abhängigkeiten**: CurseForge-Relationen „erforderlich“ und TOC-Dependencies werden im Bestätigungsdialog angezeigt und auf Wunsch mitinstalliert (abwählbar). Das Auto-Update installiert nur CurseForge-Abhängigkeiten mit; der Tooltip nennt fehlende Addons („Fehlt: …“).
- **Nicht erkannte Ordner zuordnen**: Rechtsklick → „Zuordnen …“ schlägt Treffer aus der TOC (Projekt-ID, CurseForge- oder GitHub-Adresse) und der CurseForge-Suche vor. Eindeutige Fälle werden automatisch zugeordnet.
- **Addon-Liste exportieren und importieren** (☰-Menü): als JSON-Datei oder Kurztext wie `WFA1 cf:18808 cf:4646@beta gh:owner/repo`, z. B. für Discord. In der Kommandozeile mit `--export PFAD|-` und `--import PFAD|TEXT`.
- **SavedVariables-Schnappschuss vor jedem Update**: Gesichert werden `WTF/Account/*/SavedVariables` und die Charakterebene, die letzten 5 Sätze bleiben. Wiederherstellen unter ☰ → Backups, ganz oder je Addon, nur wenn WoW nicht läuft.
- **Update-Verlauf**: ☰ → „Verlauf …“ (auch per Rechtsklick, dann vorgefiltert). „Zurücksetzen“ stellt die Ordner eines Addons aus dem Backup-Satz her, „Einstellungen zurücksetzen“ die SavedVariables.
- **Kommandozeile**: neue Menütasten `v` (Version/Kanal) und `h` (Verlauf); `w` zeigt auch SavedVariables-Sätze.

### Geändert

- Der Kanal gilt jetzt je Addon; „Standard“ folgt der Einstellung „Beta-Versionen anzeigen“.
- Neuer Schalter unter ☰ → Einstellungen: „Vor Updates die Addon-Einstellungen (SavedVariables) sichern“ (Standard: an).
- Beim Ersetzen von Addon-Ordnern bleibt `WTF` weiterhin unverändert; geschrieben wird dort nur beim ausdrücklichen Wiederherstellen.

## 0.2.2 – 2026-11-26

### Behoben

- **Spalte „Forever“ zeigte fast überall „veraltet“**: Die Client-Version wurde bisher aus den Addons geschätzt, und zwar als höchste Interface-Nummer, die irgendein Addon angibt. Nannte ein einzelnes Addon schon eine künftige Nummer (z. B. ForeverThreat mit 16002), galten alle anderen als veraltet. Jetzt wird die tatsächliche Spielversion aus `.build.info` der WoW-Installation gelesen (z. B. 1.60.1 → Interface 16001), bei jeder Prüfung neu, sodass Client-Patches automatisch erkannt werden. Fehlt die Datei, zählt die Nummer, die die meisten Addons angeben.
- Die Infozeile zeigt jetzt die erkannte Client-Version, z. B. „Client 1.60.1 (Interface 16001)“, bzw. den Hinweis „aus den Addons geschätzt“.

## 0.2.1 – 2026-11-26

### Neu

- **Fortschrittsbalken im Hauptfenster**: Während Downloads zeigt eine Leiste unten im Fenster Addon, Position in der Warteschlange (z. B. 2/3), Download-Weg, geladene Menge, Gesamtgröße und Geschwindigkeit. Kommen mehrere Sekunden keine Daten an, steht dort „keine Daten seit N s“. Mit **Abbrechen** lassen sich laufende Downloads stoppen.
- **Automatische Wiederholung**: Vorübergehende Fehler (Netzwerk, hängende Verbindung, HTTP 5xx/429, beschädigte Zip-Datei) werden je Download-Weg bis zu dreimal mit kurzer Pause wiederholt.
- **Automatischer Wegwechsel**: Scheitert ein Weg endgültig (z. B. HTTP 403/404, Antwort ist keine Zip-Datei), geht es sofort mit dem nächsten weiter (CurseForge-API → CurseForge-Website → CDNs). Klappt keiner, nennt die Meldung für jeden Weg den Grund und bietet wie bisher den Browser-Download an.
- **Klare Abschlussmeldung**: Nach jeder Installation stehen Ergebnis und Fehler im Protokoll und in der Statuszeile, z. B. „Fertig: 2 Addons aktualisiert (…)“.
- Das Programm-Update zeigt den Download-Fortschritt jetzt tatsächlich an.

### Behoben

- Hängende oder abgebrochene Verbindungen während eines Downloads führten zu einem „Unerwarteten Fehler“, und die übrigen Download-Wege wurden nicht mehr versucht. Hängende Verbindungen werden jetzt nach 30 s ohne Daten erkannt.
- Unvollständige Downloads (weniger Daten als angekündigt) und Zip-Dateien mit Prüfsummenfehlern werden erkannt und neu geladen.
- Nach einem Hintergrund-Update blieb „Lade … .zip …“ in der Statuszeile stehen, obwohl die Installation längst erfolgreich war.

## 0.2.0 – 2026-11-25

### Neu

- **Direkt-Download ohne Browser**: Addons, die nicht über die CurseForge-API freigegeben sind (z. B. DBM, Auctionator), werden automatisch über den Download-Link der CurseForge-Website bzw. das CDN geladen. Der Browser mit Ordner-Überwachung ist nur noch der letzte Ausweg. Abschaltbar unter ☰ → Einstellungen.
- **Tray und Autostart**: Optional mit dem System starten und minimiert in der Menüleiste laufen. Prüft beim Start und stündlich (einstellbar), meldet sich nur bei neuen Updates.
- **Auto-Update (optional)**: Der Tray installiert Updates selbst, aber nur, solange WoW nicht läuft.
- **Selbst-Update**: Neue Versionen des Managers werden gemeldet und auf Wunsch installiert, geprüft per SHA256 gegen `SHA256SUMS`.
- **Überarbeitete Oberfläche**: Refresh-Symbol in der Titelleiste (F5), veraltete Addons sind nach jeder Prüfung angehakt, Statusanzeige mit Symbolen, Protokoll im ☰-Menü.
- **Rechtsklick-Menü**: Aktualisieren, Changelog, Updates ignorieren, Seite oder Ordner öffnen, im Browser laden, deinstallieren.
- **Changelog** der neuen Version als Tooltip und als Dialog.
- **Neues Addon**: Liste aller Forever-Addons mit Seiten, Sortierung und Tooltips mit Logo, Beschreibung und Screenshots.

### Behoben

- „Alle Updates markieren“ hakte alle Addons an statt nur die mit Update.

## 0.1.0 – 2026-11-23

Erste Version: GTK-3-Oberfläche und Kommandozeile zum Prüfen, Aktualisieren und Installieren von WoW: Forever-Addons. Erkennung installierter Addons über CurseForge-Fingerprints, GitHub-Releases und Browser-Download als Ausweichwege, Forever-Kompatibilitätsprüfung, Backups mit Wiederherstellung, Deinstallieren, klassisches Nachtblau/Gold-Theme und Erkennung der Installation beim ersten Start.
