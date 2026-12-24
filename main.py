# main.py
import io
import gc
import json
import calendar
import os
from datetime import datetime

import pandas as pd
import streamlit as st
from dotenv import load_dotenv
from streamlit_sortables import sort_items

from blob_storage import (
    upload_bytes_to_blob, download_blob_to_bytes,
    list_sap_export_files, download_and_merge_date_group,
    sap_export_exists, GCS_SAP_FOLDER,
)
from db import (
    init_db, period_exists, get_output_versions,
    register_raw_file, register_output_version,
    get_sync_status, get_sap_files_for_period,
)

load_dotenv()
init_db()

STORAGE_TYPE = os.getenv("STORAGE_TYPE", "azure").lower()
if STORAGE_TYPE == "gcs":
    GCS_BUCKET       = os.getenv("GCS_BUCKET")
    RAW_CONTAINER    = os.getenv("GCS_RAW_FOLDER")
    OUTPUT_CONTAINER = os.getenv("GCS_OUTPUT_FOLDER")
else:
    GCS_BUCKET       = None
    RAW_CONTAINER    = os.getenv("AZURE_BLOB_RAW_CONTAINER")
    OUTPUT_CONTAINER = os.getenv("AZURE_BLOB_OUTPUT_CONTAINER")

# =====================================================
# PAGE CONFIG
# =====================================================
st.set_page_config(
    layout="wide",
    page_title="Acme Paints — Transposition Engine",
    page_icon="🎨"
)

# ── Toast notifications ────────────────────────────────────────────────

# ── Global CSS — system fonts, no external requests ───────────────────
st.markdown("""
<style>
/* ── System fonts — no Google Fonts, no HTTP request ── */
html, body, [class*="css"] {
    font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI',
                 system-ui, sans-serif !important;
}

/* ── Force light colour scheme globally ───────────────────────────
   Prevents macOS Safari / system dark mode from overriding colours.
   Applied ONLY to root containers (not every child via *) so inline
   styles on custom HTML cards/badges are never overridden.          */
:root,
html,
body,
.stApp {
    color-scheme: light only !important;
    color: #1a1a1a !important;
    background-color: #F4F2EE !important;
}
/* Streamlit internal iframes (file uploader, drag-sort widgets) */
iframe {
    color-scheme: light only !important;
}
.stApp { background: #F4F2EE; color: #1a1a1a !important; }
.main .block-container { padding: 0rem 3rem 3rem 3rem; max-width: 1400px; color: #1a1a1a !important; }
#MainMenu, footer, header { visibility: hidden; }

/* ── Buttons ── */
.stButton button {
    font-weight: 700 !important;
    font-size: 13px !important;
    border-radius: 8px !important;
    padding: 9px 22px !important;
    border: 2px solid #1a1a1a !important;
    background: #1a1a1a !important;
    color: #ffffff !important;
    letter-spacing: 0.4px !important;
    box-shadow: 3px 3px 0px #E74C3C !important;
    transition: box-shadow 0.15s ease !important;
    color-scheme: light !important;
    -webkit-text-fill-color: #ffffff !important;
}
.stButton button:hover {
    box-shadow: 5px 5px 0px #E74C3C !important;
}
.stButton button p,
.stButton button span,
.stButton button div,
.stButton button * {
    color: #ffffff !important;
    -webkit-text-fill-color: #ffffff !important;
}

/* ── Download buttons ── */
.stDownloadButton button {
    font-weight: 700 !important;
    font-size: 13px !important;
    border-radius: 8px !important;
    padding: 9px 22px !important;
    border: 2px solid #16A34A !important;
    background: #ffffff !important;
    color: #16A34A !important;
    box-shadow: 3px 3px 0px #16A34A !important;
    transition: box-shadow 0.15s ease !important;
}
.stDownloadButton button:hover {
    background: #f0fdf4 !important;
    box-shadow: 5px 5px 0px #16A34A !important;
}

/* ── Selectbox ── */
.stSelectbox > div > div {
    border-radius: 8px !important;
    border: 2px solid #e0ddd6 !important;
    background: #ffffff !important;
    color: #1a1a1a !important;
    font-size: 14px !important;
}
.stSelectbox > div > div:focus-within {
    border-color: #1a1a1a !important;
    box-shadow: 3px 3px 0px #F39C12 !important;
}
.stSelectbox label {
    font-weight: 700 !important;
    font-size: 11px !important;
    text-transform: uppercase !important;
    letter-spacing: 1.5px !important;
    color: #888 !important;
}

/* ── File uploader — full dark-mode override ── */
.stFileUploader > div,
[data-testid="stFileUploader"] > div,
[data-testid="stFileUploaderDropzone"] {
    border: 2px dashed #c8c4bc !important;
    border-radius: 12px !important;
    background: #ffffff !important;
    color: #1a1a1a !important;
}
.stFileUploader > div:hover,
[data-testid="stFileUploaderDropzone"]:hover {
    border-color: #1a1a1a !important;
    background: #fafaf8 !important;
}
/* Every text node inside the dropzone — color only, let background inherit */
[data-testid="stFileUploaderDropzone"] *,
[data-testid="stFileUploaderDropzone"] p,
[data-testid="stFileUploaderDropzone"] span,
[data-testid="stFileUploaderDropzone"] small,
[data-testid="stFileUploaderDropzone"] div,
[data-testid="stFileUploader"] span,
[data-testid="stFileUploader"] p,
[data-testid="stFileUploader"] small {
    color: #1a1a1a !important;
    -webkit-text-fill-color: #1a1a1a !important;
}
/* Browse-files button inside uploader */
[data-testid="stFileUploaderDropzone"] button,
[data-testid="stFileUploader"] button {
    background: #1a1a1a !important;
    color: #ffffff !important;
    -webkit-text-fill-color: #ffffff !important;
    border: none !important;
    border-radius: 6px !important;
    padding: 6px 14px !important;
    font-size: 13px !important;
    font-weight: 600 !important;
    box-shadow: none !important;
}
[data-testid="stFileUploaderDropzone"] button *,
[data-testid="stFileUploader"] button * {
    color: #ffffff !important;
    -webkit-text-fill-color: #ffffff !important;
}
/* SVG icons inside the uploader (cloud/upload icon) */
[data-testid="stFileUploaderDropzone"] svg,
[data-testid="stFileUploader"] svg {
    fill: #6B7280 !important;
    color: #6B7280 !important;
}
/* Uploaded file name row */
[data-testid="stFileUploaderFile"],
[data-testid="stFileUploaderFile"] *,
[data-testid="stFileUploaderFileName"],
[data-testid="stFileUploaderFileName"] * {
    color: #1a1a1a !important;
    -webkit-text-fill-color: #1a1a1a !important;
    background: #F9FAFB !important;
}
[data-testid="stFileUploaderDeleteBtn"] button {
    color: #6B7280 !important;
    background: transparent !important;
}
.stFileUploader label {
    font-weight: 700 !important;
    font-size: 11px !important;
    text-transform: uppercase !important;
    letter-spacing: 1.5px !important;
    color: #888 !important;
}

/* ── Alerts ── */
div[data-testid="stInfoMessage"] {
    background: #EEF2FF !important;
    border-left: 4px solid #4f6ef7 !important;
    border-radius: 0 8px 8px 0 !important;
    color: #1a1a1a !important;
}
div[data-testid="stSuccessMessage"] {
    background: #F0FDF4 !important;
    border-left: 4px solid #16A34A !important;
    border-radius: 0 8px 8px 0 !important;
    color: #1a1a1a !important;
}
div[data-testid="stWarningMessage"] {
    background: #FFFBEB !important;
    border-left: 4px solid #F39C12 !important;
    border-radius: 0 8px 8px 0 !important;
    color: #1a1a1a !important;
}
div[data-testid="stErrorMessage"] {
    background: #FEF2F2 !important;
    border-left: 4px solid #E74C3C !important;
    border-radius: 0 8px 8px 0 !important;
    color: #1a1a1a !important;
}

/* ── Expanders ── */
.streamlit-expanderHeader {
    font-weight: 700 !important;
    font-size: 14px !important;
    background: #ffffff !important;
    color: #1a1a1a !important;
    border-radius: 10px !important;
    border: 2px solid #e0ddd6 !important;
    padding: 14px 18px !important;
}
.streamlit-expanderHeader:hover { border-color: #1a1a1a !important; }
.streamlit-expanderContent {
    border: 2px solid #e0ddd6 !important;
    border-top: none !important;
    border-radius: 0 0 10px 10px !important;
    background: #ffffff !important;
    color: #1a1a1a !important;
    padding: 20px !important;
}

/* ── Expanders (current Streamlit uses details/summary, not the old
   .streamlit-expanderHeader class). Without these, browser dark mode
   renders the header dark with dark/invisible text. ── */
[data-testid="stExpander"] {
    background: #ffffff !important;
    border-radius: 10px !important;
}
[data-testid="stExpander"] summary,
[data-testid="stExpander"] details > summary,
[data-testid="stExpanderDetails"] {
    background: #ffffff !important;
    color: #111827 !important;
}
[data-testid="stExpander"] summary p,
[data-testid="stExpander"] summary span,
[data-testid="stExpander"] summary div,
[data-testid="stExpander"] summary * {
    color: #111827 !important;
}
[data-testid="stExpander"] summary svg {
    color: #111827 !important;
    fill: #111827 !important;
}

/* ── Status widget (st.status / st.spinner) — force light in dark mode ── */
[data-testid="stStatusWidget"],
[data-testid="stStatus"],
div[data-testid="stExpander"] [data-testid="stStatusWidget"],
[data-testid="stStatus"] > div,
[data-testid="stStatus"] details,
[data-testid="stStatus"] summary {
    background: #ffffff !important;
    color: #111827 !important;
}
/* Every child element inside status */
[data-testid="stStatusWidget"] *,
[data-testid="stStatus"] *,
[data-testid="stStatus"] p,
[data-testid="stStatus"] span,
[data-testid="stStatus"] div,
[data-testid="stStatus"] li {
    color: #111827 !important;
    -webkit-text-fill-color: #111827 !important;
}
/* Explicitly re-set the status container background (Streamlit sometimes nests it) */
[data-testid="stStatus"] {
    background-color: #ffffff !important;
    border: 2px solid #E5E7EB !important;
    border-radius: 10px !important;
}
[data-testid="stStatusWidget"] svg,
[data-testid="stStatus"] svg {
    color: #111827 !important;
    fill: #111827 !important;
}
/* Spinner animation dot — keep brand red */
[data-testid="stStatus"] [data-testid="stSpinner"] svg,
[data-testid="stStatus"] .stSpinner svg {
    fill: #E74C3C !important;
    color: #E74C3C !important;
}

/* ── Data editor ── */
.stDataFrame {
    border-radius: 10px !important;
    overflow: hidden !important;
    border: 2px solid #e0ddd6 !important;
    color: #1a1a1a !important;
}

/* ── data_editor — hide column menu button and row action dots ───── */
/* Hide the ≡ column header action button on hover */
[data-testid="stDataFrameResizable"] [role="columnheader"] button,
[data-testid="stDataFrame"] [role="columnheader"] button {
    display: none !important;
}
/* Hide row action / reorder handle column */
[data-testid="stDataFrameResizable"] [data-testid="glideDataGridCellContainer"]
    [class*="rowAction"],
.dvn-scroller [class*="action-cell"] {
    display: none !important;
}
/* Highlight the Select/Deselect toggle row — light blue tint */
[data-testid="stDataFrameResizable"] [role="row"]:first-of-type [role="gridcell"],
[data-testid="stDataFrame"] [role="row"]:nth-child(2) [role="gridcell"] {
    background-color: #EFF6FF !important;
    font-weight: 700 !important;
}
[data-testid="stDataFrameResizable"] [role="row"]:first-of-type [role="rowheader"],
[data-testid="stDataFrame"] [role="row"]:nth-child(2) [role="rowheader"] {
    background-color: #EFF6FF !important;
    font-weight: 700 !important;
    color: #1D4ED8 !important;
    font-style: italic !important;
}
/* ── Checkbox — version-agnostic targeting ──
   Uses role="checkbox" (stable ARIA) + data-testid fallback.
   Avoids old stCheckboxValue selector that broke in newer Streamlit. */

/* Unchecked square */
div[data-testid="stCheckbox"] [role="checkbox"],
div[data-testid="stCheckbox"] [data-testid="stCheckboxValue"] {
    border: 2px solid #9CA3AF !important;
    border-radius: 4px !important;
    background-color: #ffffff !important;
    box-shadow: none !important;
}
/* Checked square — fill with dark slate */
div[data-testid="stCheckbox"] [role="checkbox"][aria-checked="true"],
div[data-testid="stCheckbox"] [role="checkbox"][aria-checked="true"] *,
div[data-testid="stCheckbox"] [data-testid="stCheckboxValue"][aria-checked="true"],
div[data-testid="stCheckbox"] [data-testid="stCheckboxValue"][aria-checked="true"] * {
    background-color: #374151 !important;
    border-color: #374151 !important;
    fill: #ffffff !important;
    stroke: #ffffff !important;
    color: #ffffff !important;
}
/* Label text — transparent bg, readable color; must NOT cascade to checkbox square */
div[data-testid="stCheckbox"] > label {
    background-color: transparent !important;
    color: #1a1a1a !important;
}
div[data-testid="stCheckbox"] label > span,
div[data-testid="stCheckbox"] label > p,
div[data-testid="stCheckbox"] label > div:last-child {
    background-color: transparent !important;
    color: #1a1a1a !important;
}
/* Native input accent colour as additional fallback */
div[data-testid="stCheckbox"] input[type="checkbox"] {
    accent-color: #374151 !important;
}
/* Hide the empty label box that Streamlit renders for label="" radios */
div[data-testid="stRadio"] [data-testid="stWidgetLabel"],
div[data-testid="stRadio"] > label,
div[data-testid="stRadio"] > div > p:empty {
    display: none !important;
    height: 0 !important;
    margin: 0 !important;
    padding: 0 !important;
}
div[data-testid="stRadio"] > div {
    display: flex !important;
    gap: 8px !important;
    margin-top: 8px !important;
}
div[data-testid="stRadio"] label {
    background: #ffffff !important;
    color: #1a1a1a !important;
    border: 2px solid #E5E7EB !important;
    border-radius: 12px !important;
    padding: 0 18px !important;
    font-size: 14px !important;
    font-weight: 500 !important;
    cursor: pointer !important;
    min-height: 58px !important;
    height: 58px !important;
    display: flex !important;
    align-items: center !important;
    box-sizing: border-box !important;
    width: 100% !important;
    transition: border-color 0.15s, background 0.15s !important;
}
div[data-testid="stRadio"] label:hover {
    border-color: #1D4ED8 !important;
    background: #F8FAFF !important;
}
div[data-testid="stRadio"] label:has(input:checked) {
    border-color: #1D4ED8 !important;
    background: #EFF6FF !important;
    font-weight: 700 !important;
    color: #1D4ED8 !important;
}
div[data-testid="stRadio"] label > div {
    display: flex !important;
    align-items: center !important;
    gap: 10px !important;
    line-height: 1 !important;
}

/* ── Checkbox ── */
.stCheckbox label {
    font-weight: 500 !important;
    font-size: 14px !important;
    color: #1a1a1a !important;
}

/* ── General text ───────────────────────────────────────────────────
   color-scheme: light (set on :root above) forces the browser to use
   dark text defaults. We only need !important on the outermost
   containers — NOT on child elements, so inline color:#ffffff on
   custom HTML badges/cards is never overridden.                     */
body {
    color: #1a1a1a !important;
}

/* Streamlit text containers — no !important on children so inline
   styles on custom HTML elements (badges, cards) still win          */
.stMarkdown { color: #1a1a1a; }
.stMarkdown p, .stMarkdown li, .stMarkdown span, .stMarkdown h1,
.stMarkdown h2, .stMarkdown h3 { color: #1a1a1a; }

[data-testid="stMarkdownContainer"] { color: #1a1a1a; }
[data-testid="stMarkdownContainer"] > p,
[data-testid="stMarkdownContainer"] > div > p {
    color: #1a1a1a;
}

/* Status widget */
[data-testid="stStatusWidget"] { color: #1a1a1a; }

/* Form labels */
div[data-testid="stSelectbox"] label,
div[data-testid="stCheckbox"] label,
div[data-testid="stRadio"] label { color: #1a1a1a; }

/* Headings */
h1, h2, h3, h4 { color: #1a1a1a !important; font-weight: 800 !important; }

/* ── BUTTONS — always white text (descendant combinator so tooltip-
   wrapped buttons are covered too) ─────────────────────────────── */
.stButton button,
.stButton button p,
.stButton button span,
.stButton button div,
.stButton button * {
    color: #ffffff !important;
    -webkit-text-fill-color: #ffffff !important;
}
.stDownloadButton button,
.stDownloadButton button p,
.stDownloadButton button span,
.stDownloadButton button * {
    color: #16A34A !important;
    -webkit-text-fill-color: #16A34A !important;
}

/* ── Headings ── */
h1, h2, h3, h4 { color: #1a1a1a !important; font-weight: 800 !important; }

/* ── Divider ── */
hr { border: none !important; border-top: 1.5px solid #e0ddd6 !important; margin: 1.5rem 0 !important; }

/* ── Caption ── */
.stCaption, small {
    font-family: 'Courier New', Courier, monospace !important;
    font-size: 11px !important;
    color: #999 !important;
}

/* ── Spinner (st.spinner / @st.cache_data show_spinner) ── */
.stSpinner > div { border-top-color: #E74C3C !important; }
/* Container and text — browser dark mode makes these black-on-black */
[data-testid="stSpinner"],
div[data-testid="stSpinner"],
.stSpinner {
    background: #ffffff !important;
    border-radius: 10px !important;
    padding: 12px 16px !important;
}
[data-testid="stSpinner"] *,
.stSpinner p,
.stSpinner span,
.stSpinner div,
.stSpinner label {
    color: #111827 !important;
    -webkit-text-fill-color: #111827 !important;
    background-color: transparent !important;
}

/* ── Metric utility buttons (Select All / ✕ Clear All) ────────────
   Small, light pill-style. With color-scheme: light only on :root
   these will always render as light grey regardless of OS theme.    */
div[data-testid="stHorizontalBlock"] .stButton > button {
    min-height: 34px !important;
    height: 34px !important;
    background: #F9FAFB !important;
    color: #374151 !important;
    -webkit-text-fill-color: #374151 !important;
    border: 1.5px solid #D1D5DB !important;
    box-shadow: none !important;
    font-size: 13px !important;
    padding: 0 16px !important;
    font-weight: 600 !important;
    letter-spacing: 0 !important;
    white-space: nowrap !important;
    font-family: Arial, sans-serif !important;
}
div[data-testid="stHorizontalBlock"] .stButton > button:hover {
    background: #F3F4F6 !important;
    border-color: #9CA3AF !important;
    color: #1a1a1a !important;
    -webkit-text-fill-color: #1a1a1a !important;
    box-shadow: none !important;
}
div[data-testid="stHorizontalBlock"] .stButton > button p,
div[data-testid="stHorizontalBlock"] .stButton > button span,
div[data-testid="stHorizontalBlock"] .stButton > button * {
    color: #374151 !important;
    -webkit-text-fill-color: #374151 !important;
    white-space: nowrap !important;
    font-family: Arial, sans-serif !important;
}

/* ── "What to do next" CTA action buttons — scoped via wrapper class ──
   These sit inside a div.cta-action-row injected at render time.
   This avoids colliding with the utility-button style above.        */
.cta-action-row + div div[data-testid="stHorizontalBlock"] .stButton button,
div.cta-action-row ~ div div[data-testid="stHorizontalBlock"] .stButton button {
    background: #1a1a1a !important;
    color: #ffffff !important;
    border: 2px solid #1a1a1a !important;
    box-shadow: 3px 3px 0px #E74C3C !important;
    height: auto !important;
    min-height: 42px !important;
    font-size: 13px !important;
    font-weight: 700 !important;
    padding: 9px 16px !important;
    letter-spacing: 0.4px !important;
    white-space: normal !important;
}
.cta-action-row + div div[data-testid="stHorizontalBlock"] .stButton button *,
div.cta-action-row ~ div div[data-testid="stHorizontalBlock"] .stButton button * {
    color: #ffffff !important;
    -webkit-text-fill-color: #ffffff !important;
}

/* ── Sortable pills ─────────────────────────────────────────────── */
.sortable-item {
    background: #1F2937 !important;
    color: #ffffff !important;
    border-radius: 8px !important;
    padding: 8px 14px !important;
    font-size: 12px !important;
    font-weight: 600 !important;
    cursor: grab !important;
    border: 2px solid #374151 !important;
    white-space: nowrap !important;
    text-align: center !important;
    min-width: 90px !important;
    transition: background 0.15s ease, transform 0.1s ease !important;
}
.sortable-chosen {
    background: #1D4ED8 !important;
    border-color: #1D4ED8 !important;
    transform: scale(1.06) rotate(1deg) !important;
    z-index: 9999 !important;
    box-shadow: 0 4px 14px rgba(29,78,216,0.35) !important;
    color: #ffffff !important;
}
.sortable-ghost {
    background: #E5E7EB !important;
    border-color: #D1D5DB !important;
    color: #9CA3AF !important;
    opacity: 0.6 !important;
}

/* ── Sortable chips ── */

/* FIX: When dragging a pill it disappears behind adjacent pills.
   The dragged element needs a high z-index so it always floats
   on top of every other pill during the drag gesture.
   SortableJS (used by streamlit-sortables) adds these classes
   to the actively dragged element and its ghost placeholder. */
.sortable-chosen,
.sortable-drag,
.sortable-ghost {
    z-index: 9999 !important;
    position: relative !important;
}
.sortable-chosen {
    box-shadow: 0 8px 28px rgba(0,0,0,0.22) !important;
    opacity: 1 !important;
    transform: scale(1.04) !important;
}
.sortable-ghost {
    opacity: 0.35 !important;
}

.sortable-item {
    border-radius: 8px !important;
    font-size: 12px !important;
    font-weight: 700 !important;
    letter-spacing: 0.3px !important;
    padding: 7px 14px !important;
    cursor: grab !important;
    text-transform: uppercase !important;
    white-space: nowrap !important;
    position: relative !important;   /* needed so z-index works on siblings */
    z-index: 1 !important;
}
.sortable-item:hover {
    box-shadow: 0 4px 12px rgba(0,0,0,0.15) !important;
    z-index: 2 !important;
}
.sortable-item:active { cursor: grabbing !important; }

/* FIX: Force uniform font size on all child elements inside sortable pills.
   Without this, some pills render bold/oversized text depending on content length. */
.sortable-item * {
    font-size: 12px !important;
    font-weight: 700 !important;
    line-height: 1.4 !important;
}

/* ── Status boxes ── */
div[data-testid="stStatus"] {
    border-radius: 10px !important;
    border: 2px solid #e0ddd6 !important;
}

/* ── Native running indicator ── */
div[data-testid="stStatusWidget"] {
    visibility: visible !important;
    opacity: 1 !important;
}
div[data-testid="stStatusWidget"] button {
    background: #1a1a1a !important;
    border-radius: 8px !important;
    padding: 6px 14px !important;
    border: none !important;
    color: #ffffff !important;
    -webkit-text-fill-color: #ffffff !important;
    font-size: 12px !important;
    font-weight: 600 !important;
    box-shadow: 0 4px 16px rgba(0,0,0,0.2) !important;
}
/* Label text inside the stop button — must beat the generic
   [stStatusWidget] * dark-text rule above, hence the button scope. */
div[data-testid="stStatusWidget"] button p,
div[data-testid="stStatusWidget"] button span,
div[data-testid="stStatusWidget"] button div,
div[data-testid="stStatusWidget"] button * {
    color: #ffffff !important;
    -webkit-text-fill-color: #ffffff !important;
}
div[data-testid="stStatusWidget"] button svg {
    fill: #E74C3C !important;
}

/* ── Help tooltips (the box shown on button/label hover) ──
   Browser dark mode inverts the default tooltip text to invisible.
   Force a dark box with white text in both themes via text-fill. */
[data-testid="stTooltipContent"],
[data-baseweb="tooltip"],
[role="tooltip"] {
    background: #1f2937 !important;
    color: #ffffff !important;
    border-radius: 8px !important;
    border: none !important;
}
[data-testid="stTooltipContent"] *,
[data-baseweb="tooltip"] *,
[role="tooltip"] * {
    color: #ffffff !important;
    -webkit-text-fill-color: #ffffff !important;
    background: transparent !important;
}
</style>
""", unsafe_allow_html=True)

