"""location code_sort

Revision ID: a7d4aa3f5d6f
Revises: 7936df950d8e
Create Date: 2026-12-15 20:59:02.376100

"""
import re

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'a7d4aa3f5d6f'
down_revision = '7936df950d8e'
branch_labels = None
depends_on = None





_NATURAL_DIGITS = re.compile(r'(\d+)', re.ASCII)
_NATURAL_PAD = 12


def _natural_sort_key(value):
    if not value:
        return ''
    parts = _NATURAL_DIGITS.split(value.strip().lower())
    return ''.join(p.zfill(_NATURAL_PAD) if i % 2 else p for i, p in enumerate(parts))


def upgrade():
    op.add_column('locations', sa.Column('code_sort', sa.Text(), nullable=False, server_default=''))

    conn = op.get_bind()
    rows = conn.execute(sa.text('SELECT id, code FROM locations')).fetchall()
    if rows:
        conn.execute(
            sa.text('UPDATE locations SET code_sort = :code_sort WHERE id = :id'),
            [{'id': r.id, 'code_sort': _natural_sort_key(r.code)} for r in rows],
        )

    op.create_index(
        'ix_locations_institution_parent_sort',
        'locations',
        ['institution_id', 'parent_id', 'code_sort'],
    )


def downgrade():
    op.drop_index('ix_locations_institution_parent_sort', table_name='locations')
    op.drop_column('locations', 'code_sort')