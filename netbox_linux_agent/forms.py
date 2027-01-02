import functools
import json
import pathlib
import re
import zoneinfo

from dcim.models import Device
from django import forms
from django.db.models import Q
from utilities.forms.fields import DynamicModelChoiceField
from virtualization.models import VirtualMachine

from .catalog import PROGRAMS
from . import access, logins, pgp, times
from .accounts import can_manage, pin_installed
from .companies import group_paths
from .i18n import t
from .models import PIN_MANY, AccessTime, CronEntry, Person, Server, Settings, Source, notice_text
from .persons import LOGIN_CHARS, base_login, bad_login, key_text, mail_login, pin_text, shared_mailbox


class ServerForm(forms.ModelForm):
    device = DynamicModelChoiceField(queryset=Device.objects.all(), required=False)
    virtual_machine = DynamicModelChoiceField(queryset=VirtualMachine.objects.all(), required=False)

    class Meta:
        model = Server
        fields = ("name", "device", "virtual_machine", "enabled", "testing", "cover", "notice", "notice_lang", "no_update", "no_update_reason")

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        for name, text in (("name", t("Názov", "Name")), ("testing", t("Testovací server", "Test server")), ("notice", t("Hláška po prihlásení", "Notice after a login")), ("notice_lang", t("Jazyk hlášky", "Language of the notice")), ("device", t("Zariadenie v NetBoxe", "NetBox device")),
                           ("virtual_machine", t("Virtuálny stroj v NetBoxe", "NetBox virtual machine")), ("enabled", t("Zapnutý", "Enabled")),
                           ("no_update", t("NEAKTUALIZOVAŤ", "DO NOT UPDATE")), ("no_update_reason", t("Prečo sa nesmie aktualizovať", "Why it must not be updated"))):
            self.fields[name].label = text
        self.fields["device"].help_text = t("Nepovinné. Stav sa potom ukáže aj na stránke zariadenia.",
                                            "Optional. The state is then shown on the device page too.")

        self.fields["testing"].help_text = t("Rizikové novinky sa budú skúšať iba na testovacích serveroch.", "New risky functions will be tried only on test servers.")
        self.fields["notice_lang"].required = False
        self.fields["notice"].help_text = t("Kto sa prihlási na server, uvidí, že ho stráži Linux Agent a spravuje NetBox. Text je v Nastaveniach.",
                                            "Who logs in to the server reads that Linux Agent guards it and NetBox manages it. The text is in Settings.")
        self.fields["cover"].label = t("Krycie meno", "Cover name")
        self.fields["cover"].help_text = t("Jedno slovo, pod ktorým je server v mobile pri kódoch. Prázdne = NetBox ho priradí sám.",
                                           "One word for the server among the codes in the phone. Empty = NetBox chooses it.")
        if logins.used(self.instance):  # it is in the phones already
            self.fields["cover"].disabled = True
        if not can_manage(user):
            del self.fields["testing"], self.fields["cover"]
        self.fields["no_update"].help_text = t("Tlačidlá aktualizácií zmiznú a hromadná aktualizácia server vynechá. Čo mu chýba, uvidíš ďalej. Agent sa aktualizovať smie.",
                                               "The update buttons disappear and a bulk update skips the server. You still see what is missing. The agent may be updated.")

    def clean_cover(self):
        word = self.cleaned_data["cover"]
        if not word or self.fields["cover"].disabled:
            return word or None
        try:
            return logins.clean_cover(self.instance, word)
        except ValueError as e:
            raise forms.ValidationError(str(e))

    def clean(self):
        data = super().clean()
        if data.get("no_update") and not data.get("no_update_reason"):
            self.add_error("no_update_reason", t("Napíš dôvod, napríklad aký program na ňom beží.", "Write the reason, for example which program runs there."))
        if data.get("device") and data.get("virtual_machine"):
            raise forms.ValidationError(t("Vyber zariadenie alebo virtuálny stroj, nie oboje.", "Choose a device or a virtual machine, not both."))
        return data


