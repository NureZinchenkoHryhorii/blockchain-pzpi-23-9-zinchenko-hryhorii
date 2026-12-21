"""Consensus, account state, mempool selection and atomic JSON persistence."""

import json
import os
import tempfile
import time
from dataclasses import dataclass, field, replace
from pathlib import Path

from .merkle import EMPTY_ROOT, merkle_root
from .model import (
    COINBASE,
    MAX_INT,
    NETWORK_ID,
    ZERO_HASH,
    Block,
    Header,
    RuleError,
    Transaction,
    bounded_int,
    canonical,
    hex_string,
    require_fields,
)
from .pow import expected_difficulty, mine_header

REWARD = 1_000
MAX_BLOCK_BYTES = 2_048
GENESIS = Block(Header(0, 1_700_000_000_000, ZERO_HASH, EMPTY_ROOT, 0, 0), ())


def reward_tx(index: int, miner: str, fees: int = 0) -> Transaction:
    return Transaction(COINBASE, miner, REWARD + fees, 0, index, "", "")


def check_header(header: Header, history) -> None:
    header.check_shape()
    previous = history[-1]
    if header.index != len(history):
        raise RuleError("invalid_index", f"Expected block index {len(history)}")
    if header.previous_hash != previous.hash:
        raise RuleError("bad_previous_hash", f"Block {header.index} does not link to block {previous.index}")
    if header.timestamp <= previous.timestamp:
        raise RuleError("bad_timestamp", "Block timestamp must increase")
    if header.difficulty != expected_difficulty(history):
        raise RuleError("wrong_difficulty", f"Unexpected difficulty at block {header.index}")
    if not header.hash.startswith("0" * header.difficulty):
        raise RuleError("invalid_pow", f"Proof of Work failed at block {header.index}")


@dataclass
class Accounts:
    balances: dict[str, int] = field(default_factory=dict)
    nonces: dict[str, int] = field(default_factory=dict)
    confirmed: set[str] = field(default_factory=set)

    def copy(self):
        return Accounts(self.balances.copy(), self.nonces.copy(), self.confirmed.copy())

    def credit(self, address: str, amount: int) -> None:
        self.balances[address] = self.balances.get(address, 0) + amount

    def apply_payment(self, tx: Transaction) -> None:
        tx.verify_signature()
        txid = tx.txid
        if txid in self.confirmed:
            raise RuleError("duplicate_transaction", "Transaction already appears in the chain")
        expected = self.nonces.get(tx.sender, 0) + 1
        if tx.nonce != expected:
            raise RuleError("invalid_nonce", f"Expected nonce {expected}, received {tx.nonce}")
        outgoing = tx.amount + tx.fee
        if outgoing > self.balances.get(tx.sender, 0):
            raise RuleError("insufficient_balance", "Sender cannot cover amount plus fee")
        self.credit(tx.sender, -outgoing)
        self.credit(tx.recipient, tx.amount)
        self.nonces[tx.sender] = tx.nonce
        self.confirmed.add(txid)


def check_block(block: Block, history, accounts: Accounts) -> Accounts:
    header = block.header
    check_header(header, history)
    for tx in block.transactions:
        tx.check_shape()
    if block.size > MAX_BLOCK_BYTES:
        raise RuleError("block_too_large", f"Block exceeds {MAX_BLOCK_BYTES} canonical bytes")
    if merkle_root(block.transactions) != header.merkle_root:
        raise RuleError("bad_merkle_root", f"Merkle root differs at block {header.index}")
    if (not block.transactions or not block.transactions[0].is_coinbase
            or sum(tx.is_coinbase for tx in block.transactions) != 1):
        raise RuleError("invalid_coinbase", "Block must start with exactly one coinbase")
    coinbase, *payments = block.transactions
    if coinbase.nonce != header.index or coinbase.amount != REWARD + sum(tx.fee for tx in payments):
        raise RuleError("invalid_reward", "Coinbase must match height and subsidy plus fees")
    next_accounts = accounts.copy()
    for tx in payments:
        next_accounts.apply_payment(tx)
    next_accounts.credit(coinbase.recipient, coinbase.amount)
    next_accounts.confirmed.add(coinbase.txid)
    return next_accounts


def validate_chain(blocks: tuple[Block, ...]) -> Accounts:
    if not blocks:
        raise RuleError("invalid_genesis", "Chain is empty")
    blocks[0].header.check_shape()
    if blocks[0] != GENESIS:
        raise RuleError("invalid_genesis", "Chain must start with the network genesis")
    history = [GENESIS.header]
    accounts = Accounts()
    for block in blocks[1:]:
        accounts = check_block(block, history, accounts)
        history.append(block.header)
    return accounts


def chainwork(blocks: tuple[Block, ...]) -> int:
    return sum(16**block.header.difficulty for block in blocks)


class Mempool:
    def __init__(self):
        self.items: dict[str, Transaction] = {}
        self.reserved: dict[str, int] = {}
        self.counts: dict[str, int] = {}

    def add(self, tx: Transaction, accounts: Accounts) -> str:
        tx.verify_signature()
        txid = tx.txid
        confirmed_nonce = accounts.nonces.get(tx.sender, 0)
        if txid in accounts.confirmed:
            raise RuleError("confirmed_replay", "Duplicate confirmed transaction with a stale nonce")
        if txid in self.items:
            raise RuleError("duplicate_mempool", "Transaction is already in the mempool")
        if tx.nonce <= confirmed_nonce:
            raise RuleError("stale_nonce", f"Nonce {tx.nonce} is already confirmed")
        pending_count = self.counts.get(tx.sender, 0)
        expected = confirmed_nonce + pending_count + 1
        if tx.nonce != expected:
            raise RuleError("invalid_nonce", f"Expected nonce {expected}, received {tx.nonce}")
        reserved = self.reserved.get(tx.sender, 0)
        cost = tx.amount + tx.fee
        if cost + reserved > accounts.balances.get(tx.sender, 0):
            raise RuleError("insufficient_balance", "Confirmed balance minus pending spending is too low")
        self.items[txid] = tx
        self.counts[tx.sender] = pending_count + 1
        self.reserved[tx.sender] = reserved + cost
        return txid


