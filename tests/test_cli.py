import argparse
import asyncio
import json
import logging
import os
from collections import defaultdict, namedtuple
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from eth_utils.address import to_checksum_address
from hexbytes import HexBytes
from web3 import Web3
from web3.exceptions import ExtraDataLengthError
from web3.middleware import ExtraDataToPOAMiddleware

from eth_pretty_events import address_book, decode_events
from eth_pretty_events.block_tree import BlockTree
from eth_pretty_events.cli import (
    _do_listen_events,
    _env_alchemy_keys,
    _env_globals,
    _env_int,
    _env_list,
    _normalize_raw_log,
    _setup_address_book,
    _setup_web3,
    load_events,
    main,
    render_events,
)
from eth_pretty_events.types import Chain
from eth_pretty_events.w3cache import W3Cache

__author__ = "Guillermo M. Narvaja"
__copyright__ = "Guillermo M. Narvaja"
__license__ = "MIT"

TX_HASH_1 = "0x1234567890abcdef1234567890abcdef1234567890abcdef1234567890abcdef"
TX_HASH_2 = "0xabcdef1234567890abcdef1234567890abcdef1234567890abcdef1234567890"


def _make_nt(**kwargs):
    nt_name = kwargs.pop("_name", "Unnamed")
    nt_type = namedtuple(nt_name, kwargs.keys())
    return nt_type(**kwargs)


@pytest.fixture
def mock_web3():
    with patch("eth_pretty_events.cli.Web3") as mock_web3:
        mock_instance = MagicMock()
        mock_web3.return_value = mock_instance
        yield mock_instance


@pytest.fixture
def mock_http_provider():
    with patch("eth_pretty_events.cli.Web3.HTTPProvider") as mock_http_provider:
        yield mock_http_provider


def test_load_events():
    Params = namedtuple("Params", "paths")
    assert load_events(Params([])) == 0


@pytest.fixture
def setup_address_book():
    args = _make_nt(address_book="samples/address-book.json")

    _setup_address_book(args, None)

    return address_book.get_default()


def test_main(capsys):
    """CLI Tests"""
    # capsys is a pytest fixture that allows asserts against stdout/stderr
    # https://docs.pytest.org/en/stable/capture.html
    main(["load_events", str(os.path.dirname(__file__) / Path("abis"))])
    captured = capsys.readouterr()
    assert "37 events found" in captured.out

    with pytest.raises(SystemExit):
        main(["foobar"])


def test_setup_web3_no_rpc_url():
    args = _make_nt(rpc_url=None)
    w3 = _setup_web3(args)
    assert w3 is None


def test_setup_web3_with_valid_rpc_url(mock_web3, mock_http_provider):
    args = _make_nt(rpc_url="https://example.com")
    mock_http_provider.return_value = Web3.HTTPProvider(args.rpc_url)
    mock_web3.is_connected.return_value = True

    result = _setup_web3(args)

    assert result == mock_web3
    mock_http_provider.assert_called_once_with(args.rpc_url)
    mock_web3.is_connected.assert_called_once()


def test_setup_web3_with_extra_data_length_error(mock_web3, mock_http_provider):
    args = _make_nt(rpc_url="https://example.com")

    mock_web3.eth.get_block.side_effect = ExtraDataLengthError
    mock_web3.is_connected.return_value = True

    result = _setup_web3(args)
    mock_web3.middleware_onion.inject.assert_called_once_with(ExtraDataToPOAMiddleware, layer=0)

    assert result == mock_web3


@pytest.mark.parametrize(
    "args_chain_id, w3_chain_id, expected_chain_id, should_raise_error, error_message",
    [
        (None, 137, 137, False, None),
        (
            None,
            None,
            None,
            True,
            "Either --chain-id or --rpc-url must be specified",
        ),
        (
            137,
            1,
            None,
            True,
            "differs with the id of the RPC connection",
        ),
    ],
)
def test_env_globals_chain_id(args_chain_id, w3_chain_id, expected_chain_id, should_raise_error, error_message):
    args = _make_nt(bytes32_rainbow=None, chain_id=args_chain_id, chains_file=None)

    if should_raise_error:
        with pytest.raises(argparse.ArgumentTypeError, match=error_message):
            _env_globals(args, w3_chain_id)
    else:
        result = _env_globals(args, w3_chain_id)
        assert result["chain_id"] == expected_chain_id
        assert result["chain"].id == expected_chain_id
        assert result["chain"].name == f"chain-{expected_chain_id}"


