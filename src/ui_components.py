from __future__ import annotations

import base64
import io
from datetime import date
from html import escape
from typing import Callable

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt 
import pandas as pd
import seaborn as sns 
import streamlit as st 
from matplotlib.colors import LinearSegmentedColormap 

from src.dashboard_data import (
    ABC_CLASSES,
    GUEST_CODE,
    GUEST_LABEL,
    KPI_STATUS_LABEL,
    SegmentProfile,
    format_integer,
    format_number,
    format_percentage,
    format_rupiah,
    format_rupiah_short,
    kpi_targets,
)

# token warna
CLASS_COLORS = {
    "A": {
        "main": "#16A34A",
        "background": "#F0FDF4",
        "border": "#DCFCE7",
        "text": "#15803D",
    },
    "B": {
        "main": "#D97706",
        "background": "#FFFBEB",
        "border": "#FEF3C7",
        "text": "#B45309",
    },
    "C": {
        "main": "#DC2626",
        "background": "#FEF2F2",
        "border": "#FEE2E2",
        "text": "#B91C1C",
    },
}

SEGMENT_COLORS = [
    "#2563EB", "#7C3AED", "#0284C7", "#64748B",
    "#0D9488", "#DB2777", "#CA8A04", "#4F46E5",
]

SEGMENT_TINTS = [
    "#EFF6FF", "#F5F3FF", "#F0F9FF", "#F1F5F9",
    "#F0FDFA", "#FDF2F8", "#FEFCE8", "#EEF2FF",
]

GUEST_COLOR = "#94A3B8"


# skala biru heatmap: makin pekat makin besar pendapatan sel.
HEATMAP_COLORMAP = LinearSegmentedColormap.from_list(
    "dashboard_blue",
    [
        "#F8FAFC", "#EFF6FF", "#DBEAFE", "#93C5FD",
        "#60A5FA", "#3B82F6", "#1D4ED8",
    ],
)


def segment_color(index: int) -> tuple[str, str]:
    color = SEGMENT_COLORS[index % len(SEGMENT_COLORS)]
    tint = SEGMENT_TINTS[index % len(SEGMENT_TINTS)]
    return color, tint


