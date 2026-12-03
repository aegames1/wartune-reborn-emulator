"""Amigos, lista negra e perfil: estado compartilhado entre sessões e mensagens comuns.

As linhas de ``relations`` de quem está online vivem no snapshot dele; quem altera a linha de
outro jogador mexe no objeto da sessão dele (``row_of``) para o ``save`` dela não desfazer.
Regras e formatos em docs/social.md.
"""

from __future__ import annotations

import json
from datetime import datetime

from google.protobuf.message import Message

from ..domain import gameday
from ..domain.models import Character, Marriage, Relation, RelationType, SnsProfile
from ..protocol.messages import wartune_pb2 as pb
from ..templates.repository import GameTemplates
from . import events as ev
from . import marriage_ring
from .builders import login as b
from .session import GameContext, GameSession

ONLINE, OFFLINE = 7, 0  # SimplePlayerInfoMsg.state / chatState: 7 = online no IM, 0 = offline
# FriendManager.initGroupList cria o 2; FridendsListView: -1 = estranhos (pendentes), 3 = cabeçalho da lista negra
DEFAULT_GROUP, NO_GROUP, BLACK_GROUP = 2, -1, 3
S_FRIEND_LOGIN, S_FRIEND_LOGOUT = 160, 161
S_MARRIAGE = 4657


async def characters(ctx: GameContext, ids: list[int]) -> dict[int, Character]:
    """Personagens por id: da sessão quando online (estado mais novo), senão do banco."""
    found = {i: s.snapshot.character for i in ids if (s := ctx.online.get(i)) is not None and s.snapshot}
    missing = [i for i in ids if i not in found]
    if missing:
        for c in await ctx.characters.read(lambda uow: uow.characters.by_ids(missing)):
            if c.active and c.id is not None:
                found[c.id] = c
    return found


async def by_nickname(ctx: GameContext, server_id: int, nickname: str) -> Character | None:
    c = await ctx.characters.read(lambda uow: uow.characters.by_nickname(server_id, nickname))
    if c is None or not c.active or c.id is None:
        return None
    online = ctx.online.get(c.id)
    return online.snapshot.character if online is not None and online.snapshot else c


async def row_of(ctx: GameContext, owner_id: int, other_id: int) -> Relation | None:
    """Linha de ``owner_id`` para ``other_id`` (objeto da sessão se o dono estiver online)."""
    owner = ctx.online.get(owner_id)
    if owner is not None and owner.snapshot is not None:
        return next((r for r in owner.snapshot.relations if r.other_id == other_id), None)
    return await ctx.characters.read(lambda uow: uow.relations.get(owner_id, other_id))


def relation_to(s: GameSession, other_id: int) -> Relation | None:
    assert s.snapshot is not None
    return next((r for r in s.snapshot.relations if r.other_id == other_id), None)


def blocks(receiver: GameSession, sender_id: int) -> bool:
    """``receiver`` pôs ``sender_id`` na lista negra: não recebe chat nem privado dele."""
    r = relation_to(receiver, sender_id) if receiver.snapshot is not None else None
    return r is not None and r.relation == RelationType.BLACKLIST


def watchers(s: GameSession) -> list[GameSession]:
    """Sessões online que têm este jogador na lista (amigo, pendente ou lista negra)."""
    me = s.player_id
    return [o for o in s.ctx.online.sessions() if o.snapshot is not None and relation_to(o, me) is not None]


def notify_watchers(s: GameSession, code: int, msg: Message) -> None:
    for other in watchers(s):
        if other is not s:
            other.send(code, msg)


def announce(s: GameSession, online: bool) -> None:
    """160/161: o cliente procura ``otherId`` na lista de quem recebe."""
    notify_watchers(s, S_FRIEND_LOGIN if online else S_FRIEND_LOGOUT, pb.FriendRelationMsg(otherId=s.player_id))


def state_of(ctx: GameContext, player_id: int) -> int:
    session = ctx.online.get(player_id)
    return session.chat_state if session is not None else OFFLINE


def last_seen(c: Character) -> datetime | None:
    """Última vez no jogo: a saída gravada (``offline_at``) ou, se caiu sem gravar a saída, o último login."""
    return max((t for t in (c.offline_at, c.last_login_at) if t is not None), default=None)


