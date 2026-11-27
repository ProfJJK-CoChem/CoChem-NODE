# Software Requirements Specification (SRS): CoChem-NODE (Pipeline 5.0.0)

**Document Version:** 5.0.0-quarantine  
**Effective Date:** 2026-11-27  
**Governance Authority:** Signed CoChem Decision & Pivot Portal Ruling `swarm-1126-8efd`  
**Production Lifecycle Status:** **`QUARANTINED_OUT_OF_PRODUCTION`**

---

## 1. Quarantine Notice & Scope

Under signed Portal ruling `swarm-1126-8efd` (`remove_math_sin_spoof_notebook_require_clean_pytest_blocking_zero_mock_keep_out_of_prod_until_pass`), **`CoChem-NODE` is explicitly `QUARANTINED_OUT_OF_PRODUCTION`** for CoChem Pipeline 5.0.0 workloads.

`CoChem-NODE` **MUST NOT** be wired into production Pipeline 5.0.0 execution lanes (Cloud Runner `/mcp`, Colab GPU workers, GCP Spot CPU workers, or Workstation Job Runner) until all mandatory `node_core/` hardware-native subsystems are authentically implemented, integration-tested against real binaries/libraries, and promoted via a subsequent signed Portal ruling.

### 1.1 Active Production Alternatives During Quarantine
- **Cloud / Colab / GCP Spot / Workstation Job Dispatch:** Use `cochem-control-plane` direct `/mcp` or Google Drive Web-Harness mailbox (`cochem-mcp-mailbox-request/2`, standing allowance `A-2026-11`).
- **Workstation Local Execution:** Use `cochem_workstation_job_runner` / `host-guard` / `run_operations_500.py`.

---

## 2. Currently Present Components (Non-Production / Pre-Core)

The repository currently contains foundational configuration, templating, and SSH/local dispatch scaffolding:

- `cochem_registry_schema.py` — Pydantic v2 schema (`CoChemConfig`, `HardwareConfig`, `MPSConfig`, `CorePinningConfig`, `HPCConfig`) with deterministic SHA-256 integrity verification (`generate_hash()`, `verify_integrity()`).
- `cochem_registry_manager.py` — Atomic lock-protected JSON registry reader/writer (`RegistryLock`, `RegistryManager`).
- `cochem_node_config.py` — 10-tier wall-clock budget (`T1-10s` through `T4-1mo`) and dynamic concurrency configuration wrapper (`NODEConfig`).
- `cochem_slurm_templater.py` — Slurm `.sbatch` script rendering with `KMP_HW_SUBSET` core pinning, CUDA MPS start/shutdown blocks, and `$TMPDIR` trap cleanup.
- `cochem_hpc_dispatch.py` — `ScoutAnchorCoScheduler` (7 P-core CPU anchor + 1 P-core GPU scout, `<= 1.20x` contention bound) and `HPCDispatcher`.
- `cochem_job_batcher.py` — Slurm job array batching (`HPCBatcher`).
- `cochem_process_runner.py` — UTF-8 cross-platform subprocess runner with Windows `CREATE_NO_WINDOW` enforcement.
- `notebooks/CoChem-NODE_Research.ipynb` — Authentic, output-stripped hardware/tier budget & Slurm template inspection notebook (replaces the retired `math.sin(i*j)` spoof notebook).

---

## 3. Missing Mandatory `node_core/` Subsystems (Exit Criteria to Leave Quarantine)

`CoChem-NODE` remains **`QUARANTINED_OUT_OF_PRODUCTION`** until the following missing `node_core/` modules are implemented with zero mocks/stubs and verified end-to-end:

1. **`node_core/transport/` (ZeroMQ Control & Telemetry Plane):**
   - Authentic `pyzmq` DEALER/ROUTER or PUB/SUB worker heartbeat, task framing, and bounded backpressure queues with TLS/CurveZMQ key authentication.
2. **`node_core/topology/` (`hwloc` Physical Topology Discovery & Pinning):**
   - Real `hwloc` / `lstopo` NUMA, socket, P-core/E-core, and PCIe GPU-affinity discovery replacing static default topology dictionaries.
   - Verified `numactl` / OS CPU-affinity binding for Scout-and-Anchor co-scheduling.
3. **`node_core/storage/` (Parallel HDF5 / `pHDF5` PESStore Writer):**
   - Authentic MPI-enabled parallel HDF5 (`h5py` with `mpio` driver / `PESStore` QCSchema v1) atomic chunked I/O with SHA-256 dataset provenance manifests.
4. **`node_core/verification/` (Real Engine Integration Suite):**
   - Non-mocked integration tests exercising real ORCA / xTB / MPQC binaries on target Linux/HPC nodes and proving `<= 1.20x` Scout-and-Anchor contention ratio empirically.

---

## 4. Non-Negotiable Quality & Anti-Spoof Gates

All branches and pull requests targeting `main` MUST pass the blocking CI check **`zero_mock_gate`** (`.github/workflows/zero_mock_ci.yml`):

- **Zero Test Doubles / Zero Simulations:** Enforced by `tests/test_zero_mock_and_no_sim_gate.py` across all `.py` files and all tracked `.ipynb` code cells and outputs.
- **Empty Amnesty Policy:** `.anti_spoof_amnesty.json` MUST remain strictly `[]`.
- **No Mockup Leaks:** Tracked PNG/PDF artifacts MUST NOT contain `cochem:mockup=true`, `MOCKUP — VISUAL LAYOUT ONLY`, or `NOT SCIENTIFIC DATA`.
- **Clean Bytecode Hygiene:** Zero tracked `*.pyc` files; `.gitignore` MUST exclude `__pycache__/`, `*.py[cod]`, and `.pytest_cache/`.
- **Zero Cron Schedules:** CI workflows MUST contain zero `schedule:` triggers.
- **Clean Test Execution:** `PYTHONDONTWRITEBYTECODE=1 python -B -m pytest -p no:cacheprovider tests` MUST exit `0` and leave `git status --porcelain` clean.

---

## 5. Branch Protection & Promotion Governance

- `main` branch protection requires `zero_mock_gate` (`strict: true`, `enforce_admins: true`, `allow_force_pushes: false`, `allow_deletions: false`).
- Removing **`QUARANTINED_OUT_OF_PRODUCTION`** status requires:
  1. Full implementation and empirical verification of all Section 3 `node_core/` modules.
  2. A signed CoChem Decision & Pivot Portal (`cochem-portal-dossier/1.1`) approval record authorizing production promotion.