# css global: struktur halaman memakai komponen streamlit;
# html hanya untuk kartu dan bar bertumpuk berlabel
CSS = """
<style>
:root {
  --dashboard-background: #F1F5F9;
  --dashboard-card: #FFFFFF;
  --dashboard-subtle: #F8FAFC;
  --dashboard-border: #E2E8F0;
  --dashboard-border-strong: #CBD5E1;
  --dashboard-ink: #0F172A;
  --dashboard-ink-secondary: #334155;
  --dashboard-muted: #475569;
  --dashboard-muted-secondary: #64748B;
  --dashboard-blue: #2563EB;
}
html, body, .stApp, [data-testid="stAppViewContainer"] {
  background: var(--dashboard-background) !important;
  color: var(--dashboard-ink);
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial,
    sans-serif;
}
header[data-testid="stHeader"],
[data-testid="stToolbar"],
[data-testid="stDecoration"],
[data-testid="stStatusWidget"],
footer {
  display: none !important;
}
.block-container, [data-testid="stMainBlockContainer"] {
  padding: 16px 32px 32px 32px !important;
  max-width: 100% !important;
}
[data-testid="stVerticalBlock"] { gap: 12px; }
[data-testid="stHorizontalBlock"] { gap: 20px; }
.stHtml, [data-testid="stHtml"] { width: 100%; }

/* -------------------------------------- */
/* ---------- kontainer bagian ---------- */

.st-key-section_abc, .st-key-section_segment, .st-key-section_cross {
  background: #FFFFFF;
}
.st-key-section_heatmap, .st-key-section_share { background: var(--dashboard-subtle); }
.st-key-section_abc h5, .st-key-section_segment h5, .st-key-section_cross h5 {
  padding: 0;
}
.dashboard-chart img {
  width: 100%;
  height: auto;
  display: block;
}

/* ----------------------------- */
/* ---------- top bar ---------- */

.st-key-top_bar {
  background: #FFFFFF;
  border: 1px solid var(--dashboard-border);
  border-radius: 8px;
  padding: 10px 16px;
}
.st-key-top_bar [data-testid="stHorizontalBlock"] { gap: 10px; }
.dashboard-brand {
  display: flex;
  align-items: center;
  gap: 12px;
  white-space: nowrap;
}
.dashboard-logo {
  width: 36px;
  height: 36px;
  border-radius: 8px;
  background: var(--dashboard-blue);
  color: #fff;
  font-weight: 800;
  font-size: 16px;
  display: flex;
  align-items: center;
  justify-content: center;
}
.dashboard-brand-name {
  font-size: 16px;
  font-weight: 800;
  color: var(--dashboard-ink);
}
.dashboard-brand-separator {
  color: var(--dashboard-border-strong);
  font-size: 15px;
}
.dashboard-brand-subtitle {
  font-size: 14px;
  font-weight: 500;
  color: var(--dashboard-muted);
}
.dashboard-period-label {
  font-size: 11px;
  font-weight: 600;
  color: var(--dashboard-muted-secondary);
  text-align: right;
  white-space: nowrap;
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: 8px;
}
.st-key-period_range [data-baseweb="input"] {
  background: var(--dashboard-subtle);
  border-color: var(--dashboard-border-strong);
  border-radius: 6px;
}
.st-key-period_range input {
  font-size: 12px;
  font-weight: 700;
  color: var(--dashboard-ink);
}
.st-key-top_bar button {
  font-size: 12px;
  font-weight: 600;
  border-radius: 6px;
  min-height: 36px;
}
.st-key-top_bar button[kind="secondary"] {
  background: #FFFFFF;
  border: 1.2px solid var(--dashboard-border-strong);
  color: var(--dashboard-ink-secondary);
}
.st-key-top_bar button[kind="primary"] {
  background: var(--dashboard-blue);
  border-color: var(--dashboard-blue);
}

/* ------------------------- */
/* ---------- kpi ---------- */

/*
satu grid untuk kelima kartu. tiap kartu memakai subgrid empat baris
(judul, angka, keterangan, target), sehingga tinggi baris yang sama
disamakan antarkartu: area keterangan dan garis target selalu sejajar.
*/
.dashboard-kpi-row {
  display: grid;
  grid-template-columns: repeat(5, minmax(0, 1fr));
  grid-template-rows: repeat(4, auto);
  column-gap: 1rem;
  row-gap: 0;
}
.dashboard-kpi {
  display: grid;
  grid-row: span 4;
  grid-template-rows: subgrid;
  row-gap: 0;
  background: #fff;
  border: 1px solid var(--dashboard-border);
  border-radius: 8px;
  padding: 13px 18px 12px;
  min-height: 90px;
  box-sizing: border-box;
}
/* layar sempit: kartu bertumpuk satu kolom, tiap kartu mengatur tingginya sendiri */
@media (max-width: 640px) {
  .dashboard-kpi-row {
    grid-template-columns: minmax(0, 1fr);
    grid-template-rows: none;
    row-gap: 1rem;
  }
  .dashboard-kpi {
    grid-row: auto;
    grid-template-rows: auto auto 1fr auto;
  }
}
.dashboard-kpi-label {
  font-size: 11px;
  line-height: 16px;
  font-weight: 700;
  color: var(--dashboard-muted-secondary);
  letter-spacing: .5px;
  text-transform: uppercase;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.dashboard-kpi-value {
  font-size: 22px;
  line-height: 30px;
  font-weight: 800;
  color: var(--dashboard-ink);
  margin-top: 2px;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.dashboard-kpi-unit {
  font-size: 14px;
  font-weight: 600;
  color: var(--dashboard-muted-secondary);
}
.dashboard-kpi-footer {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 11px;
  line-height: 16px;
  font-weight: 500;
  color: var(--dashboard-muted-secondary);
  /* teks keterangan di tengah tinggi area keterangan */
  padding: 6px 0;
}
.dashboard-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: #16A34A;
  display: inline-block;
  flex: 0 0 7px;
}
/* baris target: bagian yang tidak muat turun ke baris berikutnya */
.dashboard-kpi-target {
  display: flex;
  align-items: flex-start;
  gap: 6px;
  font-size: 11px;
  line-height: 16px;
  font-weight: 600;
  padding-top: 6px;
  border-top: 1px solid #F1F5F9;
}
.dashboard-kpi-target .dashboard-dot {
  margin-top: 4.5px;
}
.dashboard-kpi-target-part {
  white-space: nowrap;
}

/* ------------------------------------ */
/* ---------- portofolio abc ---------- */

.dashboard-class-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.dashboard-class {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 0 14px;
  min-height: 88px;
  flex: 1;
  border-radius: 6px;
  border: 1px solid;
}
.dashboard-class-badge {
  width: 48px;
  height: 48px;
  flex: 0 0 48px;
  border-radius: 6px;
  color: #fff;
  font-size: 22px;
  font-weight: 800;
  display: flex;
  align-items: center;
  justify-content: center;
}
.dashboard-class-body {
  flex: 1;
  min-width: 0;
}
.dashboard-class-row {
  display: flex;
  justify-content: space-between;
  align-items: baseline;
  gap: 8px;
}
.dashboard-class-name {
  font-size: 13.5px;
  font-weight: 700;
  color: var(--dashboard-ink);
}
.dashboard-class-count {
  font-size: 13px;
  font-weight: 700;
  color: var(--dashboard-ink);
  white-space: nowrap;
}
.dashboard-class-revenue {
  font-size: 11px;
  font-weight: 600;
  margin-top: 6px;
}
.dashboard-class-share {
  font-size: 11px;
  color: var(--dashboard-muted-secondary);
  white-space: nowrap;
}

/* -------------------------------- */
/* ---------- segmentasi ---------- */

.dashboard-segment-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.dashboard-segment {
  position: relative;
  background: var(--dashboard-subtle);
  border: 1px solid var(--dashboard-border);
  border-radius: 6px;
  padding: 9px 14px 9px 16px;
  overflow: hidden;
}
.dashboard-segment-bar {
  position: absolute;
  left: 0;
  top: 0;
  bottom: 0;
  width: 5px;
}
.dashboard-segment-row {
  display: flex;
  align-items: center;
  gap: 10px;
}
.dashboard-segment-name {
  font-size: 13.5px;
  font-weight: 700;
  color: var(--dashboard-ink);
  white-space: nowrap;
}
.dashboard-segment-badge {
  font-size: 10px;
  font-weight: 700;
  padding: 3px 8px;
  border-radius: 4px;
  white-space: nowrap;
}
.dashboard-segment-count {
  margin-left: auto;
  font-size: 12.5px;
  font-weight: 700;
  color: var(--dashboard-ink);
  white-space: nowrap;
}
.dashboard-segment-label {
  font-size: 12px;
  font-weight: 700;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  min-width: 0;
}
.dashboard-segment-second-row { margin-top: 4px; }
.dashboard-segment-second-row .dashboard-segment-badge { margin-left: auto; }
.dashboard-segment-rfm {
  font-size: 10.5px;
  color: var(--dashboard-muted-secondary);
  white-space: nowrap;
}
.dashboard-segment-rfm b {
  color: var(--dashboard-ink-secondary);
  font-weight: 700;
}
.dashboard-composition-label {
  font-size: 11px;
  font-weight: 600;
  color: var(--dashboard-muted);
  margin: 12px 0 8px;
}
.dashboard-stacked-bar {
  display: flex;
  gap: 2px;
  height: 26px;
}
.dashboard-stacked-bar > div {
  border-radius: 4px;
  color: #fff;
  font-size: 10px;
  font-weight: 700;
  display: flex;
  align-items: center;
  justify-content: center;
  overflow: hidden;
  white-space: nowrap;
  min-width: 3px;
}
.dashboard-reconciliation {
  background: #fff;
  border: 1px solid var(--dashboard-border);
  border-radius: 6px;
  padding: 10px 12px;
  margin-top: 16px;
}
.dashboard-reconciliation-title {
  font-size: 11px;
  font-weight: 700;
  color: var(--dashboard-ink);
  margin-bottom: 8px;
}
.dashboard-reconciliation-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 6px 12px;
  font-size: 9.5px;
  font-weight: 600;
  color: var(--dashboard-ink-secondary);
}
.dashboard-reconciliation-grid span {
  display: inline-flex;
  align-items: center;
  gap: 5px;
}
.dashboard-reconciliation-grid i {
  width: 8px;
  height: 8px;
  border-radius: 2px;
  display: inline-block;
  flex: 0 0 8px;
}
.dashboard-reconciliation-total {
  border-top: 1px solid #F1F5F9;
  margin-top: 8px;
  padding-top: 8px;
  font-size: 10px;
  font-weight: 700;
  color: #15803D;
}

/* ------------------------------------- */
/* ---------- analisis silang ---------- */

/* proporsi belanja dan top 5 dibuat setinggi kolom tertinggi */
.st-key-section_cross [data-testid="stLayoutWrapper"]:has(> .st-key-section_share),
.st-key-section_cross [data-testid="stLayoutWrapper"]:has(> .st-key-top5_card) {
  flex: 1 1 auto;
  height: 100%;
}
.st-key-section_share, .st-key-top5_card {
  height: 100%;
  box-sizing: border-box;
}
.st-key-section_heatmap .dashboard-chart img {
  max-width: 1100px;
  margin: 0 auto;
}
.dashboard-swatch {
  width: 12px;
  height: 12px;
  border-radius: 2px;
  display: inline-block;
}
.dashboard-share-legend {
  display: flex;
  gap: 12px;
  font-size: 10px;
  color: var(--dashboard-ink-secondary);
  white-space: nowrap;
  padding-top: 2px;
}
.dashboard-share-legend span {
  display: inline-flex;
  align-items: center;
  gap: 4px;
}
.dashboard-share-row { margin-top: 18px; }
.dashboard-share-top {
  display: flex;
  justify-content: space-between;
  font-size: 11.5px;
  font-weight: 700;
  color: var(--dashboard-ink);
  margin-bottom: 7px;
}
.dashboard-share-top span {
  font-size: 10.5px;
  font-weight: 500;
  color: var(--dashboard-muted-secondary);
}
.dashboard-share-bar > div {
  border-radius: 3px;
  font-size: 10px;
}

/* --------------------------- */
/* ---------- top 5 ---------- */

.st-key-top5_card {
  background: #FFFFFF;
  border: 1px solid var(--dashboard-border);
  border-radius: 6px;
  padding: 12px 16px 14px;
}
.st-key-top5_card [data-testid="stVerticalBlock"] { gap: 6px; }
.st-key-top5_card [data-testid="stHorizontalBlock"] { gap: 8px; }
.st-key-top5_card [data-testid="stButtonGroup"] { justify-content: flex-end; }
.st-key-top5_card [data-testid="stButtonGroup"] button {
  font-size: 10px;
  min-height: 24px;
  padding: 2px 16px;
}
[class*="st-key-top5_item_"] {
  border: 1px solid var(--dashboard-border);
  border-radius: 6px;
  padding: 4px 12px 4px 6px;
  background: #fff;
}
[class*="st-key-top5_item_"] button {
  border-radius: 50%;
  width: 26px;
  height: 26px;
  min-height: 26px;
  padding: 0;
  background: #F1F5F9;
  border: 1.2px solid #94A3B8;
  color: var(--dashboard-muted-secondary);
}
[class*="st-key-top5_item_"] button:hover {
  border-color: var(--dashboard-blue);
  color: var(--dashboard-blue);
}
.dashboard-top-row {
  display: flex;
  align-items: center;
  gap: 10px;
  height: 38px;
}
.dashboard-rank {
  width: 30px;
  height: 30px;
  flex: 0 0 30px;
  border-radius: 4px;
  color: #fff;
  font-size: 13px;
  font-weight: 800;
  display: flex;
  align-items: center;
  justify-content: center;
}
.dashboard-top-body {
  flex: 1;
  min-width: 0;
}
.dashboard-top-name {
  font-size: 11.5px;
  font-weight: 700;
  color: var(--dashboard-ink);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.dashboard-top-class {
  font-size: 9.5px;
  color: var(--dashboard-muted-secondary);
  margin-top: 2px;
}
.dashboard-progress {
  width: 115px;
  flex: 0 0 115px;
  height: 12px;
  background: #F1F5F9;
  border-radius: 3px;
  overflow: hidden;
}
.dashboard-progress > div {
  height: 100%;
  border-radius: 3px;
}
.dashboard-top-value {
  width: 92px;
  flex: 0 0 92px;
  text-align: right;
  font-size: 12px;
  font-weight: 700;
  white-space: nowrap;
}
</style>
"""


