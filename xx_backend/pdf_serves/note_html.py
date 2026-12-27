"""
把结构化的 note dict 拼成一段 HTML，交给 pdf_maker_weasyprint 渲染成 PDF。

为什么单独一个文件？
  crud 层管「数据从哪来、存到哪去」，这里只管「长什么样」。
  以后改模板（加样式、加目录、换配色）只动这个文件，
  动不了 crud 里的存库逻辑 —— 这就是「数据与呈现分离」在代码组织上的落点。

为什么是拼字符串而不是模板引擎（Jinja2）？
  教学项目不想再引一个依赖。note 的结构是已知的、扁平的，
  f-string + 少量循环足够。等模板复杂到难以维护时再换 Jinja2 也来得及。

注意：
  - 内容全部经过 html_escape —— 笔记内容来自大模型对用户资料的整理，
    资料/提问里完全可能带 < > & 之类字符，不转义轻则排版错乱，重则注入。
  - 样式内联在 <style> 里。WeasyPrint 渲染的是这段 HTML 自身，
    没有外部请求，也不依赖项目里的任何前端样式。
  - 中文字体明确声明 Microsoft YaHei / SimSun —— 不声明的话
    Windows 上 WeasyPrint 可能回退到不含中文的字体，PDF 里中文变方块。
"""
from html import escape


def render_note_html(note: dict) -> str:
    """把 note dict 渲染成完整 HTML 文档字符串。字段缺失时由各 _section 兜底为空。"""
    title = escape(str(note.get("title") or "学习笔记"))
    summary = escape(str(note.get("summary") or ""))
    tags = [str(t) for t in (note.get("tags") or [])]
    key_points = [kp for kp in (note.get("key_points") or []) if isinstance(kp, dict)]
    terms = [t for t in (note.get("terms") or []) if isinstance(t, dict)]
    action_items = [str(x) for x in (note.get("action_items") or [])]
    open_questions = [str(x) for x in (note.get("open_questions") or [])]
    generated_at = datetime_now()

    # importance 的三种取值各对应一枚徽章颜色：high 红 hurry / medium 橙 / low 灰
    importance_style = {"high": "ip-high", "medium": "ip-medium", "low": "ip-low"}

    tags_html = "".join(f'<span class="tag">{escape(t)}</span>' for t in tags)

    points_html = ""
    for kp in key_points:
        imp = str(kp.get("importance") or "medium")
        badge = importance_style.get(imp, "ip-medium")
        label = {"high": "重要", "medium": "", "low": "了解"}.get(imp, "")
        points_html += (
            '<div class="kp">'
            f'<div class="kp-head"><span class="kp-title">{escape(str(kp.get("title") or ""))}</span>'
            + (f'<span class="ip {badge}">{label}</span>' if label else "")
            + "</div>"
            f'<p class="kp-body">{escape(str(kp.get("content") or ""))}</p>'
            "</div>"
        )

    terms_html = ""
    for t in terms:
        terms_html += (
            '<div class="term">'
            f'<span class="term-name">{escape(str(t.get("term") or ""))}</span>'
            f'<span class="term-expl">{escape(str(t.get("explanation") or ""))}</span>'
            "</div>"
        )

    actions_html = "".join(f"<li>{escape(x)}</li>" for x in action_items)
    questions_html = "".join(f"<li>{escape(x)}</li>" for x in open_questions)

    # 空区块直接不渲染 —— 留一个空标题在 PDF 里只会显得残缺
    terms_block = (
        f'<h2>名词解释</h2><div class="terms">{terms_html}</div>' if terms_html else ""
    )
    actions_block = (
        f'<h2>接下来可以做什么</h2><ul class="list">{actions_html}</ul>' if actions_html else ""
    )
    questions_block = (
        f'<h2>还没解决的问题</h2><ul class="list">{questions_html}</ul>' if questions_html else ""
    )

    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head><meta charset="utf-8"><title>{title}</title>
<style>
  @page {{ size: A4; margin: 18mm 16mm; }}
  body {{ font-family: "Microsoft YaHei", "PingFang SC", "SimSun", sans-serif;
         color: #1c1c1c; font-size: 11pt; line-height: 1.7; }}
  h1 {{ font-size: 20pt; margin: 0 0 6px; }}
  h2 {{ font-size: 13pt; margin: 22px 0 10px; padding-bottom: 4px;
       border-bottom: 2px solid #30a83c; color: #197e25; }}
  .meta {{ color: #6b6d70; font-size: 9pt; margin-bottom: 4px; }}
  .tag {{ display: inline-block; background: #defde4; color: #197e25;
         border-radius: 4px; padding: 2px 8px; font-size: 9pt; margin-right: 6px; }}
  .summary {{ background: #f6f7f9; border-left: 3px solid #30a83c;
             padding: 10px 14px; margin: 14px 0 4px; }}
  .kp {{ margin: 12px 0; }}
  .kp-head {{ display: flex; align-items: baseline; gap: 8px; }}
  .kp-title {{ font-weight: bold; font-size: 11.5pt; }}
  .ip {{ font-size: 8pt; border-radius: 4px; padding: 1px 6px; }}
  .ip-high {{ background: #fdeaea; color: #ce1736; }}
  .ip-medium {{ background: #fdefdd; color: #b45309; }}
  .ip-low {{ background: #f0f1f3; color: #6b6d70; }}
  .kp-body {{ margin: 4px 0 0; }}
  .term {{ display: flex; gap: 10px; margin: 8px 0; }}
  .term-name {{ font-weight: bold; white-space: nowrap; color: #197e25; }}
  .term-expl {{ flex: 1; }}
  .list {{ margin: 6px 0; padding-left: 20px; }}
  .list li {{ margin: 4px 0; }}
  .foot {{ margin-top: 26px; padding-top: 8px; border-top: 1px solid #dfe1e4;
          color: #a7a9ac; font-size: 8.5pt; }}
</style></head>
<body>
  <h1>{title}</h1>
  <div class="meta">生成时间 {generated_at}</div>
  <div>{tags_html}</div>
  <div class="summary">{summary}</div>
  <h2>要点</h2>
  {points_html or '<p style="color:#6b6d70">（无）</p>'}
  {terms_block}
  {actions_block}
  {questions_block}
  <div class="foot">由 Ariadne 智能学习规划助手根据你的问答对话整理生成 · 依据你上传的资料</div>
</body></html>"""


def datetime_now() -> str:
    from datetime import datetime
    return datetime.now().strftime("%Y-%m-%d %H:%M")