def simple_player(ctx: GameContext, c: Character) -> pb.SimplePlayerInfoMsg:
    guild = ctx.guilds.of(c.id or 0)
    return b.complete(
        pb.SimplePlayerInfoMsg(
            userId=c.id,
            nickName=c.nickname or "",
            isExist=1,
            sexs=c.sex,
            pics=c.icon,
            camp=c.camp,
            grades=c.grades,
            gp=c.gp,
            repute=c.repute,
            job=c.job,
            fightingCapacity=c.fighting_capacity,
            state=state_of(ctx, c.id or 0),
            consortiaID=guild[0].id or 0 if guild else 0,
            consortiaName=guild[0].name if guild else "",
            logOutTime=b.fmt_time(seen) if (seen := last_seen(c)) else b.NEVER,
            right=1,
        )
    )


def sns_info(c: Character, p: SnsProfile | None) -> pb.SNSInfoMsg:
    """(visto) oficial_20261023-171155-1: nenhum dos 42 ``snsInfo`` (78, 4256, login) leva ``job``; quem completa a
    mensagem de fora tira de novo com ``no_job``."""
    p = p or SnsProfile(c.id or 0)
    return no_job(
        b.complete(
            pb.SNSInfoMsg(
                id=p.id or 0,
                userId=c.id,
                nickname=c.nickname or "",
                signDesc=p.sign_desc,
                sex=p.sex,
                birthdayType=p.birthday_type,
                birthYear=p.birth_year,
                birthMonth=p.birth_month,
                birthDay=p.birth_day,
                starId=p.star_id,
                bloodType=p.blood_type,
                country=p.country,
                province=p.province,
                city=p.city,
                headId=p.head_id,
            )
        )
    )


def no_job[M: pb.SNSInfoMsg](sns: M) -> M:
    sns.ClearField("job")  # ``b.complete`` põe o 0 de volta
    return sns


GRADE_STEP = 10  # padrão de game_settings friend_grade_step (0037)


def friend_grade(ctx: GameContext, r: Relation) -> int:
    """Grau de amizade (``relationGrade``/``friendGrade``). (dedução) 1 + pontos // passo:
    (só turco) ciftlik #85 tem grau 4 com 34 pontos; a tabela real não está no cliente nem nos templates.
    Só amigo tem grau."""
    if r.relation != RelationType.FRIEND:
        return 0
    return 1 + r.friend_gp // max(1, int(ctx.world.settings.get("friend_grade_step", GRADE_STEP)))


def friend_info(ctx: GameContext, c: Character, r: Relation, p: SnsProfile | None = None) -> pb.FriendInfoMsg:
    """78 (``FriendManager.readFriendInfo``). (visto) oficial_20261023-171155-1 #6060-#6100: ``onlineState`` 7 de quem
    está online e ``chatState`` o estado do IM (7 ou 4), os dois 0 offline."""
    state = state_of(ctx, c.id or 0)
    guild = ctx.guilds.of(c.id or 0)
    msg = b.complete(
        pb.FriendInfoMsg(
            userId=c.id,
            relation=r.relation,
            relationGrade=friend_grade(ctx, r),
            relationGp=r.friend_gp,
            sex=c.sex,
            pic=c.icon,
            grades=c.grades,
            nickName=c.nickname or "",
            onlineState=ONLINE if ctx.online.get(c.id or 0) is not None else OFFLINE,
            result=True,
            addMsg="success",
            fightCapacity=c.fighting_capacity,
            job=c.job,
            groupId=r.group_id,
            consortiaId=guild[0].id if guild else 0,  # oficial_encantar #1777: a guilda do outro
            consortiaName=guild[0].name if guild else "",
            snsInfo=sns_info(c, p),
            chatState=state,
        )
    )
    no_job(msg.snsInfo)
    return msg


def friend_update(ctx: GameContext, other_id: int, r: Relation) -> pb.FriendInfoMsg:
    """165 só com a amizade e a guilda do outro: (visto) oficial_20261023-171155-1 #6143, #6179, #7776, #7787 e
    oficial_20261023-153200-1 #2241 (userId, relation, relationGrade, relationGp, consortiaId, consortiaName,
    groupId)."""
    guild = ctx.guilds.of(other_id)
    return pb.FriendInfoMsg(
        userId=other_id,
        relation=r.relation,
        relationGrade=friend_grade(ctx, r),
        relationGp=r.friend_gp,
        consortiaId=guild[0].id if guild else 0,
        consortiaName=guild[0].name if guild else "",
        groupId=r.group_id,
    )


FRIEND_PAGE = 50  # TODO(inventado): quantos por pacote (a captura inglesa só tem a lista vazia, #61)


