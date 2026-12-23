from __future__ import annotations

from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, Field, computed_field

from agentgymnasium.core.schemas.setup import LaunchConfig, LLMProvider


class ExperimentStatus(StrEnum):
    queued = "queued"
    running = "running"
    completed = "completed"
    cancelled = "cancelled"
    failed = "failed"


class CellStatus(StrEnum):
    queued = "queued"
    running = "running"
    completed = "completed"
    failed = "failed"
    cancelled = "cancelled"


class ModelVariant(BaseModel):
    id: str
    label: str
    provider: LLMProvider
    model: str
    endpoint_url: str | None = None
    api_key: str | None = Field(default=None, exclude=True, repr=False)
    temperature: float = Field(default=0.2, ge=0.0, le=2.0)


class ExperimentSpec(BaseModel):
    name: str = "Model comparison"
    base_config: LaunchConfig
    models: list[ModelVariant] = Field(min_length=1, max_length=12)
    seeds: list[int] = Field(default_factory=lambda: [0], min_length=1, max_length=25)
    repeats: int = Field(default=1, ge=1, le=10)
    #: Task versions to run, for challenges that come in versions. Empty: the one in base_config.
    versions: list[int] = Field(default_factory=list, max_length=25)


class ExperimentCell(BaseModel):
    id: str
    model_variant_id: str
    model_label: str
    seed: int
    repeat_index: int
    version: int = 0
    status: CellStatus = CellStatus.queued
    launch_run_id: str | None = None
    trace_run_id: str | None = None
    score: float | None = None
    success: bool | None = None
    input_tokens: int = 0
    output_tokens: int = 0
    latency_ms: float = 0.0
    error: str | None = None


class ExperimentAggregate(BaseModel):
    model_variant_id: str
    model_label: str
    n: int
    scheduled: int
    completed: int
    failed: int
    successes: int
    success_rate: float | None
    mean_score: float | None
    stddev_score: float | None
    ci95_low: float | None
    ci95_high: float | None
    mean_latency_ms: float | None
    mean_tokens: float | None


class ExperimentPairwise(BaseModel):
    model_a_id: str
    model_a_label: str
    model_b_id: str
    model_b_label: str
    n_pairs: int
    wins_a: int
    ties: int
    wins_b: int
    mean_score_delta: float | None
    ci95_low: float | None
    ci95_high: float | None


class ExperimentRecord(BaseModel):
    id: str
    spec: ExperimentSpec
    status: ExperimentStatus = ExperimentStatus.queued
    created_at: float
    started_at: float | None = None
    finished_at: float | None = None
    cells: list[ExperimentCell] = Field(default_factory=list)
    error: str | None = None
    recovery_safe: bool = False
    interrupted: bool = False
    cancel_requested: bool = False

    @computed_field
    @property
    def coverage(self) -> dict[str, int]:
        counts = {status.value: 0 for status in CellStatus}
        for cell in self.cells:
            counts[cell.status.value] += 1
        return {"total": len(self.cells), **counts}

    @computed_field
    @property
    def outcome(self) -> Literal["in_progress", "succeeded", "partial", "failed", "cancelled"]:
        if self.status in (ExperimentStatus.queued, ExperimentStatus.running):
            return "in_progress"
        if self.status == ExperimentStatus.cancelled:
            return "cancelled"
        if self.status == ExperimentStatus.failed:
            return "failed"
        if self.cells and all(cell.status == CellStatus.completed for cell in self.cells):
            return "succeeded"
        return "partial"


class ResumeExperimentRequest(BaseModel):
    """Credentials for queued variants; never stored in the experiment record."""

    api_keys: dict[str, str] = Field(default_factory=dict, exclude=True, repr=False)
