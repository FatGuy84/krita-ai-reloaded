"""Prompt stages: prompts which take over from the main prompt part way through sampling.

The main prompt is always the first stage and starts at 0. Further stages are stored as
plain dicts (persisted with the document and the job history):
    {"start": float in (0, 1), "text": str, "append": bool,
     "negative": str, "negative_mode": "inherit" | "append" | "replace"}
"""

from __future__ import annotations

from typing import Any, NamedTuple

max_stages = 6  # including the main prompt
min_gap = 0.01  # smallest distance between two stage starts

negative_modes = ("inherit", "append", "replace")


class Stage(NamedTuple):
    start: float
    text: str = ""
    append: bool = True
    negative: str = ""
    negative_mode: str = "inherit"
    style: str = ""  # style file to sample this stage with, empty: the previous stage's

    def to_dict(self) -> dict[str, Any]:
        result = {
            "start": round(self.start, 4),
            "text": self.text,
            "append": self.append,
            "negative": self.negative,
            "negative_mode": self.negative_mode,
        }
        if self.style:
            result["style"] = self.style
        return result


def parse(data: Any) -> list[Stage]:
    """Read stages from stored data, dropping anything malformed. Sorted by start."""
    result: list[Stage] = []
    if not isinstance(data, list):
        return result
    for item in data:
        if not isinstance(item, dict):
            continue
        try:
            start = float(item.get("start", 0.5))
        except (TypeError, ValueError):
            continue
        start = min(max(start, min_gap), 1.0 - min_gap)
        mode = str(item.get("negative_mode", "inherit"))
        if mode not in negative_modes:
            mode = "inherit"
        text = str(item.get("text", item.get("prompt", "")))
        negative = str(item.get("negative", ""))
        style = str(item.get("style", "") or "")
        append = bool(item.get("append", True))
        result.append(Stage(start, text, append, negative, mode, style))
    result.sort(key=lambda s: s.start)
    return result[: max_stages - 1]


def to_data(stages: list[Stage]) -> list[dict[str, Any]]:
    return [s.to_dict() for s in sorted(stages, key=lambda s: s.start)]


def new_stage_start(stages: list[Stage]) -> float | None:
    """Where a new stage goes: halfway between the last start and the end."""
    last = stages[-1].start if stages else 0.0
    start = (last + 1.0) / 2
    if 1.0 - start < min_gap or start - last < min_gap:
        return None
    return start


def clamp_start(starts: list[float], index: int, start: float) -> float:
    """Keep a stage between its neighbours, so dragging never reorders them."""
    low = (starts[index - 1] if index > 0 else 0.0) + min_gap
    high = (starts[index + 1] if index + 1 < len(starts) else 1.0) - min_gap
    return min(max(start, low), high)


def to_step(start: float, steps: int) -> int:
    return round(start * steps)


def skipped(next_start: float, strength: float) -> bool:
    """True if a stage lies completely in the part of the schedule a refine skips."""
    return next_start <= 1.0 - strength + 1e-6


def join(previous: str, text: str):
    return ", ".join(t for t in (previous, text) if t)


def resolve(positive: str, negative: str, stages: list[Stage]):
    """The full positive and negative prompt each stage samples with, stage 1 first."""
    result = [(positive, negative)]
    for s in stages:
        pos, neg = result[-1]
        pos = join(pos, s.text) if s.append else s.text
        if s.negative_mode == "append":
            neg = join(neg, s.negative)
        elif s.negative_mode == "replace":
            neg = s.negative
        result.append((pos, neg))
    return result


def as_text(positive: str, negative: str, stages: list[Stage], steps: int = 0) -> str:
    """All stages as readable text, each with its complete prompt, to paste elsewhere."""
    starts = [0.0] + [s.start for s in stages]
    blocks = []
    for i, ((pos, neg), start) in enumerate(zip(resolve(positive, negative, stages), starts)):
        when = (
            f"from step {to_step(start, steps)}/{steps}" if steps else f"from {round(start * 100)}%"
        )
        lines = [f"Stage {i + 1} {when}", pos]
        if neg:
            lines.append(f"Negative: {neg}")
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks)


def summary(stages: list[Stage], steps: int = 0) -> str:
    """Short description for the history tooltip."""
    parts = []
    for s in stages:
        when = f"{round(s.start * 100)}%"
        if steps:
            when += f" (step {to_step(s.start, steps)})"
        part = f"{when} {'+' if s.append else '='} {s.text}"
        if s.style:
            name = s.style.replace("\\", "/").rsplit("/", 1)[-1].removesuffix(".json")
            part += f" [style {name}]"
        if s.negative_mode != "inherit":
            part += f" [neg {'+' if s.negative_mode == 'append' else '='} {s.negative}]"
        parts.append(part)
    return "; ".join(parts)
