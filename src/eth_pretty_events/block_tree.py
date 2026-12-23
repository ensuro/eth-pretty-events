from dataclasses import dataclass, field
from typing import Dict, Iterable, Optional

from .types import Hash


@dataclass(frozen=True)
class Block:
    number: int
    hash: Hash
    parent_hash: Optional[Hash] = None


@dataclass
class BlockTree:
    blocks: Dict[Hash, Block] = field(default_factory=dict)
    head: Optional[Hash] = None

    def add_block(self, number: int, parent_hash: Optional[Hash], hash: Hash) -> None:
        """
        Adds a new block to the BlockTree.

        Blocks are stored by hash with a link to their parent. The head is the
        most recently seen block with the highest number.
        """
        if hash in self.blocks:
            return

        self.blocks[hash] = Block(number=number, hash=hash, parent_hash=parent_hash)
        if self.head is None:
            self.head = hash
        else:
            head_number = self.blocks[self.head].number
            if number >= head_number:
                self.head = hash

    def confirmations(self, number: int, hash: Hash) -> Optional[int]:
        """
        Returns the number of confirmations of the block (number, hash) on the
        canonical chain, or:
          - -1 if the canonical chain has a different block at that height (orphaned)
          - None if the answer is unknown because the chain is not linked down to
            that height (missing ancestor, future block, empty tree)
        """
        if self.head is None:
            return None

        head_block = self.blocks.get(self.head)
        if head_block is None or number > head_block.number:
            return None

        current = head_block
        while current.number > number:
            if current.parent_hash is None:
                return None
            parent = self.blocks.get(current.parent_hash)
            if parent is None or parent.number != current.number - 1:
                return None
            current = parent

        if current.hash == hash:
            return head_block.number - number
        return -1

    def clean(self, older_than_blocks: int, protected: Iterable[Hash] = ()) -> None:
        """
        Removes blocks older than X blocks from the head, except protected ones.

        Used to avoid increasing the memory usage forever.
        """
        if self.head is None:
            return

        head_number = self.blocks[self.head].number
        clean_older_than = head_number - older_than_blocks
        protected_hashes = set(protected)
        to_remove = [
            block_hash
            for block_hash, block in self.blocks.items()
            if block.number < clean_older_than and block_hash not in protected_hashes
        ]
        for block_hash in to_remove:
            del self.blocks[block_hash]

    def dump(self, with_confirmations=True):
        for i, block in enumerate(sorted(self.blocks.values(), key=lambda b: (b.number, b.hash))):
            if with_confirmations:
                confirmations = self.confirmations(block.number, block.hash)
                print(f"- {block.number} ({block.hash}) - {confirmations} confirmations")
            else:
                print(f"- {block.number} ({block.hash})")
