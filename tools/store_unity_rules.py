"""Submission rules of store:unity:check, each with its source, and the overrides for them.

Usage: from store_unity_rules import Rules, load_rules

"Validator" is Unity's package com.unity.asset-store-tools 12.0.0 (released 2025-01-13), whose
checks implement the guidelines
(https://assetstore.unity.com/publishing/submission-guidelines). Unity changes them: override
through [store.unity] in crepidoma.toml or the command line.
"""

import re
from dataclasses import dataclass

from store_common import StoreError

# Validator "Check Package Size": not more than 6 GB.
MAX_BYTES = 6 * 1024**3
# Validator "CheckPathLengths": a path below Assets/ or Packages/<name>/ must be shorter than this.
MAX_PATH = 140
# Validator AssetUtilityService: Executable, JavaScript, JPG and SpeedTree lists (2025-01-13).
# .gz is from its "Check Compressed Files"; .unitypackage archives stay allowed.
# Video: its rule is whatever Unity imports as a VideoClip; the extensions are those of the Unity
# Manual page "Video file compatibility" (not re-checked against a dated copy).
FORBIDDEN = (
    *(".exe", ".bat", ".msi", ".apk", ".js", ".jpg", ".jpeg", ".gz"),
    *(".spm", ".srt", ".stm", ".scs", ".sfc", ".sme", ".st"),
    *(".asf", ".avi", ".dv", ".m4v", ".mov", ".mp4"),
    *(".mpg", ".mpeg", ".ogv", ".vp8", ".webm", ".wmv"),
)
# Validator "Lossy audio" (not recommended) and "Check Compressed Files" (zip without "source").
WARNED = (".mp3", ".ogg", ".zip")
# Validator AssetUtilityService, Documentation list (2025-01-13).
DOCUMENTS = (".txt", ".pdf", ".html", ".rtf", ".md")
# What this tool asks a package to hold; not every item is a Unity rule.
REQUIRED = ("docs", "license", "samples")
EXTENSION = re.compile(r"\.[a-z0-9]{1,20}")


@dataclass(frozen=True)
class Rules:
    max_bytes: int
    max_path: int
    forbidden: tuple[str, ...]
    required: tuple[str, ...]


def add_arguments(parser) -> None:
    parser.add_argument("--max-bytes", help="package size limit ([store.unity] max_bytes)")
    parser.add_argument("--max-path", help="path length limit ([store.unity] max_path)")
    parser.add_argument("--forbid", action="append", default=[], help="add a forbidden extension")
    parser.add_argument("--permit", action="append", default=[], help="drop a forbidden extension")
    parser.add_argument(
        "--skip", action="append", default=[], choices=REQUIRED, help="not required"
    )


def positive(value: object, what: str) -> int:
    text = str(value).strip()
    if not text.isdecimal() or not int(text):
        raise StoreError(f"{what} must be a positive whole number")
    return int(text)


def names(value: object, what: str) -> list[str]:
    if not isinstance(value, (list, tuple)):
        raise StoreError(f"{what} must be a list")
    return [str(item).lower() for item in value]


def load_rules(args, config: dict) -> Rules:
    forbidden = names(config.get("forbidden", FORBIDDEN), "[store.unity] forbidden")
    forbidden += [item.lower() for item in args.forbid]
    permitted = {item.lower() for item in args.permit}
    if not all(EXTENSION.fullmatch(item) for item in [*forbidden, *permitted]):
        raise StoreError("forbidden and permitted entries are extensions such as .bin")
    required = names(config.get("require", REQUIRED), "[store.unity] require")
    if set(required) - set(REQUIRED):
        raise StoreError(f"[store.unity] require may hold {', '.join(REQUIRED)}")
    return Rules(
        positive(args.max_bytes or config.get("max_bytes", MAX_BYTES), "--max-bytes or max_bytes"),
        positive(args.max_path or config.get("max_path", MAX_PATH), "--max-path or max_path"),
        tuple(sorted(set(forbidden) - permitted)),
        tuple(item for item in required if item not in args.skip),
    )
