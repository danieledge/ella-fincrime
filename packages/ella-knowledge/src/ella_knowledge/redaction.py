"""Secret scan and redaction, before anything else reads the files.

Two detectors run over the original text. The built-in one is a set of patterns for the common
credential shapes and for `password = ...` style assignments. gitleaks (MIT) runs as well when
the binary is on the path; it is given the files in a private temporary directory, with no
network access needed and a minimal environment, and its report is read for positions only (it
is asked to redact its own output). The two sets of spans are merged and every span is replaced
by a typed placeholder such as `[SECRET:aws-access-key:1]`. Line counts are kept, so a citation
still points at the right line.

Values are never stored. A finding keeps path, line, rule and a salted hash prefix so the same
secret reported twice can be recognised. Nothing here contacts an issuer to check a secret.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class SecretFinding:
    path: str
    line: int
    rule: str
    digest: str  # first 16 hex of sha256(salt + value); the value itself is not kept
    source: str  # builtin | gitleaks


_PLACEHOLDER = re.compile(
    r"(?i)^(?:\$\{?\w+\}?|%\(\w+\)s|\{\{.*\}\}|<.*>|x{3,}|\*{3,}|changeme|change_me|password|"
    r"secret|example|null|none|true|false|\[SECRET:.*\]|os\.environ.*|getenv.*|env\(.*\))$"
)

_RULES: list[tuple[str, re.Pattern[str], int]] = [
    (
        "private-key",
        re.compile(
            r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)", re.S
        ),
        0,
    ),
    ("aws-access-key", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"), 0),
    (
        "aws-secret-key",
        re.compile(r"(?i)aws.{0,24}secret.{0,12}[=:]\s*['\"]?([A-Za-z0-9/+=]{40})\b"),
        1,
    ),
    ("github-token", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{30,}\b"), 0),
    ("slack-token", re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b"), 0),
    ("stripe-key", re.compile(r"\b[sr]k_(?:live|test)_[A-Za-z0-9]{16,}\b"), 0),
    ("google-api-key", re.compile(r"\bAIza[0-9A-Za-z_\-]{35}\b"), 0),
    (
        "jwt",
        re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b"),
        0,
    ),
    (
        "url-credentials",
        re.compile(r"(?i)\b[a-z][a-z0-9+.\-]*://[^\s:/@'\"]+:([^\s@'\"]{3,})@"),
        1,
    ),
    (
        "sql-password",
        re.compile(r"(?i)\b(?:identified\s+by|with\s+password|password)\s+'([^'\s]{4,})'"),
        1,
    ),
    (
        "generic-assignment",
        re.compile(
            r"(?i)\b(?:password|passwd|pwd|secret|api[_-]?key|apikey|access[_-]?key|"
            r"auth[_-]?token|access[_-]?token|client[_-]?secret|token)\w*\s*[:=]\s*"
            r"(['\"]?)([^\s'\";,)]{6,})\1"
        ),
        2,
    ),
]


def _value_ok(rule: str, value: str) -> bool:
    if _PLACEHOLDER.match(value):
        return False
    if rule == "generic-assignment":
        # An identifier or a plain word is not a secret: ask for a digit or a symbol.
        return bool(re.search(r"\d", value) or re.search(r"[^A-Za-z0-9_.\-]", value))
    return True


def _builtin_spans(text: str) -> list[tuple[int, int, str]]:
    spans: list[tuple[int, int, str]] = []
    for rule, rx, grp in _RULES:
        for m in rx.finditer(text):
            val = m.group(grp)
            if val is None or not _value_ok(rule, val):
                continue
            spans.append((m.start(grp), m.end(grp), rule))
    return spans


def run_gitleaks(
    texts: Mapping[str, str],
) -> dict[str, list[tuple[int, int, int, int, str]]] | None:
    """Positions of what gitleaks finds, per path: (start_line, start_col, end_line, end_col,
    rule), lines and columns 1-based. None when the binary is not available or fails."""
    exe = shutil.which("gitleaks")
    if exe is None or not texts:
        return None
    with tempfile.TemporaryDirectory(prefix="ella-kb-") as tmp:
        root = Path(tmp)
        os.chmod(root, 0o700)
        names: dict[str, str] = {}
        for i, (path, text) in enumerate(sorted(texts.items())):
            suffix = Path(path).suffix[:8] or ".txt"
            name = f"f{i:05d}{suffix}"
            (root / name).write_text(text, encoding="utf-8")
            names[name] = path
        report = root / "report.json"
        try:
            subprocess.run(  # noqa: S603
                [
                    exe,
                    "detect",
                    "--no-git",
                    "--source",
                    str(root),
                    "--redact",
                    "--no-banner",
                    "--exit-code",
                    "0",
                    "--report-format",
                    "json",
                    "--report-path",
                    str(report),
                    "--log-level",
                    "error",
                ],
                cwd=str(root),
                env={"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": str(root)},
                check=True,
                capture_output=True,
                timeout=120,
            )
            data = json.loads(report.read_text(encoding="utf-8") or "[]")
        except (subprocess.SubprocessError, OSError, ValueError):
            return None
    out: dict[str, list[tuple[int, int, int, int, str]]] = {}
    for f in data:
        fpath = names.get(Path(str(f.get("File", ""))).name)
        if fpath is None:
            continue
        out.setdefault(fpath, []).append(
            (
                int(f["StartLine"]), int(f["StartColumn"]), int(f["EndLine"]),
                int(f["EndColumn"]), str(f.get("RuleID", "gitleaks")),
            )
        )  # fmt: skip
    return out


def _offsets(text: str) -> list[int]:
    starts = [0]
    for m in re.finditer("\n", text):
        starts.append(m.end())
    return starts


def _gitleaks_spans(
    text: str, hits: list[tuple[int, int, int, int, str]]
) -> list[tuple[int, int, str]]:
    starts = _offsets(text)
    spans = []
    for sl, sc, el, ec, rule in hits:
        if not (1 <= sl <= len(starts) and 1 <= el <= len(starts)):
            continue
        if sl == el:
            line_start = starts[sl - 1]
            line_end = starts[sl] - 1 if sl < len(starts) else len(text)
            line = text[line_start:line_end]
            # columns are byte offsets in the file
            b = line.encode("utf-8")
            a = len(b[: max(0, sc - 1)].decode("utf-8", errors="ignore"))
            z = len(b[: max(0, ec)].decode("utf-8", errors="ignore"))
            spans.append((line_start + a, line_start + max(z, a + 1), rule))
        else:
            end = starts[el] - 1 if el < len(starts) else len(text)
            spans.append((starts[sl - 1], end, rule))
    return spans


def redact_text(
    path: str,
    text: str,
    salt: str,
    extra: list[tuple[int, int, int, int, str]] | None = None,
) -> tuple[str, list[SecretFinding]]:
    spans = _builtin_spans(text)
    sources = {s: "builtin" for s in spans}
    if extra:
        for s in _gitleaks_spans(text, extra):
            spans.append(s)
            sources[s] = "gitleaks"
    if not spans:
        return text, []
    spans.sort()
    merged: list[tuple[int, int, str, str]] = []
    for a, b, rule in spans:
        src = sources[(a, b, rule)]
        if merged and a <= merged[-1][1]:
            pa, pb, pr, ps = merged[-1]
            merged[-1] = (pa, max(pb, b), pr, ps)
        else:
            merged.append((a, b, rule, src))
    counts: dict[str, int] = {}
    findings: list[SecretFinding] = []
    out: list[str] = []
    pos = 0
    for a, b, rule, src in merged:
        counts[rule] = counts.get(rule, 0) + 1
        value = text[a:b]
        line = text.count("\n", 0, a) + 1
        digest = hashlib.sha256((salt + value).encode()).hexdigest()[:16]
        findings.append(SecretFinding(path, line, rule, digest, src))
        # keep the number of lines, so line ranges in citations stay valid
        out.append(text[pos:a])
        out.append(f"[SECRET:{rule}:{counts[rule]}]" + "\n" * value.count("\n"))
        pos = b
    out.append(text[pos:])
    return "".join(out), findings


def scan_and_redact(
    texts: Mapping[str, str], salt: str, *, use_gitleaks: bool = True
) -> tuple[dict[str, str], list[SecretFinding], str]:
    """Redact every text. The last value says which scanners ran: 'builtin' or 'builtin+gitleaks'."""
    hits = run_gitleaks(texts) if use_gitleaks else None
    out: dict[str, str] = {}
    findings: list[SecretFinding] = []
    for path, text in texts.items():
        red, fs = redact_text(path, text, salt, (hits or {}).get(path))
        out[path] = red
        findings.extend(fs)
    return out, findings, ("builtin+gitleaks" if hits is not None else "builtin")
