"""Canonical wire data and local Ed25519 signing."""

import json
import re
from dataclasses import asdict, dataclass, fields, replace
from hashlib import sha256
from pathlib import Path

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)

NETWORK_ID = "ownchain-pzpi-23-9-v1"
COINBASE = "COINBASE"
ZERO_HASH = "0" * 64
MAX_INT = 2**63 - 1


class RuleError(ValueError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def canonical(value) -> bytes:
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False
    ).encode("ascii")


def require_fields(data, expected) -> None:
    if type(data) is not dict or set(data) != set(expected):
        raise RuleError("invalid_fields", "Unexpected or missing fields")


def bounded_int(value, name: str, minimum: int = 0, maximum: int = MAX_INT) -> None:
    if type(value) is not int or not minimum <= value <= maximum:
        raise RuleError("invalid_value", f"{name} must be an integer in [{minimum}, {maximum}]")


def hex_string(value, length: int, name: str) -> None:
    if type(value) is not str or len(value) != length or re.fullmatch("[0-9a-f]+", value) is None:
        raise RuleError("invalid_hex", f"{name} must contain {length} lowercase hex digits")


@dataclass(frozen=True, slots=True)
class Transaction:
    sender: str
    recipient: str
    amount: int
    fee: int
    nonce: int
    public_key: str
    signature: str

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict):
        require_fields(data, (field.name for field in fields(cls)))
        tx = cls(**data)
        tx.check_shape()
        return tx

    @property
    def is_coinbase(self) -> bool:
        return self.sender == COINBASE

    def check_shape(self) -> None:
        hex_string(self.recipient, 64, "recipient")
        bounded_int(self.amount, "amount", minimum=1)
        bounded_int(self.fee, "fee")
        bounded_int(self.nonce, "nonce", minimum=1)
        if self.is_coinbase:
            if self.public_key != "" or self.signature != "" or self.fee != 0:
                raise RuleError("invalid_coinbase", "Coinbase must have empty keys and zero fee")
        else:
            hex_string(self.sender, 64, "sender")
            hex_string(self.public_key, 64, "public_key")
            hex_string(self.signature, 128, "signature")

    def signing_bytes(self, network_id: str = NETWORK_ID) -> bytes:
        payload = self.to_dict()
        del payload["signature"]
        payload["network_id"] = network_id
        return canonical(payload)

    @property
    def txid(self) -> str:
        return sha256(canonical(self.to_dict())).hexdigest()

    def verify_signature(self) -> None:
        self.check_shape()
        if self.is_coinbase:
            raise RuleError("unexpected_coinbase", "Coinbase is only allowed as a block reward")
        key_bytes = bytes.fromhex(self.public_key)
        if sha256(key_bytes).hexdigest() != self.sender:
            raise RuleError("sender_key_mismatch", "Sender address does not match the public key")
        try:
            Ed25519PublicKey.from_public_bytes(key_bytes).verify(
                bytes.fromhex(self.signature), self.signing_bytes()
            )
        except InvalidSignature as exc:
            raise RuleError("invalid_signature", "Ed25519 signature verification failed") from exc


class Wallet:
    def __init__(self, key: Ed25519PrivateKey):
        self._key = key
        self.public_key = key.public_key().public_bytes(
            serialization.Encoding.Raw, serialization.PublicFormat.Raw
        ).hex()
        self.address = sha256(bytes.fromhex(self.public_key)).hexdigest()

    @classmethod
    def generate(cls):
        return cls(Ed25519PrivateKey.generate())

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        # Exclusive creation protects an existing wallet and requests owner-only POSIX access.
        import os

        with os.fdopen(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "wb") as stream:
            stream.write(self._key.private_bytes(
                serialization.Encoding.Raw,
                serialization.PrivateFormat.Raw,
                serialization.NoEncryption(),
            ))

    @classmethod
    def load(cls, path: Path):
        return cls(Ed25519PrivateKey.from_private_bytes(path.read_bytes()))

    def sign(self, recipient: str, amount: int, fee: int, nonce: int,
             network_id: str = NETWORK_ID) -> Transaction:
        tx = Transaction(self.address, recipient, amount, fee, nonce, self.public_key, "0" * 128)
        tx.check_shape()
        return replace(tx, signature=self._key.sign(tx.signing_bytes(network_id)).hex())


@dataclass(frozen=True, slots=True)
class Header:
    index: int
    timestamp: int
    previous_hash: str
    merkle_root: str
    difficulty: int
    nonce: int

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict):
        require_fields(data, (field.name for field in fields(cls)))
        header = cls(**data)
        header.check_shape()
        return header

    def check_shape(self) -> None:
        bounded_int(self.index, "index")
        bounded_int(self.timestamp, "timestamp")
        hex_string(self.previous_hash, 64, "previous_hash")
        hex_string(self.merkle_root, 64, "merkle_root")
        bounded_int(self.difficulty, "difficulty", maximum=64)
        bounded_int(self.nonce, "nonce")

    @property
    def hash(self) -> str:
        return sha256(canonical(self.to_dict())).hexdigest()


@dataclass(frozen=True, slots=True)
class Block:
    header: Header
    transactions: tuple[Transaction, ...]

    def to_dict(self) -> dict:
        return {"header": self.header.to_dict(),
                "transactions": [tx.to_dict() for tx in self.transactions]}

    @property
    def size(self) -> int:
        return len(canonical(self.to_dict()))

    @classmethod
    def from_dict(cls, data: dict):
        require_fields(data, ("header", "transactions"))
        if type(data["transactions"]) is not list:
            raise RuleError("invalid_fields", "Block transactions must be a list")
        return cls(Header.from_dict(data["header"]),
                   tuple(Transaction.from_dict(tx) for tx in data["transactions"]))
