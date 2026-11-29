from typing import Dict, Tuple

import numpy as np
import pandas as pd
from sklearn.cluster import KMeans
from sklearn.metrics import silhouette_score
from sklearn.preprocessing import StandardScaler

KMEANS_PARAMETERS = dict(
    init="k-means++",
    n_init=10,
    max_iter=300,
    random_state=42,
)
K_RANGE = range(2, 9)

# ditetapkan dari elbow + silhouette pada data awal, dipakai ulang pada setiap pemodelan
K_FINAL = 4

# silhouette dihitung pada sampel acak 10.000 pelanggan agar waktu komputasi tidak
# terlalu lama, diulang pada 10 sampel berbeda lalu dirata-rata
SILHOUETTE_SAMPLE_SIZE = 10000
SILHOUETTE_REPEATS = 10

RFM_FEATURES = ["Recency_Days", "Frequency", "Monetary"]

# kamus nama segmen: pola (recency, frequency, monetary) terhadap rata-rata
# seluruh pelanggan. "+" berarti lebih baik dari rata-rata (recency lebih kecil,
# frequency & monetary lebih besar). satu nama mewakili satu strategi promosi,
# sehingga beberapa pola dapat berbagi nama.
SEGMENT_NAME_DICTIONARY = {
    ("+", "+", "+"): "Pelanggan Setia Aktif",
    ("+", "+", "-"): "Pelanggan Setia Aktif",
    ("-", "+", "+"): "Pelanggan Setia Mulai Pasif",
    ("-", "+", "-"): "Pelanggan Setia Mulai Pasif",
    ("+", "-", "+"): "Pelanggan Baru",
    ("+", "-", "-"): "Pelanggan Baru",
    ("-", "-", "+"): "Pelanggan Pasif Bernilai Tinggi",
    ("-", "-", "-"): "Pelanggan Pasif Bernilai Rendah",
}


def compute_rfm(transactions: pd.DataFrame) -> pd.DataFrame:
    """
    recency   = tanggal transaksi terakhir pada data - tanggal pesanan terakhir
                pelanggan (hari)
    frequency = jumlah nomor pesanan unik pelanggan
    monetary  = jumlah pendapatan seluruh baris transaksi pelanggan
    pelanggan tanpa identitas tidak diikutsertakan.
    """
    # hanya pelanggan teridentifikasi
    is_identified = ~transactions["Is_Unidentified"].astype(bool)
    identified = transactions[is_identified]

    # tanggal acuan = tanggal transaksi terakhir pada data
    order_dates = identified["Waktu Pesanan Dibuat"].dt.normalize()
    reference_date = order_dates.max()

    # tanggal pesanan terakhir, frequency, dan monetary per pelanggan
    identified = identified.assign(Order_Date=order_dates)
    rfm = identified.groupby("Customer_ID").agg(
        Last_Order_Date=("Order_Date", "max"),
        Frequency=("No. Pesanan", "nunique"),
        Monetary=("Item_Revenue", "sum"),
    )
    rfm = rfm.reset_index()

    # recency = tanggal acuan - tanggal pesanan terakhir pelanggan (hari)
    days_since_last_order = reference_date - rfm["Last_Order_Date"]
    rfm["Recency_Days"] = days_since_last_order.dt.days

    return rfm[["Customer_ID"] + RFM_FEATURES]


def scale_features(rfm: pd.DataFrame) -> Tuple[np.ndarray, StandardScaler]:
    """transformasi ln(x + 1) lalu standardisasi z-score."""
    # transformasi logaritmik untuk mengurangi kemencengan distribusi
    log_features = np.log1p(rfm[RFM_FEATURES])

    # standardisasi z-score
    scaler = StandardScaler()
    scaled_features = scaler.fit_transform(log_features)
    return scaled_features, scaler


def evaluate_optimal_k(
    scaled_features: np.ndarray,
    k_range: range = K_RANGE,
) -> pd.DataFrame:
    """
    sse (elbow method) dan koefisien silhouette (rata-rata, minimum, maksimum
    dari beberapa sampel) per k.
    """
    rows = []
    for k in k_range:
        # sse (inertia) untuk elbow method
        model = KMeans(n_clusters=k, **KMEANS_PARAMETERS).fit(scaled_features)

        # koefisien silhouette pada beberapa sampel acak
        silhouettes = []
        for seed in range(SILHOUETTE_REPEATS):
            score = silhouette_score(
                scaled_features,
                model.labels_,
                sample_size=SILHOUETTE_SAMPLE_SIZE,
                random_state=seed,
            )
            silhouettes.append(score)

        rows.append({
            "k": k,
            "SSE": model.inertia_,
            "Silhouette": np.mean(silhouettes),
            "Silhouette_Minimum": np.min(silhouettes),
            "Silhouette_Maximum": np.max(silhouettes),
        })

    return pd.DataFrame(rows)


