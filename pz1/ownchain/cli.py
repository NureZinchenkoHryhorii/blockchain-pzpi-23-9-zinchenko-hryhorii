"""Local wallets and commands for the node API."""

import argparse
import json
from pathlib import Path

import httpx

from .model import RuleError, Wallet
from .node import http_client


def main():
    parser = argparse.ArgumentParser(description="OwnChain CLI")
    parser.add_argument("--node", default="http://127.0.0.1:8001")
    commands = parser.add_subparsers(dest="command", required=True)
    wallet = commands.add_parser("wallet")
    wallet.add_argument("path", type=Path)
    send = commands.add_parser("send")
    send.add_argument("wallet", type=Path)
    send.add_argument("recipient")
    send.add_argument("amount", type=int)
    send.add_argument("--fee", type=int, default=0)
    send.add_argument("--nonce", type=int)
    commands.add_parser("mine").add_argument("address")
    commands.add_parser("balance").add_argument("address")
    commands.add_parser("add-peer").add_argument("url")
    commands.add_parser("remove-peer").add_argument("url")
    for command in ("chain", "status", "validate", "mempool", "sync"):
        commands.add_parser(command)
    args = parser.parse_args()
    try:
        if args.command == "wallet":
            local_wallet = Wallet.generate()
            local_wallet.save(args.path)
            result = {"address": local_wallet.address, "public_key": local_wallet.public_key,
                      "path": str(args.path)}
        else:
            with http_client(timeout=120) as client:
                result = invoke(client, args)
    except httpx.HTTPStatusError as exc:
        print(exc.response.text)
        raise SystemExit(1) from exc
    except (httpx.RequestError, OSError, ValueError, RuleError) as exc:
        print(str(exc))
        raise SystemExit(1) from exc
    print(json.dumps(result, indent=2, ensure_ascii=False))


def invoke(client: httpx.Client, args):
    def call(method: str, route: str, **kwargs):
        response = client.request(method, args.node.rstrip("/") + route, **kwargs)
        response.raise_for_status()
        return response.json()

    if args.command == "send":
        wallet = Wallet.load(args.wallet)
        nonce = args.nonce
        if nonce is None:
            nonce = call("GET", f"/balance/{wallet.address}")["next_nonce"]
        tx = wallet.sign(args.recipient, args.amount, args.fee, nonce)
        return call("POST", "/transactions", json=tx.to_dict())
    if args.command == "mine":
        return call("POST", "/mine", json={"miner": args.address})
    if args.command == "balance":
        return call("GET", f"/balance/{args.address}")
    if args.command in {"add-peer", "remove-peer"}:
        method = "POST" if args.command == "add-peer" else "DELETE"
        return call(method, "/peers", json={"url": args.url})
    if args.command == "sync":
        return call("POST", "/sync")
    return call("GET", f"/{args.command}")


if __name__ == "__main__":
    main()
