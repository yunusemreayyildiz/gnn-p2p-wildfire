"""Week 7: clustered (consecutive + spatially correlated across neighboring nodes) row loss.

Usage (from project root):
    python -m ml.week7_clustered --data_dir generated/toy_multiverse --out_dir out
    python -m ml.week7_clustered --fold_seed 1 --reps 3 --out_dir out_fs1     # robustness repeat

WHY
---
Row loss in Weeks 5 and 6 was independent: each (node, t) row rolled its own die.
In real LoRa, loss is clustered: (a) across consecutive windows (bursts), and (b) together
in neighboring nodes within the same area (shared obstacle, gateway outage). This is the
most direct open limitation of Week 6.

CORRUPTION MODEL
----------------
Gilbert-Elliott: two-state chain (GOOD, BAD); rows are dropped in the BAD state.
  p = marginal loss rate (same values as Weeks 5/6: 0.1, 0.3)
  L = mean BAD-state duration (steps; 1 step = 10 s). b = P(BAD->GOOD) = 1/L,
  a = P(GOOD->BAD) = p*b/(1-p)  =>  stationary BAD probability is exactly p.
Conditions:
  indep  : independent loss from Weeks 5/6 (corrupt, as-is).
  burst  : each node has its own GE chain (consecutive loss; neighbors independent). Marginal = p.
  region : node chain AND region chain; a row is dropped if either is in BAD.
           For both, marginal q = 1 - sqrt(1-p)  =>  total marginal = 1-(1-q)^2 = p.
           Region = spatial grid (--grid x --grid cells; coordinates from nodes.csv).
           Coordinates are used only to generate corruption, not as features.

HYPOTHESES (written BEFORE the run; LightGBM, compared against indep at the same p)
----------------------------------------------------------------------------------------
H0 (control, implementation check). Non-temporal model A uses only the current row, and
   since marginal loss is the same, A's PR-AUC should not change relative to indep (|diff| < ~0.03,
   fold-noise level). If it changes, the marginal rate or corruption code is buggy.
H1. History-using models (B: diff, E: raw t-1,t-2) lose under clustered loss relative to indep,
   because when loss is consecutive, "current empty but history full" becomes rare. Thus
   E - A (temporal gain) will be SMALLER under clustered conditions than indep. region >= burst in severity.
H2. E - B (raw-history advantage) is large under indep (Week 6: +0.18 at 30%) but shrinks under
   clustered loss; i.e., Week 6's "raw history beats diff features" finding depends on loss structure.
H3. Augmentation with independent loss from Week 6 (aug_indep) cannot close the gap against
   clustered training (matched) on a clustered test set: its gain is smaller than its gain under
   indep. Augmentation with clustered copies (aug_clustered) closes most of this gap.
H4 (strata). On "current missing, history (t-1 and t-2) full" rows, E is clearly better than
   on "current missing, history also missing" rows; under clustered conditions, the share of the
   first group shrinks. (After the smoke test, strata were split into 4 classes: t-1 full/t-2
   missing and t-1 missing separately; and matched_x6 mode was added to avoid size confounds.
   Hypotheses were not changed.)

Rejection criteria: for H1/H2, if E-A and E-B being smaller under clustered loss than indep is not
seen in at least 4 of 5 folds; for H3, if aug_indep's gain under clustered loss is >= its indep gain.
"""
from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np
import pandas as pd

from ml.week5_experiments import (
    BACKEND, BASE_FEATURES, KEYS, NOISY_COLS, _reader, ap, build_features, corrupt,
    feature_cols, load_tables,
)
from ml.week6_experiments import AUG_COPIES, predict_mean, setup

MODELS = {"A zamansiz": [], "B d1+d2": ["d1", "d2"], "E ham t-1,t-2": ["l1", "l2"]}
# (ad, tür, p, L)
def make_conditions(ps, L):
    conds = []
    for p in ps:
        conds.append((f"indep p={p:g}", "indep", p, 0.0))
        conds.append((f"burst p={p:g} L={L:g}", "burst", p, L))
        conds.append((f"region p={p:g} L={L:g}", "region", p, L))
    return conds


# ----------------------------------------------------------------------------
# Bozulma üretimi
# ----------------------------------------------------------------------------
def gilbert_elliott(n_chains: int, n_steps: int, p: float, L: float, rng) -> np.ndarray:
    """[n_chains, n_steps] bool; True = KÖTÜ (satır kaybolur). Durağan KÖTÜ olasılığı p."""
    if p <= 0:
        return np.zeros((n_chains, n_steps), bool)
    b = 1.0 / L
    a = min(1.0, p * b / (1.0 - p))
    state = rng.random(n_chains) < p                      # durağan başlangıç
    out = np.zeros((n_chains, n_steps), bool)
    for s in range(n_steps):
        out[:, s] = state
        u = rng.random(n_chains)
        state = np.where(state, u >= b, u < a)
    return out


