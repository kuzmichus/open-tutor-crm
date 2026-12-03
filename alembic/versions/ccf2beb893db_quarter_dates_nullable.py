"""quarter dates nullable

Revision ID: ccf2beb893db
Revises: d09778c5553f
Create Date: 2026-12-03 18:47:48.224443

Пустая дата окончания четверти — легальное состояние: репетитор может не
вести учебный год по четвертям. Тогда пресет «До конца N четв.» не
показывается, а серия создаётся без даты окончания. На SQLite ALTER COLUMN
не поддерживается, поэтому колонки меняются через batch-режим.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'ccf2beb893db'
down_revision: Union[str, Sequence[str], None] = 'd09778c5553f'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_QUARTERS = ('quarter1_end', 'quarter2_end', 'quarter3_end', 'quarter4_end')

# Дефолты нужны только для отката: NOT NULL-колонка не может хранить NULL,
# поэтому пустые четверти заполняются прежними значениями из модели.
_DEFAULTS = {
    'quarter1_end': '10-25',
    'quarter2_end': '12-25',
    'quarter3_end': '03-20',
    'quarter4_end': '05-25',
}


def upgrade() -> None:
    """Разрешает пустые даты окончания четвертей."""
    with op.batch_alter_table('tutor_settings') as batch_op:
        for column in _QUARTERS:
            batch_op.alter_column(
                column,
                existing_type=sa.String(length=5),
                nullable=True,
            )


def downgrade() -> None:
    """Возвращает NOT NULL, заполняя пустые четверти дефолтами."""
    for column, default in _DEFAULTS.items():
        op.execute(
            f"UPDATE tutor_settings SET {column} = '{default}' "
            f"WHERE {column} IS NULL"
        )
    with op.batch_alter_table('tutor_settings') as batch_op:
        for column in _QUARTERS:
            batch_op.alter_column(
                column,
                existing_type=sa.String(length=5),
                nullable=False,
            )
