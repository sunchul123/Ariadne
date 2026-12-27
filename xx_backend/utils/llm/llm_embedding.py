import logging
import os
from time import monotonic

from openai import AsyncOpenAI
from services.providers import profiles, Provider

logger = logging.getLogger(__name__)
BATCH_SIZE = 10
EMBEDDING_DIM = 1024


async def embed_texts(texts):
    if not texts:
        return []
    vectors = []
    if row := profiles.get().get("embedding"):
        provider = Provider.saved(row)
        for start in range(0, len(texts), BATCH_SIZE):
            vectors.extend(await provider.embed(texts[start:start + BATCH_SIZE]))
        return vectors
    if not os.getenv("QWEN_API_KEY"):
        from fastapi import HTTPException
        raise HTTPException(422, "未配置向量服务，请在设置中添加向量模型或由管理员配置 QWEN_API_KEY")
    started = monotonic()
    async with AsyncOpenAI(
        api_key=os.environ.get("QWEN_API_KEY"),
        base_url="https://dashscope.aliyuncs.com/compatible-mode/v1", timeout=30, max_retries=0,
    ) as client:
        for start in range(0, len(texts), BATCH_SIZE):
            batch = texts[start:start + BATCH_SIZE]
            response = await client.embeddings.create(
                model="text-embedding-v4", input=batch, dimensions=EMBEDDING_DIM,
            )
            ordered = sorted(response.data, key=lambda item: item.index)
            if [item.index for item in ordered] != list(range(len(batch))) or any(
                len(item.embedding) != EMBEDDING_DIM for item in ordered
            ):
                raise ValueError("向量服务返回的数据不完整")
            vectors.extend(item.embedding for item in ordered)
    logger.info("embedding_call duration_ms=%d texts=%d", (monotonic() - started) * 1000, len(texts))
    return vectors