# ── Header ─────────────────────────────────────────────────────────────
st.markdown("""
    <div style="display:flex;align-items:center;gap:20px;
        padding:24px 0 20px 0;border-bottom:2.5px solid #1a1a1a;margin-bottom:28px;">
        <div style="display:flex;flex-direction:column;line-height:1.0;">
            <span style="font-size:10px;font-weight:700;color:#aaa;
                letter-spacing:4px;text-transform:uppercase;">ACME</span>
            <span style="font-size:36px;font-weight:900;color:#1a1a1a;
                letter-spacing:-2.5px;line-height:1;">
                acme<span style="color:#E74C3C;">.</span></span>
            <span style="font-size:8px;font-weight:600;color:#aaa;
                letter-spacing:5px;text-transform:uppercase;">PAINTS</span>
        </div>
        <div style="width:2px;height:60px;
            background:linear-gradient(to bottom,transparent,#1a1a1a,transparent);
            margin:0 8px;"></div>
        <div style="flex:1;">
            <div style="font-size:10px;font-weight:700;color:#aaa;
                letter-spacing:2.5px;text-transform:uppercase;margin-bottom:5px;">
                INTERNAL TOOL · REBATE PROCESSING</div>
            <div style="font-size:22px;font-weight:800;color:#1a1a1a;
                letter-spacing:-0.8px;line-height:1.2;">
                Dual Source Agreement<br>Transposition Engine</div>
        </div>
        <div style="display:flex;gap:10px;align-items:center;">
            <div style="width:13px;height:13px;border-radius:50%;background:#2ECC71;
                box-shadow:0 0 0 4px rgba(46,204,113,0.15);"></div>
            <div style="width:13px;height:13px;border-radius:50%;background:#F39C12;
                box-shadow:0 0 0 4px rgba(243,156,18,0.15);"></div>
            <div style="width:13px;height:13px;border-radius:50%;background:#8E44AD;
                box-shadow:0 0 0 4px rgba(142,68,173,0.15);"></div>
            <div style="width:13px;height:13px;border-radius:50%;background:#E74C3C;
                box-shadow:0 0 0 4px rgba(231,76,60,0.15);"></div>
        </div>
    </div>
""", unsafe_allow_html=True)

# =====================================================
# CONFIG
# =====================================================
BASE_COLUMNS        = ["Customer"]
OUTPUT_BASE_COLUMNS = ["Customer"]
REQUIRED_MAIN_COLUMNS = ["Customer", "Region", "Depot Code", "Component description"]
REQUIRED_EB_COLUMNS   = ["Customer", "Region", "Depot Code", "Deal Suffix"]

FINAL_METRIC_ORDER = [
    "GSR (Q)", "Invoiced Quantity(Q)", "Achievement % (Q)",
    "GSR (B)", "Rebate Rate", "Clear Cut CN", "Next Slab",
    "Short Fall", "Short Fall %", "Condonation Amount", "Total Rebate"
]
METRICS_FOR_SECOND = [
    "GSR (Q)", "Invoiced Quantity(Q)", "Achievement % (Q)",
    "GSR (B)", "Rebate Rate", "Clear Cut CN"
]
VALUE_DEFAULT = [
    "GSR (Q)", "Achievement % (Q)", "GSR (B)", "Rebate Rate",
    "Clear Cut CN", "Short Fall", "Short Fall %", "Condonation Amount", "Total Rebate"
]
NON_VALUE_DEFAULT = [
    "Invoiced Quantity(Q)", "Achievement % (Q)", "GSR (B)", "Rebate Rate",
    "Clear Cut CN", "Short Fall", "Short Fall %", "Condonation Amount", "Total Rebate"
]
EB_DEFAULT = VALUE_DEFAULT

# =====================================================
# HELPERS
# =====================================================
def clean_numeric_columns(df):
    for col in FINAL_METRIC_ORDER:
        if col in df.columns:
            cleaned   = df[col].astype(str).str.replace(",", "", regex=False).str.strip()
            converted = pd.to_numeric(cleaned, errors="coerce")
            if converted.notna().any():
                # float32 uses half the memory of float64; 7 significant
                # digits is more than enough for rebate/GSR amounts.
                df[col] = converted.astype("float32")
    return df


def _optimise_dtypes(df: pd.DataFrame) -> pd.DataFrame:
    """Apply memory-efficient dtypes after all string/numeric cleaning.

    Component description, Deal Suffix, Region, Depot Code are all
    low-cardinality (tens to hundreds of unique values across millions of
    rows). Storing them as pandas Categorical uses a compact integer array
    plus a lookup table instead of a full string per row — typically
    80-95 % reduction for those columns.
    """
    _cat_cols = ["Component description", "Deal Suffix", "Region", "Depot Code"]
    for _col in _cat_cols:
        if _col in df.columns:
            try:
                df[_col] = df[_col].astype("category")
            except Exception:
                pass          # leave as-is if conversion fails
    return df


@st.cache_data(ttl=3600, show_spinner="⏳ Loading files…")
def load_data_from_blob(main_blob_path: str, eb_blob_path: str):
    """Load and parse manual-upload CSVs from blob storage.

    Keyed on the blob path strings (not raw bytes) so the cache entry is
    small and stable across reruns. The DataFrames live in st.cache_data
    (server-side, not deepcopied per rerun) rather than session_state,
    which eliminates the MemoryError caused by Streamlit deepcopying large
    file-uploader widget values on every rerun.
    """
    try:
        _main_bytes = download_blob_to_bytes(main_blob_path, RAW_CONTAINER)
    except Exception as e:
        raise RuntimeError(
            f"Could not download main file from storage — "
            f"blob: {main_blob_path} | error: {e}"
        ) from e
    try:
        _eb_bytes = download_blob_to_bytes(eb_blob_path, RAW_CONTAINER)
    except Exception as e:
        raise RuntimeError(
            f"Could not download EB file from storage — "
            f"blob: {eb_blob_path} | error: {e}"
        ) from e

    main = pd.read_csv(io.BytesIO(_main_bytes), low_memory=False, on_bad_lines="skip")
    eb   = pd.read_csv(io.BytesIO(_eb_bytes),   low_memory=False, on_bad_lines="skip")
    main.columns = main.columns.str.strip()
    eb.columns   = eb.columns.str.strip()
    if "Deal Suffix" in eb.columns:
        eb["Deal Suffix"] = (
            eb["Deal Suffix"].astype(str).str.strip()
                             .str.replace(r"\.0+$", "", regex=True)
        )
    main = clean_numeric_columns(main)
    eb   = clean_numeric_columns(eb)
    main = _optimise_dtypes(main)
    eb   = _optimise_dtypes(eb)
    gc.collect()
    return main, eb


@st.cache_data(show_spinner=False)
def fast_group_pivot(df, block_col, metric_map_json, prefix=None):
    if isinstance(metric_map_json, str):
        metric_map = json.loads(metric_map_json)
    else:
        metric_map = metric_map_json
    df = df.copy()
    df.columns = df.columns.str.strip()
    available_metrics = [m for m in FINAL_METRIC_ORDER if m in df.columns]
    if not available_metrics:
        return pd.DataFrame()
    agg_dict = {
        col: "sum" if pd.api.types.is_numeric_dtype(df[col]) else "first"
        for col in available_metrics
    }
    existing_base = [c for c in BASE_COLUMNS if c in df.columns]
    grouped = df.groupby(existing_base + [block_col], observed=True).agg(agg_dict)
    if grouped.empty:
        return pd.DataFrame()
    pivot = grouped.unstack(block_col)
    pivot.columns = pivot.columns.swaplevel(0, 1)
    selected_cols = [
        (block, metric)
        for block in metric_map
        if block in pivot.columns.levels[0]
        for metric in FINAL_METRIC_ORDER
        if metric in metric_map[block] and (block, metric) in pivot.columns
    ]
    if not selected_cols:
        return pd.DataFrame()
    pivot = pivot[selected_cols]
    pivot.columns = pd.MultiIndex.from_tuples([
        (f"EB{b}" if prefix else str(b), m) for b, m in pivot.columns
    ])
    pivot = pivot.reset_index()
    pivot.columns = pd.MultiIndex.from_tuples([
        (c, "") if c in BASE_COLUMNS else (c, m)
        for c, m in zip(
            pivot.columns.get_level_values(0),
            pivot.columns.get_level_values(1)
        )
    ])
    pivot = pivot.sort_index(axis=1)
    pivot.columns = [c[0] if c[1] == "" else c for c in pivot.columns]
    return pivot


def _build_excel_bytes(df: pd.DataFrame) -> bytes:
    """
    Writes a MultiIndex-column DataFrame to Excel bytes.

    Header structure (matching the expected format):
      Row 0 — block names, MERGED across all metric columns of that block
              e.g. "VALUE SCH FIXED AMT" spans columns B-F as one merged cell
      Row 1 — individual metric names (GSR (Q), Achievement % (Q), …)
      Row 2+ — data

    pandas df.to_excel() raises NotImplementedError with index=False +
    MultiIndex columns, and writes block names unmerged (repeated per
    column) even with index=True. This function avoids both issues by
    writing headers directly via the xlsxwriter worksheet API.
    """
    import xlsxwriter
    import numpy as np

    # ── Restore Excel-native dtypes ───────────────────────────────────
    # float32 and categorical are memory-efficient in-session but
    # xlsxwriter checks isinstance(val, float) — numpy.float32 fails
    # that test and gets written as text, which (a) makes generation
    # ~10× slower and (b) produces text-not-number cells in the output.
    # Convert back to float64/object before writing. This is a vectorised
    # numpy cast (one pass per column) so it takes milliseconds.
    df = df.copy()
    for _col in df.columns:
        _s = df[_col]
        if hasattr(_s, "cat"):                      # categorical → object
            df[_col] = _s.astype(object)
        elif _s.dtype == "float32":                 # float32 → float64
            df[_col] = _s.astype("float64")

    buffer = io.BytesIO()
    wb     = xlsxwriter.Workbook(buffer, {'in_memory': True})
    ws     = wb.add_worksheet("Output")

    # ── Formats ───────────────────────────────────────────────────────
    fmt_block = wb.add_format({
        "bold":       True,
        "align":      "center",
        "valign":     "vcenter",
        "bg_color":   "#1F2937",
        "font_color": "#FFFFFF",
        "border":     1,
        "font_size":  10,
    })
    fmt_metric = wb.add_format({
        "bold":       True,
        "align":      "center",
        "valign":     "vcenter",
        "bg_color":   "#374151",
        "font_color": "#FFFFFF",
        "border":     1,
        "font_size":  9,
        "text_wrap":  True,
    })
    fmt_base = wb.add_format({
        "bold":       True,
        "align":      "center",
        "valign":     "vcenter",
        "bg_color":   "#F9FAFB",
        "border":     1,
        "font_size":  10,
    })

    cols = list(df.columns)

    # ── Group consecutive columns by block name ────────────────────────
    # Build: [(block_name, start_col_idx, end_col_idx), ...]
    # This tells us which columns to merge for each block header.
    groups = []
    i = 0
    while i < len(cols):
        col      = cols[i]
        blk      = col[0] if isinstance(col, tuple) else str(col)
        j        = i + 1
        while j < len(cols):
            nxt_blk = cols[j][0] if isinstance(cols[j], tuple) else str(cols[j])
            if nxt_blk != blk:
                break
            j += 1
        groups.append((blk, i, j - 1))
        i = j

    # ── Row 0 — block names (merged across their metric columns) ───────
    for blk_name, c_start, c_end in groups:
        is_base = (
            not isinstance(cols[c_start], tuple)
            or cols[c_start][1] == ""
        )
        fmt = fmt_base if is_base else fmt_block
        if c_start == c_end:
            ws.write(0, c_start, blk_name, fmt)
        else:
            ws.merge_range(0, c_start, 0, c_end, blk_name, fmt)

    # ── Row 1 — metric names ───────────────────────────────────────────
    for ci, col in enumerate(cols):
        metric = ""
        if isinstance(col, tuple) and col[1]:
            metric = str(col[1])
        ws.write(1, ci, metric, fmt_metric)

    # ── Row heights and frozen panes ───────────────────────────────────
    ws.set_row(0, 22)   # block name row
    ws.set_row(1, 30)   # metric name row (allows text wrap for long names)
    ws.freeze_panes(2, 1)  # freeze header rows + Customer column

    # ── Column widths ──────────────────────────────────────────────────
    ws.set_column(0, 0, 18)               # Customer column wider
    ws.set_column(1, len(cols) - 1, 14)   # metric columns

    # ── Data rows via numpy (fastest path) ────────────────────────────
    arr = df.to_numpy()
    for ri, row in enumerate(arr, start=2):
        cleaned = []
        for v in row:
            if v is None or (isinstance(v, float) and np.isnan(v)):
                cleaned.append(None)
            elif isinstance(v, (np.integer,)):
                cleaned.append(int(v))
            elif isinstance(v, (np.floating,)):
                cleaned.append(float(v))
            else:
                cleaned.append(v)
        ws.write_row(ri, 0, cleaned)

    wb.close()
    buffer.seek(0)
    return buffer.getvalue()


