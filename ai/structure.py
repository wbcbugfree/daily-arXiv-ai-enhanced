from pydantic import BaseModel, Field, model_validator


class Structure(BaseModel):
    tldr: str = Field(description="generate a too long; didn't read summary")
    motivation: str = Field(description="describe the motivation in this paper")
    method: str = Field(description="method of this paper")
    result: str = Field(description="result of this paper")
    conclusion: str = Field(description="conclusion of this paper")

    @model_validator(mode="before")
    @classmethod
    def omit_non_text_fields(cls, data):
        # A missing-field error retains the other answers for recovery, while
        # a type error only reports the invalid value. All fields stay required.
        if isinstance(data, dict):
            return {key: value for key, value in data.items() if isinstance(value, str)}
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
