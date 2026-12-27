"""Provider-independent, non-executable study controls."""
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, TypeAdapter, ValidationError, model_validator
from utils.llm.llm import res_json_load


UI_PROMPT = """
可主动在 JSON 顶层加入 ui 数组。根据学习内容选择有帮助的组件，正文使用 Markdown。
{"type":"quiz","title":"哪一项正确？","options":["选项一","选项二"],"answer":0,"hint":"不泄露答案的提示","explanation":"为什么正确"}（2至6项，答案从0编号）
{"type":"practice","title":"简答或计算题","hint":"思路","explanation":"参考答案与步骤"}
{"type":"flashcard","title":"回忆题","back":"答案"}
{"type":"checklist","title":"练习","items":["任务一","任务二"]}
{"type":"followup","items":["能给一个例子吗？","和上一节有什么联系？"]}
{"type":"diagram","title":"请求流程","source":"flowchart TD\\n A[浏览器] -->|HTTP| B[服务器]"}
"""

CHAT_UI = UI_PROMPT + """
出题、模拟考试、摸底和自测默认直接提供可作答的 ui，每题一项，按用户要求给足题数，最多30题。
优先 quiz，简答和编程用 practice。题干给出完整条件，不能只列考点。题干和解析可用 Markdown 行内代码、代码块和公式。
answer 只写简短引导与必要引用，不在正文复述题目或泄露答案。用户只想要纯文本或讲解时尊重要求。
解释流程、层级、系统架构或协议交互时，可主动在 answer 对应段落间插入 mermaid 围栏代码块，或用 diagram。
要求图解时必须画图。图用 flowchart TD/LR 或 sequenceDiagram，简短中文标签，不含外部资源、样式或脚本。
普通回答排版用 Markdown 标题、分段、列表和表格，代码注明语言。不要用代码块包裹整篇正文。
"""
REPLY_PROMPT = '\n只输出 JSON 对象，answer 字段为回答并保留引用编号。' + CHAT_UI
Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Body = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=900)]


class Widget(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Practice(Widget):
    type: Literal["practice"]
    title: Body
    hint: Label | None = None
    explanation: Body


class Diagram(Widget):
    type: Literal["diagram"]
    title: Label
    source: str = Field(min_length=8, max_length=6000)


class Quiz(Widget):
    type: Literal["quiz"]
    title: Body
    hint: Label | None = None
    options: list[Label] = Field(min_length=2, max_length=6)
    answer: int = Field(ge=0)
    explanation: Body

    @model_validator(mode="after")
    def check_options(self):
        if self.answer >= len(self.options) or len(set(self.options)) != len(self.options):
            raise ValueError("选项或答案无效")
        return self


class Flashcard(Widget):
    type: Literal["flashcard"]
    title: Label
    back: Body


class Checklist(Widget):
    type: Literal["checklist"]
    title: Label
    items: list[Label] = Field(min_length=1, max_length=8)


class Followup(Widget):
    type: Literal["followup"]
    items: list[Label] = Field(min_length=1, max_length=3)


_widget = TypeAdapter(Annotated[Quiz | Practice | Diagram | Flashcard | Checklist | Followup, Field(discriminator="type")])


def validate_ui(raw):
    cards = []
    questions = extras = 0
    for item in raw[:40] if isinstance(raw, list) else []:
        try:
            card = _widget.validate_python(item).model_dump(exclude_none=True)
        except ValidationError:
            continue
        if card["type"] in ("quiz", "practice"):
            if questions >= 30:
                continue
            questions += 1
        else:
            if extras >= 2:
                continue
            extras += 1
        cards.append(card)
    return cards


def unpack_answer(raw):
    try:
        obj = res_json_load(raw)
    except ValueError:
        return raw.strip(), []
    if isinstance(obj, dict):
        cards = validate_ui(obj.get("ui"))
        if isinstance(obj.get("answer"), str):
            return obj["answer"].strip(), cards
        if cards:
            return "", cards
    return raw.strip(), []
