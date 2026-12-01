from pathlib import Path

from tests.game.harness import logged_in
from tests.game.test_shop import codes, me
from wartune_server.domain.models import BagType, FashionBook, Item
from wartune_server.game import campaign, rules
from wartune_server.game.handlers.campaign import player_hero
from wartune_server.game.handlers import fashion
from wartune_server.protocol.messages import wartune_pb2 as pb

CLOTH = 1120101  # Lover's Gown: roupa de moda (SonType 112, espaço 10), qualquer classe


async def test_fashion_book_hide_and_first_wear(tmp_path: Path) -> None:
    async with logged_in(tmp_path, novice=19000) as g:
        snap = me(g)
        g.client.send(8625)
        book = pb.FashionMsg.FromString((await g.until(4542))[-1].body)
        rows = g.server.services.templates.rows("ItemTempInfos")
        modas = [r for r in rows if r.get("MasterType") == "1" and r.get("SonType") in ("109", "110", "111", "112")]
        assert not book.info and len(book.fashionIds) == len(modas)  # todas as modas do jogo, como o oficial

        cloth = Item(g.user_id, CLOTH, pos=0)
        snap.items.append(cloth)
        await g.server.services.characters.save(cloth)
        hero = snap.leader.id  # type: ignore[union-attr]
        g.client.send(5005, pb.ItemReqMsg(beginBagType=1, beginPos=0, endBagType=4, endObjId=hero, endPos=10))
        got = await g.until(4542)
        assert codes(got) == [3, 150, 115, 115, 4542]
        assert pb.ArmyArmyMsg.FromString(got[1].body).simpleHeroInfo.fashionCloth == "/fashion_cloth_qixi01"
        assert [(i.tempId, i.isSwitch) for i in pb.FashionMsg.FromString(got[-1].body).info] == [(CLOTH, False)]

        g.client.send(5008, pb.HeroHideFashionReqMsg(hide=1))
        look = pb.HeroEquUpdatedMsg.FromString((await g.until(149))[-1].body)
        assert look.hide and look.fashionCloth == "/fashion_cloth_qixi01"
        saved = await g.server.services.characters.snapshot(g.user_id)
        assert saved.leader.hide_fashion and [f.template_id for f in saved.fashions] == [CLOTH]  # type: ignore[union-attr]

        g.client.send(8594, pb.StoreReqMsg(operate=False))  # composição: regra desconhecida, recusa
        assert not pb.StoreRspMsg.FromString((await g.until(4487))[-1].body).composeResult


ROBES, RESPLENDENT = 1120201, 1120202  # Magnificent Robes e Resplendent Robes: outras roupas (SonType 112)


def _book(got: list) -> list[tuple[int, bool]]:
    return sorted((i.tempId, i.isSwitch) for i in pb.FashionMsg.FromString(got[-1].body).info)


