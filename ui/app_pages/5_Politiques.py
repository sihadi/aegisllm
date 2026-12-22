"""Politiques (EF-12, EF-13), admin : mode, comportement en panne, protections, seuils ; simulateur
sur les 7 derniers jours ; « Essayer en observation » et « Appliquer » (avec confirmation si la
politique bloque). Chaque enregistrement crée une nouvelle version ; l'ancienne est conservée.
"""

from __future__ import annotations

from typing import Any

import pandas as pd
import streamlit as st

import ui_components as ui
import ui_state

auth = ui_state.require_role("admin")
client = ui_state.get_client()
PROTECTIONS = {
    "injection": "Injection", "jailbreak": "Jailbreak", "extraction": "Extraction",
    "auto_decode": "Décodage automatique", "conversation": "Conversation entière",
    "canary": "Canary token", "pii": "Masquage des données personnelles",
    "auto_harden": "Durcir automatiquement (comportement anormal)",
}  # fmt: skip

FAIL_MODES = {"fail_closed": "Bloquer (fail closed)", "fail_open": "Laisser passer (fail open)"}

ui.page_header(
    "Politiques",
    "Seuils, protections et mode de chaque application, versionnés et simulés avant application.",
    ":material/policy:",
)
if flash := st.session_state.pop("policy_flash", None):
    st.success(flash, icon=":material/check_circle:")

policies: list[dict[str, Any]] | None = ui_state.api_call(client.get, auth.token, "/policies")
if not policies:
    st.stop()
active = next((p for p in policies if p["applications"]), policies[0])
names = [p["name"] for p in policies]
name = st.selectbox("Politique", names, index=names.index(active["name"]), key="policy_name")
policy = next(p for p in policies if p["name"] == name)
st.caption(
    f"Version {policy['version']} · "
    + (f"protège : {', '.join(policy['applications'])}" if policy["applications"]
       else "n'est appliquée à aucune application")
)  # fmt: skip

with st.form("policy_form", border=True):
    c1, c2 = st.columns(2)
    mode = c1.segmented_control(
        "Mode", ["blocage", "observation"], default=policy["mode"],
        format_func=lambda m: {"blocage": "Blocage", "observation": "Observation"}[m],
        help="Observation : tout est analysé et enregistré, mais rien n'est bloqué.",
    )  # fmt: skip
    fail = c2.segmented_control(
        "Si le classifieur est en panne", ["fail_closed", "fail_open"], default=policy["fail_mode"],
        format_func=lambda f: FAIL_MODES[f],
    )  # fmt: skip
    sanitize, block = st.slider(
        "Seuils : nettoyer à partir de… / bloquer à partir de…", 0.0, 1.0,
        (float(policy["sanitize_threshold"]), float(policy["block_threshold"])), step=0.05,
    )  # fmt: skip
    prot = policy["protections"]
    cols = st.columns(2)
    chosen = {k: cols[i % 2].toggle(label, value=bool(prot.get(k, False)), key=f"p_{k}")
              for i, (k, label) in enumerate(PROTECTIONS.items())}  # fmt: skip
    behavior = st.slider(
        "Seuil d'alerte du comportement anormal", 0.0, 1.0,
        float(prot.get("behavior_threshold", 0.7)), step=0.05,
    )  # fmt: skip
    saved = st.form_submit_button("Enregistrer une nouvelle version", type="primary")

candidate = {
    "name": policy["name"], "version": policy["version"], "mode": mode or policy["mode"],
    "fail_mode": fail or policy["fail_mode"], "sanitize_threshold": sanitize,
    "block_threshold": block,
    "protections": {**prot, **chosen, "behavior_threshold": behavior},
}  # fmt: skip
if saved:
    new = ui_state.api_call(client.send, auth.token, "PUT", f"/policies/{policy['id']}", candidate)
    if new:
        st.session_state["policy_flash"] = f"Version {new['version']} enregistrée (non appliquée)."
        st.rerun()

st.subheader("Simulateur (7 derniers jours)", anchor=False)
st.caption("Rejoue les décisions enregistrées avec la version affichée, sans rien changer.")
if st.button("Simuler cette version", icon=":material/science:", key="simulate"):
    st.session_state["simulation"] = ui_state.api_call(
        client.send, auth.token, "POST", f"/policies/{policy['id']}/simulate", {}
    )
sim = st.session_state.get("simulation")
if sim and sim.get("simulated_version") == policy["version"]:
    with st.container(horizontal=True):
        ui.kpi("Décisions rejouées", sim["total"], accent="violet", icon=":material/replay:")
        ui.kpi("Décisions modifiées", sim["changed"], accent="cyan", icon=":material/swap_horiz:")
        ui.kpi(
            "Attaques bloquées",
            sim["simulated"]["blocked_attacks"],
            sim["delta_blocked_attacks"],
            accent="magenta",
            icon=":material/block:",
        )
        ui.kpi("Faux blocages", sim["simulated"]["false_blocks"], sim["delta_false_blocks"],
               delta_color="inverse", accent="amber", icon=":material/report:")  # fmt: skip
    table = pd.DataFrame(
        {f"Actuelle ({sim['current_version']})": sim["current"],
         f"Simulée ({sim['simulated_version']})": sim["simulated"]}
    ).rename(index={"blocked_attacks": "Attaques bloquées", "false_blocks": "Faux blocages",
                    "ALLOW": "Autorisés", "SANITIZE": "Nettoyés",
                    "BLOCK": "Bloqués"})  # fmt: skip
    st.dataframe(table)
    counts = f"{sim['labeled_attacks']} attaques, {sim['labeled_legit']} légitimes"
    st.caption(f"Attaques et faux blocages : sur les messages étiquetés dans la file de revue "
               f"({counts}).")  # fmt: skip
    if sim["not_replayable"]:
        st.warning("Non rejoué (il faudrait les messages complets, que l'on ne garde pas) : "
                   + ", ".join(sim["not_replayable"]) + ".", icon=":material/info:")  # fmt: skip


def apply(policy_id: str, observation: bool) -> None:
    target = policy_id
    if observation and policy["mode"] != "observation":
        trial = ui_state.api_call(client.send, auth.token, "PUT", f"/policies/{policy_id}",
                                  {**candidate, "mode": "observation"})  # fmt: skip
        if not trial:
            return
        target = trial["id"]
    done = ui_state.api_call(client.send, auth.token, "POST", f"/policies/{target}/apply", {})
    if done:
        st.session_state["policy_flash"] = f"Version {done['version']} appliquée à l'Assistant RH."
        st.rerun()


@st.dialog("Appliquer en mode blocage")
def confirm_apply(policy_id: str, version: str) -> None:
    st.write(f"Appliquer **{version}** à l'Assistant RH ? Les messages au-dessus du seuil seront "
             "bloqués dès la requête suivante.")  # fmt: skip
    if st.button("Appliquer", type="primary", key="apply_confirm"):
        apply(policy_id, observation=False)


st.subheader("Appliquer", anchor=False)
with st.container(horizontal=True):
    if st.button(
        "Essayer en observation",
        icon=":material/visibility:",
        key="try_obs",
        help="Crée une version en mode observation et l'applique : rien n'est bloqué.",
    ):
        apply(policy["id"], observation=True)  # fmt: skip
    if st.button("Appliquer…", type="primary", key="apply_open"):
        if policy["mode"] == "blocage":
            confirm_apply(policy["id"], policy["version"])
        else:
            apply(policy["id"], observation=False)
