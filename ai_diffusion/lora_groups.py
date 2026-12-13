"""LoRA groups: a few LoRAs with their own strengths (and trigger words), saved under a
name to add together, e.g. two style LoRAs at low strength.

A group is a one-line wildcard file in the `lora-groups/` folder of the wildcards
library, so `__lora-groups/name__` in a prompt adds the whole group, and the wildcard
browser lists it too. The line holds the tags as they go into the prompt:

    <lora:style_a:0.3> trigger a</lora>, <lora:style_b:0.2>
"""

from __future__ import annotations

from dataclasses import dataclass

from .text import lora_block_end, lora_end, pattern_lora
from .wildcards import WildcardLibrary

folder = "lora-groups"


@dataclass
class LoraGroupEntry:
    name: str
    strength: str  # as written in the tag, may be a wildcard like [[0.4|0.6]]
    triggers: str = ""
    block: bool = False  # triggers are closed with </lora>

    def format(self):
        text = f"<lora:{self.name}:{self.strength}>" if self.strength else f"<lora:{self.name}>"
        if self.triggers:
            text += " " + self.triggers
        return text + lora_end if self.block else text


def parse_group(text: str) -> list[LoraGroupEntry]:
    entries = []
    tags = list(pattern_lora.finditer(text))
    for i, tag in enumerate(tags):
        close = lora_block_end(text, tag)
        end = close if close is not None else tags[i + 1].start() if i + 1 < len(tags) else None
        triggers = text[tag.end() : end].strip(" ,\n")
        entries.append(LoraGroupEntry(tag[1], tag[2] or "", triggers, close is not None))
    return entries


def format_group(entries: list[LoraGroupEntry]) -> str:
    return ", ".join(e.format() for e in entries)


def group_names(library: WildcardLibrary | None = None) -> list[str]:
    library = library or WildcardLibrary.instance()
    prefix = folder + "/"
    return [n[len(prefix) :] for n in library.names() if n.startswith(prefix)]


def clean_name(name: str):
    """Group names end up in __lora-groups/name__, which takes word characters, '-' and
    '.' only: spaces become '_', anything else is dropped."""
    name = "_".join(name.strip().lower().split())
    return "".join(c for c in name if c.isalnum() or c in "_-.").strip(".")


def wildcard_name(name: str):
    return f"{folder}/{clean_name(name)}"


def load_group(name: str, library: WildcardLibrary | None = None) -> str | None:
    library = library or WildcardLibrary.instance()
    lines = library.get(wildcard_name(name))
    return lines[0] if lines else None


def save_group(name: str, text: str, library: WildcardLibrary | None = None) -> bool:
    """Writes the group, replacing one of the same name."""
    library = library or WildcardLibrary.instance()
    text = " ".join(text.split("\n")).strip()
    if not text or not clean_name(name):
        return False
    if library.path_for(wildcard_name(name)) is not None:
        return library.save(wildcard_name(name), [text])
    return library.create(wildcard_name(name), [text])


def group_exists(name: str, library: WildcardLibrary | None = None):
    library = library or WildcardLibrary.instance()
    return library.path_for(wildcard_name(name)) is not None


def rename_group(old: str, new: str, library: WildcardLibrary | None = None) -> bool:
    library = library or WildcardLibrary.instance()
    return bool(clean_name(new)) and library.rename(wildcard_name(old), wildcard_name(new))


def delete_group(name: str, move_to_trash=None, library: WildcardLibrary | None = None) -> bool:
    library = library or WildcardLibrary.instance()
    return library.delete(wildcard_name(name), move_to_trash)
