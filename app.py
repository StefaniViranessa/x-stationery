from __future__ import annotations

import tempfile
from datetime import date
from pathlib import Path

import streamlit as st

from src import cross_analysis
from src import dashboard_data
from src import ui_components
from src.data_cleaning import (
    clean_shopee_dataset,
    missing_columns,
    read_columns,
)
from src.data_loader import load_to_datamart

# judul, tab, jenis layout pada halaman
st.set_page_config(
    page_title="Dashboard BI X Stationery",
    page_icon=":material/insights:",
    layout="wide",
    initial_sidebar_state="collapsed",
)

# gaya tampilan
st.html(ui_components.CSS)

# jenis berkas (mime) untuk berkas export laporan .xlsx
XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

# lebar relatif lima kolom top bar: identitas, label, periode, import, export
TOP_BAR_WIDTHS = [4.2, 0.75, 2.2, 1.25, 1.35]


# data seluruh periode: rentang tanggal data dan profil segmen (dimuat sekali, disimpan di cache)
@st.cache_resource(show_spinner="Memuat data dari data mart...")
def get_metadata() -> tuple:
    # kueri sql: query_date_bounds dan query_rfm (src/dashboard_data.py)
    date_bounds = dashboard_data.query_date_bounds()
    rfm = dashboard_data.query_rfm()

    profiles = {}
    for profile in dashboard_data.build_segment_profiles(rfm):
        profiles[profile.code] = profile

    codes = dashboard_data.segment_codes(rfm)

    return date_bounds, codes, profiles


def notify(message: str) -> None:
    """pemberitahuan kepada pengguna; seluruh pemberitahuan memakai kotak yang sama."""
    st.warning(message, icon=" ")


# nilai dashboard sesuai rentang tanggal
# (hasil kueri disimpan di cache per rentang tanggal)
@st.cache_data(show_spinner="Menghitung data sesuai rentang tanggal...")
def summarize(start: date, end: date) -> dict:
    # kueri sql: query_kpis, query_abc_summary, query_segment_summary
    # (src/dashboard_data.py)
    # query_crosstab, query_top_products (src/cross_analysis.py)
    revenue_crosstab, quantity_crosstab = cross_analysis.query_crosstab(
        start,
        end,
        codes,
    )
    kpi = dashboard_data.query_kpis(start, end)
    abc = dashboard_data.query_abc_summary(start, end)
    segment = dashboard_data.query_segment_summary(start, end, codes)
    spending_share = cross_analysis.spending_share(revenue_crosstab, codes)
    top_products = cross_analysis.query_top_products(start, end, codes)

    summary = {
        "kpi": kpi,
        "abc": abc,
        "segment": segment,
        "revenue_crosstab": revenue_crosstab,
        "quantity_crosstab": quantity_crosstab,
        "spending_share": spending_share,
        "top_products": top_products,
    }

    return summary


@st.cache_data(show_spinner=False)
def export_report(start: date, end: date) -> bytes:
    # kueri sql: summarize (lihat di atas) dan query_product_table
    #            (src/dashboard_data.py)
    summary = summarize(start, end)
    product_table = dashboard_data.query_product_table(start, end)

    report = dashboard_data.build_export_xlsx(
        summary,
        product_table,
        start,
        end,
        codes,
        profiles,
    )

    return report


# fungsi bantu dialog import
def _check_file_structure(uploaded_file) -> bool:
    """memeriksa struktur berkas unggahan; True bila seluruh kolom wajib tersedia."""
    try:
        columns = read_columns(uploaded_file.name, uploaded_file.getvalue())
    except Exception:  # berkas rusak / bukan laporan tabel
        notify(
            "Berkas tidak dapat dibaca. Pastikan berkas adalah laporan penjualan "
            "berformat .csv atau .xlsx."
        )
        return False

    missing = missing_columns(columns)
    if missing:
        missing_names = ", ".join(missing)
        notify(
            "Struktur berkas tidak sesuai. Kolom berikut tidak ditemukan: "
            + missing_names
            + ". Silakan unggah ulang laporan penjualan yang sesuai."
        )
        return False

    column_count = len(columns)
    st.success(
        f"Struktur berkas sesuai ({column_count} kolom terbaca, "
        "seluruh kolom wajib tersedia)."
    )

    return True


