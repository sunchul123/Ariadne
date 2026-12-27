"""
把长文本切成小块(chunk)。

为什么必须切？
  1. 向量模型的输入有长度上限，整本书塞不进去；
  2. 就算塞得进去，一整篇只算出一个向量，检索时「找到的」是整篇，
     相当于没检索 —— 切得足够小，命中才能精确到「这几句话和问题相关」；
  3. 后面要喂给 LLM 做参考，切片越小，拼进 prompt 的上下文越省 token。

重叠(overlap)是干什么的？
  如果严格按长度硬切，一句话很可能被从中间截断，前半句在第 1 片、后半句在第 2 片，
  两片单独看语义都不完整，检索质量就掉。
  让相邻两片共享一小段尾巴，可以保住跨界的语义。
"""

DEFAULT_MAX_CHARS = 500
DEFAULT_OVERLAP = 80


def _split_paragraphs(text: str) -> list[str]:
    """先按空行分段，段的边界天然比字符边界「干净」。"""
    parts = []
    for block in text.replace("\r\n", "\n").split("\n\n"):
        block = block.strip()
        if block:
            parts.append(block)
    return parts


def _hard_split(block: str, max_chars: int) -> list[str]:
    """单段就超长（比如 PDF 抽出来整页不分段），只能按长度硬切。"""
    return [block[i:i + max_chars] for i in range(0, len(block), max_chars)]


def split_text(text: str,
               max_chars: int = DEFAULT_MAX_CHARS,
               overlap: int = DEFAULT_OVERLAP) -> list[str]:
    """
    返回切片列表。策略：能按段落合并就合并，合不下就起新片，超长段落硬切。
    """
    if overlap >= max_chars:
        raise ValueError("overlap 必须小于 max_chars，否则会无限重叠")

    chunks: list[str] = []
    buf = ""

    for para in _split_paragraphs(text):
        if len(para) > max_chars:
            # 先把缓冲区里攒的收掉，避免和硬切片混在一起
            if buf:
                chunks.append(buf)
                buf = ""
            chunks.extend(_hard_split(para, max_chars))
            continue

        if not buf:
            buf = para
        elif len(buf) + len(para) + 1 <= max_chars:
            buf = f"{buf}\n{para}"
        else:
            chunks.append(buf)
            # 新片开头带上上一片的尾巴，保住跨界语义
            tail = buf[-overlap:] if overlap else ""
            buf = f"{tail}\n{para}" if tail else para

    if buf:
        chunks.append(buf)

    return chunks
