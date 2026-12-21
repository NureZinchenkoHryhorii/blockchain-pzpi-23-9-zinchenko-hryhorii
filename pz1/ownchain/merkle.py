"""Domain-separated Merkle tree and transaction inclusion proof."""

from dataclasses import dataclass
from hashlib import sha256

from .model import Transaction, canonical

EMPTY_ROOT = sha256(b"").hexdigest()


def leaf(tx: Transaction) -> bytes:
    return sha256(b"\x00" + canonical(tx.to_dict())).digest()


def parent(left: bytes, right: bytes) -> bytes:
    return sha256(b"\x01" + left + right).digest()


def next_level(hashes: list[bytes]) -> list[bytes]:
    if len(hashes) % 2:
        hashes = hashes + [hashes[-1]]
    return [parent(hashes[i], hashes[i + 1]) for i in range(0, len(hashes), 2)]


def merkle_root(transactions) -> str:
    level = [leaf(tx) for tx in transactions]
    if not level:
        return EMPTY_ROOT
    while len(level) > 1:
        level = next_level(level)
    return level[0].hex()


@dataclass(frozen=True, slots=True)
class MerkleProof:
    index: int
    leaf_count: int
    siblings: tuple[str, ...]


def merkle_proof(transactions, index: int) -> MerkleProof:
    level = [leaf(tx) for tx in transactions]
    count = len(level)
    if type(index) is not int or not 0 <= index < count:
        raise IndexError("Transaction index is outside the Merkle tree")
    position = index
    siblings = []
    while len(level) > 1:
        sibling = min(position ^ 1, len(level) - 1)
        siblings.append(level[sibling].hex())
        position //= 2
        level = next_level(level)
    return MerkleProof(index, count, tuple(siblings))


def verify_proof(tx: Transaction, proof: MerkleProof, root: str) -> bool:
    position, count = proof.index, proof.leaf_count
    if type(position) is not int or type(count) is not int or not 0 <= position < count:
        return False
    if len(proof.siblings) != (count - 1).bit_length():
        return False
    current = leaf(tx)
    for encoded in proof.siblings:
        if type(encoded) is not str or len(encoded) != 64:
            return False
        try:
            sibling = bytes.fromhex(encoded)
        except ValueError:
            return False
        if len(sibling) != 32 or (position ^ 1 >= count and sibling != current):
            return False
        current = parent(sibling, current) if position % 2 else parent(current, sibling)
        position //= 2
        count = (count + 1) // 2
    return current.hex() == root
