"""W6 development/test freeze, McNemar sample size, and confirmatory gates."""

from __future__ import annotations

import math

from pydantic import BaseModel, ConfigDict, Field, validate_call

from services.wren_parent_fit import select_stratified_post_ids
from services.wren_pilot import SCREEN_SEED, freeze_screen_post_ids

Z_ALPHA_TWO_SIDED = 1.96
Z_POWER_80 = 0.8416
TARGET_PAIRED_DELTA = 0.10
CONFIRMATORY_N = 400
EXPANSION_N = 120


class WrenSplit(BaseModel):
    """Post-id membership frozen before opening confirmatory generation."""

    model_config = ConfigDict(frozen=True)
    diagnosis_pool: list[str]
    screen_48: list[str]
    expansion_120: list[str]
    held_out_of_244: list[str]
    confirmatory_n: int = CONFIRMATORY_N
    confirmatory_posts: list[str] = Field(default_factory=list)
    note: str = (
        "The 244-post J1 corpus is diagnosis-only. Confirmatory posts are a new "
        "400-post set collected after locking code, prompts, and analysis."
    )


class WrenPower(BaseModel):
    """Normal-approximation sample size for a paired binary contrast."""

    discordance: float
    delta: float
    n_80_power: int
    planned_n: int
    adequate_for_10pt: bool


class WrenGateDecision(BaseModel):
    """Go/no-go against the predeclared W6 table. Inconclusive is allowed."""

    treatment: str
    j1_improvement_points: float | None = None
    recovery_loss_points: float | None = None
    decision: str
    reasons: list[str]


@validate_call
def mcnemar_sample_size(discordance: float, delta: float = TARGET_PAIRED_DELTA) -> int:
    if delta <= 0 or discordance <= 0:
        raise ValueError("discordance and delta must be positive")
    z = Z_ALPHA_TWO_SIDED + Z_POWER_80
    return math.ceil((z * z) * discordance / (delta * delta))


def historical_discordance(ours_only: int, zlg_only: int, n: int) -> float:
    return (ours_only + zlg_only) / n if n else 0.0


@validate_call
def freeze_split(cells: dict[str, tuple[bool, bool]]) -> WrenSplit:
    diagnosis = sorted(cells)
    screen = freeze_screen_post_ids(cells)
    remaining = [post_id for post_id in diagnosis if post_id not in set(screen)]
    leftover_cells = {post_id: cells[post_id] for post_id in remaining}
    extra = _expansion_extra(leftover_cells, already=len(screen), target=EXPANSION_N)
    expansion = screen + extra
    held = [post_id for post_id in diagnosis if post_id not in set(expansion)]
    return WrenSplit(
        diagnosis_pool=diagnosis,
        screen_48=screen,
        expansion_120=expansion,
        held_out_of_244=held,
    )


def _expansion_extra(
    leftover_cells: dict[str, tuple[bool, bool]], already: int, target: int
) -> list[str]:
    need = max(0, target - already)
    if need == 0:
        return []
    per_cell = max(1, math.ceil(need / 4))
    picked = select_stratified_post_ids(leftover_cells, per_cell=per_cell, seed=SCREEN_SEED + 1)
    if len(picked) >= need:
        return picked[:need]
    rest = [post_id for post_id in sorted(leftover_cells) if post_id not in set(picked)]
    return (picked + rest)[:need]


@validate_call
def power_from_cells(ours_only: int, zlg_only: int, n: int) -> WrenPower:
    discordance = historical_discordance(ours_only, zlg_only, n)
    required = mcnemar_sample_size(discordance)
    return WrenPower(
        discordance=discordance,
        delta=TARGET_PAIRED_DELTA,
        n_80_power=required,
        planned_n=CONFIRMATORY_N,
        adequate_for_10pt=required <= CONFIRMATORY_N,
    )


def evaluate_gates(
    *,
    treatment: str,
    j1_delta: float | None,
    j1_ci_excludes_zero: bool | None,
    recovery_delta: float | None,
    recovery_lower_ci: float | None,
) -> WrenGateDecision:
    reasons: list[str] = []
    decision = "go"
    decision, reasons = _j1_gate(decision, reasons, j1_delta, j1_ci_excludes_zero)
    decision, reasons = _recovery_gate(decision, reasons, recovery_delta, recovery_lower_ci)
    if j1_delta is None or recovery_delta is None:
        reasons.append("missing_endpoint")
    if decision == "go" and any(
        reason in {"missing_endpoint", "missing_j1_ci", "missing_recovery_ci"}
        for reason in reasons
    ):
        decision = "inconclusive"
    return WrenGateDecision(
        treatment=treatment,
        j1_improvement_points=None if j1_delta is None else -100 * j1_delta,
        recovery_loss_points=None if recovery_delta is None else 100 * recovery_delta,
        decision=decision,
        reasons=reasons,
    )


def _j1_gate(
    decision: str,
    reasons: list[str],
    j1_delta: float | None,
    ci_ok: bool | None,
) -> tuple[str, list[str]]:
    if j1_delta is None:
        return decision, reasons
    if ci_ok is None:
        reasons.append("missing_j1_ci")
    improved = j1_delta <= -0.10
    if not improved or ci_ok is False:
        reasons.append("j1_gate_failed")
        return "no-go", reasons
    return decision, reasons


def _recovery_gate(
    decision: str,
    reasons: list[str],
    recovery_delta: float | None,
    lower_ci: float | None,
) -> tuple[str, list[str]]:
    if recovery_delta is None:
        return decision, reasons
    if lower_ci is None:
        reasons.append("missing_recovery_ci")
    if recovery_delta < -0.03 or (lower_ci is not None and lower_ci <= -0.05):
        reasons.append("recovery_gate_failed")
        return "no-go" if decision == "go" else decision, reasons
    return decision, reasons


def overlap_forbidden(split: WrenSplit, other_ids: list[str]) -> list[str]:
    confirmatory = set(split.confirmatory_posts)
    return sorted(confirmatory.intersection(other_ids))