def export_excel_fast(df) -> bytes:
    return _build_excel_bytes(df)


def export_excel_without_condonation(df) -> bytes:
    df_filtered = df[[
        c for c in df.columns
        if not isinstance(c, tuple) or
        c[0] in BASE_COLUMNS or
        c[1] in METRICS_FOR_SECOND or
        c[1] == ""
    ]]
    return _build_excel_bytes(df_filtered)


def step_badge(n, label, active=False, done=False):
    if done:
        bg, border, tick = "#16A34A", "#16A34A", " ✓"
    elif active:
        bg, border, tick = "#1a1a1a", "#1a1a1a", ""
    else:
        bg, border, tick = "#e0ddd6", "#e0ddd6", ""
    text_color = "#ffffff" if (active or done) else "#888"
    st.markdown(
        f"""<div style="display:inline-flex;align-items:center;gap:8px;
            padding:7px 16px;border-radius:8px;border:2px solid {border};
            background:{bg};color:{text_color};font-size:12px;font-weight:700;
            margin-bottom:12px;letter-spacing:0.3px;">
            STEP {n} — {label.upper()}{tick}</div>""",
        unsafe_allow_html=True
    )


def render_stepper(current_step: int):
    steps = [("1","Rename Blocks"),("2","Select Metrics"),("3","Order Columns"),("4","Generate")]
    # table-layout:fixed + explicit percentage widths ensure all connectors are equal
    # 4 steps × 14% = 56%;  3 connectors × 14.67% ≈ 44%  (sum = 100%)
    S_W, C_W = "14%", "14%"  # step width, connector width
    cells = ""
    for i, (num, label) in enumerate(steps, 1):
        if   i < current_step:  c_bg,c_col,l_col,l_w,c_txt,line = "#16A34A","#fff","#16A34A","700","✓","#16A34A"
        elif i == current_step: c_bg,c_col,l_col,l_w,c_txt,line = "#1D4ED8","#fff","#111827","800",num,"#E5E7EB"
        else:                   c_bg,c_col,l_col,l_w,c_txt,line = "#F3F4F6","#9CA3AF","#9CA3AF","500",num,"#E5E7EB"
        shadow = "box-shadow:0 0 0 4px rgba(29,78,216,0.15);" if i == current_step else ""
        cells += (
            f'<td style="width:{S_W};text-align:center;vertical-align:top;padding:0 4px;">'
            f'<div style="width:38px;height:38px;border-radius:50%;background:{c_bg};'
            f'display:inline-flex;align-items:center;justify-content:center;'
            f'font-size:15px;font-weight:800;color:{c_col};{shadow}">{c_txt}</div>'
            f'<div style="font-size:10px;font-weight:{l_w};color:{l_col};'
            f'text-transform:uppercase;letter-spacing:0.5px;margin-top:6px;'
            f'white-space:nowrap;">{label}</div></td>'
        )
        if i < len(steps):
            cells += (
                f'<td style="width:{C_W};vertical-align:middle;padding-bottom:24px;'
                f'padding-left:2px;padding-right:2px;">'
                f'<div style="height:3px;background:{line};border-radius:2px;'
                f'width:100%;"></div></td>'
            )
    st.markdown(
        '<div style="background:#ffffff;border:1px solid #E5E7EB;border-radius:14px;'
        'padding:18px 24px;margin-bottom:20px;margin-top:8px;'
        'box-shadow:0 1px 4px rgba(0,0,0,0.06);">'
        '<table style="width:100%;border-collapse:collapse;table-layout:fixed;">'
        f'<tr>{cells}</tr></table></div>',
        unsafe_allow_html=True
    )


def _default_block_order(disp_blocks: list) -> list:
    """
    Sorts block display names into the standard Acme Paints column order:

      1. VALUE / VAL schemes     (contain 'value' or 'val')
      2. EB blocks               (display name starts with 'EB')
      3. LUXURY schemes          (contain 'luxury')
      4. PREMIUM schemes         (contain 'premium')
      5. Everything else         (VOL/COMP etc., sorted by numeric suffix)

    Within each group, blocks are sorted by their trailing number so that
    VOL 1 < VOL 2 < VOL 3 and COMP 1 < COMP 2 etc.

    Applied when:
      - User reaches Step 3 for the first time (no saved config).
      - Rename map changes (block display names change) and no saved
        ordering exists for the new set of names.
    The user can then drag-reorder freely on top of this default.
    """
    import re

    def _key(name: str):
        low  = name.lower()
        nums = re.findall(r'\d+', name)
        num  = int(nums[-1]) if nums else 0

        if "value" in low or low.startswith("val"):
            return (0, num, name)
        if low.startswith("eb"):
            return (1, num, name)
        if "luxury" in low:
            return (2, num, name)
        if "premium" in low:
            return (3, num, name)
        return (4, num, name)

    return sorted(disp_blocks, key=_key)


def reorder_metrics_within_blocks(df):
    cols      = list(df.columns)
    base_cols = [
        c for c in cols
        if c in BASE_COLUMNS or (isinstance(c, tuple) and c[0] in BASE_COLUMNS)
    ]
    blocks = list(dict.fromkeys(
        c[0] for c in cols
        if c not in BASE_COLUMNS and
        (not isinstance(c, tuple) or c[0] not in BASE_COLUMNS)
    ))
    reordered = base_cols[:]
    for block in blocks:
        for metric in FINAL_METRIC_ORDER:
            if (block, metric) in cols:
                reordered.append((block, metric))
    return df[[c for c in reordered if c in cols]]


# =====================================================
# STEP 0 — DATE SELECTION
# =====================================================
st.markdown("""
    <div style="font-size:11px;font-weight:700;color:#aaa;
        letter-spacing:2.5px;text-transform:uppercase;margin-bottom:6px;">STEP 0</div>
    <div style="font-size:20px;font-weight:800;color:#1a1a1a;
        letter-spacing:-0.5px;margin-bottom:16px;">Select Report Period</div>
""", unsafe_allow_html=True)

col_month, col_year = st.columns([2, 1])
_now           = datetime.now()
_current_month = _now.month
_current_year  = _now.year
MONTHS = list(calendar.month_name)[1:]
YEARS  = list(range(2022, _current_year + 1))

_saved_year = st.session_state.get("_last_selected_year", _current_year)
try:
    _year_default_index = YEARS.index(int(_saved_year))
except ValueError:
    _year_default_index = YEARS.index(_current_year)

with col_year:
    selected_year = st.selectbox("Select Year", options=YEARS,
                                  index=_year_default_index, key="selected_year")

selected_year    = int(selected_year)
available_months = MONTHS[:_current_month] if selected_year == _current_year else MONTHS

_saved_month      = st.session_state.get("_last_selected_month")
_saved_month_year = st.session_state.get("_last_selected_year")
if _saved_month and int(_saved_month_year or 0) == selected_year and _saved_month in available_months:
    _month_default_index = available_months.index(_saved_month)
else:
    _month_default_index = len(available_months) - 1

with col_month:
    selected_month = st.selectbox("Select Month", options=available_months,
                                   index=_month_default_index, key="selected_month")

st.session_state["_last_selected_month"] = selected_month
st.session_state["_last_selected_year"]  = selected_year
selected_month_num = MONTHS.index(selected_month) + 1

st.markdown(
    f'<p style="font-size:13px;color:#6B7280;margin:4px 0 16px 0;">'
    f'Working on: <strong style="color:#111827;">'
    f'{selected_month} {selected_year}</strong></p>',
    unsafe_allow_html=True
)

st.markdown("---")

if "period_confirmed" not in st.session_state:
    st.session_state.period_confirmed = False

if not st.session_state.period_confirmed:
    if st.button("Confirm Period ->", key="confirm_period"):
        st.session_state.period_confirmed   = True
        st.session_state.report_month      = selected_month_num
        st.session_state.report_year       = int(selected_year)
        st.session_state.report_month_name = selected_month
        st.rerun()
    st.warning("Warning: Please confirm the report period before proceeding.")
    st.stop()
else:
    st.markdown(f"""
        <div style="background:#F0FDF4;border:2px solid #16A34A;border-radius:10px;
            padding:14px 20px;margin-bottom:8px;">
            <div style="display:flex;align-items:center;gap:12px;">
                <div style="width:10px;height:10px;border-radius:50%;background:#16A34A;
                    box-shadow:0 0 0 3px rgba(22,163,74,0.2);"></div>
                <div>
                    <div style="font-size:10px;color:#16A34A;letter-spacing:1.5px;
                        font-weight:600;margin-bottom:2px;">PERIOD CONFIRMED</div>
                    <div style="font-size:16px;font-weight:800;color:#1a1a1a;">
                        {st.session_state.report_month_name} {st.session_state.report_year}</div>
                </div>
            </div>
        </div>
    """, unsafe_allow_html=True)
    if st.button(" Change Period", key="change_period"):
        _pm = st.session_state.get("report_month_name")
        _py = st.session_state.get("report_year")
        for k in list(st.session_state.keys()):
            del st.session_state[k]
        if _pm: st.session_state["_last_selected_month"] = _pm
        if _py: st.session_state["_last_selected_year"]  = int(_py)
        st.rerun()

st.markdown("---")

month      = st.session_state.report_month
year       = st.session_state.report_year
month_name = st.session_state.report_month_name

# ── Post-download completion screen ───────────────────────────────────────
# Once the user downloads a generated file the entire workflow (steps,
# config, data source) is replaced by a clean versions panel. The user
# only needs to re-upload or pick a new period to do more work.
if st.session_state.get("_download_complete"):

    @st.cache_data(ttl=3600, show_spinner=False)
    def _dl_version_bytes(blob_path: str, container: str) -> bytes:
        return download_blob_to_bytes(blob_path, container)

    st.markdown(
        f'<div style="background:#ffffff;border:2px solid #e0ddd6;'
        f'border-radius:14px;padding:22px 28px;margin-bottom:20px;">'
        f'<div style="font-size:10px;font-weight:700;color:#6B7280;'
        f'letter-spacing:1.5px;text-transform:uppercase;margin-bottom:6px;">'
        f'OUTPUT READY</div>'
        f'<div style="font-size:22px;font-weight:800;color:#111827;">'
        f'{month_name} {year}</div></div>',
        unsafe_allow_html=True
    )

    try:
        _cv = get_output_versions(month, year)
        if _cv:
            st.markdown(
                f'<div style="font-size:11px;font-weight:700;color:#6B7280;'
                f'letter-spacing:1.5px;text-transform:uppercase;'
                f'margin:16px 0 8px 0;">AVAILABLE VERSIONS</div>',
                unsafe_allow_html=True
            )
            for _v in _cv:
                _vdt = _v.get("generated_at")
                _vdt_s = _vdt.strftime("%d %b %Y  ·  %H:%M") if _vdt else ""
                _vc1, _vc2, _vc3 = st.columns([3, 1, 1])
                with _vc1:
                    st.markdown(
                        f'<div style="padding:10px 0;font-size:14px;">'
                        f'<strong>Version {_v.get("version", "?")}</strong>'
                        f'<span style="color:#9CA3AF;font-size:12px;'
                        f'margin-left:10px;">{_vdt_s}</span></div>',
                        unsafe_allow_html=True
                    )
                with _vc2:
                    try:
                        _fb = _dl_version_bytes(_v["blob_path"], OUTPUT_CONTAINER)
                        if _fb:
                            st.download_button(
                                "Full Output",
                                data=_fb,
                                file_name=(f"output_{month_name}_{year}"
                                           f"_v{_v['version']}.xlsx"),
                                mime="application/vnd.openxmlformats-"
                                     "officedocument.spreadsheetml.sheet",
                                key=f"cv_full_{_v['id']}",
                                use_container_width=True
                            )
                    except Exception:
                        pass
                with _vc3:
                    try:
                        _cnp = _v["blob_path"].replace(
                            ".xlsx", "_no_condonation.xlsx")
                        _cnb = _dl_version_bytes(_cnp, OUTPUT_CONTAINER)
                        if _cnb:
                            st.download_button(
                                "CN Output",
                                data=_cnb,
                                file_name=(f"output_{month_name}_{year}"
                                           f"_v{_v['version']}"
                                           f"_no_condonation.xlsx"),
                                mime="application/vnd.openxmlformats-"
                                     "officedocument.spreadsheetml.sheet",
                                key=f"cv_cn_{_v['id']}",
                                use_container_width=True
                            )
                    except Exception:
                        pass
    except Exception:
        st.info("No versions found for this period.")

    st.markdown("---")
    _ca1, _ca2 = st.columns(2)
    with _ca1:
        if st.button(" Re-upload Files",
                     key="cv_reupload",
                     use_container_width=True,
                     help="Upload new files and regenerate for this period"):
            for _k in list(st.session_state.keys()):
                try:
                    del st.session_state[_k]
                except Exception:
                    pass
            st.rerun()
    with _ca2:
        if st.button(" New Period",
                     key="cv_new_period",
                     use_container_width=True,
                     help="Work on a different month / year"):
            _lm = st.session_state.get("report_month_name")
            _ly = st.session_state.get("report_year")
            for _k in list(st.session_state.keys()):
                try:
                    del st.session_state[_k]
                except Exception:
                    pass
            if _lm:
                st.session_state["_last_selected_month"] = _lm
            if _ly:
                st.session_state["_last_selected_year"] = int(_ly)
            st.rerun()

    st.stop()    # nothing below this renders when completion screen is active

# =====================================================
period_already_exists = period_exists(month, year)

if period_already_exists:
    _v_count = len(get_output_versions(month, year))
    _v_label = f"{_v_count} version{'s' if _v_count != 1 else ''} available"
    st.markdown(
        f'<div style="background:#ffffff;border:2px solid #E5E7EB;border-radius:14px;'
        f'padding:20px 24px;margin-bottom:20px;">'
        f'<div style="font-size:10px;font-weight:700;color:#6B7280;'
        f'letter-spacing:1.5px;text-transform:uppercase;margin-bottom:4px;">EXISTING DATA FOUND</div>'
        f'<div style="font-size:20px;font-weight:800;color:#111827;margin-bottom:2px;">'
        f'{month_name} {year} &nbsp;'
        f'<span style="font-size:12px;font-weight:600;color:#16A34A;'
        f'background:#DCFCE7;padding:3px 10px;border-radius:20px;">'
        f'{_v_label}</span></div>'
        f'<div style="font-size:13px;color:#6B7280;">'
        f'Download any version below, or check Re-upload to create a new one.</div>'
        f'</div>',
        unsafe_allow_html=True
    )

    versions = get_output_versions(month, year)

    @st.cache_data(ttl=3600, show_spinner=False)
    def _cached_version_download(blob_path: str, container: str) -> bytes:
        """Cache version file bytes for 1 hour — avoids re-downloading
        from GCS on every Streamlit rerun when the user is on this page."""
        return download_blob_to_bytes(blob_path, container)

    # Pre-fetch all version blobs — parallel when threads are available,
    # sequential fallback when the system is memory-constrained (local dev).
    from concurrent.futures import ThreadPoolExecutor

    _fetch_args = []
    for _v in versions:
        _fetch_args.append((_v["id"], "full", _v["blob_path"]))
        _fetch_args.append((_v["id"], "cn",
                            _v["blob_path"].replace(".xlsx", "_no_condonation.xlsx")))

    def _fetch_one(args):
        _vid, _vtype, _path = args
        try:
            return (_vid, _vtype, _cached_version_download(_path, OUTPUT_CONTAINER))
        except Exception:
            return (_vid, _vtype, None)

    _blob_map = {}
    try:
        # Cap workers at 3 — enough for parallelism without exhausting threads
        # on memory-constrained machines (e.g. local dev after a large upload).
        _workers = min(len(_fetch_args), 3)
        with ThreadPoolExecutor(max_workers=_workers) as _ex:
            for _vid, _vtype, _data in _ex.map(_fetch_one, _fetch_args):
                _blob_map[(_vid, _vtype)] = _data
    except (RuntimeError, MemoryError):
        # Thread creation failed (system OOM or thread limit hit) —
        # fall back to sequential so the page still renders.
        for _args in _fetch_args:
            _vid, _vtype, _data = _fetch_one(_args)
            _blob_map[(_vid, _vtype)] = _data

    for v in versions:
        col_info, col_btn1, col_btn2 = st.columns([4, 1, 1])
        with col_info:
            _is_latest = v == versions[0]
            _latest_badge = (
                '<span style="font-size:10px;background:#EEF2FF;color:#1D4ED8;'
                'padding:2px 8px;border-radius:10px;margin-left:8px;font-weight:700;">'
                'LATEST</span>'
            ) if _is_latest else ""
            _vbg = "#1D4ED8" if _is_latest else "#F3F4F6"
            _vc  = "#ffffff"  if _is_latest else "#6B7280"
            _dt  = v['generated_at'].strftime('%d %b %Y at %H:%M')
            st.markdown(
                f'<div style="padding:10px 0;display:flex;align-items:center;gap:12px;">'
                f'<div style="width:36px;height:36px;border-radius:8px;background:{_vbg};'
                f'display:flex;align-items:center;justify-content:center;'
                f'font-size:12px;font-weight:800;color:{_vc};">V{v["version"]}</div>'
                f'<div>'
                f'<div style="font-size:13px;font-weight:600;color:#111827;">'
                f'Version {v["version"]}{_latest_badge}</div>'
                f'<div style="font-size:11px;color:#9CA3AF;">Generated {_dt}</div>'
                f'</div></div>',
                unsafe_allow_html=True
            )
        with col_btn1:
            try:
                excel_bytes = _blob_map.get((v["id"], "full"))
                if excel_bytes:
                    st.download_button(label=f" Full v{v['version']}", data=excel_bytes,
                        file_name=f"output_{month_name}_{year}_v{v['version']}.xlsx",
                        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        key=f"dl_version_{v['id']}",
                        use_container_width=True)
            except Exception:
                st.warning(f"Warning: v{v['version']} unavailable")
        with col_btn2:
            try:
                bytes_nc = _blob_map.get((v["id"], "cn"))
                if bytes_nc:
                    st.download_button(label=f" CN v{v['version']}", data=bytes_nc,
                        file_name=f"output_{month_name}_{year}_v{v['version']}_no_condonation.xlsx",
                        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        key=f"dl_version_nc_{v['id']}",
                        use_container_width=True)
            except Exception:
                pass

    st.markdown("---")
    # Reset reupload flag whenever period changes so it never stays pre-checked
    if st.session_state.get("_reupload_period") != f"{month}_{year}":
        st.session_state["reupload_flag"]   = False
        st.session_state["_reupload_period"] = f"{month}_{year}"
    reupload = st.toggle("Re-upload files for this period (data correction)?",
                         key="reupload_flag", value=False)
    if not reupload:
        st.stop()
    else:
        st.info(" Re-upload enabled — a new version will be created for this period.")

