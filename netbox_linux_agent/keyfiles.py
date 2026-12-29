"""New SSH key pairs, only in memory: PuTTY (.ppk version 3) and OpenSSH. Without a password (owner, 0.9.23): the PIN is for one use at the server,
after it the key works only with the code from the phone, before it opens only the window that asks for the PIN."""
import base64
import hashlib
import hmac
import struct

from django.views.decorators.debug import sensitive_variables


def _s(data):
    return struct.pack(">I", len(data)) + data


def _lines(data):
    text = base64.b64encode(data).decode()
    return [text[i:i + 64] for i in range(0, len(text), 64)]


@sensitive_variables()
def ppk(pub, seed, comment):
    kind, cipher = b"ssh-ed25519", b"none"
    public, private = _s(kind) + _s(pub), _s(seed)
    mac = hmac.new(b"", b"".join(_s(x) for x in (kind, cipher, comment.encode(), public, private)), hashlib.sha256).hexdigest()
    return "\r\n".join(["PuTTY-User-Key-File-3: ssh-ed25519", "Encryption: none", f"Comment: {comment}", f"Public-Lines: {len(_lines(public))}", *_lines(public),
                        f"Private-Lines: {len(_lines(private))}", *_lines(private), f"Private-MAC: {mac}", ""])


@sensitive_variables()
def new_key(comment):
    """(public key, .ppk file, OpenSSH file). comment: letters, digits and _.- only"""
    from cryptography.hazmat.primitives import serialization as z
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    key = Ed25519PrivateKey.generate()
    pub = key.public_key().public_bytes(z.Encoding.Raw, z.PublicFormat.Raw)
    seed = key.private_bytes(z.Encoding.Raw, z.PrivateFormat.Raw, z.NoEncryption())
    openssh = key.private_bytes(z.Encoding.PEM, z.PrivateFormat.OpenSSH, z.NoEncryption()).decode()
    return f"ssh-ed25519 {base64.b64encode(_s(b'ssh-ed25519') + _s(pub)).decode()} {comment}", ppk(pub, seed, comment), openssh
