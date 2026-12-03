import re
import zlib
from pathlib import Path

from tests.game.harness import Game, logged_in
from wartune_server.domain.models import BagType, ItemLog
from wartune_server.game.mail import send_system_mail
from wartune_server.game.session import GameSession
from wartune_server.protocol.messages import wartune_pb2 as pb
from wartune_server.services.clock import FakeClock

SMALL_BUGLE = 208003


def _session(g: Game) -> GameSession:
    session = g.server.online.get(g.user_id)
    assert session is not None and session.snapshot is not None
    return session


async def _inbox(g: Game, **extra: str) -> str:
    form = {"userId": str(g.user_id), "key": g.key, "mailId": "0"} | extra
    response = await g.http.post("/maillist", data=form)
    return zlib.decompress(await response.read()).decode()


async def test_system_mail_with_annex_is_listed_and_picked_up_once(tmp_path: Path) -> None:
    async with logged_in(tmp_path, novice=19000) as a:
        s = _session(a)
        await a.idle()
        mail = await send_system_mail(s.ctx, a.user_id, "oi", "presente", [(SMALL_BUGLE, 3)])
        assert pb.MailMsg.FromString((await a.until(148))[-1].body).mailId == mail.id

        xml = await _inbox(a)
        assert f'Id="{mail.id}"' in xml and f'Annex1Name="{SMALL_BUGLE}"' in xml
        assert 'ReadDate="2999' in xml and int(re.search(r'Annex1="(-?\d+)"', xml).group(1)) < 0  # type: ignore[union-attr]

        a.client.send(5022, pb.MailMsg(mailsIdArray=[mail.id or 0], position=[0]))
        got = await a.until(4131)
        codes = [p.code for p in got]
        assert codes[0] == 115 and codes[-4:] == [111, 83, 114, 4131]  # oficial_20261024-121659-1 #508-#535
        assert pb.ChatChannelMsg.FromString(got[-3].body).encodeMsg == "Successfully retrieved Bullhorn (Small) x3"
        rsp = pb.MailPickupRspMsg.FromString(got[-2].body)
        assert [r.result for r in rsp.pickupResult] == [True]
        assert sum(i.count for i in s.snapshot.items if i.template_id == SMALL_BUGLE) == 3  # type: ignore[union-attr]

        a.client.send(5022, pb.MailMsg(mailsIdArray=[mail.id or 0], position=[0]))
        rsp = pb.MailPickupRspMsg.FromString((await a.until(114))[-1].body)
        assert [r.result for r in rsp.pickupResult] == [False]

        a.client.send(8206, pb.MailDelReqMsg(delList=[mail.id or 0]))
        assert list(pb.MailDelReqMsg.FromString((await a.until(4132))[-1].body).delList) == [mail.id]
        assert "<Info" not in await _inbox(a)

        gold = s.snapshot.character.gold  # type: ignore[union-attr]
        coins = await send_system_mail(s.ctx, a.user_id, "ouro", "moedas", [(-100, 50)])  # -100 = ouro
        a.client.send(5022, pb.MailMsg(mailsIdArray=[coins.id or 0], position=[0]))
        rsp = pb.MailPickupRspMsg.FromString((await a.until(114))[-1].body)
        assert [r.result for r in rsp.pickupResult] == [True]
        assert s.snapshot.character.gold == gold + 50  # type: ignore[union-attr]


async def test_player_mail_costs_gold_and_notifies(tmp_path: Path) -> None:
    async with logged_in(tmp_path, novice=19000) as a:
        b = await a.join("bruxa")
        c = _session(a).snapshot.character  # type: ignore[union-attr]
        c.grades, c.gold = 10, 150
        await b.idle()
        a.client.send(8205, pb.MailSendReqMsg(sendType=1, receiverUserId=[b.user_id], title="oi", contents="tudo bem?"))
        await b.until(148)
        assert c.gold == 50
        assert 'Title="oi"' in await _inbox(b) and 'SendNickName="Maga"' in await _inbox(b)

        bad = await a.http.post("/maillist", data={"userId": str(b.user_id), "key": a.key, "mailId": "0"})
        assert 'value="false"' in zlib.decompress(await bad.read()).decode()  # chave de outra conta


async def test_mail_after_connected_session_ttl(tmp_path: Path) -> None:
    clock = FakeClock()
    async with logged_in(tmp_path, novice=19000, clock=clock) as a:
        s = _session(a)
        await a.idle()
        clock.advance(7200)
        mail = await send_system_mail(s.ctx, a.user_id, "Long session", "Still connected")
        await a.until(148)
        assert f'Id="{mail.id}"' in await _inbox(a, mailId=str(mail.id))
        assert f'Id="{mail.id}"' in await _inbox(a)


async def test_gm_item_grant_auth_binding_and_pickup(tmp_path: Path) -> None:
    async with logged_in(tmp_path, novice=19000, gm_secret="test-gm") as a:
        s = _session(a)
        assert s.snapshot is not None
        await a.idle()
        path = "/gm/grant-item"
        form = {
            "character_id": str(a.user_id), "template_id": str(SMALL_BUGLE),
            "count": "1", "bound": "0", "gm": "tester",
        }
        headers = {"X-GM-Secret": "test-gm"}
        denied = await a.http.post(path, data=form)
        assert denied.status == 403
        invalid = await a.http.post(path, data=form | {"template_id": "-100"}, headers=headers)
        assert invalid.status == 400
        assert "GM Item Grant" not in await _inbox(a)

        response = await a.http.post(path, data=form, headers=headers)
        assert response.status == 200
        mail_id = (await response.json())["mail_ids"][0]
        notice = pb.MailMsg.FromString((await a.until(148))[-1].body)
        assert notice.mailId == mail_id
        assert f'Id="{mail_id}"' in await _inbox(a)
        logs = await s.ctx.characters.read(lambda uow: uow.by_character(ItemLog, a.user_id))
        assert any(
            row.action == "gm_grant" and row.count == 1 and "gm:tester;" in row.ref for row in logs
        )
        a.client.send(5022, pb.MailMsg(mailsIdArray=[mail_id], position=[0]))
        rsp = pb.MailPickupRspMsg.FromString((await a.until(114))[-1].body)
        assert [r.result for r in rsp.pickupResult] == [True]
        assert any(
            i.template_id == SMALL_BUGLE and not i.is_binds and i.bag_type == BagType.BAG
            for i in s.snapshot.items
        )
        a.client.send(5022, pb.MailMsg(mailsIdArray=[mail_id], position=[0]))
        rsp = pb.MailPickupRspMsg.FromString((await a.until(114))[-1].body)
        assert [r.result for r in rsp.pickupResult] == [False]