class SettingsForm(forms.ModelForm):
    class Meta:
        model = Settings
        fields = ("language", "time_format", "interval", "inventory_minutes", "pin_integration", "accounts_enabled", "people_from", "pin_history", "plans_hours", "envelope_hours", "envelope_stored_mail", "notice_text", "notice_text_en")
        widgets = {x: forms.Textarea(attrs={"rows": 6, "class": "font-monospace"}) for x in ("notice_text", "notice_text_en")}

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        if not can_manage(user):
            del self.fields["accounts_enabled"], self.fields["pin_integration"], self.fields["people_from"]
        else:
            people = self.fields["people_from"]
            people.label = t("Prístup: odkiaľ vyberať ľudí", "Access: where people are chosen from")
            people.choices = [("", t("— ešte nevybraté —", "— not chosen yet —")), ("contacts", t("Skupiny kontaktov NetBoxu", "Contact groups of NetBox")),
                              ("users", t("Používatelia NetBoxu", "Users of NetBox")), ("both", t("Oboje", "Both"))]
            people.help_text = t("Kým nevyberieš, nedá sa na server pridať žiadny človek.", "Until you choose, nobody can be added to a server.")
            pin = self.fields["pin_integration"]
            pin.label = t("Integrácia s NetBox UserPIN", "Integration with NetBox UserPIN")
            pin.disabled = not pin_installed()
            pin.help_text = t("Do Linux Agenta sa vstupuje iba s PIN. Kto má prístup, určíš v UserPIN v Chránených oblastiach (oblasť Linux Agent).",
                              "Linux Agent is entered only with a PIN. Who has access is set in UserPIN, Protected areas (area Linux Agent).") if pin_installed() \
                else t("Plugin NetBox_UserPIN nie je nainštalovaný.", "The plugin NetBox_UserPIN is not installed.")
            field = self.fields["accounts_enabled"]
            field.label = t("Správa SSH kľúčov a používateľov na serveroch", "Management of SSH keys and users on the servers")
            field.disabled = not pin_installed()
            field.help_text = t("Potrebuje zapnutú integráciu s UserPIN, PIN zadáš raz a platí, kým s NetBoxom pracuješ. Potom vyberieš servery, na ktorých platí.",
                                "Needs the integration with UserPIN, the PIN is entered once and stays valid while you use NetBox. Then you choose the servers it applies to.") if pin_installed() \
                else t("Potrebuje plugin NetBox_UserPIN.", "Needs the plugin NetBox_UserPIN.")
        many = self.fields["pin_history"]
        many.label = t("PIN človeka: nesmie sa zhodovať s posledných (3 – 12)", "The PIN of a person: not the same as the last (3 – 12)")
        many.help_text = t("Toľko posledných PIN-ov si človek nesmie zvoliť znova. Pri účte (server → Prístup, rozbalený riadok) sa dá určiť iné číslo.",
                           "So many last PINs cannot be chosen again. An account may have another number (server, Access, the unfolded row).")
        many.required = False
        plans = self.fields["plans_hours"]
        plans.label = t("Zmeny v crone a plánovaných úlohách: mail raz za toľko hodín (1 – 168)", "Changes of cron and planned jobs: a mail once in so many hours (1 – 168)")
        plans.help_text = t("Čas beží od prvej zmeny na serveri, potom príde jeden mail so všetkým, čo sa zmenilo. Komu, určíš na stránke Mail.",
                            "The time runs from the first change on the server, then one mail comes with everything that changed. To whom is set on the page Mail.")
        plans.required = False
        hours = self.fields["envelope_hours"]
        hours.label = t("Obálka: ako často pripomínať", "Envelope: how often to remind")
        hours.choices = [(1, t("každú hodinu", "every hour")), (6, t("každých 6 hodín", "every 6 hours")), (12, t("každých 12 hodín", "every 12 hours")),
                         (24, t("raz za deň", "once a day")), (48, t("raz za 2 dni", "every 2 days")), (168, t("raz za týždeň", "once a week"))]
        hours.help_text = t("Mail o novej obálke príde hneď. Potom sa pripomína takto často, kým niekto nepotvrdí, že je vytlačená a uložená.",
                            "The mail about a new envelope comes at once. Then it is repeated this often until somebody confirms that it is printed and stored.")
        hours.required = False
        self.fields["envelope_stored_mail"].label = t("Obálka: mail aj o uložení", "Envelope: a mail about storing too")
        self.fields["envelope_stored_mail"].help_text = t("Príde, keď niekto potvrdí, že je vytlačená a uložená. Je v ňom kto a kedy.", "It comes when somebody confirms that it is printed and stored. It says who and when.")
        self.fields["notice_text"].label = t("Text hlášky po prihlásení na server – slovensky", "Text of the notice after logging in to a server – Slovak")
        self.fields["notice_text_en"].label = t("Text hlášky po prihlásení na server – anglicky", "Text of the notice after logging in to a server – English")
        self.fields["notice_text"].help_text = t("Prázdne = text pluginu. Prvý riadok je nadpis, {server} je názov servera, rámik spraví agent. Zapína sa pri serveri (Upraviť → Hláška), tam sa vyberá aj jazyk. Píš bez diakritiky, konzola ju nemusí vedieť.",
                                                 "Empty = the text of the plugin. The first line is the title, {server} is the name of the server, the agent draws the frame. It is switched on at the server (Edit, Notice), its language too.")
        self.fields["notice_text"].widget.attrs["placeholder"] = notice_text("sk")
        self.fields["notice_text_en"].widget.attrs["placeholder"] = notice_text("en")
        self.fields["language"].label = t("Jazyk", "Language")
        self.fields["time_format"].label = t("Ako sa píše dátum a čas", "How a date and time are written")
        self.fields["time_format"].choices = [("eu", "EU: 31.12.2026 14:30"), ("us", "USA: 12/31/2026 2:30 PM")]
        self.fields["time_format"].required = False
        self.fields["time_format"].help_text = t("Platí v NetBoxe, v mailoch aj v hláškach na serveroch.", "In NetBox, in mails and in the messages on the servers.")
        self.fields["interval"].label = t("Ako často sa agent hlási (sekundy, 10 – 3600)", "How often the agent reports (seconds, 10 – 3600)")
        self.fields["inventory_minutes"].label = t("Ako často posiela celý zoznam (minúty, 5 – 1440)",
                                                   "How often it sends the full inventory (minutes, 5 – 1440)")

    def clean(self):
        data = super().clean()
        data["time_format"] = data.get("time_format") or "eu"
        if "pin_history" not in self.errors:
            data["pin_history"] = data.get("pin_history") or PIN_MANY[2]
        if data.get("accounts_enabled") and not data.get("pin_integration"):
            self.add_error("accounts_enabled", t("Najprv zapni integráciu s NetBox UserPIN.", "Switch on the integration with NetBox UserPIN first."))
        return data


@functools.lru_cache
def mirrors():
    """{country: {"debian": [...], "ubuntu": [...]}} from the official lists (tools/mirrors.py)"""
    return json.loads(pathlib.Path(__file__).with_name("mirrors.json").read_text())


def mirror_url(value):
    value = value.strip().rstrip("/")
    if value and (len(value) > 200 or not re.fullmatch(r"https?://[A-Za-z0-9][A-Za-z0-9.-]*(:\d{1,5})?(/[A-Za-z0-9._~-]+)*", value)):
        raise forms.ValidationError(t("Zadaj adresu, napríklad ", "Write an address, for example ") + "http://zrkadlo.firma.sk/debian")
    return value


def package_names(value):
    names = value.replace(",", " ").split()
    bad = [x for x in names if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9+._-]{0,99}", x)]
    if bad or len(names) > 100:
        raise forms.ValidationError(t("Toto nie je názov balíka: ", "Not a name of a package: ") + ", ".join(bad[:5]))
    return " ".join(dict.fromkeys(names))


class Pick(forms.SelectMultiple):
    """Names of packages, offered while typing (_base_js.html). url = where the servers are asked (offers.py) and nothing else can be chosen;
    without it (old agents) anything can be typed. more = [(name, text)] known at once. In the database a text with spaces."""

    def __init__(self, more=(), url="", only=False):
        super().__init__(attrs={"class": "no-ts form-select", "data-pick": "1", **({"data-url": url} if url else {}), **({"data-only": "1"} if only else {})})
        self.more, self.only = more, only

    def value_from_datadict(self, data, files, name):
        return " ".join(data.getlist(name) if hasattr(data, "getlist") else [data.get(name) or ""])

    def format_value(self, value):
        value = value.replace(",", " ").split() if isinstance(value, str) else list(value or [])
        texts = {k: f"{k} – {t(*PROGRAMS[k])}" if k in PROGRAMS else v for k, v in dict(self.more).items()}
        self.choices = sorted({**texts, **{x: texts.get(x, x) for x in value}}.items())
        if self.only:  # a saved name that is not there any more can only be taken away, it is not offered again (owner, 0.9.76)
            self.attrs["data-gone"] = " ".join(x for x in value if x not in texts)
        return value


