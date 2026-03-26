"""System prompt builder + ChallengeMeta."""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

logger = logging.getLogger(__name__)

from backend.tools.core import IMAGE_EXTS_FOR_VISION as IMAGE_EXTS


@dataclass
class ChallengeMeta:
    name: str = "Unknown"
    category: str = ""
    value: int = 0
    description: str = ""
    tags: list[str] = field(default_factory=list)
    connection_info: str = ""
    hints: list[dict[str, Any]] = field(default_factory=list)
    solves: int = 0

    @classmethod
    def from_yaml(cls, path: str | Path) -> ChallengeMeta:
        with open(path) as f:
            data = yaml.safe_load(f) or {}
        return cls(
            name=data.get("name", "Unknown"),
            category=data.get("category", ""),
            value=data.get("value", 0),
            description=data.get("description", ""),
            tags=data.get("tags", []),
            connection_info=data.get("connection_info", ""),
            hints=data.get("hints", []),
            solves=data.get("solves", 0),
        )


def list_distfiles(challenge_dir: str) -> list[str]:
    dist = Path(challenge_dir) / "distfiles"
    if not dist.exists():
        return []
    return sorted(f.name for f in dist.iterdir() if f.is_file())


# ---------------------------------------------------------------------------
# README.md → metadata.yml
# ---------------------------------------------------------------------------

_KV_RE = re.compile(
    r"^\*{0,2}(category|points?|value|tags?|connection(?:\s*info)?|flag\s*format)\*{0,2}"
    r"\s*:?\s*(.+)",
    re.IGNORECASE,
)


def readme_to_metadata(readme_path: Path, folder_name: str) -> dict:
    """Parse a README.md and return a metadata dict compatible with ChallengeMeta."""
    text = readme_path.read_text(errors="replace")
    lines = text.splitlines()

    # Name: first "# Heading", fallback to folder name
    name = folder_name
    for line in lines:
        s = line.strip()
        if s.startswith("# "):
            name = s[2:].strip()
            break

    category = ""
    value = 0
    connection_info = ""
    tags: list[str] = []

    for line in lines:
        m = _KV_RE.match(line.strip())
        if not m:
            continue
        key = m.group(1).lower().strip()
        val = m.group(2).strip().strip("*").strip("`").strip()
        if "category" in key:
            category = val
        elif "point" in key or key == "value":
            try:
                value = int(re.sub(r"[^\d]", "", val) or "0")
            except ValueError:
                pass
        elif "tag" in key:
            tags = [t.strip() for t in re.split(r"[,/|]", val) if t.strip()]
        elif "connection" in key:
            connection_info = val

    # Fallback: scan for bare `nc host port` or a URL
    if not connection_info:
        for line in lines:
            s = line.strip().strip("`")
            if re.match(r"nc\s+\S+\s+\d+", s):
                connection_info = s
                break
            m2 = re.search(r"https?://\S+", s)
            if m2:
                connection_info = m2.group(0).rstrip(")")
                break

    return {
        "name": name,
        "category": category,
        "description": text.strip(),
        "value": value,
        "connection_info": connection_info,
        "tags": tags,
        "solves": 0,
    }


def generate_metadata_if_missing(challenge_dir: Path) -> bool:
    """Generate metadata.yml from README.md when metadata.yml is absent.

    Returns True if a new metadata.yml was written, False otherwise.
    """
    meta_path = challenge_dir / "metadata.yml"
    if meta_path.exists():
        return False

    # Accept README.md case-insensitively
    readme_path: Path | None = None
    for p in challenge_dir.iterdir():
        if p.is_file() and p.name.lower() == "readme.md":
            readme_path = p
            break

    if readme_path is None:
        return False

    meta = readme_to_metadata(readme_path, challenge_dir.name)
    meta_path.write_text(
        yaml.dump(meta, allow_unicode=True, default_flow_style=False, sort_keys=False)
    )
    logger.info("Generated metadata.yml for '%s' from README.md", meta["name"])
    return True


def _rewrite_connection_info(conn: str) -> str:
    """Replace localhost/127.0.0.1 with the container-to-host gateway hostname."""
    if not conn:
        return conn
    from backend.sandbox import get_host_gateway
    host = get_host_gateway()
    conn = re.sub(r"\blocalhost\b", host, conn)
    conn = re.sub(r"\b127\.0\.0\.1\b", host, conn)
    return conn