def test_setup_address_book(setup_address_book):
    with open("samples/address-book.json") as f:
        address_data = json.load(f)

    for address, name in address_data.items():
        assert setup_address_book.has_addr(address)
        assert setup_address_book.addr_to_name(address) == name
        assert setup_address_book.name_to_addr(name) == address


def test_setup_address_book_inverted():
    inverted_address_data = {
        "USDC": "0x2791Bca1f2de4661ED88A30C99A7a9449Aa84174",
        "ZeroAddress": "0x0000000000000000000000000000000000000000",
    }
    with open("samples/inverted-address-book.json", "w") as f:
        json.dump(inverted_address_data, f)

    args = _make_nt(address_book="samples/inverted-address-book.json")
    _setup_address_book(args, None)

    inverted_book = address_book.get_default()

    for name, address in inverted_address_data.items():
        assert inverted_book.has_addr(address)
        assert inverted_book.addr_to_name(address) == name
        assert inverted_book.name_to_addr(name) == address


@pytest.mark.parametrize(
    "bytes32_rainbow_file, chains_file, expected_subset_b32, expected_subset_chains",
    [
        (
            "./samples/known-roles.json",
            "./samples/chains.json",
            {
                "0x55435dd261a4b9b3364963f7738a7a662ad9c84396d64be3365284bb7f0a5041": "GUARDIAN_ROLE",
                "0x499b8dbdbe4f7b12284c4a222a9951ce4488b43af4d09f42655d67f73b612fe1": "SWAP_ROLE",
            },
            {
                1: {"chainId": 1, "name": "Ethereum Mainnet"},
                10: {"chainId": 10, "name": "OP Mainnet"},
                56: {"chainId": 56, "name": "BNB Smart Chain Mainnet"},
                137: {"chainId": 137, "name": "Polygon Mainnet"},
            },
        ),
        (None, None, {}, {}),
    ],
)
def test_env_globals(bytes32_rainbow_file, chains_file, expected_subset_b32, expected_subset_chains):
    args = _make_nt(
        bytes32_rainbow=Path(bytes32_rainbow_file) if bytes32_rainbow_file else None,
        chains_file=Path(chains_file) if chains_file else None,
        chain_id="1",
    )

    ret = _env_globals(args, None)

    assert "b32_rainbow" in ret
    for key, value in expected_subset_b32.items():
        assert ret["b32_rainbow"].get(key) == value

    assert "chains" in ret
    for chain_id, expected_chain_data in expected_subset_chains.items():
        actual_chain_data = ret["chains"].get(chain_id)
        assert actual_chain_data is not None

        assert actual_chain_data.get("chainId") == expected_chain_data["chainId"]
        assert actual_chain_data.get("name") == expected_chain_data["name"]


def test_env_list_with_value():
    with patch.dict(os.environ, {"TEST_VAR": "value1 value2 value3"}):
        result = _env_list("TEST_VAR")
        assert result == ["value1", "value2", "value3"]

    with patch.dict(os.environ, {}, clear=True):
        result = _env_list("TEST_VAR")
        assert result is None


def test_env_int_with_value():
    with patch.dict(os.environ, {"TEST_INT": "123"}):
        result = _env_int("TEST_INT")
        assert result == 123

    with patch.dict(os.environ, {}, clear=True):
        result = _env_int("TEST_INT")
        assert result is None


def test_main_with_command(capsys):
    with (
        patch("eth_pretty_events.cli.load_events") as mock_load_events,
        patch("eth_pretty_events.cli.render_events") as mock_render_events,
        patch("eth_pretty_events.cli.setup_rendering_env") as mock_setup_rendering_env,
    ):
        mock_load_events.return_value = 25
        main(["load_events", str(os.path.dirname(__file__) / Path("abis"))])
        captured = capsys.readouterr()
        assert "25 events found" in captured.out
        mock_load_events.assert_called_once()

        mock_load_events.reset_mock()
        mock_render_events.reset_mock()

        mock_setup_rendering_env.return_value = _make_nt(abi_paths=[Path("abis")])

        main(["render_events", str(os.path.dirname(__file__) / Path("events"))])
        captured = capsys.readouterr()
        assert "events found" not in captured.out
        mock_render_events.assert_called_once()

        with pytest.raises(SystemExit):
            main(["invalid_command"])

        captured = capsys.readouterr()
        assert "Script ends here" not in captured.out


