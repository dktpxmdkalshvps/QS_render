"""Separate opening bars and daily prices."""
from alembic import op
import sqlalchemy as sa
revision="202612130001"
down_revision="202605150001"
branch_labels=None
depends_on=None

def upgrade():
    for table in ("opening_bars","daily_prices"):
        op.create_table(table,
            sa.Column("id",sa.Integer(),primary_key=True),
            sa.Column("ticker",sa.String(32),nullable=False),
            sa.Column("session_date",sa.Date(),nullable=False),
            *[sa.Column(c,sa.Numeric(24,8),nullable=False) for c in ("open","high","low","close")],
            sa.Column("volume",sa.BigInteger(),nullable=False),
            sa.Column("observed_at",sa.DateTime(timezone=True),nullable=False),
            sa.Column("fetched_at",sa.DateTime(timezone=True),nullable=False),
            sa.Column("source",sa.String(64),nullable=False),
            sa.UniqueConstraint("ticker","session_date","source",name=f"uq_{table}_session_source"),
            sa.CheckConstraint("low > 0 AND low <= open AND low <= close AND high >= open AND high >= close AND volume >= 0",name=f"ck_{table}_ohlcv"),
            sa.CheckConstraint("observed_at <= fetched_at",name=f"ck_{table}_time"))
def downgrade():
    op.drop_table("daily_prices")
    op.drop_table("opening_bars")

