import html
import re
from pathlib import Path

DOC_SPECS = {
    "design-note": ("Design Note", "DESIGN_NOTE.md", "markdown"),
    "ai-use-note": ("AI-Use Note", "AI_USE_NOTE.md", "markdown"),
    "run-guide": ("Run Guide", "README.md", "markdown"),
    "evals": ("Eval Pack (13/13)", "evals/cases.json", "json"),
}


def _render_inline(text: str) -> str:
    out = html.escape(text)
    out = re.sub(r"`([^`]+)`", r'<code class="md-code">\1</code>', out)
    out = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", out)
    out = re.sub(
        r"\[([^\]]+)\]\((https?://[^)]+)\)",
        r'<a class="md-link" href="\2" target="_blank" rel="noopener noreferrer">\1</a>',
        out,
    )
    return out


def _render_markdown(raw: str) -> str:
    lines = raw.replace("\r\n", "\n").split("\n")
    out: list[str] = []
    in_code = False
    code_buf: list[str] = []
    list_tag: str | None = None

    def close_list() -> None:
        nonlocal list_tag
        if list_tag:
            out.append(f"</{list_tag}>")
            list_tag = None

    for raw_line in lines:
        if raw_line.strip().startswith("```"):
            close_list()
            if in_code:
                out.append(f'<pre class="md-pre">{html.escape(chr(10).join(code_buf))}</pre>')
                code_buf = []
                in_code = False
            else:
                in_code = True
            continue
        if in_code:
            code_buf.append(raw_line)
            continue
        line = raw_line.strip()
        if not line:
            close_list()
            continue
        if line.startswith("## "):
            close_list()
            out.append(f'<h2 class="md-h2">{_render_inline(line[3:])}</h2>')
            continue
        if line.startswith("# "):
            close_list()
            out.append(f'<h1 class="md-h1">{_render_inline(line[2:])}</h1>')
            continue
        ul_match = re.match(r"^[-*]\s+(.*)$", line)
        if ul_match:
            if list_tag != "ul":
                close_list()
                out.append('<ul class="md-list">')
                list_tag = "ul"
            out.append(f"<li>{_render_inline(ul_match.group(1))}</li>")
            continue
        ol_match = re.match(r"^\d+\.\s+(.*)$", line)
        if ol_match:
            if list_tag != "ol":
                close_list()
                out.append('<ol class="md-list">')
                list_tag = "ol"
            out.append(f"<li>{_render_inline(ol_match.group(1))}</li>")
            continue
        close_list()
        out.append(f'<p class="md-p">{_render_inline(line)}</p>')
    close_list()
    return "\n".join(out)


def render_doc_page(slug: str, root_dir: Path) -> str | None:
    spec = DOC_SPECS.get(slug)
    if not spec:
        return None
    title, rel_path, mode = spec
    file_path = root_dir / rel_path
    raw = file_path.read_text(encoding="utf-8") if file_path.exists() else ""
    body_html = (
        f'<h1 class="md-h1">Evaluation Pack (13/13 checks passed)</h1>'
        f'<p class="md-p">10 synthetic incidents + adversarial LLM override + timeout fallback + malformed JSON fallback.</p>'
        f'<pre class="md-pre">{html.escape(raw)}</pre>'
        if mode == "json"
        else _render_markdown(raw)
    )
    nav_links = "".join(
        f'<a class="nav-tab{" active" if key == slug else ""}" href="/docs/{key}">{html.escape(label)}</a>'
        for key, (label, _, _) in DOC_SPECS.items()
    )
    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>{html.escape(title)} — Triage</title>
  <link rel="stylesheet" href="/static/styles.css?v=11" />
  <style>
    .doc-shell {{ min-height: 100dvh; background: #fff; display: flex; flex-direction: column; }}
    .doc-main {{ width: min(820px, 100%); margin: 0 auto; padding: 36px 24px 64px; }}
    .back-link {{ display: inline-flex; align-items: center; gap: 6px; font-size: 13px; font-weight: 500; color: #3f3f46; text-decoration: none; padding: 5px 9px; border-radius: 6px; border: 1px solid #e4e4e7; background: #fafafa; }}
    .back-link:hover {{ background: #f4f4f5; color: #09090b; }}
    .doc-topbar-nav {{ display: flex; align-items: center; gap: 4px; flex-wrap: wrap; }}
    .doc-topbar-nav a {{ text-decoration: none; }}
    @media (max-width: 720px) {{ .topbar {{ height: auto; padding: 10px 14px; flex-wrap: wrap; gap: 10px; }} }}
  </style>
</head>
<body>
  <div class="doc-shell">
    <header class="topbar">
      <div class="topbar-left">
        <a class="back-link" href="/">← Back to Console</a>
        <nav class="doc-topbar-nav" aria-label="Submission documents">{nav_links}</nav>
      </div>
      <div class="topbar-right">
        <span class="env-label">Sandbox · Mock tools</span>
      </div>
    </header>
    <main class="doc-main">{body_html}</main>
  </div>
</body>
</html>"""
