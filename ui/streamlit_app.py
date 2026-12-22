"""Point d'entrée de l'interface AegisLLM (section 14).

Lancement : streamlit run ui/streamlit_app.py
Le menu latéral ne montre que les pages autorisées pour le rôle de l'utilisateur, groupées en
sections Utilisation, Sécurité et Pilotage ; le nom et le rôle sont affichés en bas du menu.
"""

from __future__ import annotations

from pathlib import Path

import streamlit as st

import ui_components
import ui_state

HERE = Path(__file__).parent

# Icône locale : « :material/… » en favicon vient de fonts.gstatic.com, bloqué par la CSP.
st.set_page_config(page_icon=str(HERE / "assets" / "logo.svg"), layout="wide")
st.logo(str(HERE / "assets" / "logo.svg"), size="large")
ui_components.apply_style()

auth = ui_state.current_auth()
home = st.Page(
    "app_pages/Home.py",
    title="Connexion" if auth is None else "Accueil",
    icon=":material/login:" if auth is None else ":material/home:",
    url_path="accueil",
    default=True,
    help="Présentation d'AegisLLM et connexion avec votre compte.",
)

pages: dict[str, list[st.Page]] = {"": [home]}
if auth is not None:
    for section, defs in ui_state.pages_for_role(auth.role).items():
        pages[section] = [
            st.Page(p.path, title=p.title, icon=p.icon, url_path=p.url_path, help=p.help)
            for p in defs
        ]

page = st.navigation(pages, position="sidebar")

if auth is not None:
    with st.sidebar, st.container(border=True, key="user-card"):
        st.markdown(f":material/account_circle: **{auth.username}**")
        st.caption(auth.role_label)
        st.button(
            "Se déconnecter",
            icon=":material/logout:",
            on_click=ui_state.logout,
            key="logout",
            width="stretch",
        )

page.run()