# =====================================================
# DATA SOURCE — Auto Fetch from SAP or Manual Upload
# =====================================================
st.markdown("""
    <div style="background:#ffffff;border:2px solid #e0ddd6;border-radius:16px;
        padding:28px 32px 20px 32px;margin-bottom:16px;">
        <div style="font-size:11px;font-weight:700;color:#aaa;letter-spacing:2.5px;
            text-transform:uppercase;margin-bottom:6px;">STEP 0 — SOURCE FILES</div>
        <div style="font-size:22px;font-weight:800;color:#1a1a1a;
            letter-spacing:-0.5px;margin-bottom:6px;">Choose Data Source</div>
        <div style="font-size:13px;color:#666;">
            Use SAP Auto Fetch if the nightly sync has already run,
            or upload files manually.
        </div>
    </div>
""", unsafe_allow_html=True)

_sap_available = sap_export_exists("main", year, month) and sap_export_exists("eb", year, month)
_sync_status   = get_sync_status(month, year) if _sap_available else {"main": None, "eb": None}
_sap_synced    = _sync_status.get("main") is not None and _sync_status.get("eb") is not None

if _sap_synced:
    _ms = _sync_status.get("main")
    _es = _sync_status.get("eb")
    _sap_sub = f"Main: {_ms['rows']:,} rows · EB: {_es['rows']:,} rows · {_ms['date_str']}"
elif _sap_available:
    _sap_sub = "Files available — not yet synced"
else:
    _sap_sub = "No SAP files available for this period"

source_choice = st.radio(
    "Data source",
    options=["Auto Fetch from SAP", "Manual Upload"],
    key="data_source_radio",
    label_visibility="collapsed",
    horizontal=True,
    captions=[_sap_sub, "Upload Main and EB CSV files directly"]
)
st.markdown("<div style='margin-bottom:8px;'></div>", unsafe_allow_html=True)

# ── Source confirmation gate ───────────────────────────────────────────
# User must explicitly confirm the data source before any data is
# loaded or processed. This prevents accidental source switches.
if not st.session_state.get("source_confirmed"):
    st.markdown("""
        <div style="background:#FFFBEB;border:2px solid #F59E0B;border-radius:10px;
            padding:14px 20px;margin-bottom:14px;">
            <div style="font-size:12px;color:#92400E;font-weight:600;line-height:1.6;">
                Warning: Review your selection above, then click
                <strong>Confirm Source</strong> to lock it in and begin
                loading data. You can change it later if needed.
            </div>
        </div>
    """, unsafe_allow_html=True)
    if st.button("Confirm Source ->", key="confirm_source"):
        st.session_state.source_confirmed = True
        st.session_state.selected_source  = source_choice
        # Clear any downstream state so a fresh load begins
        for _k in [
            "sap_data_loaded", "sap_main_df", "sap_eb_df",
            "files_uploaded_to_blob", "files_upload_confirmed",
            "step", "rename_map", "main_metric_map", "eb_metric_map",
            "col_order", "col_order_buf", "config_choice_made",
            "config_source", "_col_order_rmap",
        ]:
            st.session_state.pop(_k, None)
        st.rerun()
    st.stop()

else:
    # Source is confirmed — read the locked value, show a badge
    source_choice = st.session_state.selected_source
    st.markdown(f"""
        <div style="background:#F0FDF4;border:2px solid #16A34A;border-radius:10px;
            padding:12px 20px;margin-bottom:14px;">
            <div style="display:flex;align-items:center;
                justify-content:space-between;flex-wrap:wrap;gap:10px;">
                <div style="display:flex;align-items:center;gap:10px;">
                    <div style="width:9px;height:9px;border-radius:50%;
                        background:#16A34A;box-shadow:0 0 0 3px rgba(22,163,74,.2);">
                    </div>
                    <div>
                        <div style="font-size:10px;color:#16A34A;letter-spacing:1.5px;
                            font-weight:700;margin-bottom:2px;">SOURCE CONFIRMED</div>
                        <div style="font-size:14px;font-weight:700;color:#1a1a1a;">
                            {source_choice}</div>
                    </div>
                </div>
            </div>
        </div>
    """, unsafe_allow_html=True)
    if st.button(" Change Source", key="change_source"):
        st.session_state.source_confirmed = False
        st.session_state.pop("selected_source", None)
        for _k in [
            "sap_data_loaded", "sap_main_df", "sap_eb_df",
            "files_uploaded_to_blob", "files_upload_confirmed",
            "step", "rename_map", "main_metric_map", "eb_metric_map",
            "col_order", "col_order_buf", "config_choice_made",
            "config_source", "_col_order_rmap",
        ]:
            st.session_state.pop(_k, None)
        st.rerun()

# ── AUTO FETCH PATH ───────────────────────────────────────────────────
if source_choice == "Auto Fetch from SAP":

    if not _sap_available:
        st.warning(
            f"Warning: SAP data for **{month_name} {year}** is not available yet. "
            "Please use **Manual Upload** to upload your files and proceed."
        )
        st.stop()

    if _sap_synced:
        # Data already in DB — show status and load
        _ms = _sync_status["main"]
        _es = _sync_status["eb"]
        st.markdown(f"""
            <div style="background:#F0FDF4;border:1.5px solid #16A34A;border-radius:10px;
                padding:16px 20px;margin-bottom:12px;">
                <div style="font-size:11px;font-weight:700;color:#16A34A;
                    letter-spacing:1.5px;margin-bottom:8px;">SAP DATA AVAILABLE</div>
                <div style="display:flex;gap:24px;flex-wrap:wrap;">
                    <div style="font-size:13px;color:#1a1a1a;">
                        <strong>Main:</strong> {_ms['rows']:,} rows
                        &nbsp;·&nbsp; Date: {_ms['date_str']}
                        &nbsp;·&nbsp; Synced: {_ms['synced_at'].strftime('%d %b %Y %H:%M')}
                    </div>
                    <div style="font-size:13px;color:#1a1a1a;">
                        <strong>EB:</strong> {_es['rows']:,} rows
                        &nbsp;·&nbsp; Date: {_es['date_str']}
                        &nbsp;·&nbsp; Synced: {_es['synced_at'].strftime('%d %b %Y %H:%M')}
                    </div>
                </div>
            </div>
        """, unsafe_allow_html=True)

        _load_from = " Use synced DB data"
    else:
        st.info(
            "ℹ️ SAP files are available in GCS but have not been synced to the database yet. "
            "Fetching directly from GCS now — this may take 1–2 minutes."
        )
        _load_from = " Re-fetch latest from GCS now"

    # Load SAP data once per session; re-fetch only if not yet loaded.
    _should_reload = not st.session_state.get("sap_data_loaded")
    if _should_reload:
        with st.status("📥 Loading SAP data…", expanded=True) as _ss:
            try:
                if _load_from == " Use synced DB data" and _sap_synced:
                    # Load from PostgreSQL
                    import psycopg2
                    from db import get_connection, _p
                    conn   = get_connection()
                    cursor = conn.cursor()
                    p      = _p()

                    # Use cursor directly instead of pd.read_sql to avoid:
                    # 1. "pandas only supports SQLAlchemy connectable" warning
                    # 2. psycopg2 misinterpreting % in column aliases as
                    #    parameter placeholders (Achievement % (Q), Short Fall %)
                    # Column names are defined as a Python list — no SQL alias
                    # escaping needed at all.
                    _MAIN_COLS = [
                        "Customer", "Region", "Depot Code",
                        "Component description",
                        "GSR (Q)", "Invoiced Quantity(Q)",
                        "Achievement % (Q)", "GSR (B)", "Rebate Rate",
                        "Clear Cut CN", "Next Slab", "Short Fall",
                        "Short Fall %", "Condonation Amount", "Total Rebate",
                    ]
                    _EB_COLS = [
                        "Customer", "Region", "Depot Code", "Deal Suffix",
                        "GSR (Q)", "Invoiced Quantity(Q)",
                        "Achievement % (Q)", "GSR (B)", "Rebate Rate",
                        "Clear Cut CN", "Next Slab", "Short Fall",
                        "Short Fall %", "Condonation Amount", "Total Rebate",
                    ]

                    st.write(" Loading Main records from DB…")
                    cursor.execute(
                        f"SELECT customer, region, depot_code, "
                        f"component_description, gsr_q, "
                        f"invoiced_quantity_q, achievement_pct_q, gsr_b, "
                        f"rebate_rate, clear_cut_cn, next_slab, short_fall, "
                        f"short_fall_pct, condonation_amount, total_rebate "
                        f"FROM main_records "
                        f"WHERE report_month={p} AND report_year={p}",
                        (month, year)
                    )
                    main_df = pd.DataFrame(cursor.fetchall(), columns=_MAIN_COLS)
                    st.write(f" Main: {len(main_df):,} rows")

                    st.write(" Loading EB records from DB…")
                    cursor.execute(
                        f"SELECT customer, region, depot_code, "
                        f"deal_suffix, gsr_q, "
                        f"invoiced_quantity_q, achievement_pct_q, gsr_b, "
                        f"rebate_rate, clear_cut_cn, next_slab, short_fall, "
                        f"short_fall_pct, condonation_amount, total_rebate "
                        f"FROM eb_records "
                        f"WHERE report_month={p} AND report_year={p}",
                        (month, year)
                    )
                    eb_df = pd.DataFrame(cursor.fetchall(), columns=_EB_COLS)
                    st.write(f" EB: {len(eb_df):,} rows")

                    cursor.close()
                    conn.close()
                else:
                    # Fetch and merge from GCS directly
                    all_main = list_sap_export_files("main", year, month)
                    all_eb   = list_sap_export_files("eb",   year, month)
                    groups_main = {}
                    for f in all_main: groups_main.setdefault(f["date"], []).append(f)
                    groups_eb   = {}
                    for f in all_eb:   groups_eb.setdefault(f["date"], []).append(f)
                    latest_main = groups_main[sorted(groups_main.keys())[-1]]
                    latest_eb   = groups_eb[sorted(groups_eb.keys())[-1]]

                    st.write(f" Downloading Main ({len(latest_main)} file(s))…")
                    main_bytes = download_and_merge_date_group(
                        sorted(latest_main, key=lambda x: x["timestamp"])
                    )
                    main_df = pd.read_csv(
                        io.BytesIO(main_bytes), low_memory=False, on_bad_lines="skip"
                    )
                    main_df.columns = main_df.columns.str.strip()
                    st.write(f" Main: {len(main_df):,} rows")

                    st.write(f" Downloading EB ({len(latest_eb)} file(s))…")
                    eb_bytes = download_and_merge_date_group(
                        sorted(latest_eb, key=lambda x: x["timestamp"])
                    )
                    eb_df = pd.read_csv(
                        io.BytesIO(eb_bytes), low_memory=False, on_bad_lines="skip"
                    )
                    eb_df.columns = eb_df.columns.str.strip()
                    st.write(f" EB: {len(eb_df):,} rows")

                # Clean and store
                # FIX: use regex with end-anchor so "10.0" → "10" not "1".
                # The old .str.replace(".0", "", regex=False) was a plain
                # string replace: "10.0" → "1", "20.0" → "2" — silent corruption.
                eb_df["Deal Suffix"] = (
                    eb_df["Deal Suffix"].astype(str).str.strip()
                    .str.replace(r"\.0+$", "", regex=True)
                )
                main_df = clean_numeric_columns(main_df)
                eb_df   = clean_numeric_columns(eb_df)
                main_df = _optimise_dtypes(main_df)
                eb_df   = _optimise_dtypes(eb_df)
                gc.collect()   # release any intermediate objects before storing

                st.session_state.sap_main_df   = main_df
                st.session_state.sap_eb_df     = eb_df
                st.session_state.sap_data_loaded = True
                st.session_state.data_source    = "sap"
                _ss.update(label=" SAP data loaded!", state="complete", expanded=False)

            except Exception as e:
                _ss.update(label=f"Error: Failed: {e}", state="error")
                st.error(f"Could not load SAP data: {e}")
                st.info("Please use Manual Upload instead.")
                st.stop()

    main_df = st.session_state.sap_main_df
    eb_df   = st.session_state.sap_eb_df
    # Set dummy values so downstream config-reset logic doesn't crash
    main_file = None
    eb_file   = None

