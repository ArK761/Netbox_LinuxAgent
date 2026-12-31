"""Companies: contact groups of NetBox with their people, accounts for programs and history."""
import re

from django.db.models import Max, Q

from .i18n import t
from .models import AuditEvent, Caretaker, Person

DIR = re.compile(r"/[^\x00-\x1f]+")
BAD_DIRS = ("/etc", "/usr", "/var", "/home", "/opt", "/srv", "/root", "/boot", "/proc", "/sys", "/dev", "/run")


def contacts(company, request):
    from tenancy.models import Contact

    if company.group is None:
        return Contact.objects.none()
    return Contact.objects.restrict(request.user, "view").filter(groups__in=company.group.get_descendants(include_self=True)).distinct().order_by("name", "pk")


def people(company):
    """The persons made from the contacts of the group."""
    if company.group is None:
        return Person.objects.none()
    return Person.objects.filter(contact__groups__in=company.group.get_descendants(include_self=True)).distinct()


def history(company):
    """Everything her people did on the servers and everything that happened under her accounts."""
    q = Q(person__in=people(company).values("pk"))
    for a in company.accounts.all():
        q |= Q(server=a.server_id) & (Q(account=a.username) | Q(target=a.username))
    return AuditEvent.objects.filter(q, code__startswith="ev_")


def last_logins(persons):
    rows = AuditEvent.objects.filter(code="ev_login", person__in=persons).order_by().values("person", "server_name").annotate(last=Max("created"))
    res = {}
    for r in rows:
        res.setdefault(r["person"], []).append((r["last"], r["server_name"]))
    return {p: max(x) for p, x in res.items()}


def under(persons):
    """{person: ["Firm / Section / Department", ...]} from the contact groups of NetBox, all levels; a person made from a user is found by the mail.
    A person who is in no contacts is missing here. Nothing is copied, whoever is moved in the contacts is moved here too."""
    from tenancy.models import Contact

    persons, paths, res = list(persons), group_paths(), {}
    mails = {}
    for c in Contact.objects.filter(Q(pk__in=[p.contact_id for p in persons if p.contact_id]) | Q(email__in=[p.email for p in persons if not p.contact_id])).prefetch_related("groups"):
        mails[c.pk] = mails[c.email.lower()] = sorted(paths[g.pk] for g in c.groups.all() if g.pk in paths)
    for p in persons:
        found = mails.get(p.contact_id or p.email.lower())
        if found is not None:
            res[p.pk] = found
    return res


def clean_dirs(text):
    """Directories, one on a line. ValueError = why not."""
    dirs = []
    for line in text.splitlines():
        d = line.strip().rstrip("/")
        if not d:
            continue
        if not DIR.fullmatch(d) or ".." in d.split("/") or d in BAD_DIRS or d.startswith(("/proc/", "/sys/", "/dev/", "/run/")) or len(d) > 300:
            raise ValueError(t(f"Tento priečinok sa strážiť nedá: {line.strip()}. Napíš priečinok jedného programu, napríklad /opt/program.",
                               f"This directory cannot be watched: {line.strip()}. Write the directory of one program, for example /opt/program."))
        if d not in dirs:
            dirs.append(d)
    if len(dirs) > 10:
        raise ValueError(t("Najviac 10 priečinkov.", "10 directories at most."))
    return dirs


def group_paths():
    """{pk: "IT / Networks"} of all contact groups"""
    from tenancy.models import ContactGroup

    rows = {pk: (name, parent) for pk, name, parent in ContactGroup.objects.values_list("pk", "name", "parent")}
    res = {}
    for pk in rows:
        names, at = [], pk
        while at in rows and len(names) < 20:
            names.append(rows[at][0])
            at = rows[at][1]
        res[pk] = " / ".join(reversed(names))
    return res


def group_tree(user):
    """[(pk, "· · Networks")] of the contact groups the user may see, in the order and with the dots of NetBox."""
    from tenancy.models import ContactGroup

    seen = set(ContactGroup.objects.restrict(user, "view").values_list("pk", flat=True))
    rows = sorted((path.lower().split(" / "), pk, path.split(" / ")) for pk, path in group_paths().items() if pk in seen)
    return [(pk, "· " * (len(names) - 1) + names[-1]) for _key, pk, names in rows]


def contact_groups(contact, tree):
    """"Company / Department", only the groups in the tree."""
    paths, seen = group_paths(), {pk for pk, _ in tree}
    return ", ".join(sorted(paths[g.pk] for g in contact.groups.all() if g.pk in seen)) if contact else ""


MAX_TREE = 1000


