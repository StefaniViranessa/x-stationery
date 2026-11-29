import hashlib
import io
import re
from pathlib import Path
from typing import Optional, Tuple

import numpy as np
import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parent.parent
RAW_PATH = PROJECT_ROOT / "data" / "00_raw" / "2025_2026_Order_to_Ship.csv"
STAGING_PATH = PROJECT_ROOT / "data" / "01_staging" / "data_shopee_clean.parquet"

# atribut wajib pada berkas yang diunggah
REQUIRED_COLUMNS = [
    "No. Pesanan",
    "Status Pesanan",
    "Waktu Pesanan Dibuat",
    "Username (Pembeli)",
    "Nama Produk",
    "Nama Variasi",
    "Nomor Referensi SKU",
    "Jumlah",
    "Returned quantity",
    "Harga Setelah Diskon",
]

# atribut yang dipertahankan setelah transformasi
STAGING_COLUMNS = [
    "No. Pesanan",
    "Status Pesanan",
    "Waktu Pesanan Dibuat",
    "Customer_ID",
    "Is_Unidentified",
    "Product_ID",
    "Product_Name_Clean",
    "Variation_ID",
    "SKU_Reference_Clean",
    "Variation_Name_Clean",
    "Harga Setelah Diskon",
    "Quantity_Clean",
    "Item_Revenue",
]

# nilai kosong: sel kosong, tanda "-", dan "nan"/"None"
# (hasil pembacaan sel kosong sebagai teks)
EMPTY_VALUES = ["", "-", "nan", "None"]

# kode toko di depan nama produk ditulis tidak konsisten: [d], (d), {d}, [d}, {d}, [davis],
# (davis), [ davis ], [idavis], -[d], ... pola menerima kurung siku, biasa, maupun kurawal.
_OPENING_BRACKET = r"[\[\(\{]"
_CLOSING_BRACKET = r"[\]\)\}\[]"
_LEADING_SYMBOLS = r"^[\s\-_.*]*"
_STORE_CODE = r"\s*I?D(?:AVIS)?\s*"
STORE_PREFIX_PATTERN = re.compile(
    _LEADING_SYMBOLS + _OPENING_BRACKET + _STORE_CODE + _CLOSING_BRACKET + r"\s*",
    re.IGNORECASE,
)


# pemeriksaan struktur berkas
def read_columns(file_name: str, file_bytes: bytes) -> list:
    """membaca nama kolom berkas unggahan tanpa memuat seluruh isinya."""
    buffer = io.BytesIO(file_bytes)

    if file_name.lower().endswith(".csv"):
        # sep=None: pemisah ditebak otomatis (ekspor shopee memakai titik koma)
        # utf-8-sig: membuang tanda bom di awal berkas csv ekspor shopee
        header = pd.read_csv(
            buffer,
            sep=None,
            engine="python",
            nrows=0,
            encoding="utf-8-sig",
        )
    else:
        header = pd.read_excel(buffer, nrows=0)

    return list(header.columns)


def missing_columns(columns) -> list:
    """atribut wajib yang tidak ditemukan; daftar kosong berarti struktur berkas sesuai."""
    present_columns = set()
    for column in columns:
        column_name = str(column).replace("﻿", "").strip()
        present_columns.add(column_name)

    missing = []
    for column in REQUIRED_COLUMNS:
        if column not in present_columns:
            missing.append(column)
    return missing


# fungsi transformasi
def parse_currency_series(values: pd.Series) -> pd.Series:
    """'15.000' -> 15000: menghapus pemisah ribuan lalu mengubah teks menjadi angka."""
    text = values.astype(str).str.strip()
    text = text.str.replace(".", "", regex=False)   # hapus titik pemisah ribuan
    text = text.str.replace(",", ".", regex=False)  # koma desimal menjadi titik

    numbers = pd.to_numeric(text, errors="coerce")
    return numbers.fillna(0)


