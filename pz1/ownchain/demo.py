"""Reproducible checks on throwaway local data and three real HTTP processes."""

import argparse
import json
import tempfile
from dataclasses import asdict, replace
from pathlib import Path

from .cluster import PORTS, connect, request, start_node, stop_process
from .ledger import GENESIS, MAX_BLOCK_BYTES, REWARD, Ledger, mine_candidate, validate_chain
from .light import LightClient
from .merkle import merkle_proof, merkle_root
from .model import Block, RuleError, Wallet, canonical
from .node import http_client

START_MS = GENESIS.header.timestamp + 100_000


def verify(condition: bool, message: str) -> None:
    if not condition:
        raise RuntimeError(message)


def record(label: str, data) -> None:
    print(f"{label} {json.dumps(data, ensure_ascii=False, sort_keys=True)}", flush=True)


def funded_ledger():
    ledger = Ledger()
    owner, recipient = Wallet.generate(), Wallet.generate()
    ledger.mine(owner.address, START_MS)
    return ledger, owner, recipient


def historical_payment():
    ledger, owner, recipient = funded_ledger()
    tx = owner.sign(recipient.address, 50, 3, 1)
    ledger.submit(tx)
    ledger.mine(owner.address, START_MS + 10_000)
    ledger.mine(owner.address, START_MS + 20_000)
    return ledger, tx, recipient


def tamper_amount():
    ledger, tx, _ = historical_payment()
    validate_chain(ledger.blocks)
    old = ledger.blocks[2]
    altered = replace(old, transactions=(old.transactions[0], replace(tx, amount=tx.amount + 1)))
    chain = (*ledger.blocks[:2], altered, *ledger.blocks[3:])
    return ({"valid": True, "height": 3, "amount": tx.amount, "txid": tx.txid},
            {"block": 2, "new_amount": tx.amount + 1, "header_unchanged": True},
            lambda: validate_chain(chain), "bad_merkle_root")


def tamper_remined_block():
    ledger, _, recipient = historical_payment()
    validate_chain(ledger.blocks)
    old = ledger.blocks[2]
    altered_txs = (replace(old.transactions[0], recipient=recipient.address), *old.transactions[1:])
    altered_header = replace(old.header, nonce=0, merkle_root=merkle_root(altered_txs))
    altered, attempts = mine_candidate(Block(altered_header, altered_txs))
    prefix = (*ledger.blocks[:2], altered)
    validate_chain(prefix)
    successor = ledger.blocks[3]
    verify(altered.header.hash != successor.header.previous_hash, "Changed header must break the link")
    return ({"valid": True, "old_hash": old.header.hash,
             "successor_previous_hash": successor.header.previous_hash},
            {"block": 2, "rewritten_coinbase_recipient": recipient.address,
             "new_hash": altered.header.hash, "nonce": altered.header.nonce,
             "difficulty": altered.header.difficulty, "attempts": attempts,
             "merkle_root": altered.header.merkle_root, "altered_prefix_valid": True},
            lambda: validate_chain((*prefix, successor)), "bad_previous_hash")


def invalid_signature():
    ledger, owner, recipient = funded_ledger()
    tx = owner.sign(recipient.address, 50, 3, 1)
    tx.verify_signature()
    altered = replace(tx, signature="00" * 64)
    return ({"original_signature_valid": True, "balance": REWARD, "nonce": tx.nonce},
            {"replaced_signature": altered.signature, "other_fields_unchanged": True},
            lambda: ledger.submit(altered), "invalid_signature")


def double_spend():
    ledger, owner, recipient = funded_ledger()
    other = Wallet.generate()
    first = owner.sign(recipient.address, REWARD, 0, 1)
    second = owner.sign(other.address, REWARD, 0, 2)
    ledger.submit(first)
    return ({"confirmed_balance": REWARD, "both_payments_individually_spend": REWARD},
            {"first_accepted": first.txid, "reserved": ledger.mempool.reserved[owner.address],
             "second_txid": second.txid, "second_nonce": second.nonce},
            lambda: ledger.submit(second), "insufficient_balance")


def confirmed_replay():
    ledger, tx, _ = historical_payment()
    validate_chain(ledger.blocks)
    return ({"valid": True, "confirmed_txid": tx.txid,
             "confirmed_nonce": ledger.accounts.nonces[tx.sender]},
            {"resubmitted_txid": tx.txid, "resubmitted_nonce": tx.nonce},
            lambda: ledger.submit(tx), "confirmed_replay")


ATTACKS = {
    1: tamper_amount, 2: tamper_remined_block, 3: invalid_signature,
    4: double_spend, 5: confirmed_replay,
}