async def friend_list(s: GameSession) -> list[pb.FriendRelationList]:
    """4156 do login em páginas (``maxPage`` 0 sem ninguém, captura inglesa #61). O cliente
    (``LoginInitDataAccept.__loadFriendListHandler``) espera ``maxPage`` pacotes: o primeiro monta a lista
    (``setup``), os outros somam (``addFriends``). Os grupos vão só no primeiro."""
    snap = s.snapshot
    assert snap is not None
    found = await characters(s.ctx, [r.other_id for r in snap.relations])
    known = [r for r in snap.relations if r.other_id in found]
    pages = -(-len(known) // FRIEND_PAGE) or (1 if snap.groups else 0)
    out = [pb.FriendRelationList(maxPage=pages, curPage=i) for i in range(max(1, pages))]
    for n, r in enumerate(known):
        entry = out[n // FRIEND_PAGE].relationList.add(relation=r.relation, friendRp=r.friend_gp,
                                                       friendGrade=friend_grade(s.ctx, r), groupId=r.group_id,
                                                       isVip=0)  # fmt: skip
        entry.player.CopyFrom(simple_player(s.ctx, found[r.other_id]))
    for g in snap.groups:
        out[0].group.add(groupId=g.group_id, groupName=g.name, result=1)
    return out


async def marriage_msg(ctx: GameContext, m: Marriage) -> pb.MarriageMsg:
    """4657 ``MarriageMsg`` (MarryManager.__marryInfoHandler): cônjuge e situação."""
    mate = (await characters(ctx, [m.mate_id])).get(m.mate_id)
    seen = last_seen(mate) if mate else None
    days = (ctx.clock.now() - seen).days if seen else 0
    online = ctx.online.get(m.mate_id) is not None
    own = ctx.online.get(m.character_id)
    snap = own.snapshot if own is not None else None

    def today(key: str) -> int:  # contadores do dia (MarryModel.canAccessTask/canAnswer)
        st = ev.peek(snap, key) if snap is not None else None
        return st.value if st is not None and gameday.same_day(st.updated_at, ctx.clock.now()) else 0

    grade, gp = marriage_ring.progress(m, m.character_id)
    mate_grade, _ = marriage_ring.progress(m, m.mate_id)
    return b.complete(
        pb.MarriageMsg(
            userId=m.mate_id,
            ringGrade=grade,
            ringGp=gp,
            ringGrade1=mate_grade,
            nickName=mate.nickname or "" if mate else "",
            state=m.state,
            templateId=m.spec_id,
            # speTemplateId != 0 = cerimônia reservada e alianças por trocar no voto (MarryWeddingDialogFrame 101)
            speTemplateId=int((json.loads(m.couple) if m.couple else {}).get("reserved") or 0),
            engageTime=b.fmt_time(m.since),
            # MarryInfo.marriageTime lê "YYYY-MM-DD hh:mm:ss" (desconto e botão de cerimônia nas 72 h); noivo: vazio
            marTime=b.fmt_time(m.married_at) if m.married_at else "",
            logoutDays=0 if online else days,  # divórcio grátis (op 15) com 5+ dias offline
            # felicidade (``mar_task_add_happy``): os pontos do casal (``handlers.marriage.couple``)
            happy=int((json.loads(m.couple) if m.couple else {}).get("happy", 0)),
            questCount=today("marry:tasks"),  # missões do casal feitas hoje (``marriage_task_count``)
            answerNum=today("marry:hearts"),  # jogos do coração hoje (``mar_heart_count``)
        )
    )


def item_link(templates: GameTemplates, tid: int) -> str:
    """Link de item no chat (``<a t="2" .../>``) como nos 83 oficiais (oficial_encantar #1749, 231733 #3250);
    ``skill`` = ``DefaultSkill`` (8001 no 1128274 da árvore dourada, só turco #71), 0 sem ela."""
    row = templates.get("ItemTempInfos", tid) or {}
    skill = (row.get("DefaultSkill") or "0").split(",")[0] or "0"
    return (
        f'<a t="2" id="0" name="{row.get("TemplateName", tid)}" bind="true" join="-1,-1,-1,-1" '
        f'skill="{skill},0,0,0,0" tempid="{tid}" grade="0" appSkill="0"/>'
    )


def player_link(ctx: GameContext, c: Character) -> str:
    """Link de jogador no chat (``<a t="1" .../>``), como no 83 oficial do pedido de amizade (oficial_encantar #1779:
    ``consortiaId`` é a guilda do jogador; ``grades`` vai 0)."""
    guild = ctx.guilds.of(c.id or 0)
    gid = guild[0].id if guild else 0
    return f'<a t="1" id="{c.id}" name="{c.nickname}" consortiaId="{gid}" serverName="" grades="0" />'
