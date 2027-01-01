import json
from pathlib import Path

from pydantic import BaseModel, Field, model_validator


_catalog = Path(__file__).resolve().parents[1] / "heat_tracker" / "topics.json"
TOPICS = {entry["id"]: entry["en"] for entry in json.loads(_catalog.read_text(encoding="utf-8"))["topics"]}


def normalize_topics(values):
    """Keep useful analysis even when a provider omits or mangles the tags."""
    if isinstance(values, str):
        values = values.split(",")
    if not isinstance(values, list):
        return []
    ids = (v.strip().lower() for v in values if isinstance(v, str))
    return list(dict.fromkeys(t for t in ids if t in TOPICS))[:2]


class Structure(BaseModel):
    tldr: str = Field(description="generate a too long; didn't read summary")
    motivation: str = Field(description="describe the motivation in this paper")
    method: str = Field(description="method of this paper")
    result: str = Field(description="result of this paper")
    conclusion: str = Field(description="conclusion of this paper")
    topics: list[str] = Field(description="One or two research area IDs from " + ", ".join(
        f"{key} ({label})" for key, label in TOPICS.items()
    ))

    @model_validator(mode="before")
    @classmethod
    def omit_non_text_fields(cls, data):
        # A missing-field error retains the other answers for recovery, while
        # a type error only reports the invalid value. All fields stay required.
        if isinstance(data, dict):
            fields = {key: value for key, value in data.items() if isinstance(value, str)}
            fields["topics"] = normalize_topics(data.get("topics"))
            return fields
        return data


def create_structure(language: str):
    """Create a Structure model with language-specific field descriptions."""
    lang_hint = f" (respond in {language})"

    class LocalizedStructure(Structure):
        tldr: str = Field(description="generate a too long; didn't read summary" + lang_hint)
        motivation: str = Field(description="describe the motivation in this paper" + lang_hint)
        method: str = Field(description="method of this paper" + lang_hint)
        result: str = Field(description="result of this paper" + lang_hint)
        conclusion: str = Field(description="conclusion of this paper" + lang_hint)

    # The class name must be "Structure" so that the function calling schema
    # name matches what the error handling in enhance.py expects.
    LocalizedStructure.__name__ = "Structure"
    LocalizedStructure.__qualname__ = "Structure"
    return LocalizedStructure
