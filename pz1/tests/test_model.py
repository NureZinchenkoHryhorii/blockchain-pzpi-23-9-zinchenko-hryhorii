from dataclasses import replace
from hashlib import sha256

import pytest

from ownchain.demo import START_MS, funded_ledger, merkle_demo
from ownchain.merkle import EMPTY_ROOT, merkle_proof, merkle_root, verify_proof
from ownchain.model import RuleError, Transaction, Wallet, canonical
from ownchain.pow import mine_header


def test_wallet_save_load_and_sign(tmp_path):
    wallet, recipient = Wallet.generate(), Wallet.generate()
    path = tmp_path / "wallets" / "owner.key"
    wallet.save(path)
    restored = Wallet.load(path)
    assert wallet.address == restored.address == sha256(bytes.fromhex(wallet.public_key)).hexdigest()
    tx = restored.sign(recipient.address, 50, 1, 1)
    tx.verify_signature()
    assert tx == wallet.sign(recipient.address, 50, 1, 1)
    with pytest.raises(FileExistsError):
        recipient.save(path)


def test_deterministic_serialization_and_ids():
    wallet, recipient = Wallet.generate(), Wallet.generate()
    tx = wallet.sign(recipient.address, 50, 1, 1)
    reversed_fields = dict(reversed(list(tx.to_dict().items())))
    assert canonical(tx.to_dict()) == canonical(reversed_fields)
    assert Transaction.from_dict(reversed_fields).txid == tx.txid
    assert tx.txid == sha256(canonical(tx.to_dict())).hexdigest()
    assert b'"network_id":"ownchain-pzpi-23-9-v1"' in tx.signing_bytes()
    assert b'"signature"' not in tx.signing_bytes()
    ledger, _, _ = funded_ledger()
    header = ledger.blocks[-1].header
    assert header.hash == sha256(canonical(dict(reversed(list(header.to_dict().items()))))).hexdigest()


def test_signature_is_network_bound():
    wallet, recipient = Wallet.generate(), Wallet.generate()
    tx = wallet.sign(recipient.address, 20, 1, 1, network_id="other-network")
    with pytest.raises(RuleError, match="signature verification") as error:
        tx.verify_signature()
    assert error.value.code == "invalid_signature"


@pytest.mark.parametrize("field,value", [("amount", 51), ("fee", 2), ("nonce", 2), ("recipient", "f" * 64)])
def test_signature_covers_payment_fields(field, value):
    wallet, recipient = Wallet.generate(), Wallet.generate()
    tx = replace(wallet.sign(recipient.address, 50, 1, 1), **{field: value})
    with pytest.raises(RuleError) as error:
        tx.verify_signature()
    assert error.value.code == "invalid_signature"


def test_public_key_must_match_sender():
    wallet, recipient = Wallet.generate(), Wallet.generate()
    tx = replace(wallet.sign(recipient.address, 50, 1, 1), public_key=recipient.public_key)
    with pytest.raises(RuleError) as error:
        tx.verify_signature()
    assert error.value.code == "sender_key_mismatch"


@pytest.mark.parametrize("field,value", [
    ("amount", 0), ("amount", -1), ("amount", 1.5), ("amount", True), ("amount", "1"),
    ("fee", -1), ("fee", False), ("nonce", 0), ("nonce", 1.0), ("amount", 2**63),
])
def test_transaction_rejects_bad_wire_values(field, value):
    wallet, recipient = Wallet.generate(), Wallet.generate()
    data = wallet.sign(recipient.address, 50, 1, 1).to_dict()
    data[field] = value
    with pytest.raises(RuleError) as error:
        Transaction.from_dict(data)
    assert error.value.code == "invalid_value"


def sample_payments(count):
    owner, recipient = Wallet.generate(), Wallet.generate()
    return [owner.sign(recipient.address, 10, 0, i + 1) for i in range(count)]


def independent_leaf(tx):
    return sha256(b"\x00" + canonical(tx.to_dict())).digest()


def independent_parent(left, right):
    return sha256(b"\x01" + left + right).digest()


def test_merkle_even():
    txs = sample_payments(4)
    a, b, c, d = map(independent_leaf, txs)
    expected = independent_parent(independent_parent(a, b), independent_parent(c, d))
    assert merkle_root(txs) == expected.hex()


def test_merkle_odd():
    txs = sample_payments(3)
    a, b, c = map(independent_leaf, txs)
    expected = independent_parent(independent_parent(a, b), independent_parent(c, c))
    assert merkle_root(txs) == expected.hex()


def test_merkle_empty_and_single():
    tx, = sample_payments(1)
    assert merkle_root([]) == EMPTY_ROOT == sha256(b"").hexdigest()
    assert merkle_root([tx]) == independent_leaf(tx).hex()
    assert verify_proof(tx, merkle_proof([tx], 0), merkle_root([tx]))


def test_merkle_proof_rejects_changed_sibling_and_includes_each_leaf():
    txs = sample_payments(5)
    root = merkle_root(txs)
    for i, tx in enumerate(txs):
        proof = merkle_proof(txs, i)
        assert verify_proof(tx, proof, root)
        assert not verify_proof(tx, replace(proof, siblings=("ab" * 32, *proof.siblings[1:])), root)
    assert merkle_demo()["result"] == "PASS"


def test_light_client_rejects_unlinked_headers():
    from ownchain.light import LightClient

    ledger, owner, _ = funded_ledger()
    ledger.mine(owner.address, START_MS + 10_000)
    bad = replace(ledger.headers[-1], previous_hash="f" * 64)
    with pytest.raises(RuleError) as error:
        LightClient((*ledger.headers[:-1], bad))
    assert error.value.code == "bad_previous_hash"


def test_pow_uses_canonical_header_hash():
    ledger, _, _ = funded_ledger()
    candidate = replace(ledger.headers[-1], difficulty=2, nonce=0)
    mined, attempts = mine_header(candidate)
    assert mined.hash.startswith("00")
    assert mined.hash == sha256(canonical(mined.to_dict())).hexdigest()
    assert attempts == mined.nonce + 1
    assert all(not replace(candidate, nonce=n).hash.startswith("00") for n in range(mined.nonce))
