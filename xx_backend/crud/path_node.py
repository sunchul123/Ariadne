from collections import defaultdict

from fastapi import HTTPException
from sqlalchemy import select, update

from config.time_conf import local_now
from crud.ownership import lock_user, owned_goal, owned_node
from models.path_node import GoalStatus, PathNode
from models.schedules import Schedules
from schemas.path_node import PathNodeRes

MAX_DEPTH = 5


def apply_status(node, status, now, *, source="manual"):
    node.status = status
    node.completion_source = source if status == GoalStatus.completed else None
    if status == GoalStatus.completed:
        node.completed_at = node.completed_at or now
    else:
        node.completed_at = None


class PathTree:
    def __init__(self, nodes):
        self.nodes = {node.id: node for node in nodes}

    @classmethod
    async def load(cls, db, goal_id):
        nodes = await db.scalars(
            select(PathNode).where(PathNode.goal_id == goal_id, PathNode.archived_at.is_(None))
            .order_by(PathNode.order_index, PathNode.id)
        )
        return cls(nodes)

    def children(self, parent_id):
        return [node for node in self.nodes.values() if node.parent_id == parent_id]

    def ordered_leaves(self):
        children = defaultdict(list)
        for node in self.nodes.values():
            children[node.parent_id if node.parent_id in self.nodes else None].append(node)
        pending = list(reversed(children[None]))
        seen = set()
        while pending:
            node = pending.pop()
            if node.id in seen:
                continue
            seen.add(node.id)
            if node.id in children:
                pending.extend(reversed(children[node.id]))
            elif node.status not in {GoalStatus.completed, GoalStatus.skipped}:
                yield node

    def descendants(self, node):
        found = {node.id}
        pending = [node]
        while pending:
            current = pending.pop()
            yield current
            for child in self.children(current.id):
                if child.id not in found:
                    found.add(child.id)
                    pending.append(child)

    def set_status(self, node, status):
        now = local_now()
        for child in self.descendants(node):
            apply_status(child, status, now)
        self.recompute(node.parent_id, now)

    def recompute(self, parent_id, now=None):
        now = now or local_now()
        seen = set()
        while parent_id in self.nodes and parent_id not in seen:
            seen.add(parent_id)
            parent = self.nodes[parent_id]
            statuses = {child.status for child in self.children(parent.id)}
            if statuses == {GoalStatus.completed}:
                status = GoalStatus.completed
            elif not statuses or statuses == {GoalStatus.not_started}:
                status = GoalStatus.not_started
            elif statuses == {GoalStatus.skipped}:
                status = GoalStatus.skipped
            else:
                status = GoalStatus.in_progress
            apply_status(parent, status, now)
            parent_id = parent.parent_id

    def place(self, node, parent):
        if parent and parent.id in {child.id for child in self.descendants(node)}:
            raise HTTPException(422, "父节点不能是节点自身或其后代")
        node.parent_id = parent.id if parent else None
        self.refresh_hierarchy(node, parent)

    def refresh_hierarchy(self, node, parent):
        node.depth = parent.depth + 1 if parent else 0
        if node.depth > MAX_DEPTH:
            raise HTTPException(422, "学习路径层级过深")
        node.path = f"{parent.path}/{node.id}" if parent else f"/{node.id}"
        for child in self.children(node.id):
            self.refresh_hierarchy(child, node)

    def response(self):
        result = defaultdict(list)
        for node in self.nodes.values():
            entry = PathNodeRes.model_validate(node).model_dump()
            entry["children"] = result[node.id]
            # Legacy nodes with missing parents remain visible as roots.
            result[node.parent_id if node.parent_id in self.nodes else None].append(entry)
        return result[None]


async def get_ai_node(db, goal_id, user_id):
    await owned_goal(db, goal_id, user_id)
    return (await PathTree.load(db, goal_id)).response()


async def create_node_user(db, goal_id, data, user_id):
    await lock_user(db, user_id)
    await owned_goal(db, goal_id, user_id)
    tree = await PathTree.load(db, goal_id)
    parent = await owned_node(db, data.parent_id, user_id, goal_id) if data.parent_id is not None else None
    fields = data.model_dump(exclude={"order_index"})
    order = data.order_index
    if order is None:
        order = max((node.order_index for node in tree.children(data.parent_id)), default=0) + 1
    node = PathNode(**fields, order_index=order, goal_id=goal_id)
    db.add(node)
    await db.flush()
    tree.nodes[node.id] = node
    tree.refresh_hierarchy(node, parent)
    tree.recompute(node.parent_id)
    await db.commit()
    return PathNodeRes.model_validate(node).model_dump()


async def update_node_user(db, goal_id, node_id, data, user_id):
    await lock_user(db, user_id)
    node = await owned_node(db, node_id, user_id, goal_id)
    tree = await PathTree.load(db, node.goal_id)
    fields = data.model_dump(exclude_unset=True)
    if "parent_id" in fields and fields["parent_id"] != node.parent_id:
        parent_id = fields["parent_id"]
        parent = await owned_node(db, parent_id, user_id, node.goal_id) if parent_id is not None else None
        previous = node.parent_id
        tree.place(node, parent)
        tree.recompute(previous)
        tree.recompute(node.parent_id)
    for key in ("title", "description", "estimated_hours", "order_index"):
        if key in fields and (fields[key] is not None or key in {"description", "estimated_hours"}):
            setattr(node, key, fields[key])
    if data.status is not None:
        tree.set_status(node, data.status)
    await db.commit()
    return PathNodeRes.model_validate(node).model_dump()


async def archive_nodes(db, nodes, user_id):
    now = local_now()
    ids = []
    for node in nodes:
        node.archived_at = now
        ids.append(node.id)
    if ids:
        await db.execute(update(Schedules).where(
            Schedules.user_id == user_id, Schedules.node_id.in_(ids),
            Schedules.source == "ai_generate", Schedules.start_time >= now,
            Schedules.status == "planned",
        ).values(status="cancelled"))


async def remove_node_user(db, goal_id, node_id, user_id):
    await lock_user(db, user_id)
    node = await owned_node(db, node_id, user_id, goal_id)
    tree = await PathTree.load(db, node.goal_id)
    removed = list(tree.descendants(node))
    await archive_nodes(db, removed, user_id)
    for child in removed:
        del tree.nodes[child.id]
    tree.recompute(node.parent_id)
    await db.commit()


async def reorder_nodes(db, goal_id, user_id, ids):
    await lock_user(db, user_id)
    await owned_goal(db, goal_id, user_id)
    tree = await PathTree.load(db, goal_id)
    first = tree.nodes.get(ids[0])
    if first is None:
        raise HTTPException(404, "学习节点不存在")
    siblings = tree.children(first.parent_id)
    if len(ids) != len(siblings) or set(ids) != {node.id for node in siblings}:
        raise HTTPException(409, "同层节点已变化，请刷新后重试")
    for index, node_id in enumerate(ids, 1):
        tree.nodes[node_id].order_index = index
    await db.commit()