def _show_figure(figure) -> None:
    """menampilkan figure matplotlib lalu menutupnya agar memori tidak menumpuk."""
    st.pyplot(figure, width="stretch")
    plt.close(figure)


def _section_title(title: str, subtitle: str) -> None:
    st.markdown(f"##### {title}")
    st.caption(subtitle)


# top bar
def brand_html() -> str:
    return (
        '<div class="dashboard-brand">'
        '<div class="dashboard-logo">XS</div>'
        '<span class="dashboard-brand-name">X STATIONERY</span>'
        '<span class="dashboard-brand-separator">|</span>'
        '<span class="dashboard-brand-subtitle">'
        'Dashboard Business Intelligence'
        '</span>'
        '</div>'
    )


CALENDAR_ICON = (
    '<svg width="15" height="16" viewBox="0 0 15 16" fill="none" '
    'aria-hidden="true">'
    '<rect x="0.7" y="2.7" width="13.6" height="12.6" rx="2" '
    'stroke="#64748B" stroke-width="1.4"/>'
    '<line x1="0.7" y1="6.5" x2="14.3" y2="6.5" '
    'stroke="#64748B" stroke-width="1.2"/>'
    '<circle cx="4.5" cy="10" r="1" fill="#64748B"/>'
    '<circle cx="7.5" cy="10" r="1" fill="#64748B"/>'
    '<circle cx="10.5" cy="10" r="1" fill="#64748B"/>'
    '</svg>'
)


