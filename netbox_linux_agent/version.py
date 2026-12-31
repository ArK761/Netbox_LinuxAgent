"""Plugin version and the git ref it was installed from (pip records the commit of a git install)."""
import json
import os
import re
import tempfile
from functools import lru_cache
from importlib import metadata
from pathlib import Path

__version__ = "0.9.42"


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


def _ours(raw):
    """Is this line of the file our plugin? By the name, or by the address when the name is not written."""
    line = " ".join(raw.split())
    if not line or line.startswith("#"):
        return False
    name = re.split(r"[\s@=<>~!;\[]", line, maxsplit=1)[0].lower().replace("_", "-")
    return name == REQUIREMENTS_NAME or re.search(r"github\.com/ark761/netbox_linuxagent(\.git)?(@|#|\s|$)", line, re.I) is not None


def requirements_state(path=REQUIREMENTS_FILE, version=None):
    """Read-only check of local_requirements.txt: ("ok", ""), ("wrong", <line found>), ("missing", "") also without the file, or
    ("unknown", "") when it cannot be read. Nothing is written here."""
    expected = requirements_line(version)
    try:
        lines = Path(path).read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return "missing", ""
    except (OSError, ValueError):
        return "unknown", ""
    found = [" ".join(x.split()) for x in lines if _ours(x)]
    if found == [expected]:
        return "ok", ""
    if found:
        return "wrong", " | ".join(found)
    return "missing", ""


def requirements_write(path=REQUIREMENTS_FILE, version=None):
    """Put our line into local_requirements.txt, every other line stays as it is. Only the install command does this, as root (owner,
    0.9.34); the web part of the plugin only reads. The file is replaced whole or not at all, with its owner and rights. True = changed."""
    path, want = os.path.realpath(path), requirements_line(version)
    try:
        with open(path, encoding="utf-8", newline="") as f:
            old = f.read()
        was = os.stat(path)
    except FileNotFoundError:
        old, was = "", None
    lines, new, done = old.splitlines(keepends=True), [], False
    for x in lines:
        if not _ours(x):
            new.append(x)
        elif not done:
            new.append(want + (x[len(x.rstrip("\r\n")):] or "\n"))
            done = True
    if not done:
        if new and not new[-1].endswith(("\n", "\r")):
            new[-1] += "\n"
        new.append(want + "\n")
    text = "".join(new)
    if text == old:
        return False
    fd, tmp = tempfile.mkstemp(prefix=".local_requirements.", dir=os.path.dirname(path))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        if was:
            os.chown(tmp, was.st_uid, was.st_gid)
        os.chmod(tmp, was.st_mode & 0o777 if was else 0o644)
        os.replace(tmp, path)
    except BaseException:
        os.unlink(tmp)
        raise
    return True