def run_attack(number: int) -> dict:
    scenario = ATTACKS[number]
    initial, action, rejection, expected = scenario()
    try:
        rejection()
    except RuleError as error:
        return {"attack": number, "scenario": scenario.__name__, "initial": initial,
                "action": action, "response": "rejected", "expected_code": expected,
                "code": error.code, "message": error.message,
                "result": "PASS" if error.code == expected else "FAIL"}
    return {"attack": number, "scenario": scenario.__name__, "initial": initial,
            "action": action, "response": "accepted", "expected_code": expected, "result": "FAIL"}


def merkle_demo() -> dict:
    ledger, owner, recipient = funded_ledger()
    payments = (owner.sign(recipient.address, 100, 4, 1), owner.sign(recipient.address, 200, 8, 2))
    for tx in payments:
        ledger.submit(tx)
    block, _ = ledger.mine(owner.address, START_MS + 10_000)
    index = block.transactions.index(payments[1])
    proof = merkle_proof(block.transactions, index)
    client = LightClient(ledger.headers)
    good = client.includes(block.header.index, payments[1], proof)
    changed = client.includes(block.header.index, replace(payments[1], amount=201), proof)
    verify(good and not changed, "Merkle inclusion check did not distinguish original and changed data")
    return {"result": "PASS", "header_count": len(client.headers), "height": block.header.index,
            "block_hash": block.header.hash, "root": block.header.merkle_root, "proof": asdict(proof),
            "txid": payments[1].txid, "original_amount": 200, "changed_amount": 201,
            "original_included": good, "changed_included": changed}


def fee_demo() -> dict:
    ledger = Ledger()
    senders = [Wallet.generate() for _ in range(3)]
    receiver, miner = Wallet.generate(), Wallet.generate()
    for i, sender in enumerate(senders):
        ledger.mine(sender.address, START_MS + i * 10_000)
    pending = []
    fee_groups = ((26, 90, 2), (30, 20, 11), (25, 10, 5))
    for sender, fees in zip(senders, fee_groups):
        for nonce, fee in enumerate(fees, start=1):
            tx = sender.sign(receiver.address, 50, fee, nonce)
            ledger.submit(tx)
            pending.append(tx)
    pending_bytes = sum(len(canonical(tx.to_dict())) for tx in pending)
    block, _ = ledger.mine(miner.address, START_MS + 30_000)
    chosen = block.transactions[1:]
    fees = [tx.fee for tx in chosen]
    remaining = list(ledger.mempool.items.values())
    verify(pending_bytes > MAX_BLOCK_BYTES, "The pending transactions must exceed one block")
    verify(fees[:3] == [30, 26, 90] and 0 < len(chosen) < len(pending),
           "Unexpected fee or nonce order")
    verify(block.size <= MAX_BLOCK_BYTES and len(remaining) == len(pending) - len(chosen),
           "The block limit or mempool retention failed")
    balance = ledger.accounts.balances[miner.address]
    verify(balance == REWARD + sum(fees), "Miner did not receive exactly the subsidy and fees")

    def details(txs):
        return [{"txid": tx.txid, "sender": tx.sender, "nonce": tx.nonce, "fee": tx.fee} for tx in txs]

    return {"result": "PASS", "pending_before": details(pending), "pending_bytes": pending_bytes,
            "selected": details(chosen), "mempool_after": details(remaining),
            "block_bytes": block.size, "max_block_bytes": MAX_BLOCK_BYTES,
            "subsidy": REWARD, "fees": sum(fees), "miner_balance": balance}