async def test_dressing_room_saves_an_activated_look_on_the_worn_piece(tmp_path: Path) -> None:
    async with logged_in(tmp_path, novice=19000) as g:
        snap = me(g)
        hero = snap.leader.id  # type: ignore[union-attr]
        cloth, robes = Item(g.user_id, CLOTH, pos=0), Item(g.user_id, ROBES, pos=1)
        loose = Item(g.user_id, RESPLENDENT, pos=2, is_binds=False)
        snap.items.extend([cloth, robes, loose])
        await g.server.services.characters.save(cloth, robes, loose)

        # "New bound clothing will automatically be activated when it is obtained": a livre não
        g.client.send(8625)
        assert _book(await g.until(4542)) == [(CLOTH, False), (ROBES, False)]
        g.client.send(8631, pb.FashionMsg(templateId=CLOTH))  # apaga o ícone de "novo"
        assert _book(await g.until(4542)) == [(CLOTH, True), (ROBES, False)]

        g.client.send(8595, pb.FashionMsg(templateId=ROBES))  # tipData01: nada vestido nesse espaço
        assert await g.idle() == []
        g.client.send(5005, pb.ItemReqMsg(beginBagType=1, beginPos=0, endBagType=4, endObjId=hero, endPos=10))
        await g.idle()
        g.client.send(8595, pb.FashionMsg(templateId=RESPLENDENT))  # tipData02: não ativada
        g.client.send(8595, pb.FashionMsg(templateId=CLOTH))  # tipData03: é a vestida
        assert await g.idle() == []

        cloth.random_skill = 8003
        await g.server.services.characters.save(cloth)
        g.client.send(8595, pb.FashionMsg(templateId=ROBES))  # sem custo
        got = await g.until(115)
        assert codes(got) == [3, 150, 115] and cloth.template_id == ROBES
        assert pb.ItemMovedListMsg.FromString(got[-1].body).moved[0].item.templateId == ROBES
        saved = await g.server.services.characters.snapshot(g.user_id)
        assert [i.template_id for i in saved.items if i.id == cloth.id] == [ROBES]
        assert next(i for i in saved.items if i.id == cloth.id).random_skill == 8003
        assert sorted((f.template_id, f.is_switch) for f in saved.fashions) == [(CLOTH, True), (ROBES, False)]


async def test_battle_hide_clothing_preserves_wings_and_stats(tmp_path: Path) -> None:
    async with logged_in(tmp_path, novice=19000) as g:
        s = g.server.online.get(g.user_id)
        assert s is not None and s.snapshot is not None and s.snapshot.leader is not None
        snap = s.snapshot
        leader = snap.leader
        spec = {"player": {"livingId": 3, "pos": 4}}
        snap.items.extend([
            Item(g.user_id, tid, bag_type=BagType.HERO, object_id=leader.id, pos=pos)
            for pos, tid in ((8, 1100101), (9, 1110101), (10, CLOTH), (11, 1090101))
        ])
        leader.hide_fashion = False
        visible = player_hero(s, spec).msg
        assert not visible.hide
        assert visible.hairPath and visible.hatAvata == visible.hairPath
        assert visible.fashionArmAvata and visible.fashionClothAvata and visible.wingAvata

        leader.hide_fashion = True
        hidden = player_hero(s, spec).msg
        assert hidden.hide
        assert not (hidden.hairPath or hidden.hatAvata or hidden.fashionArmAvata or hidden.fashionClothAvata)
        assert hidden.wingAvata == visible.wingAvata
        assert hidden.slotAvata == visible.slotAvata
        assert hidden.clothAvate == visible.clothAvate
        assert hidden.sp == visible.sp == 15
        assert hidden.fightCapacity == visible.fightCapacity
        assert hidden.maxHp == visible.maxHp

        leader.hide_fashion = False
        assert player_hero(s, spec).msg == visible


