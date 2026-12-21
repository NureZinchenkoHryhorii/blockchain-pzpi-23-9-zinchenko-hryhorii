import json
from dataclasses import replace

import pytest

from ownchain.demo import START_MS, fee_demo, funded_ledger, run_attack
from ownchain.ledger import (
    GENESIS, MAX_BLOCK_BYTES, REWARD, Ledger, chainwork, mine_candidate, reward_tx, validate_chain,
)
from ownchain.merkle import merkle_root
from ownchain.model import NETWORK_ID, Block, RuleError, Wallet
from ownchain.pow import expected_difficulty


def rejected(code, action):
    with pytest.raises(RuleError) as error:
        action()
    assert error.value.code == code


def block_with(ledger, *transactions):
    template = ledger.candidate("a" * 64, ledger.headers[-1].timestamp + 1)
    header = replace(template.header, merkle_root=merkle_root(transactions))
    return mine_candidate(Block(header, transactions))[0]


def test_mempool_nonce_duplicate_and_pending_balance():
    ledger, owner, recipient = funded_ledger()
    rejected("invalid_nonce", lambda: ledger.submit(owner.sign(recipient.address, 20, 0, 2)))
    tx = owner.sign(recipient.address, 600, 5, 1)
    assert ledger.submit(tx) == tx.txid
    rejected("duplicate_mempool", lambda: ledger.submit(tx))
    rejected("insufficient_balance", lambda: ledger.submit(owner.sign(recipient.address, 396, 0, 2)))
    rejected("insufficient_balance", lambda: ledger.submit(recipient.sign(owner.address, 1, 0, 1)))
    ledger.submit(owner.sign(recipient.address, 395, 0, 2))
    ledger.mine("b" * 64, START_MS + 10_000)
    rejected("confirmed_replay", lambda: ledger.submit(tx))
    rejected("stale_nonce", lambda: ledger.submit(owner.sign(recipient.address, 1, 0, 1)))


def test_coinbase_reward_fees_and_conservation():
    ledger, owner, recipient = funded_ledger()
    miner = Wallet.generate()
    tx = owner.sign(recipient.address, 75, 12, 1)
    ledger.submit(tx)
    block, _ = ledger.mine(miner.address, START_MS + 10_000)
    assert block.transactions == (reward_tx(2, miner.address, 12), tx)
    balances = validate_chain(ledger.blocks).balances
    assert balances == {owner.address: 913, recipient.address: 75, miner.address: 1012}
    assert sum(balances.values()) == 2 * REWARD


def test_reward_cannot_be_spent_in_its_own_block():
    ledger, owner, recipient = funded_ledger()
    tx = recipient.sign(owner.address, 1, 0, 1)
    block = block_with(ledger, reward_tx(2, recipient.address), tx)
    rejected("insufficient_balance", lambda: ledger.append(block))


@pytest.mark.parametrize("case,code", [
    ("missing", "invalid_coinbase"), ("multiple", "invalid_coinbase"),
    ("misplaced", "invalid_coinbase"), ("inflated", "invalid_reward"),
    ("height", "invalid_reward"), ("bad_signature", "invalid_signature"),
    ("nonce_gap", "invalid_nonce"), ("balance", "insufficient_balance"),
    ("repeated_tx", "duplicate_transaction"),
])
def test_chain_revalidates_transactions_and_emission(case, code):
    ledger, owner, recipient = funded_ledger()
    coinbase = reward_tx(2, recipient.address)
    tx = owner.sign(recipient.address, 10, 0, 1)
    variants = {
        "missing": (tx,), "multiple": (coinbase, coinbase),
        "misplaced": (tx, coinbase), "inflated": (replace(coinbase, amount=REWARD + 1), tx),
        "height": (replace(coinbase, nonce=3), tx),
        "bad_signature": (coinbase, replace(tx, signature="00" * 64)),
        "nonce_gap": (coinbase, owner.sign(recipient.address, 10, 0, 2)),
        "balance": (coinbase, owner.sign(recipient.address, REWARD + 1, 0, 1)),
        "repeated_tx": (coinbase, tx, tx),
    }
    block = block_with(ledger, *variants[case])
    rejected(code, lambda: validate_chain((*ledger.blocks, block)))


