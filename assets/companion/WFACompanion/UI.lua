-- WFACompanion: Einstellungsseite, Kompartiment-Eintrag.
-- Die Seite wird erst beim ersten Oeffnen und nie im Kampf aufgebaut.
local ADDON, ns = ...
local L = ns.L
local min = math.min

local UI = {}
ns.UI = UI

local panel, category, content
local built = false
local widgets = {}
local MEM_CHOICES = { 0, 15 }   -- aus, beim Abmelden (die Zahl war frueher ein Takt in Minuten)

----------------------------------------------------------------------
-- Bausteine
----------------------------------------------------------------------

local function label(parent, text, x, y, font, width)
    local fs = parent:CreateFontString(nil, "ARTWORK", font or "GameFontHighlight")
    fs:SetPoint("TOPLEFT", parent, "TOPLEFT", x, -y)
    if width then fs:SetWidth(width) end
    fs:SetJustifyH("LEFT")
    fs:SetText(text or "")
    return fs
end

local function button(parent, text, x, y, w, onClick)
    local b = CreateFrame("Button", nil, parent, "UIPanelButtonTemplate")
    b:SetPoint("TOPLEFT", parent, "TOPLEFT", x, -y)
    b:SetSize(w, 24)
    b:SetText(text)
    b:SetScript("OnClick", function(self) pcall(onClick, self) end)
    return b
end

local function check(parent, text, x, y, onClick)
    local c = CreateFrame("CheckButton", nil, parent, "UICheckButtonTemplate")
    c:SetPoint("TOPLEFT", parent, "TOPLEFT", x, -y)
    c:SetSize(26, 26)
    label(parent, text, x + 30, y + 6)
    c:SetScript("OnClick", function(self) pcall(onClick, self, self:GetChecked() and true or false) end)
    return c
end

