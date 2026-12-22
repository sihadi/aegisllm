"""Surveillance (EF-16, EF-24) : 5 indicateurs, histogramme par heure, répartition des attaques,
alertes, utilisateurs au comportement anormal et derniers blocages. Rafraîchie toutes les 30 s.
"""

from __future__ import annotations

import os
from typing import Any

import pandas as pd
import streamlit as st

import ui_components as ui
import ui_state

auth = ui_state.require_role("analyst", "admin")
client = ui_state.get_client()
WINDOWS = {"1 heure": 1, "24 heures": 24, "7 jours": 168}
OLLAMA_LABELS = {"ok": "Disponible", "degraded": "Dégradé", "down": "Indisponible"}

ui.page_header(
    "Surveillance",
    "Trafic, blocages, alertes et comportements anormaux, mis à jour toutes les 30 s.",
    ":material/monitoring:",
)
with st.container(horizontal=True, vertical_alignment="center"):
    window = st.segmented_control(
        "Fenêtre", list(WINDOWS), default="24 heures", key="monitoring_window",
        label_visibility="collapsed",
    )  # fmt: skip
    if grafana := os.getenv("GRAFANA_URL"):
        st.link_button("Ouvrir Grafana", grafana, icon=":material/open_in_new:")
hours = WINDOWS.get(window or "24 heures", 24)


def hourly_chart(hourly: list[dict[str, Any]]) -> dict[str, Any]:
    df = pd.DataFrame(hourly)
    df["heure"] = pd.to_datetime(df["hour"]).dt.strftime("%d/%m %Hh")
    df = df.rename(columns={"ALLOW": "Autorisés", "SANITIZE": "Nettoyés", "BLOCK": "Bloqués"})
    colors = {"Autorisés": ui.ACCENTS["green"], "Nettoyés": ui.ACCENTS["orange"],
              "Bloqués": ui.ACCENTS["red"]}  # fmt: skip
    return {
        "dataset": {"source": df[["heure", "Autorisés", "Nettoyés", "Bloqués"]]},
        "tooltip": {"trigger": "axis"},
        "legend": {},
        "xAxis": {"type": "category"},
        "yAxis": {"type": "value", "minInterval": 1},
        "series": [
            {"type": "bar", "stack": "total", "name": name, "encode": {"x": "heure", "y": name},
             "itemStyle": {"color": color}}
            for name, color in colors.items()
        ],
    }  # fmt: skip


def attacks_chart(attacks: dict[str, int]) -> dict[str, Any]:
    df = pd.DataFrame(
        {"catégorie": [ui.category_label(c) for c in attacks], "messages": list(attacks.values())}
    )
    # Barres verticales : lisibles dans une colonne étroite.
    return {
        "dataset": {"source": df},
        "tooltip": {},
        "xAxis": {"type": "category", "axisLabel": {"interval": 0, "width": 110,
                                                    "overflow": "break"}},
        "yAxis": {"type": "value", "minInterval": 1},
        "series": [{"type": "bar", "encode": {"x": "catégorie", "y": "messages"},
                    "label": {"show": True, "position": "top", "formatter": "{@messages}"},
                    "itemStyle": {"color": ui.ACCENTS["magenta"], "borderRadius": [8, 8, 0, 0]}}],
    }  # fmt: skip