# ── MANUAL UPLOAD PATH ────────────────────────────────────────────────
else:
    # ── Short-circuit: skip file uploaders once data is already loaded ──
    # Streamlit deepcopies every widget value on every rerun. For 130MB+
    # CSVs this causes MemoryError after several reruns (e.g. renaming many
    # schemes). Regular session_state values (non-widget) are NOT deepcopied,
    # so DataFrames stored there are safe and don't trigger this.
    _manual_loaded = (
        st.session_state.get("data_source") == "manual"
        and st.session_state.get("step", 0) >= 1
        and bool(st.session_state.get("main_blob_path"))
    )
    if _manual_loaded:
        _mbp = st.session_state.get("main_blob_path", "")
        _ebp = st.session_state.get("eb_blob_path",   "")
        try:
            main_df, eb_df = load_data_from_blob(_mbp, _ebp)
        except Exception as _e:
            # Blob reload failed (cold cache + storage unreachable, or
            # session reconnected after a timeout). Give the user a clear
            # path forward: re-upload the files. Their rename/metrics/order
            # config in session_state is preserved — it just needs new data.
            _err_detail = repr(_e) if str(_e) == "" else str(_e)
            st.markdown(f"""
                <div style="background:#FEF2F2;border:2px solid #E74C3C;
                    border-radius:10px;padding:16px 20px;margin:12px 0;">
                    <div style="font-size:13px;font-weight:700;color:#B91C1C;
                        margin-bottom:6px;">Could not reload file data</div>
                    <div style="font-size:12px;color:#7F1D1D;margin-bottom:10px;">
                        The session reconnected but the file data could not be
                        fetched from storage. This usually happens after a
                        browser tab is left inactive for a while.<br><br>
                        <strong>Your rename and metric configuration is preserved.</strong>
                        Re-upload the same files to continue from where you left off.
                    </div>
                    <div style="font-size:11px;color:#9CA3AF;">Detail: {_err_detail}</div>
                </div>
            """, unsafe_allow_html=True)
            if st.button("Re-upload files →", key="reload_reupload"):
                for _k in ["main_blob_path", "eb_blob_path",
                           "files_uploaded_to_blob", "files_upload_confirmed",
                           "sap_data_loaded", "data_source"]:
                    st.session_state.pop(_k, None)
                st.session_state["step"] = 0
                st.rerun()
            st.stop()
        main_file = None
        eb_file   = None
    if not _manual_loaded:
        st.markdown(f"""
        <div style="background:#ffffff;border:2px solid #e0ddd6;border-radius:12px;
            padding:20px 24px;margin-bottom:12px;">
            <div style="font-size:11px;font-weight:700;color:#aaa;letter-spacing:2.5px;
                text-transform:uppercase;margin-bottom:8px;">MANUAL UPLOAD</div>
            <div style="display:flex;gap:10px;background:#F4F2EE;border:1.5px solid #e0ddd6;
                border-radius:8px;padding:10px 14px;">
                <div style="font-size:12px;color:#666;line-height:1.7;">
                    <strong style="color:#1a1a1a;">Main File</strong>
                    — <code style="background:#e8e5de;padding:1px 5px;border-radius:3px;
                    font-size:11px;">Component description</code> required
                    &nbsp;·&nbsp;
                    <strong style="color:#1a1a1a;">EB File</strong>
                    — <code style="background:#e8e5de;padding:1px 5px;border-radius:3px;
                    font-size:11px;">Deal Suffix</code> required
                </div>
            </div>
        </div>
    """, unsafe_allow_html=True)

    main_valid = False
    eb_valid   = False
    _mc = _ec  = None

    # ── File format notice ─────────────────────────────────────────────
    # Shown prominently before the uploaders so users know the format
    # requirement before attempting to upload an Excel file.
    st.markdown("""
        <div style="background:#FFF7ED;border:2px solid #F97316;border-radius:10px;
            padding:12px 18px;margin-bottom:14px;display:flex;align-items:flex-start;gap:12px;">
            <span style="font-size:18px;line-height:1;"></span>
            <div>
                <div style="font-size:12px;font-weight:700;color:#C2410C;
                    letter-spacing:0.3px;margin-bottom:3px;">
                    CSV FORMAT REQUIRED
                </div>
                <div style="font-size:12px;color:#7C2D12;line-height:1.6;">
                    Both files must be <strong>.csv</strong> format.
                    Excel files <strong>(.xlsx&nbsp;/&nbsp;.xls)</strong> are not accepted.
                    <br>To convert: open in Excel → <em>File → Save As → CSV (Comma delimited)</em>.
                </div>
            </div>
        </div>
    """, unsafe_allow_html=True)

    col_up1, col_up2 = st.columns(2)
    with col_up1:
        st.markdown("""
            <div style="font-size:11px;font-weight:700;color:#1a1a1a;letter-spacing:1.5px;
                text-transform:uppercase;margin-bottom:6px;">
                 Main File
                <span style="background:#FEF2F2;color:#E74C3C;font-size:10px;padding:2px 8px;
                    border-radius:4px;margin-left:8px;border:1px solid #FECACA;font-weight:600;">
                    Component description required</span></div>
        """, unsafe_allow_html=True)
        main_file = (None if _manual_loaded else
                     st.file_uploader("Main File CSV", type=["csv"],
                                      key="main_uploader", label_visibility="collapsed"))
        if main_file is not None:
            try:
                _mc = pd.read_csv(io.BytesIO(main_file.getvalue()),
                                   low_memory=False, nrows=100, on_bad_lines="skip")
                _mc.columns = _mc.columns.str.strip()
                if len(_mc) == 0:
                    st.markdown("""
                        <div style="background:#FEF2F2;border:2px solid #E74C3C;
                            border-radius:8px;padding:12px 16px;margin:6px 0;">
                            <div style="font-size:12px;font-weight:700;color:#B91C1C;">
                                Error: Main file is empty — no data rows found.
                                Make sure the file contains data below the header row.
                            </div>
                        </div>
                    """, unsafe_allow_html=True)
                else:
                    _mm = [c for c in REQUIRED_MAIN_COLUMNS if c not in _mc.columns]
                    if _mm:
                        st.markdown(f"""
                            <div style="background:#FEF2F2;border:2px solid #E74C3C;
                                border-radius:8px;padding:12px 16px;margin:6px 0;">
                                <div style="font-size:12px;font-weight:700;
                                    color:#B91C1C;margin-bottom:4px;">
                                    Error: Main file is missing required columns:
                                </div>
                                <div style="font-size:12px;color:#7F1D1D;
                                    font-family:monospace;background:#FEE2E2;
                                    border-radius:4px;padding:4px 8px;
                                    display:inline-block;margin-top:2px;">
                                    {' · '.join(_mm)}
                                </div>
                            </div>
                        """, unsafe_allow_html=True)
                    elif _mc["Component description"].dropna().astype(str).str.strip().eq("").all():
                        st.markdown("""
                            <div style="background:#FEF2F2;border:2px solid #E74C3C;
                                border-radius:8px;padding:12px 16px;margin:6px 0;">
                                <div style="font-size:12px;font-weight:700;color:#B91C1C;">
                                    Error: <code>Component description</code> column
                                    is present but contains no data.
                                </div>
                            </div>
                        """, unsafe_allow_html=True)
                    elif _mc["Customer"].dropna().astype(str).str.strip().eq("").all():
                        st.markdown("""
                            <div style="background:#FEF2F2;border:2px solid #E74C3C;
                                border-radius:8px;padding:12px 16px;margin:6px 0;">
                                <div style="font-size:12px;font-weight:700;
                                    color:#B91C1C;margin-bottom:4px;">
                                    Error: Incorrect Main file — <code>Customer</code>
                                    column is empty.
                                </div>
                                <div style="font-size:11px;color:#7F1D1D;">
                                    Every row must have a Customer code.
                                    Check that the correct file has been uploaded.
                                </div>
                            </div>
                        """, unsafe_allow_html=True)
                    else:
                        st.success(" Main file validated successfully.")
                        main_valid = True
            except Exception as _e:
                if "No columns to parse" in str(_e) or "EmptyData" in type(_e).__name__:
                    st.markdown("""
                        <div style="background:#FEF2F2;border:2px solid #E74C3C;
                            border-radius:8px;padding:12px 16px;margin:6px 0;">
                            <div style="font-size:12px;font-weight:700;color:#B91C1C;">
                                Error: Main file appears to be empty or unreadable.
                            </div>
                        </div>
                    """, unsafe_allow_html=True)
                else:
                    st.markdown(f"""
                        <div style="background:#FEF2F2;border:2px solid #E74C3C;
                            border-radius:8px;padding:12px 16px;margin:6px 0;">
                            <div style="font-size:12px;font-weight:700;
                                color:#B91C1C;margin-bottom:4px;">
                                Error: Could not read Main file.
                            </div>
                            <div style="font-size:11px;color:#7F1D1D;">
                                Make sure it is a valid CSV file, not an Excel
                                or other format.
                            </div>
                        </div>
                    """, unsafe_allow_html=True)
                _mc = None

    with col_up2:
        st.markdown("""
            <div style="font-size:11px;font-weight:700;color:#1a1a1a;letter-spacing:1.5px;
                text-transform:uppercase;margin-bottom:6px;">
                 EB File
                <span style="background:#F0FDF4;color:#16A34A;font-size:10px;padding:2px 8px;
                    border-radius:4px;margin-left:8px;border:1px solid #BBF7D0;font-weight:600;">
                    Deal Suffix required</span></div>
        """, unsafe_allow_html=True)
        eb_file = (None if _manual_loaded else
                   st.file_uploader("EB File CSV", type=["csv"],
                                    key="eb_uploader", label_visibility="collapsed"))
        if eb_file is not None:
            try:
                _ec = pd.read_csv(io.BytesIO(eb_file.getvalue()),
                                   low_memory=False, nrows=100, on_bad_lines="skip")
                _ec.columns = _ec.columns.str.strip()
                if len(_ec) == 0:
                    st.markdown("""
                        <div style="background:#FEF2F2;border:2px solid #E74C3C;
                            border-radius:8px;padding:12px 16px;margin:6px 0;">
                            <div style="font-size:12px;font-weight:700;color:#B91C1C;">
                                Error: EB file is empty — no data rows found.
                                Make sure the file contains data below the header row.
                            </div>
                        </div>
                    """, unsafe_allow_html=True)
                else:
                    _em = [c for c in REQUIRED_EB_COLUMNS if c not in _ec.columns]
                    if _em:
                        st.markdown(f"""
                            <div style="background:#FEF2F2;border:2px solid #E74C3C;
                                border-radius:8px;padding:12px 16px;margin:6px 0;">
                                <div style="font-size:12px;font-weight:700;
                                    color:#B91C1C;margin-bottom:4px;">
                                    Error: EB file is missing required columns:
                                </div>
                                <div style="font-size:12px;color:#7F1D1D;
                                    font-family:monospace;background:#FEE2E2;
                                    border-radius:4px;padding:4px 8px;
                                    display:inline-block;margin-top:2px;">
                                    {' · '.join(_em)}
                                </div>
                            </div>
                        """, unsafe_allow_html=True)
                    elif _ec["Deal Suffix"].dropna().astype(str).str.strip().eq("").all():
                        st.markdown("""
                            <div style="background:#FEF2F2;border:2px solid #E74C3C;
                                border-radius:8px;padding:12px 16px;margin:6px 0;">
                                <div style="font-size:12px;font-weight:700;color:#B91C1C;">
                                    Error: <code>Deal Suffix</code> column is present
                                    but contains no data.
                                </div>
                            </div>
                        """, unsafe_allow_html=True)
                    elif _ec["Customer"].dropna().astype(str).str.strip().eq("").all():
                        st.markdown("""
                            <div style="background:#FEF2F2;border:2px solid #E74C3C;
                                border-radius:8px;padding:12px 16px;margin:6px 0;">
                                <div style="font-size:12px;font-weight:700;
                                    color:#B91C1C;margin-bottom:4px;">
                                    Error: Incorrect EB file — <code>Customer</code>
                                    column is empty.
                                </div>
                                <div style="font-size:11px;color:#7F1D1D;">
                                    Every row must have a Customer code.
                                    Check that the correct EB file has been uploaded.
                                </div>
                            </div>
                        """, unsafe_allow_html=True)
                    elif (
                        "Component description" in _ec.columns
                        and _ec["Component description"]
                            .dropna().astype(str).str.strip().ne("").any()
                    ):
                        st.markdown("""
                            <div style="background:#FEF2F2;border:2px solid #E74C3C;
                                border-radius:8px;padding:12px 16px;margin:6px 0;">
                                <div style="font-size:12px;font-weight:700;
                                    color:#B91C1C;margin-bottom:4px;">
                                    Error: Incorrect EB file — this looks like the
                                    <strong>Main file</strong>.
                                </div>
                                <div style="font-size:11px;color:#7F1D1D;">
                                    The EB file must not contain a
                                    <code>Component description</code> column
                                    with data. Upload the EB export file here,
                                    not the Main export.
                                </div>
                            </div>
                        """, unsafe_allow_html=True)
                    else:
                        st.success(" EB file validated successfully.")
                        eb_valid = True
            except Exception as _e:
                if "No columns to parse" in str(_e) or "EmptyData" in type(_e).__name__:
                    st.markdown("""
                        <div style="background:#FEF2F2;border:2px solid #E74C3C;
                            border-radius:8px;padding:12px 16px;margin:6px 0;">
                            <div style="font-size:12px;font-weight:700;color:#B91C1C;">
                                Error: EB file appears to be empty or unreadable.
                            </div>
                        </div>
                    """, unsafe_allow_html=True)
                else:
                    st.markdown(f"""
                        <div style="background:#FEF2F2;border:2px solid #E74C3C;
                            border-radius:8px;padding:12px 16px;margin:6px 0;">
                            <div style="font-size:12px;font-weight:700;
                                color:#B91C1C;margin-bottom:4px;">
                                Error: Could not read EB file.
                            </div>
                            <div style="font-size:11px;color:#7F1D1D;">
                                Make sure it is a valid CSV file, not an Excel
                                or other format.
                            </div>
                        </div>
                    """, unsafe_allow_html=True)
                _ec = None

    # Cross-file check: detect swapped or duplicate files
    if main_valid and eb_valid and _mc is not None and _ec is not None:
        _main_has_comp = _mc.get("Component description", pd.Series(dtype=str)).dropna().astype(str).str.strip().ne("").any()
        _eb_has_comp   = _ec.get("Component description", pd.Series(dtype=str)).dropna().astype(str).str.strip().ne("").any()
        if not _main_has_comp and _eb_has_comp:
            st.markdown("""
                <div style="background:#FEF2F2;border:2px solid #E74C3C;
                    border-radius:8px;padding:14px 18px;margin:8px 0;">
                    <div style="font-size:13px;font-weight:700;
                        color:#B91C1C;margin-bottom:4px;">
                        Error: Files appear to be swapped.
                    </div>
                    <div style="font-size:12px;color:#7F1D1D;">
                        The file on the <strong>left</strong> must be the
                        <strong>Main file</strong> (with
                        <code>Component description</code>).<br>
                        The file on the <strong>right</strong> must be the
                        <strong>EB file</strong> (with <code>Deal Suffix</code>).
                    </div>
                </div>
            """, unsafe_allow_html=True)
            main_valid = False
        elif _main_has_comp and _eb_has_comp:
            st.markdown("""
                <div style="background:#FEF2F2;border:2px solid #E74C3C;
                    border-radius:8px;padding:14px 18px;margin:8px 0;">
                    <div style="font-size:13px;font-weight:700;
                        color:#B91C1C;margin-bottom:4px;">
                        Error: Same file uploaded in both slots.
                    </div>
                    <div style="font-size:12px;color:#7F1D1D;">
                        The <strong>Main file</strong> (left) and
                        <strong>EB file</strong> (right) must be different files.<br>
                        The EB file should contain <code>Deal Suffix</code>
                        column, not <code>Component description</code>.
                    </div>
                </div>
            """, unsafe_allow_html=True)
            main_valid = False

    # Reset confirmation when files change
    _cur_upload_key = (
        getattr(main_file, "name", None), getattr(main_file, "size", None),
        getattr(eb_file,   "name", None), getattr(eb_file,   "size", None),
    )
    if st.session_state.get("_upload_confirm_key") != _cur_upload_key:
        st.session_state.pop("files_upload_confirmed", None)
        st.session_state.pop("files_uploaded_to_blob", None)
        st.session_state["_upload_confirm_key"] = _cur_upload_key

    if main_valid and eb_valid:
        main_blob_path = f"raw/{year}/{month:02d}/main_{month_name}_{year}.csv"
        eb_blob_path   = f"raw/{year}/{month:02d}/eb_{month_name}_{year}.csv"

        # Require explicit confirmation before uploading
        if not st.session_state.get("files_upload_confirmed"):
            st.markdown("""
                <div style="background:#F0FDF4;border:2px solid #16A34A;border-radius:10px;
                    padding:16px 20px;margin:12px 0;">
                    <div style="font-size:11px;font-weight:700;color:#16A34A;
                        letter-spacing:1.5px;margin-bottom:4px;">BOTH FILES VALIDATED</div>
                    <div style="font-size:14px;font-weight:600;color:#1a1a1a;">
                        Review the files above, then confirm to upload and proceed.</div>
                </div>
            """, unsafe_allow_html=True)
            if st.button(" Confirm & Upload Files", key="confirm_upload"):
                st.session_state.files_upload_confirmed = True
                st.rerun()
            st.markdown("<div style='margin-top:8px;'></div>", unsafe_allow_html=True)
            st.stop()

        if not st.session_state.get("files_uploaded_to_blob"):
            with st.status("⬆️ Uploading to Cloud Storage…", expanded=True) as us:
                try:
                    st.write("📤 Uploading Main file…")
                    upload_bytes_to_blob(main_file.getvalue(), main_blob_path, RAW_CONTAINER)
                    register_raw_file(month, year, "main", main_blob_path)
                    st.write(" Main file uploaded")
                    st.write("📤 Uploading EB file…")
                    upload_bytes_to_blob(eb_file.getvalue(), eb_blob_path, RAW_CONTAINER)
                    register_raw_file(month, year, "eb", eb_blob_path)
                    st.write(" EB file uploaded")
                    st.session_state.files_uploaded_to_blob = True
                    st.session_state.main_blob_path         = main_blob_path
                    st.session_state.eb_blob_path           = eb_blob_path
                    st.session_state.data_source            = "manual"
                    us.update(label=" Both files validated and uploaded!",
                               state="complete", expanded=False)
                except Exception as e:
                    us.update(label=f"Error: Upload failed: {e}", state="error")
                    st.stop()
        else:
            st.success(" Files uploaded successfully and ready to process.")

        # Load from blob (already uploaded above).
        # load_data_from_blob is path-keyed and cached — no raw bytes stored
        # in session_state, so no deepcopy MemoryError on subsequent reruns.
        try:
            main_df, eb_df = load_data_from_blob(main_blob_path, eb_blob_path)
        except Exception as e:
            st.error(f"Error: Failed to read files — {e}")
            st.stop()

    else:
        if not _manual_loaded:
            if main_file is None and eb_file is None:
                st.warning("Warning: Please upload both files to continue.")
            elif main_file is None:
                st.warning("Warning: Please upload the Main file to continue.")
            elif eb_file is None:
                st.warning("Warning: Please upload the EB file to continue.")
            # else: per-file errors already shown above
            st.stop()

# ── Reset config on change ────────────────────────────────────────────
# Reset config when data source or period changes
file_key = (
    st.session_state.get("data_source", "manual"),
    getattr(main_file, "name", None) if main_file else "sap",
    getattr(eb_file,   "name", None) if eb_file   else "sap",
    st.session_state.get("report_month"),
    st.session_state.get("report_year"),
)
if st.session_state.get("_file_key") != file_key:
    for k in ["step", "rename_map", "main_metric_map", "eb_metric_map",
              "col_order", "col_order_buf", "config_choice_made",
              "config_source", "_rename_pending", "_rename_blanks",
              "_new_schemes", "_removed_main", "_removed_eb", "_new_set"]:
        st.session_state.pop(k, None)
    st.session_state["_file_key"] = file_key

# ── Validate loaded data (both paths) ────────────────────────────────
_vp = True
for col in REQUIRED_MAIN_COLUMNS:
    if col not in main_df.columns:
        st.error(f"Error: Main file missing: **{col}**"); _vp = False; break
if _vp:
    for col in REQUIRED_EB_COLUMNS:
        if col not in eb_df.columns:
            st.error(f"Error: EB file missing: **{col}**"); _vp = False; break
if _vp and main_df.empty: st.error("Error: Main data is empty."); _vp = False
if _vp and eb_df.empty:   st.error("Error: EB data is empty.");   _vp = False
if not _vp:
    for k in ["files_uploaded_to_blob", "main_blob_path", "eb_blob_path",
              "sap_main_df", "sap_eb_df", "sap_data_loaded"]:
        st.session_state.pop(k, None)
    st.stop()

# Strip block-name values so they match rename_map keys (Step 1 strips them).
# Without this, any leading/trailing whitespace in 'Component description'
# causes a key mismatch: the block shows as new while its rename_map entry
# shows as removed. Null-safe: NaN stays NaN (not the string 'nan').
# Cast to object first so .where() works regardless of whether the column
# is plain str (manual upload) or Categorical (SAP path via _optimise_dtypes).
# Assigning stripped str values into a Categorical column raises:
#   TypeError: Cannot setitem on a Categorical with a new category
# because the result of .astype(str).str.strip() is dtype=object, not
# Categorical, and pandas refuses to widen the category list implicitly.
_cd = main_df["Component description"].astype(object)
main_df["Component description"] = _cd.where(_cd.isna(), _cd.str.strip())
_ds = eb_df["Deal Suffix"].astype(object)
eb_df["Deal Suffix"] = _ds.where(_ds.isna(), _ds.str.strip())
main_blocks    = main_df["Component description"].dropna().astype(str).unique().tolist()
main_blocks    = [b for b in main_blocks if b.strip() and b.lower() != "nan"]
eb_blocks_raw  = eb_df["Deal Suffix"].dropna().astype(str).unique().tolist()
eb_blocks_raw  = [b for b in eb_blocks_raw if b.strip() and b.lower() != "nan"]
eb_blocks_disp = [f"EB{b}" for b in eb_blocks_raw]
all_blocks     = (
    [main_blocks[0]] + eb_blocks_disp + main_blocks[1:]
    if len(main_blocks) > 1 else main_blocks + eb_blocks_disp
)

if not main_blocks:
    st.error("Error: No data in 'Component description'."); st.stop()
if not eb_blocks_raw:
    st.error("Error: No data in 'Deal Suffix'."); st.stop()

if "step" not in st.session_state:
    st.session_state.step = 1

st.markdown("---")

