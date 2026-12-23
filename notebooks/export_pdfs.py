"""
Converts docs/cfo_memo.md and docs/report.md into clean print-styled HTML
and renders PDFs via Microsoft Edge headless (--print-to-pdf).
Handles headings, bold/italic, inline code, links, images, bullet/numbered lists,
blockquotes, horizontal rules, and markdown tables with zero external Python packages.
"""

from pathlib import Path
import html
import re
import subprocess
import tempfile

import shutil

def find_browser() -> Path | None:
    for name in ("msedge", "microsoft-edge", "chromium", "google-chrome"):
        hit = shutil.which(name)
        if hit:
            return Path(hit)
    win_candidates = [
        Path(os.environ.get("PROGRAMFILES(X86)", "")) / "Microsoft" / "Edge" / "Application" / "msedge.exe",
        Path(os.environ.get("PROGRAMFILES", "")) / "Microsoft" / "Edge" / "Application" / "msedge.exe",
        Path(os.environ.get("PROGRAMFILES", "")) / "Google" / "Chrome" / "Application" / "chrome.exe",
    ]
    for p in win_candidates:
        if p.exists():
            return p
    return None

import os
EDGE_PATH = find_browser()

CSS = """
@page { size: A4; margin: 12mm 13mm 12mm 13mm; }
body {
  font-family: 'Segoe UI', Arial, sans-serif;
  color: #1f2937;
  font-size: 8.9pt;
  line-height: 1.33;
  margin: 0;
}
h1 { font-size: 16pt; color: #0f172a; border-bottom: 2px solid #1f6feb; padding-bottom: 4px; margin: 0 0 8px 0; }
h2 { font-size: 11.8pt; color: #1f6feb; margin: 14px 0 5px 0; border-bottom: 1px solid #e5e7eb; padding-bottom: 2px; }
h3 { font-size: 10.3pt; color: #0f172a; margin: 10px 0 4px 0; }
p { margin: 5px 0; }
ul, ol { margin: 4px 0 6px 18px; padding: 0; }
li { margin: 2px 0; }
code { background: #f3f4f6; padding: 1px 4px; border-radius: 3px; font-size: 8.8pt; font-family: Consolas, monospace; }
hr { border: none; border-top: 1px solid #d1d5db; margin: 10px 0; }
table { border-collapse: collapse; width: 100%; margin: 8px 0 10px 0; font-size: 8.4pt; }
th { background: #f1f5f9; color: #0f172a; text-align: left; font-weight: 600; border: 1px solid #cbd5e1; padding: 4px 6px; }
td { border: 1px solid #cbd5e1; padding: 4px 6px; vertical-align: top; }
tr:nth-child(even) td { background: #f8fafc; }
img { max-width: 100%; max-height: 225px; width: auto; height: auto; display: block; margin: 5px auto; border: 1px solid #e5e7eb; border-radius: 4px; }
.formula { background: #f8fafc; border-left: 3px solid #1f6feb; padding: 6px 10px; margin: 6px 0; font-family: Consolas, monospace; font-size: 9pt; }
"""


def inline_fmt(text: str, base_dir: Path) -> str:
    # Images
    def img_repl(m):
        alt, src = m.group(1), m.group(2)
        src_path = (base_dir / src).resolve()
        return f'<img alt="{html.escape(alt)}" src="{src_path.as_uri()}">'
    text = html.escape(text)
    text = re.sub(r"!\[([^\]]*)\]\(([^)]+)\)", lambda m: f'<img alt="{m.group(1)}" src="{(base_dir / m.group(2)).resolve().as_uri()}">', text)
    text = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", r'<a href="\2">\1</a>', text)
    text = re.sub(r"`([^`]+)`", r"<code>\1</code>", text)
    text = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", text)
    text = re.sub(r"\*([^*]+)\*", r"<em>\1</em>", text)
    return text