async def test_fashion_rage_floor_and_pandora(tmp_path: Path) -> None:
    async with logged_in(tmp_path, novice=19000) as g:
        s = g.server.online.get(g.user_id)
        assert s is not None and s.snapshot is not None and s.snapshot.leader is not None
        snap = s.snapshot
        leader = snap.leader
        assert leader.id is not None
        templates = s.ctx.templates
        now = s.ctx.clock.now()
        spec = {"player": {"livingId": 3, "pos": 4}}
        hat = Item(g.user_id, 1100101, bag_type=BagType.HERO, object_id=leader.id, pos=8)
        weapon = Item(g.user_id, 1110101, bag_type=BagType.HERO, object_id=leader.id, pos=9)
        cloth = Item(g.user_id, CLOTH, bag_type=BagType.HERO, object_id=leader.id, pos=10)
        wings = Item(g.user_id, 1090101, bag_type=BagType.HERO, object_id=leader.id, pos=11)
        snap.items.extend([hat, weapon, cloth, wings, Item(g.user_id, CLOTH)])
        assert rules.minimum_rage(snap, templates, now) == 15
        for carried, expected in ((0, 15), (8, 15), (15, 15), (40, 40)):
            s.hero_sp = carried
            assert player_hero(s, spec).msg.sp == expected
            assert s.hero_sp == carried

        # Upgraded fashion replaces the default level rather than adding to it.
        hat.random_skill = 6002
        leader.hide_fashion = True
        s.hero_sp = 0
        assert player_hero(s, spec).msg.sp == 17
        s.campaign = campaign.CampaignMap(1011, {}, (0, 0))
        s.campaign.buffs = [1701]
        assert player_hero(s, spec).msg.sp == 67
        s.hero_sp = 80
        assert player_hero(s, spec).msg.sp == 100
        s.campaign.buffs.clear()

        # Three slots of the Soulmaster set unlock the +30 floor; a legendary variant
        # counts as the same slot, and an unequipped fourth item is irrelevant.
        snap.items.extend([
            Item(g.user_id, tid, bag_type=BagType.HERO, object_id=leader.id, pos=pos)
            for pos, tid in enumerate((1993041, 1893043, 1993044), 1)
        ])
        snap.items.append(Item(g.user_id, 1993046))
        s.hero_sp = 0
        assert player_hero(s, spec).msg.sp == 47
        cloth.bag_type = BagType.BAG
        assert player_hero(s, spec).msg.sp == 42


async def test_fashion_synthesis_upgrades_and_rerolls(tmp_path: Path, monkeypatch) -> None:
    async with logged_in(tmp_path, novice=19000) as g:
        snap = me(g)
        templates = g.server.services.templates
        snap.character.gold = 1000000
        cloth = Item(g.user_id, CLOTH, bag_type=BagType.STORE, pos=0)
        core = Item(g.user_id, fashion.WILDCARD, bag_type=BagType.STORE, pos=1, count=3)
        snap.items.extend([cloth, core])
        book = fashion.register(snap, templates, CLOTH)
        await g.server.services.characters.save(snap.character, cloth, core, book)
        monkeypatch.setattr(fashion.RNG, "randrange", lambda n: 0)
        g.client.send(8594, pb.StoreReqMsg(operate=False))
        result = pb.StoreRspMsg.FromString((await g.until(4487))[-1].body)
        assert result.composeResult
        upgraded = next(i for i in snap.items if i.bag_type == BagType.BAG and i.pos == result.pos)
        assert fashion._level(templates, upgraded) == 2
        assert core.count == 2
        assert any(f.template_id == CLOTH for f in snap.fashions)
        saved = await g.server.services.characters.snapshot(g.user_id)
        assert any(i.id == upgraded.id and fashion._level(templates, i) == 2 for i in saved.items)

        # At maximum level, reroll without dropping the level.
        upgraded.random_skills = fashion._fashion_skills(templates, upgraded.template_id, 9)
        upgraded.bag_type, upgraded.pos = BagType.STORE, 0
        await g.server.services.characters.save(upgraded)
        g.client.send(8594, pb.StoreReqMsg(operate=False))
        result = pb.StoreRspMsg.FromString((await g.until(4487))[-1].body)
        assert result.composeResult
        rerolled = next(i for i in snap.items if i.bag_type == BagType.BAG and i.pos == result.pos)
        assert fashion._level(templates, rerolled) == 9


async def test_fashion_upgrade_skill_families(tmp_path: Path) -> None:
    async with logged_in(tmp_path, novice=19000) as g:
        templates = g.server.services.templates
        for tid, expected in ((1100101, [6002]), (1110101, [7002]),
                              (CLOTH, [8002]), (1090101, [5102, 5002])):
            assert fashion._fashion_skills(templates, tid, 2) == expected


