from __future__ import annotations

import io
import re
from dataclasses import dataclass
from datetime import date, timedelta

import pandas as pd

from src import cross_analysis
from src.db_connection import query_dataframe

ABC_CLASSES = cross_analysis.ABC_CLASSES
GUEST_CODE = GUEST_LABEL = cross_analysis.UNIDENTIFIED_SEGMENT
BASE_SQL = cross_analysis.BASE_SQL

# batas kpi bulanan (batas bawah, target), dikunci dari siklus data juni 2025 -
# juni 2026 sebagai fixed historical baseline: batas bawah = nilai bulanan terendah,
# target = batas bawah + 20%. nilai ini sengaja tidak dihitung ulang saat data baru
# dimuat agar penurunan kinerja tetap terdeteksi.
KPI_TARGET = {
    "revenue": (293_452_696, 352_143_235),
    "orders": (8_803, 10_563),
    "customers": (8_491, 10_189),
    "aov": (29_728, 35_673),
    "units": (35_090, 42_108),
}

KPI_STATUS_LABEL = {
    "below_minimum": "Di bawah batas bawah",
    "below_target": "Di bawah target",
    "achieved": "Target tercapai",
}

# urutan kpi pada lembar ringkasan kpi di ekspor laporan
KPI_KEYS = ["revenue", "orders", "customers", "aov", "units"]

# seluruh nilai dashboard dihitung melalui kueri ke data mart sesuai rentang tanggal
# (filter pada dim_date). label kelas abc (dim_product) dan segmen (dim_customer)
# ditetapkan dari seluruh periode data.

# tanggal transaksi pertama dan terakhir pada data mart
_DATE_BOUNDS_QUERY = """
SELECT
    MIN(dim_date.transaction_date) AS first_date,
    MAX(dim_date.transaction_date) AS last_date
FROM fact_sales
JOIN dim_date
    ON dim_date.date_sk = fact_sales.date_sk
"""

# nilai rfm dan segmen pelanggan teridentifikasi (seluruh periode)
_RFM_QUERY = """
SELECT
    customer_id AS "Customer_ID",
    recency_days AS "Recency_Days",
    frequency AS "Frequency",
    monetary AS "Monetary",
    segment_name AS "Segment_Name"
FROM dim_customer
WHERE NOT is_unidentified
"""

# jumlah unik dihitung lewat subkueri select distinct
# (lebih cepat daripada count(distinct ...))
_KPI_QUERY = f"""
SELECT
    totals.revenue,
    totals.units,
    (
        SELECT COUNT(*)
        FROM (
            SELECT DISTINCT fact_sales.order_no
            {BASE_SQL}
        ) distinct_orders
    ) AS orders,
    (
        SELECT COUNT(*)
        FROM (
            SELECT DISTINCT fact_sales.customer_sk
            {BASE_SQL}
              AND NOT dim_customer.is_unidentified
        ) distinct_customers
    ) AS customers
FROM (
    SELECT
        COALESCE(SUM(fact_sales.item_revenue), 0) AS revenue,
        COALESCE(SUM(fact_sales.quantity), 0) AS units
    {BASE_SQL}
) totals
"""

# jumlah produk induk terjual, pendapatan, dan kuantitas per kelas abc
_ABC_QUERY = f"""
SELECT
    dim_product.abc_class,
    COUNT(DISTINCT dim_product.product_id) AS products,
    SUM(fact_sales.item_revenue) AS revenue,
    SUM(fact_sales.quantity) AS quantity
{BASE_SQL}
GROUP BY dim_product.abc_class
"""