def people_tree(user, q="", group="", with_contacts=True):
    """Contact groups of NetBox with all levels and the contacts under them, as rows of one table; who is a person already has it there.
    At the end the persons and contacts without a group. Returns (rows, too many contacts)."""
    from tenancy.models import Contact, ContactGroup

    every, paths = {pk for pk, _ in group_tree(user)}, group_paths()
    if g := ContactGroup.objects.restrict(user, "view").filter(pk=group if group.isdecimal() else 0).first():
        shown = every & set(g.get_descendants(include_self=True).values_list("pk", flat=True))
    else:
        group, shown = "", every
    contacts = Contact.objects.restrict(user, "view").prefetch_related("groups").order_by("name", "pk")
    people = Person.objects.select_related("user", "contact").order_by("name", "-pk")
    if q:
        people = people.filter(Q(name__icontains=q) | Q(login__icontains=q) | Q(email__icontains=q) | Q(phone__icontains=q))
        contacts = contacts.filter(Q(name__icontains=q) | Q(email__icontains=q) | Q(phone__icontains=q) | Q(pk__in=people.exclude(contact=None).values("contact")))
    if group:
        contacts = contacts.filter(groups__in=shown).distinct()
    if not with_contacts:  # chosen in Settings: only the persons that are here already
        contacts, shown, group = contacts.none(), set(), ""
    contacts = list(contacts[:MAX_TREE + 1])
    known = {p.contact_id: p for p in Person.objects.select_related("user", "contact").filter(contact__in=[c.pk for c in contacts]).order_by("-pk")}
    under, rest = {}, []
    for c in contacts[:MAX_TREE]:
        row = {"contact": c, "person": known.get(c.pk)}
        places = [x.pk for x in c.groups.all() if x.pk in every]
        for pk in places:
            under.setdefault(pk, []).append(row)
        if not places:
            rest.append(row)
    if not group:
        humans = {p.email if not p.ended else p.pk: p for p in people if p.contact_id not in known}  # one row for both logins
        rest = [{"person": p} for p in humans.values()] + rest
    if q:  # only the way to what was found
        parents = dict(ContactGroup.objects.values_list("pk", "parent"))
        way = set()
        for pk in under:
            while pk and pk not in way:
                way.add(pk)
                pk = parents.get(pk)
        shown = shown & way
    rows = []
    for _key, pk, names in sorted((paths[pk].lower().split(" / "), pk, paths[pk].split(" / ")) for pk in shown):
        rows.append({"group": names[-1], "pk": pk, "pad": 2 * len(names) - 1})
        rows += [{**r, "pad": 2 * len(names) + 1} for r in under.get(pk, [])]
    if rest and not group:
        rows += [{"group": t("Bez skupiny", "Without a group") if with_contacts else t("Už pridaní ľudia", "People already added"), "pad": 1}, *({**r, "pad": 3} for r in rest)]
    return rows, len(contacts) > MAX_TREE


def caretakers(**where):
    """{(server, account): {"pks", "groups": ["Firm / Department"], "main": person or None, "works": [...], "others": [...]}}, everybody who is in the chosen
    contact groups or under them (owner, 0.9.54). Whoever joins or leaves the department in the contacts of NetBox does it here too; nobody without a department is here."""
    from tenancy.models import Contact, ContactGroup

    parents, paths, rows = dict(ContactGroup.objects.values_list("pk", "parent")), group_paths(), {}
    for c in Caretaker.objects.filter(**where):
        row = rows.setdefault((c.server_id, c.username), {"pks": set(), "roles": {}})
        if c.group_id:
            row["pks"].add(c.group_id)
        else:
            row["roles"][c.contact_id] = c.role

    def up(pk):
        seen = set()
        while pk in parents and pk not in seen:
            seen.add(pk)
            pk = parents[pk]
        return seen

    above = {pk: up(pk) for pk in parents}
    chosen = {pk for row in rows.values() for pk in row["pks"]}
    contacts = Contact.objects.filter(Q(groups__in=[pk for pk, x in above.items() if x & chosen]) | Q(pk__in={pk for row in rows.values() for pk in row["roles"]}))
    everybody = [(c, [g.pk for g in c.groups.all()]) for c in contacts.distinct().prefetch_related("groups").order_by("name", "pk")]
    res = {}
    for key, row in rows.items():
        care = {"pks": row["pks"], "groups": sorted(paths[pk] for pk in row["pks"] if pk in paths), "main": None, "works": [], "others": []}
        for c, groups in everybody:
            # chosen by name before 0.9.54 and in no chosen department: with the department where the person is
            mine = [g for g in groups if above.get(g, set()) & row["pks"]] if row["pks"] else groups if c.pk in row["roles"] else []
            if not mine:
                continue
            person = {"pk": c.pk, "name": c.name, "email": c.email, "phone": c.phone, "under": "; ".join(sorted(paths[g] for g in mine)), "role": row["roles"].get(c.pk, "")}
            if person["role"] == "main":
                care["main"] = person
            else:
                care["works" if person["role"] else "others"].append(person)
        if care["groups"] or care["main"] or care["works"]:
            res[key] = care
    return res


def care_people(care):
    """All of them by the name."""
    return sorted([*([care["main"]] if care["main"] else []), *care["works"], *care["others"]], key=lambda p: (p["name"].lower(), p["pk"])) if care else []


def care_text(care):
    """One line for the audit."""
    if not care:
        return "—"
    return "; ".join([*care["groups"], *([t("hlavný", "main") + ": " + care["main"]["name"]] if care["main"] else []), *([t("rieši a pridáva", "solves and adds") + ": " + ", ".join(p["name"] for p in care["works"])] if care["works"] else [])])