def fork_demo(directory: Path, node_logs: Path | None) -> None:
    processes = {}
    paths = {port: directory / f"node-{port}.json" for port in PORTS}
    logs = node_logs or directory
    owner, recipient, other_miner = (Wallet.generate() for _ in range(3))
    with http_client(timeout=20) as client:
        def call(port, method, route, payload=None):
            return request(client, port, method, route, payload)

        def snapshot():
            return [call(port, "GET", "/status") for port in PORTS]

        def mine(port, miner, offset):
            return call(port, "POST", "/mine", {"miner": miner.address, "timestamp": START_MS + offset})

        def common_tip(states):
            return len({state["tip"] for state in states}) == 1

        try:
            for port in PORTS:
                processes[port] = start_node(port, paths[port], logs / f"node-{port}.log")
            connect(client, 8001, 8002)
            connect(client, 8002, 8003)
            started = snapshot()
            verify(len({state["pid"] for state in started}) == 3 and common_tip(started),
                   "Expected three PIDs and one genesis")
            record("NODES_STARTED", started)
            funded = mine(8001, owner, 0)
            common_tx = owner.sign(recipient.address, 30, 2, 1)
            sent = call(8001, "POST", "/transactions", common_tx.to_dict())
            pools = {p: [tx["txid"] for tx in call(p, "GET", "/mempool")] for p in PORTS}
            verify(all(pool == [common_tx.txid] for pool in pools.values()), "Transaction relay failed")
            record("TRANSACTION_RELAY", {"origin": 8001, "response": sent, "pools": pools})
            common = mine(8003, other_miner, 1_000)
            duplicate = client.post("http://127.0.0.1:8002/blocks", json=common["block"])
            verify(duplicate.status_code == 409 and duplicate.json()["code"] == "duplicate_block",
                   "Duplicate block was not identified")
            synchronized = snapshot()
            verify(common_tip(synchronized) and all(state["height"] == 2 for state in synchronized),
                   "Mined blocks did not propagate")
            record("BLOCK_RELAY", {"height_1": funded["hash"], "height_2": common["hash"],
                                  "duplicate": duplicate.json(), "nodes": synchronized})

            connect(client, 8001, 8002, False)
            split = snapshot()
            verify(not split[0]["peers"] and len(split[1]["peers"]) == 1, "Partition is incomplete")
            record("PARTITIONED", split)
            stranded = owner.sign(recipient.address, 120, 7, 2)
            call(8001, "POST", "/transactions", stranded.to_dict())
            for offset in (120_000, 130_000, 140_000):
                mine(8001, owner, offset)
            for offset in (2_000, 3_000):
                mine(8002, other_miner, offset)
            before = snapshot()
            left, right, third = before
            verify(left["height"] > right["height"] and left["chainwork"] < right["chainwork"]
                   and left["tip"] != right["tip"] and right["tip"] == third["tip"],
                   "The shorter valid branch must have higher accumulated work")
            for port in PORTS:
                verify(call(port, "GET", "/validate")["valid"], f"Branch is invalid on port {port}")
            branches = {port: [block["header"] for block in call(port, "GET", "/chain")["blocks"]]
                        for port in PORTS}
            verify(not call(8001, "GET", "/mempool"), "The stranded transaction should be confirmed locally")
            record("FORK", {"states": before, "headers": branches, "stranded_txid": stranded.txid})

            connect(client, 8001, 8002)
            changes = {port: call(port, "POST", "/sync") for port in PORTS}
            verify(changes[8001]["updated"] and changes[8001]["detached"] == 3
                   and changes[8001]["attached"] == 2 and changes[8001]["restored"] == [stranded.txid],
                   "Reorganization or restoration is incorrect")
            after = snapshot()
            verify(common_tip(after) and after[0]["tip"] == right["tip"], "Nodes did not converge")
            record("REORG", {"sync": changes, "nodes": after})
            restored = call(8001, "GET", "/mempool")
            balance = call(8001, "GET", f"/balance/{owner.address}")
            verify([tx["txid"] for tx in restored] == [stranded.txid] and balance["reserved"] == 127,
                   "Only the eligible orphaned payment should return to the mempool")
            record("MEMPOOL_RESTORED", {"port": 8001, "mempool": restored, "sender_balance": balance})

            before_restart = call(8003, "GET", "/status")
            before_balance = call(8003, "GET", f"/balance/{owner.address}")
            stop_process(processes[8003])
            processes[8003] = start_node(8003, paths[8003], logs / "node-8003.log")
            restarted = call(8003, "GET", "/status")
            reloaded_balance = call(8003, "GET", f"/balance/{owner.address}")
            verify(restarted["pid"] != before_restart["pid"] and restarted["tip"] == before_restart["tip"]
                   and restarted["chainwork"] == before_restart["chainwork"]
                   and reloaded_balance == before_balance and call(8003, "GET", "/validate")["valid"],
                   "The restarted process did not recover its own validated chain")
            record("RESTART", {"before": before_restart, "after": restarted,
                               "recomputed_balance": reloaded_balance, "valid": True})
            connect(client, 8002, 8003)
            record("PASS", {"nodes": 3, "fork": True, "restored_transactions": 1, "restart": True})
        finally:
            for process in processes.values():
                stop_process(process)


def main():
    parser = argparse.ArgumentParser(description="Run local OwnChain demonstrations")
    commands = parser.add_subparsers(dest="command", required=True)
    attacks = commands.add_parser("attacks")
    attacks.add_argument("number", nargs="?", type=int, choices=ATTACKS)
    fork = commands.add_parser("fork")
    fork.add_argument("--node-logs", type=Path)
    commands.add_parser("merkle")
    commands.add_parser("fees")
    args = parser.parse_args()
    if args.command == "attacks":
        numbers = ATTACKS if args.number is None else (args.number,)
        results = [run_attack(number) for number in numbers]
        for result in results:
            record(result["result"], result)
        verify(all(result["result"] == "PASS" for result in results), "An attack check failed")
    elif args.command == "merkle":
        record("MERKLE_PROOF", merkle_demo())
    elif args.command == "fees":
        record("FEE_SELECTION", fee_demo())
    else:
        directory = Path("state")
        directory.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="fork-", dir=directory) as work:
            fork_demo(Path(work), args.node_logs)


if __name__ == "__main__":
    main()
