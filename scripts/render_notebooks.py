"""Render example Jupyter notebooks into Zensical Markdown pages."""
from __future__ import annotations

import base64
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES_DIR = ROOT / "examples"
OUT_DOCS_DIR = ROOT / "docs" / "notebooks"
OUT_IMG_DIR = ROOT / "docs" / "img" / "notebooks"
GITHUB_BLOB_BASE = "https://github.com/samirmartins/pydaq/blob/main"

# Keep site pages free of local machine paths and em-dashes.
_PATH_SANITIZE = re.compile(r"(?:/home/[^/\s\"']+|/Users/[^/\s\"']+|[A-Z]:\\Users\\[^\\\s\"']+)")


def _clean_text(text: str) -> str:
    text = text.replace("\u2014", "-")
    return _PATH_SANITIZE.sub("~", text)


def _extract_title_and_body(md_source: str, fallback_title: str) -> tuple[str, str]:
    lines = md_source.splitlines()
    title = None
    out_lines: list[str] = []
    for line in lines:
        if title is None and re.match(r"^#\s+\S", line):
            title = re.sub(r"^#\s+", "", line).strip()
            continue
        # Demote any additional H1 headings so every rendered page keeps a single H1.
        if re.match(r"^#\s+\S", line):
            out_lines.append("#" + line)
        else:
            out_lines.append(line)
    return title or fallback_title, "\n".join(out_lines).strip()


def _make_description(title: str, rel_posix: str) -> str:
    kind = "hardware" if "/hardware/" in f"/{rel_posix}" else "offline simulation"
    desc = f"PYDAQ {kind} Jupyter notebook: {title}. Includes runnable Python code cells and output plots."
    if len(desc) > 160:
        desc = desc[:157].rstrip(" .,;:-") + "..."
    elif len(desc) < 60:
        desc = f"{desc} Ready to browse or download from GitHub."
    return desc


def _format_code(source: str) -> str:
    # Comment out Jupyter magics/shell escapes so test_python_snippets_parse compiles every block.
    lines = []
    for line in _clean_text(source).splitlines():
        stripped = line.lstrip()
        if stripped.startswith(("%", "!")):
            lines.append("# " + line)
        else:
            lines.append(line)
    return "\n".join(lines).rstrip()


def _format_text_output(text: str) -> str:
    cleaned = _clean_text(text).rstrip()
    if not cleaned:
        return ""
    # Truncate overly verbose logs to keep pages readable.
    lines = cleaned.splitlines()
    if len(lines) > 40:
        lines = lines[:35] + [f"... ({len(lines) - 35} more lines)"]
    return "```text\n" + "\n".join(lines) + "\n```"


def render_notebook(nb_path: Path) -> tuple[str, Path]:
    rel_posix = nb_path.relative_to(ROOT).as_posix()
    stem = nb_path.stem
    fallback_title = stem.replace("example_", "").replace("_", " ").title()
    nb = json.loads(nb_path.read_text(encoding="utf-8"))

    title: str | None = None
    sections: list[str] = []
    img_counter = 0

    for cell in nb.get("cells", []):
        ctype = cell.get("cell_type")
        raw = "".join(cell.get("source", []))
        if ctype == "markdown":
            cleaned = _clean_text(raw).strip()
            if not cleaned:
                continue
            if title is None and re.search(r"^#\s+\S", cleaned, re.M):
                title, body = _extract_title_and_body(cleaned, fallback_title)
                if body:
                    sections.append(body)
            else:
                # Demote any stray H1 to H2.
                cleaned = re.sub(r"^#(\s+\S)", r"##\1", cleaned, flags=re.M)
                sections.append(cleaned)
        elif ctype == "code":
            code = _format_code(raw)
            if code:
                sections.append(f"```python\n{code}\n```")
            text_chunks: list[str] = []
            for out in cell.get("outputs", []):
                otype = out.get("output_type")
                if otype == "stream":
                    text_chunks.append("".join(out.get("text", [])))
                elif otype in ("execute_result", "display_data"):
                    data = out.get("data", {})
                    if "image/png" in data:
                        img_counter += 1
                        img_name = f"{stem}_{img_counter:02d}.png"
                        img_path = OUT_IMG_DIR / img_name
                        b64 = "".join(data["image/png"]) if isinstance(data["image/png"], list) else data["image/png"]
                        img_path.write_bytes(base64.b64decode(b64))
                        sections.append(f"![Output figure {img_counter} from {fallback_title}](../img/notebooks/{img_name})")
                    elif "text/plain" in data:
                        plain = "".join(data["text/plain"])
                        if not plain.strip().startswith("<Figure "):
                            text_chunks.append(plain)
            if text_chunks:
                block = _format_text_output("".join(text_chunks))
                if block:
                    sections.append(block)

    final_title = title or fallback_title
    description = _make_description(final_title, rel_posix)
    gh_url = f"{GITHUB_BLOB_BASE}/{rel_posix}"

    kind_label = "Hardware notebook" if "/hardware/" in f"/{rel_posix}" else "Simulation notebook"
    header = (
        f"---\n"
        f"title: \"{final_title} ({kind_label})\"\n"
        f"description: \"{description}\"\n"
        f"---\n\n"
        f"# {final_title}\n\n"
        f"[View or download `.ipynb` on GitHub]({gh_url}) · [All Jupyter notebooks](../jupyter_notebooks.md)\n"
    )
    body = "\n\n".join(sections).strip()
    out_md = OUT_DOCS_DIR / f"{stem}.md"
    out_md.write_text(f"{header}\n{body}\n", encoding="utf-8")
    return final_title, out_md


def main() -> None:
    OUT_DOCS_DIR.mkdir(parents=True, exist_ok=True)
    OUT_IMG_DIR.mkdir(parents=True, exist_ok=True)
    for old in OUT_IMG_DIR.glob("*.png"):
        old.unlink()
    notebooks = sorted(EXAMPLES_DIR.rglob("*.ipynb"))
    for nb_path in notebooks:
        title, out_md = render_notebook(nb_path)
        print(f"OK {out_md.relative_to(ROOT)} -> {title}")
    print(f"Rendered {len(notebooks)} notebooks.")


if __name__ == "__main__":
    main()
