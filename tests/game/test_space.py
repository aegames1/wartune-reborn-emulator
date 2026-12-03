import asyncio
from pathlib import Path

from tests.game.harness import logged_in
from tests.test_end_to_end import FakeFlashClient
from wartune_server.domain.models import BagType, Item
from wartune_server.game import space
from wartune_server.protocol import Packet
from wartune_server.protocol.messages import wartune_pb2 as pb


def _of(got: list[Packet], code: int) -> list[bytes]:
    return [p.body for p in got if p.code == code]


async def test_players_see_each_other_in_the_sky_city(tmp_path: Path) -> None:
    async with logged_in(tmp_path, novice=33000) as a:
        b = await a.join("bruxa")

        got_b = await b.idle()
        [present] = [pb.RoomEnterMsg.FromString(x) for x in _of(got_b, 4597)]
        assert [(p.playerId, p.nickName, p.campaignId) for p in present.player] == [(a.user_id, "Maga", 10000)]
        assert (present.player[0].curPosX, present.player[0].curPosY) == (76, 76)  # personagem novo: tutorial_en #7
        assert [p.code for p in got_b if p.code in (4597, 4594)] == [4597, 4594]  # 4594 só depois do 4597
        got_a = await a.idle()
        assert [pb.RoomEnterMsg.FromString(x).player[0].playerId for x in _of(got_a, 4597)] == [b.user_id]
        assert [p.code for p in got_a if p.code in (4597, 4594, 149)] == [4597, 4594, 149]  # 215937 #826-#830
        assert pb.HeroEquUpdatedMsg.FromString(_of(got_a, 149)[0]).playerId == b.user_id

        walk = pb.SpacePlayerMoveMsg()
        walk.players.add(playerId=999).path.extend([pb.PosMsg(x=73, y=74), pb.PosMsg(x=80, y=74)])
        a.client.send(8690, walk)
        [moved] = [pb.SpacePlayerMoveMsg.FromString(x) for x in _of(await b.idle(), 4594)]
        assert moved.players[0].playerId == a.user_id  # vale o da sessão, não o do pacote
        assert [(p.x, p.y) for p in moved.players[0].path] == [(73, 74), (80, 74)]
        assert _of(await a.idle(), 4594) == []  # sem eco

        # Quest links use 8688 even if the client's Sky City model was disposed
        # while the server still remembers the player in the shared space.
        for _ in range(2):
            b.client.send(8688, pb.SimplePropertyMsg(param1=10000))
            got = await b.idle()
            assert [p.code for p in got if p.code in (4595, 4606, 4597, 4594)] == [4595, 4606, 4597, 4594]
            for code in (4595, 4606):
                [back] = [pb.RoomEnterMsg.FromString(x) for x in _of(got, code)]
                assert back.player[0].playerId == b.user_id
                assert back.player[0].campaignId == 10000
            assert _of(await a.idle(), 4597) == []  # no duplicate arrival announcement

        # relogin: a sessão anterior some (4607) antes da nova aparecer, já na posição de entrada
        a2 = await a.connect()
        codes = [p.code for p in await b.idle() if p.code in (4607, 4597)]
        assert codes == [4607, 4597]
        assert a2.server.online.get(a.user_id) is not None

        session_b = b.server.online.get(b.user_id)
        assert session_b is not None
        b.client.writer.close()
        await session_b.gone.wait()
        [gone] = [pb.SpacePlayerMoveMsg.FromString(x) for x in _of(await a2.idle(), 4607)]
        assert gone.players[0].playerId == b.user_id


async def test_tutorial_players_are_not_in_the_sky_city(tmp_path: Path) -> None:
    async with logged_in(tmp_path, novice=0) as a:
        b = await a.join("bruxa")
        assert _of(await b.idle(), 4595) == [] and _of(await a.idle(), 4597) == []
        a.client.send(8688, pb.SimplePropertyMsg(param1=10000))
        assert not any(p.code in (4595, 4606) for p in await a.idle())


async def test_login_before_the_end_of_the_tutorial_has_no_sky_city(tmp_path: Path) -> None:
    """(visto) oficial_encantar #98-#99: noviceProcess 28500, do 6 direto ao 4151, sem 4595."""
    async with logged_in(tmp_path, novice=28500) as a:
        assert _of(await a.idle(), 4595) == []
        session = a.server.online.get(a.user_id)
        assert session is not None and session.space_pos is None


