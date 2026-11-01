"""Exact financial attribution in PostgreSQL NUMERIC, never rounded division."""

from decimal import Decimal

from sqlalchemy import Numeric, case, func, select, type_coerce
from sqlalchemy.sql.selectable import CTE


def apportion(rows: CTE, *, partition: tuple[str, ...], key: str, name: str) -> CTE:
    """Split each pool's amount over positive weights; UUID breaks remainder ties.

    Callers supply one amount per partition, positive weights and unique keys.
    Integer div/mod avoid PostgreSQL division rounding near a unit boundary.
    """
    weights = select(
        rows,
        func.sum(type_coerce(rows.c.weight, Numeric()) * 10000)
        .over(partition_by=[rows.c[column] for column in partition])
        .label("weight_units"),
    ).cte(name + "_weights")
    numerator = (
        type_coerce(weights.c.amount, Numeric())
        * 10000
        * type_coerce(weights.c.weight, Numeric())
        * 10000
    )
    quotients = select(
        weights,
        func.div(numerator, weights.c.weight_units).label("units"),
        func.mod(numerator, weights.c.weight_units).label("remainder"),
    ).cte(name + "_quotients")
    grouped = [quotients.c[column] for column in partition]
    ranked = select(
        quotients,
        func.row_number()
        .over(
            partition_by=grouped,
            order_by=(quotients.c.remainder.desc(), quotients.c[key]),
        )
        .label("rank"),
        (
            type_coerce(quotients.c.amount, Numeric()) * 10000
            - func.sum(quotients.c.units).over(partition_by=grouped)
        ).label("remaining"),
    ).cte(name + "_ranked")
    return select(
        *(ranked.c[column.name] for column in rows.c),
        type_coerce(
            (ranked.c.units + case((ranked.c.rank <= ranked.c.remaining, 1), else_=0))
            * Decimal("0.0001"),
            Numeric(),
        ).label("share"),
    ).cte(name)