@pytest.mark.parametrize("case,code", [
    ("index", "invalid_index"), ("previous", "bad_previous_hash"), ("timestamp", "bad_timestamp"),
    ("difficulty", "wrong_difficulty"), ("pow", "invalid_pow"), ("merkle", "bad_merkle_root"),
])
def test_header_validation(case, code):
    ledger, _, _ = funded_ledger()
    block = ledger.blocks[1]
    header = block.header
    no_pow = next(replace(header, nonce=n) for n in range(100)
                  if not replace(header, nonce=n).hash.startswith("0"))
    variants = {
        "index": replace(header, index=2), "previous": replace(header, previous_hash="a" * 64),
        "timestamp": replace(header, timestamp=GENESIS.header.timestamp),
        "difficulty": replace(header, difficulty=0), "pow": no_pow,
        "merkle": replace(header, merkle_root="b" * 64, nonce=0),
    }
    mutated = replace(block, header=variants[case])
    if case == "merkle":
        mutated, _ = mine_candidate(mutated)
    rejected(code, lambda: validate_chain((GENESIS, mutated)))


def test_genesis_consensus_and_foreign_wire_hash():
    assert Ledger().blocks == (GENESIS,)
    rejected("invalid_genesis", lambda: validate_chain(()))
    rejected("invalid_genesis", lambda: validate_chain(
        (replace(GENESIS, header=replace(GENESIS.header, timestamp=1)),)
    ))
    forged = {**GENESIS.to_dict(), "hash": "0" * 64}
    rejected("invalid_fields", lambda: Block.from_dict(forged))


def test_difficulty_rises_and_falls():
    ledger = Ledger()
    address = Wallet.generate().address
    for offset in (0, 1_000, 2_000, 3_000, 63_000, 123_000, 124_000):
        ledger.mine(address, START_MS + offset)
    assert [h.difficulty for h in ledger.headers] == [0, 1, 1, 1, 2, 2, 2, 1]
    assert chainwork(ledger.blocks) == 1 + 4 * 16 + 3 * 256
    assert expected_difficulty(ledger.headers) == 1
    validate_chain(ledger.blocks)


def test_size_limit_rejects_an_oversized_validly_mined_block():
    ledger, owner, recipient = funded_ledger()
    payments = [owner.sign(recipient.address, 10, 1, i) for i in range(1, 6)]
    block = block_with(ledger, reward_tx(2, owner.address, fees=5), *payments)
    assert block.size > MAX_BLOCK_BYTES and block.header.hash.startswith("0")
    rejected("block_too_large", lambda: ledger.append(block))
    assert len(ledger.blocks) == 2


def test_fees_prioritize_eligible_payments_and_retain_excess():
    result = fee_demo()
    assert [tx["fee"] for tx in result["selected"]] == [30, 26, 90]
    assert [tx["nonce"] for tx in result["selected"]] == [1, 1, 2]
    assert len(result["mempool_after"]) == 6
    assert result["miner_balance"] == 1146


def test_persistence_rebuilds_balances_and_rejects_corruption(tmp_path):
    path = tmp_path / "chain.json"
    ledger = Ledger(path)
    owner, recipient = Wallet.generate(), Wallet.generate()
    ledger.mine(owner.address, START_MS)
    tx = owner.sign(recipient.address, 75, 3, 1)
    ledger.submit(tx)
    ledger.mine(recipient.address, START_MS + 10_000)
    recovered = Ledger(path)
    assert recovered.blocks == ledger.blocks
    assert recovered.accounts == ledger.accounts
    payload = json.loads(path.read_bytes())
    assert set(payload) == {"network_id", "blocks"} and payload["network_id"] == NETWORK_ID
    payload["blocks"][2]["transactions"][1]["amount"] = 76
    path.write_text(json.dumps(payload), encoding="utf-8")
    rejected("invalid_state", lambda: Ledger(path))
    assert json.loads(path.read_bytes()) == payload


def test_failed_persistence_does_not_change_live_state(tmp_path, monkeypatch):
    ledger = Ledger(tmp_path / "chain.json")
    miner = Wallet.generate()
    candidate, _ = mine_candidate(ledger.candidate(miner.address, START_MS))

    def fail(_blocks):
        raise OSError("test I/O failure")

    monkeypatch.setattr(ledger, "save", fail)
    with pytest.raises(OSError, match="test I/O failure"):
        ledger.append(candidate)
    assert ledger.blocks == Ledger(ledger.path).blocks == (GENESIS,)
    assert ledger.accounts.balances == {}


@pytest.mark.parametrize("number", range(1, 6))
def test_attack_rejected(number):
    assert run_attack(number)["result"] == "PASS"