# pendapatan per segmen, digabung dengan jumlah pelanggan teridentifikasi per segmen
_SEGMENT_QUERY = f"""
SELECT
    segment_revenue.segment,
    COALESCE(segment_customers.customers, 0) AS customers,
    segment_revenue.revenue
FROM (
    SELECT
        dim_customer.segment_name AS segment,
        SUM(fact_sales.item_revenue) AS revenue
    {BASE_SQL}
    GROUP BY 1
) segment_revenue
LEFT JOIN (
    SELECT segment, COUNT(*) AS customers
    FROM (
        SELECT DISTINCT
            dim_customer.segment_name AS segment,
            fact_sales.customer_sk
        {BASE_SQL}
          AND NOT dim_customer.is_unidentified
    ) distinct_segment_customers
    GROUP BY segment
) segment_customers
    ON segment_customers.segment = segment_revenue.segment
"""

# seluruh produk induk yang terjual, urut pendapatan terbesar
_PRODUCT_QUERY = f"""
SELECT
    dim_product.product_id,
    dim_product.product_name AS product,
    dim_product.abc_class,
    SUM(fact_sales.quantity) AS quantity,
    SUM(fact_sales.item_revenue) AS revenue
{BASE_SQL}
GROUP BY
    dim_product.product_id,
    dim_product.product_name,
    dim_product.abc_class
ORDER BY revenue DESC, dim_product.product_id
"""


# data seluruh periode (tidak bergantung filter tanggal)
def query_date_bounds() -> tuple[date, date] | None:
    """
    tanggal transaksi pertama dan terakhir pada data mart;
    none bila data mart kosong.
    """
    result = query_dataframe(_DATE_BOUNDS_QUERY).iloc[0]
    if pd.isna(result["first_date"]):
        return None

    first_date = pd.Timestamp(result["first_date"]).date()
    last_date = pd.Timestamp(result["last_date"]).date()

    return first_date, last_date


def query_rfm() -> pd.DataFrame:
    """
    nilai rfm dan segmen per pelanggan teridentifikasi dari dim_customer
    (seluruh periode).
    """
    rfm = query_dataframe(_RFM_QUERY)
    rfm["Monetary"] = rfm["Monetary"].astype(float)
    rfm["Segment_Code"] = cross_analysis.segment_code(rfm["Segment_Name"])

    return rfm


# profil segmen untuk kartu segmen
@dataclass
class SegmentProfile:
    code: str           # "S1"
    title: str          # "Segmen S1"
    description: str    # nama segmen, misalnya "Pelanggan Setia Aktif"
    recency: float      # rata-rata recency (hari)
    frequency: float    # rata-rata frequency (kali)
    monetary: float     # rata-rata monetary (rupiah)
    pattern: str        # pola r, f, m terhadap rata-rata, misalnya "↑↑↑"

    @property
    def full_name(self) -> str:
        return f"{self.title} ({self.description})"


def build_segment_profiles(rfm: pd.DataFrame) -> list[SegmentProfile]:
    """
    rata-rata nilai asli rfm tiap segmen beserta polanya terhadap rata-rata
    seluruh pelanggan.
    """
    overall_means = rfm[["Recency_Days", "Frequency", "Monetary"]].mean()
    profiles = []

    for code, group in rfm.groupby("Segment_Code", sort=True):
        recency = group["Recency_Days"].mean()
        frequency = group["Frequency"].mean()
        monetary = group["Monetary"].mean()

        # nama segmen diambil dari teks di dalam kurung terluar pada segment_name
        name = str(group["Segment_Name"].iloc[0])
        match = re.search(r"\((.*)\)", name)
        if match:
            description = match.group(1)
        else:
            description = name

        # ↑ = lebih baik dari rata-rata
        # (recency lebih kecil, frequency & monetary lebih besar)
        comparisons = [
            recency < overall_means["Recency_Days"],
            frequency > overall_means["Frequency"],
            monetary > overall_means["Monetary"],
        ]
        pattern = ""
        for is_better in comparisons:
            if is_better:
                pattern += "↑"
            else:
                pattern += "↓"

        profile = SegmentProfile(
            code=str(code),
            title=f"Segmen {code}",
            description=description,
            recency=float(recency),
            frequency=float(frequency),
            monetary=float(monetary),
            pattern=pattern,
        )
        profiles.append(profile)

    return profiles


