from datetime import date

import numpy as np
import pandas as pd

from src.db_connection import query_dataframe

ABC_CLASSES = ["A", "B", "C"]
UNIDENTIFIED_SEGMENT = "Tanpa Identitas"

# integrasi data: setiap baris fakta digabung dengan kelas abc (dim_product) dan
# segmen pelanggan (dim_customer), lalu disaring sesuai rentang tanggal (dim_date).
# pengelompokan memakai segment_name apa adanya (pesanan tanpa identitas sudah
# berlabel "Tanpa Identitas"); kode segmen diambil di python.
BASE_SQL = """
FROM fact_sales
JOIN dim_date
    ON dim_date.date_sk = fact_sales.date_sk
JOIN dim_customer
    ON dim_customer.customer_sk = fact_sales.customer_sk
JOIN dim_product
    ON dim_product.product_sk = fact_sales.product_sk
WHERE dim_date.transaction_date BETWEEN :start AND :end
"""

# pendapatan dan kuantitas bersih per pasangan segmen x kelas abc
_CROSSTAB_QUERY = f"""
SELECT
    dim_customer.segment_name AS segment,
    dim_product.abc_class,
    SUM(fact_sales.item_revenue) AS revenue,
    SUM(fact_sales.quantity) AS quantity
{BASE_SQL}
GROUP BY 1, 2
"""

# peringkat produk induk per segmen; hanya peringkat 1 s.d. top_count yang diambil
_TOP_PRODUCTS_QUERY = f"""
SELECT segment, product_id, product, abc_class, revenue, quantity
FROM (
    SELECT
        dim_customer.segment_name AS segment,
        dim_product.product_id,
        dim_product.product_name AS product,
        dim_product.abc_class,
        SUM(fact_sales.item_revenue) AS revenue,
        SUM(fact_sales.quantity) AS quantity,
        ROW_NUMBER() OVER (
            PARTITION BY dim_customer.segment_name
            ORDER BY SUM(fact_sales.item_revenue) DESC, dim_product.product_id
        ) AS product_rank
    {BASE_SQL}
    GROUP BY 1, 2, 3, 4
) ranked_products
WHERE segment <> :unidentified_segment
  AND product_rank <= :top_count
ORDER BY segment, product_rank
"""

# rincian variasi satu produk induk pada satu segmen
_VARIATION_QUERY = f"""
SELECT
    dim_product.variation_name AS variation,
    SUM(fact_sales.quantity) AS quantity,
    SUM(fact_sales.item_revenue) AS revenue
{BASE_SQL}
  AND dim_customer.segment_name LIKE :segment_pattern
  AND dim_product.product_id = :product_id
GROUP BY dim_product.variation_name
ORDER BY revenue DESC, variation
"""


def segment_code(segment_name: pd.Series) -> pd.Series:
    """
    kode segmen dari segment_name, misalnya
    "Segmen S1 (Pelanggan Setia Aktif)" -> "S1".
    """
    codes = segment_name.str.extract(r"^Segmen (S\d+)", expand=False)
    return codes.fillna(segment_name)


def _segment_pattern(segment: str) -> str:
    """pola like untuk segment_name dari kode segmen ("S1" -> "Segmen S1 (%")."""
    if segment == UNIDENTIFIED_SEGMENT:
        return segment
    return f"Segmen {segment} (%"


def query_crosstab(start: date, end: date, codes: list) -> tuple:
    """
    tabulasi silang (k+1) x 3: pendapatan dan kuantitas bersih per segmen x
    kelas abc (kueri ke data mart).
    """
    result = query_dataframe(_CROSSTAB_QUERY, start=start, end=end)
    result["segment"] = segment_code(result["segment"])
    rows = codes + [UNIDENTIFIED_SEGMENT]

    def pivot(value_column: str) -> pd.DataFrame:
        table = result.pivot_table(
            values=value_column,
            index="segment",
            columns="abc_class",
            aggfunc="sum",
        )
        # urutan baris dan kolom tetap; sel tanpa transaksi diisi 0
        table = table.reindex(index=rows, columns=ABC_CLASSES)
        return table.astype(float).fillna(0)

    revenue_crosstab = pivot("revenue")
    quantity_crosstab = pivot("quantity").astype(int)

    return revenue_crosstab, quantity_crosstab


def spending_share(revenue_crosstab: pd.DataFrame, codes: list) -> pd.DataFrame:
    """
    persamaan 2.9: pendapatan kelas j pada segmen i / total pendapatan
    segmen i x 100%.
    """
    identified = revenue_crosstab.loc[codes]

    # total 0 diganti NaN agar tidak terjadi pembagian dengan nol
    segment_totals = identified.sum(axis=1).replace(0, np.nan)
    shares = identified.div(segment_totals, axis=0).fillna(0.0)

    return shares * 100


def query_top_products(
    start: date,
    end: date,
    codes: list,
    top_count: int = 5,
) -> dict:
    """
    lima produk induk dengan total pendapatan tertinggi pada setiap segmen
    (kueri ke data mart).
    """
    result = query_dataframe(
        _TOP_PRODUCTS_QUERY,
        start=start,
        end=end,
        unidentified_segment=UNIDENTIFIED_SEGMENT,
        top_count=top_count,
    )
    result["segment"] = segment_code(result["segment"])
    result["revenue"] = result["revenue"].astype(float)
    result["quantity"] = result["quantity"].astype(int)

    # satu tabel per segmen, misalnya {"S1": tabel 5 produk, "S2": ...}
    top_products = {}
    for code in codes:
        segment_rows = result.loc[result["segment"] == code]
        segment_rows = segment_rows.drop(columns="segment")
        top_products[code] = segment_rows.reset_index(drop=True)

    return top_products


def query_variation_detail(
    start: date,
    end: date,
    segment: str,
    product_id: str,
) -> pd.DataFrame:
    """
    kuantitas bersih, pendapatan, dan persentase kontribusi tiap variasi
    suatu produk pada segmen.
    """
    variations = query_dataframe(
        _VARIATION_QUERY,
        start=start,
        end=end,
        segment_pattern=_segment_pattern(segment),
        product_id=product_id,
    )
    variations["revenue"] = variations["revenue"].astype(float)
    variations["quantity"] = variations["quantity"].astype(int)

    # persentase terhadap total pendapatan produk itu pada segmen; total 0 -> 0%
    total_revenue = variations["revenue"].sum()
    if total_revenue:
        variations["revenue_percentage"] = variations["revenue"] / total_revenue * 100
    else:
        variations["revenue_percentage"] = 0.0

    # produk tanpa variasi ("-" atau kosong) ditampilkan sebagai "Tanpa variasi"
    variation_names = variations["variation"].fillna("-").astype(str)
    variations["variation"] = variation_names.replace({"-": "Tanpa variasi"})

    return variations
