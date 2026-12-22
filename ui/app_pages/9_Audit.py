"""Journal d'audit (EF-17), admin : tableau filtrable (date, acteur, action) et export CSV."""

from __future__ import annotations

import json
from datetime import UTC, datetime, time, timedelta
from typing import Any

import pandas as pd
import streamlit as st

import ui_components as ui
import ui_state

auth = ui_state.require_role("admin")
client = ui_state.get_client()

ui.page_header(
    "Journal d'audit",
    "Chaque action d'administration, avec son auteur, l'avant et l'après.",
    ":material/history:",
)
users = ui_state.api_call(client.get, auth.token, "/users") or []
by_id = {u["id"]: u["username"] for u in users}

with st.container(horizontal=True, vertical_alignment="bottom"):
    today = datetime.now(UTC).date()
    period = st.date_input("Période", (today - timedelta(days=7), today), key="audit_dates")
    # Pendant la sélection, une seule date est choisie : on attend la seconde.
    start, end = (period[0], period[-1]) if isinstance(period, tuple) and period else (today, today)
    actor = st.selectbox("Acteur", ["Tous", *sorted(by_id.values())], key="audit_actor")
    action = st.text_input("Action", placeholder="policy.apply, user.update…", key="audit_action")

filters: dict[str, Any] = {
    "since": datetime.combine(start, time.min, UTC).isoformat(),
    "until": datetime.combine(end, time.max, UTC).isoformat(),
}
if actor != "Tous":
    filters["actor_id"] = next(k for k, v in by_id.items() if v == actor)
if action.strip():
    filters["action"] = action.strip()

rows = ui_state.api_call(client.get, auth.token, "/audit", limit=500, **filters)
if rows is None:
    st.stop()
if not rows:
    st.info("Aucune entrée pour ces filtres.")
else:
    df = pd.DataFrame(rows)
    df["actor"] = df["actor_id"].map(lambda a: by_id.get(a, "système") if a else "système")
    for col in ("before", "after"):
        df[col] = df[col].map(lambda v: json.dumps(v, ensure_ascii=False) if v else "")
    st.dataframe(
        df[["created_at", "actor", "action", "target_type", "target_id", "before", "after"]],
        hide_index=True,
        column_config={
            "created_at": st.column_config.DatetimeColumn("Date", format="DD/MM HH:mm:ss"),
            "actor": "Acteur", "action": "Action", "target_type": "Cible",
            "target_id": "Identifiant",
            "before": st.column_config.TextColumn("Avant", width="medium"),
            "after": st.column_config.TextColumn("Après", width="medium"),
        },
    )  # fmt: skip
    st.caption(f"{len(rows)} entrée(s), les plus récentes d'abord (500 au plus à l'écran).")

csv = ui_state.api_call(client.audit_csv, auth.token, **filters)
if csv is not None:
    st.download_button("Exporter en CSV", csv, file_name="audit.csv", mime="text/csv",
                       icon=":material/download:")  # fmt: skip