def _segment_number(code: str) -> int:
    """nomor segmen dari kodenya, misalnya "S12" -> 12."""
    return int(code[1:])


def segment_codes(rfm: pd.DataFrame) -> list[str]:
    """kode segmen S1..Sk, diurutkan menurut nomornya."""
    codes = rfm["Segment_Code"].dropna().unique()
    return sorted(codes, key=_segment_number)


# nilai sesuai rentang tanggal (kueri ke data mart)
def query_kpis(start: date, end: date) -> dict:
    """
    persamaan 2.10-2.12: total pendapatan, pesanan, pelanggan unik, aov,
    unit terjual.
    """
    result = query_dataframe(_KPI_QUERY, start=start, end=end).iloc[0]
    revenue = float(result["revenue"])
    orders = int(result["orders"])

    # aov = pendapatan / pesanan; 0 bila tidak ada pesanan
    if orders:
        aov = revenue / orders
    else:
        aov = 0.0

    kpi = {
        "revenue": revenue,
        "orders": orders,
        "customers": int(result["customers"]),
        "aov": aov,
        "units": int(result["units"]),
    }
    return kpi


def is_full_month(start: date, end: date) -> bool:
    """rentang tepat satu bulan kalender, misalnya 01/03/2026 - 31/03/2026."""
    starts_on_first_day = start.day == 1
    same_month = (start.year, start.month) == (end.year, end.month)
    ends_on_last_day = (end + timedelta(days=1)).day == 1

    return starts_on_first_day and same_month and ends_on_last_day


def _kpi_status(value: int, minimum: int, target: int) -> str:
    """kode status kpi terhadap batas bawah dan target."""
    if value < minimum:
        return "below_minimum"
    if value < target:
        return "below_target"
    return "achieved"


def kpi_targets(kpi: dict, start: date, end: date) -> dict[str, dict]:
    """
    batas bawah, target, capaian (%), dan status tiap kpi. karena batasnya
    bulanan, capaian dan status hanya dihitung bila rentang tepat satu bulan
    kalender; selain itu bernilai none.
    """
    full_month = is_full_month(start, end)
    targets = {}

    for key, (minimum, target) in KPI_TARGET.items():
        # dibandingkan dalam satuan bulat (rupiah/pesanan/unit)
        # sesuai angka yang ditampilkan pada kartu
        value = round(kpi[key])

        status = None
        percentage = None
        if full_month:
            status = _kpi_status(value, minimum, target)
            percentage = value / target * 100

        targets[key] = {
            "minimum": minimum,
            "target": target,
            "status": status,
            "percentage": percentage,
        }

    return targets


def _percentage_of_total(values: pd.Series) -> pd.Series | float:
    """persentase setiap nilai terhadap totalnya; 0 bila totalnya 0."""
    total = values.sum()
    if not total:
        return 0.0
    return values / total * 100


def query_abc_summary(start: date, end: date) -> pd.DataFrame:
    """jumlah produk induk, pendapatan, dan persentase kumulatif per kelas abc."""
    result = query_dataframe(_ABC_QUERY, start=start, end=end)

    # kelas tanpa transaksi pada periode tetap ditampilkan dengan nilai nol
    summary = result.set_index("abc_class").astype(float)
    summary = summary.reindex(ABC_CLASSES).fillna(0.0)
    summary = summary.rename_axis("abc_class")

    # persentase pendapatan, persentase produk induk,
    # dan persentase kumulatif pendapatan
    summary["revenue_percentage"] = _percentage_of_total(summary["revenue"])
    summary["product_percentage"] = _percentage_of_total(summary["products"])
    summary["cumulative_percentage"] = summary["revenue_percentage"].cumsum()

    return summary


