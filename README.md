# Dashboard Business Intelligence X Stationery

Dashboard satu halaman (Streamlit) untuk analisis portofolio produk (ABC Pareto),
segmentasi pelanggan (RFM + K-Means), dan analisis silang keduanya.

## Menjalankan

```powershell
# sekali saja: buat virtual environment dan install pustaka
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt

# jalankan dashboard, lalu buka http://localhost:8501 di browser
.venv\Scripts\streamlit run app.py
```

## Struktur

- `app.py`: penyajian dashboard: tata letak halaman, filter tanggal, Import Data, Export Laporan, dan dialog.
- `src/dashboard_data.py`: kueri KPI, ringkasan kelas ABC & segmen, profil segmen, format angka, ekspor .xlsx.
- `src/ui_components.py`: CSS, komponen tampilan, grafik Pareto (Matplotlib), dan heatmap (Seaborn).
- `src/data_cleaning.py`: pemeriksaan struktur berkas dan transformasi data ke staging (Parquet).
- `src/abc_pareto.py`: kelas ABC per produk induk.
- `src/rfm_kmeans.py`: nilai RFM, evaluasi k (Elbow & Silhouette), K-Means, dan nama segmen.
  Jalankan `python src/rfm_kmeans.py` untuk melihat tabel SSE & Silhouette k = 2..8.
- `src/cross_analysis.py`: tabulasi silang, proporsi belanja, Top 5 produk per segmen, dan rincian variasi.
- `src/db_connection.py`: koneksi ke PostgreSQL berdasarkan file `.env`.
- `src/data_loader.py`: memuat staging ke data mart, lalu menghitung ulang kelas ABC dan segmen.
- `sql/schema.sql`: DDL star schema (fact_sales, dim_customer, dim_product, dim_date).
- `.streamlit/config.toml`: tema dan batas ukuran unggahan.

## Alur data

```
data/00_raw/      laporan penjualan Shopee mentah (.csv/.xlsx)
      │  python -m src.data_cleaning
      ▼
data/01_staging/  data_shopee_clean.parquet (hasil transformasi, termasuk Product_ID & Variation_ID)
      │  python -m src.data_loader (memuat fakta & dimensi, lalu abc_pareto + rfm_kmeans)
      ▼
data mart PostgreSQL ──► dashboard
```

Seluruh nilai dashboard (KPI, kelas ABC, segmen, analisis silang, Top 5, rincian variasi, dan Export)
dihitung melalui kueri SQL ke data mart sesuai rentang tanggal, lalu disimpan di cache Streamlit per rentang.
Fungsi kuerinya ada di `src/dashboard_data.py` (`query_*`) dan `src/cross_analysis.py` (`query_*`).
