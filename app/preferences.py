from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, model_validator


class GenerationPreferences(BaseModel):
    pace: str | None = Field(None, max_length=100)
    style: str | None = Field(None, max_length=180)
    initiative: int | None = Field(None, ge=1, le=5)
    detail: int | None = Field(None, ge=1, le=5)
    response_length: Literal["short", "normal", "long"] | None = None


class Scale(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    minimum: int = Field(1, ge=1, le=5)
    default: int = Field(3, ge=1, le=5)
    maximum: int = Field(5, ge=1, le=5)

    @model_validator(mode="after")
    def ordered(self):
        if not self.minimum <= self.default <= self.maximum:
            raise ValueError("Default outside allowed range")
        return self


class GenerationPolicy(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    detail: Scale = Scale()
    initiative: Scale = Scale()
    response_length: Literal["short", "normal", "long"] = "normal"
    style: str = Field("", max_length=180)
    pace: str = Field("", max_length=100)

    def validate_input(self, settings):
        for key in ("detail", "initiative"):
            scale = getattr(self, key)
            if key in settings and not scale.minimum <= settings[key] <= scale.maximum:
                raise HTTPException(422, "generation_range")

    def effective(self, settings):
        result = {
            "response_length": self.response_length,
            "style": self.style,
            "pace": self.pace,
        } | settings
        for key in ("detail", "initiative"):
            scale = getattr(self, key)
            result[key] = min(
                scale.maximum, max(scale.minimum, result.get(key, scale.default))
            )
        return result
