# Ariadne · AI 学习规划助手

[下载最新 Windows x64 版本](https://github.com/sunchul123/Ariadne/releases/latest)

在发布页的 **Assets** 中任选一种下载方式。

| 文件 | 使用方法 |
| --- | --- |
| `Ariadne-Setup.exe` | 双击安装，按提示启动应用。 |
| `Ariadne-Portable.zip` | 选择“全部提取”，打开解压后的文件夹，双击 `Ariadne.exe`。 |

首次打开时注册本机账户，在“配置模型”中添加并启用对话模型。知识库检索还需要向量模型。使用云端模型时，对话和相关资料会发送给所选服务。

## 从仓库运行

Windows x64 需安装 Python 3.14、Node.js 22 和 GTK3 Runtime，并将 GTK3 的 bin 目录加入 PATH。在仓库根目录执行以下命令。界面资源已编译好。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
npm install --prefix electron
npm start --prefix electron
```

从仓库启动与安装版默认使用同一个本机数据目录。切换前请先退出已运行的版本。

## 升级与备份

退出应用后备份整个 `%APPDATA%\Lumina Agent` 目录。若已启用便携存储，请备份程序旁的 `LocalProfile`，并在启动新版前将它完整复制到新版程序旁，保留 `master.key`。
