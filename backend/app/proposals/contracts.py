"""Explicit review input, separate from the model's proposed enrichment."""

from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.transactions.contracts import TransactionCreate, WireUUID


class ConfirmedProposalItem(BaseModel):
    model_config = ConfigDict(
        extra="forbid", strict=True, hide_input_in_errors=True, frozen=True
    )

    item_order: int = Field(ge=0, lt=500)
    category_id: WireUUID | None


class ProposalAccept(TransactionCreate):
    items: list[ConfirmedProposalItem] = Field(default_factory=list, max_length=500)

    @model_validator(mode="after")
    def unique_orders(self) -> Self:
        if len({item.item_order for item in self.items}) != len(self.items):
            raise ValueError("Duplicate item order")
        return self
