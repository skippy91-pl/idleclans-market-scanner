"""Validate documentation banners, index coverage, and relative links."""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path
from urllib.parse import unquote, urlsplit

STATUS_RE = re.compile(
    r"^>\s*\*\*Status:\*\*\s*(?:AKTUALNY|HISTORYCZNY|ZASTĄPIONY)\s*$",
    re.MULTILINE,
)
DATE_RE = re.compile(
    r"^>\s*\*\*Ostatnia merytoryczna zmiana:\*\*\s+\d{4}-\d{2}-\d{2}\s*$",
    re.MULTILINE,
)
FENCED_CODE_RE = re.compile(
    r"(?ms)^[ \t]{0,3}(\x60{3,}|~{3,})[^\n]*\n.*?^[ \t]{0,3}\1[ \t]*$"
)
INLINE_CODE_RE = re.compile(r"(?<!\x60)\x60+[^\x60\n]*\x60+(?!\x60)")
INLINE_LINK_RE = re.compile(
    r"!?\\[[^\\]]*\\]\\(\\s*(<[^>\\n]*>|(?:\\\\.|[^()\\s]|\\([^()\\n]*\\))*)",
    re.MULTILINE,
)
REFERENCE_LINK_RE = re.compile(
    r"^[ \\t]{0,3}\\[[^\\]]+\\]:[ \\t]*(<[^>\\n]+>|\\S+)", re.MULTILINE
)
HTML_LINK_RE = re.compile(r"\\b(?:href|src)=[\\\"']([^\\\"']+)[\\\"']", re.IGNORECASE)


def _strip_code(text: str) -> str:
    text = FENCED_CODE_RE.sub("", text)
    return INLINE_CODE_RE.sub("", text)


def extract_link_targets(text: str) -> list[str]:
    """Return Markdown and HTML link destinations outside code examples."""
    source = _strip_code(text)
    targets: list[str] = []
    for match in INLINE_LINK_RE.finditer(source):
        target = match.group(1).strip()
        targets.append(
            target[1:-1] if target.startswith("<") and target.endswith(">") else target
        )
    for match in REFERENCE_LINK_RE.finditer(source):
        target = match.group(1).strip()
        targets.append(
            target[1:-1] if target.startswith("<") and target.endswith(">") else target
        )
    targets.extend(HTML_LINK_RE.findall(source))
    return targets


def _relative_target(source: Path, target: str) -> Path | None:
    """Resolve a local relative target; return None for non-relative URLs."""
    target = target.strip().replace("\\\\ ", " ")
    if not target or target.startswith("#") or target.startswith("/"):
        return None
    try:
        parsed = urlsplit(target)
    except ValueError:
        return None
    if parsed.scheme or parsed.netloc or not parsed.path:
        return None
    return (source.parent / unquote(parsed.path)).resolve()


def validate_docs(root: Path) -> tuple[list[str], int, int]:
    """Return diagnostics, docs Markdown count, and relative-link count."""
    root = root.resolve()
    docs_dir = root / "docs"
    index_path = docs_dir / "INDEX.md"
    errors: list[str] = []
    if not docs_dir.is_dir():
        return ["docs/: directory does not exist"], 0, 0

    docs_markdown_files = sorted(
        path for path in docs_dir.rglob("*.md") if path.is_file()
    )
    excluded_directories = {".git", ".venv", "node_modules", "__pycache__"}
    repository_markdown_files = sorted(
        path
        for path in root.rglob("*.md")
        if path.is_file()
        and not any(part in excluded_directories for part in path.relative_to(root).parts)
    )
    if not index_path.is_file():
        errors.append("docs/INDEX.md: required index does not exist")

    for path in docs_markdown_files:
        try:
            content = path.read_text(encoding="utf-8")
        except (OSError, UnicodeError) as exc:
            errors.append(f"{path.relative_to(root)}: cannot read UTF-8 content ({exc})")
            continue
        relative = path.relative_to(root).as_posix()
        first_lines = "\n".join(content.splitlines()[:10])
        if not STATUS_RE.search(first_lines):
            errors.append(f"{relative}: missing or invalid Status banner in first 10 lines")
        if not DATE_RE.search(first_lines):
            errors.append(
                f"{relative}: missing Ostatnia merytoryczna zmiana date banner in first 10 lines"
            )

    relative_link_count = 0
    for path in repository_markdown_files:
        try:
            content = path.read_text(encoding="utf-8")
        except (OSError, UnicodeError) as exc:
            errors.append(f"{path.relative_to(root)}: cannot read Markdown ({exc})")
            continue
        for target in extract_link_targets(content):
            resolved = _relative_target(path, target)
            if resolved is None:
                continue
            relative_link_count += 1
            try:
                resolved.relative_to(root)
            except ValueError:
                errors.append(
                    f"{path.relative_to(root)}: relative link escapes repository: {target}"
                )
                continue
            if not resolved.exists():
                errors.append(
                    f"{path.relative_to(root)}: broken relative link '{target}'"
                )

    if index_path.is_file():
        try:
            index_content = index_path.read_text(encoding="utf-8")
        except (OSError, UnicodeError) as exc:
            errors.append(f"docs/INDEX.md: cannot read UTF-8 content ({exc})")
        else:
            indexed: set[Path] = set()
            for target in extract_link_targets(index_content):
                resolved = _relative_target(index_path, target)
                if resolved is None:
                    continue
                try:
                    resolved.relative_to(docs_dir.resolve())
                except ValueError:
                    continue
                if resolved.suffix.lower() == ".md":
                    indexed.add(resolved)
            for path in docs_markdown_files:
                if path == index_path:
                    continue
                if path.resolve() not in indexed:
                    errors.append(
                        f"docs/INDEX.md: missing index entry for {path.relative_to(root).as_posix()}"
                    )

    return errors, len(docs_markdown_files), relative_link_count


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--root",
        type=Path,
        default=Path(__file__).resolve().parents[1],
        help="repository root (defaults to the parent of tools/)",
    )
    args = parser.parse_args(argv)
    errors, document_count, link_count = validate_docs(args.root)
    if errors:
        for error in errors:
            print(f"ERROR: {error}", file=sys.stderr)
        print(
            f"FAILED: {len(errors)} issue(s); checked {document_count} Markdown file(s) "
            f"and {link_count} relative link(s).",
            file=sys.stderr,
        )
        return 1
    print(
        f"OK: checked {document_count} docs Markdown file(s), banners, INDEX coverage, "
        f"and {link_count} relative link(s) across repository Markdown."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
