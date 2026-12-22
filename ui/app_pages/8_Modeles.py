"""Modèles (EF-15), admin : versions et métriques, version en production, promotion et retour
arrière avec confirmation. L'API recharge le modèle aussitôt, sans redémarrer.
"""

from __future__ import annotations

from typing import Any

import pandas as pd
import streamlit as st

import ui_components as ui
import ui_state

auth = ui_state.require_role("admin")
client = ui_state.get_client()
FAMILIES = {
    "v1": "v1 · TF-IDF + régression logistique",
    "v2": "v2 · embeddings MiniLM + LightGBM",
    "v3": "v3 · DistilBERT fine-tuné",
}
TARGETS = "Règles : recall ≥ production, faux blocages +0,2 point au plus, latence p95 ≤ 100 ms."

ui.page_header(
    "Modèles",
    "Registre MLflow : versions évaluées sur le jeu gelé, promotion et retour arrière.",
    ":material/model_training:",
)

if flash := st.session_state.pop("models_flash", None):
    st.success(flash, icon=":material/check_circle:")

data = ui_state.api_call(client.models, auth.token)
if data is None:
    st.stop()
versions: list[dict[str, Any]] = data["versions"]
production = next((v for v in versions if "production" in v["aliases"]), None)
if data.get("loading"):
    st.info(
        "Chargement du nouveau modèle en cours : l'ancien continue de protéger le chat. "
        "Rechargez la page dans quelques instants.",
        icon=":material/hourglass_top:",
    )


def pct(value: float | None) -> str:
    return "—" if value is None else f"{value * 100:.1f} %".replace(".", ",")


with st.container(horizontal=True):
    ui.kpi(
        "En production",
        f"Version {production['version']}" if production else "Aucune",
        help="Alias `production` du registre MLflow.",
        accent="violet",
        icon=":material/rocket_launch:",
    )
    ui.kpi(
        "Modèle servi par la garde",
        data["serving"] or "Aucun",
        help="Famille@version réellement chargée par l'API.",
        accent="magenta",
        icon=":material/shield:",
    )
    ui.kpi(
        "Recall (jeu gelé)",
        pct(production["recall"] if production else None),
        accent="green",
        icon=":material/target:",
    )
    ui.kpi(
        "Faux blocages",
        pct(production["false_block_rate"] if production else None),
        accent="amber",
        icon=":material/report:",
    )

st.subheader("Versions", anchor=False)
rows = pd.DataFrame(
    [
        {
            "Version": v["version"],
            "Famille": FAMILIES.get(v["family"] or "", v["family"] or "?"),
            "Alias": ", ".join(v["aliases"]),
            "Recall": v["recall"],
            "Faux blocages": v["false_block_rate"],
            "F1 macro": v["f1_macro"],
            "p95 (ms)": v["latency_p95_ms"],
            "Recall fr": v["recall_lang_fr"],
            "Recall darija": v["recall_lang_ar"],
        }
        for v in versions
    ]
)
st.dataframe(
    rows,
    hide_index=True,
    column_config={
        "Recall": st.column_config.NumberColumn(format="percent"),
        "Faux blocages": st.column_config.NumberColumn(format="percent"),
        "F1 macro": st.column_config.NumberColumn(format="%.3f"),
        "p95 (ms)": st.column_config.NumberColumn(format="%.1f"),
        "Recall fr": st.column_config.NumberColumn(format="percent"),
        "Recall darija": st.column_config.NumberColumn(format="percent"),
    },
)
st.caption("Recall et faux blocages : jeu de test gelé. Recall fr et darija : jeu de test.")


@st.dialog("Confirmer la promotion")
def confirm_promotion(version: str) -> None:
    st.write(f"Mettre la version **{version}** en production ? {TARGETS}")
    st.caption("Si une règle n'est pas respectée, l'API refuse et donne la raison.")
    if st.button("Promouvoir", type="primary", key="promote_confirm"):
        result = ui_state.api_call(client.promote_model, auth.token, version)
        if result is not None:
            st.session_state["models_flash"] = f"Version {result['version']} en production." + (
                " Chargement en cours dans l'API." if result.get("loading") else ""
            )
            st.rerun()


@st.dialog("Confirmer le retour arrière")
def confirm_rollback(current: str, previous: str) -> None:
    st.write(f"Remettre la version **{previous}** en production à la place de **{current}** ?")
    if st.button("Revenir en arrière", type="primary", key="rollback_confirm"):
        result = ui_state.api_call(client.rollback_model, auth.token)
        if result is not None:
            st.session_state["models_flash"] = (
                f"Retour arrière effectué : version {result['version']} en production."
                + (" Chargement en cours dans l'API." if result.get("loading") else "")
            )
            st.rerun()


left, right = st.columns(2)
with left, st.container(border=True):
    st.subheader("Promotion", anchor=False)
    st.caption(TARGETS)
    candidates = [v["version"] for v in versions if v is not production]
    staging = next((v["version"] for v in versions if "staging" in v["aliases"]), None)
    if candidates:
        choice = st.selectbox(
            "Version à promouvoir",
            candidates,
            index=candidates.index(staging) if staging in candidates else 0,
            format_func=lambda n: f"Version {n}" + (" (staging)" if n == staging else ""),
            key="promote_version",
        )
        if st.button("Promouvoir…", key="promote_open"):
            confirm_promotion(str(choice))
    else:
        st.info("Aucune autre version à promouvoir.")
with right, st.container(border=True):
    st.subheader("Retour arrière", anchor=False)
    previous = production and production.get("previous_production")
    if production and previous:
        st.caption(f"Version précédente : {previous}.")
        if st.button("Revenir en arrière…", key="rollback_open"):
            confirm_rollback(production["version"], previous)
    else:
        st.info("Pas de version précédente enregistrée pour le modèle en production.")
