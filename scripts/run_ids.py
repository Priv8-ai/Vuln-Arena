"""Validate managed run identifiers before resolving run paths."""

import re


def validate_run_id(run_id: str) -> None:
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,79}", run_id):
        raise ValueError("run id must use 1-80 letters, numbers, dots, underscores, or hyphens")
