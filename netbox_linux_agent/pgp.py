"""Public keys that sign sources of packages: clean armored text and the fingerprint to compare. Nothing is trusted here, that does apt."""
import base64
import binascii
import hashlib
import re

from .i18n import t

MAX = 64 << 10


def _crc(raw):
    crc = 0xB704CE
    for byte in raw:
        crc ^= byte << 16
        for _ in range(8):
            crc = (crc << 1) ^ (0x1864CFB if crc & 0x800000 else 0)
    return base64.b64encode((crc & 0xFFFFFF).to_bytes(3, "big")).decode()


def _first_packet(raw):
    """(tag, body) of the first OpenPGP packet"""
    head = raw[0]
    if not head & 0x80:
        raise ValueError
    if head & 0x40:  # new format
        n = raw[1]
        if n < 192:
            return head & 63, raw[2:2 + n]
        if n < 224:
            return head & 63, raw[3:3 + ((n - 192) << 8) + raw[2] + 192]
        raise ValueError
    size = (1, 2, 4)[head & 3]
    n = int.from_bytes(raw[1:1 + size], "big")
    return head >> 2 & 15, raw[1 + size:1 + size + n]


def clean(data):
    """(armored key, fingerprint) from a text or a binary file, or ValueError."""
    if len(data) > MAX:
        raise ValueError(t("Kľúč je príliš veľký.", "The key is too big."))
    if b"PRIVATE KEY" in data:
        raise ValueError(t("Toto je súkromný kľúč, ten sem nepatrí.", "This is a private key, it does not belong here."))
    try:
        m = re.search(rb"-----BEGIN PGP PUBLIC KEY BLOCK-----[ \t\r]*\n(?:[A-Za-z]+:[^\n]*\n)*\s*([A-Za-z0-9+/=\s]+?)-----END PGP PUBLIC KEY BLOCK-----", data)
        if m:  # the last line =xxxx is a checksum
            raw = base64.b64decode(re.sub(rb"\s", b"", re.sub(rb"\n=[A-Za-z0-9+/]{4}\s*$", b"", m[1])), validate=True)
        else:
            raw = data
        tag, body = _first_packet(raw)
        if tag != 6 or body[0] != 4 or len(body) < 12:
            raise ValueError
    except (ValueError, IndexError, binascii.Error):
        raise ValueError(t("Toto nie je verejný podpisový kľúč (PGP).", "This is not a public signing key (PGP)."))
    text = base64.b64encode(raw).decode()
    lines = "\n".join(text[i:i + 64] for i in range(0, len(text), 64))
    return (f"-----BEGIN PGP PUBLIC KEY BLOCK-----\n\n{lines}\n={_crc(raw)}\n-----END PGP PUBLIC KEY BLOCK-----\n",
            hashlib.sha1(b"\x99" + len(body).to_bytes(2, "big") + body).hexdigest().upper())


def download(url):
    """The key from its https address."""
    import requests
    from utilities.proxy import resolve_proxies

    try:
        with requests.get(url, timeout=10, allow_redirects=False, stream=True, proxies=resolve_proxies(url=url), headers={"User-Agent": "netbox-linux-agent"}) as r:
            if r.status_code != 200:
                raise ValueError(t("Kľúč sa nedá stiahnuť, odpoveď", "The key cannot be downloaded, answer") + f" {r.status_code}")
            return r.raw.read(MAX + 1, decode_content=True)
    except (requests.RequestException, OSError) as e:
        raise ValueError(t("Kľúč sa z NetBoxu nedá stiahnuť, vlož jeho text.", "NetBox cannot download the key, paste its text.") + f" ({type(e).__name__})")