def md_to_html(md_text: str, base_dir: Path, title: str) -> str:
    lines = md_text.splitlines()
    out = []
    in_ul = in_ol = in_table = False
    table_header_done = False

    def close_lists():
        nonlocal in_ul, in_ol
        if in_ul:
            out.append("</ul>"); in_ul = False
        if in_ol:
            out.append("</ol>"); in_ol = False

    def close_table():
        nonlocal in_table, table_header_done
        if in_table:
            out.append("</tbody></table>")
            in_table = False
            table_header_done = False

    for raw in lines:
        s = raw.strip()
        if not s:
            close_lists()
            close_table()
            continue
        if s.startswith("$$") and s.endswith("$$"):
            close_lists(); close_table()
            expr = s.strip("$ ")
            expr = expr.replace("\\frac{₹2,300}{\\text{orders in that store-night}}", "₹2,300 ÷ orders in that store-night")
            expr = expr.replace("\\text{", "").replace("\\times", "×").replace("}", "").replace("{", "")
            out.append(f'<div class="formula">{html.escape(expr)}</div>')
            continue
        if s == "---":
            close_lists(); close_table()
            out.append("<hr>")
            continue
        if s.startswith("|") and s.endswith("|"):
            close_lists()
            cells = [c.strip().replace("\\|", "|") for c in re.split(r"(?<!\\)\|", s[1:-1])]
            if all(re.match(r"^:?-{2,}:?$", c) for c in cells):
                continue
            if not in_table:
                out.append("<table><thead><tr>" + "".join(f"<th>{inline_fmt(c, base_dir)}</th>" for c in cells) + "</tr></thead><tbody>")
                in_table = True
                table_header_done = True
            else:
                out.append("<tr>" + "".join(f"<td>{inline_fmt(c, base_dir)}</td>" for c in cells) + "</tr>")
            continue
        else:
            close_table()

        if s.startswith("### "):
            close_lists()
            out.append(f"<h3>{inline_fmt(s[4:], base_dir)}</h3>")
        elif s.startswith("## "):
            close_lists()
            out.append(f"<h2>{inline_fmt(s[3:], base_dir)}</h2>")
        elif s.startswith("# "):
            close_lists()
            out.append(f"<h1>{inline_fmt(s[2:], base_dir)}</h1>")
        elif s.startswith("- "):
            if in_ol:
                out.append("</ol>"); in_ol = False
            if not in_ul:
                out.append("<ul>"); in_ul = True
            out.append(f"<li>{inline_fmt(s[2:], base_dir)}</li>")
        elif re.match(r"^\d+\.\s+", s):
            if in_ul:
                out.append("</ul>"); in_ul = False
            num = int(re.match(r"^(\d+)\.", s).group(1))
            if not in_ol:
                out.append("<ol>"); in_ol = True
            out.append(f'<li value="{num}">{inline_fmt(re.sub(r"^\d+\.\s+", "", s), base_dir)}</li>')
        else:
            close_lists()
            out.append(f"<p>{inline_fmt(s, base_dir)}</p>")

    close_lists()
    close_table()
    return f"<!DOCTYPE html><html><head><meta charset='utf-8'><title>{html.escape(title)}</title><style>{CSS}</style></head><body>{''.join(out)}</body></html>"


def export_pdf(md_path: Path, pdf_path: Path) -> None:
    md_text = md_path.read_text(encoding="utf-8")
    html_str = md_to_html(md_text, md_path.parent, md_path.stem)
    with tempfile.NamedTemporaryFile("w", suffix=".html", delete=False, encoding="utf-8") as tf:
        tf.write(html_str)
        tmp_html = Path(tf.name)
    tmp_profile = Path(tempfile.mkdtemp(prefix="edge_pdf_"))
    try:
        cmd = [
            str(EDGE_PATH),
            "--headless=new",
            "--disable-gpu",
            f"--user-data-dir={tmp_profile}",
            "--no-pdf-header-footer",
            f"--print-to-pdf={pdf_path.resolve()}",
            tmp_html.resolve().as_uri(),
        ]
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=45)
        if res.returncode != 0 or not pdf_path.exists():
            raise RuntimeError(f"Edge failed ({res.returncode}): {res.stderr}")
    finally:
        tmp_html.unlink(missing_ok=True)


def main() -> None:
    memo_words = len(Path("docs/cfo_memo.md").read_text(encoding="utf-8").split())
    print(f"docs/cfo_memo.md word count: {memo_words}")
    if EDGE_PATH is None or not EDGE_PATH.exists():
        print("Headless browser (Edge/Chrome) not found — cannot export PDFs.")
        return
    for md_file, pdf_file in [
        (Path("docs/cfo_memo.md"), Path("docs/cfo_memo.pdf")),
        (Path("docs/report.md"), Path("docs/report.pdf")),
    ]:
        export_pdf(md_file, pdf_file)
        print(f"Exported {pdf_file} ({pdf_file.stat().st_size:,} bytes)")


if __name__ == "__main__":
    main()
