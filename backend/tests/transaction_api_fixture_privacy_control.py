"""Disposable faults at the actual PEI-024 fixture boundary."""

from typing import Any

from sqlalchemy import event
from tenant_support import TenantScenario


def install(item: Any, state: Any) -> None:
    import transaction_api_support as support

    if state.case == "setup":
        original = TenantScenario.insert_category
        calls = [0]

        def insert(self: Any, connection: Any, **values: Any) -> Any:
            result = original(self, connection, **values)
            state.remember((result, values["ledger_id"]))
            state.remember(tuple(self._users))
            state.remember(connection.engine.url.render_as_string(hide_password=False))
            calls[0] += 1
            if calls[0] == 2:
                state.armed = state.detected = True
                state.save()
                raise RuntimeError("Private setup fault " + str(result))
            return result

        state.patch.setattr(TenantScenario, "insert_category", insert)
        return

    original_cleanup = support.AggregateOwnership.cleanup

    def cleanup(self: Any) -> None:
        state.remember(support.snapshot_aggregate_database(self.scenario.engine).rows)
        state.remember(self.scenario.engine.url.render_as_string(hide_password=False))
        fired = [False]

        def fault(
            connection: Any,
            cursor: Any,
            statement: Any,
            parameters: Any,
            context: Any,
            executemany: Any,
        ) -> None:
            if (
                not fired[0]
                and context.isdelete
                and context.compiled.statement.table.name == "transaction_allocations"
            ):
                fired[0] = True
                state.armed = state.detected = True
                state.save()
                connection.exec_driver_sql("SELECT 1 / 0")

        event.listen(self.scenario.engine, "before_cursor_execute", fault)
        try:
            original_cleanup(self)
        finally:
            event.remove(self.scenario.engine, "before_cursor_execute", fault)

    state.patch.setattr(support.AggregateOwnership, "cleanup", cleanup)
    if state.case == "fixture_boundary":
        # Restore vulnerable raw-generator behavior only in this child process.
        def vulnerable(request: Any) -> Any:
            setup = support._prepare(request)
            try:
                yield setup
            finally:
                setup._stack.close()

        definition = item._fixtureinfo.name2fixturedefs["transaction_api_setup"][-1]
        state.patch.setattr(definition, "func", vulnerable)