def query_segment_summary(start: date, end: date, codes: list[str]) -> pd.DataFrame:
    """
    jumlah pelanggan dan pendapatan per segmen, ditambah baris pesanan tanpa
    identitas.
    """
    rows = codes + [GUEST_CODE]
    result = query_dataframe(_SEGMENT_QUERY, start=start, end=end)
    result["segment"] = cross_analysis.segment_code(result["segment"])
    result = result.set_index("segment")

    # urutan baris tetap; segmen tanpa transaksi diisi 0
    customers = result["customers"].reindex(rows).fillna(0).astype(int)
    revenue = result["revenue"].astype(float).reindex(rows).fillna(0.0)
    summary = pd.DataFrame({"customers": customers, "revenue": revenue})
    summary.loc[GUEST_CODE, "customers"] = 0

    # persentase pelanggan (hanya pelanggan teridentifikasi) dan persentase pendapatan
    total_customers = summary.loc[codes, "customers"].sum()
    if total_customers:
        customer_shares = summary["customers"] / total_customers * 100
    else:
        customer_shares = 0.0
    summary["customer_percentage"] = customer_shares
    summary["revenue_percentage"] = _percentage_of_total(summary["revenue"])

    return summary


def query_product_table(start: date, end: date) -> pd.DataFrame:
    """portofolio per produk induk (untuk ekspor laporan)."""
    products = query_dataframe(_PRODUCT_QUERY, start=start, end=end)
    products = products.drop(columns="product_id")
    products["revenue"] = products["revenue"].astype(float)
    products["quantity"] = products["quantity"].astype(int)

    products["revenue_percentage"] = _percentage_of_total(products["revenue"])
    products["cumulative_percentage"] = products["revenue_percentage"].cumsum()

    return products


# format angka (gaya indonesia)
def _format_indonesian_number(value: float, decimals: int = 0) -> str:
    """contoh: 1234567.891 -> "1.234.567,89" (titik ribuan, koma desimal)."""
    english_format = f"{value:,.{decimals}f}"           # "1,234,567.89"
    swapped = english_format.replace(",", "_")          # "1_234_567.89"
    swapped = swapped.replace(".", ",")                 # "1_234_567,89"
    return swapped.replace("_", ".")                    # "1.234.567,89"


def format_integer(value: float) -> str:
    return _format_indonesian_number(value, 0)


def format_number(value: float, decimals: int = 1) -> str:
    return _format_indonesian_number(value, decimals)


def format_percentage(value: float, decimals: int = 1) -> str:
    number = _format_indonesian_number(value, decimals)
    return f"{number}%"


def format_rupiah(value: float) -> str:
    number = _format_indonesian_number(value, 0)
    return f"Rp {number}"


def format_rupiah_short(value: float) -> str:
    magnitude = abs(value)
    if magnitude >= 1e9:
        number = _format_indonesian_number(value / 1e9, 2)
        return f"Rp {number} M"
    if magnitude >= 1e6:
        number = _format_indonesian_number(value / 1e6, 1)
        return f"Rp {number} Jt"
    if magnitude >= 1e3:
        number = _format_indonesian_number(value / 1e3, 1)
        return f"Rp {number} Rb"
    number = _format_indonesian_number(value, 0)
    return f"Rp {number}"


# ekspor laporan (.xlsx): satu fungsi bantu untuk setiap lembar kerja
def _kpi_sheet(kpi: dict, start: date, end: date) -> pd.DataFrame:
    """lembar ringkasan kpi beserta batas bawah, target, capaian, dan status."""
    # capaian dan status target hanya diisi bila rentang tepat satu bulan kalender
    targets = kpi_targets(kpi, start, end)

    minimums = [None, None]
    target_values = [None, None]
    percentages = [None, None]
    statuses = [None, None]
    for key in KPI_KEYS:
        minimums.append(targets[key]["minimum"])
        target_values.append(targets[key]["target"])

        percentage = targets[key]["percentage"]
        if percentage is not None:
            percentage = round(percentage, 1)
        percentages.append(percentage)

        status = targets[key]["status"]
        if status:
            statuses.append(KPI_STATUS_LABEL[status])
        else:
            statuses.append("Tidak dinilai (bukan satu bulan penuh)")

    descriptions = [
        "Periode awal",
        "Periode akhir",
        "Total Pendapatan (Rp)",
        "Total Pesanan Selesai",
        "Jumlah Pelanggan Unik",
        "Rata-rata Nilai Pesanan (Rp)",
        "Total Produk Terjual",
    ]
    values = [
        start.strftime("%d/%m/%Y"),
        end.strftime("%d/%m/%Y"),
        round(kpi["revenue"]),
        kpi["orders"],
        kpi["customers"],
        round(kpi["aov"]),
        kpi["units"],
    ]

    kpi_sheet = pd.DataFrame({
        "Keterangan": descriptions,
        "Nilai": values,
        "Batas Bawah per Bulan": minimums,
        "Target per Bulan": target_values,
        "Capaian Target (%)": percentages,
        "Status": statuses,
    })
    return kpi_sheet