async def test_two_logins_at_once_only_one_loads_the_character(tmp_path: Path) -> None:
    """Os dois 20001 passam pelo kick juntos; o segundo não pode virar sessão com snapshot velho."""
    async with logged_in(tmp_path, novice=33000) as a:
        online = a.server.online
        bound: list[int] = []
        bind = online.bind
        online.bind = lambda pid, s: (bound.append(pid), bind(pid, s))[1]  # type: ignore[method-assign]
        characters = a.server.services.characters
        load = characters.snapshot

        async def slow_snapshot(character_id: int):  # type: ignore[no-untyped-def]
            await asyncio.sleep(0.2)  # os dois logins ficam carregando ao mesmo tempo
            return await load(character_id)

        characters.snapshot = slow_snapshot  # type: ignore[method-assign]
        results = await asyncio.gather(a.connect(), a.connect(), return_exceptions=True)
        assert sum(not isinstance(r, BaseException) for r in results) == 1
        assert bound == [a.user_id] and len(online) == 1


async def test_sky_city_remembers_position_and_shows_new_equipment(tmp_path: Path) -> None:
    async with logged_in(tmp_path, novice=33000) as a:
        b = await a.join("bruxa")
        await a.idle()
        session_a = a.server.online.get(a.user_id)
        assert session_a is not None and session_a.snapshot is not None and session_a.snapshot.leader is not None
        weapon = Item(a.user_id, 1013002, pos=0)
        session_a.snapshot.items.append(weapon)
        await a.server.services.characters.save(weapon)

        hero = session_a.snapshot.leader.id
        a.client.send(5005, pb.ItemReqMsg(beginBagType=1, beginPos=0, endBagType=4, endObjId=hero, endPos=0))
        [look] = [pb.HeroEquUpdatedMsg.FromString(x) for x in _of(await b.idle(), 149)]
        assert look.playerId == a.user_id and look.armStr.startswith("/")

        walk = pb.SpacePlayerMoveMsg()
        walk.players.add().path.extend([pb.PosMsg(x=90, y=60)])
        a.client.send(8690, walk)
        await b.idle()
        a2 = await a.connect()  # relogin: volta onde parou, não em (76,76)
        session = a2.server.online.get(a.user_id)
        assert session is not None and session.space_pos == (90, 60)

        await a2.idle()
        a2.client.send(8701, pb.SpacePlayerArmyInfoReqMsg(userList=[b.user_id, 999]))
        [info] = [pb.RoomEnterMsg.FromString(x) for x in _of(await a2.idle(), 4597)]
        assert [p.playerId for p in info.player] == [b.user_id]


def _walk(x: int, y: int) -> pb.SpacePlayerMoveMsg:
    msg = pb.SpacePlayerMoveMsg()
    msg.players.add().path.extend([pb.PosMsg(x=x, y=y)])
    return msg


async def test_space_nodes_and_pet_island(tmp_path: Path) -> None:
    async with logged_in(tmp_path, novice=33000) as a:
        b = await a.join("bruxa")
        await a.idle()
        c = a.client
        c.send(8692, pb.SimplePropertyMsg(param1=1))  # Bounty Board em (142,112): longe demais
        assert _of(await a.idle(), 4601) == []
        c.send(8690, _walk(140, 112))
        c.send(8692, pb.SimplePropertyMsg(param1=1))
        assert [pb.SimplePropertyMsg.FromString(x).param1 for x in _of(await a.idle(), 4601)] == [1]

        c.send(8690, _walk(20, 112))
        c.send(8692, pb.SimplePropertyMsg(param1=5))  # Sylph Atoll pede nível 50
        assert await a.idle() == []
        session = a.server.online.get(a.user_id)
        assert session is not None and session.snapshot is not None
        session.snapshot.character.grades = 50
        await b.idle()
        c.send(8692, pb.SimplePropertyMsg(param1=5))
        got = await a.idle()
        assert [p.code for p in got] == [140, 125, 21]
        assert pb.RoomCreatedMsg.FromString(got[1].body).room.campaignId == 20001
        assert _of(await b.idle(), 4607) != []  # sumiu da cidade do céu dos outros

        c.send(5035, pb.LoginStateMsg(state=4))  # cena carregada: o oficial repete o 21, o 127 e a patrulha
        got = await a.idle()
        assert [p.code for p in got][:2] == [21, 127] and set([p.code for p in got][2:]) <= {4122}
        assert len(pb.CampaignNodeListMsg.FromString(got[1].body).node) == 121
        walkers = {pb.NPCMoveMsg.FromString(p.body).id for p in got if p.code == 4122}
        assert walkers and walkers <= {n.nodeId for n in pb.CampaignNodeListMsg.FromString(got[1].body).node}
        c.send(5125, pb.CampaignReqMsg(paraInt1=2000101, paraBool1=True))  # pisar no nó de chegada não sai
        assert _of(await a.idle(), 4606) == []

        c.send(5025, pb.RoomExitMsg(msg=""))  # botão de sair
        got = await a.idle()
        assert [p.code for p in got if p.code in (4595, 4606, 4597, 4594)] == [4595, 4606, 4597, 4594]
        for code in (4595, 4606):
            [back] = [pb.RoomEnterMsg.FromString(x) for x in _of(got, code)]
            assert back.player[0].campaignId == 10000
            assert back.player[0].playerId == a.user_id
        assert session.campaign is None
        assert _of(await b.idle(), 4597) != []

        c.send(8689, pb.SimplePropertyMsg())
        assert _of(await b.idle(), 4607) != []