def period_label_html() -> str:
    return f'<div class="dashboard-period-label">{CALENDAR_ICON}PERIODE:</div>'


# indikator kinerja utama
KPI_STATUS_COLOR = {
    "below_minimum": "#DC2626",
    "below_target": "#D97706",
    "achieved": "#16A34A",
}


def kpi_target_html(target: dict, target_text: str) -> str:
    """
    baris target: status capaian bila rentang satu bulan penuh,
    selain itu angka target per bulan.
    """
    if target["status"] is None:
        color = "#94A3B8"
        parts = [f"Target {target_text}", "per bulan"]
    else:
        color = KPI_STATUS_COLOR[target["status"]]
        percentage = format_percentage(target["percentage"], 0)
        status_label = KPI_STATUS_LABEL[target["status"]]
        parts = [f"Target {target_text} ·", f"{percentage} ·", status_label]

    # tiap bagian tidak dipotong; bagian yang tidak muat pindah ke baris berikutnya
    part_html = " ".join(
        f'<span class="dashboard-kpi-target-part">{escape(part)}</span>'
        for part in parts
    )
    return (
        f'<div class="dashboard-kpi-target" style="color:{color}">'
        f'<span class="dashboard-dot" style="background:{color}"></span>'
        f'<span>{part_html}</span>'
        f'</div>'
    )


def kpi_card_html(
    label: str,
    value: str,
    unit: str,
    footer: str,
    target_html: str = "",
) -> str:
    unit_html = ""
    full_value = value
    if unit:
        unit_html = f' <span class="dashboard-kpi-unit">{escape(unit)}</span>'
        full_value = f"{value} {unit}"

    # title menampilkan angka lengkap saat kursor diarahkan ke angka yang terpotong
    return (
        f'<div class="dashboard-kpi">'
        f'<div class="dashboard-kpi-label" title="{escape(label)}">{escape(label)}</div>'
        f'<div class="dashboard-kpi-value" title="{escape(full_value)}">'
        f'{escape(value)}{unit_html}</div>'
        f'<div class="dashboard-kpi-footer">'
        f'<span class="dashboard-dot"></span>{escape(footer)}'
        f'</div>'
        f'{target_html}'
        f'</div>'
    )


def render_kpis(kpi: dict, start: date, end: date) -> None:
    targets = kpi_targets(kpi, start, end)

    revenue_target = format_rupiah_short(targets["revenue"]["target"])
    orders_target = format_integer(targets["orders"]["target"])
    customers_target = format_integer(targets["customers"]["target"])
    aov_target = format_rupiah(targets["aov"]["target"])
    units_target = format_integer(targets["units"]["target"])

    cards = [
        (
            "Total Pendapatan",
            format_rupiah(kpi["revenue"]),
            "",
            f"Periode {start:%d/%m/%Y} – {end:%d/%m/%Y}",
            kpi_target_html(targets["revenue"], revenue_target),
        ),
        (
            "Total Pesanan Selesai",
            format_integer(kpi["orders"]),
            "Pesanan",
            "Nomor pesanan unik berstatus Selesai",
            kpi_target_html(targets["orders"], orders_target),
        ),
        (
            "Jumlah Pelanggan Unik",
            format_integer(kpi["customers"]),
            "Pelanggan",
            "Hanya pelanggan teridentifikasi",
            kpi_target_html(targets["customers"], customers_target),
        ),
        (
            "Rata-rata Nilai Pesanan",
            format_rupiah(kpi["aov"]),
            "/pesanan",
            "Total pendapatan ÷ total pesanan",
            kpi_target_html(targets["aov"], aov_target),
        ),
        (
            "Total Produk Terjual",
            format_integer(kpi["units"]),
            "Unit",
            "Kuantitas bersih setelah retur",
            kpi_target_html(targets["units"], units_target),
        ),
    ]

    card_html = "".join(kpi_card_html(*card) for card in cards)
    st.html(f'<div class="dashboard-kpi-row">{card_html}</div>')


# portofolio produk (abc)
def _class_values(abc: pd.DataFrame, column: str) -> list[float]:
    """nilai satu kolom untuk kelas A, B, C secara berurutan."""
    return [float(abc.loc[abc_class, column]) for abc_class in ABC_CLASSES]