# =====================================================
# CONFIGURATION REUSE
# =====================================================
if not st.session_state.get("config_choice_made"):

    st.markdown("""
        <div style="background:#ffffff;border:2px solid #e0ddd6;border-radius:16px;
            padding:24px 28px;margin-bottom:16px;position:relative;overflow:hidden;">
            <div style="position:absolute;top:0;right:0;width:160px;height:160px;
                background:radial-gradient(circle at top right,
                rgba(79,110,247,0.06) 0%,transparent 70%);pointer-events:none;"></div>
            <div style="font-size:11px;font-weight:700;color:#aaa;letter-spacing:2.5px;
                text-transform:uppercase;margin-bottom:6px;">CONFIGURATION</div>
            <div style="font-size:20px;font-weight:800;color:#1a1a1a;
                letter-spacing:-0.5px;margin-bottom:4px;">
                How should we configure this month?</div>
            <div style="font-size:13px;color:#888;">
                Choose a starting point — you can adjust in Steps 1–3</div>
        </div>
    """, unsafe_allow_html=True)

    prev_month    = month - 1 if month > 1 else 12
    prev_year     = year if month > 1 else year - 1
    prev_versions = get_output_versions(prev_month, prev_year)
    has_prev      = len(prev_versions) > 0 and prev_versions[0]["config_json"]
    this_versions = get_output_versions(month, year)
    has_this      = len(this_versions) > 0 and this_versions[0]["config_json"]

    options = [" Configure Manually"]
    if has_prev:
        options.insert(0, f" Use Last Month's Config ({calendar.month_name[prev_month]} {prev_year})")
    if has_this:
        options.insert(0, f" Use Saved Config for {month_name} {year}")

    # Clean radio — no separate "Select" buttons needed.
    # Each option IS the selectable card. Apply Configuration confirms.
    choice = st.radio(
        "Configuration approach",
        options=options,
        key="config_radio",
        label_visibility="collapsed"
    )

    if st.button("Apply Configuration ->", key="apply_config"):
        with st.spinner("Loading configuration…"):
            cfg = None
            if "Saved Config" in choice and has_this:
                cfg = json.loads(this_versions[0]["config_json"])
                st.session_state.config_source = f"Saved config — {month_name} {year}"
            elif "Last Month" in choice and has_prev:
                cfg = json.loads(prev_versions[0]["config_json"])
                st.session_state.config_source = f"Last month — {calendar.month_name[prev_month]} {prev_year}"

            if cfg:
                lr = cfg.get("rename_map", {})
                lm = cfg.get("main_metric_map", {})
                le = cfg.get("eb_metric_map", {})
                lo = cfg.get("col_order", [])

                # ── Migration: convert old display-name col_order to
                # original names. Old configs stored display names in
                # col_order; new design stores original names so matching
                # is always unambiguous across months.
                _rev_lr = {v: k for k, v in lr.items()}
                lo_orig = []
                for _item in lo:
                    if _item in lr:
                        lo_orig.append(_item)       # already original name
                    elif _item in _rev_lr:
                        lo_orig.append(_rev_lr[_item])  # display → original
                    else:
                        lo_orig.append(_item)       # unknown, keep as-is
                lo = list(dict.fromkeys(lo_orig))  # deduplicate

                # ── New scheme detection: original name not in rename_map.
                # This is the single authoritative check — rename_map is the
                # complete record of every scheme the system has ever seen.
                nmb = [b for b in main_blocks   if b not in lr]
                neb = [b for b in eb_blocks_raw if f"EB{b}" not in lr]

                # ── Add new schemes to rename_map, metric_map, col_order
                for b in nmb:
                    lr[b] = b   # identity rename until user sets display name
                    lm[b] = [m for m in (
                        VALUE_DEFAULT if "value" in b.lower()
                        else NON_VALUE_DEFAULT
                    ) if m in main_df.columns]
                    if b not in lo:
                        lo.append(b)   # append original name
                for b in neb:
                    d = f"EB{b}"
                    lr[d] = d
                    le[b] = [m for m in EB_DEFAULT if m in eb_df.columns]
                    if d not in lo:
                        lo.append(d)
                # Detect removed schemes BEFORE saving col_order so we
                # can strip them from lo (they're not in current data).
                _rm_main = [
                    b for b in lr
                    if b not in main_blocks
                    and not b.startswith("EB")
                    and b not in nmb
                ]
                _rm_eb = [
                    b[2:] for b in lr
                    if b.startswith("EB")
                    and b[2:] not in eb_blocks_raw
                    and b[2:] not in neb
                ]
                # Remove absent schemes from col_order so they don't
                # appear in the ordering table or Excel output.
                _removed_origs = set(_rm_main) | {f"EB{b}" for b in _rm_eb}
                lo = [b for b in lo if b not in _removed_origs]
                # CRITICAL: also purge removed schemes from rename_map and
                # the metric maps. Previously they were only stripped from
                # col_order, so stale/zombie keys (including display-name
                # keys left by older buggy configs) persisted in rename_map
                # forever — reappearing as 'not applicable' every month and
                # accumulating. Purging here makes the config self-heal:
                # after one clean generate, the saved config is normalised.
                for _rk in _rm_main:
                    lr.pop(_rk, None)
                    lm.pop(_rk, None)
                for _rb in _rm_eb:
                    lr.pop(f"EB{_rb}", None)
                    le.pop(_rb, None)

                st.session_state.update({
                    "rename_map": lr, "main_metric_map": lm,
                    "eb_metric_map": le, "col_order": lo,
                    "col_order_buf": list(lo), "config_choice_made": True
                })
                # CRITICAL: clear data_editor session keys so they
                # reinitialise from the loaded config on next render.
                for _k in list(st.session_state.keys()):
                    if _k.startswith(("rename_editor", "main_metric_editor",
                                      "eb_metric_editor", "main_metric_working",
                                      "eb_metric_working")):
                        del st.session_state[_k]
                st.session_state.pop("col_sortable", None)
                # Store changes so they can be surfaced to the user
                _nn = nmb + [f"EB{b}" for b in neb]
                st.session_state["_new_schemes"]  = _nn
                st.session_state["_removed_main"] = _rm_main
                st.session_state["_removed_eb"]   = _rm_eb
                # Set of new originals — used to flag NEW rows in the editors.
                st.session_state["_new_set"] = set(_nn)
                # If new schemes were found, walk the full manual flow (Step 1)
                # so the user reviews rename / metrics / ordering with previous
                # values pre-filled and new schemes flagged. Routing through
                # Step 1 also rebuilds rename_map clean (original-keyed),
                # which self-heals any inherited corruption.
                # If nothing changed, skip straight to Generate.
                st.session_state.step = 1 if _nn else 4
            else:
                # Manual config — no saved config to compare against
                st.session_state.step = 1
                st.session_state.config_choice_made = True
                for _ck in ["_new_schemes","_removed_main","_removed_eb","_new_set"]:
                    st.session_state.pop(_ck, None)
        st.rerun()

    st.stop()

else:
    source = st.session_state.get("config_source", "Manual configuration")
    st.markdown(f"""
        <div style="background:#EEF2FF;border:2px solid #c7d2fe;border-radius:10px;
            padding:12px 18px;margin-bottom:12px;">
            <div style="display:flex;align-items:center;gap:10px;">
                <div style="width:8px;height:8px;border-radius:50%;background:#4f6ef7;"></div>
                <div>
                    <div style="font-size:10px;color:#4f6ef7;letter-spacing:1px;
                        font-weight:600;">CONFIG SOURCE</div>
                    <div style="font-size:14px;font-weight:700;color:#1a1a1a;">{source}</div>
                </div>
            </div>
        </div>
    """, unsafe_allow_html=True)
    if st.button(" Change Configuration", key="change_config"):
        for k in ["config_choice_made", "config_source", "step", "rename_map",
                  "main_metric_map", "eb_metric_map", "col_order", "col_order_buf",
                  "_new_schemes", "_removed_main", "_removed_eb", "_new_set"]:
            st.session_state.pop(k, None)
        st.rerun()

# ── Scheme-changes banner (shown above the steps when a config was loaded) ──
_banner_new  = st.session_state.get("_new_schemes", [])
_banner_rm_m = st.session_state.get("_removed_main", [])
_banner_rm_e = st.session_state.get("_removed_eb", [])
_banner_rn   = st.session_state.get("rename_map", {})
_banner_rmd  = (
    [_banner_rn.get(b, b) for b in _banner_rm_m] +
    [_banner_rn.get(f"EB{b}", f"EB{b}") for b in _banner_rm_e]
)
if _banner_new or _banner_rmd:
    _bnc = len(_banner_new); _brc = len(_banner_rmd)
    _brows = ""
    if _banner_new:
        _bnn = ", ".join(_banner_new[:8]) + (f" +{_bnc-8} more" if _bnc > 8 else "")
        _brows += (
            f'<div style="padding:10px 0;border-bottom:1px solid #E5E7EB;">'
            f'<div style="font-size:12px;font-weight:700;color:#1D4ED8;'
            f'margin-bottom:2px;">{_bnc} new scheme{"s" if _bnc>1 else ""} this month</div>'
            f'<div style="font-size:11px;color:#374151;">{_bnn}</div>'
            f'<div style="font-size:10px;color:#6B7280;margin-top:3px;">'
            f'Flagged <b>NEW</b> and grouped at the top in Rename and Metrics, '
            f'and placed at the end of the column order — review and adjust below.'
            f'</div></div>'
        )
    if _banner_rmd:
        _brn = ", ".join(_banner_rmd[:8]) + (f" +{_brc-8} more" if _brc > 8 else "")
        _brows += (
            f'<div style="padding:10px 0;">'
            f'<div style="font-size:12px;font-weight:700;color:#374151;'
            f'margin-bottom:2px;">{_brc} scheme{"s" if _brc>1 else ""} '
            f'not applicable this month</div>'
            f'<div style="font-size:11px;color:#374151;">{_brn}</div>'
            f'<div style="font-size:10px;color:#6B7280;margin-top:3px;">'
            f'Present in last month\'s config but absent from current data — '
            f'dropped automatically.</div></div>'
        )
    st.markdown(
        f'<div style="background:#ffffff;border:2px solid #E5E7EB;'
        f'border-radius:12px;padding:14px 20px;margin-bottom:14px;">'
        f'<div style="font-size:10px;font-weight:700;color:#6B7280;'
        f'letter-spacing:1.5px;text-transform:uppercase;margin-bottom:6px;">'
        f'SCHEME CHANGES FROM LAST CONFIG</div>{_brows}</div>',
        unsafe_allow_html=True
    )

st.markdown("---")

# =====================================================
# STEP 1 — RENAME
# =====================================================
render_stepper(st.session_state.step)
step_badge(1, "Rename Column Headers",
           active=st.session_state.step == 1, done=st.session_state.step > 1)

if st.session_state.step >= 1:
    if "rename_map" not in st.session_state:
        st.session_state.rename_map = {b: b for b in all_blocks}

    with st.expander(" Rename Headers", expanded=st.session_state.step == 1):
        st.markdown("""
            <div style="font-size:12px;color:#888;margin-bottom:12px;
                padding:10px 14px;background:#F4F2EE;border-radius:8px;
                border:1px solid #e0ddd6;">
                 Edit the <strong>Display Name</strong> column.
                Leave unchanged to keep original. These appear as column headers in the Excel output.
            </div>
        """, unsafe_allow_html=True)
        # Group new schemes at the top and flag them with a NEW marker so
        # they're easy to find among all blocks. Marker column only appears
        # when there actually are new schemes (clean manual config = no column).
        _new_set_s1 = st.session_state.get("_new_set", set())
        _ordered_blocks = (
            [b for b in all_blocks if b in _new_set_s1] +
            [b for b in all_blocks if b not in _new_set_s1]
        )
        if _new_set_s1:
            rename_df = pd.DataFrame({
                "New": ["NEW" if b in _new_set_s1 else "" for b in _ordered_blocks],
                "Original Name": _ordered_blocks,
                "Display Name":  [st.session_state.rename_map.get(b, b) for b in _ordered_blocks]
            })
            _rename_disabled = ["New", "Original Name"]
            _rename_colcfg = {
                "New": st.column_config.TextColumn(
                    "New", help="Schemes new this month (not in last config).",
                    width="small", disabled=True),
                "Original Name": st.column_config.TextColumn(
                    "Original Name",
                    help="SAP block name — read only. Edit Display Name to rename.",
                    width="medium", disabled=True),
                "Display Name": st.column_config.TextColumn(
                    "Display Name",
                    help=" Edit this column — appears as header in Excel output.",
                    width="medium"),
            }
        else:
            rename_df = pd.DataFrame({
                "Original Name": _ordered_blocks,
                "Display Name":  [st.session_state.rename_map.get(b, b) for b in _ordered_blocks]
            })
            _rename_disabled = ["Original Name"]
            _rename_colcfg = {
                "Original Name": st.column_config.TextColumn(
                    "Original Name",
                    help="SAP block name — read only. Edit Display Name to rename.",
                    width="medium", disabled=True),
                "Display Name": st.column_config.TextColumn(
                    "Display Name",
                    help=" Edit this column — appears as header in Excel output.",
                    width="medium"),
            }
        # FIX: Keep "Original Name" as a regular disabled column (not the index)
        # so users edit Display Name, not Original Name.
        edited_rename = st.data_editor(
            rename_df,
            width        = "stretch",
            key          = "rename_editor",
            hide_index   = True,
            disabled     = _rename_disabled,
            column_config = _rename_colcfg,
        )

        # ── Live duplicate / reserved-name detection ───────────────────
        # Build a preview of the proposed map from current editor state so
        # we can block the user BEFORE they click Confirm, not after.
        _live_proposed = {}
        for _, _row in edited_rename.iterrows():
            _lo  = str(_row["Original Name"]).strip()
            _lv  = str(_row["Display Name"]).strip()
            _live_proposed[_lo] = _lv if _lv else _lo

        _live_disp_vals  = list(_live_proposed.values())
        _live_dupe_map   = {}
        for _lo, _ld in _live_proposed.items():
            if _live_disp_vals.count(_ld) > 1:
                _live_dupe_map.setdefault(_ld, []).append(_lo)

        _live_base_coll   = sorted(set(v for v in _live_proposed.values()
                                       if v in BASE_COLUMNS))
        _live_metric_coll = sorted(set(v for v in _live_proposed.values()
                                       if v in FINAL_METRIC_ORDER))

        _has_live_error = bool(_live_dupe_map or _live_base_coll or _live_metric_coll)

        if _live_dupe_map:
            _dupe_items = " · ".join(
                f'<strong>{_ld}</strong> ← {", ".join(_lo_list)}'
                for _ld, _lo_list in _live_dupe_map.items()
            )
            st.markdown(
                f'<div style="background:#FFFBEB;border:2px solid #F59E0B;'
                f'border-radius:10px;padding:14px 18px;margin:10px 0;">'
                f'<div style="font-size:13px;font-weight:700;color:#92400E;'
                f'margin-bottom:6px;"> Duplicate display names — please rename</div>'
                f'<div style="font-size:12px;color:#78350F;line-height:1.7;">'
                f'Each block must have a unique Display Name. '
                f'The following name(s) are shared by more than one block — '
                f'rename one of each before confirming:<br>{_dupe_items}'
                f'</div></div>',
                unsafe_allow_html=True
            )

        if _live_base_coll or _live_metric_coll:
            _res_parts = []
            if _live_base_coll:
                _res_parts.append(
                    f'<strong>{", ".join(_live_base_coll)}</strong> — system identifier column'
                    f'{"s" if len(_live_base_coll) > 1 else ""}')
            if _live_metric_coll:
                _res_parts.append(
                    f'<strong>{", ".join(_live_metric_coll)}</strong> — metric column name'
                    f'{"s" if len(_live_metric_coll) > 1 else ""}')
            st.markdown(
                f'<div style="background:#FEF2F2;border:2px solid #E74C3C;'
                f'border-radius:10px;padding:14px 18px;margin:10px 0;">'
                f'<div style="font-size:13px;font-weight:700;color:#B91C1C;'
                f'margin-bottom:6px;"> Reserved names cannot be used</div>'
                f'<div style="font-size:12px;color:#7F1D1D;line-height:1.7;">'
                + "<br>".join(_res_parts) +
                f'<br>Please choose a different display name.</div></div>',
                unsafe_allow_html=True
            )

        # ── Blank-cell notification (shown when _rename_pending is set) ──
        # When pending, hide "Confirm Names" and show the two-button prompt.
        if st.session_state.get("_rename_pending"):
            _bl = st.session_state.get("_rename_blanks", [])
            st.markdown(
                f'<div style="background:#FFFBEB;border:2px solid #F59E0B;'
                f'border-radius:10px;padding:14px 18px;margin:12px 0;">'
                f'<div style="font-size:13px;font-weight:700;color:#92400E;'
                f'margin-bottom:6px;"> {len(_bl)} cell(s) left blank</div>'
                f'<div style="font-size:12px;color:#78350F;">'
                f'These blocks will use their original SAP name as the Display '
                f'Name: <strong>{", ".join(_bl)}</strong>.<br>'
                f'Proceed with the defaults, or go back and fill them in.'
                f'</div></div>',
                unsafe_allow_html=True
            )
            _pb1, _pb2, _ = st.columns([1.4, 1.4, 4])
            with _pb1:
                if st.button("Proceed with defaults ->",
                             key="confirm_blank_defaults",
                             use_container_width=True):
                    st.session_state.rename_map = st.session_state.pop("_rename_pending")
                    st.session_state.pop("_rename_blanks", None)
                    st.session_state.step = max(st.session_state.step, 2)
                    st.rerun()
            with _pb2:
                if st.button("Go back & edit",
                             key="cancel_blank_defaults",
                             use_container_width=True):
                    st.session_state.pop("_rename_pending", None)
                    st.session_state.pop("_rename_blanks",  None)
                    st.rerun()

        else:
            # Only show Confirm Names when there are no live errors
            # and the pending-defaults prompt is NOT showing.
            if not _has_live_error:
                if st.button("Confirm Names ->", key="confirm_rename"):
                    # Build proposed rename map from editor values.
                    # Track which cells were left blank (default to original name).
                    proposed = {}
                    _blank_origs = []
                    for _, row in edited_rename.iterrows():
                        orig = str(row["Original Name"]).strip()
                        val  = str(row["Display Name"]).strip()
                        if not val:
                            _blank_origs.append(orig)
                            val = orig          # default to original SAP name
                        proposed[orig] = val

                    if _blank_origs:
                        # Blank cells are allowed (they default to the original name),
                        # but notify the user explicitly and require one confirmation
                        # so a blank is never applied silently.
                        st.session_state["_rename_pending"] = proposed
                        st.session_state["_rename_blanks"]  = _blank_origs
                        st.rerun()
                    else:
                        st.session_state.rename_map = proposed
                        st.session_state.pop("_rename_pending", None)
                        st.session_state.pop("_rename_blanks",  None)
                        st.session_state.step = max(st.session_state.step, 2)
                        st.rerun()

st.markdown("---")

# =====================================================
# =====================================================
# STEP 2 — METRIC SELECTION
# =====================================================
step_badge(2, "Select Metrics",
           active=st.session_state.step == 2, done=st.session_state.step > 2)

