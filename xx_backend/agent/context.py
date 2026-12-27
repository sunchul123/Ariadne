"""Account-scoped reusable coaching context. Only selected resources enter a turn."""
from datetime import timedelta

from fastapi import HTTPException
from sqlalchemy import select, func

from config.time_conf import local_now
from models.agent import Assessment, CoachingProfile, Skill, Workspace, Passage
from models.path_node import PathNode

BUILTINS = {
    "daily": ("今日", "担任学习执行教练。先核对当地日期、可用时段、已有日程、临期任务和到期复习，区分已安排与实际完成。结合目标依赖、精力和阻塞点排序，明确今天最值得先做的事。给出可立即开始的动作、所需资料和可观察的验收依据，时间不足时指出可推迟项及影响。信息缺失时说明假设，不虚构进度。"),
    "exam": ("冲刺", "以考试目标为约束进行备考诊断。对照已提供的大纲、考试时间、题型权重和近期作答证据，标明尚未验证的范围。按提分价值、先修依赖与遗忘风险安排查漏、限时演练和错因回访，为休息与意外留余地。解释取舍，说明怎样依据模拟表现调整节奏。缺少关键考试信息时先澄清，不臆造考情。"),
    "reading": ("精读", "作为学科阅读导师，先明确阅读问题并检索对应原文。沿作者论证顺序辨析核心术语、前提、证据、推理和适用边界，在关键结论旁标明实际文件名及片段位置。区分原文、推断与补充示例，用反例或迁移问题检验理解。遇到来源冲突并列说明，检索不足时指出缺口，绝不编造引用。"),
    "review": ("纠错", "以形成性评价为主。根据错题、用户选择和正确依据，区分概念混淆、条件遗漏、推理跳步和计算失误；证据不足时先诊断。针对错误机制设计改变情境但保留考点的练习，干扰项对应具体误区。适合自动判分时使用 quiz，确保答案唯一，解析说明纠错依据，正文不提前揭示答案。根据反馈调整难度与复习时机。"),
    "weekly": ("复盘", "以学习分析师视角核对本周计划、完成记录与测评证据，明确统计区间。区分投入、任务完成和独立掌握，缺失记录标为未知。分析计划偏差、反复出错的概念及阻塞原因，避免把推测当事实。结合下周可用时间和目标期限提出保留、调整或暂停的事项，给出可检验的改进信号，改动日程前请用户确认。"),
}


async def owned(db, model, uid, key):
    row = await db.scalar(select(model).where(model.user_id == uid, model.id == key))
    if not row:
        raise HTTPException(404, "所选内容不存在，请刷新")
    return row


async def memory(db, uid):
    profile = await db.get(CoachingProfile, uid)
    recent = (select(Assessment.id, func.row_number().over(
        partition_by=(Assessment.node_id, Assessment.topic),
        order_by=(Assessment.created_at.desc(), Assessment.id.desc())).label("n"))
        .where(Assessment.user_id == uid).subquery())
    rows = (await db.scalars(select(Assessment).join(recent, recent.c.id == Assessment.id)
        .outerjoin(PathNode, Assessment.node_id == PathNode.id)
        .where(recent.c.n == 1, PathNode.archived_at.is_(None))
        .order_by(Assessment.review_on, Assessment.created_at.desc()).limit(50))).all()
    return {"enabled": profile.enabled if profile else True, "bio": profile.bio if profile else "",
            "reviews": [summary(r) for r in rows]}


def summary(row):
    return dict(id=row.id, node_id=row.node_id, topic=row.topic, correct=row.correct, total=row.total,
                mistakes=row.mistakes, review_on=str(row.review_on), due=row.review_on <= local_now().date(),
                level="待巩固" if row.streak == 0 else "已掌握" if row.streak >= 3 else "巩固中")


async def grade(db, uid, data, messages):
    receipt = next((m["receipt"] for m in messages if m.get("role") == "assistant"
                    and (m.get("receipt") or {}).get("deck") == str(data.deck)), None)
    if not receipt:
        raise HTTPException(404, "练习不存在")
    existing = await db.get(Assessment, str(data.deck))
    if existing and existing.user_id == uid:
        return summary(existing)
    cards = [c for c in receipt["ui"] if c["type"] in ("quiz", "practice")]
    if len(cards) != len(data.answers):
        raise HTTPException(422, "题目数量不匹配")
    mistakes, total = [], 0
    for card, choice in zip(cards, data.answers):
        if card["type"] != "quiz" or not isinstance(card.get("answer"), int):
            continue
        if type(choice) is not int or not 0 <= choice < len(card["options"]):
            raise HTTPException(422, "请完成所有单选题")
        total += 1
        if choice != card["answer"]:
            mistakes.append({"title": card["title"], "choice": card["options"][choice],
                             "answer": card["options"][card["answer"]]})
    if not total:
        raise HTTPException(422, "没有可自动判分的单选题")
    node_id, topic = receipt.get("study_node"), receipt["topic"]
    if node_id:
        from crud.ownership import owned_node
        await owned_node(db, node_id, uid)
    last = await db.scalar(select(Assessment).where(Assessment.user_id == uid,
        Assessment.node_id == node_id, Assessment.topic == topic)
        .order_by(Assessment.created_at.desc(), Assessment.id.desc()).limit(1))
    today = local_now().date()
    # Extra practice before the due date neither advances mastery nor defers review.
    early = last and last.streak and last.review_on > today and not mistakes
    streak = 0 if mistakes else (last.streak if last else 0) + int(not early)
    review_on = last.review_on if early else today + timedelta(days=(1, 2, 4, 7, 14, 30)[min(streak, 5)])
    row = Assessment(id=str(data.deck), user_id=uid, node_id=node_id, topic=topic, total=total,
                     correct=total-len(mistakes), mistakes=mistakes, streak=streak,
                     review_on=review_on)
    db.add(row)
    await db.flush()
    return summary(row)


async def resources(db, uid):
    spaces = (await db.execute(select(Workspace, func.count(func.distinct(Passage.filename)))
        .outerjoin(Passage).where(Workspace.user_id == uid).group_by(Workspace.id).order_by(Workspace.name))).all()
    skills = await db.scalars(select(Skill).where(Skill.user_id == uid).order_by(Skill.name))
    return {"spaces": [dict(id=w.id, name=w.name, version=w.version, goal_id=w.goal_id, files=count)
                       for w, count in spaces],
            "skills": [dict(id=k, name=v[0], instructions=v[1], builtin=True) for k, v in BUILTINS.items()]
                      + [dict(id=s.id, name=s.name, instructions=s.instructions) for s in skills]}


async def select_context(db, uid, data):
    result = {}
    if data.review_id:
        review = await owned(db, Assessment, uid, str(data.review_id))
        if review.node_id != data.node_id:
            raise HTTPException(422, "复习记录与所选知识点不匹配")
        result["review"] = dict(summary(review), mistakes=review.mistakes[:3])
    if data.workspace_id:
        space = await owned(db, Workspace, uid, str(data.workspace_id))
        from agent.workspaces import scope
        result["workspace"] = await scope(db, space)
    if data.skill:
        if data.skill in BUILTINS:
            name, instructions = BUILTINS[data.skill]
        else:
            skill = await owned(db, Skill, uid, data.skill)
            name, instructions = skill.name, skill.instructions
        result["skill"] = dict(id=data.skill, name=name, instructions=instructions)
    if data.mcp:
        from agent.mcp import selected
        result["mcp"] = selected(uid, data.mcp)
    return result
