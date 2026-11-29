from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import select

from tests.game.harness import logged_in
from wartune_server.domain.models import CashLedger, EventState, Mail, MailAnnex
from wartune_server.game.first_charge import goods
from wartune_server.protocol.messages import wartune_pb2 as pb


async def test_special_pack_lifetime_recharge_and_once(tmp_path: Path) -> None:
    async with logged_in(tmp_path, novice=19000) as g:
        session = g.server.online.get(g.user_id)
        assert session is not None and not session.first_charge
        now = datetime.now(UTC)
        database = g.server.services.database
        async with database.sessions() as db:
            db.add_all([
                CashLedger(g.user_id, 200, 0, 200, 0, "recharge", "portal", now),
                CashLedger(g.user_id, 299, 0, 499, 0, "recharge", "portal", now),
                CashLedger(g.user_id, 10000, 0, 10499, 0, "gm", "gm", now),
                CashLedger(g.user_id, 0, 500, 10499, 500, "recharge", "portal", now),
            ])
            await db.commit()
        g.client.send(20008)
        await g.idle()
        assert not session.first_charge

        async with database.sessions() as db:
            db.add(CashLedger(g.user_id, 1, 0, 10500, 500, "recharge", "portal", now))
            await db.commit()
        g.client.send(20008)
        packets = await g.idle()
        assert session.first_charge
        assert any(p.code == 3 and pb.PlayerMsg.FromString(p.body).firstCharge for p in packets)
        async with database.sessions() as db:
            mails = list(await db.scalars(select(Mail).where(Mail.receiver_id == g.user_id)))  # type: ignore[arg-type]
            ids = [m.id for m in mails if m.title.startswith("Special Pack")]
            assert len(ids) == 2
            annexes = list(await db.scalars(select(MailAnnex).where(MailAnnex.mail_id.in_(ids))))  # type: ignore[attr-defined]
            assert sorted((a.template_id, a.count) for a in annexes) == sorted(goods(6))
        g.client.send(20008)
        await g.idle()
        reconnected = await g.connect()
        again = reconnected.server.online.get(g.user_id)
        assert again is not None and again.first_charge
        async with database.sessions() as db:
            mails = list(await db.scalars(select(Mail).where(Mail.receiver_id == g.user_id)))  # type: ignore[arg-type]
            assert sum(m.title.startswith("Special Pack") for m in mails) == 2


async def test_special_pack_respects_legacy_grant(tmp_path: Path) -> None:
    async with logged_in(tmp_path, novice=19000) as g:
        now = datetime.now(UTC)
        async with g.server.services.database.sessions() as db:
            db.add_all([
                EventState(g.user_id, "gm:legendary_jewelry_debuts", now, value=1),
                CashLedger(g.user_id, 500, 0, 500, 0, "recharge", "portal", now),
            ])
            await db.commit()
        reconnected = await g.connect()
        session = reconnected.server.online.get(g.user_id)
        assert session is not None and session.first_charge
        async with g.server.services.database.sessions() as db:
            mails = list(await db.scalars(select(Mail).where(Mail.receiver_id == g.user_id)))  # type: ignore[arg-type]
            assert not any(m.title.startswith("Special Pack") for m in mails)


def test_special_pack_jewels_by_job() -> None:
    for job in range(1, 4):
        assert goods(job) == goods(job + 3)
    assert [goods(job)[2:4] for job in range(1, 4)] == [
        [(1080215, 1), (1080225, 1)],
        [(1080235, 1), (1080245, 1)],
        [(1080255, 1), (1080265, 1)],
    ]
