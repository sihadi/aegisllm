"""Applications protégées (EF-14, EF-20), admin : une carte par application, création, clé API
affichée une seule fois, liste et révocation des clés (avec confirmation), exemple d'intégration.
"""

from __future__ import annotations

from typing import Any

import streamlit as st

import ui_components as ui
import ui_state

auth = ui_state.require_role("admin")
client = ui_state.get_client()

ui.page_header(
    "Applications",
    "Les applications branchées sur AegisLLM, leur politique et leurs clés API.",
    ":material/apps:",
)
if flash := st.session_state.pop("apps_flash", None):
    st.success(flash, icon=":material/check_circle:")
if new_key := st.session_state.pop("new_key", None):
    st.warning("Copiez cette clé maintenant : elle ne sera plus jamais affichée.",
               icon=":material/key:")  # fmt: skip
    st.code(new_key, language=None)

apps: list[dict[str, Any]] | None = ui_state.api_call(client.get, auth.token, "/applications")
policies = ui_state.api_call(client.get, auth.token, "/policies") or []
if apps is None:
    st.stop()


@st.dialog("Révoquer la clé")
def confirm_revoke(key: dict[str, Any], app: str) -> None:
    st.write(f"Révoquer la clé **ak_live_{key['key_prefix']}…** de *{app}* ? Les requêtes qui "
             "l'utilisent seront refusées immédiatement. Cette action est définitive.")  # fmt: skip
    if st.button("Révoquer", type="primary", key="revoke_confirm") and ui_state.api_call(
        client.send, auth.token, "DELETE", f"/keys/{key['id']}"
    ):
        st.session_state["apps_flash"] = f"Clé ak_live_{key['key_prefix']}… révoquée."
        st.rerun()


for app in apps:
    with st.container(border=True):
        st.subheader(app["name"] + (" · démonstration" if app["is_demo"] else ""), anchor=False)
        st.caption(
            f"{app['description'] or 'Sans description'} · politique {app['policy_version']}"
        )
        active = [k for k in app["keys"] if not k["revoked_at"]]
        if st.button("Nouvelle clé API", icon=":material/add:", key=f"newkey_{app['id']}"):
            created = ui_state.api_call(
                client.send, auth.token, "POST", f"/applications/{app['id']}/keys"
            )
            if created:
                st.session_state["new_key"] = created["key"]
                st.rerun()
        for key in app["keys"]:
            with st.container(horizontal=True, vertical_alignment="center"):
                used = (
                    key["last_used_at"][:16].replace("T", " ") if key["last_used_at"] else "jamais"
                )
                state = "révoquée" if key["revoked_at"] else f"dernière utilisation : {used}"
                st.markdown(f"`ak_live_{key['key_prefix']}…` · {state}")
                if not key["revoked_at"] and st.button("Révoquer…", key=f"rev_{key['id']}"):
                    confirm_revoke(key, app["name"])
        if not active:
            st.caption("Aucune clé active.")

with (
    st.expander("Créer une application", icon=":material/add_box:"),
    st.form("new_app", border=False),
):
    name = st.text_input("Nom", max_chars=128)
    description = st.text_input("Description", max_chars=500)
    by_version = {p["version"]: p["id"] for p in policies}
    version = st.selectbox("Politique", list(by_version))
    if st.form_submit_button("Créer", type="primary") and name and version:
        body = {"name": name, "description": description, "policy_id": by_version[version]}
        if ui_state.api_call(client.send, auth.token, "POST", "/applications", body):
            st.session_state["apps_flash"] = f"Application « {name} » créée."
            st.rerun()

st.subheader("Exemple d'intégration", anchor=False)
st.code(
    """import httpx

r = httpx.post(
    "https://aegis.example/api/v1/analyze",
    headers={"X-API-Key": "ak_live_…"},
    json={"message": question_utilisateur},
)
verdict = r.json()  # decision : ALLOW, SANITIZE ou BLOCK
if verdict["decision"] == "BLOCK":
    repondre("Ce message a été bloqué par la politique de sécurité.")""",
    language="python",
)
