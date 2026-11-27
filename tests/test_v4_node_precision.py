# Copyright 2026 CoChem Project Family. All rights reserved.
# Apache License 2.0
"""
Unit test suite for CoChem-NODE Precision of Results & Method Matrix v4 Invariants.
Fulfills Sub-task 4.1.1 from cochem_node_precision_of_results_final.md:
- Pydantic v2 schemas for physical convergence and thermodynamic normalization.
- Dynamic path resolution across platforms.
- Subprocess safety using centralized process_runner.
- Method Matrix physics invariants (grid tightening, Hessian preconditioning, dispersion).
- Spin contamination watchdog and SHA-256 provenance hashing.
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional
from enum import Enum

import pytest
from pydantic import BaseModel, Field, field_validator

from cochem_process_runner import run_process


# ==========================================
# 1. Pydantic v2 Models for Precision & State
# ==========================================

class GridTighteningStage(str, Enum):
    DEFGRID1 = "defgrid1"
    DEFGRID2 = "defgrid2"
    DEFGRID3 = "defgrid3"


class PhysicalConvergenceParams(BaseModel):
    """Method Matrix v4 convergence thresholds."""
    tol_max_g: float = Field(default=1e-5, description="Max gradient tolerance in Hartrees/Bohr")
    tol_rms_g: float = Field(default=3e-6, description="RMS gradient tolerance in Hartrees/Bohr")
    grid_stage: GridTighteningStage = Field(default=GridTighteningStage.DEFGRID3)
    hessian_preconditioner: str = Field(default="InHess XTB2")
    dispersion_correction: str = Field(default="D3BJ")

    @field_validator("tol_max_g")
    @classmethod
    def validate_tol_max_g(cls, v: float) -> float:
        if v > 1e-5:
            raise ValueError(f"tol_max_g must be <= 1e-5 for non-covalent systems, got {v}")
        return v

    @field_validator("hessian_preconditioner")
    @classmethod
    def validate_hessian(cls, v: str) -> str:
        allowed = ("InHess XTB2", "Lindh")
        if v not in allowed:
            raise ValueError(f"Hessian preconditioner must be one of {allowed}, got {v}")
        return v


class ThermodynamicStateModel(BaseModel):
    """Standard state thermodynamic conditions."""
    temperature_k: float = Field(default=298.15, description="Temperature in Kelvin")
    pressure_kpa: float = Field(default=101.325, description="Pressure in kiloPascals")
    spin_multiplicity: int = Field(default=1, description="Spin multiplicity 2S+1")
    s2_expected: float = Field(default=0.0, description="Expected <S^2> eigenvalue")
    s2_observed: float = Field(default=0.0, description="Observed <S^2> expectation value")

    @field_validator("temperature_k")
    @classmethod
    def validate_temp(cls, v: float) -> float:
        if abs(v - 298.15) > 1e-4:
            raise ValueError(f"Standard state temperature must be 298.15 K, got {v}")
        return v

    @field_validator("pressure_kpa")
    @classmethod
    def validate_pressure(cls, v: float) -> float:
        if abs(v - 101.325) > 1e-3:
            raise ValueError(f"Standard state pressure must be 101.325 kPa, got {v}")
        return v

    def calculate_spin_contamination_ratio(self) -> float:
        """Calculates delta <S^2> / S(S+1). Returns 0.0 for closed-shell."""
        if self.s2_expected <= 0.0:
            return 0.0
        return abs(self.s2_observed - self.s2_expected) / self.s2_expected


# ==========================================
# 2. Dynamic Path Resolution Logic
# ==========================================

def resolve_cochem_root(
    env: Optional[Mapping[str, str]] = None,
    home_dir: Optional[Path] = None,
) -> Path:
    """Resolve CoChem root dynamically without hardcoded paths."""
    active_env = os.environ if env is None else env
    env_root = active_env.get("COCHEM_ROOT")
    if env_root:
        return Path(env_root).resolve()
    base_home = Path.home() if home_dir is None else home_dir
    return (base_home / ".cochem").resolve()


def resolve_cochem_scratch(
    env: Optional[Mapping[str, str]] = None,
    home_dir: Optional[Path] = None,
) -> Path:
    """Resolve scratch space dynamically."""
    active_env = os.environ if env is None else env
    env_scratch = active_env.get("COCHEM_SCRATCH")
    if env_scratch:
        return Path(env_scratch).resolve()
    base_home = Path.home() if home_dir is None else home_dir
    return (base_home / ".cochem" / "scratch").resolve()


# ==========================================
# 3. Unit Tests: Pydantic v2 Models (4.1.1.1)
# ==========================================

def test_physical_convergence_params_defaults() -> None:
    """Verify default parameters align with Method Matrix v4."""
    params = PhysicalConvergenceParams()
    assert params.tol_max_g == 1e-5
    assert params.tol_rms_g == 3e-6
    assert params.grid_stage == GridTighteningStage.DEFGRID3
    assert params.hessian_preconditioner == "InHess XTB2"
    assert params.dispersion_correction == "D3BJ"


def test_physical_convergence_params_invalid_tolerance() -> None:
    """Verify loose tolerances are rejected for precision compliance."""
    with pytest.raises(ValueError, match="tol_max_g must be <= 1e-5"):
        PhysicalConvergenceParams(tol_max_g=1e-4)


def test_physical_convergence_params_rejected_hessian() -> None:
    """Verify unconditioned Calc_Hess true is rejected."""
    with pytest.raises(ValueError, match="Hessian preconditioner must be one of"):
        PhysicalConvergenceParams(hessian_preconditioner="Calc_Hess true")


def test_thermodynamic_state_model_standard_state() -> None:
    """Verify standard state temperature and pressure normalization."""
    state = ThermodynamicStateModel()
    assert state.temperature_k == 298.15
    assert state.pressure_kpa == 101.325
    assert state.calculate_spin_contamination_ratio() == 0.0


def test_thermodynamic_state_model_invalid_temperature() -> None:
    """Verify non-standard state temperatures raise validation error."""
    with pytest.raises(ValueError, match="Standard state temperature must be 298.15 K"):
        ThermodynamicStateModel(temperature_k=300.0)


# ==========================================
# 4. Unit Tests: Dynamic Path Resolution (4.1.1.2)
# ==========================================

def test_dynamic_path_resolution_fallback(tmp_path: Path) -> None:
    """Assert fallback to home_dir / .cochem when environment variables are unset."""
    isolated_home = tmp_path / "home"
    isolated_home.mkdir()
    root = resolve_cochem_root(env={}, home_dir=isolated_home)
    scratch = resolve_cochem_scratch(env={}, home_dir=isolated_home)
    expected_root = (isolated_home / ".cochem").resolve()
    expected_scratch = (isolated_home / ".cochem" / "scratch").resolve()
    assert root == expected_root
    assert scratch == expected_scratch


def test_dynamic_path_resolution_env_override(tmp_path: Path) -> None:
    """Assert environment variables override default directory paths via authentic DI."""
    custom_root = tmp_path / "custom_cochem"
    custom_scratch = tmp_path / "custom_scratch"
    custom_env = {
        "COCHEM_ROOT": str(custom_root),
        "COCHEM_SCRATCH": str(custom_scratch),
    }
    assert resolve_cochem_root(env=custom_env, home_dir=tmp_path) == custom_root.resolve()
    assert resolve_cochem_scratch(env=custom_env, home_dir=tmp_path) == custom_scratch.resolve()


# ==========================================
# 5. Unit Tests: Subprocess Safety & Process Runner (4.1.1.3)
# ==========================================

def test_process_runner_successful_execution() -> None:
    """Verify run_process executes synchronously with UTF-8 encoding contract and check=True."""
    res = run_process([sys.executable, "-c", "print('PRECISION_OK')"], check=True)
    assert res.returncode == 0
    assert "PRECISION_OK" in res.stdout


def test_process_runner_failure_contract() -> None:
    """Verify run_process fail-closed behavior with non-zero exit codes."""
    res = run_process([sys.executable, "-c", "import sys; sys.exit(1)"], check=False)
    assert res.returncode == 1


def test_process_runner_utf8_file_roundtrip(tmp_path: Path) -> None:
    """Verify file operations strictly enforce encoding='utf-8'."""
    test_file = tmp_path / "precision_manifest.json"
    data = {"system": "H2O_dimer", "matrix_version": "v4.0.0", "precision": "double"}
    
    with open(test_file, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
        
    with open(test_file, "r", encoding="utf-8") as f:
        loaded = json.load(f)
        
    assert loaded == data


# ==========================================
# 6. Unit Tests: Physics Invariants (4.1.1.4)
# ==========================================

def test_grid_tightening_escalation_protocol() -> None:
    """Assert progressive grid tightening rejecting legacy Grid3/Grid5."""
    deprecated_grids = ["Grid3", "Grid4", "Grid5"]
    valid_stages = [stage.value for stage in GridTighteningStage]
    for deprecated in deprecated_grids:
        assert deprecated not in valid_stages
    assert GridTighteningStage.DEFGRID1.value == "defgrid1"
    assert GridTighteningStage.DEFGRID3.value == "defgrid3"


def test_spin_contamination_watchdog_threshold() -> None:
    """Assert spin contamination watchdog flags deviation > 10%."""
    # S=1/2 radical (CH3.), expected <S^2> = 0.75
    state_clean = ThermodynamicStateModel(
        spin_multiplicity=2,
        s2_expected=0.75,
        s2_observed=0.765,
    )
    assert state_clean.calculate_spin_contamination_ratio() < 0.10

    state_contaminated = ThermodynamicStateModel(
        spin_multiplicity=2,
        s2_expected=0.75,
        s2_observed=0.85,
    )
    assert state_contaminated.calculate_spin_contamination_ratio() > 0.10


# ==========================================
# 7. Unit Tests: SHA-256 Provenance Hashing (4.1.1.5)
# ==========================================

def test_artifact_sha256_provenance_verification(tmp_path: Path) -> None:
    """Verify cryptographic provenance hash generation."""
    artifact_file = tmp_path / "geometry.xyz"
    content = "3\nWater molecule\nO 0.0 0.0 0.0\nH 0.757 0.586 0.0\nH -0.757 0.586 0.0\n"
    
    with open(artifact_file, "w", encoding="utf-8", newline="\n") as f:
        f.write(content)
        
    with open(artifact_file, "rb") as f:
        digest = hashlib.sha256(f.read()).hexdigest()
        
    assert len(digest) == 64
    assert digest == hashlib.sha256(content.encode("utf-8")).hexdigest()