def both(one, two):
    """The same name cannot be installed and uninstalled."""
    same = set(one.split()) & set(two.split())
    if same:
        raise forms.ValidationError(t("To isté nemôže byť nainštalované aj odinštalované: ", "The same cannot be installed and uninstalled: ") + ", ".join(sorted(same)))


def only_here(value, here, saved):
    """Only what really is on the servers can be uninstalled (owner, 0.9.76); what was saved before may stay."""
    wrong = set(package_names(value).split()) - {x for x, _ in here} - set(saved)
    if wrong:
        raise forms.ValidationError(t("Na serveri nie je, vyber zo zoznamu: ", "Not on the server, choose from the list: ") + ", ".join(sorted(wrong)))
    return package_names(value)


def time_server(value):
    value = value.strip()
    if value and not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.-]{0,252}", value):
        raise forms.ValidationError(t("Zadaj názov alebo IPv4 adresu.", "Write a name or an IPv4 address."))
    return value


class BaseOwnForm(forms.Form):
    """What is different on one server (Server.base_own, owner, 0.9.62)."""
    packages, remove, skip = (forms.CharField(required=False) for _ in range(3))
    time = forms.CharField(required=False, max_length=253)
    minutes = forms.TypedChoiceField(coerce=int, choices=[(x, str(x)) for x in (5, 10, 15, 30, 60)])
    no_time = forms.BooleanField(required=False)
    mirror = forms.CharField(required=False, max_length=200)

    def __init__(self, *args, common, here=(), url="", **kwargs):
        super().__init__(*args, **kwargs)
        self.here = here
        for name, widget in (("packages", Pick(url=url)), ("remove", Pick(here, only=True)), ("skip", Pick())):
            self.fields[name].widget = widget
        self.fields["skip"].widget.attrs["data-pick"] = "common"
        names = common["packages"] + common.get("remove", [])
        self.fields["skip"].widget.format_value = lambda value: self._skip(value, names)
        for name, label, hint in (
                ("packages", t("Navyše nainštalovať", "Install besides"), t("Iba na tomto serveri.", "Only on this server.")),
                ("remove", t("Navyše odinštalovať", "Uninstall besides"), t("Vyber zo zoznamu. Je tam iba to, čo na tomto serveri naozaj je.", "Choose from the list. Only what really is on this server is there.")),
                ("skip", t("Tu nerobiť", "Not here"), t("Čo zo spoločného nastavenia tu neplatí.", "What of the common settings is not valid here.")),
                ("time", t("Vlastný časový server", "Own time server"), t("Prázdne = spoločný.", "Empty = the common one.") + (f" ({common['time']})" if common["time"] else "")),
                ("minutes", t("Čas každých (minút)", "Time every (minutes)"), ""),
                ("no_time", t("Čas tu neriešiť", "Leave the time alone here"), ""),
                ("mirror", t("Vlastné zrkadlo", "Own mirror"), t("Napríklad zrkadlo firmy. Prázdne = spoločné zrkadlo.", "For example the mirror of a company. Empty = the common mirror."))):
            self.fields[name].label, self.fields[name].help_text = label, hint

    def _skip(self, value, names):
        value = value.split() if isinstance(value, str) else list(value or [])
        self.fields["skip"].widget.choices = [(x, x) for x in dict.fromkeys(names + value)]
        return value

    def clean_packages(self):
        return package_names(self.cleaned_data["packages"])

    def clean_remove(self):
        return only_here(self.cleaned_data["remove"], self.here, self.initial.get("remove", []))

    def clean_skip(self):
        return package_names(self.cleaned_data["skip"])

    def clean_time(self):
        return time_server(self.cleaned_data["time"])

    def clean_mirror(self):
        return mirror_url(self.cleaned_data["mirror"])

    def clean(self):
        d = self.cleaned_data
        both(d.get("packages", ""), d.get("remove", ""))
        return d

    def own(self):
        """For Server.base_own, {} = nothing is different."""
        d = self.cleaned_data
        res = {**{k: d[k].split() for k in ("packages", "remove", "skip") if d[k]}, **({"no_time": True} if d["no_time"] else {"time": d["time"], "minutes": d["minutes"]} if d["time"] else {})}
        return res


