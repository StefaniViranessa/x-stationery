import io
from typing import Iterable, Optional

import pandas as pd
from sqlalchemy import text
from sqlalchemy.engine import Connection

from src.abc_pareto import calculate_abc_pareto
from src.cross_analysis import UNIDENTIFIED_SEGMENT
from src.data_cleaning import clean_shopee_dataset
from src.db_connection import get_engine
from src.rfm_kmeans import calculate_rfm_kmeans

# membuat tabel semenrara staging_transactions di PostgreSQL 
_STAGING_TABLE_DEFINITION = """
    CREATE TEMP TABLE staging_transactions (
        order_no        VARCHAR(50),
        order_time      TIMESTAMP,
        customer_id     VARCHAR(50),
        is_unidentified BOOLEAN,
        product_id      VARCHAR(50),
        product_name    VARCHAR(255),
        variation_id    VARCHAR(50),
        variation_name  VARCHAR(255),
        sku_ref         VARCHAR(100),
        unit_price      DECIMAL(15, 2),
        quantity        INT,
        item_revenue    DECIMAL(15, 2)
    ) ON COMMIT DROP
"""

# tabel sementara berisi seluruh nomor pesanan pada berkas unggahan (semua status pesanan)
_STAGING_ORDERS_TABLE_DEFINITION = """
    CREATE TEMP TABLE staging_orders (
        order_no VARCHAR(50) PRIMARY KEY
    ) ON COMMIT DROP
"""

# penerjemah nama kolom data staging -> nama kolom tabel sementara
_STAGING_COLUMN_MAPPING = {
    "No. Pesanan": "order_no",
    "Waktu Pesanan Dibuat": "order_time",
    "Customer_ID": "customer_id",
    "Is_Unidentified": "is_unidentified",
    "Product_ID": "product_id",
    "Product_Name_Clean": "product_name",
    "Variation_ID": "variation_id",
    "Variation_Name_Clean": "variation_name",
    "SKU_Reference_Clean": "sku_ref",
    "Harga Setelah Diskon": "unit_price",
    "Quantity_Clean": "quantity",
    "Item_Revenue": "item_revenue",
}

# masukin tanggal, pelanggan, dan variasi produk baru ke tabel dimensi
_LOAD_DIMENSIONS = [
    """
    INSERT INTO dim_date (transaction_date)
    SELECT DISTINCT order_time::date
    FROM staging_transactions
    ON CONFLICT (transaction_date) DO NOTHING
    """,
    f"""
    INSERT INTO dim_customer (customer_id, is_unidentified, segment_name)
    SELECT DISTINCT
        customer_id,
        is_unidentified,
        CASE WHEN is_unidentified THEN '{UNIDENTIFIED_SEGMENT}' ELSE '-' END
    FROM staging_transactions
    ON CONFLICT (customer_id) DO NOTHING
    """,
    """
    INSERT INTO dim_product (
        variation_id, product_id, product_name, variation_name, sku_ref, abc_class
    )
    SELECT DISTINCT ON (variation_id)
        variation_id,
        product_id,
        product_name,
        variation_name,
        sku_ref,
        'C'
    FROM staging_transactions
    ORDER BY variation_id, order_time DESC
    ON CONFLICT (variation_id) DO UPDATE SET sku_ref = EXCLUDED.sku_ref
    """,
]

# seluruh baris fakta dari nomor pesanan yang ada di berkas dihapus (apa pun statusnya sekarang),
# sehingga pesanan yang kini dibatalkan atau diretur penuh ikut keluar dari data mart
_DELETE_FACTS = """
    DELETE FROM fact_sales
    WHERE order_no IN (SELECT order_no FROM staging_orders)
"""

# memuat baris fakta baru dengan surrogate key dari ketiga dimensi
_LOAD_FACTS = """
    INSERT INTO fact_sales (
        customer_sk, product_sk, date_sk, order_no, quantity, unit_price, item_revenue
    )
    SELECT
        dim_customer.customer_sk,
        dim_product.product_sk,
        dim_date.date_sk,
        staging_transactions.order_no,
        staging_transactions.quantity,
        staging_transactions.unit_price,
        staging_transactions.item_revenue
    FROM staging_transactions
    JOIN dim_customer
        ON dim_customer.customer_id = staging_transactions.customer_id
    JOIN dim_product
        ON dim_product.variation_id = staging_transactions.variation_id
    JOIN dim_date
        ON dim_date.transaction_date = staging_transactions.order_time::date
"""

