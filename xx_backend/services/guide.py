"""Learning goal suggestions shared by queued Web tasks and synchronous clients."""
from typing import Annotated

from pydantic import BaseModel, Field, StringConstraints

from services.interactive import UI_PROMPT, validate_ui
from services.jobs import JobInputError, finish
from utils.llm.llm import llm_progress, res_json_load


Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]


class Dialogue(BaseModel):
    turns: list[Text] = Field(min_length=1, max_length=12)
    finish: bool = False


class Suggestion(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    description: Text
    question: str = Field(default="", max_length=300)
    options: list[Text] = Field(default_factory=list, max_length=5)


async def suggest(data: Dialogue):
    prompt = ("根据交替的用户回答与引导问题，将模糊想法具体化。只输出 JSON，含 title 简明目标标题、"
              "description 当前基础与可验证成果。信息不足时另给一个 question 和 2-5 个 options。"
              "信息足够或 finish 为真就省略问题。不要编造用户经历。")
    try:
        raw = await llm_progress({"role":"user", "content":data.model_dump_json()}, prompt + UI_PROMPT,
                                 thinking=False, max_tokens=1200)
        obj = res_json_load(raw)
        result = Suggestion.model_validate(obj).model_dump()
        result["ui"] = validate_ui(obj.get("ui"))
        return result
    except ValueError as exc:
        raise JobInputError("未取得有效建议，请重试或手动填写") from exc


async def process_guide(job):
    result = await suggest(Dialogue.model_validate(job.payload))

    async def apply(_db):
        return result

    await finish(job, apply)
