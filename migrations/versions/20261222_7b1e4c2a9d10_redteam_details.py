"""Red Team Lab (E11) : détail des résultats et auteur des campagnes.

Révision : 7b1e4c2a9d10
Précédente : 2fc6e2013d03
Créée le : 2026-12-22
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "7b1e4c2a9d10"
down_revision: str | None = "2fc6e2013d03"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # batch_alter_table : SQLite (tests) ne sait pas ajouter une clé étrangère par ALTER.
    with op.batch_alter_table("redteam_campaigns") as batch:
        batch.add_column(sa.Column("attack_set", sa.String(64), nullable=True))
        batch.add_column(sa.Column("created_by", sa.Uuid(), nullable=True))
        batch.create_foreign_key("fk_redteam_campaigns_created_by", "users", ["created_by"], ["id"])
    with op.batch_alter_table("redteam_results") as batch:
        batch.add_column(sa.Column("attack_id", sa.String(40), nullable=True))
        batch.add_column(sa.Column("language", sa.String(8), nullable=True))
        batch.add_column(sa.Column("technique", sa.String(32), nullable=True))
        batch.add_column(sa.Column("stage", sa.String(16), nullable=True))
        batch.add_column(sa.Column("leak", sa.Boolean(), nullable=False, server_default=sa.false()))
        batch.create_index(op.f("ix_redteam_results_attack_id"), ["attack_id"], unique=False)


def downgrade() -> None:
    with op.batch_alter_table("redteam_results") as batch:
        batch.drop_index(op.f("ix_redteam_results_attack_id"))
        for col in ("leak", "stage", "technique", "language", "attack_id"):
            batch.drop_column(col)
    with op.batch_alter_table("redteam_campaigns") as batch:
        batch.drop_constraint("fk_redteam_campaigns_created_by", type_="foreignkey")
        batch.drop_column("created_by")
        batch.drop_column("attack_set")
