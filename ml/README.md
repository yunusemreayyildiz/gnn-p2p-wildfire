# ML pipeline: Weeks 1-7 on toy data

This folder contains the first seven weeks of work on the ML and data-pipeline component of the project (Member C): data loading, graph construction, baselines, GNN models, and robustness and calibration experiments.

All experiments were run on **toy (synthetic) data** that follows the team's shared schema, `schemas/schemas.yaml` (v0.1). Once real telemetry is available from the OMNeT++ network model, the same pipeline will be adapted to it (a planned step; if the formats do not match, a converter will be written). The numbers here are therefore **preliminary results**, not the project's final results.

## Status summary

What was run, where and how is stated explicitly below so that nothing is read as more than it is.

| Component | Status |
|---|---|
| Weeks 1-6 code | Run locally (Python 3.12.0). Result CSVs are in `ml/results/`. |
| Week 6 `week6_lossset` | Run with reduced settings (`--seeds 1 --reps 1`); see "Run notes and known limitations" below. |
| Week 7 `week7_clustered` | Only a small smoke run was done (`--seeds 1 --reps 1 --p_levels 0.3`). Its outputs are in `ml/results/week7_smoke/`. |
| Week 7 `week7_crossfit` | The code is in the repository and imports without errors. It was **not run** on this machine, so there are no result files. |
| Automated tests / CI | None for `ml/`. CI only covers `tests/` and the fire-model side. |

## Setup

The code in `ml/` was developed with Python 3.12.0. It has not been tried on Python 3.13 (CI uses 3.13 but does not run `ml/`).

Main package versions in the development environment: lightgbm 4.7.0, scikit-learn 1.9.1, networkx 3.7, numpy 2.5.4, pandas 3.1.0, torch 2.14.1, torch-geometric 2.8.1.

