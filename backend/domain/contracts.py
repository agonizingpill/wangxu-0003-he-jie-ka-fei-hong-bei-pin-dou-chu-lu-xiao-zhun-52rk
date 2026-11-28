"""Validate roaster records and maintain explicit domain vocabularies."""
from datetime import date, datetime
from enum import StrEnum
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

Code = Annotated[str, Field(pattern=r"^[A-Z][A-Z0-9-]{2,31}$")]
Machine = Literal["drum-a", "drum-b"]


class CupClass(StrEnum):
    UNDER = "underdeveloped"
    BALANCED = "balanced"
    OVER = "overdeveloped"


class Decision(StrEnum):
    RELEASE = "release"
    HOLD = "hold"


class BlendIn(BaseModel):
    code: Code
    display_name: str = Field(min_length=2, max_length=70)
    base_origin: str = Field(min_length=2, max_length=70)
    accent_origin: str = Field(min_length=2, max_length=70)
    accent_percent: int = Field(ge=10, le=70)

    @model_validator(mode="after")
    def distinct_origins(self):
        if self.base_origin.strip().casefold() == self.accent_origin.strip().casefold():
            raise ValueError("The base and accent coffees must have distinct origins")
        return self


class BatchIn(BaseModel):
    code: Code
    blend_code: Code
    roaster: Machine
    roasted_at: datetime
    green_weight_g: int = Field(ge=500, le=10000)

    @model_validator(mode="after")
    def timezone_is_known(self):
        if self.roasted_at.utcoffset() is None:
            raise ValueError("Include a time zone offset in roasted_at")
        return self


class ProbePoint(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)

    seconds: int = Field(ge=0, le=1600)
    bean_celsius: float = Field(ge=20, le=245)
    exhaust_celsius: float = Field(ge=25, le=285)


class TraceIn(BaseModel):
    probe_file: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,75}\.csv$")
    first_crack_seconds: int = Field(ge=120, le=1300)
    points: list[ProbePoint] = Field(min_length=5, max_length=120)

    @model_validator(mode="after")
    def timeline(self):
        times = [point.seconds for point in self.points]
        if times[0] != 0 or any(a >= b for a, b in zip(times, times[1:])):
            raise ValueError("A trace starts at zero and seconds must increase")
        if times[-2] < self.first_crack_seconds or times[-1] <= self.first_crack_seconds:
            raise ValueError("Provide at least two probe readings at or after first crack")
        if times[-1] < 180 or self.points[-1].bean_celsius < 130:
            raise ValueError("The drop point is outside the roaster's recording limits")
        return self


class ReferenceIn(TraceIn):
    reference_code: Code
    blend_code: Code
    roaster: Machine
    roast_day: date
    cup_class: CupClass


class CupIn(BaseModel):
    cup_class: CupClass
    sensory_notes: str = Field(min_length=5, max_length=350)


class CorrectionIn(BaseModel):
    corrected_class: CupClass
    reason: str = Field(min_length=10, max_length=350)


class DispositionIn(BaseModel):
    decision: Decision
    note: str = Field(min_length=5, max_length=350)
    service_destination: str | None = Field(default=None, min_length=3, max_length=90)

    @model_validator(mode="after")
    def decision_requires_destination(self):
        if (self.decision == Decision.RELEASE) != bool(self.service_destination):
            raise ValueError("Provide a service destination only when releasing")
        return self