def test_appraisal_skill_matches_slot_rank_and_stars(monkeypatch) -> None:
    from types import SimpleNamespace
    from wartune_server.templates.repository import GameTemplates

    bases = {"111": 5200, "110": 5250, "109": 5300, "112": 5350}
    templates = GameTemplates({
        "ItemTempInfos": [
            {"TemplateId": str(int(son) * 10000 + rank), "MasterType": "1",
             "SonType": son, "TransformId": str(rank)}
            for son in bases for rank in range(1, 6)
        ],
        "SkillTempInfos": [
            {"TemplateId": str(base + offset), "Grades": str(offset % 5 + 1)}
            for base in bases.values() for offset in range(25)
        ],
    })
    for son, base in bases.items():
        for rank in range(1, 6):
            tid = int(son) * 10000 + rank
            for stars in range(1, 6):
                assert fashion._appraisal_skill(templates, tid, stars) == base + (rank - 1) * 5 + stars - 1

    weapon = 1110001  # S rank
    assert fashion._appraisal_skill(templates, weapon, 0) is None
    assert fashion._appraisal_skill(templates, 1110006, 1) is None
    monkeypatch.setattr(fashion.RNG, "choices", lambda *a, **kw: [1])
    assert fashion._roll_appraisal(templates, weapon, fashion.DEFAULT_FASHION, minimum=4) == 5203
    monkeypatch.setattr(fashion.RNG, "choices", lambda *a, **kw: [5])
    assert fashion._roll_appraisal(templates, weapon, fashion.DEFAULT_FASHION, minimum=4) == 5204

    legacy = [
        FashionBook(1, weapon, appraisal_skill=5209),  # five-star A strength on S weapon
        FashionBook(1, 1110002, appraisal_skill=5359),  # five-star armor on A weapon
        FashionBook(1, 1100003, appraisal_skill=5202),  # three-star strength on B helmet
        FashionBook(1, 1090004, appraisal_skill=0),  # unidentified
        FashionBook(1, 1120005, appraisal_skill=5374),  # already correct
    ]
    snap = SimpleNamespace(fashions=legacy)
    assert fashion.repair_appraisals(snap, templates) == legacy[:3]
    assert [b.appraisal_skill for b in legacy] == [5204, 5209, 5262, 0, 5374]
    assert fashion.repair_appraisals(snap, templates) == []


async def test_refinement_never_loses_stars_and_stops_at_five(tmp_path: Path, monkeypatch) -> None:
    async with logged_in(tmp_path, novice=19000) as g:
        snap = me(g)
        templates = g.server.services.templates
        row = templates.get("ItemTempInfos", CLOTH)
        assert row is not None
        cost = int(row["Property2"])
        assert cost > 0
        initial = fashion._appraisal_skill(templates, CLOTH, 4)
        maximum = fashion._appraisal_skill(templates, CLOTH, 5)
        assert initial is not None and maximum is not None
        snap.character.grades = max(snap.character.grades, fashion.IDENTIFY_GRADE)
        book = FashionBook(g.user_id, CLOTH, appraisal_skill=initial)
        core = Item(g.user_id, fashion.WILDCARD, pos=0, count=cost * 3)
        snap.fashions.append(book)
        snap.items.append(core)
        await g.server.services.characters.save(snap.character, book, core)

        monkeypatch.setattr(fashion.RNG, "choices", lambda *a, **kw: [1])
        g.client.send(8781, pb.FashionMsg(templateId=CLOTH))
        await g.until(4542)
        assert book.appraisal_skill == initial and core.count == cost * 2
        monkeypatch.setattr(fashion.RNG, "choices", lambda *a, **kw: [5])
        g.client.send(8781, pb.FashionMsg(templateId=CLOTH))
        await g.until(4542)
        assert book.appraisal_skill == maximum and core.count == cost
        g.client.send(8781, pb.FashionMsg(templateId=CLOTH))
        await g.until(4542)
        assert book.appraisal_skill == maximum and core.count == cost
        saved = await g.server.services.characters.snapshot(g.user_id)
        assert next(f.appraisal_skill for f in saved.fashions if f.template_id == CLOTH) == maximum
