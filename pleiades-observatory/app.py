import os
import httpx
import streamlit as st

API = os.getenv("PLEIADES_API_URL", "http://localhost:8000")
ADMIN_KEY = os.getenv("PLEIADES_ADMIN_API_KEY", "demo-admin-key")
HEADERS = {"Authorization": f"Bearer {ADMIN_KEY}"}

st.set_page_config(page_title="PLEIADES Observatory", layout="wide")
st.title("PLEIADES Observatory")
tabs = st.tabs(["Overview", "Applications & API Keys", "Model Governance", "Nodes", "Models", "Prompt", "Jobs", "Usage by Application"])

def get(path):
    try:
        return httpx.get(f"{API}{path}", headers=HEADERS, timeout=10).json()
    except Exception as exc:
        return {"error": str(exc)}

with tabs[0]:
    st.json(get("/health"))
    st.subheader("Available Models")
    st.dataframe(get("/admin/models/available").get("data", []))
with tabs[1]:
    st.dataframe(get("/admin/applications").get("data", []))
with tabs[2]:
    st.subheader("Detected")
    st.dataframe(get("/admin/models/detected").get("data", []))
    st.subheader("Central Whitelist")
    st.dataframe(get("/admin/models/whitelist").get("data", []))
with tabs[3]:
    st.dataframe(get("/admin/nodes").get("data", []))
with tabs[4]:
    st.dataframe(get("/admin/models/available").get("data", []))
with tabs[5]:
    st.info("v0.2 Prompt tab: use /chat with an Application API Key. Sensitive display follows REDACTED policy.")
with tabs[6]:
    st.dataframe(get("/admin/jobs").get("data", []))
with tabs[7]:
    st.info("v0.2 usage summary derives from jobs grouped by application.")
