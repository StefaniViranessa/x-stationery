# Dashboard Business Intelligence X Stationery

Dashboard satu halaman (Streamlit) untuk analisis portofolio produk (ABC Pareto),
segmentasi pelanggan (RFM + K-Means), dan analisis silang keduanya. Data berasal dari
laporan penjualan Shopee Seller Centre, disimpan pada data mart PostgreSQL (star schema),
dan dijalankan secara lokal oleh satu pengguna (pemilik toko) tanpa login.

## Prasyarat

- Windows 10/11
- Python 3.11 (pustaka pada `requirements.txt` dikunci untuk versi ini)
- PostgreSQL (diuji pada versi 18.1) dan pgAdmin 4
- Google Chrome

## Instalasi

1. Buat basis data `x_stationery` di PostgreSQL, misalnya melalui pgAdmin 4.
2. Buka Query Tool pada basis data tersebut, lalu jalankan `sql/schema.sql` untuk membuat
   tabel `fact_sales`, `dim_customer`, `dim_product`, dan `dim_date`.
3. Buat berkas `.env` di folder utama proyek (sejajar dengan `app.py`) dengan isi berikut,
   lalu sesuaikan nilainya. Kelima variabel wajib diisi.

   ```
   DB_HOST=localhost
   DB_PORT=5432
   DB_NAME=x_stationery
   DB_USER=postgres
   DB_PASSWORD=isi_kata_sandi_postgresql
   ```

4. Buat virtual environment dan install pustaka (sekali saja), dari folder utama proyek:

   ```powershell
   python -m venv .venv
   .venv\Scripts\python -m pip install -r requirements.txt
   ```

5. Uji koneksi ke basis data:

   ```powershell
   .venv\Scripts\python -m src.db_connection
   ```

   Hasilnya menampilkan versi PostgreSQL dan keempat tabel. Jika tabel belum muncul,
   ulangi langkah 2.

## Menjalankan

```powershell
.venv\Scripts\streamlit run app.py
```

Dashboard terbuka di http://localhost:8501. PostgreSQL harus sudah berjalan sebelum
perintah ini dijalankan.

## Memuat data

- Jika data mart masih kosong, klik **Import Data**, lalu unggah laporan penjualan
  Shopee Seller Centre (.csv atau .xlsx).
- Sistem memeriksa kelengkapan atribut berkas. Jika ada atribut yang tidak ditemukan,
  nama atribut tersebut ditampilkan dan data tidak dimuat.
- Setelah data dimuat, kelas ABC dan segmen pelanggan dihitung ulang secara otomatis
  menggunakan seluruh data pada data mart.
- Unggahan ulang periode yang sama tidak menghasilkan data ganda, karena baris lama dari
  nomor pesanan yang sama dihapus sebelum data baru dimuat.

## Kendala umum

| Kendala | Penyebab dan penanganan |
|---|---|
| Dashboard gagal terhubung ke basis data | PostgreSQL belum berjalan, atau isi `.env` tidak sesuai. Jalankan langkah 5 pada Instalasi untuk memeriksa. |
| Muncul pesan kredensial belum lengkap | Salah satu dari lima variabel pada `.env` kosong atau tidak ada. |
| Import Data menolak berkas | Format bukan .csv/.xlsx, atau atribut wajib tidak ditemukan pada baris judul kolom. |
| Dashboard kosong | Data mart belum berisi data. Muat data melalui Import Data. |

## Struktur

- `app.py`: penyajian dashboard: tata letak halaman, filter tanggal, Import Data, Export Laporan, dan dialog.
- `src/dashboard_data.py`: kueri KPI, ringkasan kelas ABC & segmen, profil segmen, format angka, ekspor .xlsx.
- `src/ui_components.py`: CSS, komponen tampilan, grafik Pareto (Matplotlib), dan heatmap (Seaborn).
- `src/data_cleaning.py`: pemeriksaan struktur berkas dan transformasi data ke staging (Parquet).
- `src/abc_pareto.py`: kelas ABC per produk induk.
- `src/rfm_kmeans.py`: nilai RFM, evaluasi k (Elbow & Silhouette), K-Means, dan nama segmen.
  Jalankan `python -m src.rfm_kmeans` untuk melihat tabel SSE & Silhouette k = 2..8.
- `src/cross_analysis.py`: tabulasi silang, proporsi belanja, Top 5 produk per segmen, dan rincian variasi.
- `src/db_connection.py`: koneksi ke PostgreSQL berdasarkan file `.env`.
- `src/data_loader.py`: memuat staging ke data mart, lalu menghitung ulang kelas ABC dan segmen.
- `sql/schema.sql`: DDL star schema (fact_sales, dim_customer, dim_product, dim_date).
- `.streamlit/config.toml`: tema dan batas ukuran unggahan.

## Alur data

```
laporan penjualan Shopee (.csv/.xlsx)
      │  Import Data (atau python -m src.data_loader, khusus pengembang)
      ▼
data/01_staging/  data_shopee_clean.parquet (hasil transformasi, termasuk Product_ID & Variation_ID)
      │  data_loader: memuat fakta & dimensi, lalu abc_pareto + rfm_kmeans
      ▼
data mart PostgreSQL ──► dashboard
```

Perintah `python -m src.data_cleaning` dan `python -m src.data_loader` membaca berkas
`data/00_raw/2025_2026_Order_to_Ship.csv`. Folder `data/` tidak disertakan di repositori
karena berisi data penjualan mitra, sehingga kedua perintah ini hanya untuk pengembang yang
memiliki berkas tersebut. Pengguna cukup memuat data melalui tombol Import Data.

Seluruh nilai dashboard (KPI, kelas ABC, segmen, analisis silang, Top 5, rincian variasi, dan Export)
dihitung melalui kueri SQL ke data mart sesuai rentang tanggal, lalu disimpan di cache Streamlit per rentang.
Fungsi kuerinya ada di `src/dashboard_data.py` (`query_*`) dan `src/cross_analysis.py` (`query_*`).