def region_ids(tel: pd.DataFrame, coords: pd.DataFrame, grid: int) -> np.ndarray:
    """Her telemetri satırı için (senaryo, hücre) tamsayı kimliği."""
    m = tel[["scenario_id", "node_id"]].merge(coords, on=["scenario_id", "node_id"], how="left")
    if m["x"].isna().any():
        raise ValueError("Bazı düğümlerin koordinatı yok (nodes.csv).")
    lo, hi = m["x"].min(), m["x"].max()
    lo_y, hi_y = m["y"].min(), m["y"].max()
    cx = np.minimum(((m["x"] - lo) / (hi - lo + 1e-9) * grid).astype(int), grid - 1)
    cy = np.minimum(((m["y"] - lo_y) / (hi_y - lo_y + 1e-9) * grid).astype(int), grid - 1)
    cell = (cx * grid + cy).to_numpy()
    return pd.factorize(tel["scenario_id"].astype(str) + "_" + pd.Series(cell).astype(str).to_numpy())[0]


def load_coords(data_dir, manifest) -> pd.DataFrame:
    frames = []
    for _, r in manifest[["scenario_id", "deployment_id"]].iterrows():
        n = pd.read_csv(Path(data_dir) / "deployments" / str(r["deployment_id"]) / "nodes.csv")
        n = n[["node_id", "x", "y"]].copy()
        n["scenario_id"] = r["scenario_id"]
        frames.append(n)
    return pd.concat(frames, ignore_index=True)


def corrupt_clustered(tel, kind, p, L, rng, scale, coords=None, grid=2):
    """Kümeli satır kaybı. `tel` (scenario, node, t) sıralı olmalı. Dönüş: corrupt() ile aynı biçim."""
    out = tel[KEYS + BASE_FEATURES].copy()
    if kind == "indep":
        return corrupt(tel, 0.0, p, rng, scale)
    q = p if kind == "burst" else 1.0 - np.sqrt(1.0 - p)
    g = tel.groupby(["scenario_id", "node_id"], sort=False)
    step = g.cumcount().to_numpy()                               # 0..n_steps-1 (düzenli ızgara varsayımı)
    n_steps = int(step.max()) + 1
    chain = pd.factorize(tel["scenario_id"].astype(str) + "_" + tel["node_id"].astype(str))[0]
    lost = gilbert_elliott(chain.max() + 1, n_steps, q, L, rng)[chain, step]
    if kind == "region":
        rid = region_ids(tel, coords, grid)
        tstep = tel.groupby("scenario_id", sort=False)["t"].rank(method="dense").to_numpy().astype(int) - 1
        lost_r = gilbert_elliott(rid.max() + 1, int(tstep.max()) + 1, q, L, rng)[rid, tstep]
        lost = lost | lost_r
    out.loc[lost, BASE_FEATURES] = np.nan
    return out


def lost_mask(c: pd.DataFrame) -> np.ndarray:
    """battery_j hiçbir zaman doğal NaN olmadığı için, 13 özelliğin hepsi NaN = kayıp satır."""
    return c[BASE_FEATURES].isna().all(axis=1).to_numpy()


def strata(tel: pd.DataFrame, lost: np.ndarray) -> np.ndarray:
    """0: o an dolu; 1: o an kayıp, t-1 ve t-2 dolu; 2: o an kayıp, t-1 dolu ama t-2 eksik/yok;
    3: o an kayıp ve t-1 eksik/yok."""
    s = pd.Series(lost, index=tel.index)
    g = s.groupby([tel["scenario_id"], tel["node_id"]], sort=False)
    ok1 = g.shift(1).eq(False).to_numpy()
    ok2 = g.shift(2).eq(False).to_numpy()
    out = np.where(~lost, 0, np.where(ok1 & ok2, 1, np.where(ok1, 2, 3)))
    return out