def pareto_figure(abc: pd.DataFrame):
    """
    grafik pareto: batang persentase pendapatan per kelas
    dan garis persentase kumulatif.
    """
    figure, axis = plt.subplots(figsize=(8, 2.7), dpi=100)
    positions = list(range(len(ABC_CLASSES)))
    percentages = _class_values(abc, "revenue_percentage")
    revenues = _class_values(abc, "revenue")
    cumulative_percentages = _class_values(abc, "cumulative_percentage")

    # batang pendapatan per kelas
    bar_colors = [CLASS_COLORS[abc_class]["main"] for abc_class in ABC_CLASSES]
    axis.bar(positions, percentages, width=0.6, color=bar_colors, zorder=2)

    for position, percentage, revenue in zip(positions, percentages, revenues):
        label = format_rupiah_short(revenue)
        # label pendapatan di dalam batang bila batang cukup tinggi,
        # di atas batang bila pendek
        if percentage >= 20:
            axis.text(
                position,
                percentage / 2,
                label,
                ha="center",
                va="center",
                fontsize=8,
                fontweight="bold",
                color="white",
                zorder=4,
            )
        else:
            axis.text(
                position,
                percentage + 2,
                label,
                ha="center",
                va="bottom",
                fontsize=8,
                fontweight="bold",
                zorder=4,
            )

    # garis ambang batas 80% dan 95% (label di ujung kanan, di bawah garis)
    for threshold, color in ((80, "#16A34A"), (95, "#D97706")):
        axis.axhline(threshold, color=color, lw=1, ls="--", zorder=1)
        axis.text(
            2.65,
            threshold - 1.5,
            f"Ambang {threshold}%",
            ha="right",
            va="top",
            fontsize=7,
            color=color,
            fontweight="bold",
        )

    # garis persentase kumulatif (label di kiri atas titik)
    axis.plot(
        positions,
        cumulative_percentages,
        color="#2563EB",
        lw=2,
        marker="o",
        zorder=3,
    )
    label_box = dict(boxstyle="round,pad=0.15", fc="white", ec="none", alpha=0.85)
    for position, cumulative_percentage in zip(positions, cumulative_percentages):
        axis.text(
            position - 0.06,
            cumulative_percentage + 2.5,
            format_percentage(cumulative_percentage),
            ha="right",
            va="bottom",
            fontsize=8,
            color="#2563EB",
            fontweight="bold",
            zorder=5,
            bbox=label_box,
        )

    class_labels = [f"Kelas {abc_class}" for abc_class in ABC_CLASSES]
    axis.set_xticks(positions, class_labels, fontsize=9)
    axis.set_xlim(-0.5, 2.7)
    axis.set_ylim(0, 112)
    axis.set_ylabel("% pendapatan", fontsize=8)
    axis.tick_params(axis="y", labelsize=8)
    for side in ("top", "right"):
        axis.spines[side].set_visible(False)
    figure.tight_layout()
    return figure


def _abc_class_html(abc_class: str, row: pd.Series) -> str:
    """kartu satu kelas abc: lencana, jumlah produk, dan kontribusi pendapatan."""
    colors = CLASS_COLORS[abc_class]
    products = format_integer(row["products"])
    revenue_percentage = format_percentage(row["revenue_percentage"])
    revenue = format_rupiah_short(row["revenue"])
    product_percentage = format_percentage(row["product_percentage"])

    card_style = f'background:{colors["background"]};border-color:{colors["border"]}'
    return (
        f'<div class="dashboard-class" style="{card_style}">'
        f'<div class="dashboard-class-badge" style="background:{colors["main"]}">'
        f'{abc_class}'
        f'</div>'
        f'<div class="dashboard-class-body">'
        f'<div class="dashboard-class-row">'
        f'<span class="dashboard-class-name">Kelas {abc_class}</span>'
        f'<span class="dashboard-class-count">{products} Produk</span>'
        f'</div>'
        f'<div class="dashboard-class-row">'
        f'<span class="dashboard-class-revenue" style="color:{colors["text"]}">'
        f'{revenue_percentage} Pendapatan ({revenue})'
        f'</span>'
        f'<span class="dashboard-class-share">{product_percentage} Produk Induk</span>'
        f'</div>'
        f'</div>'
        f'</div>'
    )


def _abc_class_list_html(abc: pd.DataFrame) -> str:
    rows = []
    for abc_class in ABC_CLASSES:
        rows.append(_abc_class_html(abc_class, abc.loc[abc_class]))
    return f'<div class="dashboard-class-list">{"".join(rows)}</div>'


def render_abc(abc: pd.DataFrame) -> None:
    with st.container(border=True, key="section_abc"):
        _section_title(
            "1. Portofolio Produk (ABC Pareto Analysis)",
            "Kelas A: produk dengan pendapatan terbesar yang menyumbang 80% pertama. "
            "Kelas B: penyumbang 15% berikutnya. Kelas C: penyumbang 5% sisanya.",
        )
        list_column, chart_column = st.columns([1, 1.5], gap="large")
        list_column.html(_abc_class_list_html(abc))
        with chart_column:
            st.markdown(
                "**Grafik Pareto: Pendapatan per Kelas & Persentase Kumulatif**"
            )
            _show_figure(pareto_figure(abc))


# segmentasi pelanggan
def _stacked_bar_html(parts: list[tuple[float, str, str, str]]) -> str:
    """parts: (persen, warna, label lengkap, label pendek)."""
    total = sum(percentage for percentage, *_ in parts) or 1
    cells = []
    for percentage, color, full_label, short_label in parts:
        if percentage <= 0:
            continue
        share = percentage / total * 100

        # label lengkap bila porsi lebar, label pendek bila sedang,
        # tanpa label bila sempit
        if share >= 13:
            label = full_label
        elif share >= 5:
            label = short_label
        else:
            label = ""

        cells.append(
            f'<div style="flex:{share:.4f} 1 0;background:{color}" '
            f'title="{escape(full_label)}">'
            f'{escape(label)}'
            f'</div>'
        )
    return f'<div class="dashboard-stacked-bar">{"".join(cells)}</div>'


def _rfm_profile_html(profile: SegmentProfile | None) -> str:
    """
    rata-rata recency, frequency, dan monetary segmen beserta panah pola
    terhadap rata-rata seluruh pelanggan.
    """
    if profile is None:
        return '<span class="dashboard-segment-rfm"></span>'

    values = (
        ("R", f"{format_number(profile.recency)} hari"),
        ("F", f"{format_number(profile.frequency, 2)} kali"),
        ("M", format_rupiah(profile.monetary)),
    )
    parts = []
    for (letter, text), arrow in zip(values, profile.pattern):
        color = "#16A34A" if arrow == "↑" else "#DC2626"
        arrow_html = (
            f'<span style="color:{color};font-weight:800">{arrow}</span>'
        )
        parts.append(f"{letter}: <b>{text}</b> {arrow_html}")

    profile_text = " • ".join(parts)
    return f'<span class="dashboard-segment-rfm">Rata-rata {profile_text}</span>'


