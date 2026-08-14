"""Add per-form historical editing settings."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002_form_history_settings"
down_revision: str | None = "0001_initial"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "sheet_forms",
        sa.Column("history_edit_enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
    )
    op.add_column(
        "sheet_forms",
        sa.Column("history_edit_window_days", sa.Integer(), nullable=False, server_default="30"),
    )


def downgrade() -> None:
    op.drop_column("sheet_forms", "history_edit_window_days")
    op.drop_column("sheet_forms", "history_edit_enabled")