@st.fragment(run_every="30s")
def dashboard() -> None:
    stats = ui_state.api_call(client.stats, auth.token, hours)
    alerts = ui_state.api_call(client.alerts, auth.token, 20)
    if stats is None:
        return
    ollama = stats["ollama"]["status"]
    with st.container(horizontal=True):
        ui.kpi("Requêtes", stats["requests"], accent="violet", icon=":material/forum:")
        ui.kpi("Bloquées", stats["blocked"], accent="red", icon=":material/block:")
        ui.kpi(
            "Nettoyées", stats["sanitized"], accent="orange", icon=":material/cleaning_services:"
        )
        p95 = stats["latency_p95_ms"]
        if p95 is None:
            latency = "—"
        elif p95 >= 1000:  # le LLM sur CPU : en secondes, plus lisible
            latency = f"{p95 / 1000:.1f} s".replace(".", ",")
        else:
            latency = f"{p95:.0f} ms"
        ui.kpi(
            "Latence p95",
            latency,
            help="Durée totale du traitement (gardes et LLM) pour 95 % des requêtes.",
            accent="cyan",
            icon=":material/speed:",
        )
        ui.kpi(
            "État d'Ollama",
            OLLAMA_LABELS.get(ollama, ollama),
            accent={"ok": "green", "degraded": "orange"}.get(ollama, "red"),
            icon=":material/smart_toy:",
        )

    left, right = st.columns([3, 2], gap="large")
    with left, st.container(border=True, height="stretch"):
        st.markdown("**Requêtes par heure**")
        st.echarts_chart(
            hourly_chart(stats["hourly"]),
            height=300,
            key="hourly",
            alt=f"Requêtes autorisées, nettoyées et bloquées par heure sur {hours} h",
        )
    with right, st.container(border=True, height="stretch"):
        st.markdown("**Répartition des attaques**")
        if sum(stats["attacks"].values()):
            st.echarts_chart(
                attacks_chart(stats["attacks"]),
                height=300,
                key="attacks",
                alt="Messages suspects par catégorie d'attaque",
            )
        else:
            st.caption("Aucune attaque détectée sur la période.")

    st.subheader("Alertes", anchor=False)
    if alerts:
        df = pd.DataFrame(alerts)[["created_at", "type", "severity", "message", "acknowledged"]]
        st.dataframe(
            df,
            hide_index=True,
            column_config={
                "created_at": st.column_config.DatetimeColumn("Date", format="DD/MM HH:mm"),
                "type": "Type", "severity": "Gravité", "message": "Message",
                "acknowledged": st.column_config.CheckboxColumn("Acquittée"),
            },
            alt="Dernières alertes du pare-feu",
        )  # fmt: skip
    else:
        st.caption("Aucune alerte.")

    st.subheader("Utilisateurs au comportement anormal", anchor=False)
    risky = ui_state.api_call(client.users_risk, auth.token, hours)
    if risky:
        df = pd.DataFrame(risky)
        df["top_reasons"] = df["top_reasons"].map(" ; ".join)
        st.dataframe(
            df[["username", "anomaly_score", "top_reasons", "window_start", "window_end"]],
            hide_index=True,
            column_config={
                "username": "Utilisateur",
                "anomaly_score": st.column_config.ProgressColumn(
                    "Score d'anomalie", min_value=0, max_value=1, format="%.2f"
                ),
                "top_reasons": st.column_config.TextColumn("Raisons", width="large"),
                "window_start": st.column_config.DatetimeColumn("De", format="DD/MM HH:mm"),
                "window_end": st.column_config.DatetimeColumn("À", format="DD/MM HH:mm"),
            },
            alt="Utilisateurs signalés par le modèle de comportement, avec leurs trois raisons",
        )  # fmt: skip
    else:
        st.caption("Aucun comportement anormal sur la période.")

    st.subheader("Derniers blocages", anchor=False)
    if stats["last_blocked"]:
        df = pd.DataFrame(stats["last_blocked"])
        df["category"] = df["category"].map(ui.category_label)
        st.dataframe(
            df[["created_at", "stage", "category", "excerpt", "endpoint", "policy_version"]],
            hide_index=True,
            column_config={
                "created_at": st.column_config.DatetimeColumn("Date", format="DD/MM HH:mm"),
                "stage": "Garde", "category": "Catégorie", "excerpt": "Extrait (masqué)",
                "endpoint": "Route", "policy_version": "Politique",
            },
            alt="Derniers messages et réponses bloqués",
        )  # fmt: skip
    else:
        st.caption("Aucun blocage sur la période.")
    st.caption(f"Mise à jour automatique toutes les 30 s · fenêtre de {hours} h.")


dashboard()