class BaseEquipmentForm(forms.ModelForm):
    """What every server should have."""

    country = forms.ChoiceField(required=False)

    field_order = ("country",)

    class Meta:
        model = Settings
        fields = ("base_debian", "base_ubuntu", "base_packages", "base_remove", "base_time", "base_minutes")

    def __init__(self, *args, here=(), url="", **kwargs):
        super().__init__(*args, **kwargs)
        st = self.instance
        self.fields["base_packages"].widget, self.fields["base_remove"].widget = Pick(url=url), Pick(here, only=True)
        self.here, self.saved = here, st.base_remove.split()
        lists = mirrors()
        used = [x for x in (st.base_debian, st.base_ubuntu) if x]
        self.fields["country"].choices = [("", "—")] + [(c, c) for c in lists]
        self.fields["country"].initial = next((c for c, x in lists.items() if set(used) & set(x["debian"] + x["ubuntu"])), "SK" if not used and st.language == "sk" else "")
        self.fields["country"].label = t("Štát", "Country")
        hint = t("Oficiálne zrkadlá vybraného štátu.", "Official mirrors of the chosen country.")
        for name in ("base_debian", "base_ubuntu"):  # the browser offers the mirrors of the country (base_equipment.html)
            value = self.data.get(name, "") if self.is_bound else getattr(st, name)
            self.fields[name].widget = forms.Select(choices=[("", ""), (value, value)] if value else [("", "")])
        for name in ("country", "base_debian", "base_ubuntu"):
            self.fields[name].widget.attrs["class"] = "no-ts form-select"
        for name, label, hint in (
                ("base_debian", t("Zrkadlo pre Debian", "Mirror for Debian"), hint), ("base_ubuntu", t("Zrkadlo pre Ubuntu", "Mirror for Ubuntu"), hint),
                ("base_packages", t("Nainštalovať", "Install"), t("Začni písať a vyber. Ponúka sa iba to, čo servery naozaj vedia nainštalovať. Čo na serveri už je, sa preskočí.", "Start typing and choose. Only what the servers can really install is offered. What a server already has is skipped.")),
                ("base_remove", t("Odinštalovať", "Uninstall"), t("Vyber zo zoznamu. Je tam iba to, čo servery naozaj majú. Nastavenia programu na serveri ostanú.", "Choose from the list. Only what the servers really have is there. The settings of the program stay on the server.")),
                ("base_time", t("Časový server", "Time server"), t("Adresa pre ntpdate v crone. Prázdne = čas sa nerieši.", "Address for ntpdate in cron. Empty = the time is left alone.")),
                ("base_minutes", t("Čas každých (minút)", "Time every (minutes)"), "")):
            self.fields[name].label, self.fields[name].help_text = label, hint

    def _mirror(self, name):
        return mirror_url(self.cleaned_data[name])

    def clean_base_debian(self):
        return self._mirror("base_debian")

    def clean_base_ubuntu(self):
        return self._mirror("base_ubuntu")

    def clean_base_packages(self):
        return package_names(self.cleaned_data["base_packages"])

    def clean_base_remove(self):
        return only_here(self.cleaned_data["base_remove"], self.here, self.saved)

    def clean(self):
        d = super().clean() or self.cleaned_data
        both(d.get("base_packages") or "", d.get("base_remove") or "")
        return d

    def clean_base_time(self):
        return time_server(self.cleaned_data["base_time"])


class CronForm(forms.ModelForm):
    """One line of cron. The time is chosen, who wants can write it as in cron."""
    OFTEN = (("*/5 * * * *", 5), ("*/10 * * * *", 10), ("*/15 * * * *", 15), ("*/30 * * * *", 30))
    often = forms.ChoiceField()
    at = forms.TimeField(required=False, widget=forms.TimeInput(attrs={"type": "time"}, format="%H:%M"))
    day = forms.ChoiceField(required=False)
    own = forms.CharField(required=False, max_length=100)
    field_order = ("name", "often", "day", "at", "own", "user", "command", "replace", "everywhere", "servers")

    class Meta:
        model = CronEntry
        fields = ("name", "user", "command", "replace", "everywhere", "servers")

    def __init__(self, *args, only=None, **kwargs):
        """only = opened at one server: it is for that server and no other is offered (owner, 0.9.67)."""
        super().__init__(*args, **kwargs)
        self.fields["often"].choices = [(x, t(f"každých {n} minút", f"every {n} minutes")) for x, n in self.OFTEN] + [("0 * * * *", t("každú hodinu", "every hour")), ("day", t("denne", "daily")), ("week", t("raz za týždeň", "weekly")), ("own", t("inak", "otherwise"))]
        self.fields["day"].choices = [(str(n), x) for n, x in enumerate((t("nedeľa", "Sunday"), t("pondelok", "Monday"), t("utorok", "Tuesday"), t("streda", "Wednesday"), t("štvrtok", "Thursday"), t("piatok", "Friday"), t("sobota", "Saturday")))]
        self.fields["servers"].queryset = Server.objects.filter(status="approved").order_by("name")
        for name, label, hint in (
                ("name", t("Názov", "Name"), t("Ukážka: ## TimeSyncro ##. Mriežky # doplní NetBox, aby to bola poznámka.", "Example: ## TimeSyncro ##. NetBox adds the # marks, so it is a comment.")),
                ("often", t("Kedy", "When"), ""), ("day", t("Deň", "Day"), ""), ("at", t("O koľkej", "At"), t("Podľa hodín servera.", "By the clock of the server.")),
                ("own", t("Čas ako v crone", "Time as in cron"), t("Päť častí, napríklad 0 6,18 * * 1-5", "Five parts, for example 0 6,18 * * 1-5")),
                ("user", t("Pod kým", "Under whom"), ""),
                ("command", t("Príkaz", "Command"), t("Jeden program a jeho parametre, alebo cesta ku skriptu na serveri. Zložitejšie veci a heslá patria do skriptu.", "One program and its parameters, or the path of a script on the server. Longer things and passwords belong into a script.")),
                ("replace", t("Iný riadok s tým istým programom prepísať", "Replace another line with the same program"), t("Vypnuté = starý riadok ostane a tento sa pridá.", "Off = the old line stays and this one is added.")),
                ("everywhere", t("Na všetkých serveroch", "On all servers"), t("Aj na tých, ktoré pribudnú.", "Also on those that come later.")),
                ("servers", t("Iba na týchto serveroch", "Only on these servers"), "")):
            self.fields[name].label, self.fields[name].help_text = label, hint
        self.only = only
        if only:
            del self.fields["everywhere"], self.fields["servers"]
        if when := self.instance.when:
            simple = re.fullmatch(r"(\d+) (\d+) \* \* (\*|[0-6])", when)
            if when in {x for x, _ in self.fields["often"].choices}:
                self.initial["often"] = when
            elif simple:
                self.initial.update(often="day" if simple[3] == "*" else "week", day=simple[3], at=f"{int(simple[2]):02}:{int(simple[1]):02}")
            else:
                self.initial.update(often="own", own=when)

    def clean_name(self):
        value = " ".join(self.cleaned_data["name"].strip("# \t").split())  # "## name ##" is how it looks in cron, so people write it so
        if not re.fullmatch(r"\w[\w .,+()/-]{0,59}", value):
            raise forms.ValidationError(t("Iba písmená, číslice, medzera a . , + - ( ) /", "Only letters, digits, a space and . , + - ( ) /"))
        if value.lower() in ("global agent cron", "individual agent cron"):
            raise forms.ValidationError(t("Tento názov je nadpis v crone. Zvoľ iný.", "This name is a heading in cron. Choose another one."))
        if CronEntry.objects.filter(name__iexact=value, only=self.only).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError(t("Príkaz s týmto názvom už je. Zvoľ iný názov, alebo uprav ten.", "A command with this name is there already. Choose another name, or change that one."))
        return value

    def clean_user(self):
        value = self.cleaned_data["user"].strip()
        if not re.fullmatch(r"[a-z_][a-z0-9_.-]{0,31}", value):
            raise forms.ValidationError(t("Zadaj názov účtu na serveri, napríklad root.", "Write the name of an account on the server, for example root."))
        return value

    def clean_command(self):
        value = " ".join(self.cleaned_data["command"].split())
        if re.match(r"(\S*/)?(ntpdate|sntp|ntpdig)\s", value):  # more servers are separated by spaces there
            value = " ".join(value.replace(",", " ").split())
        if re.search(r"(?i)(pass|pwd|secret|token|key|auth|credential)\w*[=:]|://[^/\s]*@|\s-p\S", value):
            raise forms.ValidationError(t("Heslo do príkazu nepatrí, prečítal by ho každý na serveri. Daj ho do skriptu na serveri.", "A password does not belong into a command, everybody on the server could read it. Put it into a script on the server."))
        if not re.fullmatch(r"(?a)/?[\w.+-]+(/[\w.+-]+)*( [\w./+@:,=~-]+){0,40}", value) or "=" in value.split(" ")[0]:
            raise forms.ValidationError(t("Iba jeden program a jeho parametre, bez znakov ; | & > < $ * a úvodzoviek. Zložitejšie veci daj do skriptu na serveri.", "Only one program and its parameters, without ; | & > < $ * and quotes. Put longer things into a script on the server."))
        return value

    def clean(self):
        d = super().clean() or self.cleaned_data
        often, at = d.get("often"), d.get("at")
        if often in ("day", "week"):
            if at is None:
                self.add_error("at", t("Zadaj čas.", "Write the time."))
                return d
            when = f"{at.minute} {at.hour} * * {d.get('day') or 1 if often == 'week' else '*'}"
        else:
            when = " ".join((d.get("own") or "").split()) if often == "own" else often or ""
        if not cron_when_ok(when):
            self.add_error("own", t("Päť častí oddelených medzerou: minúta hodina deň mesiac deň týždňa, napríklad 0 6,18 * * 1-5", "Five parts with spaces: minute hour day month day of the week, for example 0 6,18 * * 1-5"))
        self.instance.when = when
        if not self.only and not d.get("everywhere") and not d.get("servers"):
            self.add_error("servers", t("Vyber servery, alebo zapni Na všetkých serveroch.", "Choose servers, or switch on On all servers."))
        if self.only and d.get("name") and d.get("command") and d.get("user"):
            mine = CronEntry(name=d["name"], command=d["command"], user=d["user"])
            if common := next((x for x in CronEntry.objects.filter(Q(everywhere=True) | Q(servers=self.only), only=None).distinct() if mine.collides(x)), None):
                raise forms.ValidationError(t(f"Na tomto serveri to už rieši spoločný {common.name}. Uprav ho v menu Cron.", f"The common {common.name} does this on the server already. Change it in the menu Cron."))
        return d


