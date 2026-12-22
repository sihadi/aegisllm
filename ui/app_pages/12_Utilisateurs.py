"""Utilisateurs (EF-19), admin : liste, création, changement de rôle, désactivation, levée d'un
blocage temporaire (EF-23)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import streamlit as st

import ui_components as ui
import ui_state

auth = ui_state.require_role("admin")
client = ui_state.get_client()
ROLES = {"user": "Employé", "analyst": "Analyste", "admin": "Administrateur"}

ui.page_header(
    "Utilisateurs",
    "Comptes, rôles, désactivation et levée des blocages automatiques.",
    ":material/group:",
)
if flash := st.session_state.pop("users_flash", None):
    st.success(flash, icon=":material/check_circle:")

users: list[dict[str, Any]] | None = ui_state.api_call(client.get, auth.token, "/users")
if users is None:
    st.stop()
# Comptes du trafic simulé (E9) : masqués par défaut pour garder la liste lisible.
show_sim = st.toggle("Afficher les comptes de trafic simulé", key="show_sim")
shown = [u for u in users if show_sim or not u["username"].startswith("sim-")]


def update(user: dict[str, Any], body: dict[str, Any], message: str) -> None:
    if ui_state.api_call(client.send, auth.token, "PATCH", f"/users/{user['id']}", body):
        st.session_state["users_flash"] = message


@st.dialog("Désactiver l'utilisateur")
def confirm_deactivate(user: dict[str, Any]) -> None:
    st.write(f"Désactiver **{user['username']}** ? Ses jetons sont refusés dès la requête "
             "suivante. Le compte reste dans l'historique et peut être réactivé.")  # fmt: skip
    if st.button("Désactiver", type="primary", key="deactivate_confirm"):
        update(user, {"is_active": False}, f"{user['username']} désactivé.")
        st.rerun()


def blocked(user: dict[str, Any]) -> bool:
    until = user["blocked_until"]
    return bool(until) and datetime.fromisoformat(until).replace(tzinfo=UTC) > datetime.now(UTC)


for u in shown:
    with st.container(border=True, horizontal=True, vertical_alignment="center"):
        state = "actif" if u["is_active"] else "désactivé"
        if blocked(u):
            state += " · bloqué temporairement"
        st.markdown(f"**{u['username']}** · {ROLES.get(u['role'], u['role'])} · {state}")
        role = st.selectbox("Rôle", list(ROLES), index=list(ROLES).index(u["role"]),
                            format_func=lambda r: ROLES[r], key=f"role_{u['id']}",
                            label_visibility="collapsed", width=180)  # fmt: skip
        if role != u["role"]:
            st.button("Changer le rôle", key=f"setrole_{u['id']}", on_click=update,
                      args=(u, {"role": role}, f"{u['username']} : {ROLES[role]}."))  # fmt: skip
        if blocked(u):
            st.button("Débloquer", key=f"unblock_{u['id']}", on_click=update,
                      args=(u, {"unblock": True}, f"{u['username']} débloqué."))  # fmt: skip
        if u["is_active"]:
            if st.button("Désactiver…", key=f"active_{u['id']}"):
                confirm_deactivate(u)
        else:
            st.button("Réactiver", key=f"active_{u['id']}", on_click=update,
                      args=(u, {"is_active": True}, f"{u['username']} réactivé."))  # fmt: skip

with (
    st.expander("Créer un utilisateur", icon=":material/person_add:"),
    st.form("new_user", border=False, clear_on_submit=True),
):
    username = st.text_input("Identifiant", max_chars=64)
    password = st.text_input("Mot de passe (10 caractères minimum)", type="password")
    role = st.selectbox("Rôle", list(ROLES), format_func=lambda r: ROLES[r])
    if st.form_submit_button("Créer", type="primary") and username and password:
        body = {"username": username, "password": password, "role": role}
        if ui_state.api_call(client.send, auth.token, "POST", "/users", body):
            st.session_state["users_flash"] = f"Utilisateur {username} créé."
            st.rerun()
