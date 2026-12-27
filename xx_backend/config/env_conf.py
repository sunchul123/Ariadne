"""
运行配置的统一读取入口：环境变量优先，本地 secrets.py 兜底。

为什么需要这个文件？
  本地开发时，敏感配置放在 config/secrets.py（被 .gitignore 排除），一切正常。
  但部署到云上（Koyeb 等）时：
    1. 镜像从 Git 构建，secrets.py 根本不在镜像里；
    2. 容器平台的通用做法是「配置 = 环境变量」，在控制台/部署配置里填，
       这样同一个镜像不改一行代码就能部署到测试/生产，密钥也永远不进镜像。
  所以所有配置都走这里：环境变量有值就用它（云端路径），
  没有就退回 secrets.py（本地路径），两边都没有才报错并告诉你差哪一项。
"""
import os

try:
    # 本地开发才有这个文件（.gitignore 排除）；云上镜像里没有，静默降级到环境变量
    from config import secrets as _secrets
except ImportError:
    _secrets = None


def get_setting(env_key: str, attr_name: str, required: bool = True):
    """
    读一项配置：环境变量 env_key 优先，其次 secrets.py 里的 attr_name。

    required=False 时两处都没有就返回 None（调用方自己兜底），
    required=True（默认）时两处都没有直接抛错 —— 配置缺失要「尽早且大声地失败」，
    拖到第一次连数据库/签 token 时才炸，排查成本高得多。
    """
    val = os.environ.get(env_key)
    if val:
        return val
    if _secrets is not None and hasattr(_secrets, attr_name):
        return getattr(_secrets, attr_name)
    if required:
        raise RuntimeError(
            f"缺少配置 {env_key}：环境变量和 config/secrets.py 的 {attr_name} 都没有。\n"
            f"  云端：在 Koyeb 控制台 → Environment Variables 里添加 {env_key}；\n"
            f"  本地：Copy-Item config\\secrets.example.py config\\secrets.py 后填值。"
        )
    return None