def test_load_alchemy_keys():
    assert _env_alchemy_keys(
        {
            "ALCHEMY_WEBHOOK_MYKEY1_ID": "wh_6kmi7uom6hn97voi",
            "ALCHEMY_WEBHOOK_MYKEY1_KEY": "T0pS3cr3t",
            "ALCHEMY_WEBHOOK_SECONDARY_ID": "wh_b43898b52bbd",
            "ALCHEMY_WEBHOOK_SECONDARY_KEY": "supersafe",
            "ANOTHER_VARIABLE": "foobar",
        }
    ) == {
        "wh_6kmi7uom6hn97voi": "T0pS3cr3t",
        "wh_b43898b52bbd": "supersafe",
    }

    with pytest.raises(ValueError, match="Missing key for ALCHEMY_WEBHOOK_MYKEY1_ID"):
        _env_alchemy_keys({"ALCHEMY_WEBHOOK_MYKEY1_ID": "wh_6kmi7uom6hn97voi"})

    assert _env_alchemy_keys({"SOME_VARIABLE": "foobar"}) == {}


@pytest.fixture
def txt_file(tmp_path, request):
    file_types = {
        "with_hashes": f"{TX_HASH_1}\n{TX_HASH_2}\n",
        "with_whitespace": f"  {TX_HASH_1}  \n\t{TX_HASH_2}\t\n",
        "with_empty_lines": f"{TX_HASH_1}\n\n{TX_HASH_2}\n\n",
        "empty": "",
        "only_whitespace": "   \n\t\n   \t\n",
        "crlf": f"{TX_HASH_1}\r\n{TX_HASH_2}\r\n",
    }
    file_path = tmp_path / f"{request.param}.txt"
    file_type = file_types[request.param]
    if request.param == "crlf":
        file_path.write_bytes(file_type.encode())
    else:
        file_path.write_text(file_type)
    return file_path


@pytest.fixture
def mock_renv(mock_web3):
    renv = MagicMock()
    renv.w3 = mock_web3
    renv.chain = Chain(id=11155111, name="Sepolia")
    return renv


@pytest.mark.parametrize("txt_file", ["with_hashes", "with_whitespace", "with_empty_lines", "crlf"], indirect=True)
def test_render_events_txt_file_parses_hashes(mock_renv, txt_file):
    with patch.object(decode_events, "decode_events_from_tx", return_value=MagicMock()) as mock_decode:
        render_events(mock_renv, str(txt_file))

        assert mock_decode.call_count == 2
        for call in mock_decode.call_args_list:
            args, _ = call
            assert isinstance(args[1], W3Cache)


@pytest.mark.parametrize("txt_file", ["empty", "only_whitespace"], indirect=True)
def test_render_events_txt_file_ignores_empty_content(mock_renv, txt_file):
    with patch.object(decode_events, "decode_events_from_tx", return_value=MagicMock()) as mock_decode:
        render_events(mock_renv, str(txt_file))
        mock_decode.assert_not_called()


def test_render_events_txt_file_without_rpc_url(tmp_path):
    file_path = tmp_path / "tx_hashes.txt"
    file_path.write_text(f"{TX_HASH_1}\n{TX_HASH_2}\n")

    mock_renv = MagicMock()
    mock_renv.w3 = None

    with pytest.raises(argparse.ArgumentTypeError, match="Missing --rpc-url parameter"):
        render_events(mock_renv, str(file_path))


def test_render_events_txt_file_not_found(mock_renv):
    with pytest.raises(FileNotFoundError):
        render_events(mock_renv, "/nonexistent/path/tx_hashes.txt")


def test_render_events_txt_file_tx_not_found(mock_renv, tmp_path):
    from web3.exceptions import TransactionNotFound

    file_path = tmp_path / "tx_hashes.txt"
    file_path.write_text(f"{TX_HASH_1}\n{TX_HASH_2}\n")

    with patch.object(decode_events, "decode_events_from_tx", side_effect=TransactionNotFound(TX_HASH_1)):
        with pytest.raises(TransactionNotFound):
            render_events(mock_renv, str(file_path))


