import re

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

counters = sa.table(
    "identifier_counters",
    sa.column("prefix", sa.String(20)),
    sa.column("last_value", sa.BigInteger()),
)


def create_identifier_counters(sources: dict[str, str]) -> None:
    from alembic import op

    table = op.create_table(
        "identifier_counters",
        sa.Column("prefix", sa.String(20), primary_key=True),
        sa.Column("last_value", sa.BigInteger(), nullable=False),
        sa.CheckConstraint("last_value >= 0", name="identifier_counter_non_negative"),
    )
    for prefix, table_name in sources.items():
        source = sa.table(table_name, sa.column("external_id", sa.String()))
        pattern = rf"^{re.escape(prefix)}([0-9]{{1,18}})$"
        numeric = sa.func.substring(source.c.external_id, pattern).cast(sa.BigInteger)
        values = sa.select(sa.literal(prefix), sa.func.coalesce(sa.func.max(numeric), 0))
        op.execute(sa.insert(table).from_select(["prefix", "last_value"], values))


async def allocate_identifier(
    session: AsyncSession, prefix: str, requested: str | None = None
) -> str:
    """Reserve a generated number or advance past an explicit number in the same transaction."""
    number = None
    if requested is not None:
        suffix = requested.removeprefix(prefix)
        if suffix == requested or re.fullmatch(r"[0-9]{1,18}", suffix) is None:
            return requested
        number = int(suffix)

    statement = insert(counters).values(prefix=prefix, last_value=1 if number is None else number)
    if number is None:
        next_value = counters.c.last_value + 1
    else:
        next_value = sa.func.greatest(counters.c.last_value, statement.excluded.last_value)
    reserved = await session.scalar(
        statement.on_conflict_do_update(
            index_elements=[counters.c.prefix], set_={"last_value": next_value}
        ).returning(counters.c.last_value)
    )
    assert reserved is not None
    return requested if requested is not None else f"{prefix}{reserved:03d}"