def build_prompt(
    meta: ChallengeMeta,
    distfile_names: list[str],
    container_arch: str = "unknown",
    has_named_tools: bool = True,
) -> str:
    """Build the system prompt.

    has_named_tools: True for Pydantic AI solver (has view_image, webhook_create, etc.
    as discrete tools). False for Claude SDK (bash-only — model should use
    steghide/exiftool/curl instead). Codex has named dynamic tools so uses True.
    """
    conn_info = _rewrite_connection_info(meta.connection_info.strip())

    lines: list[str] = [
        "You are an expert CTF solver. Find the real flag for the challenge below.",
        "",
    ]

    if conn_info:
        lines += [
            "> **FIRST ACTION REQUIRED**: Your very first tool call MUST connect to the service.",
            f"> Run: `{conn_info}` (use a heredoc or pwntools script as shown below).",
            "> Do NOT explore the sandbox filesystem first. The flag is on the service, not in the container.",
            "",
        ]

    lines += [
        "## Challenge",
        f"**Name**    : {meta.name}",
        f"**Category**: {meta.category or 'Unknown'}",
        f"**Points**  : {meta.value or '?'}",
        f"**Arch**    : {container_arch}",
    ]
    if meta.tags:
        lines.append(f"**Tags**    : {', '.join(meta.tags)}")
    lines += ["", "## Description", meta.description or "_No description provided._", ""]

    if conn_info:
        if re.match(r"^https?://", conn_info):
            hint = "This is a **web service**. Use `bash` with `curl`/`python3 requests`, or use `web_fetch`."
        elif conn_info.startswith("nc "):
            hint = (
                "This is a **TCP service**. Each `bash` call is a fresh process — "
                "use a heredoc to send multiple lines in one shot:\n"
                "```\n"
                f"{conn_info} <<'EOF'\ncommand1\ncommand2\nEOF\n"
                "```\n"
                "Or write a Python `socket` / `pwntools` script for stateful interaction."
            )
        else:
            hint = "Connect using the details above."
        lines += ["## Service Connection", "```", conn_info, "```", hint, ""]

    if distfile_names:
        lines.append("## Attached Files")
        for name in distfile_names:
            ext = Path(name).suffix.lower()
            is_img = ext in IMAGE_EXTS
            if is_img and has_named_tools:
                suffix = "  <- **IMAGE: call `view_image` immediately** (fix magic bytes first if corrupt)"
            elif is_img:
                suffix = "  <- **IMAGE: use `exiftool`, `steghide`, `zsteg`, `strings` via bash**"
            else:
                suffix = ""
            lines.append(f"- `/challenge/distfiles/{name}`{suffix}")
        lines.append("")

    visible_hints = [h for h in meta.hints if h.get("content")]
    if visible_hints:
        lines.append("## Hints")
        for h in visible_hints:
            lines.append(f"- {h['content']}")
        lines.append("")

    # pyghidra is always installed in the sandbox — show for RE/pwn/misc categories
    # or when distfiles contain binaries (non-text files)
    cat_lower = (meta.category or "").lower()
    if cat_lower in ("reverse", "reversing", "re", "pwn", "binary", "misc", ""):
        lines += [
            "## Binary Analysis",
            "**pyghidra** is installed for decompilation. Use it via bash:",
            "```python",
            "import pyghidra",
            "with pyghidra.open_program('/challenge/distfiles/binary') as flat_api:",
            "    listing = flat_api.currentProgram.getListing()",
            "    # Iterate functions, decompile, etc.",
            "```",
            "Also available: radare2 (`r2`), gdb, angr, capstone.",
            "",
        ]

    if has_named_tools:
        image_hint = "**Images: call `view_image` FIRST, before any other analysis.**"
        web_hint = "Web: fuzz params, check JS source, cookies, robots.txt. For XSS/SSRF: use `webhook_create`."
        submit_hint = "**Verify every candidate with `submit_flag`** before reporting."
    else:
        image_hint = "**Images: use `exiftool`, `steghide`, `zsteg`, `strings`, `xxd` via bash.**"
        web_hint = "Web: fuzz params, check JS source, cookies, robots.txt. For XSS/SSRF: use `curl` to webhook.site."
        submit_hint = "**Verify every candidate with `submit_flag '<flag>'`** (bash command) before reporting."

    lines += [
        "",
        "## Instructions",
        "**Use tools immediately. Do not describe — execute.**",
        "",
        "1. " + ("Connect to the service now." if conn_info else "Inspect distfiles now."),
        "2. Keep using tools until you have the flag.",
        "3. **Be creative and thorough** — try the obvious path, then explore further:",
        "   - Hidden files, env vars, backup files, HTTP headers, error messages, timing, encoding tricks.",
        f"   - {image_hint}",
        f"   - {web_hint}",
        (
            "   - Crypto: identify algorithm, weak keys, nonce reuse, padding oracles. "
            "For RSA: use `RsaCtfTool`, sage ECM, or `cado-nfs`."
        ),
        "   - Pwn: `stty raw -echo` before launching vulnerable binaries over nc.",
        '4. **Ignore placeholder flags** — `CTF{flag}`, `CTF{placeholder}` are not real flags.',
        f"5. {submit_hint}",
        "6. Once CORRECT: output `FLAG: <value>` on its own line.",
        "7. Do not guess. Do not ask. Cover maximum surface area.",
    ]

    return "\n".join(lines)