INVENTED_TOKEN_ADDRESS = "0x1234567890abcdef1234567890abcdef12345678"


class _FakeSubscriptionEth:
    def __init__(self, header_sub_id="sub-headers", blocks=None):
        self.header_sub_id = header_sub_id
        self.calls = []
        self.blocks = {str(k).lower(): v for k, v in (blocks or {}).items()}
        self.get_block_calls = []

    async def subscribe(self, *args, **kwargs):
        self.calls.append((args, kwargs))
        return self.header_sub_id

    async def get_block(self, block_identifier):
        self.get_block_calls.append(block_identifier)
        key = str(block_identifier).lower()
        if key not in self.blocks:
            raise KeyError(f"Block {block_identifier} not found")
        return self.blocks[key]


class _FakeSubscriptionSocket:
    def __init__(self, payloads):
        self.payloads = payloads

    async def process_subscriptions(self):
        for payload in self.payloads:
            yield payload


class _FakeAsyncWeb3:
    def __init__(self, payloads, blocks=None):
        self.eth = _FakeSubscriptionEth(blocks=blocks)
        self.socket = _FakeSubscriptionSocket(payloads)

    def is_connected(self):
        return True


def _subscription_renv(n_confirmations=1):
    return SimpleNamespace(
        chain=Chain(id=137, name="Polygon"),
        args=SimpleNamespace(block_tree_cleanup=1000, n_confirmations=n_confirmations),
    )


def _ankr_new_head(hash_suffix, parent_hash_suffix, number, timestamp):
    return {
        "hash": "0x" + hash_suffix * 32,
        "parentHash": "0x" + parent_hash_suffix * 32,
        "number": number,
        "timestamp": timestamp,
        # Fields present in ANKR Polygon newHeads but unknown to web3's block formatter.
        "blockAccessListHash": "0x" + "aa" * 32,
        "proofOfAuthorityData": "0xdeadbeef",
        "slotNumber": "0x123",
    }


def test_normalize_raw_log_accepts_formatted_values():
    raw_log = {
        "address": to_checksum_address(INVENTED_TOKEN_ADDRESS),
        "topics": [HexBytes("0x" + "aa" * 32)],
        "data": HexBytes("0x1234"),
        "blockNumber": 100,
        "transactionHash": HexBytes("0x" + "bb" * 32),
        "transactionIndex": 2,
        "blockHash": HexBytes("0x" + "11" * 32),
        "logIndex": 3,
        "removed": False,
    }

    assert _normalize_raw_log(raw_log) == raw_log


@pytest.mark.asyncio
async def test_listen_events_normalizes_hex_header_quantities():
    head1 = _ankr_new_head("11", "00", "0xc00fee", "0x6b293ef6")
    head2 = _ankr_new_head("22", "11", "0xc00fef", "0x6b293ef8")
    raw_log = {
        "address": INVENTED_TOKEN_ADDRESS,
        "topics": [],
        "data": "0x",
        "blockNumber": 0xC00FEE,
        "transactionHash": "0x" + "bb" * 32,
        "transactionIndex": 0,
        "blockHash": head1["hash"],
        "logIndex": 0,
        "removed": False,
    }
    w3 = _FakeAsyncWeb3(
        [
            {"subscription": "sub-headers", "result": head1},
            {"subscription": "sub-logs", "result": raw_log},
            {"subscription": "sub-headers", "result": head2},
        ]
    )
    block_tree = BlockTree()
    raw_logs = asyncio.Queue()

    await _do_listen_events(
        w3,
        block_tree,
        _subscription_renv(),
        [],
        raw_logs,
    )

    assert len(block_tree.blocks) == 2
    assert block_tree.blocks[head1["hash"]].number == 0xC00FEE
    assert block_tree.blocks[head2["hash"]].number == 0xC00FEF
    assert block_tree.head == head2["hash"]
    assert all(isinstance(block.number, int) for block in block_tree.blocks.values())

    block, _ = raw_logs.get_nowait()
    assert block.number == 0xC00FEE
    assert block.timestamp == 0x6B293EF6
    assert isinstance(block.timestamp, int)