def cron_when_ok(when):
    """The same rule as in the agent."""
    parts = when.split(" ")
    for part, (low, high) in zip(parts, ((0, 59), (0, 23), (1, 31), (1, 12), (0, 7))):
        for x in part.split(","):
            m = re.fullmatch(r"(?a)(?:\*|(\d{1,2})(?:-(\d{1,2}))?)(?:/([1-9]\d?))?", x)
            if not m or any(y is not None and not low <= int(y) <= high for y in m.groups()[:2]) or m[2] and int(m[1]) > int(m[2]):
                return False
    return len(parts) == 5


class SourceForm(forms.ModelForm):
    class Meta:
        model = Source
        fields = ("name", "url", "suite", "components", "key", "packages", "replace")
        widgets = {"key": forms.Textarea(attrs={"rows": 4, "class": "font-monospace"}), "packages": forms.Textarea(attrs={"rows": 1})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for name, label, hint in (
                ("name", t("Názov", "Name"), t("Malé písmená, číslice a pomlčka, napríklad firma-x. Neskôr sa nedá zmeniť.", "Small letters, digits and a hyphen, for example company-x. It cannot be changed later.")),
                ("url", t("Adresa", "Address"), "https://download.docker.com/linux/debian"),
                ("suite", t("Vydanie", "Suite"), t("Prázdne = podľa servera (trixie, noble…).", "Empty = by the server (trixie, noble…).")),
                ("components", t("Časti", "Components"), t("Zvyčajne main alebo stable.", "Usually main or stable.")),
                ("key", t("Podpisový kľúč", "Signing key"), t("Adresa kľúča (https://…) alebo jeho text.", "Address of the key (https://…) or its text.")),
                ("packages", t("Balíky", "Packages"), t("Nainštalujú sa spolu so zdrojom. Môže ostať prázdne.", "Installed together with the source. May be empty.")),
                ("replace", t("Smie nahradiť balíky distribúcie", "May replace packages of the distribution"),
                 t("Vypnuté = rovnaký balík z Debianu alebo Ubuntu má vždy prednosť.", "Off = the same package from Debian or Ubuntu always wins."))):
            self.fields[name].label, self.fields[name].help_text = label, hint
        self.fields["name"].disabled = bool(self.instance.pk)

    def _re(self, name, pattern, example):
        value = " ".join(self.cleaned_data[name].split())
        if value and not re.fullmatch(pattern, value):
            raise forms.ValidationError(t("Zadaj napríklad ", "Write for example ") + example)
        return value

    def clean_name(self):
        return self._re("name", r"[a-z0-9][a-z0-9-]{0,39}", "firma-x")

    def clean_url(self):
        self.cleaned_data["url"] = self.cleaned_data["url"].strip().rstrip("/")
        return self._re("url", r"https?://[A-Za-z0-9][A-Za-z0-9.-]*(:\d{1,5})?(/[A-Za-z0-9._~+-]+)*", "https://download.docker.com/linux/debian")

    def clean_suite(self):
        return self._re("suite", r"\./|/|[A-Za-z0-9][A-Za-z0-9._/-]{0,99}", "trixie")

    def clean_components(self):
        return self._re("components", r"[A-Za-z0-9][A-Za-z0-9._/-]*( [A-Za-z0-9][A-Za-z0-9._/-]*)*", "main")

    def clean_packages(self):
        return package_names(self.cleaned_data["packages"])

    def clean_key(self):
        value = self.cleaned_data["key"].strip()
        try:
            data = pgp.download(value) if re.fullmatch(r"https://\S{1,500}", value) else value.encode()
            text, self.instance.fingerprint = pgp.clean(data)
        except ValueError as e:
            raise forms.ValidationError(str(e))
        return text

    def clean(self):
        data = super().clean()
        if "suite" in data and "components" in data and bool(data["components"]) == data["suite"].endswith("/"):
            self.add_error("components", t("Vyplň časti. Prázdne iba vtedy, keď vydanie končí lomkou.", "Write the components. Empty only when the suite ends with a slash."))
        return data


class PersonForm(forms.ModelForm):
    """New: what came from NetBox is locked, only what is missing there can be written. Edit: name and phone; the login only before the first account."""

    class Meta:
        model = Person
        fields = ("name", "login", "email", "phone")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for name, text, hint in (
                ("name", t("Meno", "Name"), ""), ("login", t("Login na Linuxe", "Login on Linux"), t("Rovnaký na všetkých serveroch.", "The same on all servers.")),
                ("email", "Mail", ""), ("phone", t("Telefón", "Phone"), t("Na toto číslo sa bude volať pri odovzdaní aktivačného kódu.", "This number is called when the activation code is handed over."))):
            self.fields[name].label, self.fields[name].help_text = text, hint
        if self.instance.pk:
            del self.fields["email"]  # it has its own page, it must be verified
            if self.instance.login_fixed and access.unused(self.instance):
                self.fields["login"].help_text = t("Ešte sa nikto neprihlásil, login sa dá opraviť. Účet so zlým loginom sa na serveri zablokuje, potom vytvoríš nový.",
                                                   "Nobody has logged in yet, the login can be corrected. The account with the wrong one is locked on the server, then you make a new one.")
            elif self.instance.login_fixed:
                self.fields["login"].disabled = True
                self.fields["login"].help_text = t("Už sa nemení, účet na serveri existuje. Kto dostane nový login: túto osobu ukonči a pridaj ju nanovo.",
                                                   "Does not change any more, the account exists on a server. Who gets a new login: end this person and add her again.")
        else:
            self.fields["login"].required = False
            self.fields["login"].help_text = t("Interné číslo v organizácii. Prázdne = použije sa jeho mail.", "The internal number in the organization. Empty = the mail is used.")
            for name in ("name", "email", "phone"):
                if getattr(self.instance, name):
                    self.fields[name].disabled = True  # Django then ignores what the browser sends

    def clean_login(self):
        login, p = self.cleaned_data["login"].lower(), self.instance  # AB123456 -> ab123456
        if login == p.login and p.pk and (not p.kind or login.endswith(f"-{p.kind}")):
            return login  # an old one that is not being changed
        if not login and not p.pk:
            return ""  # from the mail, see clean
        login = base_login(login)  # -la or -lu is added by NetBox
        if not re.fullmatch(LOGIN_CHARS, login):
            raise forms.ValidationError(t("Iba písmená bez diakritiky, číslice a _ . -, bez medzier, 2 až 29 znakov, začína písmenom.", "Only letters without accents, digits and _ . -, no spaces, 2 to 29 characters, starting with a letter."))
        if bad_login(login):
            raise forms.ValidationError(t(f"{login} nie je meno človeka. Zadaj jeho interné číslo v organizácii alebo použi jeho mail.", f"{login} is no name of a person. Write the internal number in the organization or use the mail."))
        for x in Person.objects.filter(login__in=(login, f"{login}-la", f"{login}-lu")).exclude(pk=p.pk):
            if x.ended or not p.pk and not p.kind or x.email != p.email:
                raise forms.ValidationError(t(f"Tento login už existuje: {x.name}.", f"This login already exists: {x.name}."))
        for x in p.twins if p.kind else ():
            if x.login_fixed and x.base != login and not access.unused(x) and not bad_login(x.base):
                raise forms.ValidationError(t(f"Druhý účet tohto človeka je {x.login}, začiatok loginu musí byť rovnaký.", f"The other account of this person is {x.login}, the login must begin the same."))
        return f"{login}-{p.kind}" if p.kind else login

    def clean_email(self):
        return check_email(self.cleaned_data["email"], self.instance)

    def clean(self):
        data = super().clean()
        if not self.instance.pk and data.get("login") == "" and data.get("email"):
            data["login"] = mail_login(Person(email=data["email"]))
            if not data["login"]:
                self.add_error("login", t("Z mailu sa login spraviť nedá, zadaj interné číslo.", "No login can be made from the mail, write the internal number."))
        return data


def check_email(value, person):
    value = value.lower()
    if shared_mailbox(value):
        raise forms.ValidationError(t("Toto vyzerá ako spoločná schránka. Osoba musí mať vlastný mail.", "This looks like a shared mailbox. A person needs an own mail."))
    others = Person.objects.filter(email=value, ended=None).exclude(pk=person.pk)
    if person.kind and value == person.email:  # the second login of the same human
        others = others.filter(kind=person.kind)
    if others.exists():
        raise forms.ValidationError(t("Tento mail už má iná osoba.", "Another person has this mail already."))
    return value


class PersonMailForm(forms.Form):
    email = forms.EmailField(max_length=254)

    def __init__(self, *args, person, **kwargs):
        super().__init__(*args, **kwargs)
        self.person = person
        self.fields["email"].label = t("Nový mail", "New mail")
        self.fields["email"].help_text = t("Osoba, jej účty a história ostanú. Mail treba nanovo overiť: potom pošli nový aktivačný kód, vznikne s ním nový kľúč. Na starý mail príde upozornenie.",
                                           "The person, the accounts and the history stay. The mail must be verified again: then send a new activation code, a new key is made with it. The old address gets a notice.")

    def clean_email(self):
        value = check_email(self.cleaned_data["email"], self.person)
        if value == self.person.email:
            raise forms.ValidationError(t("Tento mail už má.", "This is the current mail."))
        return value


class PersonKeyForm(forms.Form):
    key = forms.CharField(widget=forms.Textarea(attrs={"rows": 3, "spellcheck": "false", "class": "font-monospace", "placeholder": "ssh-ed25519 AAAA…"}))

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["key"].label = t("Verejný kľúč, ktorý si osoba spravila sama", "Public key the person made")
        self.fields["key"].help_text = t("Iba verejná časť (.pub). Nahradí kľúč z NetBoxu. Či má osoba svoj súbor zamknutý, NetBox zistiť nevie.",
                                         "The public part only (.pub). It replaces the key from NetBox. Whether the file of the person is locked, NetBox cannot know.")


class HoursForm(forms.ModelForm):
    """How long a server remembers a code from the phone."""

    class Meta:
        model = Server
        fields = ("login_hours", "root_hours")
        widgets = {x: forms.NumberInput(attrs={"class": "form-control", "min": 0, "max": 24, "style": "width:6rem"}) for x in fields}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["login_hours"].label, self.fields["root_hours"].label = t("Prihlásenie, hodín", "Login, hours"), t("Prechod do roota, hodín", "Becoming root, hours")


class CalendarForm(forms.ModelForm):
    """The rule of the calendar of one account. The times are in the time zone of the row, not of NetBox."""
    days = forms.MultipleChoiceField(required=False, widget=forms.CheckboxSelectMultiple)
    country = forms.ChoiceField(required=False)

    class Meta:
        model = AccessTime
        fields = ("mode", "days", "start", "end", "country", "zone", "since", "until")
        widgets = {**{x: forms.TimeInput(format="%H:%M", attrs={"type": "time", "class": "form-control w-auto"}) for x in ("start", "end")},
                   **{x: forms.DateTimeInput(format="%Y-%m-%dT%H:%M", attrs={"type": "datetime-local", "class": "form-control w-auto"}) for x in ("since", "until")},
                   "zone": forms.TextInput(attrs={"class": "form-control", "list": "la-zones", "style": "width:16rem", "autocomplete": "off"})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        row = self.instance
        self.initial["days"] = list(row.days)
        self.fields["days"].choices = [(str(i), t(*x)) for i, x in enumerate(times.DAYS)]
        self.fields["country"].choices = [("", t("sviatky neriešiť", "holidays do not matter")), *times.countries()]
        self.fields["country"].widget.attrs.update({"class": "form-select w-auto"})
        for x in ("since", "until"):
            self.fields[x].input_formats = ["%Y-%m-%dT%H:%M", "%Y-%m-%dT%H:%M:%S"]
            if value := getattr(row, x):
                self.initial[x] = value.astimezone(zoneinfo.ZoneInfo(row.zone)).replace(tzinfo=None)

    def clean_days(self):
        return "".join(sorted(self.cleaned_data["days"]))

    def clean_zone(self):
        zone = self.cleaned_data["zone"].strip()
        if zone not in zoneinfo.available_timezones():
            raise forms.ValidationError(t("Také časové pásmo nie je, napríklad Europe/Bratislava.", "There is no such time zone, for example Europe/London."))
        return zone

    def clean_country(self):
        value = self.cleaned_data["country"]
        if value and not times.holidays_known():
            raise forms.ValidationError(t("Na NetBoxe chýba knižnica holidays, sviatky by nikto nestrážil. Vyber „sviatky neriešiť“ alebo ju doinštaluj.",
                                          "The library holidays is missing on NetBox, nobody would watch the holidays. Choose “holidays do not matter” or install it."))
        return value

    def clean(self):
        data = super().clean()
        if zone := data.get("zone"):  # the browser sent the clock of this zone
            for x in ("since", "until"):
                if data.get(x):
                    data[x] = data[x].replace(tzinfo=zoneinfo.ZoneInfo(zone))
        if data.get("since") and data.get("until") and data["since"] >= data["until"]:
            self.add_error("until", t("Koniec musí byť po začiatku.", "The end must be after the start."))
        if data.get("mode") == "week" and not data.get("days") and "days" not in self.errors:
            self.add_error("days", t("Vyber aspoň jeden deň.", "Choose at least one day."))
        return data


class OwnerForm(forms.Form):
    """Whose key or account it is."""
    person = forms.ModelChoiceField(queryset=Person.objects.none(), required=False)
    service = forms.BooleanField(required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["person"].queryset = Person.objects.filter(ended=None)
        self.fields["person"].label = t("Osoba", "Person")
        self.fields["person"].empty_label = t("— nikto —", "— nobody —")
        self.fields["service"].label = t("Je to služba (zálohy, skript…), osoba je za ňu iba zodpovedná", "It is a service (backup, script…), the person is only responsible for it")


class RootPasswordForm(forms.Form):
    """Who may see the password of root. Only people who get into this plugin; a company is not here on purpose (owner)."""
    users = forms.ModelMultipleChoiceField(queryset=None, required=False)
    groups = forms.ModelMultipleChoiceField(queryset=None, required=False)

    def __init__(self, *args, **kwargs):
        from users.models import Group, User

        from .accounts import can_view

        super().__init__(*args, **kwargs)
        self.fields["users"].queryset = User.objects.filter(pk__in=[u.pk for u in User.objects.filter(is_active=True) if can_view(u)]).order_by("username")
        self.fields["groups"].queryset = Group.objects.order_by("name")
        self.fields["users"].label_from_instance = lambda u: f"{u.username} ({u.get_full_name()})" if u.get_full_name() else u.username
        self.fields["users"].label, self.fields["groups"].label = t("Ľudia", "People"), t("Oddelenia", "Departments")
        self.fields["users"].help_text = t("Používatelia NetBoxu, ktorí majú prístup do Linux Agenta.", "Users of NetBox who have access to Linux Agent.")
        self.fields["groups"].help_text = t("Skupiny používateľov NetBoxu. Uvidí ho každý, kto je v skupine a má prístup do Linux Agenta.",
                                            "Groups of NetBox users. Everybody in the group with access to Linux Agent sees it.")


def mail_people(field, label, help_text):
    """Users of NetBox with access to the plugin and with a mail: a supplier is never offered."""
    from users.models import User

    from .accounts import can_view

    field.queryset = User.objects.filter(pk__in=[u.pk for u in User.objects.filter(is_active=True).exclude(email="") if can_view(u)]).order_by("username")
    field.label_from_instance = lambda u: f"{u.get_full_name() or u.username} ({u.email})"
    field.label, field.help_text, field.required = label, help_text, False


class EnvelopeForm(forms.Form):
    """Who gets the mails about the envelope of one server."""
    mail_to = forms.ModelMultipleChoiceField(queryset=None)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        mail_people(self.fields["mail_to"], t("Komu chodia maily", "Who gets the mails"), t(
            "Iba ľudia, ktorých tu vyberieš, a iba pre tento server. Prázdne = nikomu. V ponuke sú používatelia NetBoxu s prístupom do Linux Agenta a s mailom.",
            "Only the people chosen here and only for this server. Empty = nobody. Offered are users of NetBox with access to Linux Agent and with a mail."))


class MailForm(forms.ModelForm):
    """The mail server of the plugin and who gets the notices about persons."""
    password = forms.CharField(required=False, widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}))

    class Meta:
        model = Settings
        fields = ("mail_name", "mail_from", "mail_server", "mail_port", "mail_security", "mail_user", "password", "mail_admins", "mail_owner")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.was = (self.instance.mail_server, self.instance.mail_port, self.instance.mail_user)
        for name, label in {"mail_name": t("Meno odosielateľa", "Name of the sender"), "mail_from": t("Adresa odosielateľa", "Address of the sender"),
                            "mail_server": t("Mailový server (SMTP)", "Mail server (SMTP)"), "mail_port": "Port", "mail_security": t("Šifrovanie", "Encryption"),
                            "mail_user": t("Prihlasovacie meno", "Login name"), "password": t("Heslo", "Password")}.items():
            self.fields[name].label = label
        self.fields["mail_server"].help_text = t("Prázdne = použije sa nastavenie z UserPIN.", "Empty = the settings of UserPIN are used.")
        self.fields["mail_port"].help_text = "STARTTLS 587, SSL/TLS 465"
        self.fields["mail_user"].help_text = t("Prázdne = server prihlásenie nechce.", "Empty = the server wants no login.")
        self.fields["password"].help_text = t("Uložené, nechaj prázdne, ak sa nemení.", "Stored, leave it empty to keep it.") if self.instance.mail_password else t("Zatiaľ nie je uložené.", "Not stored yet.")
        mail_people(self.fields["mail_admins"], t("Komu chodia oznámenia", "Who gets the notices"), t(
            "Nová osoba, zmena jej mailu, zmazaný alebo obnovený účet, zmazaná záloha. O účte a zálohe príde mail vždy aj tomu, kto to spravil. Ostatní iba tí, ktorých tu vyberieš. Maily o obálke sa nastavujú pri serveri.",
            "A new person, a change of her mail, a deleted or restored account, a deleted backup. Who did it with an account or a backup always gets it. Others only when chosen here. Mails about an envelope are set at the server."))

        self.fields["mail_owner"].label = t("Poslať mail aj používateľovi", "Mail the user too")
        self.fields["mail_owner"].help_text = t("Keď mu zmažeš, zablokuješ alebo povolíš účet či kľúč, dáš alebo zoberieš root a keď sa mu prihlásenie zablokuje po piatich zlých kódoch.", "When you delete, lock or allow the account or the key, give or take root, and when the login is blocked after five wrong codes.")

    def clean(self):
        d = super().clean()
        if d.get("mail_server") and not d.get("mail_from"):
            self.add_error("mail_from", t("Doplň adresu odosielateľa.", "Enter the address of the sender."))
        # the stored password never goes to another server
        if d.get("mail_server") and d.get("mail_user") and not d.get("password") and (not self.instance.mail_password or self.was != (d["mail_server"], d.get("mail_port"), d["mail_user"])):
            self.add_error("password", t("Zadaj heslo.", "Enter the password."))
        return d

    def save(self, commit=True):
        from .mailer import encrypt

        if self.cleaned_data["password"] or not (self.cleaned_data["mail_server"] and self.cleaned_data["mail_user"]):
            self.instance.mail_password = encrypt(self.cleaned_data["password"]) if self.cleaned_data["mail_server"] and self.cleaned_data["mail_user"] else ""
        return super().save(commit)


class CaretakerForm(forms.Form):
    """Departments that look after an account; their people are shown under it (CaretakersView)."""
    groups = forms.ModelMultipleChoiceField(queryset=None, required=False)

    def __init__(self, *args, user, **kwargs):
        from tenancy.models import ContactGroup

        super().__init__(*args, **kwargs)
        self.fields["groups"].queryset = ContactGroup.objects.restrict(user, "view")
        paths = group_paths()
        self.fields["groups"].label_from_instance = lambda g: paths.get(g.pk, g.name)


class PersonTextsForm(forms.ModelForm):
    class Meta:
        model = Settings
        fields = ("admin_contact", "pin_text", "key_text", "keep_days")
        widgets = {"pin_text": forms.Textarea(attrs={"rows": 24}), "key_text": forms.Textarea(attrs={"rows": 24})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.initial["pin_text"], self.initial["key_text"] = self.instance.pin_text or pin_text(), self.instance.key_text or key_text()
        for name, text, hint in (
                ("admin_contact", t("Kontakt na správcu", "Contact of the administrator"), t("Meno a telefón, bude v mailoch.", "Name and phone, written in the mails.")),
                ("pin_text", t("Mail s prvou polovicou aktivačného kódu", "Mail with the first half of the activation code"), "{meno} {pin} {kontakt}"),
                ("key_text", t("Mail s kľúčom", "Mail with the key"), "{meno} {subor} {login} {prikaz} {winscp} {kontakt}"),
                ("keep_days", t("Po koľkých dňoch zmazať údaje ukončenej osoby", "Delete the data of an ended person after (days)"), t("Audit ostáva.", "The audit log stays."))):
            self.fields[name].label, self.fields[name].help_text = text, hint
        self.fields["admin_contact"].required = True

    def clean_pin_text(self):
        text = self.cleaned_data["pin_text"]
        if text and "{pin}" not in text:
            raise forms.ValidationError(t("V texte musí byť {pin}.", "The text must contain {pin}."))
        return self.standard(text, pin_text())

    def clean_key_text(self):
        return self.standard(self.cleaned_data["key_text"], key_text())

    @staticmethod
    def standard(text, default):
        """An unchanged text is not stored, so it follows the plugin and the language."""
        return "" if text.split() == default.split() else text
