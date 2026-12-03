import os
import httpx
import streamlit as st

API = os.getenv("PLEIADES_API_URL", "http://localhost:8000")
ADMIN_KEY = os.getenv("PLEIADES_ADMIN_API_KEY", "demo-admin-key")
HEADERS = {"Authorization": f"Bearer {ADMIN_KEY}"}

st.set_page_config(page_title="PLEIADES Observatory", layout="wide")
st.title("PLEIADES Observatory")
tabs = st.tabs(["Overview", "Applications & API Keys", "Model Governance", "Workers", "Models", "Prompt", "Jobs", "Usage by Application"])

def get(path):
    try:
        return httpx.get(f"{API}{path}", headers=HEADERS, timeout=10).json()
    except Exception as exc:
        return {"error": str(exc)}

def get_with_fallback(path, legacy_path):
    """Call the new admin route; on 404 (older Server) use the legacy route."""
    try:
        response = httpx.get(f"{API}{path}", headers=HEADERS, timeout=10)
        if response.status_code == 404:
            response = httpx.get(f"{API}{legacy_path}", headers=HEADERS, timeout=10)
        return response.json()
    except Exception as exc:
        return {"error": str(exc)}

def with_runtime_first(rows):
    """Show the runtime tag of each model as the first column when present."""
    if not isinstance(rows, list):
        return rows
    ordered = []
    for row in rows:
        if isinstance(row, dict) and "runtime" in row:
            row = {"runtime": row["runtime"], **{k: v for k, v in row.items() if k != "runtime"}}
        ordered.append(row)
    return ordered

with tabs[0]:
    st.json(get("/health"))
    st.subheader("Available Models")
    st.dataframe(get("/admin/models/available").get("data", []))
with tabs[1]:
    st.dataframe(get("/admin/applications").get("data", []))
with tabs[2]:
    st.subheader("Detected")
    st.dataframe(with_runtime_first(get("/admin/models/detected").get("data", [])))
    st.subheader("Central Whitelist")
    st.dataframe(get("/admin/models/whitelist").get("data", []))
with tabs[3]:
    st.dataframe(get_with_fallback("/admin/workers", "/admin/nodes").get("data", []))
with tabs[4]:
    st.dataframe(with_runtime_first(get("/admin/models/available").get("data", [])))
with tabs[5]:
    st.info("v0.2 Prompt tab: use /chat with an Application API Key. Sensitive display follows REDACTED policy.")
with tabs[6]:
    st.dataframe(get("/admin/jobs").get("data", []))
with tabs[7]:
    st.info("v0.2 usage summary derives from jobs grouped by application.")
