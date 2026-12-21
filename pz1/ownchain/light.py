"""Header-only verification of transaction inclusion."""

from .ledger import GENESIS, check_header
from .merkle import MerkleProof, verify_proof
from .model import Header, RuleError, Transaction


class LightClient:
    def __init__(self, headers: tuple[Header, ...]):
        if not headers:
            raise RuleError("invalid_genesis", "No headers")
        headers[0].check_shape()
        if headers[0] != GENESIS.header:
            raise RuleError("invalid_genesis", "Unexpected genesis header")
        history = [headers[0]]
        for header in headers[1:]:
            check_header(header, history)
            history.append(header)
        self.headers = tuple(history)

    def includes(self, height: int, tx: Transaction, proof: MerkleProof) -> bool:
        if type(height) is not int or not 0 <= height < len(self.headers):
            return False
        return verify_proof(tx, proof, self.headers[height].merkle_root)