# hapus pelanggan dan variasi produk yang tidak memiliki transaksi di fact_sales
_DELETE_ORPHAN_DIMENSIONS = [
    """
    DELETE FROM dim_customer
    WHERE NOT EXISTS (
        SELECT 1
        FROM fact_sales
        WHERE fact_sales.customer_sk = dim_customer.customer_sk
    )
    """,
    """
    DELETE FROM dim_product
    WHERE NOT EXISTS (
        SELECT 1
        FROM fact_sales
        WHERE fact_sales.product_sk = dim_product.product_sk
    )
    """,
]

_COUNT_FACTS = "SELECT COUNT(*) FROM fact_sales"

# baca seluruh transaksi pada data mart (semua periode) dengan
# menggabungkan fact_sales dan ketiga dimensinya
_ALL_TRANSACTIONS_QUERY = """
    SELECT
        fact_sales.order_no             AS "No. Pesanan",
        dim_date.transaction_date       AS "Waktu Pesanan Dibuat",
        dim_customer.customer_id        AS "Customer_ID",
        dim_customer.is_unidentified    AS "Is_Unidentified",
        dim_product.product_id          AS "Product_ID",
        dim_product.product_name        AS "Product_Name_Clean",
        dim_product.variation_name      AS "Variation_Name_Clean",
        fact_sales.quantity             AS "Quantity_Clean",
        fact_sales.item_revenue         AS "Item_Revenue"
    FROM fact_sales
    JOIN dim_date ON dim_date.date_sk = fact_sales.date_sk
    JOIN dim_customer ON dim_customer.customer_sk = fact_sales.customer_sk
    JOIN dim_product ON dim_product.product_sk = fact_sales.product_sk
"""

# hasil perhitungan ulang kelas abc per produk induk
_STAGING_ABC_TABLE_DEFINITION = """
    CREATE TEMP TABLE staging_abc (
        product_id VARCHAR(50),
        abc_class  CHAR(1)
    ) ON COMMIT DROP
"""

_UPDATE_ABC_CLASS = """
    UPDATE dim_product
    SET abc_class = staging_abc.abc_class
    FROM staging_abc
    WHERE dim_product.product_id = staging_abc.product_id
"""

# hasil perhitungan ulang rfm dan segmen per pelanggan teridentifikasi
_RFM_COLUMN_MAPPING = {
    "Customer_ID": "customer_id",
    "Recency_Days": "recency_days",
    "Frequency": "frequency",
    "Monetary": "monetary",
    "Cluster": "cluster",
    "Segment_Name": "segment_name",
}

_STAGING_RFM_TABLE_DEFINITION = """
    CREATE TEMP TABLE staging_rfm (
        customer_id  VARCHAR(50),
        recency_days INT,
        frequency    INT,
        monetary     DECIMAL(15, 2),
        cluster      INT,
        segment_name VARCHAR(100)
    ) ON COMMIT DROP
"""

_UPDATE_CUSTOMER_SEGMENT = """
    UPDATE dim_customer
    SET recency_days    = staging_rfm.recency_days,
        frequency       = staging_rfm.frequency,
        monetary        = staging_rfm.monetary,
        cluster         = staging_rfm.cluster,
        segment_name    = staging_rfm.segment_name
    FROM staging_rfm
    WHERE dim_customer.customer_id = staging_rfm.customer_id
"""


def _copy_dataframe(connection: Connection, dataframe: pd.DataFrame, table_name: str) -> None:
    """
    memasukkan dataframe ke tabel sementara dengan perintah copy
    (jauh lebih cepat dari insert per baris).
    """
    buffer = io.StringIO()
    dataframe.to_csv(buffer, index=False, header=False)
    buffer.seek(0)

    column_names = ", ".join(dataframe.columns)
    copy_command = f"COPY {table_name} ({column_names}) FROM STDIN WITH (FORMAT csv)"
    cursor = connection.connection.cursor()
    cursor.copy_expert(copy_command, buffer)


def read_transactions(connection: Connection) -> pd.DataFrame:
    """seluruh transaksi pada data mart dengan nama kolom yang sama seperti data staging."""
    transactions = pd.read_sql(text(_ALL_TRANSACTIONS_QUERY), connection)
    transactions["Waktu Pesanan Dibuat"] = pd.to_datetime(transactions["Waktu Pesanan Dibuat"])
    transactions["Item_Revenue"] = transactions["Item_Revenue"].astype(float)
    return transactions


