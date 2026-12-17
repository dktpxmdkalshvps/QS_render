"""Historical price observations and resumable per-symbol checkpoints."""
from alembic import op
import sqlalchemy as sa
revision="202612130002"
down_revision="202612130001"
branch_labels=None
depends_on=None

def upgrade():
    for name in ("adjusted_close","dividends","stock_splits","capital_gains"):
        op.add_column("daily_prices",sa.Column(name,sa.Numeric(24,8),nullable=True))
    op.create_table("backfill_checkpoints",
        sa.Column("id",sa.Integer(),primary_key=True),
        sa.Column("run_key",sa.String(64),nullable=False),
        sa.Column("ticker",sa.String(32),nullable=False),
        sa.Column("start_date",sa.Date(),nullable=False),
        sa.Column("end_date",sa.Date(),nullable=False),
        sa.Column("source",sa.String(64),nullable=False),
        sa.Column("row_count",sa.Integer(),nullable=False),
        sa.Column("completed_at",sa.DateTime(timezone=True),nullable=False),
        sa.UniqueConstraint("run_key","ticker",name="uq_backfill_checkpoint"),
        sa.CheckConstraint("row_count > 0 AND start_date <= end_date",name="ck_backfill_range"))
def downgrade():
    op.drop_table("backfill_checkpoints")
    for name in ("capital_gains","stock_splits","dividends","adjusted_close"):
        op.drop_column("daily_prices",name)

