import io
import time
from typing import Optional, Tuple

import pandas as pd
import requests
import streamlit as st

st.set_page_config(
    page_title="Geocoding Tool",
    page_icon=None,
    layout="wide",
)

# ---------- Styling ----------
st.markdown(
    """
    <style>
        .block-container {
            padding-top: 2rem;
            padding-bottom: 2rem;
            max-width: 1100px;
        }
        .app-title {
            font-size: 2rem;
            font-weight: 700;
            margin-bottom: 0.25rem;
        }
        .app-subtitle {
            color: #6b7280;
            margin-bottom: 1.5rem;
        }
        .stButton > button, .stDownloadButton > button {
            border-radius: 12px;
            padding: 0.6rem 1rem;
            font-weight: 600;
        }
        .metric-card {
            padding: 1rem 1.2rem;
            border: 1px solid #e5e7eb;
            border-radius: 16px;
            background: #ffffff;
        }
    </style>
    """,
    unsafe_allow_html=True,
)

# ---------- Helpers ----------
REQUIRED_COLUMNS = ["Adresa", "Oras", "Judet"]


def get_api_key() -> Optional[str]:
    # Preferred: Streamlit secrets
    if "GOOGLE_MAPS_API_KEY" in st.secrets:
        return st.secrets["GOOGLE_MAPS_API_KEY"]
    return None


def normalize_text(value: object) -> str:
    if pd.isna(value):
        return ""
    return str(value).strip()


def build_full_address(row: pd.Series) -> str:
    adresa = normalize_text(row["Adresa"])
    oras = normalize_text(row["Oras"])
    judet = normalize_text(row["Judet"])
    return f"{adresa}, {oras}, {judet}, Romania"


def geocode_address(address: str, api_key: str) -> Tuple[Optional[float], Optional[float], str]:
    url = "https://maps.googleapis.com/maps/api/geocode/json"
    params = {"address": address, "key": api_key}

    try:
        response = requests.get(url, params=params, timeout=30)
        response.raise_for_status()
        payload = response.json()

        status = payload.get("status", "UNKNOWN")

        if status == "OK" and payload.get("results"):
            location = payload["results"][0]["geometry"]["location"]
            return location.get("lat"), location.get("lng"), "OK"

        return None, None, status

    except requests.RequestException as exc:
        return None, None, f"REQUEST_ERROR: {exc}"


def process_dataframe(df: pd.DataFrame, api_key: str) -> pd.DataFrame:
    df = df.copy()

    for col in REQUIRED_COLUMNS:
        df[col] = df[col].apply(normalize_text)

    df["full_address"] = df.apply(build_full_address, axis=1)

    if "lat" not in df.columns:
        df["lat"] = None
    if "lng" not in df.columns:
        df["lng"] = None
    if "geocode_status" not in df.columns:
        df["geocode_status"] = None

    # Deduplicate requests to save quota and cost
    unique_addresses = df["full_address"].dropna().drop_duplicates().tolist()
    total = len(unique_addresses)

    progress_bar = st.progress(0, text="Preparing geocoding...")
    status_placeholder = st.empty()

    cache = {}

    for idx, address in enumerate(unique_addresses, start=1):
        lat, lng, status = geocode_address(address, api_key)
        cache[address] = (lat, lng, status)

        progress = idx / total if total else 1
        progress_bar.progress(progress, text=f"Processing {idx} of {total} unique addresses")
        status_placeholder.write(f"Current address: `{address}`")

        time.sleep(0.05)

    df["lat"] = df["full_address"].map(lambda x: cache.get(x, (None, None, "MISSING"))[0])
    df["lng"] = df["full_address"].map(lambda x: cache.get(x, (None, None, "MISSING"))[1])
    df["geocode_status"] = df["full_address"].map(lambda x: cache.get(x, (None, None, "MISSING"))[2])

    progress_bar.empty()
    status_placeholder.empty()

    return df


def dataframe_to_excel_bytes(df: pd.DataFrame) -> bytes:
    output = io.BytesIO()
    with pd.ExcelWriter(output, engine="openpyxl") as writer:
        df.to_excel(writer, index=False, sheet_name="Geocoded")
    output.seek(0)
    return output.getvalue()


def read_uploaded_file(uploaded_file) -> pd.DataFrame:
    name = uploaded_file.name.lower()
    if name.endswith(".csv"):
        return pd.read_csv(uploaded_file)
    return pd.read_excel(uploaded_file)


# ---------- UI ----------
st.markdown('<div class="app-title">Geocoding Tool</div>', unsafe_allow_html=True)
st.markdown(
    '<div class="app-subtitle">Upload a file with Adresa, Oras, Judet. The app adds Romania automatically and returns latitude and longitude.</div>',
    unsafe_allow_html=True,
)

api_key = get_api_key()
if not api_key:
    st.error("Missing API key. Add GOOGLE_MAPS_API_KEY to Streamlit secrets before running the app.")
    st.stop()

with st.container():
    uploaded_file = st.file_uploader(
        "Upload Excel or CSV",
        type=["xlsx", "xls", "csv"],
        help="Required columns: Adresa, Oras, Judet",
    )

if uploaded_file is not None:
    try:
        df = read_uploaded_file(uploaded_file)
    except Exception as exc:
        st.error(f"Could not read the file: {exc}")
        st.stop()

    missing_cols = [col for col in REQUIRED_COLUMNS if col not in df.columns]
    if missing_cols:
        st.error(f"Missing required columns: {', '.join(missing_cols)}")
        st.stop()

    col1, col2, col3 = st.columns(3)
    with col1:
        st.markdown(f'<div class="metric-card"><strong>Rows</strong><br>{len(df):,}</div>', unsafe_allow_html=True)
    with col2:
        st.markdown(f'<div class="metric-card"><strong>Columns</strong><br>{len(df.columns):,}</div>', unsafe_allow_html=True)
    with col3:
        unique_addresses = (
            df[["Adresa", "Oras", "Judet"]]
            .astype(str)
            .agg(", ".join, axis=1)
            .nunique()
        )
        st.markdown(
            f'<div class="metric-card"><strong>Unique address combinations</strong><br>{unique_addresses:,}</div>',
            unsafe_allow_html=True,
        )

    with st.expander("Preview input data", expanded=True):
        st.dataframe(df.head(20), use_container_width=True)

    if st.button("Process file", type="primary", use_container_width=False):
        with st.spinner("Geocoding in progress..."):
            result_df = process_dataframe(df, api_key)

        ok_count = int((result_df["geocode_status"] == "OK").sum())
        not_ok_count = int((result_df["geocode_status"] != "OK").sum())

        st.success("Processing completed.")

        col1, col2 = st.columns(2)
        with col1:
            st.markdown(f'<div class="metric-card"><strong>Successful rows</strong><br>{ok_count:,}</div>', unsafe_allow_html=True)
        with col2:
            st.markdown(f'<div class="metric-card"><strong>Rows with issues</strong><br>{not_ok_count:,}</div>', unsafe_allow_html=True)

        with st.expander("Preview output data", expanded=True):
            st.dataframe(result_df.head(50), use_container_width=True)

        excel_bytes = dataframe_to_excel_bytes(result_df)

        st.download_button(
            label="Download processed Excel",
            data=excel_bytes,
            file_name="geocoded_output.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            use_container_width=False,
        )
else:
    st.info("Upload a file to begin.")