def assign_segment_labels(
    cluster_means: pd.DataFrame,
    overall_means: pd.Series,
) -> Tuple[Dict[int, str], Dict[int, str]]:
    """
    menamai klaster berdasarkan profilnya, bukan nomor klaster (nomor klaster
    dapat berubah saat pemodelan dijalankan ulang).
    """
    # kode segmen S1..Sk diurutkan dari rata-rata monetary tertinggi ke terendah
    sorted_means = cluster_means.sort_values(
        ["Monetary", "Recency_Days"],
        ascending=[False, True],
    )
    ordered_clusters = sorted_means.index
    codes = {}
    for position, cluster in enumerate(ordered_clusters):
        codes[cluster] = f"S{position + 1}"

    # pola r, f, m klaster terhadap rata-rata seluruh pelanggan, lalu nama dari kamus
    names = {}
    for cluster in ordered_clusters:
        means = cluster_means.loc[cluster]
        is_recent = means["Recency_Days"] < overall_means["Recency_Days"]
        is_frequent = means["Frequency"] > overall_means["Frequency"]
        is_high_value = means["Monetary"] > overall_means["Monetary"]

        recency_sign = "+" if is_recent else "-"
        frequency_sign = "+" if is_frequent else "-"
        monetary_sign = "+" if is_high_value else "-"
        pattern = (recency_sign, frequency_sign, monetary_sign)
        names[cluster] = SEGMENT_NAME_DICTIONARY[pattern]

    # pemecah seri: nama kembar dibedakan berdasarkan urutan monetary
    for name in set(names.values()):
        duplicates = [cluster for cluster in ordered_clusters if names[cluster] == name]
        if len(duplicates) > 1:
            for position, cluster in enumerate(duplicates):
                names[cluster] = f"{name} (Belanja Tertinggi ke-{position + 1})"

    return codes, names


def calculate_rfm_kmeans(
    transactions: pd.DataFrame,
    cluster_count: int = K_FINAL,
) -> pd.DataFrame:
    """
    input : seluruh data transaksi.
    output: nilai rfm, nomor klaster, kode segmen, dan nama segmen setiap
            pelanggan teridentifikasi.
    """
    # perhitungan nilai rfm per pelanggan
    rfm = compute_rfm(transactions)

    # transformasi logaritmik dan standardisasi z-score
    scaled_features, _ = scale_features(rfm)

    # pengelompokan k-means dengan k = K_FINAL
    model = KMeans(n_clusters=cluster_count, **KMEANS_PARAMETERS)
    rfm["Cluster"] = model.fit_predict(scaled_features)

    # profiling dan penamaan segmen berdasarkan rata-rata nilai asli rfm
    cluster_means = rfm.groupby("Cluster")[RFM_FEATURES].mean()
    overall_means = rfm[RFM_FEATURES].mean()
    codes, names = assign_segment_labels(cluster_means, overall_means)

    rfm["Segment_Code"] = rfm["Cluster"].map(codes)
    segment_names = rfm["Cluster"].map(names)
    rfm["Segment_Name"] = "Segmen " + rfm["Segment_Code"] + " (" + segment_names + ")"

    return rfm


if __name__ == "__main__":
    import os
    import sys

    project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    sys.path.insert(0, project_root)
    from src.data_cleaning import load_staging

    staging = load_staging()
    features, _ = scale_features(compute_rfm(staging))
    evaluation = evaluate_optimal_k(features)
    print("Evaluasi jumlah klaster (Elbow & Silhouette):")
    print(evaluation.to_string(index=False))

    result = calculate_rfm_kmeans(staging)
    profile = result.groupby("Segment_Name")[RFM_FEATURES].agg(["mean", "median"])
    print(f"\nProfil segmen (k = {K_FINAL}):")
    print(profile.round(1).to_string())