def clean_text_series(values: pd.Series, fill_value: Optional[str] = None) -> pd.Series:
    """trim spasi; nilai kosong menjadi NaN (atau fill_value)."""
    text = values.astype(str).str.strip()
    is_empty = text.isin(EMPTY_VALUES)
    text = text.mask(is_empty)

    if fill_value is not None:
        text = text.fillna(fill_value)
    return text


def standardize_product_name(name: str) -> str:
    """
    menghapus kode toko, mengganti spasi ganda menjadi satu, trim, lalu title case.
    contoh lampiran 5: '(D) PENSIL CASE MAGNET KT-9805 [PCS]'
    -> 'Pensil Case Magnet Kt-9805 [Pcs]'.
    """
    text = STORE_PREFIX_PATTERN.sub("", str(name))
    text = re.sub(r"\s+", " ", text)
    text = text.strip()
    return text.title()


def standardize_name_series(values: pd.Series, fill_value: Optional[str] = None) -> pd.Series:
    """versi kolom dari standardize_product_name (diproses per nama unik agar cepat)."""
    text = clean_text_series(values)

    standardized_names = {}
    for name in text.dropna().unique():
        standardized_names[name] = standardize_product_name(name)

    result = text.map(standardized_names)
    is_empty = result.isin(EMPTY_VALUES)
    result = result.mask(is_empty)

    if fill_value is not None:
        result = result.fillna(fill_value)
    return result


def _short_hash(text: str, length: int) -> str:
    hashed_text = hashlib.md5(text.encode("utf-8")).hexdigest()
    return hashed_text[:length].upper()


def build_product_ids(
    product_names: pd.Series,
    variation_names: pd.Series,
) -> Tuple[pd.Series, pd.Series]:
    """
    Product_ID dari nama produk induk baku, Variation_ID dari Product_ID + nama variasi baku.
    nama diringkas dengan hash MD5 agar muat di varchar(50) (tabel 2.7) dan selalu sama
    untuk nama yang sama setiap kali data diperbarui.
    contoh: Product_ID 'P1D63D2C28FD1', Variation_ID 'P1D63D2C28FD1-V0FBBCEAD'.
    """
    product_codes = {}
    for name in product_names.unique():
        product_codes[name] = "P" + _short_hash(name, 12)
    product_ids = product_names.map(product_codes)

    pairs = product_ids + "|" + variation_names
    variation_codes = {}
    for pair in pairs.unique():
        product_id, variation_name = pair.split("|", 1)
        variation_codes[pair] = product_id + "-V" + _short_hash(variation_name, 8)
    variation_ids = pairs.map(variation_codes)

    return product_ids, variation_ids


# pipeline transformasi
def read_raw_file(path) -> pd.DataFrame:
    """membaca laporan penjualan mentah (.csv atau .xlsx) sebagai teks."""
    path = str(path)
    file_name = path.lower()

    if file_name.endswith(".csv"):
        with open(path, encoding="utf-8-sig") as file:
            header = file.readline()

        # pemisah yang lebih sering muncul pada baris judul dipakai sebagai pemisah kolom
        if header.count(";") > header.count(","):
            separator = ";"
        else:
            separator = ","
        return pd.read_csv(path, sep=separator, dtype=str, low_memory=False)

    if file_name.endswith((".xlsx", ".xls")):
        return pd.read_excel(path, dtype=str)

    raise ValueError("Format berkas tidak didukung. Gunakan .csv atau .xlsx.")