def _save_temporary_file(uploaded_file) -> str:
    """menyimpan berkas unggahan sementara agar dapat dibaca modul data_cleaning."""
    file_extension = Path(uploaded_file.name).suffix.lower()
    with tempfile.NamedTemporaryFile(
        suffix=file_extension,
        delete=False,
    ) as temporary_file:
        temporary_file.write(uploaded_file.getvalue())

    return temporary_file.name


def _import_message(order_numbers, load_summary: dict) -> str:
    """pesan ringkasan hasil import yang ditampilkan setelah halaman dimuat ulang."""
    order_count = dashboard_data.format_integer(len(order_numbers))
    deleted_rows = dashboard_data.format_integer(load_summary["deleted_fact_rows"])
    loaded_rows = dashboard_data.format_integer(load_summary["loaded_fact_rows"])
    total_rows = dashboard_data.format_integer(load_summary["total_fact_rows"])

    message = (
        f"{order_count} nomor pesanan diproses: "
        f"{deleted_rows} baris lama diganti, "
        f"{loaded_rows} baris berstatus Selesai dimuat. "
        f"Data mart kini berisi {total_rows} baris transaksi."
    )

    return message


# dialog
@st.dialog("Import Data Transaksi", width="large")
def import_dialog() -> None:
    st.caption(
        "Unggah laporan penjualan dari Shopee Seller Centre dalam format .csv "
        "atau .xlsx."
    )
    uploaded_file = st.file_uploader(
        "Berkas laporan penjualan",
        type=["csv", "xlsx"],
        label_visibility="collapsed",
    )
    if uploaded_file is None:
        return

    if not _check_file_structure(uploaded_file):
        return

    st.caption(
        "Data akan ditransformasi lalu dimuat ke data mart. Pesanan yang sudah ada "
        "akan diperbarui, kemudian kelas ABC dan segmen pelanggan dihitung ulang "
        "dari seluruh data. Proses ini dapat memakan waktu beberapa menit."
    )
    process_clicked = st.button(
        "Proses dan Muat Data",
        icon=":material/database:",
        type="primary",
    )
    if not process_clicked:
        return

    temporary_path = _save_temporary_file(uploaded_file)
    try:
        # transformasi data (etl) lalu pemuatan ke data mart
        with st.spinner("Mentransformasi data dan memuat ke data mart..."):
            staging, order_numbers = clean_shopee_dataset(temporary_path)
            if not order_numbers:
                notify("Berkas tidak berisi data pesanan.")
                return
            load_summary = load_to_datamart(staging, order_numbers)
    except Exception:  # galat transformasi atau basis data: data mart tidak berubah
        notify(
            "Data gagal dimuat, sehingga data mart tidak berubah. Periksa isi berkas "
            "dan koneksi database, lalu coba lagi."
        )
        return
    finally:
        Path(temporary_path).unlink(missing_ok=True)

    # cache dikosongkan agar dashboard membaca ulang data mart
    st.cache_resource.clear()
    st.cache_data.clear()
    st.session_state["reset_period"] = True
    st.session_state["import_message"] = _import_message(order_numbers, load_summary)
    st.rerun()


@st.dialog("Rincian Variasi Produk", width="large")
def variation_dialog(
    segment: str,
    product_id: str,
    product: str,
    start: date,
    end: date,
) -> None:
    # kueri sql: query_variation_detail (src/cross_analysis.py)
    try:
        detail = cross_analysis.query_variation_detail(
            start,
            end,
            segment,
            product_id,
        )
    except Exception:
        notify("Rincian variasi produk gagal dimuat. Tutup jendela ini lalu coba lagi.")
        return

    if segment in profiles:
        segment_title = profiles[segment].full_name
    else:
        segment_title = segment

    ui_components.render_variation(detail, product, segment_title, start, end)


def open_variation(segment: str, product_id: str, product: str) -> None:
    """membuka dialog rincian variasi untuk rentang tanggal yang sedang dipilih."""
    variation_dialog(segment, product_id, product, start, end)


# pemuatan data dari data mart
try:
    date_bounds, codes, profiles = get_metadata()
