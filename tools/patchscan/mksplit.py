#!/usr/bin/env python3
"""Legt vor der Entwicklung fest, welche Addons und welcher Patch verdeckt bleiben (einmalig, deterministisch)."""
import hashlib
import json
from pathlib import Path

REPOS = """WeakAuras/WeakAuras2 Tercioo/Details-Damage-Meter BigWigsMods/BigWigs BigWigsMods/LittleWigs
DeadlyBossMods/DeadlyBossMods Nevcairiel/Bartender4 Nevcairiel/Quartz Nevcairiel/Mapster Nevcairiel/HandyNotes
SFX-WoW/Masque tullamods/OmniCC tullamods/Dominos Jaliborc/Bagnon TheMouseNest/Auctionator TheMouseNest/Baganator
Cidan/BetterBags michaelnpsp/Grid2 ascott18/TellMeWhen oUF-wow/oUF simulationcraft/simc-addon
Stanzilla/AdvancedInterfaceOptions VgerMods/Pawn fusionpit/WhatsTraining funkydude/SexyMap funkydude/BasicChatMods
p3lim-wow/Molinari WowRarity/Rarity jnwhiteh/Clique Questie/Questie tukui-org/ElvUI""".split()

# (Kennung, Zweig, alter Stand, neuer Stand) aus Gethe/wow-ui-source; "new" ist die Versionsnummer des Commits
PATCHES = {"11.0.0": ["live", "10.2.7", "11.0.0"], "11.1.0": ["live", "11.0.7", "11.1.0"],
           "11.2.0": ["live", "11.1.7", "11.2.0"], "12.0.0": ["live", "11.2.7", "12.0.0"]}
HIDDEN_PATCH = "12.0.0"

ranked = sorted(REPOS, key=lambda r: hashlib.sha256(r.encode()).hexdigest())
hidden = sorted(ranked[:len(REPOS) * 2 // 5])
out = {"patches": PATCHES, "hidden_patch": HIDDEN_PATCH,
       "dev_repos": sorted(set(REPOS) - set(hidden)), "hidden_repos": hidden}
Path(__file__).with_name("split.json").write_text(json.dumps(out, indent=1) + "\n", "utf-8")
print(len(out["dev_repos"]), "Entwicklung,", len(hidden), "verdeckt:", " ".join(hidden))
