"""Plugin version and the git ref it was installed from (pip records the commit of a git install)."""
import json
import re
from functools import lru_cache
from importlib import metadata
from pathlib import Path

__version__ = "0.9.33"


def git_ref():
    """The commit pip installed, so the agent always comes from the same source as the plugin; else main."""
    try:
        raw = metadata.distribution("netbox-linux-agent").read_text("direct_url.json")
        return (json.loads(raw or "{}").get("vcs_info") or {}).get("commit_id") or "main"
    except (metadata.PackageNotFoundError, ValueError):
        return "main"


@lru_cache
def bundled_agent():
    """Version of the agent in this plugin. It changes only when the agent itself changes, so servers are not updated for nothing."""
    text = (Path(__file__).parent / "agent_dist" / "netbox-linux-agent").read_text(encoding="utf-8")
    return re.search(r'^VERSION = "([\d.]+)"', text, re.M)[1]


REQUIREMENTS_FILE = "/opt/netbox/local_requirements.txt"
REQUIREMENTS_NAME = "netbox-linux-agent"


def requirements_line(version=None):
    """The one line that must be in local_requirements.txt for the installed version."""
    return f"{REQUIREMENTS_NAME} @ git+https://github.com/ArK761/Netbox_LinuxAgent.git@{version or __version__}"


def requirements_state(path=REQUIREMENTS_FILE, version=None):
    """Read-only check of local_requirements.txt: ("ok", ""), ("wrong", <line found>), ("missing", "") also without the file, or
    ("unknown", "") when it cannot be read. Nothing is ever written."""
    expected = requirements_line(version)
    try:
        lines = Path(path).read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return "missing", ""
    except (OSError, ValueError):
        return "unknown", ""
    found = []
    for raw in lines:
        line = " ".join(raw.split())
        if not line or line.startswith("#"):
            continue
        name = re.split(r"[\s@=<>~!;\[]", line, maxsplit=1)[0].lower().replace("_", "-")
        if name == REQUIREMENTS_NAME:
            found.append(line)
    if found == [expected]:
        return "ok", ""
    if found:
        return "wrong", " | ".join(found)
    return "missing", ""
