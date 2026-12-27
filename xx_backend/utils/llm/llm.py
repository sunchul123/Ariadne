import json
import logging
import os
from time import monotonic

from openai import AsyncOpenAI, APIStatusError
from services.providers import profiles, Provider, ToolsUnsupported

logger = logging.getLogger(__name__)


def res_json_load(response: str):
    text = (response or "").strip()
    if text.startswith("```"):
        text = text.partition("\n")[2]
        if text.endswith("```"):
            text = text[:-3]
    return json.loads(text)


async def llm_progress(user_mess, system_prompt, history=None, *, max_tokens=6000, thinking=True, tools=None):
    messages = [{"role": "system", "content": system_prompt}, *(history or []), user_mess]
    if row := profiles.get().get("chat"):
        return await Provider.saved(row).chat(messages, max_tokens, **({"tools": tools} if tools else {}))
    if not os.getenv("DEEPSEEK_API_KEY"):
        from fastapi import HTTPException
        raise HTTPException(422, "未配置对话服务，请添加对话模型或由管理员配置 DEEPSEEK_API_KEY")
    started = monotonic()
    async with AsyncOpenAI(
        api_key=os.environ.get("DEEPSEEK_API_KEY"),
        base_url=os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com"),
        timeout=100, max_retries=0,
    ) as client:
        try:
            response = await client.chat.completions.create(
                model=os.getenv("DEEPSEEK_MODEL", "deepseek-flash"), messages=messages,
                max_tokens=max_tokens, extra_body={"thinking": {"type": "enabled" if thinking else "disabled"}},
                **({"tools": tools} if tools else {}),
            )
        except APIStatusError as exc:
            if tools and exc.status_code in {400, 422, 501}:
                raise ToolsUnsupported() from exc
            raise
    usage = getattr(response, "usage", None)
    logger.info("llm_call duration_ms=%d input_tokens=%s output_tokens=%s",
                (monotonic() - started) * 1000, getattr(usage, "prompt_tokens", None),
                getattr(usage, "completion_tokens", None))
    message = response.choices[0].message
    if tools and message.tool_calls:
        return [call.model_dump() for call in message.tool_calls]
    return message.content or ""
