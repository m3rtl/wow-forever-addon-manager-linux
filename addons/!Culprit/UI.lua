-- Fenster: je auffaelligem Addon ein Satz, die Sicherheit und ein Knopf.
local ADDON, ns = ...
local L = ns.L

local UI = {}
ns.UI = UI

local ROWS = 4
local ROW_H = 96
local NOTE_H = 40
local window
local rows = {}
local offset = 0

local function button(parent, width)
    local b = CreateFrame("Button", nil, parent, "UIPanelButtonTemplate")
    b:SetSize(width, 22)
    return b
end

local function text(parent, font, width)
    local t = parent:CreateFontString(nil, "OVERLAY", font)
    t:SetWidth(width)
    t:SetJustifyH("LEFT")
    t:SetWordWrap(true)
    return t
end

local function disabledRows(list)
    local have = {}
    for _, r in ipairs(list) do if r.addon then have[r.addon] = true end end
    -- Abgeschaltete Addons bleiben sichtbar, damit es immer einen Rueckweg gibt.
    for name in pairs(ns.disabled()) do
        if not have[name] then table.insert(list, { addon = name, errors = 0, hitches = 0, off = true }) end
    end
    return list
end

local function onAction(row)
    local r = row.data
    if not (r and r.addon) then return end
    local ok, why = ns.Switch(r.addon, ns.disabled()[r.addon] ~= nil)
    if not ok then ns.say(why == "combat" and L.IN_COMBAT or L.NOT_FOUND) end
    UI.Refresh()
end

local function makeRow(parent, i)
    local row = CreateFrame("Frame", nil, parent)
    row:SetSize(520, ROW_H)
    row:SetPoint("TOPLEFT", parent, "TOPLEFT", 16, -34 - (i - 1) * ROW_H)
    row.head = text(row, "GameFontNormal", 390)
    row.head:SetPoint("TOPLEFT")
    row.why = text(row, "GameFontHighlightSmall", 390)
    row.why:SetPoint("TOPLEFT", row.head, "BOTTOMLEFT", 0, -3)
    row.message = text(row, "GameFontDisableSmall", 510)
    row.message:SetPoint("BOTTOMLEFT", 0, 8)
    row.message:SetHeight(22)
    row.button = button(row, 120)
    row.button:SetPoint("TOPRIGHT")
    row.button:SetScript("OnClick", function() onAction(row) end)
    return row
end

local function show(row, r)
    row.data = r
    local off = r.addon and ns.disabled()[r.addon] ~= nil
    if r.off then
        row.head:SetText(L.DISABLED:format(ns.title(r.addon)))
        row.why:SetText("")
        row.message:SetText("")
    else
        row.head:SetText(ns.Report.Headline(r))
        local why = ns.Report.Details(r)
        if off then
            why = L.OFF_AFTER_RELOAD .. " " .. why
        elseif r.addon then
            local stops = ns.dependentNames(r.addon)
            if stops then why = why .. " " .. L.ALSO_STOPS:format(stops) end
        end
        row.why:SetText(why)
        row.message:SetText(r.sample and ns.plain(r.sample.message) or "")
    end
    if r.addon and ns.canSwitch(r.addon) then
        row.button:SetText(off and L.ENABLE or L.DISABLE)
        row.button:SetEnabled(not ns.inCombat())
        row.button:Show()
    else
        row.button:Hide()
    end
    row:Show()
end

function UI.Refresh()
    if not (window and window:IsShown()) then return end
    local list = disabledRows(ns.Report.Rows())
    if offset >= #list then offset = math.max(0, #list - ROWS) end
    for i = 1, ROWS do
        local r = list[offset + i]
        if r then show(rows[i], r) else rows[i].data = nil; rows[i]:Hide() end
    end
    window.empty:SetText(#list == 0 and L.ALL_QUIET or "")
    local notes = {}
    if ns.inCombat() then notes[#notes + 1] = L.IN_COMBAT end
    if ns.Errors.skipped > 0 then notes[#notes + 1] = L.FLOOD:format(ns.Errors.skipped) end
    if not ns.Stutter.Available() then notes[#notes + 1] = L.NO_PROFILER end
    -- Zuletzt, weil bei Platzmangel das Ende wegfaellt; der Hinweis steht auch nach jedem Abschalten da.
    if #list > 0 then notes[#notes + 1] = L.ONLY_THIS_CHAR end
    window.note:SetText(table.concat(notes, " "))
    window.reload:SetShown(ns.needsReload == true)
    window.reload:SetEnabled(not ns.inCombat())
    window.up:SetShown(offset > 0)
    window.down:SetShown(offset + ROWS < #list)
    UI.count = #list
end

-- Waehrend eines Fehlersturms nur selten neu zeichnen.
local dirty = false
function UI.Dirty()
    if dirty or not (window and window:IsShown() and C_Timer and C_Timer.After) then return end
    dirty = true
    C_Timer.After(1, function() dirty = false; pcall(UI.Refresh) end)
end

local function build()
    local f = CreateFrame("Frame", "CulpritWindow", UIParent, "BasicFrameTemplateWithInset")
    f:SetSize(552, 34 + ROWS * ROW_H + 54)
    f:SetPoint("CENTER")
    f:SetFrameStrata("DIALOG")
    f:SetMovable(true)
    f:EnableMouse(true)
    f:RegisterForDrag("LeftButton")
    f:SetScript("OnDragStart", f.StartMoving)
    f:SetScript("OnDragStop", f.StopMovingOrSizing)
    local title = f:CreateFontString(nil, "OVERLAY", "GameFontHighlight")
    title:SetPoint("TOP", 0, -5)
    title:SetText("Culprit")
    for i = 1, ROWS do rows[i] = makeRow(f, i) end
    f.empty = text(f, "GameFontNormal", 500)
    f.empty:SetPoint("TOPLEFT", 16, -40)
    f.note = text(f, "GameFontDisableSmall", 300)
    f.note:SetPoint("BOTTOMLEFT", 16, 10)
    -- Feste Hoehe unterhalb der letzten Zeile, damit die Saetze nicht hineinwachsen.
    f.note:SetHeight(NOTE_H)
    f.note:SetMaxLines(3)
    f.note:SetJustifyV("BOTTOM")
    f.reload = button(f, 140)
    f.reload:SetPoint("BOTTOMRIGHT", -14, 12)
    f.reload:SetText(L.RELOAD)
    f.reload:SetScript("OnClick", function() ns.Reload() end)
    f.up = button(f, 30)
    f.up:SetPoint("BOTTOMRIGHT", -194, 12)
    f.up:SetText("<")
    f.up:SetScript("OnClick", function() offset = math.max(0, offset - ROWS); UI.Refresh() end)
    f.down = button(f, 30)
    f.down:SetPoint("BOTTOMRIGHT", -160, 12)
    f.down:SetText(">")
    f.down:SetScript("OnClick", function() offset = offset + ROWS; UI.Refresh() end)
    f:Hide()
    if UISpecialFrames then table.insert(UISpecialFrames, "CulpritWindow") end
    UI.window, UI.rows = f, rows
    return f
end

function UI.Toggle()
    if not ns.db then return end
    window = window or build()
    if window:IsShown() then window:Hide(); return end
    offset = 0
    window:Show()
    UI.Refresh()
end
