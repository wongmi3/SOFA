"""
Unsupervised clusterer.

Finds natural groupings in the order flow feature space.
No labels needed. No prior knowledge of what patterns look like.

Three algorithms available:
  KMeans      — fast, finds spherical clusters, good starting point
  GMM         — soft assignments, handles overlapping clusters better
  DBSCAN      — finds dense regions + labels noise, no k needed

After clustering, each cluster is described in plain English
by comparing its feature means to the global average.
"""

from __future__ import annotations
import numpy as np
import pandas as pd
from sklearn.cluster import KMeans, DBSCAN
from sklearn.mixture import GaussianMixture
from sklearn.preprocessing import RobustScaler
from sklearn.decomposition import PCA

from features import FEATURE_COLS


# Human-readable descriptions of what each feature means
# Used to auto-name clusters after fitting
FEATURE_DESCRIPTIONS = {
    "f_price_momentum":  ("price falling fast", "price rising fast"),
    "f_price_range_n":   ("tight range", "wide range"),
    "f_delta_short":     ("heavy selling pressure", "heavy buying pressure"),
    "f_delta_med":       ("sustained sellers", "sustained buyers"),
    "f_delta_accel":     ("delta decelerating", "delta accelerating"),
    "f_vol_ratio_now":   ("low volume", "volume spike"),
    "f_vol_ratio_short": ("quiet tape", "active tape"),
    "f_imbalance_now":   ("ask-side dominant", "bid-side dominant"),
    "f_imbalance_trend": ("imbalance shifting ask", "imbalance shifting bid"),
    "f_book_depth":      ("ask-heavy book", "bid-heavy book"),
    "f_book_stability":  ("book being consumed", "stable book"),
    "f_avr_now":         ("light absorption", "strong absorption"),
    "f_avr_spike":       ("normal flow", "absorption spike"),
    "f_iceberg_score":   ("transparent book", "hidden order activity"),
    "f_book_refresh":    ("book not refreshing", "book refreshing fast"),
    "f_delta_div":       ("delta confirms price", "delta diverging from price"),
}


class OrderFlowClusterer:

    def __init__(self, n_clusters: int = 8, algorithm: str = "kmeans", seed: int = 42):
        self.n_clusters = n_clusters
        self.algorithm  = algorithm
        self.seed       = seed
        self.scaler     = RobustScaler()
        self.pca        = PCA(n_components=8, random_state=seed)
        self.model      = None
        self.cluster_descriptions: dict[int, str] = {}
        self.cluster_stats: pd.DataFrame | None   = None

    def fit(self, features_df: pd.DataFrame) -> np.ndarray:
        """Scale, reduce, cluster. Returns integer cluster labels."""
        X = features_df[FEATURE_COLS].values
        X_scaled = self.scaler.fit_transform(X)
        X_pca    = self.pca.fit_transform(X_scaled)

        var_explained = self.pca.explained_variance_ratio_.cumsum()
        print(f"PCA: 8 components explain {var_explained[-1]:.1%} of variance")

        if self.algorithm == "kmeans":
            self.model = KMeans(
                n_clusters=self.n_clusters,
                random_state=self.seed, n_init=10, max_iter=300
            )
            labels = self.model.fit_predict(X_pca)

        elif self.algorithm == "gmm":
            self.model = GaussianMixture(
                n_components=self.n_clusters,
                random_state=self.seed, n_init=3, max_iter=200
            )
            labels = self.model.fit_predict(X_pca)

        elif self.algorithm == "dbscan":
            self.model = DBSCAN(eps=0.8, min_samples=30, n_jobs=-1)
            labels = self.model.fit_predict(X_pca)
            n_found = len(set(labels)) - (1 if -1 in labels else 0)
            noise   = (labels == -1).sum()
            print(f"DBSCAN: found {n_found} clusters, {noise} noise points "
                  f"({noise/len(labels):.1%})")

        else:
            raise ValueError(f"Unknown algorithm: {self.algorithm}")

        # Attach labels to feature df
        features_df = features_df.copy()
        features_df["cluster"] = labels

        # Compute per-cluster feature means and auto-describe
        self._describe_clusters(features_df)
        self.cluster_stats = self._compute_cluster_stats(features_df)

        return labels

    def predict(self, features_df: pd.DataFrame) -> np.ndarray:
        """Assign new snapshots to existing clusters."""
        X        = features_df[FEATURE_COLS].values
        X_scaled = self.scaler.transform(X)
        X_pca    = self.pca.transform(X_scaled)
        if self.algorithm == "dbscan":
            raise NotImplementedError("DBSCAN doesn't support predict — use fit on full data")
        return self.model.predict(X_pca)

    def _describe_clusters(self, df: pd.DataFrame) -> None:
        """
        Auto-generate a plain English description for each cluster
        by finding which features deviate most from the global mean.
        """
        global_mean = df[FEATURE_COLS].mean()
        global_std  = df[FEATURE_COLS].std().replace(0, 1)

        for cid in sorted(df["cluster"].unique()):
            if cid == -1:
                self.cluster_descriptions[-1] = "noise / unclassified"
                continue

            grp  = df[df["cluster"] == cid]
            mean = grp[FEATURE_COLS].mean()
            z    = (mean - global_mean) / global_std   # z-score vs global

            # Pick top 3 most distinctive features
            top = z.abs().nlargest(4)
            tags = []
            for feat, score in top.items():
                lo_desc, hi_desc = FEATURE_DESCRIPTIONS.get(feat, (f"low {feat}", f"high {feat}"))
                tags.append(hi_desc if score > 0 else lo_desc)

            self.cluster_descriptions[cid] = " + ".join(tags[:3])

        print(f"\nCluster descriptions:")
        for cid, desc in sorted(self.cluster_descriptions.items()):
            n = (df["cluster"] == cid).sum()
            print(f"  Cluster {cid:2d} ({n:5,} pts): {desc}")

    def _compute_cluster_stats(self, df: pd.DataFrame) -> pd.DataFrame:
        rows = []
        for cid in sorted(df["cluster"].unique()):
            grp = df[df["cluster"] == cid]
            row = {"cluster": cid, "n": len(grp),
                   "description": self.cluster_descriptions.get(cid, "")}
            for f in FEATURE_COLS:
                row[f"mean_{f}"] = round(grp[f].mean(), 3)
            rows.append(row)
        return pd.DataFrame(rows)

    def find_optimal_k(
        self, features_df: pd.DataFrame, k_range: range = range(4, 16)
    ) -> int:
        """
        Elbow method: find k that balances inertia reduction vs complexity.
        Only for KMeans.
        """
        print("Finding optimal k (elbow method)...")
        X        = features_df[FEATURE_COLS].values
        X_scaled = self.scaler.fit_transform(X)
        X_pca    = self.pca.fit_transform(X_scaled)

        inertias = []
        for k in k_range:
            km = KMeans(n_clusters=k, random_state=self.seed, n_init=5)
            km.fit(X_pca)
            inertias.append(km.inertia_)

        # Find elbow: largest drop in inertia gain
        diffs  = np.diff(inertias)
        diffs2 = np.diff(diffs)
        elbow  = list(k_range)[np.argmax(np.abs(diffs2)) + 1]

        print(f"  k range: {list(k_range)}")
        print(f"  inertias: {[round(x) for x in inertias]}")
        print(f"  Suggested k: {elbow}")
        return elbow