if st.session_state.step >= 2:

    # Load rename_map from session state — set in Step 1
    rename_map = st.session_state.get("rename_map", {})

    # ── Initialise working dataframes ────────────────────────────────────
    main_disp_to_origs = {}
    for b in main_blocks:
        main_disp_to_origs.setdefault(rename_map.get(b, b), []).append(b)

    eb_disp_to_origs = {}
    for i, disp in enumerate(eb_blocks_disp):
        final_disp = rename_map.get(disp, disp)
        eb_disp_to_origs.setdefault(final_disp, []).append(eb_blocks_raw[i])

    # Group new schemes' rows at the top so they're easy to find/adjust.
    _new_set_s2 = st.session_state.get("_new_set", set())
    def _reorder_new_first(d2o, is_new_fn):
        _nk = [k for k, origs in d2o.items() if any(is_new_fn(o) for o in origs)]
        _ok = [k for k in d2o if k not in _nk]
        return {k: d2o[k] for k in (_nk + _ok)}, set(_nk)
    main_disp_to_origs, _new_disp_main = _reorder_new_first(
        main_disp_to_origs, lambda o: o in _new_set_s2)
    eb_disp_to_origs, _new_disp_eb = _reorder_new_first(
        eb_disp_to_origs, lambda o: f"EB{o}" in _new_set_s2)

    _rmap_key = str(sorted(rename_map.items()))
    _main_wk  = f"main_metric_working_{hash(_rmap_key)}"
    _eb_wk    = f"eb_metric_working_{hash(_rmap_key)}"

    _main_metric_cols = [m for m in FINAL_METRIC_ORDER if m in main_df.columns]
    _eb_metric_cols   = [m for m in FINAL_METRIC_ORDER if m in eb_df.columns]

    def _init_wk(wk_key, disp_to_origs, metric_cols, saved_map,
                 value_def, non_value_def):
        """Initialise per-scheme metric DataFrame with correct defaults."""
        df = pd.DataFrame(False,
            index=list(disp_to_origs.keys()),
            columns=metric_cols)
        for disp, origs in disp_to_origs.items():
            matched = next((o for o in origs if o in saved_map), None)
            if matched:
                for m in saved_map[matched]:
                    if m in df.columns:
                        df.loc[disp, m] = True
            else:
                orig = origs[0]
                # VALUE and EB schemes → GSR(Q) as first metric
                # All other schemes   → Invoiced Quantity(Q) as first metric
                is_value_or_eb = ("value" in orig.lower() or
                                  "eb" in orig.upper()[:3])
                for m in (value_def if is_value_or_eb else non_value_def):
                    if m in df.columns:
                        df.loc[disp, m] = True
        return df

    if _main_wk not in st.session_state:
        st.session_state[_main_wk] = _init_wk(
            _main_wk, main_disp_to_origs, _main_metric_cols,
            st.session_state.get("main_metric_map", {}),
            VALUE_DEFAULT, NON_VALUE_DEFAULT
        )
    if _eb_wk not in st.session_state:
        st.session_state[_eb_wk] = _init_wk(
            _eb_wk, eb_disp_to_origs, _eb_metric_cols,
            st.session_state.get("eb_metric_map", {}),
            EB_DEFAULT, EB_DEFAULT
        )

    with st.expander(" Metric Selection",
                     expanded=st.session_state.step == 2):

        # ── Tabs: Main vs EB ─────────────────────────────────────────────
        _tab_m, _tab_eb = st.tabs([
            f" Main Schemes  ({len(main_disp_to_origs)})",
            f" EB Blocks  ({len(eb_disp_to_origs)})"
        ])

        # Short labels for header — prevent multi-line wrapping
        _METRIC_SHORT = {
            "GSR (Q)":              "GSR(Q)",
            "Invoiced Quantity(Q)": "Inv.Qty",
            "Achievement % (Q)":   "Ach%",
            "GSR (B)":              "GSR(B)",
            "Rebate Rate":          "Rate",
            "Clear Cut CN":         "CC-CN",
            "Short Fall":           "S.Fall",
            "Short Fall %":         "SF%",
            "Condonation Amount":   "Cond",
            "Total Rebate":         "T.Reb",
        }

        def _metric_tab(disp_to_origs, metric_cols, wk_key, kp, default_note,
                        new_disp=None):
            _TOGGLE = "[ Select / Deselect Column ]"
            new_disp = new_disp or set()

            st.caption(
                f"Default: {default_note}. "
                "First row: tick to select/deselect entire column."
            )
            if new_disp:
                _ndl = ", ".join(list(new_disp)[:8]) + (
                    f" +{len(new_disp)-8} more" if len(new_disp) > 8 else "")
                st.markdown(
                    '<div style="background:#EFF6FF;border:1px solid #93C5FD;'
                    'border-radius:6px;padding:4px 10px;font-size:10px;'
                    'font-weight:600;color:#1D4ED8;margin-bottom:6px;">'
                    f'NEW this month (listed first): {_ndl}. Defaults applied — '
                    'adjust if needed.</div>',
                    unsafe_allow_html=True
                )

            # Store pre-edit snapshot to detect toggle row changes
            _pre_key = f"{kp}_pre_{hash(_rmap_key)}"
            if _pre_key not in st.session_state:
                st.session_state[_pre_key] = {}

            # Build df: toggle row on top
            _toggle_vals = {m: bool(st.session_state[wk_key][m].all())
                           for m in metric_cols}
            _toggle_df = pd.DataFrame([_toggle_vals], index=[_TOGGLE])
            _full_df   = pd.concat([_toggle_df, st.session_state[wk_key]])

            # Column config — all columns explicitly editable checkboxes
            _col_cfg = {
                m: st.column_config.CheckboxColumn(
                    label=m,
                    default=False,
                    width="small"
                )
                for m in metric_cols
            }

            # Subtle styled strip to visually mark the toggle row
            st.markdown(
                '<div style="background:#EFF6FF;border:1px solid #93C5FD;'
                'border-radius:6px;padding:3px 10px 3px 10px;'
                'font-size:10px;font-weight:600;color:#1D4ED8;'
                'letter-spacing:0.3px;margin-bottom:2px;">'
                ' &#9656; First row — click any checkbox to select or deselect that entire column'
                '</div>',
                unsafe_allow_html=True
            )
            _edited = st.data_editor(
                _full_df,
                column_config=_col_cfg,
                hide_index=False,
                use_container_width=True,
                num_rows="fixed",
                disabled=[],   # all columns editable
                key=f"{kp}_editor_{hash(_rmap_key)}"
            )

            # Detect toggle row change by comparing to pre-edit snapshot
            _pre = st.session_state[_pre_key]
            _toggle_changed = False
            for m in metric_cols:
                _now_toggle = bool(_edited.loc[_TOGGLE, m])
                _was_toggle = _pre.get(m, _toggle_vals[m])
                if _now_toggle != _was_toggle:
                    # Toggle changed — propagate to ALL scheme rows
                    _edited.loc[_edited.index != _TOGGLE, m] = _now_toggle
                    _toggle_changed = True

            # Save snapshot for next render
            st.session_state[_pre_key] = {
                m: bool(_edited.loc[_TOGGLE, m]) for m in metric_cols
            }

            # Save scheme rows only (not toggle row) to working state
            st.session_state[wk_key] = _edited.loc[_edited.index != _TOGGLE].copy()

            # Force editor to rebuild immediately so propagated values show at once
            if _toggle_changed:
                _editor_key = f"{kp}_editor_{hash(_rmap_key)}"
                if _editor_key in st.session_state:
                    del st.session_state[_editor_key]
                st.rerun()


        # Render tabs ────────────────────────────────────────────────

        # Render tabs ────────────────────────────────────────────────

        # Render tabs ────────────────────────────────────────────────
        with _tab_m:
            _metric_tab(
                main_disp_to_origs, _main_metric_cols, _main_wk, "main",
                "Invoiced Quantity(Q) for most schemes; "
                "GSR(Q) for Value schemes",
                new_disp=_new_disp_main
            )

        with _tab_eb:
            _metric_tab(
                eb_disp_to_origs, _eb_metric_cols, _eb_wk, "eb",
                "GSR(Q) for all EB blocks",
                new_disp=_new_disp_eb
            )

        # ── Dropped schemes warning ──────────────────────────────────────
        _drop_m  = [d for d in st.session_state[_main_wk].index
                    if not st.session_state[_main_wk].loc[d].any()]
        _drop_eb = [d for d in st.session_state[_eb_wk].index
                    if not st.session_state[_eb_wk].loc[d].any()]
        if _drop_m or _drop_eb:
            st.warning(
                f"Warning: {len(_drop_m + _drop_eb)} scheme(s) have no metrics "
                "selected and will be excluded from the output: "
                + ", ".join(f"**{d}**" for d in _drop_m + _drop_eb)
            )

        # ── Confirm ──────────────────────────────────────────────────────
        if st.button("Confirm Metrics ->", key="confirm_metrics"):
            _mm, _em = {}, {}
            for disp, origs in main_disp_to_origs.items():
                if disp in st.session_state[_main_wk].index:
                    sel = st.session_state[_main_wk].columns[
                        st.session_state[_main_wk].loc[disp]
                    ].tolist()
                    for orig in origs:
                        _mm[orig] = sel
            for disp, origs in eb_disp_to_origs.items():
                if disp in st.session_state[_eb_wk].index:
                    sel = st.session_state[_eb_wk].columns[
                        st.session_state[_eb_wk].loc[disp]
                    ].tolist()
                    for orig in origs:
                        _em[orig] = sel
            st.session_state.main_metric_map = _mm
            st.session_state.eb_metric_map   = _em
            st.session_state.step = max(st.session_state.step, 3)
            st.rerun()

st.markdown("---")

# =====================================================

# ── Step 3 order fragment — isolated so each drag reruns ONLY this ──
# section, not Steps 1/2 or data loading (which avoids the OOM crash
# that occurred with 100+ schemes under full-page drag reruns).
@st.fragment
def _render_order_fragment():
    st.caption(
        "Drag the blocks to set the left-to-right column order in the Excel "
        "output. New schemes are tagged NEW and sit at the end — drag them "
        "into position. Click Confirm Order when done."
    )

    _sort_css = """
        .sortable-item {
            background-color: #4B5563 !important;
            color: #ffffff !important;
            border-radius: 6px !important;
            padding: 5px 12px !important;
            font-size: 12px !important;
            font-weight: 500 !important;
            border: none !important;
            box-shadow: none !important;
        }
        .sortable-component { background-color: transparent !important; gap: 6px !important; }
    """

    # Sanitised inputs: drop any non-string entries so the drag widget
    # never receives None (the cause of the old NULL JSON-tree artifact).
    _safe_buf = [o for o in st.session_state.col_order_buf
                 if isinstance(o, str) and o]
    _safe_rn  = {k: v for k, v in rename_map.items()
                 if isinstance(k, str) and isinstance(v, str)}
    _disp_buf = [d for d in list(dict.fromkeys(
        _safe_rn.get(o, o) for o in _safe_buf
    )) if isinstance(d, str) and d]
    _rev3 = {}
    for _o in _safe_buf:
        _d = _safe_rn.get(_o, _o)
        _rev3.setdefault(_d, []).append(_o)

    # New-this-month display names — tagged in the drag pills.
    _new_set_s3 = st.session_state.get("_new_set", set())
    _new_disp_s3 = {_safe_rn.get(o, o) for o in _safe_buf if o in _new_set_s3}

    # Pills: append a NEW tag to new schemes (per-pill colour isn't
    # supported by the drag component, so the tag is the reliable marker).
    _NEW_TAG = "   ·  NEW"
    def _to_pill(_d):
        return f"{_d}{_NEW_TAG}" if _d in _new_disp_s3 else _d
    _pills        = [_to_pill(_d) for _d in _disp_buf]
    _DRAG_THRESHOLD = 150  # fragment isolates reruns; position editor only for extreme counts

    if len(_disp_buf) > _DRAG_THRESHOLD:
        # ── Position-number editor ─────────────────────────────────
        # sort_items serialises all N pills through the iframe bridge
        # on every drag rerun AND creates N DOM nodes in the browser.
        # At 100+ schemes this exhausts both server RAM and browser
        # JavaScript heap, crashing the WebSocket connection.
        # A plain data_editor has no iframe overhead and handles any
        # scheme count without memory pressure.
        st.markdown(
            f'<div style="background:#EFF6FF;border:1px solid #93C5FD;'
            f'border-radius:8px;padding:10px 14px;margin-bottom:10px;'
            f'font-size:12px;color:#1D4ED8;">'
            f'<strong>{len(_disp_buf)} blocks detected</strong> — using '
            f'Position Editor (shown above {_DRAG_THRESHOLD} blocks). '
            f'blocks). Type the desired position number next to any block, '
            f'then click <strong>Apply Order</strong>.</div>',
            unsafe_allow_html=True
        )
        _pos_key = f"_pos_df_{st.session_state.get('_sort_version', 0)}"
        if _pos_key not in st.session_state:
            st.session_state[_pos_key] = pd.DataFrame({
                "Position": list(range(1, len(_disp_buf) + 1)),
                "Block":    _disp_buf,
            })
        _edited_pos = st.data_editor(
            st.session_state[_pos_key],
            column_config={
                "Position": st.column_config.NumberColumn(
                    "Position", min_value=1,
                    max_value=len(_disp_buf), step=1, width="small"),
                "Block": st.column_config.TextColumn(
                    "Block", disabled=True),
            },
            hide_index=True, use_container_width=True,
            num_rows="fixed",
            key=f"pos_editor_w_{st.session_state.get('_sort_version', 0)}"
        )
        _pa, _ = st.columns([1, 4])
        with _pa:
            if st.button("Apply Order", key="apply_pos_order",
                         use_container_width=True):
                _sorted_pos = _edited_pos.sort_values(
                    "Position", kind="stable").reset_index(drop=True)
                _new_order_d = _sorted_pos["Block"].tolist()
                _new_orig, _seen_pos = [], set()
                for _dd in _new_order_d:
                    for _oo in _rev3.get(_dd, [_dd]):
                        if _oo not in _seen_pos:
                            _new_orig.append(_oo)
                            _seen_pos.add(_oo)
                for _oo in _safe_buf:
                    if _oo not in _seen_pos:
                        _new_orig.append(_oo)
                st.session_state.col_order_buf = _new_orig
                st.session_state[_pos_key] = pd.DataFrame({
                    "Position": list(range(1, len(_new_orig) + 1)),
                    "Block": [_safe_rn.get(o, o) for o in _new_orig
                              if isinstance(o, str) and o]
                })
                st.session_state["_sort_version"] = (
                    st.session_state.get("_sort_version", 0) + 1
                )
                st.rerun()

    else:
        # ── Drag-and-drop (sort_items) — safe for ≤50 schemes ─────
        _pill_to_disp = {_to_pill(_d): _d for _d in _disp_buf}
        _sort_key = f"col_sortable_{st.session_state.get('_sort_version', 0)}"

        try:
            _dragged_pills = sort_items(
                _pills, direction="horizontal",
                key=_sort_key, custom_style=_sort_css
            )
        except TypeError:
            _dragged_pills = sort_items(
                _pills, direction="horizontal", key=_sort_key
            )

        if _dragged_pills:
            _dragged = [_pill_to_disp.get(_p, _p) for _p in _dragged_pills]
            _new_orig, _seen = [], set()
            for _d in _dragged:
                for _o in _rev3.get(_d, [_d]):
                    if _o not in _seen:
                        _new_orig.append(_o)
                        _seen.add(_o)
            for _o in _safe_buf:
                if _o not in _seen:
                    _new_orig.append(_o)
            st.session_state.col_order_buf = _new_orig
            st.session_state.pop("_s3_rr_count", None)
        else:
            # First render: allow the iframe a few reruns to initialise.
            _s3_rc = st.session_state.get("_s3_rr_count", 0)
            st.session_state.pop(_sort_key, None)
            if _s3_rc < 3:
                st.session_state["_s3_rr_count"] = _s3_rc + 1
                st.rerun()
            else:
                st.session_state.pop("_s3_rr_count", None)

    # Preview: show display names with position numbers.
    # Built from the LATEST col_order_buf (updated by the drag handler
    # just above) — NOT the stale _safe_buf captured at render start —
    # so the order reflects the drag immediately, in the same run.
    _preview_src = [o for o in st.session_state.col_order_buf
                    if isinstance(o, str) and o]
    _preview_disp = [d for d in list(dict.fromkeys(
        _safe_rn.get(o, o) for o in _preview_src
    )) if isinstance(d, str) and d]
    if _preview_disp:
        _cpr = 6
        _rows_html = ""
        for _ri in range(0, len(_preview_disp), _cpr):
            _chunk = _preview_disp[_ri:_ri + _cpr]
            _cells = "".join([
                f'<td style="border:1px solid #E5E7EB;padding:5px 8px;'
                f'font-size:11px;color:#374151;">'
                f'<span style="font-size:10px;font-weight:700;color:#374151;'
                f'margin-right:5px;">{_ri+_i+1}.</span>{b}</td>'
                for _i, b in enumerate(_chunk)
            ] + ['<td style="border:1px solid #E5E7EB;"></td>'] * (_cpr - len(_chunk)))
            _rows_html += f'<tr>{_cells}</tr>'
        st.markdown(
            f'<p style="font-size:10px;font-weight:700;color:#6B7280;'
            f'letter-spacing:1px;text-transform:uppercase;'
            f'margin:10px 0 4px 0;">'
            f'Current Order — {len(_preview_disp)} blocks</p>'
            f'<table style="width:100%;border-collapse:collapse;'
            f'table-layout:fixed;">{_rows_html}</table>',
            unsafe_allow_html=True
        )

    st.markdown("<div style='margin-top:12px;'></div>", unsafe_allow_html=True)
    _oc1, _oc2 = st.columns([1, 5])
    with _oc1:
        if st.button("Confirm Order ->", key="confirm_order"):
            st.session_state.col_order = list(st.session_state.col_order_buf)
            st.session_state.step = max(st.session_state.step, 4)
            st.rerun()
    with _oc2:
        if st.button("Reset to Default Order", key="reset_order"):
            _reset = _default_block_order(st.session_state.get("_s3_all_blocks", []))
            st.session_state.col_order     = _reset
            st.session_state.col_order_buf = list(_reset)
            # Bump key version so sort_items treats this as a new
            # component instance and uses the reset order instead
            # of replaying its cached drag state.
            st.session_state["_sort_version"] = (
                st.session_state.get("_sort_version", 0) + 1
            )
            st.rerun()

# STEP 3 — ORDERING
# =====================================================
step_badge(3, "Order Column Blocks",
           active=st.session_state.step == 3, done=st.session_state.step > 3)

if st.session_state.step >= 3:
    rename_map = st.session_state.rename_map
    # Store all_blocks so the fragment can access it without capturing
    # outer scope variables (fragments re-run independently of parent).
    st.session_state["_s3_all_blocks"] = all_blocks
    # col_order stores ORIGINAL names — stable across renames.
    # If not yet initialised, build default order using original names.
    if "col_order" not in st.session_state:
        _ordered = _default_block_order(all_blocks)
        st.session_state.col_order     = _ordered
        st.session_state.col_order_buf = list(_ordered)
    else:
        # Deduplicate in case of accumulated duplicates
        st.session_state.col_order = list(dict.fromkeys(st.session_state.col_order))
        st.session_state.col_order_buf = list(dict.fromkeys(
            st.session_state.get("col_order_buf",
                                 st.session_state.col_order)))

    # Strip schemes that are absent from this month's data.
    # This runs on every rerun to catch stale session state from
    # previous loads where the filter hadn't been applied yet.
    _s3_removed = (
        set(st.session_state.get("_removed_main", [])) |
        {f"EB{b}" for b in st.session_state.get("_removed_eb", [])}
    )
    if _s3_removed:
        st.session_state.col_order = [
            b for b in st.session_state.col_order
            if b not in _s3_removed
        ]
        st.session_state.col_order_buf = [
            b for b in st.session_state.col_order_buf
            if b not in _s3_removed
        ]

    with st.expander("Reorder Columns", expanded=st.session_state.step == 3):
        _render_order_fragment()