# ----------------------------------------------------------------------------
# Deney
# ----------------------------------------------------------------------------
def run(args) -> None:
    tel, folds, ev, y_all, fire_all, seeds = setup(args)
    manifest, _, _ = load_tables(args.data_dir, reader=_reader(args))
    coords = load_coords(args.data_dir, manifest)
    alive = tel["is_alive"].to_numpy()
    scale = {c: float(np.nanstd(tel.loc[alive, c].to_numpy(float))) for c in NOISY_COLS}
    conds = make_conditions(args.p_levels, args.burst_len)
    print(f"Model: {BACKEND}; seed: {seeds}; tekrar: {args.reps}; fold_seed: {args.fold_seed}")

    feats_clean = build_features(tel)

    # --- bozulmuş tablolar (test ve eşleşmiş eğitim için) ---
    bad = {}
    diag = []
    for ci, (name, kind, p, L) in enumerate(conds):
        for rep in range(args.reps):
            rng = np.random.default_rng(31000 + 1000 * rep + 10 * ci)
            c = corrupt_clustered(tel, kind, p, L, rng, scale, coords, args.grid)
            lm = lost_mask(c)
            st = strata(tel, lm)
            bad[(name, rep)] = (build_features(c), lm, st)
            e = ev
            diag.append({"kosul": name, "rep": rep, "gerceklesen_kayip": lm[e].mean(),
                         "P(t-1 kayip | simdi kayip)": float(pd.Series(lm).groupby([tel["scenario_id"], tel["node_id"]], sort=False).shift(1)[lm & e].mean()),
                         "pay_simdi_kayip_gecmis_dolu": float((st[e] == 1).mean()),
                         "pay_t1_dolu_t2_eksik": float((st[e] == 2).mean()),
                         "pay_t1_eksik": float((st[e] == 3).mean())})
    diag = pd.DataFrame(diag).groupby("kosul", sort=False).mean(numeric_only=True).drop(columns="rep")

    # --- eşit boyutlu eşleşmiş eğitim: aynı koşulun 6 bağımsız gerçekleşmesi (artırmayla aynı satır sayısı) ---
    bad6 = {}
    for ci, (name, kind, p, L) in enumerate(conds):
        for rep in range(args.reps):
            bad6[(name, rep)] = [build_features(corrupt_clustered(
                tel, kind, p, L, np.random.default_rng(61000 + 1000 * rep + 10 * ci + j), scale, coords, args.grid))
                for j in range(6)]

    # --- artırma kopyaları ---
    aug_ind = []
    for j, (a, p) in enumerate(AUG_COPIES):                 # Hafta 6 ile aynı kopyalar/tohumlar
        aug_ind.append(build_features(corrupt(tel, a, p, np.random.default_rng(90000 + j), scale)))
    aug_clu = []
    for j, (kind, p) in enumerate([("burst", 0.1), ("burst", 0.3), ("region", 0.1), ("region", 0.3)]):
        c = corrupt_clustered(tel, kind, p, args.burst_len, np.random.default_rng(95000 + j), scale, coords, args.grid)
        aug_clu.append(build_features(c))

    rows = []
    oof = {}                                                # (model, kosul, rep, mod) -> tahmin (tüm satırlar)
    for f in folds:
        tr = ev & np.isin(fire_all, list(f["train"]))
        te = ev & np.isin(fire_all, list(f["test"]))
        for mname, suf in MODELS.items():
            cols = feature_cols(suf)
            Xc = feats_clean.loc[tr, cols].to_numpy(float)
            ytr = y_all[tr]
            Xai = np.vstack([Xc] + [fa.loc[tr, cols].to_numpy(float) for fa in aug_ind])
            yai = np.concatenate([ytr] * (1 + len(aug_ind)))
            Xac = np.vstack([Xc] + [fa.loc[tr, cols].to_numpy(float) for fa in aug_clu])
            yac = np.concatenate([ytr] * (1 + len(aug_clu)))
            keys = list(bad.keys())
            Xtes = [bad[k][0].loc[te, cols].to_numpy(float) for k in keys]
            preds = {"temiz": predict_mean(Xc, ytr, Xtes, seeds),
                     "aug_bagimsiz": predict_mean(Xai, yai, Xtes, seeds),
                     "aug_kumeli": predict_mean(Xac, yac, Xtes, seeds)}
            matched = [predict_mean(bad[k][0].loc[tr, cols].to_numpy(float), ytr,
                                    [bad[k][0].loc[te, cols].to_numpy(float)], seeds)[0] for k in keys]
            preds["esles"] = matched
            preds["esles_x6"] = [predict_mean(
                np.vstack([fb.loc[tr, cols].to_numpy(float) for fb in bad6[k]]), np.concatenate([ytr] * 6),
                [bad[k][0].loc[te, cols].to_numpy(float)], seeds)[0] for k in keys]
            for mode, plist in preds.items():
                for k, pk in zip(keys, plist):
                    rows.append({"model": mname, "kosul": k[0], "rep": k[1], "fold": f["fold"],
                                 "mod": mode, "pr_auc": ap(y_all[te], pk)})
                    arr = oof.setdefault((mname, k[0], k[1], mode), np.full(len(tel), np.nan))
                    arr[te] = pk
        print(f"  tur {f['fold']} tamam")

    runs = pd.DataFrame(rows)
    pf = runs.groupby(["model", "kosul", "mod", "fold"], as_index=False)["pr_auc"].mean()
    wide = pf.pivot_table(index=["kosul", "mod", "fold"], columns="model", values="pr_auc").reset_index()
    wide["E-A"] = wide["E ham t-1,t-2"] - wide["A zamansiz"]
    wide["E-B"] = wide["E ham t-1,t-2"] - wide["B d1+d2"]
    # indep ile eşleştirilmiş fark (aynı p, aynı mod, aynı fold)
    wide["p"] = wide["kosul"].str.extract(r"p=([0-9.]+)").astype(float)
    base = wide[wide["kosul"].str.startswith("indep")].set_index(["p", "mod", "fold"])
    for c in ["A zamansiz", "B d1+d2", "E ham t-1,t-2", "E-A", "E-B"]:
        wide[f"d_{c}_vs_indep"] = [r[c] - base.loc[(r["p"], r["mod"], r["fold"]), c] for _, r in wide.iterrows()]
    agg = {c: (c, "mean") for c in ["A zamansiz", "B d1+d2", "E ham t-1,t-2", "E-A", "E-B"]}
    for c in ["A zamansiz", "E-A", "E-B"]:
        agg[f"d_{c}"] = (f"d_{c}_vs_indep", "mean")
        agg[f"d_{c}_neg_tur"] = (f"d_{c}_vs_indep", lambda s: f"{int((s < 0).sum())}/{len(s)}")
    summ = wide.groupby(["mod", "kosul"], sort=False).agg(**agg).reset_index()

    # strata: tüm foldların OOF tahminleri havuzlanır
    srows = []
    for (mname, kosul, rep, mode), arr in oof.items():
        lm, st = bad[(kosul, rep)][1], bad[(kosul, rep)][2]
        for sid, sname in [(0, "simdi dolu"), (1, "simdi kayip, t-1 ve t-2 dolu"),
                            (2, "simdi kayip, t-1 dolu, t-2 eksik"), (3, "simdi kayip, t-1 eksik")]:
            m = ev & ~np.isnan(arr) & (st == sid)
            srows.append({"model": mname, "kosul": kosul, "mod": mode, "strata": sname, "satir": int(m.sum()),
                          "pozitif": int(y_all[m].sum()), "pr_auc": ap(y_all[m], arr[m]) if m.sum() else np.nan})
    st_df = pd.DataFrame(srows).groupby(["model", "kosul", "mod", "strata"], sort=False).agg(
        satir=("satir", "mean"), pozitif=("pozitif", "mean"), pr_auc=("pr_auc", "mean")).reset_index()

    out = Path(args.out_dir); out.mkdir(parents=True, exist_ok=True)
    runs.to_csv(out / "week7_clustered_runs.csv", index=False)
    summ.round(4).to_csv(out / "week7_clustered_summary.csv", index=False)
    st_df.round(4).to_csv(out / "week7_clustered_strata.csv", index=False)
    diag.round(4).to_csv(out / "week7_clustered_diag.csv")
    pd.set_option("display.width", 250, "display.max_columns", None)
    print("\n=== Bozulma tanisi (gerceklesen oranlar) ===")
    print(diag.round(3).to_string())
    for mode in ["temiz", "esles", "esles_x6", "aug_bagimsiz", "aug_kumeli"]:
        print(f"\n=== PR-AUC (egitim modu = {mode}) ===")
        print(summ[summ["mod"] == mode].drop(columns="mod").round(3).to_string(index=False))
    print("\n=== Strata (esles egitim; PR-AUC, satir ve pozitif tur/rep ortalamasi) ===")
    print(st_df[st_df["mod"] == "esles"].drop(columns="mod").round(3).to_string(index=False))
    print(f"\nKaydedildi: {out.resolve()}")


def main() -> None:
    ap_ = argparse.ArgumentParser(description="Hafta 7: kümeli satır kaybı")
    ap_.add_argument("--data_dir", default="generated/toy_multiverse")
    ap_.add_argument("--horizon", type=float, default=60.0)
    ap_.add_argument("--n_folds", type=int, default=5)
    ap_.add_argument("--fold_seed", type=int, default=0)
    ap_.add_argument("--seeds", type=int, default=3)
    ap_.add_argument("--out_dir", default=".")
    ap_.add_argument("--pickle_data", action="store_true")
    ap_.add_argument("--reps", type=int, default=2, help="test bozulması tekrar sayısı")
    ap_.add_argument("--p_levels", type=float, nargs="+", default=[0.1, 0.3])
    ap_.add_argument("--burst_len", type=float, default=3.0, help="ortalama kötü-durum süresi (adım; 10 s)")
    ap_.add_argument("--grid", type=int, default=2, help="bölge ızgarası (grid x grid hücre)")
    run(ap_.parse_args())


if __name__ == "__main__":
    main()