async def test_sky_city_login_preserves_fashion_and_visibility(tmp_path: Path, monkeypatch) -> None:
    async with logged_in(tmp_path, novice=33000) as a:
        b = await a.join("bruxa")
        await a.idle()
        await b.idle()
        session = a.server.online.get(a.user_id)
        assert session is not None and session.snapshot is not None and session.snapshot.leader is not None
        snap = session.snapshot
        leader = snap.leader
        items = [
            Item(a.user_id, tid, bag_type=BagType.HERO, object_id=leader.id, pos=pos)
            for pos, tid in ((8, 1100101), (9, 1110101), (10, 1120101), (11, 1090101))
        ]
        snap.items.extend(items)
        await a.server.services.characters.save(*items)
        templates = a.server.services.templates
        expected = tuple(templates.get("ItemTempInfos", i.template_id)["Avata"] for i in items)
        assert all(expected)

        def check_appearance(msg, hidden: bool) -> None:
            assert (msg.hat, msg.fashionArm, msg.fashionCloth, msg.wing) == expected
            assert msg.hide == hidden

        # The harness consumes the initial login packets. Capture the actual
        # socket responses before they are discarded by connect().
        login_packets: list[Packet] = []
        original_until = FakeFlashClient.until

        async def capture_until(client, code):
            packets = await original_until(client, code)
            if code == 4776:
                login_packets.extend(packets)
            return packets

        monkeypatch.setattr(FakeFlashClient, "until", capture_until)
        for hidden in (False, True):
            session = a.server.online.get(a.user_id)
            assert session is not None and session.snapshot is not None and session.snapshot.leader is not None
            session.snapshot.leader.hide_fashion = hidden
            await a.server.services.characters.save(session.snapshot.leader)
            login_packets.clear()
            a = await a.connect()

            [created] = [pb.RoomEnterMsg.FromString(x) for x in _of(login_packets, 4595)]
            check_appearance(created.player[0], hidden)
            [look] = [pb.HeroEquUpdatedMsg.FromString(x) for x in _of(login_packets, 149)]
            check_appearance(look, hidden)

            # Other players receive a member packet followed by an appearance
            # update. Neither may clear clothing or reset the saved hide flag.
            got = await b.idle()
            [present] = [pb.RoomEnterMsg.FromString(x) for x in _of(got, 4597)]
            assert present.player[0].playerId == a.user_id
            check_appearance(present.player[0], hidden)
            [look] = [pb.HeroEquUpdatedMsg.FromString(x) for x in _of(got, 149)]
            assert look.playerId == a.user_id
            check_appearance(look, hidden)

            await a.idle()
            a.client.send(8688, pb.SimplePropertyMsg(param1=10000))
            got = await a.idle()
            for code in (4595, 4606):
                [back] = [pb.RoomEnterMsg.FromString(x) for x in _of(got, code)]
                check_appearance(back.player[0], hidden)

            session = a.server.online.get(a.user_id)
            assert session is not None
            space.refresh_look(session)
            [look] = [pb.HeroEquUpdatedMsg.FromString(x) for x in _of(await b.idle(), 149)]
            check_appearance(look, hidden)


async def test_atoll_gate_round_trip(tmp_path: Path) -> None:
    from wartune_server.game.handlers.space import enter_pet_island

    async with logged_in(tmp_path, novice=33000) as g:
        session = g.server.online.get(g.user_id)
        assert session is not None and session.snapshot is not None
        session.snapshot.character.grades = 50
        enter_pet_island(session, 20001)
        await g.idle()
        for gate, target, pos, hero in (
            (2000102, 20002, (40, 148), 75104),
            (2000202, 20003, (96, 176), 75101),
            (2000341, 20004, (34, 172), 75103),
            (2000401, 20003, (141, 24), 75101),
            (2000301, 20002, (162, 15), 75104),
            (2000201, 20001, (150, 11), 75102),
        ):
            g.client.send(5125, pb.CampaignReqMsg(paraInt1=gate))
            got = await g.idle()
            assert pb.RoomCreatedMsg.FromString(_of(got, 125)[0]).room.campaignId == target
            assert session.campaign is not None
            assert (session.campaign.map_id, session.campaign.pos) == (target, pos)
            assert any(n["masterType"] == 91 and n["heroTempId"] == hero
                       for n in session.campaign.nodes.values())
            g.client.send(5035, pb.LoginStateMsg(state=4))
            got = await g.idle()
            assert _of(got, 127)
