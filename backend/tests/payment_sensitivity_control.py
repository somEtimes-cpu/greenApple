"""Child-process-only mutations; real SQL/auth, exact restoration in finally."""

import ast
import hashlib
import inspect
import json
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Annotated, Any
from uuid import UUID

import payment_method_support as support
from pydantic import ConfigDict, Field, TypeAdapter
from sqlalchemy import select
from test_payment_method_schema_postgres import inventory

from app import payment_method_http as boundary
from app import payment_method_service as service
from app.models import PaymentMethod
from app.payment_method_contracts import CardCreate, CashCreate


class Unscoped(ast.NodeTransformer):
    def visit_Compare(self, node: ast.Compare) -> ast.AST:
        if (
            isinstance(node.left, ast.Attribute)
            and isinstance(node.left.value, ast.Name)
            and node.left.value.id == "PaymentMethod"
            and node.left.attr == "ledger_id"
        ):
            return ast.copy_location(ast.Constant(value=True), node)
        return self.generic_visit(node)


@contextmanager
def weaken(setup: Any, monkeypatch: Any, kind: str) -> Iterator[None]:
    scenario, _, client, _ = setup
    engine = scenario.engine
    schema = inventory(engine)
    source_path = Path(inspect.getfile(service))
    digest = hashlib.sha256(source_path.read_bytes()).digest()
    # Successful mutant POSTs still need real INSERT + completed201 + committed
    # row evidence. Unknown/failed candidates never enter this cleanup registry.
    with support.methods(scenario) as owned, monkeypatch.context() as patch:
        if kind == "list":
            original_setup = support.Methods.commit_method

            def record(owned_setup: Any, **metadata: Any) -> UUID:
                key = original_setup(owned_setup, **metadata)
                if metadata["ledger_id"] == setup[1].b.ledger_id:
                    import os

                    path = Path(os.environ["PEI_PAYMENT_MUTANT_IDS"])
                    keys = json.loads(path.read_text()) if path.read_text() else []
                    keys.extend(
                        [str(setup[1].b.user_id), str(setup[1].b.ledger_id), str(key)]
                    )
                    path.write_text(json.dumps(keys))
                return key

            patch.setattr(support.Methods, "commit_method", record)
        native = client.post

        def post(*args: Any, **kwargs: Any) -> Any:
            with support.insert_witness(
                client.app.state.provisioning_engine
            ) as witness:
                response = native(*args, **kwargs)
                if response.status_code == 201:
                    response.read()
                    key = UUID(response.json()["id"])
                    support.ensure(
                        witness.allocations == witness.inserts == 1
                        and witness.key == key
                    )
                    with engine.connect() as observer:
                        ledger = observer.scalar(
                            select(PaymentMethod.ledger_id).where(
                                PaymentMethod.id == key
                            )
                        )
                    support.ensure(ledger in scenario._ledgers)
                    owned._ids.append(key)
                return response

        patch.setattr(client, "post", post)
        index_dropped = check_dropped = False
        try:
            if kind in {"list", "target"}:
                names = (
                    ("list_payment_methods",)
                    if kind == "list"
                    else (
                        "_target",
                        "update_payment_method",
                        "deactivate_payment_method",
                    )
                )
                namespace = dict(vars(service))
                for name in names:
                    tree = Unscoped().visit(
                        ast.parse(inspect.getsource(getattr(service, name)))
                    )
                    ast.fix_missing_locations(tree)
                    exec(compile(tree, inspect.getfile(service), "exec"), namespace)
                for name in names:
                    patch.setattr(service, name, namespace[name])
                if kind == "list":
                    patch.setattr(
                        boundary,
                        "list_payment_methods",
                        namespace["list_payment_methods"],
                    )
                else:
                    patch.setattr(
                        boundary,
                        "update_payment_method",
                        namespace["update_payment_method"],
                    )
                    patch.setattr(
                        boundary,
                        "deactivate_payment_method",
                        namespace["deactivate_payment_method"],
                    )
            elif kind == "extra":

                class WeakCash(CashCreate):
                    model_config = ConfigDict(frozen=True, strict=True, extra="ignore")

                class WeakCard(CardCreate):
                    model_config = ConfigDict(frozen=True, strict=True, extra="ignore")

                patch.setattr(
                    boundary,
                    "_CREATE",
                    TypeAdapter(
                        Annotated[WeakCash | WeakCard, Field(discriminator="type")]
                    ),
                )
            elif kind == "digits":

                class WeakDigits(CardCreate):
                    last_four: str

                patch.setattr(
                    boundary,
                    "_CREATE",
                    TypeAdapter(
                        Annotated[CashCreate | WeakDigits, Field(discriminator="type")]
                    ),
                )
            elif kind == "merged":
                patch.setattr(service, "validate_descriptors", lambda **kwargs: None)
            elif kind == "database_digits":
                with engine.begin() as connection:
                    connection.exec_driver_sql(
                        "ALTER TABLE payment_methods DROP CONSTRAINT "
                        "ck_payment_methods_type_metadata"
                    )
                check_dropped = True
            elif kind == "cash":
                with engine.begin() as connection:
                    connection.exec_driver_sql(
                        "DROP INDEX ux_payment_methods_ledger_cash"
                    )
                index_dropped = True
            elif kind == "premature":
                original = boundary._run

                async def premature(request: Any, operation: Any) -> Any:
                    getattr(boundary, "Response")(status_code=200)
                    return await original(request, operation)

                patch.setattr(boundary, "_run", premature)
            yield
        finally:
            owned.cleanup()
            if index_dropped:
                with engine.begin() as connection:
                    connection.exec_driver_sql(
                        "CREATE UNIQUE INDEX ux_payment_methods_ledger_cash "
                        "ON payment_methods (ledger_id) WHERE type='cash'"
                    )
            if check_dropped:
                with engine.begin() as connection:
                    connection.exec_driver_sql(
                        "ALTER TABLE payment_methods ADD CONSTRAINT "
                        "ck_payment_methods_type_metadata CHECK "
                        "((type = 'cash' AND last_four IS NULL AND network IS NULL "
                        "AND institution IS NULL) OR (type = 'card' "
                        "AND last_four IS NOT NULL AND length(last_four) = 4 AND "
                        "replace(replace(replace(replace(replace(replace(replace("
                        "replace(replace(replace(last_four,'0',''),'1',''),'2',''),"
                        "'3',''),'4',''),'5',''),'6',''),'7',''),'8',''),'9','')=''))"
                    )
            support.ensure(inventory(engine) == schema)
            support.ensure(hashlib.sha256(source_path.read_bytes()).digest() == digest)
            import os

            Path(os.environ["PEI_PAYMENT_RESTORED"]).write_text("restored")


def exercise(setup: Any, monkeypatch: Any, kind: str) -> None:
    import test_payment_method_concurrency_postgres as concurrency
    import test_payment_method_http as http
    import test_payment_method_isolation_postgres as isolation
    import test_payment_method_schema_postgres as schema

    if kind == "list":
        isolation.test_exact_lists_and_wrong_ledger_matrix(setup)
    elif kind == "target":
        isolation.test_foreign_child_matches_missing_and_preserves_complete_state(
            setup, method="PATCH", kind="active_card"
        )
    elif kind == "extra":
        http.test_forbidden_fields_rejected_without_writes(setup, extra="cvv")
    elif kind == "digits":
        http.test_invalid_digits_are_rejected_before_payment_sql(setup)
    elif kind == "merged":
        http.test_locked_descriptor_overflow_preserves_all_state(setup)
    elif kind == "database_digits":
        schema.test_authoritative_metadata_constraints(setup[0].engine)
    elif kind == "cash":
        concurrency.test_cash_insert_overlap_and_independent_ledger_progress(
            setup, rollback=False
        )
    elif kind == "premature":
        http.test_http_success_waits_for_confirmed_commit(
            setup, method="DELETE", failure="none", monkeypatch=monkeypatch
        )