local function names(list, n)
    local out = {}
    for i = 1, min(#list, n) do out[#out + 1] = tostring(list[i].name or list[i].folder or "?") end
    return table.concat(out, ", ")
end

----------------------------------------------------------------------
-- Inhalt aktualisieren (nur Texte, keine neuen Frames)
----------------------------------------------------------------------

local function memLabel(m)
    if m == 0 then return L["Measure memory: only on button press"] end
    return L["Measure memory: at logout"]
end

function UI.Refresh()
    if not built or not ns.db then return end
    local w, d = widgets, ns.data
    if d then
        local line = string.format(L["Updates available: %d"], #d.updates)
        if #d.updates > 0 then line = line .. " (" .. names(d.updates, 5) .. ")" end
        w.updates:SetText(line)
        w.held:SetText(string.format(L["Held back: %d"], #d.held)
            .. (#d.held > 0 and (" (" .. names(d.held, 5) .. ")") or ""))
        for i = 1, #w.suspects do
            local row, s = w.suspects[i], d.suspects[i]
            if s then
                row.text:SetText(string.format(L["%s: %s errors since update"], tostring(s.name or s.folder or "?"), tostring(s.count or "?")))
                row.text:Show()
                row.button.suspect = s
                row.button:Show()
            else
                row.text:Hide()
                row.button:Hide()
            end
        end
    else
        w.updates:SetText(L["No data from the manager yet."])
        w.held:SetText("")
        for i = 1, #w.suspects do w.suspects[i].text:Hide(); w.suspects[i].button:Hide() end
    end

    local rows = ns.Perf.Top(#w.perf, false)
    if rows then
        for i = 1, #w.perf do
            local r, row = rows[i], w.perf[i]
            if r then
                row.name:SetText(r.title or r.name)
                row.avg:SetText(string.format("%.2f", r.avg or 0))
                row.recent:SetText(string.format("%.2f", r.recent or 0))
                row.mem:SetText(r.mem and r.mem > 0 and string.format("%.1f", r.mem / 1024) or "-")
            else
                row.name:SetText(""); row.avg:SetText(""); row.recent:SetText(""); row.mem:SetText("")
            end
        end
        w.perfNote:SetText(L["Load times are an estimate."])
    else
        for i = 1, #w.perf do
            local row = w.perf[i]
            row.name:SetText(""); row.avg:SetText(""); row.recent:SetText(""); row.mem:SetText("")
        end
        w.perfNote:SetText(L["CPU values are not available in this game version."])
    end

    local list, total = ns.Errors.LastSession(5)
    w.errCount:SetText(string.format(L["Errors this session: %d"], total))
    for i = 1, #w.errLines do
        local e = list[i]
        w.errLines[i]:SetText(e and ("- " .. tostring(e.message):gsub("\n.*", ""):sub(1, 110)) or "")
    end

    local s = ns.db.settings
    w.cHint:SetChecked(s.loginHint)
    w.cErr:SetChecked(s.recordErrors)
    w.cPerf:SetChecked(s.recordPerf)
    w.memBtn:SetText(memLabel(s.memoryMinutes))
    local enabled = true
    if C_AddOns and C_AddOns.IsAddonVersionCheckEnabled then
        local ok, v = pcall(C_AddOns.IsAddonVersionCheckEnabled)
        if ok then enabled = v and true or false end
    end
    w.cOld:SetChecked(not enabled)
    w.cPlayed:SetChecked(s.requestPlayed)
    w.cAuto:SetChecked(s.autoPortrait)
end

----------------------------------------------------------------------
-- Aufbau
----------------------------------------------------------------------

local function build()
    if built or ns.inCombat() then return end
    local scroll = CreateFrame("ScrollFrame", nil, panel, "UIPanelScrollFrameTemplate")
    scroll:SetPoint("TOPLEFT", panel, "TOPLEFT", 0, -4)
    scroll:SetPoint("BOTTOMRIGHT", panel, "BOTTOMRIGHT", -28, 4)
    content = CreateFrame("Frame", nil, scroll)
    content:SetSize(600, 900)
    scroll:SetScrollChild(content)

    local w = widgets
    local y = 8
    label(content, L["Forever addon manager - companion"], 10, y, "GameFontNormalLarge")
    y = y + 30
    label(content, L["Everything stays on this computer. The manager reads it after you play."], 10, y, "GameFontDisableSmall")
    y = y + 28

    label(content, L["Status from the manager"], 10, y, "GameFontNormal")
    y = y + 22
    w.updates = label(content, "", 20, y, nil, 560); y = y + 20
    w.held = label(content, "", 20, y, nil, 560); y = y + 22
    w.suspects = {}
    for i = 1, 5 do
        local row = {}
        row.text = label(content, "", 20, y + 4, nil, 340)
        row.button = button(content, L["Roll back after playing"], 380, y, 200, function(self)
            local s = self.suspect
            if not s then return end
            local r, isNew = ns.AddRequest("rollback", { key = s.key, folder = s.folder, name = s.name })
            ns.say(r and (isNew and L["Noted: the manager rolls it back after you play."] or L["This request is already noted."])
                or L["Could not note the request."])
        end)
        w.suspects[i] = row
        y = y + 28
    end
    button(content, L["Update everything after playing"], 20, y, 260, function()
        local r, isNew = ns.AddRequest("update_all", {})
        ns.say(r and (isNew and L["Noted: the manager updates everything after you play."] or L["This request is already noted."])
            or L["Could not note the request."])
    end)
    y = y + 40

    label(content, L["Performance"], 10, y, "GameFontNormal"); y = y + 22
    label(content, L["Addon"], 20, y, "GameFontNormalSmall")
    label(content, L["CPU avg (ms)"], 300, y, "GameFontNormalSmall")
    label(content, L["CPU now (ms)"], 400, y, "GameFontNormalSmall")
    label(content, L["Memory (MB)"], 500, y, "GameFontNormalSmall")
    y = y + 18
    w.perf = {}
    for i = 1, 15 do
        w.perf[i] = {
            name = label(content, "", 20, y, "GameFontHighlightSmall", 270),
            avg = label(content, "", 300, y, "GameFontHighlightSmall", 90),
            recent = label(content, "", 400, y, "GameFontHighlightSmall", 90),
            mem = label(content, "", 500, y, "GameFontHighlightSmall", 90),
        }
        y = y + 16
    end
    y = y + 6
    w.perfNote = label(content, "", 20, y, "GameFontDisableSmall", 380)
    button(content, L["Measure memory"], 410, y - 6, 170, function()
        local ok, why = ns.Perf.MeasureMemory()
        if not ok then ns.say(why == "combat" and L["Not available during combat."] or L["Memory cannot be measured here."]) end
        UI.Refresh()
    end)
    y = y + 34

    label(content, L["Errors"], 10, y, "GameFontNormal"); y = y + 22
    w.errCount = label(content, "", 20, y); y = y + 18
    w.errLines = {}
    for i = 1, 5 do
        w.errLines[i] = label(content, "", 20, y, "GameFontHighlightSmall", 560)
        y = y + 15
    end
    y = y + 14

    label(content, L["Settings"], 10, y, "GameFontNormal"); y = y + 24
    w.cHint = check(content, L["Show a hint at login"], 20, y, function(_, v) ns.db.settings.loginHint = v end); y = y + 28
    w.cErr = check(content, L["Record errors"], 20, y, function(_, v)
        ns.db.settings.recordErrors = v
        if v then ns.Errors.Install() end
    end); y = y + 28
    w.cPerf = check(content, L["Record performance"], 20, y, function(_, v) ns.db.settings.recordPerf = v end); y = y + 28
    w.memBtn = button(content, "", 20, y, 300, function()
        local cur = ns.db.settings.memoryMinutes
        local nextV = MEM_CHOICES[1]
        for i, m in ipairs(MEM_CHOICES) do
            if m == cur then nextV = MEM_CHOICES[i % #MEM_CHOICES + 1]; break end
        end
        ns.db.settings.memoryMinutes = nextV
        UI.Refresh()
    end)
    y = y + 34
    w.cPlayed = check(content, L["Ask for play time at login (adds two chat lines)"], 20, y,
        function(_, v) ns.db.settings.requestPlayed = v end); y = y + 28
    w.cAuto = check(content, L["Hero picture on every level-up"], 20, y,
        function(_, v) ns.db.settings.autoPortrait = v end); y = y + 32
    button(content, L["Take hero picture now"], 20, y, 260, function()
        if ns.Stats then ns.Stats.TakePortrait(false) end
    end)
    y = y + 34
    w.cOld = check(content, L["Load outdated addons (after /reload)"], 20, y, function(_, v)
        if C_AddOns and C_AddOns.SetAddonVersionCheck then pcall(C_AddOns.SetAddonVersionCheck, not v) end
        ns.AddRequest("load_outdated", { value = v })
    end)
    y = y + 34
    content:SetHeight(y + 10)
    built = true
    UI.Refresh()
end

local function onShow()
    if ns.inCombat() then return end
    if not built then build() else UI.Refresh() end
end

function UI.Init()
    if panel or not (Settings and Settings.RegisterCanvasLayoutCategory) then return end
    panel = CreateFrame("Frame")
    panel.name = L["Forever addon manager - companion"]
    panel:SetScript("OnShow", function() pcall(onShow) end)
    local ok, cat = pcall(Settings.RegisterCanvasLayoutCategory, panel, panel.name)
    if not ok or not cat then return end
    category = cat
    if Settings.RegisterAddOnCategory then pcall(Settings.RegisterAddOnCategory, category) end
end

function UI.Open()
    if not (category and Settings and Settings.OpenToCategory) then return false end
    local ok, id = pcall(category.GetID, category)
    if not ok then return false end
    return pcall(Settings.OpenToCategory, id)
end

ns.On("ADDON_LOADED", function(_, name)
    if name == ADDON then UI.Init() end
end)
ns.On("PLAYER_REGEN_ENABLED", function()
    if panel and not built and panel:IsShown() then pcall(onShow) end
end)

----------------------------------------------------------------------
-- Kompartiment (Minikarte); die Namen stehen in der TOC
----------------------------------------------------------------------

function WFACompanion_OnCompartmentClick()
    pcall(ns.OpenSettings)
end

function WFACompanion_OnCompartmentEnter(_, anchor)
    pcall(function()
        if not GameTooltip then return end
        GameTooltip:SetOwner(anchor, "ANCHOR_LEFT")
        GameTooltip:SetText(L["Forever addon manager - companion"])
        for _, line in ipairs(ns.Summary()) do GameTooltip:AddLine(line, 1, 1, 1) end
        GameTooltip:AddLine(L["Click: open settings"], 0.6, 0.6, 0.6)
        GameTooltip:Show()
    end)
end

function WFACompanion_OnCompartmentLeave()
    pcall(function() if GameTooltip then GameTooltip:Hide() end end)
end