@pytest.mark.asyncio
async def test_listen_events_normalizes_hex_log_quantities():
    head1 = {
        "hash": "0x" + "11" * 32,
        "parentHash": "0x" + "00" * 32,
        "number": 100,
        "timestamp": 1000,
    }
    head2 = {
        "hash": "0x" + "22" * 32,
        "parentHash": "0x" + "11" * 32,
        "number": 101,
        "timestamp": 1010,
    }
    raw_log = {
        "address": INVENTED_TOKEN_ADDRESS,
        "topics": ["0x" + "aa" * 32],
        "data": "0x1234",
        "blockNumber": "0x64",
        "transactionHash": "0x" + "bb" * 32,
        "transactionIndex": "0x2",
        "blockHash": head1["hash"],
        "logIndex": "0x3",
        "removed": False,
    }
    w3 = _FakeAsyncWeb3(
        [
            {"subscription": "sub-headers", "result": head1},
            {"subscription": "sub-logs", "result": raw_log},
            {"subscription": "sub-headers", "result": head2},
        ]
    )
    raw_logs = asyncio.Queue()

    await _do_listen_events(
        w3,
        BlockTree(),
        _subscription_renv(),
        [],
        raw_logs,
    )

    block, logs = raw_logs.get_nowait()
    assert block.number == 100
    assert isinstance(block.number, int)
    assert len(logs) == 1
    log = logs[0]
    assert log["blockNumber"] == 100
    assert log["logIndex"] == 3
    assert log["transactionIndex"] == 2
    assert all(isinstance(log[field], int) for field in ("blockNumber", "logIndex", "transactionIndex"))
    assert log["address"] == to_checksum_address(INVENTED_TOKEN_ADDRESS)
    assert log["topics"] == [HexBytes("0x" + "aa" * 32)]
    assert log["data"] == HexBytes("0x1234")
    assert log["blockHash"] == HexBytes(head1["hash"])
    assert log["transactionHash"] == HexBytes("0x" + "bb" * 32)
    assert log["removed"] is False


def _subscription_log(block_number, block_hash, log_index=0, tx_suffix="bb"):
    return {
        "address": INVENTED_TOKEN_ADDRESS,
        "topics": ["0x" + "aa" * 32],
        "data": "0x1234",
        "blockNumber": block_number,
        "transactionHash": "0x" + tx_suffix * 32,
        "transactionIndex": log_index,
        "blockHash": block_hash,
        "logIndex": log_index,
        "removed": False,
    }


@pytest.mark.asyncio
async def test_listen_events_backfills_missing_head_and_does_not_lose_logs():
    head100 = _ankr_new_head("11", "00", 100, 1000)
    head101 = _ankr_new_head("22", "11", 101, 1010)
    missing_head102 = _ankr_new_head("33", "22", 102, 1020)
    head103 = _ankr_new_head("44", "33", 103, 1030)
    raw_log = _subscription_log(100, head100["hash"])
    w3 = _FakeAsyncWeb3(
        [
            {"subscription": "sub-headers", "result": head100},
            {"subscription": "sub-logs", "result": raw_log},
            {"subscription": "sub-headers", "result": head101},
            {"subscription": "sub-headers", "result": head103},
        ],
        blocks={missing_head102["hash"]: missing_head102},
    )
    raw_logs = asyncio.Queue()

    await _do_listen_events(
        w3,
        BlockTree(),
        _subscription_renv(n_confirmations=2),
        [],
        raw_logs,
    )

    assert [str(call).lower() for call in w3.eth.get_block_calls] == [missing_head102["hash"]]
    block, logs = raw_logs.get_nowait()
    assert block.number == 100
    assert len(logs) == 1
    assert raw_logs.empty()


