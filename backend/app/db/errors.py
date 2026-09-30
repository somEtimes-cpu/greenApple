import psycopg
from sqlalchemy.exc import DBAPIError


def database_unavailable(
    error: DBAPIError, *, during_acquisition: bool = False
) -> bool:
    """Recognize transient database failures without inspecting private messages."""
    state = getattr(error.orig, "sqlstate", None)
    return (
        isinstance(state, str)
        and (
            state.startswith("08")
            or state
            in {
                "55P03",
                "57014",
                "40P01",
                "40001",
                "57P01",
                "57P02",
                "57P03",
                "53300",
                "53400",
            }
        )
        or (
            state is None
            and (during_acquisition or error.connection_invalidated)
            and isinstance(
                error.orig, (psycopg.OperationalError, psycopg.InterfaceError)
            )
        )
    )
