"""Battle resource -> map node sonType, reconstructed from client/capture data.

The map client loads mapmaterial/build/<sonType>.swf, not the battle SWF.
Use named combat nodes (not encounter majority or interactive props) to
identify the represented monster. Captures specific to a dungeon take priority.
"""

CAMPAIGN_SON_BY_SWF: dict[str, int] = {
    "monster010A": 2403,  # 0098_masmorras_solo: Sycorax / Elite Wyvern
    "monster020A": 2136,  # 0090_campanha_1007: Gladitus
    "monster012A": 2115,  # 0100_masmorras_grupo: Scimitar Wielder
    "boss011": 2147,      # 0098_masmorras_solo: Headless Marauder
    "monster016A": 2126,  # 0100_masmorras_grupo: Scimitar Assassin
    "boss012": 2148,      # 0098_masmorras_solo: Morrigan
    "boss003": 2410,      # MapPhysicsTempInfos: Deserted Eye; GameHeroTemp 2990
    "monster001C": 2112,  # campaign_visual_evidence: Demon Eye, pawn 2201 (Turkish ID)
    "boss006": 2140,      # Demonic Enchanters capture; preferred over Larnot's 2325
}