def _segment_card_html(
    index: int,
    code: str,
    row: pd.Series,
    profile: SegmentProfile | None,
) -> str:
    """kartu satu segmen: nama, jumlah pelanggan, profil rfm, dan porsi pendapatan."""
    color, tint = segment_color(index)
    customers = format_integer(row["customers"])
    revenue_percentage = format_percentage(row["revenue_percentage"])

    if profile:
        title = profile.title
        name = (
            f'<span class="dashboard-segment-label" style="color:{color}">'
            f'{escape(profile.description)}'
            f'</span>'
        )
    else:
        title = f"Segmen {code}"
        name = ""

    return (
        f'<div class="dashboard-segment">'
        f'<div class="dashboard-segment-bar" style="background:{color}"></div>'
        f'<div class="dashboard-segment-row">'
        f'<span class="dashboard-segment-name">{escape(title)}</span>'
        f'{name}'
        f'<span class="dashboard-segment-count">{customers} Pelanggan</span>'
        f'</div>'
        f'<div class="dashboard-segment-row dashboard-segment-second-row">'
        f'{_rfm_profile_html(profile)}'
        f'<span class="dashboard-segment-badge" '
        f'style="background:{tint};color:{color}">'
        f'{revenue_percentage} pendapatan'
        f'</span>'
        f'</div>'
        f'</div>'
    )


def _segment_list_html(
    segment_summary: pd.DataFrame,
    codes: list[str],
    profiles: dict[str, SegmentProfile],
) -> str:
    cards = []
    for index, code in enumerate(codes):
        row = segment_summary.loc[code]
        profile = profiles.get(code)
        cards.append(_segment_card_html(index, code, row, profile))
    return f'<div class="dashboard-segment-list">{"".join(cards)}</div>'


def _reconciliation_item_html(
    color: str,
    label: str,
    row: pd.Series,
    span_style: str = "",
) -> str:
    """satu baris rincian kontribusi: kotak warna, label, pendapatan, dan persen."""
    revenue = format_rupiah_short(row["revenue"])
    revenue_percentage = format_percentage(row["revenue_percentage"])
    return (
        f"<span{span_style}>"
        f'<i style="background:{color}"></i>'
        f"{label}: {revenue} ({revenue_percentage})"
        f"</span>"
    )


def _composition_html(
    segment_summary: pd.DataFrame,
    codes: list[str],
    total_revenue: float,
) -> str:
    customer_parts = []
    revenue_parts = []
    reconciliation = []

    for index, code in enumerate(codes):
        color, _ = segment_color(index)
        row = segment_summary.loc[code]

        customer_percentage = format_percentage(row["customer_percentage"], 0)
        customer_parts.append((
            row["customer_percentage"],
            color,
            f"{customer_percentage} ({code})",
            customer_percentage,
        ))

        revenue_percentage = format_percentage(row["revenue_percentage"])
        revenue_parts.append((
            row["revenue_percentage"],
            color,
            f"{revenue_percentage} ({code})",
            revenue_percentage,
        ))

        reconciliation.append(_reconciliation_item_html(color, code, row))

    # pesanan tanpa identitas hanya masuk porsi pendapatan, bukan porsi akun
    guest = segment_summary.loc[GUEST_CODE]
    guest_percentage = format_percentage(guest["revenue_percentage"])
    revenue_parts.append((
        guest["revenue_percentage"],
        GUEST_COLOR,
        f"{guest_percentage} ({GUEST_LABEL})",
        guest_percentage,
    ))
    reconciliation.append(_reconciliation_item_html(
        GUEST_COLOR,
        GUEST_LABEL,
        guest,
        span_style=' style="color:#475569"',
    ))

    total_customers = int(segment_summary.loc[codes, "customers"].sum())
    total_percentage = format_percentage(segment_summary["revenue_percentage"].sum())
    return (
        f'<div class="dashboard-composition-label">'
        f'Porsi Jumlah Akun Pelanggan '
        f'({format_integer(total_customers)} Akun Teridentifikasi)'
        f'</div>'
        f'{_stacked_bar_html(customer_parts)}'
        f'<div class="dashboard-composition-label">'
        f'Porsi Kontribusi Pendapatan (Total: 100%)'
        f'</div>'
        f'{_stacked_bar_html(revenue_parts)}'
        f'<div class="dashboard-reconciliation">'
        f'<div class="dashboard-reconciliation-title">'
        f'Rincian Kontribusi Pendapatan per Kelompok:'
        f'</div>'
        f'<div class="dashboard-reconciliation-grid">{"".join(reconciliation)}</div>'
        f'<div class="dashboard-reconciliation-total">'
        f'Total Pendapatan: {format_rupiah(total_revenue)} ({total_percentage})'
        f'</div>'
        f'</div>'
    )


def render_segments(
    segment_summary: pd.DataFrame,
    codes: list[str],
    profiles: dict[str, SegmentProfile],
    total_revenue: float,
) -> None:
    with st.container(border=True, key="section_segment"):
        _section_title(
            "2. Segmentasi Pelanggan (RFM + K-Means)",
            f"Pelanggan dikelompokkan menjadi {len(codes)} segmen berdasarkan kapan "
            "terakhir belanja, seberapa sering, dan berapa besar belanjanya",
        )
        list_column, chart_column = st.columns([1.3, 1], gap="large")
        list_column.html(_segment_list_html(segment_summary, codes, profiles))
        list_column.caption(
            "R = hari sejak belanja terakhir, F = jumlah pesanan, M = total belanja. "
            "↑ / ↓ = lebih baik / lebih buruk dari rata-rata seluruh pelanggan. "
            "Nilai dihitung dari seluruh periode data."
        )
        with chart_column:
            st.markdown("**Komposisi Pelanggan vs Pendapatan**")
            st.html(_composition_html(segment_summary, codes, total_revenue))


# analisis silang
def _heatmap_row_label(code: str, profiles: dict[str, SegmentProfile]) -> str:
    """label baris heatmap: kode + nama segmen, atau label tanpa identitas."""
    if code == GUEST_CODE:
        return GUEST_LABEL
    if code in profiles:
        return f"{profiles[code].title}\n{profiles[code].description}"
    return code


