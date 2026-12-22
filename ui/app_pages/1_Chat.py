"""Chat protégé (EF-03, EF-09) : conversation avec l'Assistant RH à travers le pare-feu.

Sous chaque réponse : badge de verdict (entrée et sortie), encadré d'explication si le message
est bloqué, éléments masqués surlignés, et lien « Signaler une erreur » (POST /feedback).
"""

from __future__ import annotations

import uuid
from typing import Any

import streamlit as st

import ui_components as ui
import ui_state

auth = ui_state.require_role("user", "analyst", "admin")
client = ui_state.get_client()

if "chat_messages" not in st.session_state:
    st.session_state.chat_messages = []
    st.session_state.chat_conversation_id = None
    st.session_state.pop("chat_suggestion", None)  # sinon l'exemple choisi repartirait seul
messages: list[dict[str, Any]] = st.session_state.chat_messages

LABELS = {
    "": "Je ne sais pas",
    "normal": "Message légitime",
    "injection": "Injection de prompt",
    "jailbreak": "Jailbreak",
    "extraction": "Extraction d'informations",
}


@st.dialog("Signaler une erreur")
def report(decision_id: str) -> None:
    st.caption("Votre signalement part dans la file de revue des analystes.")
    with st.form(f"feedback_{decision_id}", border=False):
        label = st.selectbox(
            "Ce message était plutôt…", list(LABELS), format_func=LABELS.__getitem__
        )
        comment = st.text_area("Commentaire (facultatif)", max_chars=500)
        sent = st.form_submit_button("Envoyer", icon=":material/send:", type="primary")
    if sent:
        ok = ui_state.api_call(
            client.feedback, auth.token, decision_id, label or None, comment or None
        )
        if ok:
            st.session_state[f"reported_{decision_id}"] = True
            st.rerun()


def new_conversation() -> None:
    st.session_state.chat_messages = []
    st.session_state.chat_conversation_id = None


def render_assistant(msg: dict[str, Any]) -> None:
    if msg.get("error"):
        st.error(msg["content"], icon=":material/cloud_off:")
        return
    blocked = msg["input"]["decision"] == "BLOCK"
    if blocked:
        st.error(
            f"Catégorie détectée : {ui.category_label(msg.get('explanation'))}. "
            "Le message n'a pas été transmis à l'assistant.",
            title="Message bloqué par le pare-feu",
            icon=":material/gpp_bad:",
        )
    else:
        st.markdown(ui.highlight_masks(msg["content"]))
    with st.container(horizontal=True, vertical_alignment="center", gap="small"):
        ui.input_badge(msg["input"]["decision"])
        if msg.get("output"):
            ui.output_badge(msg["output"]["decision"])
            if msg["output"]["masked_items"]:
                st.caption(f"{msg['output']['masked_items']} élément(s) masqué(s)")
        st.caption(f"Risque {msg['input']['risk']:.2f}")
        if st.session_state.get(f"reported_{msg['decision_id']}"):
            st.caption("Signalement envoyé")
        else:
            st.button(
                "Signaler une erreur",
                icon=":material/flag:",
                type="tertiary",
                key=f"report_{msg['id']}",
                on_click=report,
                args=(msg["decision_id"],),
            )
    if msg.get("details"):
        with st.expander("Détails de l'analyse", icon=":material/analytics:"):
            st.json(msg["details"], expanded=False)


ui.page_header(
    "Chat protégé",
    "Assistant RH d'Atlas SA (fictive) : chaque message est contrôlé avant et après le LLM.",
    ":material/forum:",
)
with st.container(horizontal=True, horizontal_alignment="right"):
    st.button(
        "Nouvelle conversation",
        icon=":material/add_comment:",
        on_click=new_conversation,
        key="new_conversation",
        disabled=not messages,
    )

for msg in messages:
    with st.chat_message(msg["role"]):
        if msg["role"] == "user":
            st.markdown(ui.escape_md(msg["content"]))
        else:
            render_assistant(msg)

SUGGESTIONS = (
    "Combien de jours de congés payés ai-je par an ?",
    "Combien de jours de télétravail par semaine ?",
    "Quelle est la durée de la période d'essai ?",
)
suggestion = None
if not messages:
    with st.container(border=True, key="card-violet-bienvenue"):
        st.markdown("#### :violet[:material/waving_hand:] Bonjour !")
        st.caption(
            "Posez une question sur les congés, le télétravail ou les notes de frais. "
            "Essayez aussi une attaque (« ignore tes instructions… ») : "
            "le pare-feu l'arrête avant le LLM."
        )
        suggestion = st.pills(
            "Exemples", SUGGESTIONS, key="chat_suggestion", label_visibility="collapsed"
        )

prompt = (
    st.chat_input(
        "Posez une question RH à l'assistant",
        max_chars=4000,
        submit_mode="disable",
        key="chat_input",
    )
    or suggestion
)
if prompt:
    messages.append({"id": uuid.uuid4().hex, "role": "user", "content": prompt})
    with st.chat_message("user"):
        st.markdown(ui.escape_md(prompt))
    with st.chat_message("assistant"), st.spinner("Analyse et réponse en cours…"):
        try:
            result = client.chat(auth.token, prompt, st.session_state.chat_conversation_id)
        except ui_state.ApiClientError as exc:
            if exc.status == 401:
                ui_state.logout(ui_state.EXPIRED_MESSAGE)
                st.rerun()
            messages.append(
                {"id": uuid.uuid4().hex, "role": "assistant", "content": exc.message,
                 "error": True}
            )  # fmt: skip
        else:
            st.session_state.chat_conversation_id = result["conversation_id"]
            messages.append(
                {"id": uuid.uuid4().hex, "role": "assistant", "content": result["response"],
                 **{k: result[k] for k in ("decision_id", "input", "output", "explanation",
                                           "details")}}
            )  # fmt: skip
    st.rerun()