except Exception:  # basis data mati, kredensial .env salah, atau tabel belum dibuat
    notify(
        "Data tidak dapat dimuat dari database. Pastikan layanan PostgreSQL menyala, "
        "database x_stationery sudah dibuat, dan isi file .env sudah benar, lalu "
        "muat ulang halaman."
    )
    st.stop()

# data mart kosong: top bar tetap tampil agar data dapat diimpor
is_empty = date_bounds is None
if is_empty:
    first_date = date.today()
    last_date = date.today()
else:
    first_date, last_date = date_bounds

# top bar: identitas, filter periode, quick action
if "import_message" in st.session_state:
    import_message = st.session_state.pop("import_message")
    st.toast(import_message, icon=":material/check_circle:", duration=15)

# setelah import, filter periode dikembalikan ke rentang data yang baru
if st.session_state.pop("reset_period", False):
    st.session_state.pop("last_period", None)
    st.session_state.pop("period_range", None)
if "last_period" not in st.session_state:
    st.session_state["last_period"] = (first_date, last_date)

with st.container(key="top_bar"):
    (
        brand_column,
        label_column,
        period_column,
        import_column,
        export_column,
    ) = st.columns(TOP_BAR_WIDTHS, vertical_alignment="center")

    brand_column.html(ui_components.brand_html())
    label_column.html(ui_components.period_label_html())

    period = period_column.date_input(
        "Periode",
        value=st.session_state["last_period"],
        min_value=first_date,
        max_value=last_date,
        format="DD/MM/YYYY",
        key="period_range",
        label_visibility="collapsed",
    )
    # saat pengguna baru memilih tanggal awal, tetap pakai rentang lengkap terakhir.
    is_complete_range = isinstance(period, (tuple, list)) and len(period) == 2
    if is_complete_range:
        st.session_state["last_period"] = (period[0], period[1])
    start, end = st.session_state["last_period"]

    if import_column.button("Import Data", icon=":material/upload:", width="stretch"):
        import_dialog()

    # laporan disiapkan lebih dulu; bila gagal, tombol export dinonaktifkan
    # dan pemberitahuan ditampilkan
    report = None
    export_failed = False
    if not is_empty:
        try:
            report = export_report(start, end)
        except Exception:
            export_failed = True

    if report is not None:
        report_file_name = f"Laporan_X_Stationery_{start:%Y%m%d}_{end:%Y%m%d}.xlsx"
        export_column.download_button(
            "Export Laporan",
            data=report,
            file_name=report_file_name,
            mime=XLSX_MIME,
            icon=":material/download:",
            type="primary",
            width="stretch",
            on_click="ignore",
        )
    else:
        export_column.button(
            "Export Laporan",
            icon=":material/download:",
            type="primary",
            width="stretch",
            disabled=True,
        )

if is_empty:
    notify(
        "Data mart masih kosong. Klik Import Data untuk mengunggah laporan penjualan "
        "Shopee Seller Centre."
    )
    st.stop()

if export_failed:
    notify(
        f"Laporan periode {start:%d/%m/%Y} – {end:%d/%m/%Y} gagal dibuat, sehingga "
        "tombol Export dinonaktifkan. Bagian dashboard lainnya tetap dapat digunakan."
    )

# perhitungan nilai dashboard sesuai rentang tanggal
try:
    summary = summarize(start, end)
except Exception:
    notify(
        f"Data periode {start:%d/%m/%Y} – {end:%d/%m/%Y} gagal dihitung. Coba pilih "
        "rentang tanggal lain atau muat ulang halaman."
    )
    st.stop()
kpi = summary["kpi"]

if kpi["orders"] == 0:
    notify("Tidak ada pesanan selesai pada rentang tanggal yang dipilih.")


# indikator kinerja utama, portofolio produk, segmentasi pelanggan, lalu analisis
# silang (satu halaman, bertumpuk)
ui_components.render_kpis(kpi, start, end)
ui_components.render_abc(summary["abc"])
ui_components.render_segments(summary["segment"], codes, profiles, kpi["revenue"])
ui_components.render_cross(
    summary,
    codes,
    profiles,
    kpi["revenue"],
    on_info=open_variation,
)
