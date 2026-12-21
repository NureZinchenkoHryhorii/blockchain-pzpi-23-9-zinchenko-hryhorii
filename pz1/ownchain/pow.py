"""Header mining and deterministic difficulty adjustment."""

from dataclasses import replace
from hashlib import sha256

from .model import MAX_INT, Header, RuleError, canonical

RETARGET_BLOCKS = 3
TARGET_MS = 10_000
MIN_DIFFICULTY = 1
MAX_DIFFICULTY = 5
INITIAL_DIFFICULTY = 1


def expected_difficulty(headers) -> int:
    height = len(headers)
    if height == 1:
        return INITIAL_DIFFICULTY
    previous = headers[-1].difficulty
    if (height - 1) % RETARGET_BLOCKS:
        return previous
    elapsed = headers[-1].timestamp - headers[-RETARGET_BLOCKS].timestamp
    target = (RETARGET_BLOCKS - 1) * TARGET_MS
    if 2 * elapsed < target:
        return min(MAX_DIFFICULTY, previous + 1)
    if elapsed > 2 * target:
        return max(MIN_DIFFICULTY, previous - 1)
    return previous


def mine_header(header: Header) -> tuple[Header, int]:
    """Return the first valid nonce at or above the start and the attempt count."""
    header.check_shape()
    desired = "0" * header.difficulty
    # Only the decimal integer nonce changes in the canonical JSON.
    before, after = canonical(replace(header, nonce=0).to_dict()).split(b'"nonce":0,')
    prefix = before + b'"nonce":'
    suffix = b"," + after
    for nonce in range(header.nonce, MAX_INT + 1):
        digest = sha256(prefix + str(nonce).encode("ascii") + suffix).hexdigest()
        if digest.startswith(desired):
            return replace(header, nonce=nonce), nonce - header.nonce + 1
    raise RuleError("nonce_exhausted", "Header nonce space exhausted")