def _recalculate_labels(connection: Connection) -> dict:
    """kelas abc dan segmen rfm dari seluruh data pada data mart, lalu ditimpa ke tabel dimensi."""
    transactions = read_transactions(connection)

    # kelas abc dihitung ulang, lalu abc_class pada dim_product ditimpa
    abc = calculate_abc_pareto(transactions)[["Product_ID", "ABC_Class"]]
    abc_columns = abc.set_axis(["product_id", "abc_class"], axis=1)
    connection.execute(text(_STAGING_ABC_TABLE_DEFINITION))
    _copy_dataframe(connection, abc_columns, "staging_abc")
    connection.execute(text(_UPDATE_ABC_CLASS))

    # segmen rfm dihitung ulang, lalu nilai rfm, cluster, dan segment_name
    # pada dim_customer ditimpa
    rfm = calculate_rfm_kmeans(transactions)
    rfm_columns = rfm[list(_RFM_COLUMN_MAPPING)].rename(columns=_RFM_COLUMN_MAPPING)
    connection.execute(text(_STAGING_RFM_TABLE_DEFINITION))
    _copy_dataframe(connection, rfm_columns, "staging_rfm")
    connection.execute(text(_UPDATE_CUSTOMER_SEGMENT))

    return {
        "parent_products": len(abc),
        "identified_customers": len(rfm),
    }


def _load(
    connection: Connection,
    staging: pd.DataFrame,
    order_numbers: Optional[Iterable[str]],
) -> dict:
    """seluruh langkah pemuatan pada satu koneksi (transaksi diatur oleh pemanggil)."""
    staging_columns = list(_STAGING_COLUMN_MAPPING)
    staging_transactions = staging[staging_columns].rename(columns=_STAGING_COLUMN_MAPPING)

    if order_numbers is None:
        order_numbers = staging_transactions["order_no"]
    unique_order_numbers = pd.Series(list(order_numbers), dtype=str).unique()
    staging_orders = pd.DataFrame({"order_no": unique_order_numbers})

    # data staging dan daftar nomor pesanan disalin ke tabel sementara
    connection.execute(text(_STAGING_TABLE_DEFINITION))
    _copy_dataframe(connection, staging_transactions, "staging_transactions")
    connection.execute(text(_STAGING_ORDERS_TABLE_DEFINITION))
    _copy_dataframe(connection, staging_orders, "staging_orders")

    # pemuatan dimensi baru
    for sql in _LOAD_DIMENSIONS:
        connection.execute(text(sql))

    # hapus fakta lama dari nomor pesanan pada berkas, lalu muat fakta baru 
    deleted_fact_rows = connection.execute(text(_DELETE_FACTS)).rowcount
    loaded_fact_rows = connection.execute(text(_LOAD_FACTS)).rowcount

    # hapus dimensi yang tidak lagi memiliki transaksi
    for sql in _DELETE_ORPHAN_DIMENSIONS:
        connection.execute(text(sql))

    # perhitungan ulang kelas abc dan segmen pelanggan
    load_summary = _recalculate_labels(connection)
    total_fact_rows = connection.execute(text(_COUNT_FACTS)).scalar()

    load_summary.update(
        deleted_fact_rows=deleted_fact_rows,
        loaded_fact_rows=loaded_fact_rows,
        total_fact_rows=total_fact_rows,
    )
    return load_summary


def load_to_datamart(
    staging: pd.DataFrame,
    order_numbers: Optional[Iterable[str]] = None,
) -> dict:
    """
    memuat data staging ke data mart lalu menghitung ulang label abc dan segmen.
    order_numbers = seluruh nomor pesanan pada berkas mentah (semua status); bila kosong,
    dipakai nomor pesanan pada data staging.
    """
    # seluruh langkah berjalan dalam satu transaksi:
    # bila satu langkah gagal, data mart tidak berubah
    with get_engine().begin() as connection:
        return _load(connection, staging, order_numbers)


if __name__ == "__main__":
    # cara jalanin dari folder project: python -m src.data_loader
    # baca data mentah di data/00_raw/ agar pesanan yang dibatalkan atau diretur diperbarui

    print(load_to_datamart(*clean_shopee_dataset()))