st.markdown("---")

# =====================================================
# STEP 4 — GENERATE
# =====================================================
step_badge(4, "Generate Output",
           active=st.session_state.step >= 4, done=False)

if st.session_state.step >= 4:

    # (Scheme-changes review now happens via the banner above Step 1 and
    #  the unified Step 1/2/3 flow — the old new-scheme wizard was removed.)

    # ── Config summary ─────────────────────────────────────────────────
    _renames    = {k: v for k, v in st.session_state.rename_map.items() if k != v}
    _main_count = sum(len(v) for v in st.session_state.main_metric_map.values())
    _eb_count   = sum(len(v) for v in st.session_state.eb_metric_map.values())
    _co_disp = list(dict.fromkeys(
        st.session_state.rename_map.get(b, b)
        for b in st.session_state.col_order
    ))
    _order_prev = " → ".join(
        f'<span style="background:#1a1a1a;color:#fff;padding:2px 8px;'
        f'border-radius:4px;font-size:10px;font-weight:700;">{b}</span>'
        for b in _co_disp[:5]
    ) + (f' <span style="color:#9CA3AF;font-size:11px;">+{len(_co_disp)-5} more</span>'
         if len(_co_disp) > 5 else "")

    st.markdown(f"""
        <div style="background:#ffffff;border:2px solid #E5E7EB;border-radius:14px;
            padding:22px 26px;margin-bottom:20px;
            box-shadow:0 1px 4px rgba(0,0,0,0.05);">
            <div style="font-size:11px;font-weight:700;color:#6B7280;
                letter-spacing:1.5px;text-transform:uppercase;margin-bottom:14px;">
                 CONFIGURATION SUMMARY
            </div>
            <div style="display:grid;grid-template-columns:1fr 1fr 1fr;gap:16px;margin-bottom:16px;">
                <div style="background:#F9FAFB;border-radius:10px;padding:14px 16px;
                    border:1px solid #E5E7EB;">
                    <div style="font-size:10px;color:#6B7280;font-weight:700;
                        letter-spacing:1px;text-transform:uppercase;margin-bottom:4px;">
                        RENAMED BLOCKS
                    </div>
                    <div style="font-size:22px;font-weight:800;color:#111827;">
                        {len(_renames)}
                    </div>
                    <div style="font-size:11px;color:#9CA3AF;margin-top:2px;">
                        of {len(st.session_state.rename_map)} total blocks
                    </div>
                </div>
                <div style="background:#F9FAFB;border-radius:10px;padding:14px 16px;
                    border:1px solid #E5E7EB;">
                    <div style="font-size:10px;color:#6B7280;font-weight:700;
                        letter-spacing:1px;text-transform:uppercase;margin-bottom:4px;">
                        MAIN METRICS
                    </div>
                    <div style="font-size:22px;font-weight:800;color:#1D4ED8;">
                        {_main_count}
                    </div>
                    <div style="font-size:11px;color:#9CA3AF;margin-top:2px;">
                        cells selected across blocks
                    </div>
                </div>
                <div style="background:#F9FAFB;border-radius:10px;padding:14px 16px;
                    border:1px solid #E5E7EB;">
                    <div style="font-size:10px;color:#6B7280;font-weight:700;
                        letter-spacing:1px;text-transform:uppercase;margin-bottom:4px;">
                        EB METRICS
                    </div>
                    <div style="font-size:22px;font-weight:800;color:#16A34A;">
                        {_eb_count}
                    </div>
                    <div style="font-size:11px;color:#9CA3AF;margin-top:2px;">
                        cells selected across EB blocks
                    </div>
                </div>
            </div>
            <div style="font-size:10px;color:#6B7280;font-weight:700;
                letter-spacing:1px;text-transform:uppercase;margin-bottom:8px;">
                COLUMN ORDER (LEFT → RIGHT)
            </div>
            <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
                {_order_prev}
            </div>
        </div>

        <div style="display:grid;grid-template-columns:1fr 1fr;gap:12px;margin-bottom:20px;">
            <div style="background:#F0FDF4;border:1px solid #BBF7D0;border-radius:10px;
                padding:14px 16px;display:flex;align-items:center;gap:12px;">
                <div style="font-size:22px;"></div>
                <div>
                    <div style="font-size:13px;font-weight:700;color:#14532D;">Full Output</div>
                    <div style="font-size:11px;color:#166534;">All selected metrics per block</div>
                </div>
            </div>
            <div style="background:#EEF2FF;border:1px solid #C7D2FE;border-radius:10px;
                padding:14px 16px;display:flex;align-items:center;gap:12px;">
                <div style="font-size:22px;"></div>
                <div>
                    <div style="font-size:13px;font-weight:700;color:#1E40AF;">CN Output</div>
                    <div style="font-size:11px;color:#3730A3;">Metrics up to Clear Cut CN only</div>
                </div>
            </div>
        </div>
    """, unsafe_allow_html=True)

    if st.button(" Generate Output", key="generate"):
        rename_map        = st.session_state.rename_map
        main_metric_map   = st.session_state.main_metric_map
        eb_metric_map     = st.session_state.eb_metric_map
        # col_order stores original names; pivot columns use display names
        final_block_order = list(dict.fromkeys(
            rename_map.get(b, b) for b in st.session_state.col_order
        ))

        # ── Data processing ────────────────────────────────────────────
        with st.status(" Processing data…", expanded=True) as ps:
            st.write(f" Processing Main File — {len(main_df):,} rows…")
            # Normalize block names so typo variants (e.g. "Vol/Comp 8" → "Vol/Comp8") merge
            _blk_norm = {b: rename_map.get(b, b) for b in main_blocks}
            main_df_norm = main_df.copy()
            main_df_norm["Component description"] = (
                main_df_norm["Component description"].astype(str).map(lambda x: _blk_norm.get(x, x))
            )
            # metric_map must be keyed by the normalized (display) names
            _main_metric_map_disp = {}
            for orig, metrics in main_metric_map.items():
                _main_metric_map_disp.setdefault(rename_map.get(orig, orig), metrics)
            main_pivot = fast_group_pivot(main_df_norm, "Component description",
                                          json.dumps(_main_metric_map_disp))
            st.write(f" Main pivot — {main_pivot.shape[0]:,} rows")

            st.write(f" Processing EB File — {len(eb_df):,} rows…")
            eb_pivot = fast_group_pivot(eb_df, "Deal Suffix",
                                        json.dumps(eb_metric_map), prefix="EB")
            st.write(f" EB pivot — {eb_pivot.shape[0]:,} rows")

            if main_pivot.empty:
                st.warning(
                    "Warning: No Main scheme blocks found in the data. "
                    "This usually means the **Component description** column "
                    "is empty for all rows. "
                    "Check the source data and re-sync or re-upload."
                )
                st.stop()

            if eb_pivot.empty:
                st.warning(
                    "Warning: No EB records found in the data. "
                    "The output will contain Main scheme columns only."
                )
            if not main_pivot.empty and not eb_pivot.empty:

                def _find_customer_col(df):
                    if ("Customer", "") in df.columns:
                        return ("Customer", "")
                    for col in df.columns:
                        if isinstance(col, tuple) and col[0] == "Customer":
                            return col
                    if "Customer" in df.columns:
                        return "Customer"
                    return None

                def _normalise_customer(series: pd.Series) -> pd.Series:
                    """
                    Normalise Customer to a consistent string for joining.

                    Handles every storage form:
                      str   "12345"   -> "12345"   (already string)
                      str   "12345.0" -> "12345"   (float stored as string)
                      int   12345     -> "12345"   (numeric in EB file)
                      float 12345.0   -> "12345"   (NaN-coerced numeric)
                      str   "CUST001" -> "CUST001"  (alphanumeric — unchanged)

                    The DB stores customer as text so DB loads are already
                    strings, but CSV / Excel uploads may differ between
                    Main (text column) and EB (numeric column).
                    """
                    return (
                        series
                        .astype(str)
                        .str.strip()
                        .str.replace(r"\.0+$", "", regex=True)
                    )

                _main_key = _find_customer_col(main_pivot)
                _eb_key   = _find_customer_col(eb_pivot)

                if _main_key is None or _eb_key is None:
                    _missing = "Main" if _main_key is None else "EB"
                    st.error(
                        f"Error: Customer column not found in {_missing} pivot. "
                        f"Check that your {_missing} file has a 'Customer' "
                        f"column with consistent non-empty values."
                    )
                    st.stop()

                try:
                    _std_key = ("Customer", "")
                    for _pv, _k in [(main_pivot, _main_key),
                                    (eb_pivot,   _eb_key)]:
                        # Normalise to consistent string — handles int/float/str
                        _pv[_std_key] = _normalise_customer(_pv[_k])
                        if _k != _std_key:
                            _pv.drop(columns=[_k], inplace=True)

                    final_df = (
                        main_pivot.set_index(_std_key)
                        .join(eb_pivot.set_index(_std_key), how="outer")
                        .reset_index()
                    )
                except Exception as _merge_err:
                    st.error(
                        f"Error: Could not merge Main and EB data: {_merge_err}. "
                        f"Check that the **Customer** column contains consistent "
                        f"values in both files."
                    )
                    st.stop()
            elif not main_pivot.empty:
                final_df = main_pivot
            else:
                final_df = eb_pivot
            st.write(f" Merged — {final_df.shape[0]:,} rows × {final_df.shape[1]} columns")

            st.write(" Applying order and renaming…")

            def to_mi(c):
                return c if isinstance(c, tuple) else (c, "")

            final_df.columns = pd.MultiIndex.from_tuples([to_mi(c) for c in final_df.columns])
            final_df.columns = pd.MultiIndex.from_tuples([
                (rename_map.get(c[0], c[0]), c[1]) if c[0] not in BASE_COLUMNS else c
                for c in final_df.columns
            ])

            # Duplicate (display, metric) columns can only occur now if a
            # loaded config still carries two blocks with the same display
            # name (e.g. an old merged config). Merging is no longer allowed —
            # summing distinct schemes (different rebate rates etc.) would be
            # wrong — so stop with a clear message instead of crashing or
            # silently combining.
            if final_df.columns.duplicated().any():
                _dup_names = sorted({
                    c[0] for c in final_df.columns[final_df.columns.duplicated(keep=False)]
                    if c[0] not in BASE_COLUMNS
                })
                ps.update(label="Duplicate column names", state="error",
                          expanded=True)
                st.error(
                    "Error: These display names are used by more than one "
                    "block: **" + ", ".join(_dup_names) + "**. "
                    "Each block must have a unique name. Click "
                    "**Change Configuration**, reconfigure manually, and give "
                    "each block a distinct Display Name in Step 1."
                )
                st.stop()
            col_list = list(final_df.columns)

            def get_pos(block):
                return [i for i, c in enumerate(col_list) if c[0] == block]

            ordered_pos = []
            for b in BASE_COLUMNS: ordered_pos += get_pos(b)
            for d in final_block_order: ordered_pos += get_pos(d)
            seen = set(ordered_pos)
            ordered_pos += [i for i in range(len(col_list)) if i not in seen]

            final_df = final_df.iloc[:, ordered_pos]
            final_df = reorder_metrics_within_blocks(final_df)
            final_df = final_df[[
                c for c in final_df.columns
                if not ((isinstance(c, tuple) and c[0] in ["Region", "Depot Code"])
                        or c in ["Region", "Depot Code"])
            ]]
            ps.update(label=" Data ready", state="complete", expanded=False)

        # ── Preview ────────────────────────────────────────────────────
        applied = list(dict.fromkeys(
            c[0] for c in final_df.columns if c[0] not in OUTPUT_BASE_COLUMNS
        ))
        st.caption(f"Output order: {' → '.join(applied[:6])}{'…' if len(applied) > 6 else ''}")
        st.dataframe(final_df, width="stretch")

        import concurrent.futures as _cf

        config_snapshot = json.dumps({
            "rename_map":      st.session_state.rename_map,
            "main_metric_map": st.session_state.main_metric_map,
            "eb_metric_map":   st.session_state.eb_metric_map,
            "col_order":       st.session_state.col_order,
        })

        # Safe defaults — download buttons always have something to reference
        next_ver          = 1
        excel_bytes_full  = b""
        excel_bytes_no_cn = b""

        # ── Excel generation — parallel ────────────────────────────────
        with st.status(" Generating Excel files…", expanded=True) as es:
            try:
                st.write(" Generating Full Output and CN Output in parallel…")
                with _cf.ThreadPoolExecutor(max_workers=2) as _pool:
                    _fut_full = _pool.submit(export_excel_fast, final_df)
                    _fut_cn   = _pool.submit(
                        export_excel_without_condonation, final_df
                    )
                    excel_bytes_full  = _fut_full.result()
                    excel_bytes_no_cn = _fut_cn.result()
                st.write(" Both Excel files ready")
                es.update(label=" Both Excel files generated!",
                          state="complete", expanded=False)
            except Exception as _gen_err:
                es.update(
                    label=f"Error: Generation failed: {_gen_err}",
                    state="error"
                )
                st.stop()   # no point uploading empty files

        # ── Upload + version save — all inside try/except ─────────────
        # IMPORTANT: get_output_versions() MUST be inside try/except.
        # If the DB call fails outside a try block, Streamlit marks any
        # open st.status widget as "aborted" and the script crashes
        # without showing a proper error message to the user.
        with st.status("☁️ Saving to Cloud Storage…", expanded=True) as ss:
            try:
                existing = get_output_versions(month, year)
                next_ver = len(existing) + 1
                op  = (f"output/{year}/{month:02d}/"
                       f"output_{month_name}_{year}_v{next_ver}.xlsx")
                opn = (f"output/{year}/{month:02d}/"
                       f"output_{month_name}_{year}_v{next_ver}"
                       f"_no_condonation.xlsx")

                st.write(" Uploading both files in parallel…")
                with _cf.ThreadPoolExecutor(max_workers=2) as _pool:
                    _fut_up_full = _pool.submit(
                        upload_bytes_to_blob,
                        excel_bytes_full, op, OUTPUT_CONTAINER
                    )
                    _fut_up_cn = _pool.submit(
                        upload_bytes_to_blob,
                        excel_bytes_no_cn, opn, OUTPUT_CONTAINER
                    )
                    _fut_up_full.result()  # blocks + re-raises thread exception
                    _fut_up_cn.result()

                st.write(" Both files saved to cloud storage")
                saved_version = register_output_version(
                    month, year, op, config_snapshot
                )
                # Persist in session state so the version card
                # survives Streamlit reruns after the status collapses
                st.session_state["_saved_version"]    = saved_version
                st.session_state["_saved_op"]         = op
                st.session_state["_saved_opn"]        = opn
                st.session_state["_saved_bytes_full"] = excel_bytes_full
                st.session_state["_saved_bytes_cn"]   = excel_bytes_no_cn
                ss.update(
                    label=f" Version {saved_version} saved!",
                    state="complete", expanded=False
                )
            except Exception as _up_err:
                ss.update(
                    label=f"Error: Upload failed: {_up_err}",
                    state="error"
                )

    # ── Download cards ─────────────────────────────────────────────
    _sv      = st.session_state.get("_saved_version")
    _dl_full = st.session_state.get("_saved_bytes_full", b"")
    _dl_cn   = st.session_state.get("_saved_bytes_cn",   b"")
    _full_kb = round(len(_dl_full) / 1024, 1) if _dl_full else 0
    _cn_kb   = round(len(_dl_cn)   / 1024, 1) if _dl_cn   else 0
    _full_sz = f"{_full_kb/1024:.1f} MB" if _full_kb > 1024 else f"{_full_kb} KB"
    _cn_sz   = f"{_cn_kb/1024:.1f} MB" if _cn_kb > 1024 else f"{_cn_kb} KB"

    if _sv:
        # ── Output saved banner ─────────────────────────────────────
        st.markdown(f"""
            <div style="background:#F0FDF4;border:2px solid #16A34A;
                border-radius:14px;padding:18px 22px;margin:16px 0 12px 0;">
                <div style="display:flex;align-items:center;gap:12px;">
                    <div style="width:42px;height:42px;border-radius:10px;
                        background:#16A34A;display:flex;align-items:center;
                        justify-content:center;font-size:20px;"></div>
                    <div>
                        <div style="font-size:11px;font-weight:700;color:#16A34A;
                            letter-spacing:1.5px;text-transform:uppercase;">
                            OUTPUT SAVED</div>
                        <div style="font-size:20px;font-weight:800;color:#14532D;">
                            Version {_sv} &nbsp;·&nbsp;
                            <span style="font-size:14px;font-weight:500;color:#166534;">
                                {month_name} {year}</span>
                        </div>
                    </div>
                </div>
            </div>
        """, unsafe_allow_html=True)

        # ── Simple download buttons ─────────────────────────────────
        if _dl_full or _dl_cn:
            st.markdown("""
                <div style="font-size:11px;font-weight:700;color:#6B7280;
                    letter-spacing:1.5px;text-transform:uppercase;
                    margin:4px 0 10px 0;"> DOWNLOAD FILES</div>
            """, unsafe_allow_html=True)
            _dc1, _dc2 = st.columns(2)
            with _dc1:
                if _dl_full:
                    if st.download_button(
                        f" Full Output  ·  {_full_sz}",
                        data=_dl_full,
                        file_name=f"output_{month_name}_{year}_v{_sv}.xlsx",
                        mime="application/vnd.openxmlformats-officedocument"
                             ".spreadsheetml.sheet",
                        key="download_full",
                        use_container_width=True
                    ):
                        st.session_state["_download_complete"] = True
                        st.rerun()
                if _dl_cn:
                    if st.download_button(
                        f" CN Output  ·  {_cn_sz}",
                        data=_dl_cn,
                        file_name=(f"output_{month_name}_{year}"
                                   f"_v{_sv}_no_condonation.xlsx"),
                        mime="application/vnd.openxmlformats-officedocument"
                             ".spreadsheetml.sheet",
                        key="download_no_cn",
                        use_container_width=True
                    ):
                        st.session_state["_download_complete"] = True
                        st.rerun()

        # ── Once either file is clicked the rerun above fires immediately,
        # so nothing below this point renders in the post-generation state. ─

    st.markdown("---")