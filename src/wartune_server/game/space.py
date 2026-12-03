"""Cidade do céu (space, mapa 10000): onde um jogador vê os outros andando.

Todo jogador que já passou do tutorial está "no space" enquanto online, como no oficial (os
4597/4594 continuam chegando com ele no castelo; o cliente guarda a lista e só desenha na cena
SPACE). Detalhes e capturas em docs/mundo-compartilhado.md.
"""

from __future__ import annotations

from datetime import datetime

from ..domain.models import Consortia, PlayerSnapshot
from ..protocol.messages import wartune_pb2 as pb
from ..templates.repository import GameTemplates
from . import rules
from .builders import login as b
from .session import GameSession

SPACE = 10000
S_CREATE, S_RETURN, S_PRESENT, S_MOVE, S_REMOVE, S_LOOK = 4595, 4606, 4597, 4594, 4607, 149
# noviceProcess do fim do tutorial (o coliseu abre acima disso, gotoColosseumFrame): daqui em diante o login e o fim
# da masmorra criam a cidade do céu (4595); antes, só a saída da pedreira (5025, tutorial_en #2123)
TUTORIAL_END = 30000
POST_TUTORIAL = 19000  # noviceProcess da cena do castelo; antes disso o 4595 atrapalharia o tutorial


def room_player(
    snap: PlayerSnapshot,
    templates: GameTemplates,
    pos: tuple[int, int],
    campaign_id: int,
    now: datetime,
    *,
    cloth: str = "",
    guild: Consortia | None = None,
) -> pb.RoomPlayerMsg:
    """Como o cliente desenha um jogador numa cena (``SpaceManager.readMember``)."""
    c, leader = snap.character, snap.leader
    assert leader is not None
    return b.complete(
        pb.RoomPlayerMsg(
            heroId=leader.id,
            playerId=c.id,
            grades=c.grades,
            geste=c.geste,
            nickName=c.nickname or "",
            templateId=leader.template_id,
            arm=rules.arm_avatar(snap, templates),
            cloth=cloth,
            wing=rules.avatar(snap, templates, rules.WING),
            hat=rules.avatar(snap, templates, rules.HAT),
            fashionArm=rules.avatar(snap, templates, rules.FASHION_ARM),
            fashionCloth=rules.avatar(snap, templates, rules.FASHION_CLOTH),
            hide=leader.hide_fashion,
            appellid=c.appell_id,
            armyId=c.id,
            fightingCapacity=rules.leader_stats(snap, templates, now).fighting_capacity,
            curPosX=pos[0],
            curPosY=pos[1],
            campaignId=campaign_id,
            onlineState=True,
            consortiaId=guild.id if guild else 0,
            consortiaName=guild.name if guild else "",
        )
    )


def member(s: GameSession) -> pb.RoomPlayerMsg:
    assert s.snapshot is not None and s.space_pos is not None
    snap, templates = s.snapshot, s.ctx.templates
    mine = s.ctx.guilds.of(s.player_id)
    cloth = rules.cloth_avatar(snap, templates)
    return room_player(
        snap, templates, s.space_pos, SPACE, s.ctx.clock.now(), cloth=cloth, guild=mine[0] if mine else None
    )


def _positions(sessions: list[GameSession]) -> pb.SpacePlayerMoveMsg:
    msg = pb.SpacePlayerMoveMsg()
    for o in sessions:
        assert o.space_pos is not None
        msg.players.add(playerId=o.player_id).path.add(x=o.space_pos[0], y=o.space_pos[1])
    return msg


def others(s: GameSession) -> list[GameSession]:
    return [o for o in s.ctx.online.sessions() if o is not s and o.space_pos is not None]


def enter(s: GameSession, code: int = S_CREATE, show: bool = True) -> None:
    """Cria a cena (4595), apresenta quem já está lá e avisa os outros (só se ainda não estava lá). Também no fim
    da masmorra depois do tutorial (5180, ``TUTORIAL_END``). ``show`` False deixa a apresentação para ``present``: no
    login o 4595 vai entre o 6 e o 4151 (oficial_20261023-171155-1 #92-#94), sem 4597 no meio.
    """
    assert s.snapshot is not None
    if s.snapshot.character.novice_process < POST_TUTORIAL:
        return
    c = s.snapshot.character
    known = s.space_pos is not None  # os outros já o têm na tela
    s.space_pos = s.space_pos or (c.space_x, c.space_y)  # onde saiu da última vez
    s.send(code, pb.RoomEnterMsg(result=1, player=[member(s)]))  # 4595 no login, 4606 voltando de um mapa
    if show:
        present(s, announce=not known)


def present(s: GameSession, announce: bool = True) -> None:
    """Quem já está na cidade do céu (4597 e 4594) e, com ``announce``, avisa os outros da chegada.

    O 4594 só desenha quem o cliente já conhece por um 4597, por isso vai sempre depois dele.
    """
    if s.space_pos is None:
        return
    me = member(s)
    here = others(s)
    if here:
        s.send(S_PRESENT, pb.RoomEnterMsg(result=1, player=[member(o) for o in here]))
        s.send(S_MOVE, _positions(here))
    look = _look(s) if announce and here else None
    for o in here if announce else []:
        o.send(S_PRESENT, pb.RoomEnterMsg(result=1, player=[me]))
        o.send(S_MOVE, _positions([s]))
        o.send(S_LOOK, look)  # (visto) 215937 #826-#830, #958-#963: o 149 de quem chegou depois do 4597


def back(s: GameSession) -> None:
    """Rebuild the Sky City model before forcing the client to return to it."""
    if s.snapshot is None or s.snapshot.character.novice_process < POST_TUTORIAL:
        return

    known = s.space_pos is not None
    # Room creation can dispose SpaceManager.model even if the server still
    # has a space position. The 4606 handler reads that model without setup.
    # Send 4595 first; unlike 4606 it initializes the model, but may not switch
    # scenes (e.g. from the castle). Then send 4606 to force the scene switch.
    enter(s, S_CREATE, show=False)
    s.send(S_RETURN, pb.RoomEnterMsg(result=1, player=[member(s)]))
    present(s, announce=not known)


def move(s: GameSession, path: list[tuple[int, int]]) -> None:
    """8690: guarda o último ponto e repassa o caminho aos outros (o próprio não recebe eco)."""
    if s.space_pos is None or not path:
        return
    s.space_pos = path[-1]
    assert s.snapshot is not None
    s.snapshot.character.space_x, s.snapshot.character.space_y = s.space_pos  # gravado ao sair
    msg = pb.SpacePlayerMoveMsg()
    player = msg.players.add(playerId=s.player_id)
    for x, y in path:
        player.path.add(x=x, y=y)
    for o in others(s):
        o.send(S_MOVE, msg)


def refresh_look(s: GameSession) -> None:
    """149: o jogador trocou equipamento; os outros redesenham arma e armadura dele."""
    if s.space_pos is None:
        return
    msg = _look(s)
    for o in others(s):
        o.send(S_LOOK, msg)


def _look(s: GameSession) -> pb.HeroEquUpdatedMsg:
    assert s.snapshot is not None
    from .handlers.fashion import appearance  # local import avoids the handler/space import cycle

    return b.complete(appearance(s, s.snapshot))


def leave(s: GameSession) -> None:
    """Saiu do jogo: some da tela dos outros (4607)."""
    if s.space_pos is None:
        return
    gone = pb.SpacePlayerMoveMsg()
    gone.players.add(playerId=s.player_id)
    for o in others(s):
        o.send(S_REMOVE, gone)
    s.space_pos = None
