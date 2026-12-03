"""Regression for collection quest drop sources and guaranteed quantities."""

import json

from sqlalchemy import text

from wartune_server.persistence.database import Database


async def test_collection_quest_drops_match_encounter_types(database: Database) -> None:
    async with database.engine.connect() as conn:
        rows = (await conn.execute(text(
            "SELECT campaign_id, data FROM campaign_contents "
            "WHERE campaign_id IN (1106, 1107, 1202, 1203, 1204)"
        ))).all()
    campaigns = {cid: json.loads(raw) for cid, raw in rows}

    def sources(cid: int, item: int) -> dict[str, int]:
        return {
            k: sum(int(n) for t, n, chance in drops if int(t) == item and chance == 1.0)
            for k, drops in campaigns[cid]["drops"].items()
            if any(int(t) == item for t, _, _ in drops)
        }

    assert sources(1107, 2100014) == {"127202": 1, "127203": 1}
    data = campaigns[1107]
    for key in ("127202", "127203"):
        assert sum(u["side"] == 2 and u["tempId"] == 2143 for u in data["battles"][key]["soldiers"]) == 1
    # Revival trophies follow the named final bosses, not obsolete generated IDs.
    for cid, item, hero in ((1202, 2100019, 1161), (1203, 2100020, 1171), (1204, 2100021, 1181)):
        data = campaigns[cid]
        expected = {}
        for stage in data["stages"]:
            (boss,) = [
                str(n["campDataId"]) for n in data["maps"][str(stage[-1])]["nodes"]
                if n["masterType"] == 41
                and any(u["side"] == 2 and u["tempId"] == hero
                        for u in data["battles"].get(str(n["campDataId"]), {}).get("heroes", []))
            ]
            expected[boss] = 1
        assert sources(cid, item) == expected
    # Genuine boss trophies remain with their original bosses.
    assert sources(1106, 2100012) == {"125203": 1, "126203": 1}
