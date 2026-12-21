"""Loopback HTTP node. Keys and signing are handled by the CLI."""

import argparse
import os
import re
from pathlib import Path
from threading import RLock
from typing import Annotated

import httpx
import uvicorn
from fastapi import Body, FastAPI, Request
from fastapi.responses import JSONResponse

from .ledger import Ledger, chainwork, mine_candidate, validate_chain
from .model import NETWORK_ID, Block, RuleError, Transaction, hex_string, require_fields
from .pow import expected_difficulty

PeerBody = Annotated[dict, Body()]
DUPLICATES = {"duplicate_block", "duplicate_mempool", "confirmed_replay"}


def http_client(timeout: float = 5) -> httpx.Client:
    return httpx.Client(timeout=timeout, trust_env=False, follow_redirects=False)


class Node:
    def __init__(self, path: Path, port: int):
        self.ledger = Ledger(path.resolve())
        self.port = port
        self.peers: set[str] = set()
        self.lock = RLock()

    def peer_url(self, url) -> str:
        if type(url) is not str:
            raise RuleError("invalid_peer", "Expected a loopback HTTP node URL")
        match = re.fullmatch(r"http://127\.0\.0\.1:([1-9][0-9]{0,4})/?", url)
        if not match or not 1024 <= int(match[1]) <= 65535 or int(match[1]) == self.port:
            raise RuleError("invalid_peer", "Use http://127.0.0.1:PORT for a different node")
        return url.rstrip("/")

    def snapshot_peers(self) -> list[str]:
        with self.lock:
            return sorted(self.peers)

    def relay(self, route: str, payload: dict) -> dict:
        results = {}
        with http_client() as client:
            for peer in self.snapshot_peers():
                try:
                    results[peer] = client.post(peer + route, json=payload).status_code
                except httpx.RequestError as exc:
                    results[peer] = type(exc).__name__
        return results

    def sync(self) -> dict:
        candidates = []
        rejected = {}
        with http_client() as client:
            for peer in self.snapshot_peers():
                try:
                    response = client.get(peer + "/chain")
                    response.raise_for_status()
                    payload = response.json()
                    if payload["network_id"] != NETWORK_ID or type(payload["blocks"]) is not list:
                        raise RuleError("invalid_peer_chain", "Peer returned a different network or block list")
                    blocks = tuple(Block.from_dict(raw) for raw in payload["blocks"])
                    candidates.append((chainwork(blocks), peer, blocks))
                except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
                    rejected[peer] = str(exc)
        with self.lock:
            for work, peer, blocks in sorted(candidates, key=lambda row: (-row[0], row[1])):
                if work <= chainwork(self.ledger.blocks):
                    break
                try:
                    change = self.ledger.adopt(blocks)
                except RuleError as exc:
                    rejected[peer] = f"{exc.code}: {exc.message}"
                    continue
                if change is not None:
                    return {"updated": True, "source": peer, "chainwork": work,
                            "tip": self.ledger.blocks[-1].header.hash, "rejected": rejected, **change}
            return {"updated": False, "chainwork": chainwork(self.ledger.blocks),
                    "tip": self.ledger.blocks[-1].header.hash, "rejected": rejected}


