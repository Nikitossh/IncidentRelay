"""Store optional shift confirmations independently of paging."""

from app.db import init_database
from app.modules.db.models import ShiftEvent


def upgrade():
    init_database().create_tables([ShiftEvent], safe=True)


def downgrade():
    db = init_database()
    if db.table_exists(ShiftEvent._meta.table_name) and ShiftEvent.select().exists():
        raise RuntimeError("Cannot drop shift history")
    db.drop_tables([ShiftEvent], safe=True)
