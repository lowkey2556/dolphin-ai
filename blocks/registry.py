"""Block registry: Person A's implementation of contracts.list_blocks."""

from contracts.models import BlockSpec
from blocks.specs import BLOCK_SPECS


def list_blocks() -> list[BlockSpec]:
    return [spec.model_copy(deep=True) for spec in BLOCK_SPECS]


def get_block(block_type: str) -> BlockSpec:
    for spec in BLOCK_SPECS:
        if spec.type == block_type:
            return spec.model_copy(deep=True)
    raise KeyError(f"Unknown block type: {block_type}")
