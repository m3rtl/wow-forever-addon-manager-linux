-- ForeverPeril: Fenster am Ziel, Zeile im Tooltip und der Befehl /peril.
local ADDON, ns = ...
local M, L, C = ns.Model, ns.L, ns.Core
local U = {}
ns.UI = U

local COLORS = { { 0.3, 0.9, 0.3 }, { 1.0, 0.85, 0.1 }, { 1.0, 0.5, 0.1 }, { 1.0, 0.2, 0.2 } }
local HEX = { "|cff4de64d", "|cffffd91a", "|cffff801a", "|cffff3333" }

local function say(text) print("|cffffd100" .. L.title .. "|r: " .. text) end

local function levelWord(level) return HEX[level] .. L["level" .. level] .. "|r" end

local function reasonText(r)
    local f = L["r_" .. r[1]]
    return r[2] and f:format(r[2]) or f
end

-- -> Ueberschrift, Farbe, Zeilen
function U.text(res)
    if not res then return nil end
    if res.kind ~= "mob" then
        local head = L[res.kind]
        return head, res.level and COLORS[res.level] or { 0.75, 0.75, 0.75 }, {}
    end
    local head = L.danger:format(L["level" .. res.level]) .. " (" .. L.estimate .. ")"
    local lines = {}
    for i = 1, math.min(4, #res.reasons) do lines[#lines + 1] = reasonText(res.reasons[i]) end
    if res.two and res.two > res.level then lines[#lines + 1] = L.two:format(levelWord(res.two)) end
    if not res.stats.hp then
        lines[#lines + 1] = L.nostats
    elseif not res.fresh and InCombatLockdown and InCombatLockdown() then
        lines[#lines + 1] = L.cached
    end
    return head, COLORS[res.level], lines
end

local frame, head, body

local function place()
    local pos = C.db().pos
    frame:ClearAllPoints()
    if pos then
        frame:SetPoint(pos[1], UIParent, pos[2], pos[3], pos[4])
    else
        frame:SetPoint("TOP", UIParent, "TOP", 0, -130)
    end
end

local function build()
    frame = CreateFrame("Frame", "ForeverPerilFrame", UIParent)
    frame:SetSize(320, 90)
    frame:SetMovable(true)
    frame:SetClampedToScreen(true)
    frame:RegisterForDrag("LeftButton")
    frame:SetScript("OnDragStart", function(self) self:StartMoving() end)
    frame:SetScript("OnDragStop", function(self)
        self:StopMovingOrSizing()
        local point, _, rel, x, y = self:GetPoint()
        C.db().pos = { point, rel, x, y }
    end)
    head = frame:CreateFontString(nil, "OVERLAY", "GameFontNormalLarge")
    head:SetPoint("TOP", frame, "TOP", 0, 0)
    head:SetWidth(320)
    body = frame:CreateFontString(nil, "OVERLAY", "GameFontHighlightSmall")
    body:SetPoint("TOP", head, "BOTTOM", 0, -3)
    body:SetWidth(320)
    frame:EnableMouse(C.db().unlocked and true or false)
    place()
    frame:Hide()
end

function U.update()
    if not frame then return end
    local title, color, lines = U.text(not C.db().hidden and C.evaluate("target") or nil)
    if not title then
        frame:Hide()
        return
    end
    head:SetText(title)
    head:SetTextColor(color[1], color[2], color[3])
    body:SetText(table.concat(lines, "\n"))
    frame:Show()
end

local function tooltip(tip)
    if tip ~= GameTooltip or C.db().hidden then return end
    local _, unit = tip:GetUnit()
    unit = C.safe(unit)
    if not unit then return end
    local res = C.evaluate(unit)
    local title, color = U.text(res)
    if title then tip:AddLine(L.title .. ": " .. title, color[1], color[2], color[3]) end
end

local function quests()
    local list = C.quests()
    if #list == 0 then return say(L.noquests) end
    say(L.quests)
    for _, q in ipairs(list) do
        if q.level <= 2 then
            say(L.safenow:format(q.title, levelWord(q.level)))
        elseif q.safeFrom then
            say(L.safefrom:format(q.title, levelWord(q.level), q.safeFrom))
        else
            say(L.never:format(q.title, levelWord(q.level)))
        end
    end
    local d = C.db()
    if d.fights then say(L.learned:format(d.fights)) end
end

SLASH_FOREVERPERIL1 = "/peril"
SlashCmdList["FOREVERPERIL"] = function(msg)
    local cmd = (msg or ""):lower():match("^%s*(%S*)")
    local d = C.db()
    if cmd == "" then
        d.hidden = not d.hidden
        say(d.hidden and L.hidden or (L.shown .. " " .. L.full .. "."))
        U.update()
    elseif cmd == "quests" then
        quests()
    elseif cmd == "lock" then
        d.unlocked = not d.unlocked
        if frame then frame:EnableMouse(d.unlocked and true or false) end
        say(d.unlocked and L.unlocked or L.locked)
    elseif cmd == "reset" then
        d.pos, d.factor, d.fights, d.unlocked, d.hidden = nil, nil, nil, nil, nil
        if frame then place(); frame:EnableMouse(false) end
        say(L.reset)
        U.update()
    else
        say(L.help)
    end
end

local ticker
local events = CreateFrame("Frame")
local handlers = {
    ADDON_LOADED = function(name)
        if name ~= ADDON then return end
        build()
        if TooltipDataProcessor and TooltipDataProcessor.AddTooltipPostCall and Enum and Enum.TooltipDataType then
            TooltipDataProcessor.AddTooltipPostCall(Enum.TooltipDataType.Unit, tooltip)
        end
    end,
    PLAYER_LOGIN = function() C.readStats() end,
    PLAYER_ENTERING_WORLD = function() C.readStats(); U.update() end,
    PLAYER_EQUIPMENT_CHANGED = function() C.readStats(); U.update() end,
    PLAYER_LEVEL_UP = function() C_Timer.After(1, function() C.readStats(); U.update() end) end,
    BAG_UPDATE_DELAYED = function() C.readStats() end,
    PLAYER_LOGOUT = function() C.readStats() end,
    PLAYER_TARGET_CHANGED = function() C.targetChanged(); U.update() end,
    PLAYER_REGEN_DISABLED = function()
        C.fightStart()
        U.update()
        if ticker then ticker:Cancel() end
        ticker = C_Timer.NewTicker(0.5, U.update)   -- neue Angreifer erkennen
    end,
    PLAYER_REGEN_ENABLED = function()
        if ticker then ticker:Cancel(); ticker = nil end
        C.fightEnd()
        C.readStats()
        U.update()
    end,
}
for event in pairs(handlers) do events:RegisterEvent(event) end
events:SetScript("OnEvent", function(_, event, ...) handlers[event](...) end)