def _abc_sheet(abc_summary: pd.DataFrame) -> pd.DataFrame:
    """lembar ringkasan kelas abc."""
    abc_sheet = abc_summary.reset_index()
    abc_sheet = abc_sheet.rename(columns={
        "abc_class": "Kelas",
        "products": "Jumlah Produk Induk",
        "revenue": "Pendapatan (Rp)",
        "quantity": "Kuantitas Bersih",
        "revenue_percentage": "% Pendapatan",
        "product_percentage": "% Produk",
        "cumulative_percentage": "% Kumulatif",
    })
    return abc_sheet


def _product_sheet(products: pd.DataFrame) -> pd.DataFrame:
    """lembar portofolio produk (seluruh produk induk yang terjual)."""
    product_sheet = products.rename(columns={
        "product": "Produk Induk",
        "abc_class": "Kelas ABC",
        "quantity": "Kuantitas Bersih",
        "revenue": "Pendapatan (Rp)",
        "revenue_percentage": "% Kontribusi",
        "cumulative_percentage": "% Kumulatif",
    })
    return product_sheet


def _segment_sheet(
    segment_summary: pd.DataFrame,
    profiles: dict[str, SegmentProfile],
    segment_label,
) -> pd.DataFrame:
    """lembar segmen pelanggan beserta rata-rata r, f, m tiap segmen."""
    segment_sheet = segment_summary.rename_axis("segment").reset_index()
    segment_names = segment_sheet.pop("segment").map(segment_label)
    segment_sheet.insert(0, "Segmen", segment_names)

    # profil segmen dihitung dari seluruh periode data
    # (label segmen tidak berubah oleh filter tanggal)
    profile_columns = [
        ("Rata-rata Recency (Hari)", "recency", 1),
        ("Rata-rata Frequency (Kali)", "frequency", 2),
        ("Rata-rata Monetary (Rp)", "monetary", 0),
    ]
    for column, attribute, decimals in profile_columns:
        averages = []
        for code in segment_summary.index:
            if code in profiles:
                average = getattr(profiles[code], attribute)
                averages.append(round(average, decimals))
            else:
                averages.append(None)
        segment_sheet[column] = averages

    segment_sheet = segment_sheet.rename(columns={
        "customers": "Jumlah Pelanggan",
        "revenue": "Pendapatan (Rp)",
        "customer_percentage": "% Pelanggan",
        "revenue_percentage": "% Pendapatan",
    })
    return segment_sheet


def _crosstab_sheet(
    revenue_crosstab: pd.DataFrame,
    quantity_crosstab: pd.DataFrame,
    segment_label,
) -> pd.DataFrame:
    """lembar matriks silang: pendapatan dan kuantitas per segmen x kelas abc."""
    measures = {
        "Pendapatan (Rp)": revenue_crosstab,
        "Kuantitas Bersih": quantity_crosstab,
    }
    crosstab_sheet = pd.concat(measures, axis=1)

    # judul kolom, misalnya "Pendapatan (Rp) - Kelas A"
    column_names = []
    for measure, abc_class in crosstab_sheet.columns:
        column_names.append(f"{measure} - Kelas {abc_class}")
    crosstab_sheet.columns = column_names

    total_revenue = revenue_crosstab.sum(axis=1)
    crosstab_sheet.insert(0, "Total Pendapatan (Rp)", total_revenue)
    crosstab_sheet.index = [segment_label(code) for code in crosstab_sheet.index]

    return crosstab_sheet


