"""Regression for ordinary collection quests previously assigned to final bosses."""

import json

from sqlalchemy import text

from wartune_server.persistence.database import Database


async def test_ordinary_quest_drops_are_on_regular_encounters(database: Database) -> None:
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
    assert sources(1202, 2100019) == {"131302": 1}
    assert sources(1203, 2100020) == {"133202": 1, "134202": 1}
    assert sources(1204, 2100021) == {"135202": 1}
    # Genuine boss trophies remain with their original bosses.
    assert sources(1106, 2100012) == {"125203": 1, "126203": 1}
