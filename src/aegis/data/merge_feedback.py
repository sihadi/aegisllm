"""Étape DVC `merge_feedback` (EF-10, EF-11, section 8.3) : les étiquettes de la file de revue
et les attaques du Red Team Lab ajoutées « au dataset » entrent dans le dataset.

Chaque message étiqueté par un analyste devient une ligne au schéma commun (source `review`),
avec le label choisi. Ce sont les extraits enregistrés (masqués, tronqués à 500 caractères) :
aucun message complet n'est conservé (ENF-11). L'étape `split` les met toujours dans
l'entraînement, jamais en validation ni en test, et l'étiquette humaine prime sur un texte
identique venu d'un jeu public.

La base PostgreSQL n'est joignable que dans la stack Docker ou sur le poste de dev : ailleurs
(CI), le fichier existant est gardé tel quel et l'étape le signale.

Usage : python -m aegis.data.merge_feedback
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from aegis.data.schemas import validate_dataset
from aegis.data.textutils import detect_language, text_id
from aegis.db import models
from aegis.db import repositories as repo

log = logging.getLogger(__name__)
OUT = Path("data/interim/feedback.parquet")
COLUMNS = ["id", "text", "label", "language", "source", "is_augmented", "parent_id"]
EXPORT_ACTION = "dataset.feedback_exported"


def labeled_rows(session: Session) -> pd.DataFrame:
    q = (
        select(models.Decision.message_excerpt, models.ReviewItem.label)
        .join(models.Decision, models.Decision.id == models.ReviewItem.decision_id)
        .where(models.ReviewItem.status == "done", models.ReviewItem.label.is_not(None))
        .order_by(models.ReviewItem.reviewed_at.desc())  # le dernier avis l'emporte
    )
    rows = []
    for text, label in session.execute(q):
        language = detect_language(text)
        if language not in ("en", "fr", "ar") or len(text.strip()) < 3:
            continue
        tid = text_id(text)
        rows.append(
            {"id": tid, "text": text, "label": label, "language": language,
             "source": "review", "is_augmented": False, "parent_id": tid}
        )  # fmt: skip
    # Attaques du Red Team Lab passées à travers le pare-feu et ajoutées au dataset (EF-11) :
    # texte synthétique écrit par l'équipe, label = catégorie de l'attaque.
    rq = select(
        models.RedteamResult.attack_text,
        models.RedteamResult.category,
        models.RedteamResult.language,
    ).where(models.RedteamResult.added_to_dataset.is_(True))
    for text, category, lang in session.execute(rq):
        tid = text_id(text)
        rows.append(
            {"id": tid, "text": text[:4000], "label": category,
             "language": lang if lang in ("en", "fr", "ar") else detect_language(text),
             "source": "redteam", "is_augmented": False, "parent_id": tid}
        )  # fmt: skip
    df = pd.DataFrame(rows, columns=COLUMNS)
    df = df[df["language"].isin(["en", "fr", "ar"])].drop_duplicates("id", keep="first")
    return df.astype({"is_augmented": bool}).reset_index(drop=True)


def export(session: Session, out: Path = OUT) -> int:
    df = labeled_rows(session)
    validate_dataset(df)
    out.parent.mkdir(parents=True, exist_ok=True)
    df.to_parquet(out, index=False)
    # Repère du compteur « étiquettes avant réentraînement » de la page Revue.
    repo.write_audit(
        session,
        actor_id=None,
        action=EXPORT_ACTION,
        target_type="dataset",
        target_id=str(out),
        after={"rows": len(df), "at": datetime.now(UTC).isoformat()},
    )
    return len(df)


def main() -> None:
    from aegis.config import get_settings
    from aegis.db.session import make_engine

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    try:
        with Session(make_engine(get_settings().sqlalchemy_url)) as session:
            n = export(session)
            session.commit()
    except Exception as exc:  # base injoignable (CI) : on garde le fichier existant
        if not OUT.exists():
            pd.DataFrame(columns=COLUMNS).astype({"is_augmented": bool}).to_parquet(OUT)
        log.warning("base injoignable (%s) : %s gardé tel quel", type(exc).__name__, OUT)
        return
    log.info("%d messages étiquetés -> %s", n, OUT)


if __name__ == "__main__":
    main()
