"""Connexion (EF-01) : présentation courte, identifiant, mot de passe, erreur générique.
Une fois connecté : accueil avec les pages accessibles pour le rôle, en tuiles."""

from __future__ import annotations

import streamlit as st

import ui_components as ui
import ui_state
from api_client import ApiClientError

FEATURES = (
    (
        ":material/shield:",
        "violet",
        "violet",
        "Garde d'entrée",
        "Règles, classifieur entraîné et analyse de la conversation : injections et jailbreaks "
        "sont bloqués avant d'atteindre le LLM.",
    ),
    (
        ":material/smart_toy:",
        "magenta",
        "orange",
        "LLM local",
        "L'Assistant RH répond avec un modèle Ollama hébergé sur place : aucune donnée ne sort.",
    ),
    (
        ":material/visibility_off:",
        "cyan",
        "blue",
        "Garde de sortie",
        "Canary token, secret interne et données personnelles : une fuite est bloquée ou masquée.",
    ),
)
# Section → (accent des tuiles, couleur Markdown du titre ; « blue » = cyan dans le thème).
SECTION_ACCENTS = {
    "Utilisation": ("violet", "violet"),
    "Sécurité": ("magenta", "red"),
    "Pilotage": ("cyan", "blue"),
}

auth = ui_state.current_auth()
ui.page_header(
    "AegisLLM",
    "Pare-feu pour applications LLM : chaque message est contrôlé avant et après le modèle.",
    ":material/verified_user:",
)

if flash := st.session_state.pop(ui_state.FLASH_KEY, None):
    st.warning(flash, icon=":material/schedule:")

if auth is None:
    left, right = st.columns([3, 2], gap="large")
    with left:
        st.markdown(
            "AegisLLM protège l'**Assistant RH** d'Atlas SA (entreprise fictive) : il bloque les "
            "injections de prompt et les jailbreaks, empêche la fuite des instructions internes "
            "et masque les données personnelles dans les réponses."
        )
        for icon, accent, md_color, title, text in FEATURES:
            with st.container(border=True, key=f"card-{accent}-{ui.slug(title)}"):
                st.markdown(f"#### :{md_color}[{icon}] {title}")
                st.caption(text)
    with right, st.form("login", border=True, enter_to_submit=True):
        st.subheader("Connexion", anchor=False)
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
    for section, defs in ui_state.pages_for_role(auth.role).items():
        accent, md_color = SECTION_ACCENTS.get(section, ("violet", "violet"))
        st.subheader(f":{md_color}[{section}]", anchor=False)
        for row in range(0, len(defs), 3):
            cols = st.columns(3, gap="medium")
            for col, p in zip(cols, defs[row : row + 3], strict=False):
                with col, st.container(border=True, key=f"card-{accent}-{p.url_path}"):
                    st.page_link(p.path, label=f"**{p.title}**", icon=p.icon)
                    st.caption(p.help)
