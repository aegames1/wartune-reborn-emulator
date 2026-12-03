from pathlib import Path

from tests.game.harness import logged_in
from wartune_server.domain.models import Item
from wartune_server.protocol.messages import wartune_pb2 as pb

NEWBIE_BOX = 2060101  # Lvl. 5 Starter Pack (guerreiro), GradeDrop 90105: 10 de Bound Balens


async def test_opening_the_newbie_box_swaps_it_for_its_drop(tmp_path: Path) -> None:
    async with logged_in(tmp_path, novice=19000, job_icon=1) as g:
        session = g.server.online.get(g.user_id)
        assert session is not None and session.snapshot is not None
        snap = session.snapshot
        snap.character.grades, gold = 5, snap.character.gold
        box = Item(g.user_id, NEWBIE_BOX, pos=0)
        snap.items.append(box)
        await g.server.services.characters.save(snap.character, box)

        g.client.send(5006, pb.ItemUseMsg(pos=0, count=1, bagType=1))
        got = await g.until(3)
        got += await g.until(83)
        # (visto) tutorial_en #673-#692: 150 e 4434 (os Balens), 4476 e 9 4484, 111, 2 com o gradeProcess "32", 3 e 83
        codes = [p.code for p in got]
        assert codes == [115, 150, 4434, 109, 115, 4476, *[4484] * 9, 111, 2, 3, 83]
        got = [p for p in got if p.code not in (4434, 4476, 4484)]
        assert pb.NoviceReqMsgMsg.FromString(got[5].body).gradeProcess == "32"
        assert pb.PlayerMsg.FromString(got[6].body).gradeProcess == "32"
        assert pb.ItemMovedListMsg.FromString(got[0].body).moved[0].HasField("item") is False
        added = pb.ItemMovedListMsg.FromString(got[3].body).moved
        assert [(m.item.templateId, m.changePos) for m in added] == [(2060102, 0), (1080002, 1), (1070002, 2)]
        text = pb.ChatChannelMsg.FromString(got[7].body).encodeMsg
        assert (
            text
            == "Received:  10 Bound Balens, 3,000 Gold, Amethyst Ring x1, Coruscan Crest x1, Lvl. 10 Starter Pack x1"
        )
        assert pb.PlayerMsg.FromString(got[6].body).giftToken == 10

        saved = await g.server.services.characters.snapshot(g.user_id)
        assert sorted(i.template_id for i in saved.items if i.bag_type == 1) == [1070002, 1080002, 2060102]
        assert (saved.character.gold, saved.character.gift_token) == (gold + 3000, 10)

        g.client.send(5006, pb.ItemUseMsg(pos=0, count=1, bagType=1))  # agora é a Lv.10: nível 5 não abre
        assert await g.idle() == []


async def test_pet_currency_mirrors_bag_and_refreshes_before_item_updates(tmp_path: Path) -> None:
    from wartune_server.game import bag
    from wartune_server.game.handlers.login import PET_CURRENCY_ITEMS, tokens_msg

    async with logged_in(tmp_path, novice=19000) as g:
        session = g.server.online.get(g.user_id)
        assert session is not None and session.snapshot is not None
        snap = session.snapshot
        assert session.pet_currency_sent == (0, 0, 0, 0, 0)
        items = [
            Item(g.user_id, tid, pos=pos, count=pos + 10)
            for pos, tid in enumerate(PET_CURRENCY_ITEMS.values())
        ]
        extra = Item(g.user_id, 3101021, pos=5, count=7)
        snap.items.extend([*items, extra])
        await g.server.services.characters.save(*items, extra)

        def balances(msg: pb.PlayerTokenInfoMsg) -> dict[int, int]:
            return {t.masterType: t.amount for t in msg.tokenInfos if t.masterType in PET_CURRENCY_ITEMS}

        expected = {1: 10, 2: 11, 3: 19, 4: 13, 5: 14}
        assert balances(tokens_msg(snap)) == expected
        session.send(115, bag.moved([*items, extra], g.user_id))
        got = await g.until(115)
        assert [p.code for p in got] == [4725, 115]
        assert balances(pb.PlayerTokenInfoMsg.FromString(got[0].body)) == expected

        changed, gone = bag.take(snap, 3101021, 19)
        await g.server.services.characters.save(*changed, delete=tuple(gone))
        session.send(115, bag.moved(changed, g.user_id, empty=gone))
        got = await g.until(115)
        assert [p.code for p in got] == [4725, 115]
        assert balances(pb.PlayerTokenInfoMsg.FromString(got[0].body)) == (expected | {3: 0})

        session.send(115, bag.moved([items[0]], g.user_id))
        assert [p.code for p in await g.until(115)] == [115]