def _share_sheet(spending_share: pd.DataFrame, segment_label) -> pd.DataFrame:
    """lembar proporsi belanja tiap segmen pada kelas a, b, dan c."""
    share_sheet = spending_share.copy()
    share_sheet.columns = [f"% Kelas {abc_class}" for abc_class in share_sheet.columns]
    share_sheet.index = [segment_label(code) for code in share_sheet.index]

    return share_sheet


def _top_products_sheet(
    top_products: dict,
    codes: list[str],
    segment_label,
) -> pd.DataFrame:
    """lembar top 5 produk induk per segmen."""
    top_rows = []
    for code in codes:
        for rank, row in top_products[code].iterrows():
            top_rows.append({
                "Segmen": segment_label(code),
                "Peringkat": rank + 1,
                "Produk Induk": row["product"],
                "Kelas ABC": row["abc_class"],
                "Kuantitas Bersih": row["quantity"],
                "Pendapatan (Rp)": row["revenue"],
            })

    return pd.DataFrame(top_rows)


def _fit_column_widths(workbook) -> None:
    """lebar kolom mengikuti teks terpanjang (minimal 12, maksimal 60 karakter)."""
    for worksheet in workbook.worksheets:
        for column_cells in worksheet.columns:
            longest_text = 0
            for cell in column_cells:
                if cell.value is not None:
                    longest_text = max(longest_text, len(str(cell.value)))

            width = min(max(12, longest_text + 2), 60)
            column_letter = column_cells[0].column_letter
            worksheet.column_dimensions[column_letter].width = width


def build_export_xlsx(
    summary: dict,
    products: pd.DataFrame,
    start: date,
    end: date,
    codes: list[str],
    profiles: dict[str, SegmentProfile],
) -> bytes:
    """
    menyusun seluruh hasil analisis pada rentang tanggal terpilih ke satu berkas
    .xlsx. summary = hasil kueri yang sama dengan yang ditampilkan dashboard;
    products = query_product_table.
    """
    def segment_label(code: str) -> str:
        profile = profiles.get(code)
        if profile:
            return profile.full_name
        return code

    kpi_sheet = _kpi_sheet(summary["kpi"], start, end)
    abc_sheet = _abc_sheet(summary["abc"])
    product_sheet = _product_sheet(products)
    segment_sheet = _segment_sheet(summary["segment"], profiles, segment_label)
    crosstab_sheet = _crosstab_sheet(
        summary["revenue_crosstab"],
        summary["quantity_crosstab"],
        segment_label,
    )
    share_sheet = _share_sheet(summary["spending_share"], segment_label)
    top_sheet = _top_products_sheet(summary["top_products"], codes, segment_label)

    # berkas dibuat di memori, lalu diberikan ke tombol unduh
    buffer = io.BytesIO()
    with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
        kpi_sheet.to_excel(writer, sheet_name="Ringkasan KPI", index=False)
        abc_sheet.to_excel(writer, sheet_name="Kelas ABC", index=False)
        product_sheet.to_excel(writer, sheet_name="Portofolio Produk", index=False)
        segment_sheet.to_excel(writer, sheet_name="Segmen Pelanggan", index=False)
        crosstab_sheet.to_excel(
            writer, sheet_name="Matriks Silang", index_label="Segmen")
        share_sheet.to_excel(
            writer, sheet_name="Proporsi Belanja", index_label="Segmen")
        top_sheet.to_excel(writer, sheet_name="Top 5 per Segmen", index=False)
        _fit_column_widths(writer.book)

    return buffer.getvalue()