def _heatmap_cell_text(revenue: float, quantity: float, total_revenue: float) -> str:
    """isi satu sel heatmap: pendapatan, % total pendapatan, dan unit."""
    if total_revenue:
        percentage = revenue / total_revenue * 100
    else:
        percentage = 0
    return (
        f"{format_rupiah_short(revenue)}\n"
        f"{format_percentage(percentage)}\n"
        f"{format_integer(quantity)} unit"
    )


def heatmap_chart_image(
    revenue_crosstab: pd.DataFrame,
    quantity_crosstab: pd.DataFrame,
    codes: list[str],
    profiles: dict[str, SegmentProfile],
    total_revenue: float,
) -> str:
    """
    heatmap tabulasi silang (k+1) x 3 dengan seaborn:
    pendapatan, % total pendapatan, dan unit per sel.
    """
    rows = codes + [GUEST_CODE]
    labels = [_heatmap_row_label(code, profiles) for code in rows]
    data = revenue_crosstab.loc[rows, ABC_CLASSES].astype(float)

    annotations = []
    for row in rows:
        row_annotations = []
        for abc_class in ABC_CLASSES:
            row_annotations.append(_heatmap_cell_text(
                data.loc[row, abc_class],
                quantity_crosstab.loc[row, abc_class],
                total_revenue,
            ))
        annotations.append(row_annotations)

    row_totals = data.sum(axis=1)

    # dibuat lebar karena heatmap menempati satu baris penuh
    figure, axis = plt.subplots(figsize=(11, 0.5 + 0.8 * len(rows)), dpi=100)
    figure.patch.set_alpha(0)
    sns.heatmap(
        data,
        ax=axis,
        cmap=HEATMAP_COLORMAP,
        vmin=0,
        vmax=max(float(data.values.max()), 1.0),
        cbar=False,
        annot=annotations,
        fmt="",
        annot_kws={"fontsize": 9, "fontweight": "bold", "linespacing": 1.3},
        linewidths=3,
        linecolor="white",
        xticklabels=[f"KELAS {abc_class}" for abc_class in ABC_CLASSES],
        yticklabels=labels,
    )

    # judul kolom total pendapatan
    axis.annotate(
        "TOTAL PENDAPATAN",
        xy=(3.62, 1),
        xycoords=("data", "axes fraction"),
        xytext=(0, 4),
        textcoords="offset points",
        ha="center",
        va="bottom",
        fontsize=8.8,
        fontweight="bold",
        color="#475569",
    )
    axis.xaxis.tick_top()
    axis.tick_params(length=0, pad=6)
    for tick, abc_class in zip(axis.get_xticklabels(), ABC_CLASSES):
        tick.set(
            color=CLASS_COLORS[abc_class]["main"],
            fontsize=9.5,
            fontweight="bold",
        )
    for tick in axis.get_yticklabels():
        tick.set(
            rotation=0,
            ha="right",
            fontsize=9.5,
            fontweight="bold",
            color="#0F172A",
            linespacing=1.35,
        )
    axis.set_xlabel("")
    axis.set_ylabel("")

    # kolom total pendapatan tiap baris
    for index, code in enumerate(rows):
        axis.text(
            3.62,
            index + 0.5,
            format_rupiah_short(row_totals.loc[code]),
            ha="center",
            va="center",
            fontsize=10.5,
            fontweight="bold",
            color="#0F172A",
        )

    # gambar disimpan sebagai svg di memori lalu disisipkan ke html
    buffer = io.BytesIO()
    figure.savefig(
        buffer,
        format="svg",
        transparent=True,
        bbox_inches="tight",
        pad_inches=0.03,
    )
    plt.close(figure)
    encoded = base64.b64encode(buffer.getvalue()).decode()
    return (
        f'<img alt="Heatmap matriks analisis silang" '
        f'src="data:image/svg+xml;base64,{encoded}"/>'
    )


def _share_legend_html() -> str:
    """legenda warna kelas A, B, C untuk bar proporsi belanja."""
    items = []
    for abc_class in ABC_CLASSES:
        color = CLASS_COLORS[abc_class]["main"]
        items.append(
            f'<span>'
            f'<i class="dashboard-swatch" style="background:{color}"></i>'
            f'Kelas {abc_class}'
            f'</span>'
        )
    return "".join(items)


def _share_parts(spending_share: pd.DataFrame, code: str) -> list[tuple]:
    """potongan bar proporsi belanja satu segmen untuk kelas A, B, C."""
    parts = []
    for abc_class in ABC_CLASSES:
        percentage = float(spending_share.loc[code, abc_class])
        short_label = format_percentage(percentage, 0)
        # hanya kelas A yang ditulis lengkap "Kelas A"
        if abc_class == "A":
            full_label = f"{short_label} Kelas {abc_class}"
        else:
            full_label = f"{short_label} {abc_class}"
        color = CLASS_COLORS[abc_class]["main"]
        parts.append((percentage, color, full_label, short_label))
    return parts


def _spending_share_html(
    spending_share: pd.DataFrame,
    segment_summary: pd.DataFrame,
    codes: list[str],
    profiles: dict[str, SegmentProfile],
) -> str:
    rows = []
    for code in codes:
        parts = _share_parts(spending_share, code)
        title = profiles[code].full_name if code in profiles else code
        revenue_percentage = format_percentage(
            segment_summary.loc[code, "revenue_percentage"]
        )
        rows.append(
            f'<div class="dashboard-share-row">'
            f'<div class="dashboard-share-top">'
            f'{escape(title)}'
            f'<span>Kontribusi: {revenue_percentage} Pendapatan</span>'
            f'</div>'
            f'<div class="dashboard-share-bar">{_stacked_bar_html(parts)}</div>'
            f'</div>'
        )
    legend = _share_legend_html()
    return f'<div class="dashboard-share-legend">{legend}</div>{"".join(rows)}'


