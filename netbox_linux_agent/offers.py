"""What can be installed on the servers and what it does (owner, 0.9.65): only what the agents said, never a name from a list written by hand.
catalog.py only has better descriptions of the known ones."""
import ast
import functools
import hashlib
import pathlib
import re

from .catalog import PROGRAMS
from .i18n import t
from .models import Offers, Server

MOST = 20_000_000  # the biggest system has 10 MB
LINE = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9+._-]{0,99}\t[^\x00-\x1f]{0,200}")


def save(server, digest, text=None):
    """True = the whole list is needed, nobody has sent this one yet."""
    digest = str(digest)
    offers = Offers.objects.filter(digest=digest).defer("text").first()
    if not offers:
        if not isinstance(text, str) or len(text) > MOST or hashlib.sha256(text.encode()).hexdigest() != digest:
            return True
        rows = [x for x in text.split("\n") if LINE.fullmatch(x)]
        offers, _ = Offers.objects.get_or_create(digest=digest, defaults={"text": "\n" + "\n".join(rows) + "\n"})
    Server.objects.filter(pk=server.pk).update(offers=offers)
    Offers.objects.filter(servers=None).exclude(pk=offers.pk).delete()
    return False


@functools.lru_cache(maxsize=8)
def _text(digest):
    return Offers.objects.filter(digest=digest).values_list("text", flat=True).first() or ""


@functools.lru_cache(maxsize=1)
def _inside():
    """{program: packages it may be in}, the same table as the agent has."""
    text = pathlib.Path(__file__).with_name("agent_dist").joinpath("netbox-linux-agent").read_text()
    return {k: v.split() for k, v in ast.literal_eval(re.search(r"^OTHER_NAMES = (\{.*?\})$", text, re.M | re.S)[1]).items()}


def known(servers):
    """{name of the server: digest} of those that said it"""
    return dict(Server.objects.filter(pk__in=[x.pk for x in servers]).exclude(offers=None).values_list("name", "offers__digest"))


def package(server, program):
    """The package of this server with that program, "" = its list has none: a name that does not exist is never shown."""
    text = _text(server.offers.digest) if server.offers_id else ""
    return next((x for x in [program, *_inside().get(program, [])] if f"\n{x}\t" in text), "")


def find(servers, word, most=50):
    """[{value, text}] of what can be installed there; by the name or by what it does. All the words have to be there."""
    words, have = word.lower().split(), known(servers)
    if not words or not have:
        return []
    texts, about = {d: _text(d) for d in set(have.values())}, {}
    for text in texts.values():
        for m in re.finditer(rf"^(\S+)\t(.*)$" if len(words[0]) < 2 else rf"^(?=.*{re.escape(words[0])})(\S+)\t(.*)$", text, re.M | re.I):
            about.setdefault(m[1], m[2])
    about = {k: v for k, v in about.items() if all(w in f"{k} {v}".lower() for w in words)}
    for k, v in PROGRAMS.items():
        mine = t(*v)
        if k in about or all(w in f"{k} {mine}".lower() for w in words) and any(f"\n{k}\t" in x for x in texts.values()):
            about[k] = mine
    word = words[0]
    inside = [x for x in _inside().get(word, []) if any(f"\n{x}\t" in y for y in texts.values())] if len(words) == 1 else []
    for x in inside[:2]:  # dig is in bind9-dnsutils
        about[x] = (about.get(x) or t(*PROGRAMS[x]) if x in PROGRAMS else "") + (f" ({word})" if word not in x else "")
    side = re.compile(r"^(lib|golang-|node-|ruby-|python3?-|r-|fonts-)|-(dev|doc|docs|data|common|prof|l10n|tests?)$")  # rarely what somebody looks for
    order = sorted(about, key=lambda x: (x.lower() != word, x not in inside[:2], bool(side.search(x)) and not side.search(word), word not in x.lower(), x not in PROGRAMS, not x.lower().startswith(word), not re.search(rf"(^|[-_.]){re.escape(word)}($|[-_.])", x.lower()), len(x), x))[:most]
    rows = []
    for x in order:
        missing = sorted(s for s, d in have.items() if f"\n{x}\t" not in texts[d])
        where = t(" · nie je na: ", " · not on: ") + ", ".join(missing[:3]) + ("…" if len(missing) > 3 else "") if missing else ""
        rows.append({"value": x, "text": f"{x} – {about[x]}{where}"})
    return rows
