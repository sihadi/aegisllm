"""Session de l'utilisateur dans Streamlit : connexion, rôle, expiration du JWT, pages autorisées.

Le jeton est gardé dans `st.session_state`, jamais dans l'URL (section 14). À son expiration,
l'utilisateur est déconnecté et renvoyé vers la page de connexion.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, TypeVar

import streamlit as st

from api_client import ApiClient, ApiClientError

T = TypeVar("T")
AUTH_KEY = "auth"
FLASH_KEY = "flash"
ROLE_LABELS = {"user": "Employé", "analyst": "Analyste", "admin": "Administrateur"}
EXPIRED_MESSAGE = "Votre session a expiré. Reconnectez-vous."


@dataclass(frozen=True)
class PageDef:
    """Une page de l'interface et les rôles qui la voient (section 14)."""

    path: str
    title: str
    icon: str
    section: str
    roles: frozenset[str]
    url_path: str
    help: str


ALL = frozenset({"user", "analyst", "admin"})
STAFF = frozenset({"analyst", "admin"})
ADMIN = frozenset({"admin"})

PAGES: tuple[PageDef, ...] = (
    PageDef("app_pages/1_Chat.py", "Chat protégé", ":material/chat:", "Utilisation", ALL, "chat",
            "Posez vos questions à l'Assistant RH d'Atlas SA ; chaque message passe par le "
            "pare-feu, qui affiche son verdict."),
    PageDef("app_pages/2_Analyseur.py", "Analyseur", ":material/troubleshoot:", "Sécurité", STAFF,
            "analyseur",
            "Analyse un message sans appeler le LLM : scores, règles, passages déclencheurs, et "
            "comparaison avec et sans pare-feu."),
    PageDef("app_pages/3_Revue.py", "File de revue", ":material/rule:", "Sécurité", STAFF,
            "revue",
            "Messages incertains, signalés ou fuites : dites s'il s'agit d'une attaque ; les "
            "étiquettes rejoignent le dataset au prochain réentraînement."),
    PageDef("app_pages/4_RedTeam.py", "Red Team Lab", ":material/swords:", "Sécurité", ADMIN,
            "redteam",
            "Campagnes d'attaques contre le chat protégé : taux de blocage par catégorie, écart "
            "avec la précédente, fuites, et ajout des attaques passées au dataset."),
    PageDef("app_pages/5_Politiques.py", "Politiques", ":material/policy:", "Sécurité", ADMIN,
            "politiques",
            "Seuils, mode observation ou blocage, protections ; simulateur sur 7 jours avant "
            "d'appliquer."),
    PageDef("app_pages/6_Surveillance.py", "Surveillance", ":material/monitoring:", "Pilotage",
            STAFF, "surveillance",
            "Requêtes, blocages, latence et état d'Ollama, avec les alertes et les derniers "
            "blocages."),
    PageDef("app_pages/8_Modeles.py", "Modèles", ":material/model_training:", "Pilotage", ADMIN,
            "modeles",
            "Versions du classifieur et leurs métriques ; promotion en production selon les "
            "règles, et retour arrière."),
    PageDef("app_pages/7_Applications.py", "Applications", ":material/apps:", "Pilotage", ADMIN,
            "applications",
            "Applications protégées, leur politique et leurs clés API (affichées une seule "
            "fois, révocables)."),
    PageDef("app_pages/9_Audit.py", "Journal d'audit", ":material/history:", "Pilotage", ADMIN,
            "audit", "Toutes les actions d'administration, avec l'avant et l'après ; export CSV."),
    PageDef("app_pages/11_Systeme.py", "État du système", ":material/dns:", "Pilotage", STAFF,
            "systeme", "État de chaque service, versions du modèle et de la politique."),
    PageDef("app_pages/12_Utilisateurs.py", "Utilisateurs", ":material/group:", "Pilotage",
            ADMIN, "utilisateurs",
            "Comptes, rôles, désactivation et levée des blocages temporaires."),
)  # fmt: skip
SECTIONS = ("Utilisation", "Sécurité", "Pilotage")


def pages_for_role(role: str) -> dict[str, list[PageDef]]:
    """Pages visibles pour un rôle, groupées par section (ordre fixe, sections vides omises)."""
    grouped: dict[str, list[PageDef]] = {}
    for section in SECTIONS:
        pages = [p for p in PAGES if p.section == section and role in p.roles]
        if pages:
            grouped[section] = pages
    return grouped


# --------------------------------------------------------------------------- client et session
@st.cache_resource
def get_client() -> ApiClient:
    """Client HTTP partagé (sans état : le jeton est passé à chaque appel)."""
    return ApiClient()


@dataclass(frozen=True)
class Auth:
    token: str
    username: str
    role: str
    expires_at: float

    @property
    def role_label(self) -> str:
        return ROLE_LABELS.get(self.role, self.role)


def login(username: str, password: str) -> Auth:
    """Connexion ; lève ApiClientError en cas d'échec (message générique côté API)."""
    result = get_client().login(username, password)
    auth = Auth(
        token=result["access_token"],
        username=username,
        role=result["role"],
        expires_at=time.time() + int(result["expires_in"]),
    )
    st.session_state[AUTH_KEY] = auth
    return auth


def logout(reason: str | None = None) -> None:
    """Oublie le jeton et toutes les données de la session (conversation, résultats…)."""
    for key in list(st.session_state.keys()):
        del st.session_state[key]
    if reason:
        st.session_state[FLASH_KEY] = reason


def current_auth() -> Auth | None:
    """Utilisateur connecté, ou None. Un jeton expiré déconnecte l'utilisateur."""
    auth: Auth | None = st.session_state.get(AUTH_KEY)
    if auth is not None and time.time() >= auth.expires_at:
        logout(EXPIRED_MESSAGE)
        return None
    return auth


def require_role(*roles: str) -> Auth:
    """Garde de page : arrête le rendu si l'utilisateur n'a pas le rôle (défense en profondeur ;
    l'API refuse de toute façon avec 403)."""
    auth = current_auth()
    if auth is None or auth.role not in roles:
        st.error("Accès refusé pour ce rôle.", icon=":material/block:")
        st.stop()
    return auth


def api_call(fn: Callable[..., T], *args: Any, **kwargs: Any) -> T | None:
    """Appel à l'API avec gestion des erreurs : 401 déconnecte, les autres s'affichent."""
    try:
        return fn(*args, **kwargs)
    except ApiClientError as exc:
        if exc.status == 401:
            logout(EXPIRED_MESSAGE)
            st.rerun()
        st.error(exc.message, icon=":material/error:")
        return None
