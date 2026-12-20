"""Connexion (EF-01) : présentation courte, identifiant, mot de passe, erreur générique.
Une fois connecté : accueil avec les pages accessibles pour le rôle."""

from __future__ import annotations

import streamlit as st

import ui_state
from api_client import ApiClientError

st.title("AegisLLM", anchor=False)
st.caption("Pare-feu pour applications LLM : chaque message est contrôlé avant et après le modèle.")

if flash := st.session_state.pop(ui_state.FLASH_KEY, None):
    st.warning(flash, icon=":material/schedule:")

auth = ui_state.current_auth()
if auth is None:
    st.markdown(
        "AegisLLM protège l'**Assistant RH** d'Atlas SA (entreprise fictive) : il bloque les "
        "injections de prompt et les jailbreaks, empêche la fuite des instructions internes et "
        "masque les données personnelles dans les réponses."
    )
    with st.form("login", border=True, enter_to_submit=True):
        username = st.text_input("Identifiant", key="login_username", autocomplete="username")
        password = st.text_input(
            "Mot de passe", type="password", key="login_password", autocomplete="current-password"
        )
        submitted = st.form_submit_button(
            "Se connecter", icon=":material/login:", type="primary", width="stretch"
        )
    if submitted:
        if not username or not password:
            st.error("Saisissez votre identifiant et votre mot de passe.")
        else:
            try:
                ui_state.login(username, password)
            except ApiClientError as exc:
                if exc.status == 429:
                    st.error("Trop de tentatives. Réessayez dans une minute.")
                elif exc.status == 0:
                    st.error(exc.message)
                else:  # message générique : on ne dit pas si l'identifiant existe
                    st.error("Identifiant ou mot de passe incorrect.")
            else:
                st.rerun()
else:
    st.success(
        f"Connecté en tant que **{auth.username}** ({auth.role_label}).",
        icon=":material/verified_user:",
    )
    st.subheader("Vos pages", anchor=False)
    for section, defs in ui_state.pages_for_role(auth.role).items():
        st.caption(section)
        for p in defs:
            st.page_link(p.path, label=p.title, icon=p.icon, help=p.help)
