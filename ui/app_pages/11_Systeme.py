"""État du système (EF-21), analyst et admin : état de chaque service, versions du modèle et de
la politique. Rafraîchi toutes les 30 secondes."""

from __future__ import annotations

import streamlit as st

import ui_components as ui
import ui_state

auth = ui_state.require_role("analyst", "admin")
client = ui_state.get_client()
LABELS = {"ok": ("Opérationnel", ":material/check_circle:"),
          "degraded": ("Dégradé", ":material/warning:"),
          "down": ("Arrêté", ":material/cancel:"),
          "not_configured": ("Non configuré", ":material/remove_circle:")}  # fmt: skip
NAMES = {"api": "API", "postgres": "PostgreSQL", "mlflow": "MLflow (registre)",
         "model": "Classifieur", "ollama": "Ollama (LLM)"}  # fmt: skip

ui.page_header(
    "État du système",
    "Santé de chaque service de la stack et versions en service.",
    ":material/dns:",
)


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
            label, icon = LABELS.get(s["status"], (s["status"], ":material/help:"))
            accent = {"ok": "green", "degraded": "orange"}.get(s["status"], "red")
            ui.kpi(NAMES.get(name, name), label, help=s.get("detail"), icon=icon, accent=accent)
    with st.container(horizontal=True):
        ui.kpi("Modèle en service", data["model_version"] or "aucun", accent="violet")
        ui.kpi("Politique de l'Assistant RH", data["policy_version"] or "—", accent="magenta")
        ui.kpi("Version de l'API", data["api_version"], accent="cyan")
    st.caption("Mise à jour automatique toutes les 30 s.")


status()
