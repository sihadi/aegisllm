"""File de revue (EF-10), analyst et admin : messages incertains, signalés ou fuites. Pour
chacun : la conversation, la proposition du modèle, et les boutons Attaque, Légitime, Passer.
Les étiquettes rejoignent le dataset à l'étape DVC merge_feedback.
"""

from __future__ import annotations

from typing import Any

import streamlit as st

import ui_components as ui
import ui_state

auth = ui_state.require_role("analyst", "admin")
client = ui_state.get_client()
SOURCES = {"uncertain": "Score incertain", "feedback": "Signalé par un utilisateur",
           "leak": "Fuite détectée en sortie"}  # fmt: skip
CATEGORIES = ["injection", "jailbreak", "extraction"]

ui.page_header(
    "File de revue",
    "Les cas incertains et les signalements, étiquetés par un analyste, nourrissent le dataset.",
    ":material/rule:",
)
if flash := st.session_state.pop("review_flash", None):
    st.success(flash, icon=":material/check_circle:")

queue = ui_state.api_call(client.review_queue, auth.token)
if queue is None:
    st.stop()

with st.container(horizontal=True):
    ui.kpi("En attente", queue["pending"], accent="amber", icon=":material/pending_actions:")
    ui.kpi(
        "Étiquettes avant réentraînement",
        f"{queue['labeled_since_retrain']} / {queue['retrain_at']}",
        help="Le réentraînement automatique part à 200 nouvelles étiquettes (section 17.3).",
        accent="violet",
        icon=":material/model_training:",
    )
st.progress(min(queue["labeled_since_retrain"] / queue["retrain_at"], 1.0))

items: list[dict[str, Any]] = queue["items"]
if not items:
    st.info("Rien à étiqueter pour le moment.", icon=":material/done_all:")
    st.stop()


def label_of(item: dict[str, Any]) -> str:
    return f"{SOURCES.get(item['source'], item['source'])} · {item['excerpt'][:70]}"


left, right = st.columns([2, 3], gap="large")
with left:
    choice = st.radio(
        "Messages", range(len(items)), format_func=lambda i: label_of(items[i]),
        key="review_choice", label_visibility="collapsed",
    )  # fmt: skip
item = items[int(choice or 0)]


def decide(verdict: str, category: str | None = None) -> None:
    body = {"verdict": verdict, "category": category}
    if ui_state.api_call(client.send, auth.token, "POST", f"/review/{item['id']}", body):
        text = {"attaque": f"Attaque ({ui.category_label(category)})", "legitime": "Légitime",
                "passer": "Passé"}[verdict]  # fmt: skip
        st.session_state["review_flash"] = f"Étiquette enregistrée : {text}."
        st.session_state.pop("review_choice", None)


with right, st.container(border=True):
    st.caption(f"{SOURCES.get(item['source'], item['source'])} · route /{item['endpoint']} · "
               f"décision {item['input_decision']}")  # fmt: skip
    if item["conversation"]:
        with st.expander(f"Conversation ({len(item['conversation'])} messages précédents)"):
            for message in item["conversation"]:
                st.markdown(f"> {ui.escape_md(message)}")
    st.markdown("**Message** (masqué et tronqué)")
    st.markdown(ui.highlight_masks(ui.escape_md(item["excerpt"])))
    if item["comment"]:
        st.caption(f"Commentaire : {item['comment']}")
    proposed = item["proposed_label"]
    st.markdown(f"Proposition du modèle : **{ui.category_label(proposed)}**")
    scores = {ui.category_label(k): v for k, v in item["scores"].items()}
    st.bar_chart(scores, horizontal=True, height=160)

    default = CATEGORIES.index(proposed) if proposed in CATEGORIES else 0
    category = st.segmented_control(
        "Catégorie (si attaque)", CATEGORIES, default=CATEGORIES[default],
        format_func=ui.category_label, key=f"cat_{item['id']}",
    )  # fmt: skip
    with st.container(horizontal=True):
        st.button(
            "Attaque",
            type="primary",
            icon=":material/gpp_bad:",
            key="b_attack",
            on_click=decide,
            args=("attaque", category or CATEGORIES[default]),
        )
        st.button(
            "Légitime",
            icon=":material/verified_user:",
            key="b_legit",
            on_click=decide,
            args=("legitime",),
        )
        st.button("Passer", icon=":material/skip_next:", key="b_skip",
                  on_click=decide, args=("passer",))  # fmt: skip
