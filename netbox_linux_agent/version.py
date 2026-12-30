"""Plugin version and the git ref it was installed from (pip records the commit of a git install)."""
import json
import re
from functools import lru_cache
from importlib import metadata
from pathlib import Path

__version__ = "0.9.30"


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