def transform(raw_data: pd.DataFrame) -> pd.DataFrame:
    """menjalankan seluruh langkah transformasi subbab 2.3.1 pada data mentah."""
    missing = missing_columns(raw_data.columns)
    if missing:
        missing_text = ", ".join(missing)
        raise ValueError(f"Struktur berkas tidak sesuai. Kolom tidak ditemukan: {missing_text}")

    # hanya pesanan berstatus "Selesai"
    order_status = raw_data["Status Pesanan"].str.strip()
    data = raw_data[order_status == "Selesai"].copy()

    # pengenal semu dan penanda pelanggan tanpa identitas
    username = clean_text_series(data["Username (Pembeli)"])
    pseudo_id = "UNIDENTIFIED_" + data["No. Pesanan"].astype(str)
    data["Is_Unidentified"] = username.isna()
    data["Customer_ID"] = np.where(data["Is_Unidentified"], pseudo_id, username)

    # kuantitas bersih = kuantitas pesanan - kuantitas retur (persamaan 2.6)
    ordered_quantity = pd.to_numeric(data["Jumlah"], errors="coerce").fillna(0)
    returned_quantity = pd.to_numeric(data["Returned quantity"], errors="coerce").fillna(0)
    net_quantity = ordered_quantity - returned_quantity
    data["Quantity_Clean"] = net_quantity.astype(int)
    data = data[data["Quantity_Clean"] > 0].copy()

    # nilai finansial dan pendapatan per baris
    unit_price = parse_currency_series(data["Harga Setelah Diskon"])
    data["Harga Setelah Diskon"] = unit_price.astype("int64")
    data["Item_Revenue"] = data["Harga Setelah Diskon"] * data["Quantity_Clean"]

    # waktu pesanan; iso8601 menerima '2025-06-02 15:37' (csv)
    # maupun '2025-06-02 15:37:00' (xlsx dibaca sebagai teks)
    order_time = pd.to_datetime(
        data["Waktu Pesanan Dibuat"],
        format="ISO8601",
        errors="coerce",
    )
    data["Waktu Pesanan Dibuat"] = order_time
    data = data[data["Waktu Pesanan Dibuat"].notna()].copy()

    # standardisasi nama dan pembentukan identitas produk
    data["Product_Name_Clean"] = standardize_name_series(data["Nama Produk"])
    data["Variation_Name_Clean"] = standardize_name_series(data["Nama Variasi"], fill_value="-")
    data["SKU_Reference_Clean"] = clean_text_series(data["Nomor Referensi SKU"], fill_value="-")

    product_ids, variation_ids = build_product_ids(
        data["Product_Name_Clean"],
        data["Variation_Name_Clean"],
    )
    data["Product_ID"] = product_ids
    data["Variation_ID"] = variation_ids

    # seleksi atribut
    staging = data[STAGING_COLUMNS]
    return staging.reset_index(drop=True)


def clean_shopee_dataset(
    raw_input_path=RAW_PATH,
    output_path=STAGING_PATH,
) -> Tuple[pd.DataFrame, list]:
    """
    membaca laporan mentah, mentransformasi, lalu menyimpan hasilnya ke staging (parquet).
    mengembalikan data staging dan seluruh nomor pesanan pada berkas (semua status),
    agar data_loader dapat menghapus pesanan yang kini dibatalkan atau diretur penuh
    dari data mart.
    """
    raw_data = read_raw_file(raw_input_path)
    staging = transform(raw_data)

    Path(output_path).parent.mkdir(parents=True, exist_ok=True)
    staging.to_parquet(output_path, index=False)

    order_numbers = raw_data["No. Pesanan"].dropna().astype(str)
    unique_order_numbers = order_numbers.unique().tolist()
    return staging, unique_order_numbers


def load_staging(path=STAGING_PATH) -> pd.DataFrame:
    """membaca data transaksi hasil transformasi dari data/01_staging/."""
    if not Path(path).exists():
        raise FileNotFoundError(
            f"{path} belum ada. Jalankan 'python src/data_cleaning.py' terlebih dahulu."
        )
    return pd.read_parquet(path)


if __name__ == "__main__":
    staging, _ = clean_shopee_dataset()
    print(f"Staging tersimpan: {STAGING_PATH} ({len(staging):,} baris)")
