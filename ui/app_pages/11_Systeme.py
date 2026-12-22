"""État du système (EF-21), analyst et admin : état de chaque service, versions du modèle et de
la politique. Rafraîchi toutes les 30 secondes."""

from __future__ import annotations

import streamlit as st

import ui_state

auth = ui_state.require_role("analyst", "admin")
client = ui_state.get_client()
LABELS = {"ok": ("Opérationnel", ":material/check_circle:"),
          "degraded": ("Dégradé", ":material/warning:"),
          "down": ("Arrêté", ":material/cancel:"),
          "not_configured": ("Non configuré", ":material/remove_circle:")}  # fmt: skip
NAMES = {"api": "API", "postgres": "PostgreSQL", "mlflow": "MLflow (registre)",
         "model": "Classifieur", "ollama": "Ollama (LLM)"}  # fmt: skip

st.title("État du système", anchor=False)


@st.fragment(run_every="30s")
def status() -> None:
    data = ui_state.api_call(client.health_details, auth.token)
    if data is None:
        return
    if data["status"] == "ok":
        st.success("Tous les services répondent.", icon=":material/check_circle:")
    else:
        st.warning("Au moins un service est dégradé ou arrêté.", icon=":material/warning:")
    with st.container(horizontal=True):
        for name, s in data["services"].items():
            label, _icon = LABELS.get(s["status"], (s["status"], ":material/help:"))
            st.metric(NAMES.get(name, name), label, help=s.get("detail"), border=True)
    with st.container(horizontal=True):
        st.metric("Modèle en service", data["model_version"] or "aucun", border=True)
        st.metric("Politique de l'Assistant RH", data["policy_version"] or "—", border=True)
        st.metric("Version de l'API", data["api_version"], border=True)
    st.caption("Mise à jour automatique toutes les 30 s.")


status()
