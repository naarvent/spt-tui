"""Check that a yt-dlp ``SHA2-256SUMS`` file was signed by yt-dlp's own release key.

The checksums come from the same place as the program: whoever could replace one could replace the
other. yt-dlp also signs them (``SHA2-256SUMS.sig``, an OpenPGP detached signature), and that key is
not on GitHub's side. Windows has no ``gpg``, so the one kind of signature yt-dlp makes (version 4,
RSA, SHA-256 / SHA-512) is checked here, against the public key below and no other.

Key: "Simon Sawicki (yt-dlp signing key)", from ``public.key`` in yt-dlp's repository.
"""
from __future__ import annotations

import base64
import hashlib
import hmac

FINGERPRINT = "ac0cbbe6848d6a873464af4e57cf65933b5a7581"
_E = 65537
_N = int.from_bytes(base64.b64decode(
    "9Kxfc4xjwLdLYZbeQtXm83HAFV+zW9b/nqkI5PlhGXUxE1QoN1gDOZ4AK5R3Zv32as1IDvqQGKwetBinoO331A3/ktFx"
    "ShGXXkS2HgGqqioUom1WpQ47zgTs7bt1utOxyxE0AKgO8Ez7iLdlqpqS+tDSHMq9uy8apoHTd5jb2doizvmz9Jykfwvj"
    "4BPR+MrcsA2tdszMej5mQp1Tjjrul2RBZnVMcXUPXxQ6nfS3ASmNiwznEmKNbGmNGFomVh7c1aGbtZDs450uRY6v8gRy"
    "SyJgx+6TcR5u7Pz52rq6ZkBbQxa7pLftpYQ56SlJhq/yP9yB6h/1/vZz6EuLoqkOR6W5QfASvuFn6WohIO+S577jj32S"
    "DymMl2v9AO0KIzMIDqw/PKM0/lQpCpJCfoo12e4BzY5nAWlHSiu3wyBDmCOty8nOkFpBkE4oBX30lF1hwwjvWlzYT93o"
    "6hVoBjLQlLK25HCZFrlmO6uQEcv9OR20jNyuA1PXqrZ8ZoldVkPJ17iPSYCUEb4eT05J8uS7cas3Jqr1jvU4xwW67NeA"
    "TxDvX3F8Si/whQW81w0r7wIAK3aqpTKJ3EP8onE5Xy+qsyfBChYqlteEDE3QJ+krrmU6HVwk4iJ8KE+1o47hTyinb3x9"
    "Rj+G56nc058y8QkgyBLX8nz7CF/vRiOyZJP82Y0="), "big")
# DER prefixes of DigestInfo (RFC 8017, 9.2) by OpenPGP hash number.
_HASHES = {
    8: ("sha256", bytes.fromhex("3031300d060960864801650304020105000420")),
    10: ("sha512", bytes.fromhex("3051300d060960864801650304020305000440")),
}


def _packet_body(sig: bytes) -> bytes:
    """The body of the (only) signature packet; ValueError if it is something else."""
    tag = sig[0]
    if not tag & 0x80:
        raise ValueError("not a binary OpenPGP signature")
    if tag & 0x40:                                  # new format
        kind, first = tag & 0x3F, sig[1]
        if first < 192:
            size, at = first, 2
        elif first < 224:
            size, at = ((first - 192) << 8) + sig[2] + 192, 3
        elif first == 255:
            size, at = int.from_bytes(sig[2:6], "big"), 6
        else:
            raise ValueError("partial packets are not used in signatures")
    else:
        kind, width = (tag >> 2) & 0x0F, {0: 1, 1: 2, 2: 4}.get(tag & 3, 0)
        if not width:
            raise ValueError("packet without a length")
        size, at = int.from_bytes(sig[1:1 + width], "big"), 1 + width
    if kind != 2 or len(sig) != at + size:
        raise ValueError("not one signature packet")
    return sig[at:]


def verify(data: bytes, sig: bytes) -> bool:
    """``sig`` is a valid signature of ``data`` by yt-dlp's key. Never raises."""
    try:
        body = _packet_body(sig)
        version, sigclass, algo, hash_no = body[0], body[1], body[2], body[3]
        if version != 4 or sigclass != 0 or algo not in (1, 3) or hash_no not in _HASHES:
            return False
        hashed_end = 6 + int.from_bytes(body[4:6], "big")
        hashed = body[:hashed_end]
        rest = hashed_end + 2 + int.from_bytes(body[hashed_end:hashed_end + 2], "big")
        left16, mpi = body[rest:rest + 2], body[rest + 2:]
        bits = int.from_bytes(mpi[:2], "big")
        value = mpi[2:]
        if len(value) != (bits + 7) // 8:
            return False
        name, prefix = _HASHES[hash_no]
        digest = hashlib.new(name, data + hashed + b"\x04\xff" + len(hashed).to_bytes(4, "big")).digest()
        if digest[:2] != left16:
            return False
        s = int.from_bytes(value, "big")
        if s >= _N:
            return False
        size = (_N.bit_length() + 7) // 8
        info = prefix + digest
        expected = b"\x00\x01" + b"\xff" * (size - len(info) - 3) + b"\x00" + info
        return hmac.compare_digest(pow(s, _E, _N).to_bytes(size, "big"), expected)
    except (IndexError, ValueError, OverflowError):
        return False
