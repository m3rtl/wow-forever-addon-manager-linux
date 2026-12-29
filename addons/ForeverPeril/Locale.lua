-- ForeverPeril: Texte deutsch und englisch.
local _, ns = ...

local en = {
    title = "Forever Peril", estimate = "estimate", fullshort = "full health", ingroup = "in your group",
    level1 = "low", level2 = "medium", level3 = "high", level4 = "deadly",
    danger = "Danger: %s", two = "With a second one like this: %s",
    unknown = "Unknown enemy (new in Forever?): no estimate",
    skull = "Skull level: deadly", secret = "This enemy cannot be identified here",
    player = "Enemy player: no estimate", nostats = "Your values are not readable yet, using class averages",
    cached = "Values from your last time out of combat",
    r_many = "%d enemies at once", r_elite = "Elite enemy", r_higher = "%d levels above you",
    r_deadly = "About %d recorded deaths (Classic Hardcore records, Deathlog)",
    r_unknownskills = "Abilities unknown", r_burst = "Single hits up to %d",
    r_stun = "Can stun you", r_fear = "Can fear you", r_sleep = "Can put you out of action",
    r_summon = "Calls reinforcements", r_flee = "Runs for help", r_heal = "Heals itself",
    r_enrage = "Gets enraged", r_caster = "Casts damage spells", r_nopotion = "You carry no healing potion",
    r_group = "Counted for a group of %d",
    full = "Assumes full health",
    quests = "Quests in your log:", noquests = "No quest with known enemies in your log.",
    safefrom = "%s: %s now, safe from level %d", safenow = "%s: %s", never = "%s: %s now",
    help = "/peril  show or hide - /peril quests - /peril lock - /peril reset",
    shown = "Display on.", hidden = "Display off.", locked = "Window locked.", unlocked = "Drag the window with the mouse.",
    reset = "Window position reset.",
}
local de = {
    title = "Forever Peril", estimate = "Schätzung", fullshort = "volles Leben", ingroup = "in der Gruppe",
    level1 = "gering", level2 = "mittel", level3 = "hoch", level4 = "tödlich",
    danger = "Gefahr: %s", two = "Mit einem zweiten davon: %s",
    unknown = "Unbekannter Gegner (neu in Forever?): keine Schätzung",
    skull = "Totenkopf-Stufe: tödlich", secret = "Dieser Gegner ist hier nicht erkennbar",
    player = "Gegnerischer Spieler: keine Schätzung",
    nostats = "Deine Werte sind noch nicht lesbar, gerechnet wird mit Durchschnittswerten",
    cached = "Werte vom letzten Mal außerhalb des Kampfs",
    r_many = "%d Gegner gleichzeitig", r_elite = "Elite-Gegner", r_higher = "%d Stufen über dir",
    r_deadly = "Rund %d aufgezeichnete Tode (Classic-Hardcore-Aufzeichnungen, Deathlog)",
    r_unknownskills = "Fähigkeiten unbekannt", r_burst = "Einzelne Treffer bis %d",
    r_stun = "Kann dich betäuben", r_fear = "Kann dich in die Flucht schlagen",
    r_sleep = "Kann dich außer Gefecht setzen", r_summon = "Ruft Verstärkung", r_flee = "Holt im Weglaufen Hilfe",
    r_heal = "Heilt sich", r_enrage = "Gerät in Wut", r_caster = "Wirkt Schadenszauber",
    r_nopotion = "Du hast keinen Heiltrank dabei", r_group = "Gerechnet für eine Gruppe mit %d Spielern",
    full = "Gilt bei vollem Leben",
    quests = "Quests in deinem Logbuch:", noquests = "Keine Quest mit bekannten Gegnern im Logbuch.",
    safefrom = "%s: jetzt %s, sicher ab Stufe %d", safenow = "%s: %s", never = "%s: jetzt %s",
    help = "/peril  ein- oder ausblenden - /peril quests - /peril lock - /peril reset",
    shown = "Anzeige an.", hidden = "Anzeige aus.", locked = "Fenster fest.",
    unlocked = "Zieh das Fenster mit der Maus.", reset = "Fensterposition zurückgesetzt.",
}

local t = (GetLocale and GetLocale() == "deDE") and de or en
ns.L = setmetatable({}, { __index = function(_, k) return t[k] or en[k] or k end })
ns.LOCALES = { de = de, en = en }
