"""The agent file offered to the servers: the one bundled with the plugin, or a newer one the admin fetched from GitHub."""
import hashlib
import re
from functools import lru_cache
from pathlib import Path

from .i18n import t
from .models import Settings, version_key
from .version import __version__, bundled_agent

LATEST = "https://api.github.com/repos/ArK761/Netbox_LinuxAgent/releases/latest"
RAW = "https://raw.githubusercontent.com/ArK761/Netbox_LinuxAgent/{}/netbox_linux_agent/agent_dist/netbox-linux-agent"
MAX_SIZE = 2 << 20


class FetchError(Exception):
    pass


@lru_cache
def bundled():
    return (Path(__file__).parent / "agent_dist" / "netbox-linux-agent").read_bytes()


def agent_script():
    """(bytes, sha256) of the newest agent this NetBox has."""
    raw = bundled()
    if Settings.load().agent_available != bundled_agent():
        raw = Settings.objects.values_list("agent_source", flat=True).get(pk=1).encode()
    return raw, hashlib.sha256(raw).hexdigest()


def _get(url):
    import requests
    from utilities.proxy import resolve_proxies

    try:
        r = requests.get(url, timeout=10, allow_redirects=False, proxies=resolve_proxies(url=url), headers={"User-Agent": "netbox-linux-agent"})
    except requests.RequestException as e:
        raise FetchError(t("GitHub nie je z NetBoxu dostupný", "GitHub is not reachable from NetBox") + f": {type(e).__name__}")
    if r.status_code != 200 or len(r.content) > MAX_SIZE:
        raise FetchError(t("GitHub odpovedal", "GitHub answered") + f" {r.status_code}")
    return r


def fetch_latest():
    """Download the agent of the newest release and keep it when it is newer. Returns its version, or "" = nothing newer."""
    try:
        version = str(_get(LATEST).json()["tag_name"])
    except (ValueError, KeyError, TypeError):
        raise FetchError(t("GitHub poslal nečakanú odpoveď.", "GitHub sent an unexpected answer."))
    if not re.fullmatch(r"\d+\.\d+\.\d+", version):
        raise FetchError(t("GitHub poslal nečakanú odpoveď.", "GitHub sent an unexpected answer."))
    if version_key(version) <= version_key(__version__):
        return ""
    raw = _get(RAW.format(version)).content
    try:
        source = raw.decode()
        compile(source, "netbox-linux-agent", "exec")  # only a syntax check, it is never run here
    except (ValueError, SyntaxError):
        raise FetchError(t("Stiahnutý agent je poškodený, nič sa nezmenilo.", "The downloaded agent is damaged, nothing changed."))
    found = dict(re.findall(r'^(VERSION|MIN_PLUGIN) = "([\d.]+)"', source, re.M))
    if "VERSION" not in found or version_key(found["VERSION"]) > version_key(version) or "MIN_PLUGIN" not in found:
        raise FetchError(t("Stiahnutý agent je poškodený, nič sa nezmenilo.", "The downloaded agent is damaged, nothing changed."))
    if version_key(found["VERSION"]) <= version_key(Settings.load().agent_available):
        return ""  # a newer plugin with the same agent
    if version_key(found["MIN_PLUGIN"]) > version_key(__version__):
        raise FetchError(t(f"Agent {version} potrebuje aj novší plugin, najprv aktualizuj plugin na {version}.",
                           f"Agent {version} needs a newer plugin too, update the plugin to {version} first."))
    version = found["VERSION"]
    Settings.objects.get_or_create(pk=1)
    Settings.objects.filter(pk=1).update(agent_version=version, agent_source=source)
    return version