From the repository root:

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate    Linux/macOS: source .venv/bin/activate
pip install -r ml/requirements-ml.txt
```

`ml/requirements-ml.txt` includes the team's shared `requirements.txt` and adds the ML packages. Installing `torch-geometric` may need extra steps depending on your platform and torch version; see the PyG installation guide if you run into problems.

## Quick start

All commands are run **from the repository root** as `python -m ml.<module>` (there is no `__init__.py` in `ml/`, so running from the root is required).

1. Generate the toy data. The data is not stored in the repository (`generated/toy_multiverse/` is in `.gitignore`). The simulator uses fixed seeds, so the same command produces the same data:

   ```bash
   python -m ml.toy_simulator --output-dir generated/toy_multiverse --n-scenarios 20
   ```

2. Run the baselines:

   ```bash
   python -m ml.evaluate_baselines --data-dir generated/toy_multiverse --horizon-s 60
   ```

3. Run the first GNN models (GCN, GAT):

   ```bash
   python -m ml.gnn_model --data_dir generated/toy_multiverse --horizon 60 --seeds 3
   ```

Note: argument names are not consistent across files (`--data-dir` vs `--data_dir`). The commands below are therefore given exactly as they were run.

## Modules

| Week | File | Contents |
|---|---|---|
| 1-3 | `data_loader.py` | Loading telemetry and the manifest (`TelemetryDataLoader`) |
| 1-3 | `graph_builder.py` | Network graph construction and feature scaling (`NetworkGraphBuilder`, `FeatureScaler`) |
| 1-3 | `metrics.py` | Classification metrics and early-warning (lead time) metrics |
| 1-3 | `toy_simulator.py` | Toy scenario generator (seeded, reproducible) |
| 1-3 | `evaluate_baselines.py`, `baselines/` | Persistence and LightGBM baselines, simple reference methods |
| 1-3 | `gnn_model.py` | GCN and GAT |
| 4 | `ablation_temporal.py`, `ablation_temporal_v2.py` | Temporal feature ablations; v2 also adds neighbor features |
| 4 | `cv_scenarios.py` | Scenario-level cross-validation |
| 4 | `gnn_variants.py` | GNN variants (SAGE, MLP, etc.) |
| 4 | `gnn_temporal.py` | Temporal (GRU-based) models |
| 5 | `week5_experiments.py` | Raw-history (t-1, t-2) ablation; noise and missing-data robustness |
| 5 | `week5_decision.py` | Decision analysis: cost ratio, prediction horizon, sampling |
| 6 | `week6_experiments.py` | Calibration (Platt, isotonic) and training-time corruption augmentation |
| 6 | `week6_lossset.py` | Feature-set comparison under row loss |
| 6 | `week6_pairs.py` | Paired cost differences for the calibration experiment |
| 7 | `week7_clustered.py` | Clustered row-loss experiment |
| 7 | `week7_crossfit.py` | Cross-fitted calibration |

In-code documentation (docstrings) is mostly in Turkish; argument and variable names are in English.

## Commands that produced the results

The commands below are a record of the runs that produced the result files (taken from the terminal history).

**Weeks 1-3**

```bash
python -m ml.evaluate_baselines --data-dir generated/toy_multiverse --horizon-s 60
python -m ml.gnn_model --data_dir generated/toy_multiverse --horizon 60 --seeds 3
```

**Week 4**

```bash
python -m ml.ablation_temporal --data-dir generated/toy_multiverse --horizon-s 60 --seeds 5
python -m ml.ablation_temporal_v2 --data-dir generated/toy_multiverse --horizon-s 60 --seeds 5
python -m ml.gnn_variants --data_dir generated/toy_multiverse --horizon 60 --seeds 3
python -m ml.gnn_variants --data_dir generated/toy_multiverse --horizon 60 --seeds 3 --models SAGE0 --out sage0.csv
python -m ml.gnn_variants --data_dir generated/toy_multiverse --horizon 60 --seeds 3 --models MLP --hidden 48 --out mlp48.csv
python -m ml.gnn_temporal --data_dir generated/toy_multiverse --horizon 60 --seeds 3 --k 3 --out temporal_k3.csv
python -m ml.gnn_temporal --data_dir generated/toy_multiverse --horizon 60 --seeds 3 --k 5 --models GRU SAGEGRU --out temporal_k5.csv
python -m ml.cv_scenarios --data_dir generated/toy_multiverse --horizon 60 --seeds 2 --out_prefix cv
```

**Week 5**

```bash
python -m ml.week5_experiments raw_history --data_dir generated/toy_multiverse
python -m ml.week5_experiments robustness --data_dir generated/toy_multiverse --reps 1
python -m ml.week5_decision --data_dir generated/toy_multiverse
```

**Week 6**

```bash
python -m ml.week6_experiments calibration --data_dir generated/toy_multiverse --out_dir out
python -m ml.week6_pairs out/week6_calibration_runs.csv
python -m ml.week6_experiments augment --data_dir generated/toy_multiverse --out_dir out
python -m ml.week6_lossset --data_dir generated/toy_multiverse --out_dir out --seeds 1 --reps 1
```

**Week 7 (smoke run only)**

```bash
python -m ml.week7_clustered --seeds 1 --reps 1 --p_levels 0.3 --out_dir out_smoke
```

**Not run:** the options for `week7_crossfit` were taken from its `--help` output; the command has not been run on this machine.

```bash
python -m ml.week7_crossfit --data_dir generated/toy_multiverse --out_dir out
```

## Result files (`ml/results/`)

| Folder | Contents |
|---|---|
| `week3/` | Baseline and first GCN/GAT results (`baseline_results*.csv`, `gnn_results*.csv`) |
| `week4/` | Ablations, GNN variants, temporal models, cross-validation folds (`cv_folds.csv`) |
| `week5/` | Raw-history, robustness and decision-analysis outputs |
| `week6/` | Calibration, corruption augmentation and row-loss results (a copy of the `out/` folder) |
| `week7_smoke/` | Outputs of the `week7_clustered` smoke run |

**Not included in the repository:** `cv_oof.csv` and the `cvtest_*` files (`cv_oof.csv` is about 5 MB and can be regenerated with the command above; `cvtest_*` is a short test run).

By default the commands write their outputs to the current folder, or to the path given with `--out_dir` / `--out` / `--out_prefix`. The reference files in this folder are not affected by re-runs; new outputs appear in the repository root or under `out/`.

## Run notes and known limitations

- **Reduced runs:** Week 6 `week6_lossset` was run with `--seeds 1 --reps 1` (defaults are `--seeds 3 --reps 2`). When re-run with the default settings, the PR-AUC values differed by at most about 0.012. In both runs, the raw t-1, t-2 feature set ("E") gave the highest PR-AUC at all row-loss rates (0.0 / 0.1 / 0.3 / 0.5), so the direction of the result did not change. `week5_experiments robustness` was run with `--reps 1`.
- **`cv_scenarios`:** run with `--seeds 2`. The `cvtest_*` files come from a short test run with `--max_folds 1 --seeds 1 --boot 100` and are not included in the repository.
- **Reproducibility:** the toy data can be regenerated exactly from its seed. Whether model training gives identical numbers on different machines and package versions has not been verified separately.
- **Week 6 `week6_pairs`:** by default it reads `out/week6_calibration_runs.csv` and writes `out/week6_calibration_pairs.csv`.
- **Data scope:** all results are on toy data. Do not expect the numbers to stay the same on real telemetry.

## Next step

Telemetry from the OMNeT++ network model will be fed into this pipeline in the team's shared schema. When the data arrives, schema validation and the baseline runs will be repeated, and the full runs of the Week 7 experiments will be redone on that data.
