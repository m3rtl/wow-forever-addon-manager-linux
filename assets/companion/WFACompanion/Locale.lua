-- WFACompanion: Texte. Schluessel ist der englische Text; fehlt eine Uebersetzung, gilt er selbst.
local ADDON, ns = ...

local de = {
    ["Addon manager:"] = "Addon-Manager:",
    ["Click: open settings"] = "Klick: Einstellungen öffnen",
    ["Conspicuous after update: %d"] = "Auffällig nach Update: %d",
    ["Could not note the request."] = "Der Wunsch konnte nicht notiert werden.",
    ["CPU avg (ms)"] = "CPU Schnitt (ms)",
    ["CPU now (ms)"] = "CPU aktuell (ms)",
    ["CPU values are not available in this game version."] = "CPU-Werte gibt es in dieser Spielversion nicht.",
    ["%d updates available (%s). Install them in the manager after playing. /wfa"] = "%d Updates verfügbar (%s). Nach dem Spielen im Manager installieren. /wfa",
    ["Addon"] = "Addon",
    ["Errors"] = "Fehler",
    ["Errors this session: %d"] = "Fehler in dieser Sitzung: %d",
    ["Everything stays on this computer. The manager reads it after you play."] = "Alles bleibt auf diesem Computer. Der Manager liest es nach dem Spielen.",
    ["Forever addon manager - companion"] = "Forever Addon-Manager - Begleiter",
    ["Held back: %d"] = "Festgehalten: %d",
    ["Load outdated addons (after /reload)"] = "Veraltete Addons laden (nach /reload)",
    ["Load times are an estimate."] = "Ladezeiten sind nur eine Schätzung.",
    ["Measure memory"] = "Speicher messen",
    ["Measure memory: every %d min"] = "Speicher messen: alle %d Min.",
    ["Measure memory: only on button press"] = "Speicher messen: nur auf Knopfdruck",
    ["Memory cannot be measured here."] = "Der Speicher lässt sich hier nicht messen.",
    ["Memory (MB)"] = "Speicher (MB)",
    ["Most memory (MB):"] = "Am meisten Speicher (MB):",
    ["No data from the manager yet."] = "Noch keine Daten vom Manager.",
    ["Not available during combat."] = "Im Kampf nicht möglich.",
    ["Noted: the manager rolls it back after you play."] = "Notiert: Der Manager setzt es nach dem Spielen zurück.",
    ["Noted: the manager updates everything after you play."] = "Notiert: Der Manager aktualisiert nach dem Spielen alles.",
    ["Performance"] = "Leistung",
    ["Problems since an update: %s. Details under /wfa."] = "Probleme seit einem Update: %s. Genaueres unter /wfa.",
    ["Record errors"] = "Fehler aufzeichnen",
    ["Record performance"] = "Leistung aufzeichnen",
    ["Roll back after playing"] = "Nach dem Spielen zurücksetzen",
    ["Settings"] = "Einstellungen",
    ["Show a hint at login"] = "Hinweis beim Anmelden zeigen",
    ["Slowest addons (ms per frame, on average):"] = "Langsamste Addons (ms pro Bild im Schnitt):",
    ["%s: %s errors since update"] = "%s: %s Fehler seit dem Update",
    ["Status from the manager"] = "Stand vom Manager",
    ["The data from the manager is old. Open the addon manager to refresh it."] = "Die Daten vom Manager sind alt. Öffne den Addon-Manager, um sie zu erneuern.",
    ["This request is already noted."] = "Dieser Wunsch ist schon notiert.",
    ["Update everything after playing"] = "Nach dem Spielen alles aktualisieren",
    ["Updates available: %d"] = "Updates verfügbar: %d",
    ["/wfa portrait - take a hero picture for the manager"] = "/wfa bild - Heldenbild für den Manager aufnehmen",
    ["Hero picture taken. The manager picks it up after you play."] = "Heldenbild gemacht. Der Manager übernimmt es nach dem Spielen.",
    ["The hero picture could not be taken."] = "Das Heldenbild konnte nicht aufgenommen werden.",
    ["The interface returns after combat (or press Alt+Z)."] = "Die Oberfläche kommt nach dem Kampf wieder (oder Alt+Z).",
    ["A picture is already being taken."] = "Aufnahme läuft schon.",
    ["Take hero picture now"] = "Heldenbild jetzt aufnehmen",
    ["Hero picture on every level-up"] = "Heldenbild bei jedem Stufenaufstieg",
    ["Ask for play time at login (adds two chat lines)"] = "Spielzeit beim Anmelden abfragen (zwei Chatzeilen)",
    ["/wfa mem - measure memory"] = "/wfa mem - Speicher messen",
    ["/wfa - open settings"] = "/wfa - Einstellungen öffnen",
    ["/wfa perf - slowest addons (CPU)"] = "/wfa perf - langsamste Addons (CPU)",
    ["/wfa update - update everything after playing"] = "/wfa update - nach dem Spielen alles aktualisieren",
}

local locale = "enUS"
if GetLocale then
    local ok, v = pcall(GetLocale)
    if ok and type(v) == "string" then locale = v end
end

local L = setmetatable({}, { __index = function(_, k) return k end })
if locale == "deDE" then
    for k, v in pairs(de) do L[k] = v end
end
ns.L = L