@pytest.mark.asyncio
async def test_listen_events_drops_logs_from_real_orphan_with_proper_message(caplog):
    head99 = _ankr_new_head("99", "88", 99, 990)
    head100a = _ankr_new_head("aa", "99", 100, 1000)
    head100b = _ankr_new_head("cc", "99", 100, 1000)
    head101b = _ankr_new_head("dd", "cc", 101, 1010)
    raw_log = _subscription_log(100, head100a["hash"])
    w3 = _FakeAsyncWeb3(
        [
            {"subscription": "sub-headers", "result": head99},
            {"subscription": "sub-headers", "result": head100a},
            {"subscription": "sub-logs", "result": raw_log},
            {"subscription": "sub-headers", "result": head100b},
            {"subscription": "sub-headers", "result": head101b},
        ]
    )
    raw_logs = asyncio.Queue()

    with caplog.at_level(logging.INFO, logger="eth_pretty_events.cli"):
        await _do_listen_events(
            w3,
            BlockTree(),
            _subscription_renv(n_confirmations=5),
            [],
            raw_logs,
        )

    assert raw_logs.empty()
    assert f"Dropping logs in non confirmed fork 100: {head100a['hash']}" in caplog.text


@pytest.mark.asyncio
async def test_listen_events_groups_logs_received_before_head():
    head100 = _ankr_new_head("11", "00", 100, 1000)
    head101 = _ankr_new_head("22", "11", 101, 1010)
    log1 = _subscription_log(100, head100["hash"], log_index=0, tx_suffix="bb")
    log2 = _subscription_log(100, head100["hash"], log_index=1, tx_suffix="cc")
    w3 = _FakeAsyncWeb3(
        [
            {"subscription": "sub-logs", "result": log1},
            {"subscription": "sub-headers", "result": head100},
            {"subscription": "sub-logs", "result": log2},
            {"subscription": "sub-headers", "result": head101},
        ]
    )
    raw_logs = asyncio.Queue()

    await _do_listen_events(
        w3,
        BlockTree(),
        _subscription_renv(n_confirmations=1),
        [],
        raw_logs,
    )

    block, logs = raw_logs.get_nowait()
    assert block.number == 100
    assert len(logs) == 2
    assert raw_logs.empty()


@pytest.mark.asyncio
async def test_listen_events_keeps_pending_logs_across_reconnects():
    head100 = _ankr_new_head("11", "00", 100, 1000)
    head101 = _ankr_new_head("22", "11", 101, 1010)
    head102 = _ankr_new_head("33", "22", 102, 1020)
    raw_log = _subscription_log(100, head100["hash"])
    block_tree = BlockTree()
    raw_logs = asyncio.Queue()
    waitlist_logs = defaultdict(list)
    timestamp_cache = {}

    w3_first = _FakeAsyncWeb3(
        [
            {"subscription": "sub-logs", "result": raw_log},
            {"subscription": "sub-headers", "result": head100},
        ]
    )
    await _do_listen_events(
        w3_first,
        block_tree,
        _subscription_renv(n_confirmations=2),
        [],
        raw_logs,
        waitlist_logs=waitlist_logs,
        timestamp_cache=timestamp_cache,
    )

    assert raw_logs.empty()
    w3_second = _FakeAsyncWeb3(
        [
            {"subscription": "sub-headers", "result": head101},
            {"subscription": "sub-headers", "result": head102},
        ]
    )
    await _do_listen_events(
        w3_second,
        block_tree,
        _subscription_renv(n_confirmations=2),
        [],
        raw_logs,
        waitlist_logs=waitlist_logs,
        timestamp_cache=timestamp_cache,
    )

    block, logs = raw_logs.get_nowait()
    assert block.number == 100
    assert block.timestamp == 1000
    assert len(logs) == 1


@pytest.mark.asyncio
async def test_listen_events_cleanup_does_not_drop_pending_logs():
    head100 = _ankr_new_head("11", "00", 100, 1000)
    head101 = _ankr_new_head("22", "11", 101, 1010)
    head102 = _ankr_new_head("33", "22", 102, 1020)
    head103 = _ankr_new_head("44", "33", 103, 1030)
    raw_log = _subscription_log(100, head100["hash"])
    w3 = _FakeAsyncWeb3(
        [
            {"subscription": "sub-headers", "result": head100},
            {"subscription": "sub-logs", "result": raw_log},
            {"subscription": "sub-headers", "result": head101},
            {"subscription": "sub-headers", "result": head102},
            {"subscription": "sub-headers", "result": head103},
        ]
    )
    renv = _subscription_renv(n_confirmations=3)
    renv.args.block_tree_cleanup = 1
    raw_logs = asyncio.Queue()

    await _do_listen_events(w3, BlockTree(), renv, [], raw_logs)

    block, logs = raw_logs.get_nowait()
    assert block.number == 100
    assert len(logs) == 1