def create_app(path: Path, port: int, launch_id: str | None = None) -> FastAPI:
    node = Node(path, port)
    ledger = node.ledger
    app = FastAPI(title="OwnChain PZ1")

    @app.exception_handler(RuleError)
    def rule_error(_request: Request, error: RuleError):
        return JSONResponse(
            {"code": error.code, "message": error.message},
            status_code=409 if error.code in DUPLICATES | {"bad_previous_hash", "invalid_index"} else 422,
        )

    @app.get("/status")
    def status():
        with node.lock:
            return {
                "network_id": NETWORK_ID, "pid": os.getpid(), "port": port, "launch_id": launch_id,
                "state_file": str(ledger.path), "height": len(ledger.blocks) - 1,
                "tip": ledger.blocks[-1].header.hash, "chainwork": chainwork(ledger.blocks),
                "next_difficulty": expected_difficulty(ledger.headers),
                "mempool_size": len(ledger.mempool.items), "peers": node.snapshot_peers(),
            }

    @app.get("/chain")
    def chain():
        with node.lock:
            blocks = ledger.blocks
        return {"network_id": NETWORK_ID, "chainwork": chainwork(blocks),
                "blocks": [block.to_dict() for block in blocks]}

    @app.get("/validate")
    def validate():
        with node.lock:
            blocks = ledger.blocks
        validate_chain(blocks)
        return {"valid": True, "height": len(blocks) - 1, "tip": blocks[-1].header.hash}

    @app.get("/balance/{address}")
    def balance(address: str):
        hex_string(address, 64, "address")
        with node.lock:
            confirmed = ledger.accounts.balances.get(address, 0)
            nonce = ledger.accounts.nonces.get(address, 0)
            reserved = ledger.mempool.reserved.get(address, 0)
            return {"address": address, "confirmed": confirmed, "reserved": reserved,
                    "available": confirmed - reserved, "confirmed_nonce": nonce,
                    "next_nonce": nonce + ledger.mempool.counts.get(address, 0) + 1}

    @app.get("/mempool")
    def mempool():
        with node.lock:
            return [{"txid": txid, **tx.to_dict()} for txid, tx in ledger.mempool.items.items()]

    @app.post("/peers")
    def add_peer(data: PeerBody):
        require_fields(data, ("url",))
        url = node.peer_url(data["url"])
        with node.lock:
            node.peers.add(url)
            return {"peers": node.snapshot_peers()}

    @app.delete("/peers")
    def remove_peer(data: PeerBody):
        require_fields(data, ("url",))
        url = node.peer_url(data["url"])
        with node.lock:
            node.peers.discard(url)
            return {"peers": node.snapshot_peers()}

    @app.post("/sync")
    def sync():
        return node.sync()

    @app.post("/transactions", status_code=201)
    def submit(data: PeerBody):
        tx = Transaction.from_dict(data)
        with node.lock:
            txid = ledger.submit(tx)
        return {"txid": txid, "relay": node.relay("/transactions", tx.to_dict())}

    @app.post("/blocks", status_code=201)
    def submit_block(data: PeerBody):
        block = Block.from_dict(data)
        try:
            with node.lock:
                ledger.append(block)
        except RuleError as error:
            if error.code not in {"bad_previous_hash", "invalid_index"}:
                raise
            # A competing or ahead peer may have the rest of the chain.
            sync_result = node.sync()
            with node.lock:
                if block.header.hash not in {header.hash for header in ledger.headers}:
                    raise error
            return {"hash": block.header.hash, "sync": sync_result}
        return {"hash": block.header.hash, "relay": node.relay("/blocks", block.to_dict())}

    @app.post("/mine", status_code=201)
    def mine(data: PeerBody):
        if set(data) not in ({"miner"}, {"miner", "timestamp"}):
            raise RuleError("invalid_fields", "Mining requires miner and optionally timestamp")
        with node.lock:
            candidate = ledger.candidate(data["miner"], data.get("timestamp"))
        block, attempts = mine_candidate(candidate)
        with node.lock:
            ledger.append(block)
        return {"hash": block.header.hash, "block": block.to_dict(), "attempts": attempts,
                "size": block.size, "relay": node.relay("/blocks", block.to_dict())}

    return app


def main():
    parser = argparse.ArgumentParser(description="Run an OwnChain HTTP node")
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--state", type=Path, required=True)
    parser.add_argument("--launch-id")
    args = parser.parse_args()
    uvicorn.run(create_app(args.state, args.port, args.launch_id), host="127.0.0.1", port=args.port)


if __name__ == "__main__":
    main()
