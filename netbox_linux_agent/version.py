"""Plugin version and the git ref it was installed from (pip records the commit of a git install)."""
import json
from importlib import metadata

__version__ = "0.4.3"


def git_ref():
    """The commit pip installed, so the agent always comes from the same source as the plugin; else main."""
    try:
        raw = metadata.distribution("netbox-linux-agent").read_text("direct_url.json")
        return (json.loads(raw or "{}").get("vcs_info") or {}).get("commit_id") or "main"
    except (metadata.PackageNotFoundError, ValueError):
        return "main"
