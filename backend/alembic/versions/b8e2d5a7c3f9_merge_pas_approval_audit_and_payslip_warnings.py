"""merge: PAS approval audit (a9d4c6e2f1b8) and payslip calculation warnings (c4e8a2d6f1b3)

Revision ID: b8e2d5a7c3f9
Revises: c4e8a2d6f1b3, a9d4c6e2f1b8
Create Date: 2026-12-07 00:00:00.000000

Both revisions grew from f7c3a9e1d5b2 on different branches (nikhil and main). They touch different tables, so this is a pure merge: no schema change.
"""
from typing import Sequence, Union

revision: str = 'b8e2d5a7c3f9'
down_revision: Union[str, Sequence[str], None] = ('c4e8a2d6f1b3', 'a9d4c6e2f1b8')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
