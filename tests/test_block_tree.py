import pytest

from eth_pretty_events.block_tree import BlockTree
from eth_pretty_events.types import Hash


@pytest.fixture
def block_tree():
    return BlockTree()


@pytest.fixture
def sample_hashes():
    return [
        Hash("0xd77c733e1884cd516c042549861c93cad8b998f691c38682c6100d7872761d4a"),
        Hash("0x4a76712bb2be112fd59f3a4f285dbc3c4b39914f557e5e336cf95b3cf4545328"),
        Hash("0x0e7f26e06d8180ef5ded173f6e2f2de666cc4e78b7957e6aaa0b9aa2dd04de76"),
        Hash("0x3bb2053d860f35c67cfa32c256ca4d969c8693d36bbdd60b4aadc73e8efb0def"),
    ]


def _add_chain(block_tree, hashes, start=1):
    for offset, block_hash in enumerate(hashes):
        number = start + offset
        parent_hash = hashes[offset - 1] if offset > 0 else None
        block_tree.add_block(number, parent_hash, block_hash)


def test_add_new_blocks_links_parent(block_tree, sample_hashes):
    block_tree.add_block(1, None, sample_hashes[0])

    assert block_tree.head == sample_hashes[0]
    assert block_tree.blocks[sample_hashes[0]].number == 1
    assert block_tree.blocks[sample_hashes[0]].parent_hash is None

    block_tree.add_block(2, sample_hashes[0], sample_hashes[1])

    assert block_tree.head == sample_hashes[1]
    assert block_tree.blocks[sample_hashes[1]].number == 2
    assert block_tree.blocks[sample_hashes[1]].parent_hash == sample_hashes[0]


def test_add_new_blocks_keeps_both_forks(block_tree, sample_hashes):
    block_tree.add_block(1, None, sample_hashes[0])
    block_tree.add_block(1, None, sample_hashes[1])

    assert block_tree.blocks[sample_hashes[0]].hash == sample_hashes[0]
    assert block_tree.blocks[sample_hashes[1]].hash == sample_hashes[1]
    assert block_tree.head == sample_hashes[1]


def test_add_block_is_idempotent(block_tree, sample_hashes):
    block_tree.add_block(1, None, sample_hashes[0])
    block_tree.add_block(1, None, sample_hashes[0])

    assert list(block_tree.blocks) == [sample_hashes[0]]


def test_clean_older_blocks(block_tree, sample_hashes):
    _add_chain(block_tree, sample_hashes)

    block_tree.clean(older_than_blocks=2)

    assert set(block_tree.blocks) == set(sample_hashes[1:])
    assert block_tree.head == sample_hashes[3]


def test_clean_with_old_fork(block_tree, sample_hashes):
    _add_chain(block_tree, sample_hashes)
    fork_hash = Hash("0x53573de4e74a1b8f6018610a624605cba6434336d2ea96bfa0e947bf37f2d169")
    block_tree.add_block(1, None, fork_hash)

    block_tree.clean(older_than_blocks=2)

    assert set(block_tree.blocks) == set(sample_hashes[1:])
    assert fork_hash not in block_tree.blocks


def test_confirmations(block_tree, sample_hashes):
    _add_chain(block_tree, sample_hashes)

    assert block_tree.confirmations(4, sample_hashes[3]) == 0
    assert block_tree.confirmations(3, sample_hashes[2]) == 1
    assert block_tree.confirmations(2, sample_hashes[1]) == 2
    assert block_tree.confirmations(1, sample_hashes[0]) == 3


def test_confirmations_nonexisting_block_on_canonical_height_is_orphaned(block_tree, sample_hashes):
    _add_chain(block_tree, sample_hashes)
    unknown_hash = Hash("0x53573de4e74a1b8f6018610a624605cba6434336d2ea96bfa0e947bf37f2d169")

    assert block_tree.confirmations(2, unknown_hash) == -1


def test_confirmations_future_block_is_unknown(block_tree, sample_hashes):
    _add_chain(block_tree, sample_hashes)

    assert block_tree.confirmations(5, sample_hashes[0]) is None


def test_confirmations_incorrect_hash_is_orphaned(block_tree, sample_hashes):
    _add_chain(block_tree, sample_hashes)

    assert block_tree.confirmations(1, sample_hashes[1]) == -1


def test_confirmations_with_missing_ancestor_is_unknown(block_tree, sample_hashes):
    # Blocks 1 and 2 are known, then block 4 arrives without block 3.
    _add_chain(block_tree, sample_hashes[:2])
    block_tree.add_block(4, sample_hashes[2], sample_hashes[3])

    assert block_tree.confirmations(1, sample_hashes[0]) is None
    assert block_tree.confirmations(2, sample_hashes[1]) is None
    assert block_tree.confirmations(3, sample_hashes[2]) is None


def test_confirmations_relinks_after_missing_ancestor_added(block_tree, sample_hashes):
    _add_chain(block_tree, sample_hashes[:2])
    block_tree.add_block(4, sample_hashes[2], sample_hashes[3])
    block_tree.add_block(3, sample_hashes[1], sample_hashes[2])

    assert block_tree.head == sample_hashes[3]
    assert block_tree.confirmations(2, sample_hashes[1]) == 2
    assert block_tree.confirmations(1, sample_hashes[0]) == 3


def test_confirmations_common_ancestor_after_reorg(block_tree, sample_hashes):
    _add_chain(block_tree, sample_hashes[:2])
    _add_chain(block_tree, sample_hashes[2:], start=3)

    branch_block3 = Hash("0x53573de4e74a1b8f6018610a624605cba6434336d2ea96bfa0e947bf37f2d169")
    branch_block4 = Hash("0x7c3a1c1e1b3a8c4c0a5a0e8a6f2c8f3b7e3c5f4a2d1b0c9e8f7a6b5c4d3e2f10")
    block_tree.add_block(3, sample_hashes[1], branch_block3)
    block_tree.add_block(4, branch_block3, branch_block4)

    assert block_tree.head == branch_block4
    assert block_tree.confirmations(1, sample_hashes[0]) == 3
    assert block_tree.confirmations(2, sample_hashes[1]) == 2
    assert block_tree.confirmations(3, sample_hashes[2]) == -1
    assert block_tree.confirmations(3, branch_block3) == 1
    assert block_tree.confirmations(4, branch_block4) == 0


def test_clean_preserves_protected_pending_block(block_tree, sample_hashes):
    _add_chain(block_tree, sample_hashes)

    block_tree.clean(older_than_blocks=1, protected=[sample_hashes[0]])

    assert sample_hashes[0] in block_tree.blocks
    assert sample_hashes[1] not in block_tree.blocks
    assert sample_hashes[3] in block_tree.blocks