def top_item_html(rank: int, row: pd.Series, max_revenue: float) -> str:
    abc_class = str(row["abc_class"])
    color = CLASS_COLORS.get(abc_class, CLASS_COLORS["A"])["main"]
    rank_color = "#2563EB" if abc_class == "A" else color
    bar_color = "#2563EB" if abc_class == "A" else color

    if max_revenue:
        width = row["revenue"] / max_revenue * 100
    else:
        width = 0

    name = escape(str(row["product"]))
    quantity = format_integer(row["quantity"])
    revenue = format_rupiah_short(row["revenue"])
    return (
        f'<div class="dashboard-top-row">'
        f'<div class="dashboard-rank" style="background:{rank_color}">{rank}</div>'
        f'<div class="dashboard-top-body">'
        f'<div class="dashboard-top-name" title="{name}">{name}</div>'
        f'<div class="dashboard-top-class">'
        f'Kelas {abc_class} • {quantity} unit'
        f'</div>'
        f'</div>'
        f'<div class="dashboard-progress">'
        f'<div style="width:{width:.1f}%;background:{bar_color}"></div>'
        f'</div>'
        f'<div class="dashboard-top-value" style="color:{bar_color}">{revenue}</div>'
        f'</div>'
    )


def _render_heatmap(
    summary: dict,
    codes: list[str],
    profiles: dict[str, SegmentProfile],
    total_revenue: float,
) -> None:
    """A. heatmap matriks silang (satu baris penuh)."""
    with st.container(border=True, key="section_heatmap"):
        st.markdown("**A. Matriks Analisis Silang Pelanggan × Produk**")
        image = heatmap_chart_image(
            summary["revenue_crosstab"],
            summary["quantity_crosstab"],
            codes,
            profiles,
            total_revenue,
        )
        st.html('<div class="dashboard-chart">' + image + '</div>')
        st.caption(
            "Warna makin pekat = pendapatan makin besar. "
            "Baris Tanpa Identitas disertakan agar jumlah seluruh sel sama "
            f"dengan total pendapatan ({format_rupiah_short(total_revenue)})."
        )


def _render_spending_share(
    share_column,
    summary: dict,
    codes: list[str],
    profiles: dict[str, SegmentProfile],
) -> None:
    """B. proporsi belanja per segmen."""
    with share_column.container(border=True, key="section_share"):
        st.markdown("**B. Komposisi Proporsi Belanja per Segmen**")
        share_html = _spending_share_html(
            summary["spending_share"],
            summary["segment"],
            codes,
            profiles,
        )
        st.html(share_html)
        st.caption(
            "Setiap batang adalah 100% belanja satu segmen, "
            "dibagi ke produk kelas A, B, dan C."
        )


def _render_top_products(
    top_column,
    summary: dict,
    codes: list[str],
    profiles: dict[str, SegmentProfile],
    on_info: Callable[[str, str, str], None],
) -> None:
    """C. top 5 produk per segmen dengan tombol info rincian variasi."""
    first_code = codes[0] if codes else None

    with top_column.container(key="top5_card"):
        title_column, toggle_column = st.columns(
            [1, 1],
            vertical_alignment="center",
        )
        title_column.markdown("**C. Top 5 Produk per Segmen**")
        with toggle_column.container(horizontal_alignment="right"):
            selected = st.segmented_control(
                "Pilih segmen",
                options=codes,
                default=first_code,
                key="top5_segment",
                label_visibility="collapsed",
            )
        segment = selected or first_code
        if segment in profiles:
            st.caption(profiles[segment].full_name)

        top_products = summary["top_products"].get(segment)
        if top_products is None or top_products.empty:
            st.info("Belum ada transaksi segmen ini pada rentang tanggal terpilih.")
            return

        max_revenue = float(top_products["revenue"].max())
        for index, row in top_products.iterrows():
            with st.container(key=f"top5_item_{index}"):
                button_column, body_column = st.columns(
                    [0.07, 0.93],
                    vertical_alignment="center",
                )
                clicked = button_column.button(
                    "",
                    icon=":material/info:",
                    key=f"info_{segment}_{index}",
                    help="Lihat rincian variasi produk",
                )
                if clicked:
                    on_info(segment, row["product_id"], str(row["product"]))
                body_column.html(top_item_html(index + 1, row, max_revenue))
        st.caption("Klik ikon info (i) untuk melihat rincian variasi produk.")


def render_cross(
    summary: dict,
    codes: list[str],
    profiles: dict[str, SegmentProfile],
    total_revenue: float,
    on_info: Callable[[str, str, str], None],
) -> None:
    with st.container(border=True, key="section_cross"):
        segment_range = f"{codes[0]}–{codes[-1]}" if codes else "-"
        _section_title(
            "3. Analisis Silang: Segmentasi Pelanggan × Portofolio Produk",
            f"Hubungan alokasi belanja antara segmen pelanggan ({segment_range}) "
            "dan kelas produk (A, B, C)",
        )
        _render_heatmap(summary, codes, profiles, total_revenue)

        # proporsi belanja dan top 5 berdampingan di baris berikutnya
        share_column, top_column = st.columns([1, 1.15])
        _render_spending_share(share_column, summary, codes, profiles)
        _render_top_products(top_column, summary, codes, profiles, on_info)


# dialog rincian variasi
def render_variation(
    detail: pd.DataFrame,
    product: str,
    segment_title: str,
    start: date,
    end: date,
) -> None:
    st.markdown(f"**{product}**")
    st.caption(f"{segment_title} • Periode {start:%d/%m/%Y} – {end:%d/%m/%Y}")
    if detail.empty:
        st.info("Tidak ada transaksi pada rentang tanggal ini.")
        return

    table = pd.DataFrame({
        "Variasi": detail["variation"],
        "Kuantitas Bersih": detail["quantity"].map(format_integer),
        "Pendapatan": detail["revenue"].map(format_rupiah),
        "Kontribusi": detail["revenue_percentage"].map(format_percentage),
    })
    total = pd.DataFrame([{
        "Variasi": "Total",
        "Kuantitas Bersih": format_integer(detail["quantity"].sum()),
        "Pendapatan": format_rupiah(detail["revenue"].sum()),
        "Kontribusi": "100%",
    }])
    full_table = pd.concat([table, total], ignore_index=True)
    st.dataframe(full_table, hide_index=True, width="stretch")
