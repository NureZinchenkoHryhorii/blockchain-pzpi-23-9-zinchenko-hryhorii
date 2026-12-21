from dataclasses import replace

import httpx
from fastapi.testclient import TestClient

from ownchain import node
from ownchain.demo import START_MS
from ownchain.ledger import Ledger, chainwork, mine_candidate, reward_tx
from ownchain.merkle import merkle_root
from ownchain.model import NETWORK_ID, Block, Wallet


def test_http_accepts_signed_payments_and_reports_rejections(tmp_path):
    owner, recipient = Wallet.generate(), Wallet.generate()
    with TestClient(node.create_app(tmp_path / "chain.json", 8001)) as client:
        assert client.get("/status").json()["height"] == 0
        mined = client.post("/mine", json={"miner": owner.address, "timestamp": START_MS})
        assert mined.status_code == 201
        duplicate = client.post("/blocks", json=mined.json()["block"])
        assert duplicate.status_code == 409 and duplicate.json()["code"] == "duplicate_block"
        tx = owner.sign(recipient.address, 1_000, 0, 1)
        fake = replace(tx, signature="00" * 64)
        failed = client.post("/transactions", json=fake.to_dict())
        assert failed.status_code == 422 and failed.json()["code"] == "invalid_signature"
        assert client.post("/transactions", json=tx.to_dict()).status_code == 201
        duplicate = client.post("/transactions", json=tx.to_dict())
        assert duplicate.status_code == 409 and duplicate.json()["code"] == "duplicate_mempool"
        second = owner.sign(recipient.address, 1_000, 0, 2)
        failed = client.post("/transactions", json=second.to_dict())
        assert failed.status_code == 422 and failed.json()["code"] == "insufficient_balance"
        assert client.get(f"/balance/{owner.address}").json()["available"] == 0
        assert client.get("/mempool").json()[0]["txid"] == tx.txid
        assert client.post("/mine", json={"miner": owner.address}).status_code == 201
        replay = client.post("/transactions", json=tx.to_dict())
        assert replay.status_code == 409 and replay.json()["code"] == "confirmed_replay"
        assert client.get("/validate").json()["valid"]
        assert client.post("/peers", json={"url": "http://127.0.0.1:8001"}).status_code == 422


def test_http_enforces_block_size_on_received_block(tmp_path):
    owner, recipient = Wallet.generate(), Wallet.generate()
    ledger = Ledger(tmp_path / "chain.json")
    ledger.mine(owner.address, START_MS)
    txs = (reward_tx(2, owner.address), *(owner.sign(recipient.address, 1, 0, n) for n in range(1, 6)))
    template = ledger.candidate(owner.address, START_MS + 10_000)
    block, _ = mine_candidate(Block(replace(template.header, merkle_root=merkle_root(txs)), txs))
    with TestClient(node.create_app(ledger.path, 8001)) as client:
        response = client.post("/blocks", json=block.to_dict())
        assert response.status_code == 422 and response.json()["code"] == "block_too_large"
        assert client.get("/status").json()["height"] == 1


def competing_ledgers(path):
    owner, second, recipient, miner = (Wallet.generate() for _ in range(4))
    left = Ledger(path)
    left.mine(owner.address, START_MS)
    left.mine(second.address, START_MS + 1_000)
    right = Ledger()
    assert right.adopt(left.blocks)
    shared = owner.sign(recipient.address, 100, 0, 1)
    losing = owner.sign(recipient.address, 200, 0, 2)
    restored = second.sign(recipient.address, 30, 2, 1)
    impossible = owner.sign(recipient.address, 600, 0, 3)
    for tx in (shared, losing, restored, impossible):
        left.submit(tx)
    for offset in (120_000, 130_000, 140_000):
        left.mine(miner.address, START_MS + offset)
    winner = owner.sign(miner.address, 850, 0, 2)
    for tx in (shared, winner):
        right.submit(tx)
    for offset in (2_000, 3_000):
        right.mine(miner.address, START_MS + offset)
    return left, right, shared, losing, restored, impossible


def test_equal_work_keeps_current_branch():
    left, right = Ledger(), Ledger()
    left.mine(Wallet.generate().address, START_MS)
    right.mine(Wallet.generate().address, START_MS)
    assert left.blocks != right.blocks and chainwork(left.blocks) == chainwork(right.blocks)
    assert left.adopt(right.blocks) is None


def test_network_ignores_advertised_work_and_rebuilds_orphaned_pool(tmp_path, monkeypatch):
    left, right, shared, losing, restored, impossible = competing_ledgers(tmp_path / "chain.json")
    assert len(left.blocks) > len(right.blocks)
    assert chainwork(left.blocks) == 81 and chainwork(right.blocks) == 305
    invalid_blocks = [block.to_dict() for block in right.blocks]
    invalid_blocks[-1]["header"]["difficulty"] = 5

    def fake_peer(request):
        assert request.url.path == "/chain"
        if request.url.port == 8002:
            return httpx.Response(200, json={"network_id": NETWORK_ID, "chainwork": 10**30,
                                             "blocks": invalid_blocks})
        return httpx.Response(200, json={"network_id": NETWORK_ID, "chainwork": -1,
                                         "blocks": [block.to_dict() for block in right.blocks]})

    monkeypatch.setattr(node, "http_client",
                        lambda: httpx.Client(transport=httpx.MockTransport(fake_peer)))
    with TestClient(node.create_app(left.path, 8001)) as client:
        for port in (8002, 8003):
            assert client.post("/peers", json={"url": f"http://127.0.0.1:{port}"}).is_success
        change = client.post("/sync").json()
        assert change["updated"] and change["source"].endswith("8003")
        assert change["chainwork"] == 305
        assert change["detached"] == 3 and change["attached"] == 2
        assert change["restored"] == [restored.txid]
        assert change["discarded"] == {shared.txid: "confirmed_replay",
                                       losing.txid: "stale_nonce", impossible.txid: "insufficient_balance"}
        assert "wrong_difficulty" in change["rejected"]["http://127.0.0.1:8002"]
        assert [tx["txid"] for tx in client.get("/mempool").json()] == [restored.txid]
        assert client.get("/validate").json()["tip"] == right.headers[-1].hash
    assert Ledger(left.path).blocks == right.blocks