def build_candidate(history, accounts: Accounts, pending, miner: str, timestamp=None) -> Block:
    hex_string(miner, 64, "miner")
    previous = history[-1]
    if timestamp is None:
        timestamp = max(time.time_ns() // 1_000_000, previous.timestamp + 1)
    bounded_int(timestamp, "timestamp", minimum=previous.timestamp + 1)
    # Reserve the longest possible decimal nonce when estimating canonical size.
    template = Header(len(history), timestamp, previous.hash, ZERO_HASH,
                      expected_difficulty(history), MAX_INT)
    ordered = sorted(pending, key=lambda tx: (-tx.fee, tx.txid))
    selected = []
    fee_total = 0
    current = accounts.copy()
    while ordered:
        for index, tx in enumerate(ordered):
            if tx.nonce != current.nonces.get(tx.sender, 0) + 1:
                continue
            fees = fee_total + tx.fee
            if fees > MAX_INT - REWARD:
                continue
            simulated = Block(template, (reward_tx(template.index, miner, fees), *selected, tx))
            if simulated.size > MAX_BLOCK_BYTES:
                continue
            try:
                current.apply_payment(tx)
            except RuleError:
                continue
            fee_total = fees
            selected.append(ordered.pop(index))
            break
        else:
            break
    transactions = (reward_tx(template.index, miner, fee_total), *selected)
    header = replace(template, nonce=0, merkle_root=merkle_root(transactions))
    return Block(header, transactions)


def mine_candidate(block: Block) -> tuple[Block, int]:
    header, attempts = mine_header(block.header)
    return replace(block, header=header), attempts


class Ledger:
    """One local ledger. HTTP callers serialize its mutations with the node lock."""

    def __init__(self, path: Path | None = None):
        self.path = path
        self.blocks = (GENESIS,)
        self.accounts = Accounts()
        self.mempool = Mempool()
        if path is not None:
            if path.exists():
                self.load()
            else:
                self.save(self.blocks)

    @property
    def headers(self) -> tuple[Header, ...]:
        return tuple(block.header for block in self.blocks)

    def load(self) -> None:
        try:
            data = json.loads(self.path.read_bytes())
            require_fields(data, ("network_id", "blocks"))
            if data["network_id"] != NETWORK_ID or type(data["blocks"]) is not list:
                raise RuleError("invalid_state", "State uses an unexpected network or block list")
            blocks = tuple(Block.from_dict(block) for block in data["blocks"])
            accounts = validate_chain(blocks)
        except (ValueError, OSError) as exc:
            raise RuleError("invalid_state", f"Cannot load {self.path}: {exc}") from exc
        self.blocks = blocks
        self.accounts = accounts
        self.mempool = Mempool()

    def save(self, blocks: tuple[Block, ...]) -> None:
        if self.path is None:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = canonical({"network_id": NETWORK_ID, "blocks": [b.to_dict() for b in blocks]})
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(dir=self.path.parent, suffix=".tmp", delete=False) as handle:
                temporary = Path(handle.name)
                handle.write(payload)
                handle.flush()
                os.fsync(handle.fileno())
            temporary.replace(self.path)
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)

    def submit(self, tx: Transaction) -> str:
        return self.mempool.add(tx, self.accounts)

    def candidate(self, miner: str, timestamp=None) -> Block:
        return build_candidate(self.headers, self.accounts, self.mempool.items.values(), miner, timestamp)

    def mine(self, miner: str, timestamp=None) -> tuple[Block, int]:
        block, attempts = mine_candidate(self.candidate(miner, timestamp))
        self.append(block)
        return block, attempts

    def append(self, block: Block) -> None:
        if any(header.hash == block.header.hash for header in self.headers):
            raise RuleError("duplicate_block", "Block header is already in the local chain")
        accounts = check_block(block, self.headers, self.accounts)
        self.commit((*self.blocks, block), accounts, ())

    def adopt(self, candidate: tuple[Block, ...]) -> dict | None:
        accounts = validate_chain(candidate)
        if chainwork(candidate) <= chainwork(self.blocks):
            return None
        common = 0
        for local, remote in zip(self.blocks, candidate):
            if local.header.hash != remote.header.hash:
                break
            common += 1
        orphaned = self.blocks[common:]
        payments = tuple(tx for block in orphaned for tx in block.transactions if not tx.is_coinbase)
        restored, rejected = self.commit(candidate, accounts, payments)
        return {"detached": len(orphaned), "attached": len(candidate) - common,
                "restored": restored, "discarded": rejected}

    def commit(self, blocks: tuple[Block, ...], accounts: Accounts, orphaned) -> tuple[list, dict]:
        mempool = Mempool()
        restored = []
        rejected = {}
        for tx in orphaned:
            try:
                restored.append(mempool.add(tx, accounts))
            except RuleError as exc:
                rejected[tx.txid] = exc.code
        for tx in self.mempool.items.values():
            try:
                mempool.add(tx, accounts)
            except RuleError:
                pass
        self.save(blocks)
        self.blocks, self.accounts, self.mempool = blocks, accounts, mempool
        return restored, rejected
