"""New SSH key pairs, only in memory. The private key leaves this module only locked with the PIN: PuTTY (.ppk version 3) and OpenSSH."""
import base64
import hashlib
import hmac
import os
import struct

from django.views.decorators.debug import sensitive_variables


def _s(data):
    return struct.pack(">I", len(data)) + data


def _lines(data):
    text = base64.b64encode(data).decode()
    return [text[i:i + 64] for i in range(0, len(text), 64)]


def bcrypt_ready():
    try:
        import bcrypt  # noqa: F401  the lock of the OpenSSH format needs it
    except ImportError:
        return False
    return True


@sensitive_variables()
def ppk(pub, seed, comment, pin):
    from argon2.low_level import Type, hash_secret_raw
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

    kind, cipher = b"ssh-ed25519", b"aes256-cbc"
    public, private = _s(kind) + _s(pub), _s(seed)
    private += hashlib.sha1(private).digest()[:-len(private) % 16]  # padding of the format
    memory, passes, salt = 65536, 8, os.urandom(16)
    d = hash_secret_raw(pin.encode(), salt, passes, memory, 1, 80, Type.ID)
    e = Cipher(algorithms.AES(d[:32]), modes.CBC(d[32:48])).encryptor()
    locked = e.update(private) + e.finalize()
    mac = hmac.new(d[48:], b"".join(_s(x) for x in (kind, cipher, comment.encode(), public, private)), hashlib.sha256).hexdigest()
    return "\r\n".join(["PuTTY-User-Key-File-3: ssh-ed25519", "Encryption: aes256-cbc", f"Comment: {comment}",
                        f"Public-Lines: {len(_lines(public))}", *_lines(public),
                        "Key-Derivation: Argon2id", f"Argon2-Memory: {memory}", f"Argon2-Passes: {passes}", "Argon2-Parallelism: 1", f"Argon2-Salt: {salt.hex()}",
                        f"Private-Lines: {len(_lines(locked))}", *_lines(locked), f"Private-MAC: {mac}", ""])


@sensitive_variables()
def new_key(comment, pin):
    """(public key, .ppk file, OpenSSH file). comment: letters, digits and _.- only"""
    from cryptography.hazmat.primitives import serialization as z
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    key = Ed25519PrivateKey.generate()
    pub = key.public_key().public_bytes(z.Encoding.Raw, z.PublicFormat.Raw)
    seed = key.private_bytes(z.Encoding.Raw, z.PrivateFormat.Raw, z.NoEncryption())
    lock = z.PrivateFormat.OpenSSH.encryption_builder().kdf_rounds(64).build(pin.encode())
    openssh = key.private_bytes(z.Encoding.PEM, z.PrivateFormat.OpenSSH, lock).decode()
    return f"ssh-ed25519 {base64.b64encode(_s(b'ssh-ed25519') + _s(pub)).decode()} {comment}", ppk(pub, seed, comment, pin), openssh
