# Štruktúra a závislosti pluginu

Verzia **0.9.76**. Všetko okrem popisov je vytiahnuté priamo z kódu, odkazy vedú na presný riadok tejto verzie. Pravidlá a dohodnuté správanie sú v [MAP.md](MAP.md).

1. [Ako to ide](#1-ako-to-ide)
2. [Priečinky](#2-priečinky)
3. [Závislosti súborov](#3-závislosti-súborov)
4. [Stránky](#4-stránky)
5. [Akcie](#5-akcie)
6. [Agent](#6-agent)
7. [Databáza](#7-databáza)
8. [Všetky funkcie](#8-všetky-funkcie)
9. [Kontrola inou AI](#9-kontrola-inou-ai)

## 1. Ako to ide

```mermaid
flowchart TD
  U["Správca klikne v NetBoxe"] --> V["views.py: stránka"]
  V --> C["accounts.confirm: PIN, niekde aj kód z mobilu"]
  C --> Q["views.queue: jediná brána<br/>právo, testovací server, zamrazený účet"]
  Q --> J[("Job: úloha čaká")]
  J -->|"agent sa ozve sám, predvolene do 60 s"| K["api/views.py: CheckinView"]
  K --> X["Agent.execute: všetko overí znova a vykoná ako root"]
  X -->|výsledok| R["api/views.py: JobView"]
  X -->|stav servera| S["api/views.py: InventoryView"]
  S --> SV["services.py: kontrola údajov"]
  R --> DB[("databáza")]
  SV --> DB
  DB --> V
  Q --> A["audit.py"]
  R --> A
```

NetBox sa na server nikdy nepripája, vždy začína agent.

## 2. Priečinky

```text
Netbox_LinuxAgent/
├── agent/install.sh                 malá inštalačka, jediné, čo sa na server dá ručne
├── docs/MAP.md                      pravidlá a dohodnuté správanie
├── docs/STRUCTURE.md                tento súbor
├── docs/RELEASE.md                  čo je nové
├── netbox_linux_agent/              plugin
│   ├── *.py                         logika, súbory sú v tabuľke nižšie
│   ├── api/                         sem sa hlási agent
│   ├── agent_dist/netbox-linux-agent   celý agent v jednom súbore
│   ├── management/commands/         príkaz pri inštalácii
│   ├── migrations/                  zmeny databázy
│   ├── templates/                   stránky (HTML)
│   ├── templatetags/                názvy akcií a pomôcky pre stránky
│   ├── mirrors.json                 zoznam zrkadiel
│   └── tests.py                     testy pluginu
├── tests/test_agent.py              testy agenta
└── tools/mirrors.py                 obnoví zoznam zrkadiel
```

## 3. Závislosti súborov

Šípka = súbor používa druhý. Aby boli schémy čitateľné, nie sú v nich `views.py` (používa skoro všetko) a štyri súbory, ktoré používa skoro každý: `models`, `i18n`, `audit`, `mailer`. Úplný zoznam je v tabuľke pod nimi.

### Ľudia a ich prihlásenie

```mermaid
flowchart LR
  access["<b>access</b><br/>zloží záložku Prístup"]
  persons["<b>persons</b><br/>človek, jeho kľúč a texty mailov"]
  logins["<b>logins</b><br/>kód z mobilu (2FA), krycie meno servera"]
  ownpin["<b>ownpin</b><br/>vlastný PIN človeka"]
  times["<b>times</b><br/>kalendár účtu"]
  keyfiles["<b>keyfiles</b><br/>vyrobí SSH kľúč a súbor .ppk"]
  keylines["<b>keylines</b><br/>šifrovaný prenos kľúča medzi servermi"]
  accounts["<b>accounts</b><br/>brána: kontroluje správcu, PIN a kód z mobilu, silu kľúčov"]
  access --> persons
  access --> logins
  access --> times
  access --> accounts
  persons --> ownpin
  persons --> keyfiles
  persons --> accounts
  logins --> accounts
  ownpin --> persons
  keylines --> accounts
```

### Účty programov, firmy a mazanie

```mermaid
flowchart LR
  ops["<b>ops</b><br/>prevádzkové účty, ponuka na serveri, práva sudo"]
  companies["<b>companies</b><br/>firmy, oddelenia, kto zodpovedá"]
  events["<b>events</b><br/>čo robili účty firiem na serveroch"]
  backups["<b>backups</b><br/>mazanie účtov a zálohy"]
  restored["<b>restored</b><br/>spozná server obnovený zo starej zálohy"]
  accounts["<b>accounts</b><br/>brána: kontroluje správcu, PIN a kód z mobilu, silu kľúčov"]
  persons["<b>persons</b><br/>človek, jeho kľúč a texty mailov"]
  logins["<b>logins</b><br/>kód z mobilu (2FA), krycie meno servera"]
  keylines["<b>keylines</b><br/>šifrovaný prenos kľúča medzi servermi"]
  rootpw["<b>rootpw</b><br/>nové heslo roota"]
  events --> logins
  backups --> accounts
  backups --> persons
  backups --> logins
  backups --> keylines
  backups --> rootpw
  restored --> rootpw
  persons --> accounts
  logins --> accounts
  keylines --> backups
  keylines --> accounts
  rootpw --> accounts
```

### Root a obálka

```mermaid
flowchart LR
  envelope["<b>envelope</b><br/>obálka: kto ju smie otvoriť"]
  rootpw["<b>rootpw</b><br/>nové heslo roota"]
  accounts["<b>accounts</b><br/>brána: kontroluje správcu, PIN a kód z mobilu, silu kľúčov"]
  restored["<b>restored</b><br/>spozná server obnovený zo starej zálohy"]
  jobs["<b>jobs</b><br/>hodinová a denná práca na pozadí"]
  backups["<b>backups</b><br/>mazanie účtov a zálohy"]
  envelope --> rootpw
  envelope --> accounts
  rootpw --> accounts
  restored --> rootpw
  jobs --> envelope
  jobs --> backups
  backups --> rootpw
  backups --> accounts
```

### Balíky, zdroje a agent

```mermaid
flowchart LR
  catalog["<b>catalog</b><br/>slovenské popisy programov"]
  offers["<b>offers</b><br/>ponuka balíkov pri písaní"]
  pgp["<b>pgp</b><br/>kľúče zdrojov balíkov"]
  forms["<b>forms</b><br/>formuláre a ich kontrola"]
  agent_file["<b>agent_file</b><br/>stiahne nového agenta z GitHubu"]
  version["<b>version</b><br/>verzia pluginu a súbor local_requirements.txt"]
  guard["<b>guard</b><br/>poplach, keď niekto zmení súbor agenta"]
  backups["<b>backups</b><br/>mazanie účtov a zálohy"]
  services["<b>services</b><br/>kontrola všetkého, čo agent pošle"]
  api_views["<b>api.views</b><br/>príjem od agenta: kontakt, údaje, výsledok úlohy"]
  offers --> catalog
  forms --> catalog
  forms --> pgp
  agent_file --> version
  guard --> agent_file
  guard --> backups
  guard --> services
  api_views --> offers
  api_views --> agent_file
  api_views --> guard
  api_views --> backups
  api_views --> services
```

### Úplný zoznam

| Súbor | Čo robí | Používa | Používajú ho |
|---|---|---|---|
| [__init__.py](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/__init__.py) | zapne plugin v NetBoxe | accounts, jobs, version | NetBox |
| [access.py](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/access.py) | zloží záložku Prístup | accounts, companies, envelope, i18n, logins, mailer, models, persons, rootpw, times | forms, views |
| [accounts.py](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/accounts.py) | brána: kontroluje správcu, PIN a kód z mobilu, silu kľúčov | i18n, models | __init__, access, backups, envelope, forms, keylines, logins, models, persons, rootpw, template_content, templatetags.linux_agent, views |
| [agent_file.py](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_file.py) | stiahne nového agenta z GitHubu | i18n, models, version | api.views, guard, views |
| [api/urls.py](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/api/urls.py) | adresy, na ktoré sa hlási agent | api.views | NetBox |
| [api/views.py](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/api/views.py) | príjem od agenta: kontakt, údaje, výsledok úlohy | agent_file, audit, backups, events, guard, i18n, keylines, logins, models, offers, ops, ownpin, restored, rootpw, services, views | api.urls |
| [audit.py](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/audit.py) | zapíše každú akciu | models | api.views, backups, envelope, guard, logins, mailer, ops, ownpin, persons, restored, rootpw, times, views |
| [backups.py](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/backups.py) | mazanie účtov a zálohy | accounts, audit, i18n, keylines, logins, mailer, models, ownpin, persons, rootpw | api.views, guard, jobs, keylines, views |
| [catalog.py](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/catalog.py) | slovenské popisy programov | nič | forms, offers |
| [companies.py](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/companies.py) | firmy, oddelenia, kto zodpovedá | i18n, models | access, forms, views |
| [envelope.py](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/envelope.py) | obálka: kto ju smie otvoriť | accounts, audit, i18n, mailer, models, rootpw | access, jobs, templatetags.linux_agent, views |
| [events.py](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/events.py) | čo robili účty firiem na serveroch | i18n, logins, models, services | api.views |
| [forms.py](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/forms.py) | formuláre a ich kontrola | access, accounts, catalog, companies, i18n, logins, mailer, models, persons, pgp, times | views |
| [guard.py](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/guard.py) | poplach, keď niekto zmení súbor agenta | agent_file, audit, backups, i18n, mailer, models, services | api.views |
| [i18n.py](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/i18n.py) | jazyk a tvar dátumu | models | access, accounts, agent_file, api.views, backups, companies, envelope, events, forms, guard, keylines, logins, mailer, models, navigation, offers, ops, ownpin, persons, pgp, restored, rootpw, templatetags.linux_agent, times, views |
| [jobs.py](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/jobs.py) | hodinová a denná práca na pozadí | backups, envelope, models, persons, times | __init__ |
| [keyfiles.py](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/keyfiles.py) | vyrobí SSH kľúč a súbor .ppk | nič | persons |
| [keylines.py](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/keylines.py) | šifrovaný prenos kľúča medzi servermi | accounts, backups, i18n, models | api.views, backups, views |
| [logins.py](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/logins.py) | kód z mobilu (2FA), krycie meno servera | accounts, audit, i18n, mailer, models | access, api.views, backups, events, forms, views |
| [mailer.py](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/mailer.py) | posiela maily | audit, i18n, models | access, backups, envelope, forms, guard, logins, ownpin, persons, views |
| [management/commands/linux_agent_update.py](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/management/commands/linux_agent_update.py) | príkaz pri inštalácii novej verzie | version | NetBox |
| [models.py](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/models.py) | tabuľky databázy, zoznam akcií | accounts, i18n, persons, version, views | access, accounts, agent_file, api.views, audit, backups, companies, envelope, events, forms, guard, i18n, jobs, keylines, logins, mailer, offers, ops, ownpin, persons, restored, rootpw, templatetags.linux_agent, times, views |
| [navigation.py](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/navigation.py) | položky v menu | i18n | NetBox |
| [offers.py](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/offers.py) | ponuka balíkov pri písaní | catalog, i18n, models | api.views, templatetags.linux_agent, views |
| [ops.py](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/ops.py) | prevádzkové účty, ponuka na serveri, práva sudo | audit, i18n, models | api.views, templatetags.linux_agent, views |
| [ownpin.py](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/ownpin.py) | vlastný PIN človeka | audit, i18n, mailer, models, persons | api.views, backups, persons, views |
| [persons.py](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/persons.py) | človek, jeho kľúč a texty mailov | accounts, audit, i18n, keyfiles, mailer, models, ownpin | access, backups, forms, jobs, models, ownpin, views |
| [pgp.py](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/pgp.py) | kľúče zdrojov balíkov | i18n | forms |
| [restored.py](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/restored.py) | spozná server obnovený zo starej zálohy | audit, i18n, models, rootpw | api.views, views |
| [rootpw.py](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/rootpw.py) | nové heslo roota | accounts, audit, i18n, models | access, api.views, backups, envelope, restored, templatetags.linux_agent, views |
| [services.py](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/services.py) | kontrola všetkého, čo agent pošle | nič | api.views, events, guard |
| [template_content.py](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/template_content.py) | vloží odkaz na stránku zariadenia v NetBoxe | accounts | NetBox |
| [templatetags/linux_agent.py](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/templatetags/linux_agent.py) | názvy akcií a pomôcky pre šablóny | accounts, envelope, i18n, models, offers, ops, rootpw, version | views |
| [times.py](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/times.py) | kalendár účtu | audit, i18n, models | access, forms, jobs, views |
| [urls.py](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/urls.py) | adresy stránok | views | NetBox |
| [version.py](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/version.py) | verzia pluginu a súbor local_requirements.txt | nič | __init__, agent_file, management.commands.linux_agent_update, models, templatetags.linux_agent, views |
| [views.py](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py) | všetky stránky a `queue()`, jediná brána pre úlohy | access, accounts, agent_file, audit, backups, companies, envelope, forms, i18n, keylines, logins, mailer, models, offers, ops, ownpin, persons, restored, rootpw, templatetags.linux_agent, times, version | api.views, models, urls |

Mimo pluginu: **NetBox** (servery, kontakty, používatelia) a plugin **NetBox_UserPIN** (PIN, 2FA, šifrovanie, pracovné dni).

## 4. Stránky

Adresa je za `/plugins/linux-agent/`. GET = zobrazí, POST = niečo spraví.

| Adresa | V menu | Trieda | Spôsob | Šablóna |
|---|---|---|---|---|
| `servers/` | Servery | [ServersView](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L86) | GET, POST | `servers.html` |
| `servers/add/` |  | [InstallView](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L194) | GET | `install.html` |
| `servers/<int:pk>/caretakers/` |  | [CaretakersView](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L640) | GET, POST | `caretakers.html` |
| `servers/<int:pk>/access/` |  | [AccessView](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L1114) | GET, POST | `server_access.html` |
| `servers/<int:pk>/calendar/<int:number>/` |  | [CalendarView](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L1294) | GET, POST | `calendar.html` |
| `servers/<int:pk>/delete-account/` |  | [DeleteAccountView](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L692) | GET, POST | `account_delete.html` |
| `servers/<int:pk>/backup/<int:number>/` |  | [BackupView](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L752) | GET, POST | `backup.html` |
| `servers/<int:pk>/envelope/` |  | [EnvelopeView](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L924) | GET, POST | `server_envelope.html` |
| `servers/<int:pk>/root-ssh/` |  | [RootSshView](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L904) | GET, POST |  |
| `servers/<int:pk>/accounts/` |  | [AccountsHereView](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L531) | GET, POST | `accounts_here.html` |
| `servers/<int:pk>/restored/` |  | [RestoredView](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L361) | POST |  |
| `servers/<int:pk>/alarm/` |  | [AlarmView](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L373) | POST |  |
| `servers/<int:pk>/kernel/` |  | [KernelView](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L385) | POST |  |
| `live/` |  | [LiveView](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L398) | GET |  |
| `servers/<int:pk>/envelope/show/` |  | [RootPasswordShowView](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L1044) | GET | `root_password_show.html` |
| `servers/<int:pk>/base/` |  | [BaseEquipmentView](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L1998) | GET, POST | `base_equipment.html`, `server_equipment.html` |
| `servers/<int:pk>/offers/` |  | [OffersView](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L2231) | GET |  |
| `servers/<int:pk>/cron/` |  | [CronView](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L2082) | GET, POST | `cron.html`, `server_cron.html` |
| `servers/<int:pk>/ops/` |  | [OpsView](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L806) | GET, POST | `server_ops.html` |
| `servers/<int:pk>/ops/add/` |  | [ProgramAddView](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L851) | GET, POST | `program_add.html` |
| `servers/<int:pk>/access/sudo/` |  | [RightsView](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L1086) | GET, POST | `rights.html` |
| `servers/<int:pk>/ops/who/` |  | [ProgramWhoView](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L876) | GET, POST | `program_who.html` |
| `servers/<int:pk>/` |  | [ServerView](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L161) | GET | `server_{tab}.html` |
| `servers/<int:pk>/edit/` |  | [ServerEditView](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L202) | GET, POST | `form.html` |
| `servers/<int:pk>/delete/` |  | [ServerDeleteView](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L260) | POST |  |
| `servers/<int:pk>/approve/` |  | [ServerApproveView](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L275) | POST |  |
| `servers/<int:pk>/token/` |  | [ServerTokenView](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L317) | POST |  |
| `servers/<int:pk>/run/` |  | [RunView](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L329) | POST |  |
| `servers/<int:pk>/still-no-update/` |  | [ServerNoUpdateView](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L248) | POST |  |
| `servers/<int:pk>/<slug:tab>/` |  | [ServerView](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L161) | GET | `server_{tab}.html` |
| `testing/` | Testovacie servery | [TestingView](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L230) | POST |  |
| `base/offers/` |  | [OffersView](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L2231) | GET |  |
| `base/` | Inštalovať / Odinštalovať | [BaseEquipmentView](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L1998) | GET, POST | `base_equipment.html`, `server_equipment.html` |
| `cron/` | Cron | [CronView](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L2082) | GET, POST | `cron.html`, `server_cron.html` |
| `cron/add/` |  | [CronEntryView](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L2190) | GET, POST | `cron_entry.html` |
| `cron/<int:pk>/` |  | [CronEntryView](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L2190) | GET, POST | `cron_entry.html` |
| `sources/` | Zdroje balíkov | [SourcesView](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L2240) | GET | `sources.html` |
| `sources/add/` |  | [SourceView](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L2245) | GET, POST | `source.html` |
| `sources/<int:pk>/` |  | [SourceView](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L2245) | GET, POST | `source.html` |
| `audit/` | Audit | [AuditView](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L459) | GET | `audit.html` |
| `keys/` | SSH kľúče | [KeysView](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L486) | GET | `keys.html` |
| `account-servers/` | Správa účtov | [AccountSwitchView](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L514) | GET, POST | `account_switch.html` |
| `^keys/(?P<action>key_[a-z]+)/$` |  | [AccountView](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L545) | GET, POST | `account.html` |
| `^servers/accounts/(?P<action>(?!key_)[a-z_]+)/$` |  | [AccountView](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L545) | GET, POST | `account.html` |
| `important/` | Dôležité účty | [ImportantView](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L783) | GET | `important.html` |
| `companies/` | Firmy | [CompaniesView](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L1917) | GET, POST | `companies.html` |
| `companies/<int:pk>/` |  | [CompanyView](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L1940) | GET, POST | `company.html` |
| `persons/` | Prístupy | [PersonsView](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L1404) | GET | `persons.html` |
| `persons/add/` |  | [PersonChooseView](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L1429) | GET | `person_choose.html` |
| `persons/add/user/<int:pk>/` |  | [PersonAddView](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L1442) | GET, POST | `form.html` |
| `persons/add/contact/<int:pk>/` |  | [PersonAddView](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L1442) | GET, POST | `form.html` |
| `persons/mails/` |  | [PersonTextsView](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L1822) | GET, POST | `form.html` |
| `persons/owner/` |  | [OwnerView](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L1842) | GET, POST | `form.html`, `key_owner.html` |
| `persons/<int:pk>/` |  | [PersonView](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L1491) | GET, POST | `person.html` |
| `persons/<int:pk>/edit/` |  | [PersonFormView](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L1753) | GET, POST | `form.html` |
| `persons/<int:pk>/mail/` |  | [PersonFormView](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L1753) | GET, POST | `form.html` |
| `persons/<int:pk>/key/` |  | [PersonFormView](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L1753) | GET, POST | `form.html` |
| `packages/` | Hľadať balíčky | [PackagesView](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L2323) | GET | `packages.html` |
| `jobs/` | Úlohy | [JobsView](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L2336) | GET | `jobs.html` |
| `jobs/<int:pk>/` |  | [JobView](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L2343) | GET | `job.html` |
| `jobs/<int:pk>/cancel/` |  | [JobCancelView](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L2351) | POST |  |
| `agent/fetch/` |  | [AgentFetchView](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L2369) | POST |  |
| `mail/` | Mail | [MailView](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L2390) | GET, POST | `mail.html` |
| `settings/` | Nastavenia | [SettingsView](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L2429) | GET, POST | `form.html` |

## 5. Akcie

Všetkých 44, nič iné agent nespraví (`Job.ACTIONS` v `models.py`, `ACTIONS` v agentovi).

| Akcia | Iba testovacie servery | Odkiaľ ide | Kto ju robí v agentovi |
|---|---|---|---|
| `refresh` |  | ServersView.post, RunView.post | [Agent.send_inventory](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L5174) |
| `update_all` |  | ServersView.post | [job_command](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L4467) |
| `update_security` |  | ServersView.post | [job_command](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L4467) |
| `update_packages` |  | RunView.post | [job_command](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L4467) |
| `update_agent` |  | ServersView.post, RunView.post | [Agent.self_update](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L5232) |
| `dist_check` |  | RunView.post, LiveView.row | [dist_plan](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L4489) |
| `dist_upgrade` |  | RunView.post, LiveView.row | [dist_plan](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L4489) |
| `reboot` |  | RunView.post, LiveView.row | [may_reboot](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L465) |
| `key_add` |  | KeysView.get, AccountView.get, AccountView.post, next_page | [account_job](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L1078) |
| `key_remove` |  | AccountView.post, PersonView.restart, PersonView.replace_key | [account_job](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L1078) |
| `key_pause` |  | AccountView.post, PersonView.end | [account_job](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L1078) |
| `key_resume` |  | AccountView.post | [account_job](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L1078) |
| `user_lock` |  | PersonFormView.wrong_login | [account_job](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L1078) |
| `user_unlock` |  | názov sa skladá v kóde | [account_job](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L1078) |
| `base_check` |  | BaseEquipmentView.post | [Agent.execute](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L5264) |
| `base_apply` |  | KernelView.post, CronView.post | [base_apply](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L4955) |
| `cron_check` |  | CronView.check | [Agent.execute](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L5264) |
| `cron_apply` |  | názov sa skladá v kóde | [cron_apply](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L4132) |
| `cron_restore` |  | názov sa skladá v kóde | [cron_restore](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L4146) |
| `cron_drop` |  | CronView.drop | [cron_drop](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L4101) |
| `source_set` |  | názov sa skladá v kóde | [source_set](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L4801) |
| `source_off` |  | názov sa skladá v kóde | [source_off](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L4857) |
| `user_add` | áno | AccountView.dispatch, AccessView.get, AccessView.make, PersonView.making | [add_user](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L1105) |
| `root_password` | áno | EnvelopeView.post, JobCancelView.post | [root_password](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L1195) |
| `root_ssh` | áno | RootSshView.post | [root_ssh](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L1296) |
| `login_on` | áno | AccessView.change, PersonView.making, PersonView.restart, PersonView.replace_key, PersonView.new_key | [login_on](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L2552) |
| `login_pin` | áno | PersonView.allow | [login_pin](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L2583) |
| `login_reset` | áno | AccessView.change, PersonView.making, PersonView.restart | [login_reset](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L2605) |
| `login_unblock` | áno | AccessView.change | [login_unblock](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L2617) |
| `login_root` | áno | AccessView.change, PersonFormView.wrong_login | [login_root](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L2529) |
| `login_set` | áno | AccessView.hours | [login_set](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L2517) |
| `login_time` | áno | CalendarView.post | [login_time](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L3142) |
| `user_check` | áno | AccountView.dispatch, DeleteAccountView.checked, DeleteAccountView.post | [user_check](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L1753) |
| `user_delete` | áno | AccountView.dispatch, DeleteAccountView.get, DeleteAccountView.post | [delete_user](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L1942) |
| `user_leftover` | áno | AccountView.dispatch, DeleteAccountView.post | [delete_leftover](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L2038) |
| `backup_list` | áno | BackupView.get, BackupView.post | [backup_files](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L1830) |
| `backup_open` | áno | názov sa skladá v kóde | [backup_job](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L2082) |
| `backup_restore` | áno | názov sa skladá v kóde | [backup_restore](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L2106) |
| `backup_delete` | áno | BackupView.post | [backup_job](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L2082) |
| `sys_fix` | áno | OpsView.post | [sys_fix](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L1034) |
| `prog_add` | áno | ProgramAddView.post | [prog_add](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L1163) |
| `prog_inner` | áno | OpsView.post | [prog_inner](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L1177) |
| `prog_who` | áno | ProgramWhoView.post | [prog_who](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L3310) |
| `sudo_set` | áno | RightsView.post | [sudo_set](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L3426) |

## 6. Agent

Jeden súbor bez závislostí, iba Python 3.6+. Číslo na šípke = koľko je medzi časťami volaní. Nakreslené sú väzby od troch volaní, bez pomocných funkcií.

```mermaid
flowchart LR
  s4["balíky"]
  s5["systém"]
  s7["účty a práva, čítanie"]
  s8["zmeny účtov, zálohy, sudo"]
  s9["prihlásenie s kódom z mobilu"]
  s10["vlastný PIN človeka"]
  s11["kalendár"]
  s12["ponuka na serveri"]
  s13["práva sudo"]
  s15["cron, čítanie"]
  s16["cron z NetBoxu"]
  s17["kto čo robil"]
  s18["zmenené súbory"]
  s19["aktualizácie"]
  s20["inštalovať, odinštalovať, čas"]
  s21["zrkadlá"]
  s22["zdroje balíkov"]
  s23["spojenie s NetBoxom a vykonanie úlohy"]
  s7 -->|3| s8
  s7 -->|3| s9
  s8 -->|12| s7
  s8 -->|13| s23
  s8 -->|10| s9
  s8 -->|5| s4
  s9 -->|6| s11
  s9 -->|3| s4
  s9 -->|6| s8
  s9 -->|3| s7
  s9 -->|7| s10
  s10 -->|15| s9
  s10 -->|4| s8
  s10 -->|4| s23
  s11 -->|12| s9
  s11 -->|3| s23
  s11 -->|3| s10
  s11 -->|4| s8
  s12 -->|7| s9
  s12 -->|6| s7
  s13 -->|14| s9
  s13 -->|5| s23
  s13 -->|4| s7
  s13 -->|5| s12
  s16 -->|8| s15
  s16 -->|3| s4
  s20 -->|4| s4
  s21 -->|3| s5
  s21 -->|3| s4
  s22 -->|13| s20
  s22 -->|6| s21
  s22 -->|5| s4
  s23 -->|20| s9
  s23 -->|4| s10
  s23 -->|7| s4
  s23 -->|9| s16
  s23 -->|7| s22
  s23 -->|3| s19
  s23 -->|16| s8
  s23 -->|5| s13
  s23 -->|7| s11
  s23 -->|4| s17
  s23 -->|3| s18
```

| Časť | Riadky | Funkcií |
|---|---|---|
| [zoznamy akcií a nastavenia](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L1) | 1–72 | 1 |
| [súbor nastavení](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L73) | 73–106 | 4 |
| [pomocné funkcie](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L107) | 107–141 | 4 |
| [agent stráži svoj súbor](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L142) | 142–267 | 13 |
| [balíky](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L268) | 268–473 | 15 |
| [systém](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L474) | 474–522 | 2 |
| [softvér mimo balíkov](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L523) | 523–625 | 4 |
| [účty a práva, čítanie](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L626) | 626–867 | 13 |
| [zmeny účtov, zálohy, sudo](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L868) | 868–2156 | 70 |
| [prihlásenie s kódom z mobilu](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L2157) | 2157–2724 | 29 |
| [vlastný PIN človeka](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L2725) | 2725–2955 | 17 |
| [kalendár](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L2956) | 2956–3247 | 19 |
| [ponuka na serveri](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L3248) | 3248–3358 | 7 |
| [práva sudo](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L3359) | 3359–3691 | 16 |
| [služby a porty](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L3692) | 3692–3717 | 2 |
| [cron, čítanie](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L3718) | 3718–3825 | 5 |
| [cron z NetBoxu](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L3826) | 3826–4185 | 24 |
| [kto čo robil](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L4186) | 4186–4415 | 11 |
| [zmenené súbory](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L4416) | 4416–4464 | 3 |
| [aktualizácie](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L4465) | 4465–4513 | 3 |
| [inštalovať, odinštalovať, čas](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L4514) | 4514–4682 | 12 |
| [zrkadlá](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L4683) | 4683–4769 | 5 |
| [zdroje balíkov](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L4770) | 4770–5030 | 11 |
| [spojenie s NetBoxom a vykonanie úlohy](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L5031) | 5031–5812 | 35 |

## 7. Databáza

```mermaid
erDiagram
  Server }o--|| Offers : offers
  Package }o--|| Server : server
  Job }o--|| Server : server
  AuditEvent }o--|| Server : server
  AuditEvent }o--|| Person : person
  KeyOwner }o--|| Person : person
  AccountOwner }o--|| Server : server
  AccountOwner }o--|| Person : person
  AccessTime |o--|| AccountOwner : account
  AccountBackup }o--|| Server : server
  AccountBackup }o--|| Person : person
  CompanyAccount }o--|| Company : company
  CompanyAccount }o--|| Server : server
  CronEntry }o--|| Server : only
  CronEntry }o--o{ Server : servers
  SourceOnServer }o--|| Source : source
  SourceOnServer }o--|| Server : server
  Caretaker }o--|| Server : server
  RootPassword |o--|| Server : server
```

| Tabuľka | Na čo je (poznámka z kódu) | Väzby |
|---|---|---|
| [Settings](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/models.py#L43) | One row (pk 1). | mail_admins → User |
| [Offers](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/models.py#L108) | Every package a system can install, with what it does, as an agent said (offers.py) |  |
| [Server](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/models.py#L114) |  | device → Device, virtual_machine → VirtualMachine, offers → Offers |
| [Package](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/models.py#L304) |  | server → Server (zmaže sa spolu) |
| [Job](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/models.py#L323) |  | server → Server (zmaže sa spolu), user → User |
| [AuditEvent](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/models.py#L409) | Who did what and what happened | user → User, server → Server, person → Person |
| [Person](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/models.py#L434) | One login of a real person | user → User, contact → Contact |
| [KeyOwner](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/models.py#L557) | Whose SSH key it is | person → Person (zmaže sa spolu) |
| [KeyLine](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/models.py#L565) | A public key that is on some server, only encrypted (keylines.py). |  |
| [AccountOwner](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/models.py#L571) | Whose account on a server it is | server → Server (zmaže sa spolu), person → Person (zmaže sa spolu) |
| [AccessTime](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/models.py#L582) | The calendar of one account: when the person may log in (times.py) | account → AccountOwner (zmaže sa spolu) |
| [AccountBackup](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/models.py#L601) | The encrypted backup of a deleted account; the file is on the server, only here is its key (backups.py). | server → Server (zmaže sa spolu), person → Person |
| [Company](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/models.py#L621) | A company = a contact group of NetBox | group → ContactGroup |
| [CompanyAccount](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/models.py#L637) | An account on a server that runs the programs of the company | company → Company (zmaže sa spolu), server → Server (zmaže sa spolu) |
| [Source](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/models.py#L651) | Another source of packages with its own key (packages of a company, Docker) |  |
| [CronEntry](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/models.py#L677) | One line of cron (owner, 0.9.64): a common one of the menu Cron, or with "only" the own one of a server (0.9.68) | only → Server (zmaže sa spolu), servers → Server |
| [SourceOnServer](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/models.py#L715) | The agent said that the source is on there. | source → Source (nedá sa zmazať), server → Server (zmaže sa spolu) |
| [Caretaker](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/models.py#L726) | Who looks after an account on a server (and its programs): a department = contact group, or what one person of it does (role) | server → Server (zmaže sa spolu), contact → Contact (zmaže sa spolu), group → ContactGroup (zmaže sa spolu) |
| [RootPassword](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/models.py#L739) | Password of root of one server, only encrypted (rootpw.py) | server → Server (zmaže sa spolu), users → User, groups → Group, mail_to → User |

## 8. Všetky funkcie

938 funkcií, 2178 prepojení. Klikni na súbor, otvorí sa. Popisy sú poznámky z kódu, po anglicky.

Chýba tu volanie cez objekt (`server.cron_want()`), zo šablón, z adries a to, čo spúšťa samo Django. Funkcia bez „volajú ju“ teda nemusí byť nepoužitá.

<details><summary><b>__init__.py</b>, funkcií: 1</summary>

- [**LinuxAgentConfig.ready**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/__init__.py#L15)
  - volá: accounts.pin_installed, accounts.register_area

</details>

<details><summary><b>access.py</b>, funkcií: 9</summary>

- [**everybody**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/access.py#L16): Every account of the server exactly once: root (more names with uid 0 are possible), people, others = services and accounts of nobody. Not here: the frozen ones (they have the tab with the hammer, ops.py) and those of the system without a login, which are shown only there and only when something is wrong.
  - volá: rows, companies.caretakers, accounts.switched_on, root, accounts.may_delete, accounts.may_sweep
  - volajú ju: views.ServerView.get, views.AccessView.get
- [**root**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/access.py#L31): The line of root: the envelope (only a link, everything about it is in its own tab) and the message for who tries it over SSH.
  - volá: envelope.state, rootpw.ready, i18n.t, envelope.text
  - volajú ju: everybody
- [**rows**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/access.py#L41): People with an account here; services are not people.
  - volá: companies.under, logins.with_pin, times.status, accounts.may_delete, logins.why_not, unused, logins.restartable
  - volajú ju: everybody
- [**here**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/access.py#L58)
  - volajú ju: choices, views.AccessView.login
- [**unused**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/access.py#L62): The login can still be corrected: accounts were made with it, but nobody has ever finished the first login.
  - volá: logins.state
  - volajú ju: rows, forms.PersonForm.__init__, forms.PersonForm.clean_login
- [**why_new**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/access.py#L70): "" or why this person cannot get an account here now. A key is made on the way; a login that may still change is no reason.
  - volá: logins.why_not, i18n.t
  - volajú ju: views.AccessView.get, views.AccessView.login, views.AccessView.make
- [**base_of**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/access.py#L79): The login without -la / -lu when it cannot change any more, else "".
  - volá: persons.bad_login
  - volajú ju: choices, views.AccessView.get, views.AccessView.login
- [**target**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/access.py#L84): The login of this kind: the one she has, or this one when nothing was made with it yet. None = a second one is to be made.
  - volajú ju: choices, views.AccessView.login
- [**choices**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/access.py#L91): What can be made here, for the form: an ordinary account (-lu) and one that may become root (-la).
  - volá: base_of, target, i18n.t, mailer.problem, here
  - volajú ju: views.AccessView.get

</details>

<details><summary><b>accounts.py</b>, funkcií: 21</summary>

- [**pin_installed**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/accounts.py#L20)
  - volajú ju: __init__.LinuxAgentConfig.ready, pin_on, forms.SettingsForm.__init__
- [**pin_on**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/accounts.py#L24)
  - volá: pin_installed, models.Settings.load
  - volajú ju: can_manage, confirm_server, can_view, entry_gate, switched_on
- [**all_of**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/accounts.py#L28): The right to manage is for the whole plugin. Given in NetBox only for some objects it is no right to manage, never one for everything.
  - volajú ju: can_manage
- [**can_manage**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/accounts.py#L33): Administrator: the NetBox permission and, with the integration, also the right in NetBox_UserPIN.
  - volá: pin_on, all_of
  - volajú ju: servers_of, forms.ServerForm.__init__, forms.SettingsForm.__init__, models.Job.seen_by, templatetags.linux_agent.root_tab, views.PluginView.has_permission, views.ServersView.get, views.queue, views.ServerView.get, views.TestingView.post, views.EnvelopeView.dispatch, views.RootPasswordShowView.get, views.AccessView.dispatch, views.JobCancelView.post
- [**servers_of**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/accounts.py#L44): The servers this user may see: the constraints of the NetBox permission hold here too. A manager of servers sees all of them.
  - volá: can_manage
  - volajú ju: template_content.LinuxPanel.right_page, views.PluginView.server, views.ServersView.get, views.ServersView.post, views.queue, views.LiveView.get, views.PackagesView.get
- [**confirm_server**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/accounts.py#L49): Which machine is which server: the PIN right at the button ("" = right, otherwise why not). Without the integration NetBox alone decides.
  - volá: pin_on, confirm
  - volajú ju: views.ServerDeleteView.post, views.ServerApproveView.post
- [**can_view**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/accounts.py#L54)
  - volá: pin_on
  - volajú ju: backups.mail_people, envelope.people, forms.RootPasswordForm.__init__, forms.mail_people, logins.tell, persons.tell_admins, rootpw.chosen, template_content.LinuxPanel.right_page
- [**entry_gate**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/accounts.py#L64): With the integration every page needs the PIN. The area itself asks for it only after its owners are named in NetBox_UserPIN.
  - volá: pin_on
  - volajú ju: views.PluginView.gated
- [**switched_on**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/accounts.py#L73)
  - volá: pin_on, models.Settings.load
  - volajú ju: access.everybody, rootpw.change_after_restore, templatetags.linux_agent.root_tab, templatetags.linux_agent.ops_tab, views.ServerView.get, views.KeysView.get, views.AccountBase.dispatch, views.EnvelopeView.dispatch, views.RootPasswordShowView.get, views.AccessView.dispatch
- [**register_area**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/accounts.py#L77): NetBox_UserPIN protects the whole plugin while the switch in the settings is on.
  - volá: i18n.t_lazy, models.Settings.load
  - volajú ju: __init__.LinuxAgentConfig.ready
- [**would_see**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/accounts.py#L86): Would this user still get to the settings when the area is on?
  - volajú ju: views.SettingsView.post
- [**area_changed**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/accounts.py#L94)
  - volajú ju: views.SettingsView.post
- [**gate**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/accounts.py#L100): None = may go on; otherwise the answer of NetBox_UserPIN. The PIN is entered once and stays valid while NetBox is used, 2FA is asked again only after the hours set in NetBox_UserPIN (area_gate). Not step_up_gate: that one asks every 5 minutes, the owner refused it.
  - volajú ju: views.AccountBase.dispatch, views.SettingsView.post
- [**confirm**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/accounts.py#L112): PIN and 2FA together (second=False: only the PIN, for what was already confirmed with both), new ones for this very action. "" = right, otherwise why not. Never only one of them, whatever is set in NetBox_UserPIN, and nothing stays open after it.
  - volá: i18n.t
  - volajú ju: confirm_server, views.DeleteAccountView.post, views.BackupView.post, views.OpsView.post, views.ProgramAddView.post, views.ProgramWhoView.post, views.RootSshView.post, views.EnvelopeView.post, views.RightsView.post, views.PersonView.post, views.BaseEquipmentView.post, views.CronView.drop, views.CronView.post, views.SourceView.post
- [**clean_key**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/accounts.py#L136): One public key in the usual form, or ValueError. The agent checks it again.
  - volá: i18n.t
  - volajú ju: keylines.remember, keylines.line, persons.set_own_key, views.AccountView.post
- [**key_info**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/accounts.py#L152): type, bits and fingerprint of a public key that went through clean_key (the same values the agent sends)
  - volajú ju: keylines.remember, models.Person.fp, persons.set_own_key, views.AccountView.post
- [**key_strength**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/accounts.py#L164): 0 weak, 1 medium, 2 strong
  - volajú ju: all_keys, persons.set_own_key, templatetags.linux_agent.strength
- [**may_delete**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/accounts.py#L171): An account of a human that may be deleted for ever. The agent checks much more (what runs under it, its home, the last administrator).
  - volá: models.version_of
  - volajú ju: access.everybody, access.rows, views.DeleteAccountView.get, views.DeleteAccountView.post
- [**may_sweep**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/accounts.py#L177): The account left by an uninstalled program (owner, 0.9.76), the agent looks at everything again.
  - volajú ju: access.everybody, views.DeleteAccountView.post
- [**targets**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/accounts.py#L183): [(server, user)] where the action makes sense; frozen = also the operational accounts, only for the key of an ended person.
  - volajú ju: views.KeysView.get, views.AccountView.targets, views.PersonView.end
- [**all_keys**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/accounts.py#L209): Every key once, with the places where it is and whose it is.
  - volá: key_strength
  - volajú ju: keylines.offer, persons.key_places, persons.other_keys, views.KeysView.get, views.PersonView.get, views.OwnerView.what, views.OwnerView.page

</details>

<details><summary><b>agent_file.py</b>, funkcií: 4</summary>

- [**bundled**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_file.py#L21)
  - volajú ju: agent_script
- [**agent_script**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_file.py#L25): (bytes, sha256) of the newest agent this NetBox has.
  - volá: bundled, version.bundled_agent, models.Settings.load
  - volajú ju: api.views.EnrollView.post, api.views.SelfView.post, api.views.CheckinView.post, guard.check
- [**_get**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_file.py#L33)
  - volá: i18n.t
  - volajú ju: fetch_latest
- [**fetch_latest**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_file.py#L46): Download the agent of the newest release and keep it when it is newer. Returns its version, or "" = nothing newer.
  - volá: models.version_key, _get, i18n.t, models.Settings.load
  - volajú ju: views.AgentFetchView.post

</details>

<details><summary><b>api/views.py</b>, funkcií: 19</summary>

- [**client_ip**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/api/views.py#L28)
  - volajú ju: EnrollView.post, CheckinView.post
- [**clean_problem**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/api/views.py#L42)
  - volajú ju: EnrollView.post
- [**network**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/api/views.py#L46): One neighbour: an IPv4 address, or the /64 of IPv6 (there everybody has as many addresses as he likes).
  - volajú ju: EnrollView.post
- [**read_json**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/api/views.py#L56)
  - volajú ju: EnrollView.post, CheckinView.post, PinsView.post, InventoryView.post, OffersView.post, EventsView.post, JobView.post
- [**agent_key**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/api/views.py#L74): Authorization: Token &lt;key>, like the ISC DHCP agent (NetBox_UserPIN lets only such API requests through).
  - volajú ju: AgentView.dispatch, EnrollView.post
- [**refusal**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/api/views.py#L80): Why this agent gets nothing ("" = everything is all right).
  - volajú ju: AgentView.dispatch, EnrollView.post
- [**AgentView.dispatch**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/api/views.py#L95)
  - volá: models.Server.for_key, refusal, agent_key, AgentView.seen
- [**AgentView.seen**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/api/views.py#L108)
  - volajú ju: AgentView.dispatch, CheckinView.post, InventoryView.post, JobView.post
- [**IndexView.post**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/api/views.py#L113)
- [**EnrollView.post**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/api/views.py#L122)
  - volá: models.Server.for_key, read_json, agent_key, audit.log, refusal, clean_problem, models.Server.forget_waiting, network, client_ip, models.Server.free_name, models.hash_key, agent_file.agent_script
- [**SelfView.post**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/api/views.py#L157)
  - volá: agent_file.agent_script, guard.given
- [**CheckinView.post**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/api/views.py#L164)
  - volá: read_json, AgentView.seen, guard.check, restored.check, models.Settings.load, audit.log, client_ip, events.watch, ownpin.on, ownpin.exchange, keylines.params, agent_file.agent_script
- [**PinsView.post**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/api/views.py#L205)
  - volá: ownpin.exchange, read_json
- [**InventoryView.post**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/api/views.py#L210)
  - volá: read_json, services.clean_inventory, keylines.remember, audit.log_changes, logins.changed, AgentView.seen, audit.log, ops.seen, services.link_to_netbox
- [**OffersView.post**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/api/views.py#L240)
  - volá: read_json, offers.save
- [**EventsView.post**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/api/views.py#L248)
  - volá: read_json, events.save_events, events.save_programs
- [**source_state**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/api/views.py#L257): What the agent said about a source after its job.
  - volajú ju: JobView.post
- [**JobView.kernel**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/api/views.py#L267): Only the kernel package (KernelView). The agent sent the new list before this answer: is the package really there?
  - volá: i18n.t, views.note_text, services.clean_base
  - volajú ju: JobView.post
- [**JobView.post**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/api/views.py#L280)
  - volá: read_json, AgentView.seen, logins.finished, audit.log, JobView.kernel, logins.tell_owner, ops.prog_done, backups.finished, rootpw.finished, source_state, services.clean_base, services.clean_cron

</details>

<details><summary><b>audit.py</b>, funkcií: 2</summary>

- [**log**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/audit.py#L5): person = whom it is about; without a server it is then also in the small audit of every server where she has an account.
  - volajú ju: api.views.EnrollView.post, api.views.CheckinView.post, api.views.InventoryView.post, api.views.JobView.post, log_changes, backups.finished, backups.tell, backups.rekey, envelope.tell, envelope.remind, guard.check, guard.tell, logins.tell_owner, logins.tell, mailer.send, ops.prog_done, ops.freeze, ops.thaw, ops.ignore, ops.seen, ownpin.exchange, ownpin.told, ownpin.no_window, ownpin.reset, persons.one_pin, persons.tell_admins, restored.check, rootpw._change, times.renew, views.queue, views.ServerEditView.post, views.TestingView.post, views.ServerNoUpdateView.post, views.ServerDeleteView.post, views.ServerApproveView.post, views.ServerTokenView.post, views.RestoredView.post, views.AlarmView.post, views.AccountSwitchView.post, views.AccountsHereView.post, views.AccountView.post, views.CaretakersView.post, views.DeleteAccountView.post, views.BackupView.post, views.OpsView.post, views.EnvelopeView.get, views.EnvelopeView.post, views.RootPasswordShowView.get, views.AccessView.many, views.AccessView.login, views.AccessView.make, views.AccessView.change, views.AccessView.hours, views.PersonAddView.post, views.PersonView.post, views.PersonView.restart, views.PersonView.guide, views.PersonView.replace_key, views.PersonView.end, views.PersonFormView.post, views.PersonTextsView.post, views.OwnerView.post, views.OwnerView.key, views.CompaniesView.post, views.CompanyView.post, views.BaseEquipmentView.post, views.CronView.drop, views.CronView.post, views.CronEntryView.post, views.SourceView.post, views.JobCancelView.post, views.AgentFetchView.post, views.MailView.post, views.SettingsView.post
- [**log_changes**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/audit.py#L18): Compare two lists of users of a server: what changed there, no matter who did it.
  - volá: log
  - volajú ju: api.views.InventoryView.post

</details>

<details><summary><b>backups.py</b>, funkcií: 13</summary>

- [**_aad**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/backups.py#L20)
  - volajú ju: new, params, _secrets
- [**new**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/backups.py#L24)
  - volá: _aad
  - volajú ju: views.DeleteAccountView.post
- [**good_dir**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/backups.py#L34): The agent checks it again on the server.
  - volá: i18n.t
  - volajú ju: views.DeleteAccountView.post
- [**params**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/backups.py#L42): What the agent gets: the key goes in only now, never into the job.
  - volá: _aad
  - volajú ju: keylines.params
- [**clean_files**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/backups.py#L56): The list of files as the agent sent it; only shown.
  - volajú ju: finished
- [**advice**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/backups.py#L68): May the backup go? (level, own files): "" = the list is not here, keep = something of the person is in it, free = only what every account has.
  - volajú ju: views.BackupView.get
- [**fresh**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/backups.py#L77): Nobody has finished the first login: there is nothing to back up (owner, 0.9.16). The agent looks into the account itself and refuses when something is there; for an hour after that only the way with a backup is offered.
  - volá: models.version_of
  - volajú ju: views.DeleteAccountView.get, views.DeleteAccountView.post
- [**finished**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/backups.py#L85): After the result; the inventory with the accounts has come before it.
  - volá: clean_files, tell, ownpin.forget, persons.forget_key, audit.log
  - volajú ju: api.views.JobView.post
- [**mail_people**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/backups.py#L129): Who gets a mail about a deletion: the one who did it, always (owner, 0.9.16), and the people chosen on the page Mail.
  - volá: accounts.can_view, models.Settings.load
  - volajú ju: tell, guard.tell, views.DeleteAccountView.get, views.BackupView.get
- [**tell**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/backups.py#L137): What was done with an account or its backup; a failure of the mail stops nothing and is in the audit.
  - volá: mail_people, logins.tell_owner, mailer.send, i18n.t, audit.log
  - volajú ju: finished
- [**links**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/backups.py#L169): What the agent found before the deletion: {"stop": reasons why it cannot be deleted, "found": [(title, texts)], "clear": [titles of what was searched and nothing was there], "warn": is there something to look at, "size": kB of the backup}.
  - volá: i18n.t
  - volajú ju: views.DeleteAccountView.get, views.DeleteAccountView.post, views.BackupView.get
- [**_secrets**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/backups.py#L210): (object, field, aad) of everything encrypted in this plugin
  - volá: rootpw._aad, keylines._aad, _aad
  - volajú ju: rekey
- [**rekey**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/backups.py#L228): Everything under an older key is encrypted with the current one. Returns (changed, not possible: the old key is not in the configuration).
  - volá: _secrets, audit.log
  - volajú ju: jobs.Envelopes.run

</details>

<details><summary><b>companies.py</b>, funkcií: 13</summary>

- [**contacts**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/companies.py#L13)
  - volajú ju: views.CompanyView.get
- [**people**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/companies.py#L21): The persons made from the contacts of the group.
  - volajú ju: history, views.CompaniesView.get, views.CompanyView.get
- [**history**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/companies.py#L28): Everything her people did on the servers and everything that happened under her accounts.
  - volá: people
  - volajú ju: views.AuditView.get, views.CompaniesView.get, views.CompanyView.get
- [**last_logins**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/companies.py#L36)
  - volajú ju: views.CompanyView.get
- [**under**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/companies.py#L44): {person: ["Firm / Section / Department", ...]} from the contact groups of NetBox, all levels; a person made from a user is found by the mail. A person who is in no contacts is missing here. Nothing is copied, whoever is moved in the contacts is moved here too.
  - volá: group_paths
  - volajú ju: access.rows
- [**clean_dirs**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/companies.py#L60): Directories, one on a line. ValueError = why not.
  - volá: i18n.t
  - volajú ju: views.CompanyView.post
- [**group_paths**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/companies.py#L77): {pk: "IT / Networks"} of all contact groups
  - volajú ju: under, group_tree, contact_groups, people_tree, caretakers, forms.CaretakerForm.__init__, views.ImportantView.get
- [**group_tree**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/companies.py#L92): [(pk, "· · Networks")] of the contact groups the user may see, in the order and with the dots of NetBox.
  - volá: group_paths
  - volajú ju: people_tree, views.AccessView.get, views.PersonChooseView.get
- [**contact_groups**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/companies.py#L101): "Company / Department", only the groups in the tree.
  - volá: group_paths
  - volajú ju: views.PersonChooseView.get
- [**people_tree**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/companies.py#L110): Contact groups of NetBox with all levels and the contacts under them, as rows of one table; who is a person already has it there. At the end the persons and contacts without a group. Returns (rows, too many contacts).
  - volá: group_paths, group_tree, i18n.t
  - volajú ju: views.AccessView.get
- [**caretakers**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/companies.py#L159): {(server, account): {"pks", "groups": ["Firm / Department"], "main": person or None, "works": [...], "others": [...]}}, everybody who is in the chosen contact groups or under them (owner, 0.9.54). Whoever joins or leaves the department in the contacts of NetBox does it here too; nobody without a department is here.
  - volá: group_paths
  - volajú ju: access.everybody, views.CaretakersView.care, views.ImportantView.get, views.OpsView.rows, views.CompanyView.get
- [**care_people**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/companies.py#L201): All of them by the name.
  - volajú ju: views.CaretakersView.people, views.CaretakersView.post, views.ImportantView.get
- [**care_text**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/companies.py#L206): One line for the audit.
  - volá: i18n.t
  - volajú ju: views.CaretakersView.post

</details>

<details><summary><b>envelope.py</b>, funkcií: 12</summary>

- [**state**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/envelope.py#L20): "" = no envelope, ok, or what is wrong: new, left, seen, year.
  - volá: left
  - volajú ju: access.root, remind, templatetags.linux_agent.envelope_bad, views.EnvelopeView.get, views.EnvelopeView.post, views.EnvelopeMineView.get
- [**left**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/envelope.py#L27): Names of people who saw this very password and may not see it any more (taken from the list or the group, account ended).
  - volá: rootpw.chosen
  - volajú ju: state, text
- [**text**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/envelope.py#L36)
  - volá: left, i18n.t
  - volajú ju: access.root, remind, views.EnvelopeView.get, views.EnvelopeView.post, views.EnvelopeMineView.get
- [**people**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/envelope.py#L44): Only who was chosen and still has access to the plugin.
  - volá: accounts.can_view
  - volajú ju: tell, made, seen, remind, views.EnvelopeView.get
- [**tell**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/envelope.py#L49): An information for the chosen people of one server. Returns the problem or "".
  - volá: people, mailer.send, audit.log
  - volajú ju: viewers, made, stored, seen
- [**viewers**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/envelope.py#L60): The list of who may see it changed: never quietly, an administrator can add also herself.
  - volá: tell, i18n.t
  - volajú ju: views.EnvelopeView.post
- [**made**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/envelope.py#L69): At once when somebody makes a new one. Returns the problem or "".
  - volá: tell, i18n.t, people
  - volajú ju: views.EnvelopeView.post
- [**stored**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/envelope.py#L80): The end: printed and in the safe, no more reminders. Returns the problem or "".
  - volá: tell, i18n.stamp, i18n.t, models.Settings.load
  - volajú ju: views.EnvelopeView.post
- [**seen**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/envelope.py#L90): At once when somebody looked.
  - volá: people, tell, i18n.t
  - volajú ju: views.RootPasswordShowView.get
- [**remind**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/envelope.py#L102): Every hour (jobs.py): one mail for everybody with all her servers, as often as it is set.
  - volá: state, people, mailer.send, models.Settings.load, i18n.t, audit.log, text
  - volajú ju: jobs.Envelopes.run
- [**password**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/envelope.py#L124): For the paper; only when the server has confirmed it.
  - volá: rootpw._aad
  - volajú ju: views.EnvelopeView.get
- [**qr**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/envelope.py#L131): Plain text, a USB scanner types it like a keyboard. Made here, nothing goes out.
  - volajú ju: views.EnvelopeView.get, views.RootPasswordShowView.get

</details>

<details><summary><b>events.py</b>, funkcií: 4</summary>

- [**watch**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/events.py#L18): What the agent has to look at; an agent collects nothing without it.
  - volajú ju: api.views.CheckinView.post
- [**_time**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/events.py#L24)
  - volá: services._i
  - volajú ju: save_events
- [**save_events**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/events.py#L33): People: every login and command. Services, unknown accounts and refused logins repeat all day: one row with a count for an hour.
  - volá: services._s, services._dicts, _time, services.clean_ip, i18n.t, services._i, logins.state
  - volajú ju: api.views.EventsView.post
- [**save_programs**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/events.py#L76)
  - volá: services._s, services._i, services._dicts
  - volajú ju: api.views.EventsView.post

</details>

<details><summary><b>forms.py</b>, funkcií: 72</summary>

- [**ServerForm.__init__**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/forms.py#L30)
  - volá: i18n.t, logins.used, accounts.can_manage
  - volajú ju: views.ServerEditView.get, views.ServerEditView.post
- [**ServerForm.clean_cover**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/forms.py#L53)
  - volá: logins.clean_cover
- [**ServerForm.clean**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/forms.py#L62)
  - volá: i18n.t
- [**SettingsForm.__init__**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/forms.py#L77)
  - volá: i18n.t, models.notice_text, accounts.can_manage, accounts.pin_installed
  - volajú ju: views.SettingsView.get, views.SettingsView.post
- [**SettingsForm.clean**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/forms.py#L128)
  - volá: i18n.t
- [**mirrors**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/forms.py#L139): {country: {"debian": [...], "ubuntu": [...]}} from the official lists (tools/mirrors.py)
  - volajú ju: BaseEquipmentForm.__init__, views.BaseEquipmentView.get
- [**mirror_url**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/forms.py#L144)
  - volá: i18n.t
  - volajú ju: BaseOwnForm.clean_mirror, BaseEquipmentForm._mirror
- [**package_names**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/forms.py#L151)
  - volá: i18n.t
  - volajú ju: only_here, BaseOwnForm.clean_packages, BaseOwnForm.clean_skip, BaseEquipmentForm.clean_base_packages, SourceForm.clean_packages
- [**Pick.__init__**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/forms.py#L163)
  - volajú ju: BaseOwnForm.__init__, BaseEquipmentForm.__init__
- [**Pick.value_from_datadict**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/forms.py#L167)
- [**Pick.format_value**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/forms.py#L170)
  - volá: i18n.t
- [**both**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/forms.py#L179): The same name cannot be installed and uninstalled.
  - volá: i18n.t
  - volajú ju: BaseOwnForm.clean, BaseEquipmentForm.clean
- [**only_here**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/forms.py#L186): Only what really is on the servers can be uninstalled (owner, 0.9.76); what was saved before may stay.
  - volá: package_names, i18n.t
  - volajú ju: BaseOwnForm.clean_remove, BaseEquipmentForm.clean_base_remove
- [**time_server**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/forms.py#L194)
  - volá: i18n.t
  - volajú ju: BaseOwnForm.clean_time, BaseEquipmentForm.clean_base_time
- [**BaseOwnForm.__init__**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/forms.py#L209)
  - volá: BaseOwnForm._skip, Pick.__init__, i18n.t
  - volajú ju: views.BaseEquipmentView.get, views.BaseEquipmentView.post
- [**BaseOwnForm._skip**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/forms.py#L227)
  - volajú ju: BaseOwnForm.__init__
- [**BaseOwnForm.clean_packages**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/forms.py#L232)
  - volá: package_names
- [**BaseOwnForm.clean_remove**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/forms.py#L235)
  - volá: only_here
- [**BaseOwnForm.clean_skip**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/forms.py#L238)
  - volá: package_names
- [**BaseOwnForm.clean_time**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/forms.py#L241)
  - volá: time_server
- [**BaseOwnForm.clean_mirror**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/forms.py#L244)
  - volá: mirror_url
- [**BaseOwnForm.clean**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/forms.py#L247)
  - volá: both
- [**BaseOwnForm.own**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/forms.py#L252): For Server.base_own, {} = nothing is different.
- [**BaseEquipmentForm.__init__**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/forms.py#L270)
  - volá: mirrors, i18n.t, Pick.__init__
  - volajú ju: views.BaseEquipmentView.get, views.BaseEquipmentView.post
- [**BaseEquipmentForm._mirror**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/forms.py#L294)
  - volá: mirror_url
  - volajú ju: BaseEquipmentForm.clean_base_debian, BaseEquipmentForm.clean_base_ubuntu
- [**BaseEquipmentForm.clean_base_debian**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/forms.py#L297)
  - volá: BaseEquipmentForm._mirror
- [**BaseEquipmentForm.clean_base_ubuntu**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/forms.py#L300)
  - volá: BaseEquipmentForm._mirror
- [**BaseEquipmentForm.clean_base_packages**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/forms.py#L303)
  - volá: package_names
- [**BaseEquipmentForm.clean_base_remove**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/forms.py#L306)
  - volá: only_here
- [**BaseEquipmentForm.clean**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/forms.py#L309)
  - volá: both
- [**BaseEquipmentForm.clean_base_time**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/forms.py#L314)
  - volá: time_server
- [**CronForm.__init__**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/forms.py#L331): only = opened at one server: it is for that server and no other is offered (owner, 0.9.67).
  - volá: i18n.t
  - volajú ju: views.CronEntryView.get, views.CronEntryView.post
- [**CronForm.clean_name**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/forms.py#L359)
  - volá: i18n.t
- [**CronForm.clean_user**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/forms.py#L369)
  - volá: i18n.t
- [**CronForm.clean_command**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/forms.py#L375)
  - volá: i18n.t
- [**CronForm.clean**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/forms.py#L385)
  - volá: cron_when_ok, i18n.t
- [**cron_when_ok**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/forms.py#L407): The same rule as in the agent.
  - volajú ju: CronForm.clean
- [**SourceForm.__init__**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/forms.py#L424)
  - volá: i18n.t
  - volajú ju: views.SourceView.get, views.SourceView.post
- [**SourceForm._re**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/forms.py#L438)
  - volá: i18n.t
  - volajú ju: SourceForm.clean_name, SourceForm.clean_url, SourceForm.clean_suite, SourceForm.clean_components
- [**SourceForm.clean_name**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/forms.py#L444)
  - volá: SourceForm._re
- [**SourceForm.clean_url**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/forms.py#L447)
  - volá: SourceForm._re
- [**SourceForm.clean_suite**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/forms.py#L451)
  - volá: SourceForm._re
- [**SourceForm.clean_components**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/forms.py#L454)
  - volá: SourceForm._re
- [**SourceForm.clean_packages**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/forms.py#L457)
  - volá: package_names
- [**SourceForm.clean_key**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/forms.py#L460)
  - volá: pgp.clean, pgp.download
- [**SourceForm.clean**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/forms.py#L469)
  - volá: i18n.t
- [**PersonForm.__init__**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/forms.py#L483)
  - volá: i18n.t, access.unused
  - volajú ju: views.AccessView.login, views.PersonAddView.get, views.PersonAddView.post, views.PersonFormView.make
- [**PersonForm.clean_login**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/forms.py#L505)
  - volá: persons.base_login, persons.bad_login, i18n.t, access.unused
- [**PersonForm.clean_email**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/forms.py#L524)
  - volá: check_email
- [**PersonForm.clean**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/forms.py#L527)
  - volá: persons.mail_login, i18n.t
- [**check_email**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/forms.py#L536)
  - volá: persons.shared_mailbox, i18n.t
  - volajú ju: PersonForm.clean_email, PersonMailForm.clean_email
- [**PersonMailForm.__init__**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/forms.py#L551)
  - volá: i18n.t
  - volajú ju: views.PersonFormView.make
- [**PersonMailForm.clean_email**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/forms.py#L558)
  - volá: check_email, i18n.t
- [**PersonKeyForm.__init__**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/forms.py#L568)
  - volá: i18n.t
  - volajú ju: views.PersonFormView.make
- [**HoursForm.__init__**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/forms.py#L583)
  - volá: i18n.t
  - volajú ju: views.AccessView.get, views.AccessView.hours
- [**CalendarForm.__init__**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/forms.py#L600)
  - volá: i18n.t, times.countries
  - volajú ju: views.CalendarView.get, views.CalendarView.post
- [**CalendarForm.clean_days**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/forms.py#L612)
- [**CalendarForm.clean_zone**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/forms.py#L615)
  - volá: i18n.t
- [**CalendarForm.clean_country**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/forms.py#L621)
  - volá: times.holidays_known, i18n.t
- [**CalendarForm.clean**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/forms.py#L628)
  - volá: i18n.t
- [**OwnerForm.__init__**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/forms.py#L646)
  - volá: i18n.t
  - volajú ju: views.OwnerView.get, views.OwnerView.post, views.OwnerView.key
- [**RootPasswordForm.__init__**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/forms.py#L659)
  - volá: i18n.t, accounts.can_view
  - volajú ju: views.EnvelopeView.get, views.EnvelopeView.post
- [**mail_people**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/forms.py#L674): Users of NetBox with access to the plugin and with a mail: a supplier is never offered.
  - volá: accounts.can_view
  - volajú ju: EnvelopeForm.__init__, MailForm.__init__
- [**EnvelopeForm.__init__**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/forms.py#L689)
  - volá: mail_people, i18n.t
  - volajú ju: views.EnvelopeView.get, views.EnvelopeView.post
- [**MailForm.__init__**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/forms.py#L704)
  - volá: i18n.t, mail_people
  - volajú ju: views.MailView.get, views.MailView.post
- [**MailForm.clean**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/forms.py#L722)
  - volá: i18n.t
- [**MailForm.save**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/forms.py#L731)
  - volá: mailer.encrypt
- [**CaretakerForm.__init__**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/forms.py#L743)
  - volá: companies.group_paths
  - volajú ju: views.CaretakersView.get, views.CaretakersView.post
- [**PersonTextsForm.__init__**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/forms.py#L758)
  - volá: persons.pin_text, persons.key_text, i18n.t
  - volajú ju: views.PersonTextsView.get, views.PersonTextsView.post
- [**PersonTextsForm.clean_pin_text**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/forms.py#L769)
  - volá: PersonTextsForm.standard, persons.pin_text, i18n.t
- [**PersonTextsForm.clean_key_text**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/forms.py#L775)
  - volá: PersonTextsForm.standard, persons.key_text
- [**PersonTextsForm.standard**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/forms.py#L779): An unchanged text is not stored, so it follows the plugin and the language.
  - volajú ju: PersonTextsForm.clean_pin_text, PersonTextsForm.clean_key_text

</details>

<details><summary><b>guard.py</b>, funkcií: 3</summary>

- [**given**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/guard.py#L14): This agent went to the server from here.
  - volajú ju: api.views.SelfView.post, check
- [**check**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/guard.py#L21): At every contact.
  - volá: audit.log, services._s, given, services._strs, services._i, i18n.t, tell, models.version_of, agent_file.agent_script
  - volajú ju: api.views.CheckinView.post
- [**tell**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/guard.py#L49)
  - volá: i18n.t, backups.mail_people, mailer.send, audit.log, i18n.stamp
  - volajú ju: check

</details>

<details><summary><b>i18n.py</b>, funkcií: 6</summary>

- [**chosen**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/i18n.py#L4): (language, time format). Asked once for a page that is only shown: a page has thousands of words and each of them was a query (0.9.43).
  - volá: models.Settings.load
  - volajú ju: t, clock, date
- [**t**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/i18n.py#L20)
  - volá: chosen
  - volajú ju: access.root, access.why_new, access.choices, accounts.confirm, accounts.clean_key, agent_file._get, agent_file.fetch_latest, api.views.JobView.kernel, backups.good_dir, backups.tell, backups.links, companies.clean_dirs, companies.people_tree, companies.care_text, envelope.text, envelope.viewers, envelope.made, envelope.stored, envelope.seen, envelope.remind, events.save_events, forms.ServerForm.__init__, forms.ServerForm.clean, forms.SettingsForm.__init__, forms.SettingsForm.clean, forms.mirror_url, forms.package_names, forms.Pick.format_value, forms.both, forms.only_here, forms.time_server, forms.BaseOwnForm.__init__, forms.BaseEquipmentForm.__init__, forms.CronForm.__init__, forms.CronForm.clean_name, forms.CronForm.clean_user, forms.CronForm.clean_command, forms.CronForm.clean, forms.SourceForm.__init__, forms.SourceForm._re, forms.SourceForm.clean, forms.PersonForm.__init__, forms.PersonForm.clean_login, forms.PersonForm.clean, forms.check_email, forms.PersonMailForm.__init__, forms.PersonMailForm.clean_email, forms.PersonKeyForm.__init__, forms.HoursForm.__init__, forms.CalendarForm.__init__, forms.CalendarForm.clean_zone, forms.CalendarForm.clean_country, forms.CalendarForm.clean, forms.OwnerForm.__init__, forms.RootPasswordForm.__init__, forms.EnvelopeForm.__init__, forms.MailForm.__init__, forms.MailForm.clean, forms.PersonTextsForm.__init__, forms.PersonTextsForm.clean_pin_text, guard.check, guard.tell, t_lazy, keylines.nobody, keylines.offer, logins.clean_cover, logins.cover, logins.why_not, logins.tell_owner, logins.tell, mailer.take_over, mailer.problem, mailer.deliver, models.Job.changes, offers.find, ops.changes, ops.findings, ops.why_no_fix, ops.why_no_prog, ops.why_no_who, ops.chosen, ops.note, ops.why_no_rights, ops.rights_chosen, ops.rights_note, ops.bad_name, ops.rows, ops.why_not, ownpin.exchange, ownpin.told, ownpin.no_window, ownpin.reset, persons.pin_text, persons.winscp_steps, persons.key_text, persons.reset_text, persons.pin_mail, persons.send_reset, persons.warnings, persons.send_key, persons.send_guide, persons.send_new_key, persons.check_first_half, persons.set_own_key, persons.reopen, pgp.clean, pgp.download, rootpw.ready, rootpw.change_after_restore, templatetags.linux_agent.t, templatetags.linux_agent.plugin_version, templatetags.linux_agent.ago, templatetags.linux_agent.online, templatetags.linux_agent.level, templatetags.linux_agent.password, templatetags.linux_agent.kind, templatetags.linux_agent.action, templatetags.linux_agent.status, templatetags.linux_agent.code_state, templatetags.linux_agent.event, templatetags.linux_agent.strength, templatetags.linux_agent.person_state, templatetags.linux_agent.owner, templatetags.linux_agent.who, templatetags.linux_agent._cron_days, templatetags.linux_agent.cron_when, templatetags.linux_agent.cron_problem, templatetags.linux_agent.cron_why, times.months, times.params, times.why_not, views.PluginView.gated, views.ServersView.post, views.queue, views.ServerEditView.page, views.ServerDeleteView.post, views.ServerApproveView.post, views.ServerTokenView.post, views.RunView.post, views.LiveView.row, views.AccountBase.dispatch, views.AccountSwitchView.post, views.AccountView.post, views.DeleteAccountView.get, views.DeleteAccountView.post, views.OpsView.post, views.ProgramAddView.post, views.ProgramWhoView.post, views.RootSshView.post, views.EnvelopeView.get, views.EnvelopeView.post, views.RootPasswordShowView.get, views.RightsView.post, views.AccessView.get, views.AccessView.post, views.AccessView.many, views.AccessView.login, views.AccessView.make, views.AccessView.change, views.AccessView.hours, views.CalendarView.get, views.CalendarView.post, views.CalendarView.longer, views.CalendarView.days, views.PersonAddView.post, views.PersonAddView.page, views.tell, views.PersonView.post, views.PersonView.restart, views.PersonView.guide, views.PersonView.replace_key, views.PersonView.new_key, views.PersonView.end, views.PersonFormView.post, views.PersonFormView.page, views.PersonTextsView.post, views.PersonTextsView.page, views.OwnerView.post, views.OwnerView.key, views.OwnerView.page, views.CompanyView.post, views.BaseEquipmentView.here, views.BaseEquipmentView.post, views.CronView.drop, views.CronView.post, views.CronEntryView.post, views.SourceView.post, views.note_text, views.JobCancelView.post, views.AgentFetchView.post, views.MailView.post, views.SettingsView.post, views.SettingsView.page
- [**t_lazy**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/i18n.py#L24)
  - volá: t
  - volajú ju: accounts.register_area, navigation._item
- [**clock**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/i18n.py#L30): 14:30, or 2:30 PM when the plugin settings say USA.
  - volá: chosen
  - volajú ju: stamp, times.rule, times.status, times.months, views.CalendarView.longer, views.CalendarView.days
- [**date**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/i18n.py#L36)
  - volá: chosen
  - volajú ju: stamp, templatetags.linux_agent.day, times.rule, times.status, views.CalendarView.longer, views.CalendarView.days
- [**stamp**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/i18n.py#L41): Date and time in the time zone of NetBox.
  - volá: date, clock
  - volajú ju: envelope.stored, guard.tell, restored.audit_date, templatetags.linux_agent.dt, templatetags.linux_agent.dts, views.ServerApproveView.post

</details>

<details><summary><b>jobs.py</b>, funkcií: 2</summary>

- [**Envelopes.run**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/jobs.py#L11)
  - volá: backups.rekey, envelope.remind, times.renew, models.Server.forget_waiting
- [**Cleanup.run**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/jobs.py#L30)
  - volá: persons.cleanup

</details>

<details><summary><b>keyfiles.py</b>, funkcií: 4</summary>

- [**_s**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/keyfiles.py#L11)
  - volajú ju: ppk, new_key
- [**_lines**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/keyfiles.py#L15)
  - volajú ju: ppk
- [**ppk**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/keyfiles.py#L21)
  - volá: _s, _lines
  - volajú ju: new_key
- [**new_key**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/keyfiles.py#L30): (public key, .ppk file, OpenSSH file). comment: letters, digits and _.- only
  - volá: ppk, _s
  - volajú ju: persons.send_pin, persons.replace_key

</details>

<details><summary><b>keylines.py</b>, funkcií: 8</summary>

- [**_crypto**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/keylines.py#L8)
  - volajú ju: remember, line
- [**_aad**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/keylines.py#L16)
  - volajú ju: backups._secrets, remember, line
- [**_fps**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/keylines.py#L20)
  - volajú ju: remember, offer
- [**remember**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/keylines.py#L24): After an inventory. raw = users as the agent sent them, with the keys.
  - volá: _crypto, _fps, accounts.clean_key, accounts.key_info, _aad
  - volajú ju: api.views.InventoryView.post
- [**line**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/keylines.py#L43): The key, or "" when NetBox does not have it.
  - volá: _crypto, accounts.clean_key, _aad
  - volajú ju: params
- [**params**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/keylines.py#L52): What the agent gets: the key goes in only now.
  - volá: backups.params, line
  - volajú ju: api.views.CheckinView.post
- [**nobody**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/keylines.py#L61): A key can appear on a server by itself, so it is not offered anywhere else before a person is behind it.
  - volá: i18n.t
  - volajú ju: offer
- [**offer**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/keylines.py#L66): Keys to choose from. why = the reason why this one cannot be chosen.
  - volá: accounts.all_keys, _fps, nobody, i18n.t
  - volajú ju: views.AccountView.get, views.AccountView.post

</details>

<details><summary><b>logins.py</b>, funkcií: 16</summary>

- [**clean_cover**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/logins.py#L22): The word in the phone and in the question of the server. Who finds the phone must not learn which server it is.
  - volá: i18n.t
  - volajú ju: forms.ServerForm.clean_cover, cover
- [**cover**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/logins.py#L36): The cover name, a random one the first time.
  - volá: clean_cover, i18n.t
  - volajú ju: settings, views.AccessView.make
- [**why_not**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/logins.py#L53): "" or why the login with a code cannot be set up there now.
  - volá: models.version_of, i18n.t
  - volajú ju: access.rows, access.why_new, views.AccessView.change
- [**settings**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/logins.py#L69)
  - volá: cover
  - volajú ju: params, views.AccessView.hours
- [**params**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/logins.py#L73)
  - volá: settings
  - volajú ju: views.AccessView.make, views.AccessView.change, views.PersonView.restart, views.PersonView.replace_key, views.PersonView.new_key
- [**state**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/logins.py#L77)
  - volajú ju: access.unused, events.save_events, places, views.CalendarView.post
- [**with_pin**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/logins.py#L81): The state with the PIN as NetBox knows it, at once; the list from the server is up to some minutes old (owner, 0.9.43).
  - volajú ju: access.rows, places
- [**places**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/logins.py#L86): [(account, its state on the server)] of the accounts the person logs in to.
  - volá: with_pin, state
  - volajú ju: restartable, views.PersonView.get, views.PersonView.new_key, views.PersonView.allow
- [**restartable**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/logins.py#L91): The accounts "Reset konta" works with: her own login with a code; an own key is not made here.
  - volá: places
  - volajú ju: access.rows, views.PersonView.get, views.PersonView.restart, views.PersonView.replace_key
- [**used**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/logins.py#L96)
  - volajú ju: forms.ServerForm.__init__, views.AccessView.hours
- [**pin_params**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/logins.py#L101): The first login is allowed. The server asks for the PIN once, the agent gets only its slow hash; it is wiped from the job when the job ends.
  - volajú ju: views.PersonView.allow
- [**finished**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/logins.py#L108)
  - volajú ju: api.views.JobView.post
- [**changed**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/logins.py#L114): What the agent reported: the code was switched on, somebody tries wrong codes, somebody changed the protection by hand.
  - volá: tell, models.Settings.load
  - volajú ju: api.views.InventoryView.post
- [**told_owner**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/logins.py#L129): (sk, en, may the human log in with it after that) of an action the owner of the account learns about, or None. What sends its own mail (a reset, a new account, a key) is not here.
  - volajú ju: tell_owner
- [**tell_owner**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/logins.py#L146): The human learns what the administrator did with the account or the key (owner, 0.9.16, 0.9.26); only the cover name of the server. told = addresses that have just got a mail about the same.
  - volá: told_owner, i18n.t, mailer.send, models.Settings.load, audit.log
  - volajú ju: api.views.JobView.post, backups.tell
- [**tell**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/logins.py#L172)
  - volá: audit.log, models.Settings.load, i18n.t, accounts.can_view, mailer.send
  - volajú ju: changed

</details>

<details><summary><b>mailer.py</b>, funkcií: 7</summary>

- [**pin_mail**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/mailer.py#L21): The mail settings of NetBox_UserPIN in our names; {} = not set there. The password is still encrypted for UserPIN.
  - volajú ju: current, take_over, views.MailView.get
- [**current**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/mailer.py#L33): What is used now: the page Mail of the plugin, otherwise NetBox_UserPIN.
  - volá: models.Settings.load, pin_mail
  - volajú ju: problem, deliver, views.MailView.get
- [**encrypt**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/mailer.py#L41)
  - volajú ju: forms.MailForm.save, take_over
- [**take_over**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/mailer.py#L48): Copy the settings of NetBox_UserPIN, the password too (encrypted again for us). Returns why not.
  - volá: pin_mail, i18n.t, encrypt
  - volajú ju: views.MailView.post
- [**problem**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/mailer.py#L67): Why a PIN or a key cannot be mailed ("" = it can).
  - volá: current, i18n.t
  - volajú ju: access.choices, deliver, views.AccessView.post, views.AccessView.make, views.PersonsView.get, views.PersonView.get, views.PersonView.restart, views.PersonView.replace_key, views.MailView.get
- [**send**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/mailer.py#L79): attachments = [(file name, text)]. Raises MailError with a text for the administrator. What went out is in the audit (owner, 0.9.43): to whom and the subject, never the text. server, person = whose audit it belongs to.
  - volá: deliver, audit.log
  - volajú ju: backups.tell, envelope.tell, envelope.remind, guard.tell, logins.tell_owner, logins.tell, ownpin.told, ownpin.no_window, ownpin.reset, persons.send_reset, persons.send_pin, persons.send_key, persons.send_guide, persons.send_new_key, persons.tell_admins, views.MailView.post
- [**deliver**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/mailer.py#L90)
  - volá: problem, current, i18n.t
  - volajú ju: send

</details>

<details><summary><b>management/commands/linux_agent_update.py</b>, funkcií: 1</summary>

- [**Command.handle**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/management/commands/linux_agent_update.py#L11)
  - volá: version.requirements_write, version.requirements_line

</details>

<details><summary><b>models.py</b>, funkcií: 64</summary>

- [**version_of**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/models.py#L22)
  - volajú ju: accounts.may_delete, backups.fresh, guard.check, logins.why_not, ops.why_no_fix, ops.why_no_prog, ops.why_no_who, ops.why_no_rights, ops.old_agent, rootpw.ready, times.why_not, views.AccessView.get, views.CompanyView.get, views.BaseEquipmentView.get, views.BaseEquipmentView.post, views.CronView.row, views.CronView.check, views.CronView.post, views.SourceView.get, views.SourceView.post
- [**hash_key**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/models.py#L26)
  - volajú ju: api.views.EnrollView.post, Server.for_key
- [**version_key**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/models.py#L30)
  - volajú ju: agent_file.fetch_latest, Settings.agent_available, Server.agent_old, Server.agent_can_all, views.InstallView.get
- [**notice_text**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/models.py#L34): The first line is the title, the agent draws the frame. Without diacritics: a console may not have the letters.
  - volajú ju: forms.SettingsForm.__init__, Settings.notice
- [**Settings.load**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/models.py#L88)
  - volajú ju: accounts.pin_on, accounts.switched_on, accounts.register_area, agent_file.agent_script, agent_file.fetch_latest, api.views.CheckinView.post, backups.mail_people, envelope.stored, envelope.remind, i18n.chosen, logins.changed, logins.tell_owner, logins.tell, mailer.current, Server.agent_available, Server.online, ownpin.exchange, ownpin.told, ownpin.no_window, ownpin.reset, persons.pin_mail, persons.fill, persons.send_key, persons.tell_admins, persons.cleanup, persons.candidates, templatetags.linux_agent.people_from, times.countries, times.default_zone, times.new, times.rule, times.payload, views.ServersView.get, views.InstallView.get, views.LiveView.state, views.LiveView.row, views.DeleteAccountView.get, views.AccessView.get, views.PersonView.get, views.PersonFormView.post, views.PersonTextsView.get, views.PersonTextsView.post, views.BaseEquipmentView.get, views.BaseEquipmentView.post, views.MailView.get, views.MailView.post, views.SettingsView.get, views.SettingsView.post
- [**Settings.notice**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/models.py#L91): What people read after they log in to this server, "" = nothing.
  - volá: notice_text
- [**Settings.base_params**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/models.py#L97)
- [**Settings.agent_available**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/models.py#L103): Version of the agent offered to the servers.
  - volá: version.bundled_agent, version_key
- [**Server.__str__**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/models.py#L172)
- [**Server.get_absolute_url**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/models.py#L175)
- [**Server.new_token**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/models.py#L178): A new token waits until the agent downloads it and uses it; then only its hash stays.
- [**Server.next_token**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/models.py#L184): The waiting token. In the database is only a random number (next_key), without SECRET_KEY of this NetBox nobody can make the token of it.
- [**Server.forget_waiting**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/models.py#L191): Whoever asked for approval and has been silent for a day, asks again when it comes back.
  - volajú ju: api.views.EnrollView.post, jobs.Envelopes.run
- [**Server.cron_entries_here**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/models.py#L195): The common and the own lines of cron of this server.
  - volajú ju: Server.cron_want
- [**Server.cron_want**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/models.py#L199): The cron of this server by NetBox (CronEntry).
  - volá: Server.cron_entries_here
- [**Server.cron_ours**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/models.py#L205): Something from NetBox is in its cron.
- [**Server.base_want**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/models.py#L209): The wish for this server: the common one and what is different here (owner, 0.9.62). The own one is stronger.
- [**Server.free_name**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/models.py#L227)
  - volajú ju: api.views.EnrollView.post
- [**Server.same_host**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/models.py#L234): For a waiting server: an approved one with the same host name (the server was reinstalled).
- [**Server.for_key**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/models.py#L240): Server of a token. The first use of a new token makes it the only valid one and wipes it from the database.
  - volá: hash_key
  - volajú ju: api.views.AgentView.dispatch, api.views.EnrollView.post
- [**Server.n_held**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/models.py#L253)
- [**Server.held_names**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/models.py#L257)
- [**Server.agent_available**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/models.py#L261)
  - volá: Settings.load
  - volajú ju: Server.agent_old
- [**Server.rebooting**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/models.py#L265)
- [**Server.agent_old**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/models.py#L269)
  - volá: version_key, Server.agent_available
- [**Server.agent_can_all**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/models.py#L273): Knows dist-upgrade and reboot.
  - volá: version_key
- [**Server.no_update_check**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/models.py#L278): Half a year passed: is it still true?
- [**Server.alarm_at**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/models.py#L283)
- [**Server.online**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/models.py#L287)
  - volá: Settings.load
- [**Server.admins**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/models.py#L292)
- [**Server.people**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/models.py#L296)
- [**Server.active_job**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/models.py#L300)
- [**Package.__str__**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/models.py#L319)
- [**Job.__str__**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/models.py#L351)
- [**Job.detail**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/models.py#L355)
  - volá: Job.changes
- [**Job.changes**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/models.py#L370): The basic equipment: only what really changes, never the whole wish (owner, 0.9.72).
  - volá: views.note_text, i18n.t
  - volajú ju: Job.detail
- [**Job.found**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/models.py#L395): A check whose result is already told in words, the text of the agent would only repeat it.
- [**Job.seen_by**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/models.py#L400): Who may not manage accounts does not see these jobs either.
  - volá: accounts.can_manage
  - volajú ju: views.ServerView.get, views.LiveView.get, views.JobsView.get, views.JobView.get, views.JobCancelView.post
- [**AuditEvent.__str__**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/models.py#L430)
- [**Person.__str__**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/models.py#L471)
- [**Person.get_absolute_url**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/models.py#L474)
- [**Person.login_fixed**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/models.py#L478): An account with this name is on a server, or somebody has already logged in with it: the name stays for ever.
- [**Person.login_shown**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/models.py#L485): For the field: nothing offered that may not be used, like admin.
  - volá: Person.base, persons.bad_login
- [**Person.base**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/models.py#L492): The login without -la / -lu.
  - volá: persons.base_login
  - volajú ju: Person.login_shown, Person.key_name
- [**Person.twins**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/models.py#L499): The other login of the same human.
- [**Person.key_name**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/models.py#L504): The end of the public key: whose it is and what the account may. mail_AB123456-la, or only mail_LA when the login was made from the mail address.
  - volá: Person.base, persons.mail_logins
  - volajú ju: Person.key_line
- [**Person.key_line**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/models.py#L515): The public key as it is written to a server.
  - volá: Person.key_name
- [**Person.key_servers**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/models.py#L520): Names of the servers where the key from NetBox is in use: an own account there, one just being made, or the key at any account but root. Empty = the key belongs to nothing alive, the next account gets a new PIN and key (owner, 0.9.13).
  - volá: Person.fp
- [**Person.pin_valid**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/models.py#L531)
  - volajú ju: Person.state
- [**Person.pin_until**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/models.py#L535)
  - volajú ju: Person.can_send_key
- [**Person.can_send_key**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/models.py#L539)
  - volá: Person.pin_until
- [**Person.fp**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/models.py#L543)
  - volá: accounts.key_info
  - volajú ju: Person.key_servers
- [**Person.state**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/models.py#L549)
  - volá: Person.pin_valid
- [**Company.__str__**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/models.py#L630)
- [**Company.get_absolute_url**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/models.py#L633)
- [**Source.__str__**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/models.py#L665)
- [**Source.get_absolute_url**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/models.py#L668)
- [**Source.params**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/models.py#L672)
- [**CronEntry.__str__**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/models.py#L692)
- [**CronEntry.get_absolute_url**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/models.py#L695)
- [**CronEntry.program**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/models.py#L699): What it starts, for a script the script: the same as cron_same_program in the agent.
  - volajú ju: CronEntry.collides
- [**CronEntry.collides**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/models.py#L705): The same name, or the same program when the common one replaces others.
  - volá: CronEntry.program
- [**CronEntry.beaten**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/models.py#L709): The own lines of servers this common one takes the place of.
- [**RootPassword.__str__**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/models.py#L757)

</details>

<details><summary><b>navigation.py</b>, funkcií: 1</summary>

- [**_item**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/navigation.py#L6)
  - volá: i18n.t_lazy

</details>

<details><summary><b>offers.py</b>, funkcií: 6</summary>

- [**save**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/offers.py#L17): True = the whole list is needed, nobody has sent this one yet.
  - volajú ju: api.views.OffersView.post
- [**_text**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/offers.py#L32)
  - volajú ju: package, find
- [**_inside**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/offers.py#L37): {program: packages it may be in}, the same table as the agent has.
  - volajú ju: package, find
- [**known**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/offers.py#L43): {name of the server: digest} of those that said it
  - volajú ju: find, views.BaseEquipmentView.get
- [**package**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/offers.py#L48): The package of this server with that program, "" = its list has none: a name that does not exist is never shown.
  - volá: _text, _inside
  - volajú ju: templatetags.linux_agent.package
- [**find**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/offers.py#L54): [{value, text}] of what can be installed there; by the name or by what it does. All the words have to be there.
  - volá: known, i18n.t, _text, _inside
  - volajú ju: views.OffersView.get

</details>

<details><summary><b>ops.py</b>, funkcií: 32</summary>

- [**state**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/ops.py#L27): What must stay as it is.
  - volajú ju: changes, prog_done, freeze, seen
- [**changes**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/ops.py#L34): What is different on the server since the account was frozen (row = Server.frozen[name]), in words.
  - volá: state, i18n.t
  - volajú ju: rows, seen
- [**is_system**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/ops.py#L65): Made by the system or by a package. An agent older than 0.9.51 does not say it, there only accounts without a login count.
  - volajú ju: findings, checked
- [**findings**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/ops.py#L70): [{user, codes, texts}] of the accounts of the system where something does not fit, also the ignored ones.
  - volá: i18n.t, is_system
  - volajú ju: fix_params, open_findings, checked, ignore, seen
- [**fixable**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/ops.py#L97): The agent can repair everything but the number of the account: its files would belong to nobody.
  - volajú ju: fix_params, found
- [**why_no_fix**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/ops.py#L102)
  - volá: i18n.t, models.version_of
  - volajú ju: views.OpsView.get, views.OpsView.post
- [**why_no_prog**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/ops.py#L112)
  - volá: i18n.t, models.version_of
  - volajú ju: why_no_who, why_no_rights, views.OpsView.get, views.OpsView.post, views.ProgramAddView.page, views.ProgramAddView.post
- [**why_no_who**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/ops.py#L122)
  - volá: why_no_prog, models.version_of, i18n.t
  - volajú ju: views.OpsView.get, views.ProgramAddView.page, views.ProgramAddView.post, views.ProgramWhoView.page, views.ProgramWhoView.post
- [**may_enter**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/ops.py#L128): [{login, person, menu}]: ordinary accounts (-lu) of persons with a code on this server.
  - volajú ju: choices, chosen
- [**units**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/ops.py#L135): The services the server has sent, without those nobody may touch from the menu.
  - volajú ju: choices, chosen, rights_chosen
- [**choices**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/ops.py#L140): For the page: everything that can be chosen, now = what is on.
  - volá: units, may_enter
  - volajú ju: views.ProgramAddView.page, views.ProgramWhoView.page, views.RightsView.page
- [**chosen**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/ops.py#L148): ({"people", "restart", "log"}, why not) from the form; only what the page offered.
  - volá: units, i18n.t, may_enter
  - volajú ju: views.ProgramAddView.post, views.ProgramWhoView.post
- [**note**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/ops.py#L159)
  - volá: i18n.t
  - volajú ju: rights_note, views.ProgramAddView.post, views.ProgramWhoView.post
- [**why_no_rights**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/ops.py#L164): "" or why this account cannot get some rights of root through sudo (owner, 0.9.60).
  - volá: why_no_prog, models.version_of, i18n.t
  - volajú ju: views.RightsView.page, views.RightsView.post
- [**rights_chosen**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/ops.py#L175): ({"restart", "log", "update", "reboot"}, why not) from the form; only what the page offered.
  - volá: units, i18n.t
  - volajú ju: views.RightsView.post
- [**rights_note**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/ops.py#L182)
  - volá: note, i18n.t
  - volajú ju: templatetags.linux_agent.rights, views.RightsView.post
- [**bad_name**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/ops.py#L186): "" or why a new account of a program cannot have this name.
  - volá: i18n.t
  - volajú ju: views.ProgramAddView.post
- [**prog_done**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/ops.py#L199): The new account is frozen at once; and what is expected of the login from outside, so a change made by hand on the server is seen. The new data came before the result of the job.
  - volá: audit.log, state
  - volajú ju: api.views.JobView.post
- [**opening**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/ops.py#L224): Asked for in NetBox: from now on it is no foreign change.
  - volajú ju: views.OpsView.post
- [**fix_params**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/ops.py#L231): What the job may repair: what the administrator saw on the page and what is still there. None = nothing.
  - volá: findings, fixable
  - volajú ju: views.OpsView.post
- [**found**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/ops.py#L238): The findings for the page, with what the last repair of each said.
  - volá: open_findings, fixable
  - volajú ju: views.OpsView.get
- [**open_findings**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/ops.py#L249): Ignored is only what was seen when it was ignored; anything new on the account shows the whole account again.
  - volá: findings
  - volajú ju: found, checked, bad
- [**checked**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/ops.py#L254): Every account of the system that was looked at, under the operational accounts (owner, 0.9.55): [{user, state}], state = "", "bad" or "ignored".
  - volá: findings, open_findings, is_system
  - volajú ju: views.OpsView.get
- [**rows**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/ops.py#L260): The frozen accounts of the tab.
  - volá: changes, i18n.t
  - volajú ju: bad, views.OpsView.rows
- [**bad**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/ops.py#L271): The red number at the tab.
  - volá: open_findings, rows
  - volajú ju: templatetags.linux_agent.ops_tab
- [**why_not**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/ops.py#L276): "" or why this account cannot be frozen.
  - volá: i18n.t
  - volajú ju: freeze
- [**freeze**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/ops.py#L290): "" or why not. The caller holds a transaction.
  - volá: audit.log, why_not, state
  - volajú ju: views.CompanyView.post
- [**thaw**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/ops.py#L303): The caller has checked PIN and 2FA.
  - volá: audit.log
- [**left**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/ops.py#L311): The person of this key was ended in NetBox and the key is being paused: that is no foreign change.
  - volajú ju: views.PersonView.end
- [**ignore**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/ops.py#L319)
  - volá: audit.log, findings
- [**seen**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/ops.py#L329): New data from the agent (before = the server with the old ones, locked). Returns the fields to save.
  - volá: findings, audit.log, state, changes
  - volajú ju: api.views.InventoryView.post
- [**old_agent**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/ops.py#L358)
  - volá: models.version_of
  - volajú ju: views.OpsView.get

</details>

<details><summary><b>ownpin.py</b>, funkcií: 9</summary>

- [**on**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/ownpin.py#L22): For now only test servers: what changes the login goes there first.
  - volajú ju: api.views.CheckinView.post, exchange
- [**_number**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/ownpin.py#L27)
  - volajú ju: exchange
- [**exchange**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/ownpin.py#L31): What a server knows and what it should know. The newer one wins, a server only talks about the accounts of persons it really has.
  - volá: on, models.Settings.load, _number, audit.log, _save, _later, no_window, told, i18n.t
  - volajú ju: api.views.CheckinView.post, api.views.PinsView.post
- [**_save**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/ownpin.py#L70)
  - volajú ju: exchange
- [**_later**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/ownpin.py#L82): The person waits at the server for the answer, the mail server may be slow.
  - volajú ju: exchange
- [**told**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/ownpin.py#L93): The first PIN, also after "Reset PIN": where it is typed and how often (owner, 0.9.40). Not at the change of every day. Never the PIN itself.
  - volá: mailer.send, i18n.t, audit.log, models.Settings.load
  - volajú ju: exchange
- [**no_window**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/ownpin.py#L119): She came first with WinSCP or another program that cannot show our window (owner, 0.9.41): the PIN of the day, or the QR code of the first login (phone; there WinSCP does not get in at all).
  - volá: i18n.t, mailer.send, audit.log, models.Settings.load
  - volajú ju: exchange
- [**forget**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/ownpin.py#L144): The servers learn it at the next contact, the person chooses a new one at the next login. Not saved here.
  - volajú ju: backups.finished, reset, persons.end, views.PersonView.restart
- [**reset**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/ownpin.py#L150): Reset PIN: forgotten. The key and the code from the phone stay. Returns why the mail did not go, "" = it did.
  - volá: forget, mailer.send, models.Settings.load, i18n.t, audit.log
  - volajú ju: views.PersonView.post

</details>

<details><summary><b>persons.py</b>, funkcií: 37</summary>

- [**base_login**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/persons.py#L31)
  - volajú ju: forms.PersonForm.clean_login, models.Person.base, mail_login, views.AccessView.login
- [**mail_logins**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/persons.py#L35): Logins from a mail address, Linux takes no @ in a name: jozko@firma.sk -> jozko, and jozko.firma when somebody else has the first one.
  - volajú ju: models.Person.key_name, mail_login
- [**mail_login**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/persons.py#L42): The one of them this person can have, or "".
  - volá: mail_logins, base_login, bad_login
  - volajú ju: forms.PersonForm.clean, views.AccessView.get, views.AccessView.login
- [**bad_login**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/persons.py#L51)
  - volajú ju: access.base_of, forms.PersonForm.clean_login, models.Person.login_shown, mail_login
- [**pin_text**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/persons.py#L55)
  - volá: i18n.t
  - volajú ju: forms.PersonTextsForm.__init__, forms.PersonTextsForm.clean_pin_text, pin_mail
- [**winscp_steps**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/persons.py#L105): In every mail that is about a key (owner, 0.9.44). With a saved password WinSCP would send it instead of the code from the phone.
  - volá: i18n.t
  - volajú ju: fill
- [**key_text**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/persons.py#L119)
  - volá: i18n.t
  - volajú ju: forms.PersonTextsForm.__init__, forms.PersonTextsForm.clean_key_text, send_key
- [**reset_text**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/persons.py#L193): The mail of "Reset konta" (owner, 0.9.22). It goes before the new key: the new file has the same name, so the old one must be deleted first.
  - volá: i18n.t, key_file
  - volajú ju: send_reset
- [**pin_mail**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/persons.py#L237): (subject, text) of the mail with the first half of the activation code. Every reason has its own (owner, 0.9.26): the human must see what happened and what to do. new = a new account (the text may be changed by the administrator), reset = "Reset konta", 2fa = "Reset 2FA", server = one more server, again = the last activation code was not used in time.
  - volá: i18n.t, pin_text, models.Settings.load
  - volajú ju: send_pin
- [**send_reset**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/persons.py#L307)
  - volá: mailer.send, i18n.t, fill, reset_text
  - volajú ju: views.PersonView.restart
- [**key_file**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/persons.py#L312)
  - volajú ju: reset_text, setup_commands, send_key, ppk_commands, send_guide, replace_key, send_new_key
- [**setup_commands**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/persons.py#L316): What the person runs once on Linux / Mac: ssh then finds the key by the login, "ssh -l login IP" is enough. Only ~/.ssh/config of the person, twice does no harm.
  - volá: key_file
  - volajú ju: fill, send_guide
- [**fill**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/persons.py#L324)
  - volá: setup_commands, winscp_steps, models.Settings.load
  - volajú ju: send_reset, send_pin, send_key, send_guide, send_new_key
- [**shared_mailbox**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/persons.py#L330)
  - volajú ju: forms.check_email
- [**warnings**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/persons.py#L334): What changed at the source in NetBox. Nothing is blocked or changed by itself.
  - volá: i18n.t
  - volajú ju: views.PersonsView.get, views.PersonView.get
- [**_purpose**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/persons.py#L354)
  - volajú ju: send_pin, check_first_half
- [**wipe_pin**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/persons.py#L358)
  - volajú ju: check_first_half, change_mail, end
- [**send_pin**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/persons.py#L363): A new PIN for one use (the server asks for it once, before the QR code) and a new key; the first half goes by mail. Without a sent mail nothing changes. keep = the key stays: her own one, a lost phone, another server.
  - volá: pin_mail, mailer.send, keyfiles.new_key, fill, _purpose
  - volajú ju: one_pin, views.AccessView.make, views.PersonView.post, views.PersonView.restart
- [**one_pin**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/persons.py#L384): Every setup of a code needs a PIN. After a reset of 2FA always a new one with its own mail; for one more server not when a PIN that nobody has used yet is on the way (more servers at once, one call).
  - volá: send_pin, audit.log
  - volajú ju: views.AccessView.make, views.AccessView.change
- [**forget_key**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/persons.py#L392): The login has changed, nobody has used the key yet: a new PIN and key with the new name go out. Not saved here; an own key stays.
  - volajú ju: backups.finished, views.AccessView.login, views.AccessView.make, views.PersonFormView.post, views.PersonFormView.wrong_login
- [**send_key**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/persons.py#L399)
  - volá: mailer.send, key_text, fill, i18n.t, models.Settings.load, key_file
  - volajú ju: views.AccessView.make, views.PersonView.post, views.PersonView.restart
- [**ppk_commands**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/persons.py#L416): For the computer of the person: from the Linux file the .ppk. One command joined with &&, so a question of sudo does not swallow the rest of what was pasted.
  - volá: key_file
  - volajú ju: send_guide
- [**send_guide**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/persons.py#L423): She has one of the two files and needs the other one (owner, 0.9.42). There is no key in the mail and nothing changes anywhere.
  - volá: mailer.send, key_file, setup_commands, i18n.t, fill, ppk_commands
  - volajú ju: views.PersonView.guide
- [**replace_key**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/persons.py#L477): "Nový kľúč" (owner, 0.9.42): both files were lost. Only the key changes, the activation code, the code from the phone and the PIN stay. Returns the files; the private key goes straight to the mail and is never stored.
  - volá: keyfiles.new_key, key_file
  - volajú ju: views.PersonView.replace_key
- [**send_new_key**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/persons.py#L488): The last step, the caller rolls everything back when the mail does not go.
  - volá: mailer.send, key_file, i18n.t, fill
  - volajú ju: views.PersonView.replace_key
- [**check_first_half**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/persons.py#L538): (second half, "") when the person read the right first half from the mail, else ("", why). The mail is verified by it.
  - volá: i18n.t, _purpose, wipe_pin
  - volajú ju: views.PersonView.post
- [**second_half**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/persons.py#L557)
  - volajú ju: views.PersonView.second_half
- [**set_own_key**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/persons.py#L563): The person made the pair, NetBox gets only the public key. ValueError = why not.
  - volá: accounts.clean_key, accounts.key_info, accounts.key_strength, i18n.t
  - volajú ju: views.PersonFormView.post
- [**change_mail**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/persons.py#L577): The old PIN and the unsent key end, the new address must be verified. Returns the old address.
  - volá: wipe_pin
  - volajú ju: views.PersonFormView.post
- [**key_places**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/persons.py#L588): [(server, user of the server, key)] where the keys of the person work now; keys of services do not count.
  - volá: accounts.all_keys
  - volajú ju: views.PersonView.get, views.PersonView.replace_key, views.PersonView.end
- [**other_keys**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/persons.py#L594): Working keys in her accounts that belong to nobody: after the end somebody could still log in with them.
  - volá: accounts.all_keys
  - volajú ju: views.PersonView.get
- [**end**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/persons.py#L601)
  - volá: ownpin.forget, wipe_pin
  - volajú ju: views.PersonView.end
- [**release**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/persons.py#L610): The same human comes back with a new login: the ended person keeps the history, the link to NetBox goes to the new one.
  - volajú ju: views.PersonAddView.post
- [**reopen**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/persons.py#L617): Came back: everything from the beginning, the mail must be verified again.
  - volá: i18n.t
  - volajú ju: views.PersonView.post
- [**tell_admins**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/persons.py#L625): Only the people chosen on the page Mail (and extra addresses). An information only: its failure stops nothing. Returns the problem or "".
  - volá: models.Settings.load, accounts.can_view, mailer.send, audit.log
  - volajú ju: views.tell
- [**cleanup**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/persons.py#L638): Once a day (jobs.py): what is not needed any more leaves the database.
  - volá: models.Settings.load
  - volajú ju: jobs.Cleanup.run
- [**candidates**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/persons.py#L647): NetBox users and contacts that are not persons yet. Only what the administrator may see in NetBox and what is chosen in Settings (every = both).
  - volá: models.Settings.load
  - volajú ju: views.AccessView.get, views.PersonChooseView.get, views.PersonAddView.person

</details>

<details><summary><b>pgp.py</b>, funkcií: 4</summary>

- [**_crc**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/pgp.py#L12)
  - volajú ju: clean
- [**_first_packet**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/pgp.py#L21): (tag, body) of the first OpenPGP packet
  - volajú ju: clean
- [**clean**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/pgp.py#L38): (armored key, fingerprint) from a text or a binary file, or ValueError.
  - volá: _first_packet, i18n.t, _crc
  - volajú ju: forms.SourceForm.clean_key
- [**download**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/pgp.py#L61): The key from its https address.
  - volá: i18n.t
  - volajú ju: forms.SourceForm.clean_key

</details>

<details><summary><b>restored.py</b>, funkcií: 5</summary>

- [**_keys**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/restored.py#L13)
  - volajú ju: remember, differences
- [**remember**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/restored.py#L17): What was there before. The first state stays until somebody closes the message.
  - volá: _keys
  - volajú ju: check, views.ServerApproveView.post
- [**check**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/restored.py#L23): At a contact. Returns the next stamp for the agent.
  - volá: rootpw.reinstalled, rootpw.change_after_restore, audit.log, remember, audit_date
  - volajú ju: api.views.CheckinView.post
- [**audit_date**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/restored.py#L45)
  - volá: i18n.stamp
  - volajú ju: check
- [**differences**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/restored.py#L49): For the page: {since, kind, back: keys that came back, gone: keys that are missing} or None.
  - volá: _keys
  - volajú ju: views.ServerView.get

</details>

<details><summary><b>rootpw.py</b>, funkcií: 11</summary>

- [**sha512_crypt**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/rootpw.py#L19): $6$ of crypt(3): every Linux knows it, Python has no crypt any more. The tests compare it with openssl.
  - volajú ju: new
- [**_aad**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/rootpw.py#L41)
  - volajú ju: backups._secrets, envelope.password, new, show, _change
- [**new**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/rootpw.py#L45): Make a new password (or set the same one again) and give its hash for the job. The old one stays until the agent says the new one is set.
  - volá: sha512_crypt, _aad
  - volajú ju: _change, views.EnvelopeView.post
- [**show**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/rootpw.py#L54): [(password, sure)]; not sure = the server has not confirmed it. Shown = a new envelope is needed.
  - volá: _aad
  - volajú ju: views.RootPasswordShowView.get
- [**chosen**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/rootpw.py#L66): Records of the servers whose password this user may see, also when there is none yet.
  - volá: accounts.can_view
  - volajú ju: envelope.left, may_see, views.EnvelopeView.can_show, views.EnvelopeView.get, views.EnvelopeView.post
- [**may_see**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/rootpw.py#L73): Passwords this user was chosen for. Nobody has them just because of being an administrator.
  - volá: chosen
  - volajú ju: templatetags.linux_agent.root_tab, views.EnvelopeView.dispatch, views.EnvelopeView.post, views.RootPasswordShowView.get
- [**finished**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/rootpw.py#L78): The job ended. A failed one keeps both passwords: better one more than none. The hash is not needed any more.
  - volajú ju: api.views.JobView.post, views.JobCancelView.post
- [**reinstalled**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/rootpw.py#L96): The new system may have another password.
  - volajú ju: restored.check, views.ServerApproveView.post
- [**ready**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/rootpw.py#L105): "" or why the password (or logging in, RootSshView) cannot be changed there.
  - volá: models.version_of, i18n.t
  - volajú ju: access.root, _change, views.RootSshView.post, views.EnvelopeView.get, views.EnvelopeView.post
- [**change_after_restore**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/rootpw.py#L116): The old copy has an old password, NetBox knows only the new one.
  - volá: i18n.t, accounts.switched_on, _change
  - volajú ju: restored.check
- [**_change**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/rootpw.py#L126): Set the password NetBox knows once more. A new one is made only by a person (envelope.py).
  - volá: audit.log, ready, new, _aad
  - volajú ju: change_after_restore

</details>

<details><summary><b>services.py</b>, funkcií: 12</summary>

- [**_s**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/services.py#L5)
  - volajú ju: events.save_events, events.save_programs, guard.check, _strs, clean_base, clean_cron, clean_ip, _code, _made, clean_inventory
- [**_i**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/services.py#L9)
  - volajú ju: events._time, events.save_events, events.save_programs, guard.check, _code, _made, clean_inventory
- [**_dicts**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/services.py#L16)
  - volajú ju: events.save_events, events.save_programs, clean_base, clean_cron, clean_inventory
- [**_strs**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/services.py#L20)
  - volá: _s
  - volajú ju: guard.check, clean_base, clean_cron, _made, clean_inventory
- [**clean_base**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/services.py#L24): The plan of the basic equipment from an agent, together with the wish it belongs to.
  - volá: _s, _strs, _dicts
  - volajú ju: api.views.JobView.kernel, api.views.JobView.post
- [**clean_cron**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/services.py#L36): What the agent said about cron, with the wish it was made for.
  - volá: _strs, _s, _dicts
  - volajú ju: api.views.JobView.post
- [**clean_ip**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/services.py#L46)
  - volá: _s
  - volajú ju: events.save_events
- [**_code**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/services.py#L53): Login with a code from the phone (logins.py).
  - volá: _i, _s
  - volajú ju: clean_inventory
- [**_made**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/services.py#L60): Is the account from the system or a package, what the distribution says about it, and the day of its password (ops.py).
  - volá: _i, _s, _strs
  - volajú ju: clean_inventory
- [**clean_inventory**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/services.py#L72): (fields of Server, [fields of Package])
  - volá: _strs, _s, _i, _dicts, _code, _made
  - volajú ju: api.views.InventoryView.post
- [**find_in_netbox**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/services.py#L109): The NetBox device or virtual machine of this server: the same name, else the same IP address. Only one clear match counts.
  - volajú ju: link_to_netbox
- [**link_to_netbox**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/services.py#L143): Fills an empty link only, a link chosen by hand is never changed.
  - volá: find_in_netbox
  - volajú ju: api.views.InventoryView.post

</details>

<details><summary><b>template_content.py</b>, funkcií: 1</summary>

- [**LinuxPanel.right_page**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/template_content.py#L10)
  - volá: accounts.can_view, accounts.servers_of

</details>

<details><summary><b>templatetags/linux_agent.py</b>, funkcií: 37</summary>

- [**pin_on**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/templatetags/linux_agent.py#L17): Is the PIN asked for adding and deleting of a server (accounts.confirm_server)?
- [**t**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/templatetags/linux_agent.py#L25)
  - volá: i18n.t
- [**plugin_version**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/templatetags/linux_agent.py#L30): Version badge of every plugin page: version + the commit it was installed from (like the ISC DHCP plugin). Under it the box about /opt/netbox/local_requirements.txt in the same look: red on every page while the file must be changed, green only in the settings (owner).
  - volá: version.git_ref, version.requirements_state, i18n.t, version.requirements_line
- [**rights**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/templatetags/linux_agent.py#L56)
  - volá: ops.rights_note
- [**ago**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/templatetags/linux_agent.py#L62)
  - volá: i18n.t
- [**unixtime**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/templatetags/linux_agent.py#L338)
- [**duration**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/templatetags/linux_agent.py#L78)
- [**gib**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/templatetags/linux_agent.py#L84)
- [**_badge**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/templatetags/linux_agent.py#L88)
  - volajú ju: online, level, status, code_state, person_state, owner
- [**online**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/templatetags/linux_agent.py#L93)
  - volá: _badge, i18n.t
- [**level**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/templatetags/linux_agent.py#L104)
  - volá: _badge, i18n.t
- [**password**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/templatetags/linux_agent.py#L115)
  - volá: i18n.t
- [**kind**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/templatetags/linux_agent.py#L120)
  - volá: i18n.t
- [**root_tab**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/templatetags/linux_agent.py#L125): An administrator, or a person chosen to see the password of this server.
  - volá: accounts.switched_on, accounts.can_manage, rootpw.may_see
- [**envelope_bad**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/templatetags/linux_agent.py#L133)
  - volá: envelope.state
- [**ops_tab**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/templatetags/linux_agent.py#L141): The tab with the hammer: None = not shown, otherwise how many red things are there.
  - volá: ops.bad, accounts.switched_on
- [**dt**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/templatetags/linux_agent.py#L149): Date and time as the plugin settings say (EU / USA).
  - volá: i18n.stamp
- [**dts**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/templatetags/linux_agent.py#L155)
  - volá: i18n.stamp
- [**day**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/templatetags/linux_agent.py#L160)
  - volá: i18n.date
- [**by_four**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/templatetags/linux_agent.py#L165)
- [**action**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/templatetags/linux_agent.py#L170)
  - volá: i18n.t
  - volajú ju: event, views.LiveView.row
- [**status**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/templatetags/linux_agent.py#L194)
  - volá: _badge, i18n.t
- [**code_state**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/templatetags/linux_agent.py#L201): The login with a code from the phone of one account.
  - volá: i18n.t, _badge
- [**disk_color**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/templatetags/linux_agent.py#L212)
- [**event**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/templatetags/linux_agent.py#L217): Text of an audit event.
  - volá: action, i18n.t
- [**strength**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/templatetags/linux_agent.py#L288): Badge weak / medium / strong of an SSH key, the reason in the tooltip.
  - volá: accounts.key_strength, i18n.t
- [**person_state**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/templatetags/linux_agent.py#L302)
  - volá: _badge, i18n.t
- [**owner**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/templatetags/linux_agent.py#L309): Whose key or account it is (KeyOwner / AccountOwner or None).
  - volá: i18n.t, _badge
- [**who**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/templatetags/linux_agent.py#L320): Who did it: a user of NetBox, a person on a server, only an account, or honestly unknown.
  - volá: i18n.t
- [**people_from**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/templatetags/linux_agent.py#L345): Where people are chosen from (Settings), "" = nobody has chosen yet.
  - volá: models.Settings.load
- [**_cron_days**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/templatetags/linux_agent.py#L352): Days of the week of cron in words, None = too complicated.
  - volá: i18n.t
  - volajú ju: cron_when
- [**cron_when**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/templatetags/linux_agent.py#L367): When it starts, in words. What is not simple stays as it is written in cron.
  - volá: i18n.t, _cron_days
- [**cron_problem**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/templatetags/linux_agent.py#L404)
  - volá: i18n.t
- [**cron_bad**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/templatetags/linux_agent.py#L411)
- [**cron_why**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/templatetags/linux_agent.py#L416): Why a line cannot be written, and the notes of the agent.
  - volá: i18n.t
- [**missing_program**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/templatetags/linux_agent.py#L429): The program that is not on the server; its package is said by the filter package.
- [**package**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/templatetags/linux_agent.py#L436)
  - volá: offers.package

</details>

<details><summary><b>times.py</b>, funkcií: 17</summary>

- [**holidays_known**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/times.py#L32)
  - volajú ju: forms.CalendarForm.clean_country, new, views.CalendarView.get
- [**countries**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/times.py#L36)
  - volá: models.Settings.load
  - volajú ju: forms.CalendarForm.__init__
- [**zones**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/times.py#L43)
  - volajú ju: views.CalendarView.get
- [**default_zone**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/times.py#L47): The time zone of NetBox; it is UTC when nobody has set it, there nobody works by it.
  - volá: models.Settings.load
  - volajú ju: new
- [**new**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/times.py#L53)
  - volá: models.Settings.load, default_zone, holidays_known
  - volajú ju: views.CalendarView.get, views.CalendarView.post
- [**of**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/times.py#L58): The calendar of the account, or None when it is open always.
  - volajú ju: status
- [**days_text**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/times.py#L66)
  - volajú ju: rule
- [**rule**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/times.py#L72): The rule in one line, for people.
  - volá: models.Settings.load, days_text, i18n.clock, i18n.date
  - volajú ju: status, payload, params, views.CalendarView.post, views.CalendarView.days
- [**day_state**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/times.py#L93): (start, end) of one day, or (None, why it is closed); special = chosen for this day by hand.
  - volajú ju: windows, months, payload
- [**windows**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/times.py#L108): [(start, end)] from yesterday on, joined when they touch. An end that is not after the start is the next day (a night shift).
  - volá: day_state
  - volajú ju: status, payload, views.CalendarView.longer
- [**status**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/times.py#L130): What the pages show at an account with a calendar, {} = open always.
  - volá: of, windows, rule, i18n.date, i18n.clock
  - volajú ju: access.rows, views.CalendarView.get
- [**months**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/times.py#L145): The months for the page: [{"name", "weeks": [[day or None, ...], ...]}]
  - volá: i18n.t, day_state, i18n.clock
  - volajú ju: views.CalendarView.get
- [**payload**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/times.py#L169): The calendar for the agent. None = open always.
  - volá: windows, day_state, rule, models.Settings.load
  - volajú ju: params
- [**params**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/times.py#L187): For the job login_time; the calendar that was sent is remembered, so the page knows when the server has it.
  - volá: payload, rule, i18n.t
  - volajú ju: renew, views.CalendarView.post
- [**why_not**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/times.py#L195)
  - volá: models.version_of, i18n.t
  - volajú ju: renew, views.CalendarView.get, views.CalendarView.post
- [**renew**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/times.py#L205): Every hour: a server gets the next year in time, and the calendar again when it has another one (restored from a backup).
  - volá: audit.log, why_not, params
  - volajú ju: jobs.Envelopes.run
- [**tidy**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/times.py#L223): Chosen days that are over are forgotten.
  - volajú ju: views.CalendarView.post

</details>

<details><summary><b>version.py</b>, funkcií: 6</summary>

- [**git_ref**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/version.py#L13): The commit pip installed, so the agent always comes from the same source as the plugin; else main.
  - volajú ju: templatetags.linux_agent.plugin_version
- [**bundled_agent**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/version.py#L23): Version of the agent in this plugin. It changes only when the agent itself changes, so servers are not updated for nothing.
  - volajú ju: agent_file.agent_script, models.Settings.agent_available
- [**requirements_line**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/version.py#L33): The one line that must be in local_requirements.txt for the installed version.
  - volajú ju: management.commands.linux_agent_update.Command.handle, templatetags.linux_agent.plugin_version, requirements_state, requirements_write
- [**_ours**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/version.py#L38): Is this line of the file our plugin? By the name, or by the address when the name is not written.
  - volajú ju: requirements_state, requirements_write
- [**requirements_state**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/version.py#L47): Read-only check of local_requirements.txt: ("ok", ""), ("wrong", &lt;line found>), ("missing", "") also without the file, or ("unknown", "") when it cannot be read. Nothing is written here.
  - volá: requirements_line, _ours
  - volajú ju: templatetags.linux_agent.plugin_version
- [**requirements_write**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/version.py#L65): Put our line into local_requirements.txt, every other line stays as it is. Only the install command does this, as root (owner, 0.9.34); the web part of the plugin only reads. The file is replaced whole or not at all, with its owner and rights. True = changed.
  - volá: requirements_line, _ours
  - volajú ju: management.commands.linux_agent_update.Command.handle

</details>

<details><summary><b>views.py</b>, funkcií: 154</summary>

- [**PluginView.get_permission_required**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L41)
- [**PluginView.has_permission**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L44)
  - volá: accounts.can_manage
  - volajú ju: PluginView.gated, AccountBase.dispatch, AccountOnServer.dispatch, AccessView.dispatch
- [**PluginView.server**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L47): The server when this user may see it, otherwise 404: that it exists is not said either.
  - volá: accounts.servers_of
  - volajú ju: ServerView.get, RunView.post
- [**PluginView.dispatch**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L51)
  - volá: PluginView.gated
  - volajú ju: AccountBase.dispatch
- [**PluginView.gated**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L60)
  - volá: PluginView.has_permission, accounts.entry_gate, i18n.t
  - volajú ju: PluginView.dispatch
- [**page_of**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L69)
  - volajú ju: ServerView.get, AuditView.get, PackagesView.get, JobsView.get
- [**install_command**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L77): One command, the same for every server also a bare one, no token in it.
  - volajú ju: InstallView.get
- [**ServersView.get**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L90)
  - volá: accounts.servers_of, models.Settings.load, accounts.can_manage
- [**ServersView.post**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L105): Bulk: the same job for every ticked server.
  - volá: i18n.t, accounts.servers_of, queue
  - volajú ju: TestingView.post
- [**queue**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L122): (job or None, why not). One active job per server; line = wait behind it (keys of an ended person, more users of one server at once); confirmed = PIN + 2FA (cron and uninstalling: the PIN) were entered for this action; ended = the key of an ended person, the only thing that may happen to a frozen account.
  - volá: accounts.can_manage, audit.log, i18n.t, accounts.servers_of
  - volajú ju: ServersView.post, RunView.post, KernelView.post, AccountView.post, DeleteAccountView.post, BackupView.get, BackupView.post, OpsView.post, ProgramAddView.post, ProgramWhoView.post, RootSshView.post, EnvelopeView.post, RightsView.post, AccessView.make, AccessView.change, AccessView.hours, CalendarView.post, PersonView.restart, PersonView.replace_key, PersonView.new_key, PersonView.allow, PersonView.end, PersonFormView.wrong_login, BaseEquipmentView.post, CronView.drop, CronView.check, CronView.post, SourceView.post
- [**ServerView.get**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L164)
  - volá: PluginView.server, accounts.can_manage, restored.differences, page_of, accounts.switched_on, access.everybody, audit_filter, audit_of, models.Job.seen_by
- [**InstallView.get**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L198)
  - volá: install_command, models.version_key, models.Settings.load
- [**ServerEditView.get**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L205)
  - volá: ServerEditView.page, forms.ServerForm.__init__
- [**ServerEditView.post**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L208)
  - volá: forms.ServerForm.__init__, audit.log, ServerEditView.page
- [**ServerEditView.page**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L225)
  - volá: i18n.t
  - volajú ju: ServerEditView.get, ServerEditView.post
- [**TestingView.post**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L234)
  - volá: ServersView.post, accounts.can_manage, audit.log
- [**ServerNoUpdateView.post**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L253)
  - volá: audit.log
- [**ServerDeleteView.post**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L263)
  - volá: audit.log, accounts.confirm_server, i18n.t
- [**ServerApproveView.post**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L280)
  - volá: audit.log, i18n.t, accounts.confirm_server, rootpw.reinstalled, restored.remember, i18n.stamp
- [**ServerTokenView.post**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L321)
  - volá: audit.log, i18n.t
- [**RunView.post**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L332)
  - volá: PluginView.server, queue, i18n.t
- [**RestoredView.post**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L365)
  - volá: audit.log
- [**AlarmView.post**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L377)
  - volá: audit.log
- [**KernelView.post**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L389)
  - volá: queue
- [**LiveView.get**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L402)
  - volá: models.Job.seen_by, LiveView.state, LiveView.row, accounts.servers_of
- [**LiveView.state**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L412): Changes when an agent sent something new or went off: then the page draws its parts again.
  - volá: models.Settings.load
  - volajú ju: LiveView.get
- [**LiveView.row**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L420)
  - volá: i18n.t, templatetags.linux_agent.action, models.Settings.load
  - volajú ju: LiveView.get
- [**audit_of**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L437): The small audit: what happened on this server, and what concerns no single server but a person with an account here (her mails, key, PIN).
  - volajú ju: ServerView.get
- [**audit_filter**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L443): The same search and choice for the big audit and the one of a server.
  - volajú ju: ServerView.get, AuditView.get
- [**AuditView.get**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L463)
  - volá: parse_day, page_of, companies.history, audit_filter
- [**parse_day**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L479)
  - volajú ju: AuditView.get
- [**KeysView.get**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L490)
  - volá: accounts.switched_on, accounts.all_keys, accounts.targets
- [**AccountBase.dispatch**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L505)
  - volá: PluginView.has_permission, accounts.switched_on, accounts.gate, PluginView.dispatch, i18n.t
  - volajú ju: AccountView.dispatch, AccountOnServer.dispatch, EnvelopeView.dispatch, AccessView.dispatch
- [**AccountSwitchView.get**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L517)
- [**AccountSwitchView.post**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L520)
  - volá: i18n.t, audit.log
- [**AccountsHereView.get**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L534)
- [**AccountsHereView.post**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L537)
  - volá: audit.log
- [**AccountView.dispatch**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L548)
  - volá: AccountBase.dispatch
- [**AccountView.targets**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L554): ?server= : opened from the page of a server, so only that one is here.
  - volá: accounts.targets
  - volajú ju: AccountView.get, AccountView.post
- [**AccountView.get**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L559)
  - volá: at_account, AccountView.targets, keylines.offer
  - volajú ju: AccountView.post
- [**AccountView.post**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L570)
  - volá: queue, audit.log, AccountView.targets, AccountView.get, at_account, i18n.t, accounts.clean_key, accounts.key_info, keylines.offer
- [**at_account**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L620): The tab Access with this account unfolded; a frozen account is in the tab with the hammer.
  - volajú ju: AccountView.get, AccountView.post, AccountOnServer.back, DeleteAccountView.get, OpsView.post, ProgramWhoView.page, ProgramWhoView.post, RootSshView.get, RightsView.page, RightsView.post, AccessView.post, CalendarView.get, PersonView.get, PersonView.post, OwnerView.what
- [**AccountOnServer.dispatch**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L629)
  - volá: AccountBase.dispatch, PluginView.has_permission
- [**AccountOnServer.back**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L636)
  - volá: next_page, at_account
  - volajú ju: CaretakersView.get
- [**CaretakersView.rows**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L643)
  - volajú ju: CaretakersView.post
- [**CaretakersView.care**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L646)
  - volá: companies.caretakers
  - volajú ju: CaretakersView.get, CaretakersView.post
- [**CaretakersView.people**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L649): Only whom this administrator may see in NetBox.
  - volá: companies.care_people
  - volajú ju: CaretakersView.get, CaretakersView.post
- [**CaretakersView.get**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L657)
  - volá: CaretakersView.care, forms.CaretakerForm.__init__, AccountOnServer.back, CaretakersView.people
- [**CaretakersView.post**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L664)
  - volá: audit.log, forms.CaretakerForm.__init__, CaretakersView.care, companies.care_people, companies.care_text, CaretakersView.people, CaretakersView.rows
- [**DeleteAccountView.checked**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L695)
  - volajú ju: DeleteAccountView.get, DeleteAccountView.post
- [**DeleteAccountView.get**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L698)
  - volá: DeleteAccountView.checked, backups.links, accounts.may_delete, i18n.t, backups.fresh, at_account, backups.mail_people, models.Settings.load
  - volajú ju: DeleteAccountView.post
- [**DeleteAccountView.post**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L710)
  - volá: accounts.may_sweep, DeleteAccountView.checked, backups.new, accounts.confirm, audit.log, accounts.may_delete, queue, backups.good_dir, DeleteAccountView.get, backups.fresh, i18n.t, backups.links
- [**BackupView.rec**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L755)
  - volajú ju: BackupView.get, BackupView.post
- [**BackupView.get**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L758)
  - volá: BackupView.rec, queue, backups.advice, backups.mail_people, backups.links
  - volajú ju: BackupView.post
- [**BackupView.post**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L768)
  - volá: BackupView.rec, accounts.confirm, audit.log, BackupView.get, queue
- [**ImportantView.get**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L786)
  - volá: companies.caretakers, companies.group_paths, companies.care_people
- [**OpsView.get**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L809)
  - volá: OpsView.rows, ops.found, ops.checked, ops.why_no_fix, ops.why_no_prog, ops.why_no_who, ops.old_agent
- [**OpsView.rows**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L814)
  - volá: companies.caretakers, ops.rows
  - volajú ju: OpsView.get
- [**OpsView.post**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L822)
  - volá: audit.log, accounts.confirm, ops.fix_params, at_account, ops.why_no_fix, i18n.t, ops.why_no_prog, queue, ops.opening
- [**ProgramAddView.page**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L854)
  - volá: ops.why_no_prog, ops.why_no_who, ops.choices
  - volajú ju: ProgramAddView.get, ProgramAddView.post
- [**ProgramAddView.get**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L858)
  - volá: ProgramAddView.page
- [**ProgramAddView.post**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L861)
  - volá: ops.why_no_who, ops.chosen, ops.why_no_prog, ops.bad_name, accounts.confirm, ProgramAddView.page, queue, ops.note, i18n.t
- [**ProgramWhoView.page**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L879)
  - volá: ops.why_no_who, ops.choices, at_account
  - volajú ju: ProgramWhoView.get, ProgramWhoView.post
- [**ProgramWhoView.get**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L885)
  - volá: ProgramWhoView.page
- [**ProgramWhoView.post**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L888)
  - volá: ops.chosen, ops.why_no_who, accounts.confirm, ProgramWhoView.page, at_account, queue, ops.note, i18n.t
- [**RootSshView.get**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L908)
  - volá: at_account
- [**RootSshView.post**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L911)
  - volá: rootpw.ready, accounts.confirm, queue, i18n.t
- [**EnvelopeView.dispatch**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L928)
  - volá: AccountBase.dispatch, accounts.switched_on, accounts.can_manage, rootpw.may_see
- [**EnvelopeView.can_show**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L933): Only who made it, for a while, and until it is confirmed. Then or later the page RootPasswordShowView, with 2FA.
  - volá: rootpw.chosen
  - volajú ju: EnvelopeView.get, EnvelopeView.post
- [**EnvelopeView.get**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L938)
  - volá: EnvelopeView.can_show, envelope.password, audit.log, envelope.state, envelope.text, rootpw.ready, forms.RootPasswordForm.__init__, forms.EnvelopeForm.__init__, envelope.people, envelope.qr, i18n.t, rootpw.chosen
  - volajú ju: EnvelopeView.post
- [**EnvelopeView.post**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L956)
  - volá: forms.EnvelopeForm.__init__, audit.log, EnvelopeView.get, i18n.t, forms.RootPasswordForm.__init__, envelope.state, accounts.confirm, envelope.viewers, rootpw.ready, EnvelopeView.can_show, queue, envelope.made, envelope.text, rootpw.new, rootpw.may_see, envelope.stored, rootpw.chosen
- [**EnvelopeMineView.get**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L1035)
  - volá: envelope.state, envelope.text
- [**RootPasswordShowView.get**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L1048)
  - volá: audit.log, accounts.switched_on, accounts.can_manage, rootpw.show, envelope.seen, i18n.t, envelope.qr, rootpw.may_see
- [**RightsView.page**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L1089)
  - volá: ops.why_no_rights, at_account, ops.choices
  - volajú ju: RightsView.get, RightsView.post
- [**RightsView.get**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L1096)
  - volá: RightsView.page
- [**RightsView.post**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L1099)
  - volá: ops.rights_chosen, ops.why_no_rights, accounts.confirm, RightsView.page, at_account, queue, ops.rights_note, i18n.t
- [**AccessView.dispatch**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L1118)
  - volá: AccountBase.dispatch, PluginView.has_permission, accounts.can_manage, accounts.switched_on
- [**AccessView.get**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L1123)
  - volá: access.everybody, models.Settings.load, models.version_of, access.why_new, access.base_of, access.choices, persons.mail_login, forms.HoursForm.__init__, companies.people_tree, companies.group_tree, persons.candidates, i18n.t
  - volajú ju: AccessView.post, AccessView.hours
- [**AccessView.post**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L1148)
  - volá: AccessView.make, AccessView.change, AccessView.hours, AccessView.get, AccessView.many, i18n.t, AccessView.login, mailer.problem, at_account
- [**AccessView.many**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L1191): How many last PINs must not come again, for this account on all its servers; "" = by Settings (owner, 0.9.50).
  - volá: audit.log, i18n.t
  - volajú ju: AccessView.post
- [**AccessView.login**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L1204): The login of this kind (-la, -lu) of the human; it can be corrected until the first account is made. Returns (person, why not).
  - volá: access.here, access.why_new, access.base_of, persons.mail_login, i18n.t, access.target, forms.PersonForm.__init__, persons.forget_key, audit.log, persons.base_login
  - volajú ju: AccessView.post
- [**AccessView.make**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L1228): Without a key she gets the PIN and the key by mail first; when a mail does not go, nothing is made. Returns why not.
  - volá: access.why_new, mailer.problem, i18n.t, logins.cover, queue, audit.log, persons.one_pin, persons.forget_key, persons.send_pin, persons.send_key, logins.params
  - volajú ju: AccessView.post
- [**AccessView.change**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L1254)
  - volá: i18n.t, queue, logins.why_not, persons.one_pin, audit.log, logins.params
  - volajú ju: AccessView.post
- [**AccessView.hours**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L1280)
  - volá: forms.HoursForm.__init__, audit.log, logins.used, AccessView.get, i18n.t, queue, logins.settings
  - volajú ju: AccessView.post
- [**CalendarView.account**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L1298)
  - volajú ju: CalendarView.get, CalendarView.post
- [**CalendarView.get**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L1302)
  - volá: CalendarView.account, times.new, times.why_not, times.status, times.zones, times.holidays_known, at_account, forms.CalendarForm.__init__, times.months, i18n.t
  - volajú ju: CalendarView.post
- [**CalendarView.post**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L1315)
  - volá: CalendarView.account, times.why_not, logins.state, i18n.t, times.new, forms.CalendarForm.__init__, times.tidy, CalendarView.get, queue, times.params, times.rule, CalendarView.longer, CalendarView.days
- [**CalendarView.longer**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L1358): From now, or from the end of the window that is open. Returns (why not, mail).
  - volá: i18n.t, times.windows, i18n.date, i18n.clock
  - volajú ju: CalendarView.post
- [**CalendarView.days**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L1373): Several days at once. Returns (why not, mail).
  - volá: i18n.t, i18n.date, times.rule, i18n.clock
  - volajú ju: CalendarView.post
- [**PersonsView.get**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L1407)
  - volá: persons.warnings, mailer.problem
- [**next_page**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L1420): Where a new person was needed (adding or assigning a key); only these pages.
  - volajú ju: AccountOnServer.back, PersonChooseView.get, PersonAddView.post, PersonAddView.page
- [**PersonChooseView.get**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L1432)
  - volá: persons.candidates, companies.group_tree, companies.contact_groups, next_page
- [**PersonAddView.person**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L1443): A new Person filled from NetBox. The same human as a user and as a contact (the same mail) is linked to both.
  - volá: persons.candidates
  - volajú ju: PersonAddView.get, PersonAddView.post
- [**PersonAddView.get**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L1461)
  - volá: PersonAddView.page, forms.PersonForm.__init__, PersonAddView.person
- [**PersonAddView.post**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L1464)
  - volá: forms.PersonForm.__init__, audit.log, tell, PersonAddView.page, persons.release, i18n.t, next_page, PersonAddView.person
- [**PersonAddView.page**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L1480)
  - volá: i18n.t, next_page
  - volajú ju: PersonAddView.get, PersonAddView.post
- [**tell**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L1484): Information for the other administrators; when it fails, the work is done anyway.
  - volá: persons.tell_admins, i18n.t
  - volajú ju: PersonAddView.post, PersonView.post, PersonView.end, PersonFormView.post
- [**PersonView.at**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L1497): ?at= : opened from an account of this server, so the arrow leads back there.
  - volajú ju: PersonView.get, PersonView.post
- [**PersonView.making**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L1503)
  - volajú ju: PersonView.get, PersonView.post, PersonView.restart, PersonView.replace_key
- [**PersonView.second_half**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L1507): (second half, servers that are still waited for, servers that refused). The person gets it when the servers wait for her PIN.
  - volá: persons.second_half
  - volajú ju: PersonView.get
- [**PersonView.get**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L1517)
  - volá: PersonView.second_half, at_account, accounts.all_keys, PersonView.making, persons.warnings, mailer.problem, logins.places, persons.key_places, persons.other_keys, models.Settings.load, PersonView.at, logins.restartable
- [**PersonView.post**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L1532)
  - volá: PersonView.making, accounts.confirm, PersonView.allow, i18n.t, audit.log, PersonView.new_key, PersonView.at, PersonView.restart, ownpin.reset, at_account, PersonView.replace_key, PersonView.guide, persons.send_pin, PersonView.end, tell, persons.send_key, persons.check_first_half, persons.reopen
- [**PersonView.restart**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L1625): As if the account was new, but it and its files stay (owner, 0.9.20): the old code ends, a new PIN and key go out, all keys that were on the account are removed, the mail must be verified again. All or nothing. Returns why not.
  - volá: logins.restartable, PersonView.making, i18n.t, mailer.problem, ownpin.forget, persons.send_reset, persons.send_pin, persons.send_key, audit.log, queue, logins.params
  - volajú ju: PersonView.post
- [**PersonView.guide**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L1662)
  - volá: i18n.t, persons.send_guide, audit.log
  - volajú ju: PersonView.post
- [**PersonView.replace_key**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L1673): Only the key changes (owner, 0.9.42): the new one goes to every account where she logs in with a code, all her old ones leave it. All or nothing. Where else her old key works, it is said and stays. Returns why not.
  - volá: logins.restartable, PersonView.making, i18n.t, mailer.problem, persons.replace_key, persons.send_new_key, audit.log, persons.key_places, queue, logins.params
  - volajú ju: PersonView.post
- [**PersonView.new_key**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L1706): The new key goes to the servers where the person logs in with a code; the old one stays there until the admin pauses it.
  - volá: logins.places, queue, i18n.t, logins.params
  - volajú ju: PersonView.post
- [**PersonView.allow**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L1718): The call: every server that waits for the first login of this person allows it for 24 hours.
  - volá: logins.places, queue, logins.pin_params
  - volajú ju: PersonView.post
- [**PersonView.end**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L1730): Pause her keys on every server; accounts and services go on.
  - volá: persons.key_places, audit.log, tell, persons.end, i18n.t, queue, accounts.targets, ops.left
  - volajú ju: PersonView.post
- [**PersonFormView.make**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L1756)
  - volá: forms.PersonForm.__init__, forms.PersonMailForm.__init__, forms.PersonKeyForm.__init__
  - volajú ju: PersonFormView.post, PersonFormView.page
- [**PersonFormView.get**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L1759)
  - volá: PersonFormView.page
- [**PersonFormView.post**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L1762)
  - volá: PersonFormView.make, tell, i18n.t, PersonFormView.page, audit.log, persons.set_own_key, persons.change_mail, PersonFormView.wrong_login, persons.forget_key, models.Settings.load
- [**PersonFormView.wrong_login**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L1801): Nobody has used the account yet (access.unused, checked by the form): it is locked on the servers, never deleted, and belongs to nobody. The unused key and PIN are forgotten, new ones go out with the new account. Returns the servers, [] = refused and nothing changed.
  - volá: persons.forget_key, queue
  - volajú ju: PersonFormView.post
- [**PersonFormView.page**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L1817)
  - volá: i18n.t, PersonFormView.make
  - volajú ju: PersonFormView.get, PersonFormView.post
- [**PersonTextsView.get**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L1825)
  - volá: PersonTextsView.page, forms.PersonTextsForm.__init__, models.Settings.load
- [**PersonTextsView.post**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L1828)
  - volá: models.Settings.load, forms.PersonTextsForm.__init__, audit.log, PersonTextsView.page, i18n.t
- [**PersonTextsView.page**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L1838)
  - volá: i18n.t
  - volajú ju: PersonTextsView.get, PersonTextsView.post
- [**OwnerView.what**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L1845)
  - volá: at_account, accounts.all_keys
  - volajú ju: OwnerView.get, OwnerView.post
- [**OwnerView.get**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L1856)
  - volá: OwnerView.what, OwnerView.page, forms.OwnerForm.__init__
- [**OwnerView.post**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L1864)
  - volá: OwnerView.what, forms.OwnerForm.__init__, audit.log, OwnerView.key, OwnerView.page, i18n.t
- [**OwnerView.key**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L1883): One key = one person. Another person only after the first one is cancelled.
  - volá: audit.log, forms.OwnerForm.__init__, i18n.t, OwnerView.page
  - volajú ju: OwnerView.post
- [**OwnerView.page**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L1912)
  - volá: accounts.all_keys, i18n.t
  - volajú ju: OwnerView.get, OwnerView.post, OwnerView.key
- [**CompaniesView.groups**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L1920)
  - volajú ju: CompaniesView.get, CompaniesView.post
- [**CompaniesView.get**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L1925)
  - volá: CompaniesView.groups, companies.history, companies.people
- [**CompaniesView.post**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L1932)
  - volá: audit.log, CompaniesView.groups
- [**CompanyView.get**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L1943)
  - volá: companies.last_logins, companies.contacts, companies.caretakers, companies.people, models.version_of, companies.history
- [**CompanyView.post**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L1962)
  - volá: audit.log, companies.clean_dirs, i18n.t, ops.freeze
- [**BaseEquipmentView.here**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L2003): What can be uninstalled is offered too: packages and services of these servers.
  - volá: i18n.t
  - volajú ju: BaseEquipmentView.get, BaseEquipmentView.post
- [**BaseEquipmentView.one**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L2012): The server of the tab, None = the page of all.
  - volajú ju: BaseEquipmentView.get, BaseEquipmentView.post
- [**BaseEquipmentView.get**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L2016)
  - volá: BaseEquipmentView.one, models.Settings.load, BaseEquipmentView.here, forms.BaseOwnForm.__init__, forms.BaseEquipmentForm.__init__, forms.mirrors, offers.known, models.version_of, note_text
  - volajú ju: BaseEquipmentView.post
- [**BaseEquipmentView.post**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L2033)
  - volá: BaseEquipmentView.one, forms.BaseEquipmentForm.__init__, audit.log, forms.BaseOwnForm.__init__, BaseEquipmentView.get, i18n.t, queue, models.Settings.load, models.version_of, BaseEquipmentView.here, accounts.confirm
- [**CronView.row**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L2087)
  - volá: models.version_of
  - volajú ju: CronView.get, CronView.post
- [**CronView.get**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L2092)
  - volá: CronView.row, CronView.lines
- [**CronView.lines**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L2107): [{text, n, kind, entry, problem}] of one file (owner, 0.9.73). kind: common and own = from NetBox, old = by hand or nobody wants it any more, note = with #, "" = nothing to delete here.
  - volajú ju: CronView.get, CronView.drop
- [**CronView.drop**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L2118): Delete one line: what it is comes from the database, the page sends only which one. A common one is deleted only in the menu Cron.
  - volá: queue, i18n.t, accounts.confirm, audit.log, CronView.lines
  - volajú ju: CronView.post
- [**CronView.check**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L2138): Looking changes nothing, so it starts by itself after saving.
  - volá: queue, models.version_of
  - volajú ju: CronEntryView.post
- [**CronView.post**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L2142)
  - volá: i18n.t, CronView.drop, audit.log, CronView.row, models.version_of, queue, accounts.confirm
- [**CronEntryView.one**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L2194): The server it is only for.
  - volajú ju: CronEntryView.get, CronEntryView.post
- [**CronEntryView.get**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L2199)
  - volá: CronEntryView.one, forms.CronForm.__init__
  - volajú ju: CronEntryView.post
- [**CronEntryView.post**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L2204)
  - volá: CronView.check, CronEntryView.one, audit.log, i18n.t, forms.CronForm.__init__, CronEntryView.get
- [**OffersView.get**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L2235)
  - volá: offers.find
- [**SourcesView.get**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L2241)
- [**SourceView.get**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L2248)
  - volá: forms.SourceForm.__init__, models.version_of
  - volajú ju: SourceView.post
- [**SourceView.post**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L2256)
  - volá: forms.SourceForm.__init__, audit.log, SourceView.get, i18n.t, accounts.confirm, models.version_of, queue
- [**note_text**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L2301)
  - volá: i18n.t
  - volajú ju: api.views.JobView.kernel, models.Job.changes, BaseEquipmentView.get
- [**PackagesView.get**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L2326)
  - volá: page_of, accounts.servers_of
- [**JobsView.get**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L2339)
  - volá: page_of, models.Job.seen_by
- [**JobView.get**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L2346)
  - volá: models.Job.seen_by
- [**JobCancelView.post**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L2355)
  - volá: models.Job.seen_by, audit.log, accounts.can_manage, i18n.t, rootpw.finished
- [**AgentFetchView.post**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L2374)
  - volá: agent_file.fetch_latest, audit.log, i18n.t
- [**MailView.get**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L2393)
  - volá: mailer.current, mailer.problem, forms.MailForm.__init__, mailer.pin_mail, models.Settings.load
  - volajú ju: MailView.post
- [**MailView.post**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L2398)
  - volá: models.Settings.load, forms.MailForm.__init__, audit.log, MailView.get, i18n.t, mailer.take_over, mailer.send
- [**SettingsView.get**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L2432)
  - volá: SettingsView.page, forms.SettingsForm.__init__, models.Settings.load
- [**SettingsView.post**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L2435)
  - volá: forms.SettingsForm.__init__, SettingsView.page, audit.log, accounts.area_changed, i18n.t, models.Settings.load, accounts.gate, accounts.would_see
- [**SettingsView.page**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/views.py#L2459)
  - volá: i18n.t
  - volajú ju: SettingsView.get, SettingsView.post

</details>

<details><summary><b>agent_dist/netbox-linux-agent</b>, funkcií: 325</summary>

- [**log**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L69)
  - volajú ju: Guard.trouble, Guard.note, root_ssh, root_says_again, Nobody.trouble, delete_user, login_server, login_check, own_gate, own_cut, time_tick, time_keeper, rights_forget, Agent.own_switch, Agent.send_offers, Agent.send_inventory, Agent.handle, Agent.execute, Agent.contact, Agent.say, Agent.take_token, write_notice, write_root_hint, daemon
- [**load_conf**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L75)
  - volajú ju: own_sync, person_update, main
- [**save_conf**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L88)
  - volajú ju: Agent.refused, Agent.take_token, main
- [**machine_id**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L97): Hash of /etc/machine-id: NetBox binds the token to this machine, so a copied token does not work elsewhere.
  - volá: read
  - volajú ju: Agent.download, Agent.post
- [**yes**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L103)
  - volajú ju: person_update, Agent.__init__, Agent.execute, Agent.contact, Agent.checkin
- [**run**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L109): (exit code, stdout); never raises. No shell, ever.
  - volajú ju: who_is_here, packages, native_arch, reboot_required, kernel_missing, newer_kernel, system, package_of, software, users, dropped_packages, mark_leftovers, sys_fix, account_job, add_user, sshd_config, reload_sshd, inside_set, Nobody.really, Nobody.write, lock_user, account_links, kbytes, delete_user, delete_leftover, backup_restore, unlock_user, sshd_for, login_packages, login_server, in_group, to_window, forget_sudo, login_root, time_hold, console_why, unit_why, prog_who, rights_write, sudo_set, show_log, login_menu, root_runs, login_finish, services, ports, read_journal, units_of, show_units, programs, dist_plan, installed, in_repositories, can_install, other_name, simulate, owners, find_package, removal, protected, repositories, base_plan, Agent.handle, start_early, main
- [**have**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L119)
  - volajú ju: manager, reboot_required, software, users, sys_fix, account_job, add_user, sshd_config, need_openssl, delete_user, login_packages, forget_sudo, login_window, console_why, cron_work, read_journal, base_plan
- [**read**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L123)
  - volajú ju: machine_id, Guard.load, who_is_here, refresh_metadata, boot_id, os_release, system, dir_version, system_accounts, base_accounts, ssh_keys, users, dropped_packages, ssh_sessions, tell_sessions, started, root_password, match_for_root, root_key_works, root_ssh, root_says_again, inside, inside_set, Nobody.match, Nobody.look, Nobody.write, lock_file, lock_user, delete_check, program_links, disk_links, backup_make, named_in, last_uid, login_state, login_good, login_server, own_old, my_sshd, own_door, times, menus, console_why, rights, rights_write, person_update, login_menu, root_runs, crons, cron_texts, cron_ours, cron_work, programs, other_ntpdate, release_dates, set_mirror, source_disable, source_set, base_plan, Agent.own_switch, Agent.back, Agent.handle, Agent.send_events, Agent.checkin, options_text, write_root_hint, start_early
- [**put**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L131): Bytes into a file of ours, readable only for root from the first moment. Whole or not at all.
  - volajú ju: Guard.save, Guard.accept, Guard.start, Guard.look, cron_save, cron_drop, cron_apply, cron_restore, Agent.handle, Agent.self_update, start_early
- [**Guard.__init__**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L148)
- [**Guard.me**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L153)
  - volajú ju: Guard.start, Guard.look
- [**Guard.files**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L156)
  - volajú ju: Guard.load, Guard.save, Guard.accept, Guard.start, Guard.look
- [**Guard.trouble**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L159)
  - volá: log
- [**Guard.load**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L164)
  - volá: read, Guard.files
  - volajú ju: Guard.start
- [**Guard.save**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L171)
  - volá: put, Guard.files
  - volajú ju: Guard.accept, Guard.note, Guard.told
- [**Guard.bytes_of**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L175)
  - volajú ju: Guard.start, Guard.look
- [**Guard.accept**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L182): The right file from now on: the first start, an update from NetBox.
  - volá: put, Guard.save, Guard.files
  - volajú ju: Guard.start
- [**Guard.start**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L189): True = the file was changed while the agent did not run and the right one is back.
  - volá: Guard.note, Guard.me, Guard.load, Guard.bytes_of, Guard.accept, put, Guard.files
- [**Guard.note**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L210)
  - volá: Guard.save, log, who_is_here
  - volajú ju: Guard.start, Guard.look
- [**Guard.look**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L216): Every few seconds, only what the file system says about the file; it is read when that differs.
  - volá: Guard.bytes_of, Guard.me, put, Guard.note, Guard.files
- [**Guard.told**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L239)
  - volá: Guard.save
- [**who_is_here**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L249): Who has an open ssh connection now: "name address".
  - volá: run, read
  - volajú ju: Guard.note
- [**manager**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L270)
  - volá: have
  - volajú ju: refresh_metadata, packages, reboot_required, kernel_missing, may_reboot, system, package_of, mark_leftovers, add_user, sshd_config, need_openssl, login_server, login_root, sudo_set, job_command, installed, in_repositories, can_install, other_name, mirror_plan, source_set, base_plan, base_apply, Agent.execute
- [**parse_dpkg**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L278)
  - volajú ju: packages
- [**parse_rpm**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L288)
  - volajú ju: packages
- [**parse_apt_upgradable**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L298): apt list --upgradable -> {(name, arch): (new version, security)}
  - volajú ju: packages
- [**parse_dnf_updates**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L308): dnf check-update -> {(name, arch): (new version, security)}; security = dnf updateinfo list security
  - volajú ju: packages
- [**refresh_metadata**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L322): Refresh the repository lists when old. Returns an error text ('' = OK).
  - volá: read, manager
  - volajú ju: add_user, need_openssl, login_packages, inventory, set_mirror, source_set, Agent.execute
- [**packages**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L346): Every installed package; 'new' = version available in the repositories, 'security' = security update.
  - volá: manager, parse_dpkg, parse_apt_upgradable, parse_rpm, run, parse_dnf_updates, native_arch
  - volajú ju: inventory, Agent.execute
- [**native_arch**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L389)
  - volá: run
  - volajú ju: packages, job_command, mirror_plan
- [**reboot_required**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L395)
  - volá: have, newer_kernel, manager, run
  - volajú ju: may_reboot, inventory
- [**kernel_missing**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L403): The package that brings new kernels (Debian linux-image-amd64, Ubuntu linux-image-generic) when it is not here: without it the server stays on its kernel for ever and says that it is up to date. "" = it is here, or the kernel is not from the distribution (a container, a provider).
  - volá: manager, installed, run, os_release
  - volajú ju: system, base_plan
- [**newer_kernel**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L429): Is a newer kernel of the same kind installed than the running one? (Debian itself does not say it)
  - volá: run
  - volajú ju: reboot_required
- [**apt_busy**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L439): Does somebody install packages just now?
  - volajú ju: may_reboot
- [**boot_id**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L451): Different after every boot, in a container too (there boot_id belongs to the host, so the start of PID 1 is added).
  - volá: read
  - volajú ju: after_reboot, Agent.back, Agent.handle
- [**after_reboot**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L456): The reboot job ends when the server is really back: (status, output).
  - volá: boot_id
  - volajú ju: Agent.handle
- [**may_reboot**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L465): Only when the system really needs it, whatever NetBox says.
  - volá: reboot_required, apt_busy, manager
  - volajú ju: Agent.execute
- [**os_release**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L476)
  - volá: read
  - volajú ju: kernel_missing, system, repositories, mirror_plan, release_dates, source_params, Agent.refused
- [**system**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L488)
  - volá: os_release, sshd_config, manager, kernel_missing, read, run
  - volajú ju: inventory
- [**dir_version**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L540)
  - volá: read
  - volajú ju: software
- [**owner_name**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L556)
  - volajú ju: software
- [**package_of**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L563)
  - volá: manager, run
  - volajú ju: software
- [**software**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L573)
  - volá: have, package_of, dir_version, owner_name, run
  - volajú ju: inventory
- [**parse_sudo**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L631): sudo -l -U &lt;user> -> its rules, e.g. ['(ALL : ALL) ALL']
  - volajú ju: users, login_root, console_why, prog_who, sudo_set
- [**level_of**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L648)
  - volajú ju: users, console_why, prog_who, sudo_set
- [**accounts**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L659): All local accounts and the domain ones (AD, LDAP) that have a home directory or are named in a local group.
  - volajú ju: users
- [**system_accounts**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L681): Names of the accounts made by the system or by a package. Only these may be hidden, an unknown account is always shown.
  - volá: read
  - volajú ju: users
- [**base_accounts**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L698): {name: {uid, shell}} as the distribution itself makes them (Debian, Ubuntu; elsewhere there is no such list).
  - volá: read
  - volajú ju: users
- [**groups_of**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L708)
  - volajú ju: users, console_why, prog_who, sudo_set, root_ways
- [**last_logins**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L722): {uid: unix time} from lastlog2 (Debian 13+) or /var/log/lastlog.
  - volajú ju: users
- [**parse_key**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L754): One line of authorized_keys -> {type, fp, comment, bits, blob} or None.
  - volajú ju: key_line, edit_keys, clean_key
- [**key_line**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L784): (key or None, paused). A paused key is a whole good key line with # in front of it, sshd skips it.
  - volá: parse_key
  - volajú ju: ssh_keys, edit_keys
- [**ssh_keys**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L790): The authorized keys: type, comment, fingerprint and the public key, so that NetBox can carry it to another server. A key with options (command=, from=) stays here: without them it could do more somewhere else, and they may hold a secret.
  - volá: key_line, read, clean_key
  - volajú ju: users, account_job, login_on
- [**users**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L811)
  - volá: menus, mark_leftovers, base_accounts, accounts, have, login_states, last_logins, system_accounts, read, groups_of, ssh_keys, parse_sudo, login_good, foreign_rules, inside_good, inside, level_of, run, rights, login_state
  - volajú ju: sys_fix, account_job, prog_add, prog_inner, Nobody.write, deletable, delete_leftover, login_user, inventory
- [**dropped_packages**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L848): {package that is uninstalled and only its settings stayed: its last script}, what dpkg still remembers.
  - volá: read, run
  - volajú ju: mark_leftovers, named_in
- [**mark_leftovers**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L854): "leftover" = the account of a program that is not here any more (owner, 0.9.76): of the system, no login, no password, no key, nothing runs under it and the distribution knows a program of that name that is not installed. An account made by hand for something else is never marked.
  - volá: dropped_packages, installed, programs, manager, run
  - volajú ju: users
- [**as_user**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L870): Run func() in a child process with the rights of this user: root must never write into a directory a user controls (a link there could lead anywhere). Returns (ok, text).
  - volajú ju: sys_fix, account_job, add_user, login_on, root_ways
- [**edit_keys**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L893): Runs as the user. Adds one line, or removes / pauses (# in front) / resumes the lines with one fingerprint, everything else stays as it is.
  - volá: key_line, parse_key
  - volajú ju: sys_fix, account_job, add_user, login_on
- [**clean_key**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L942): A new public key: exactly one, without options, strong enough. Returns the line to write.
  - volá: parse_key
  - volajú ju: ssh_keys, account_job, add_user, root_key_works, login_on
- [**ssh_sessions**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L950): The processes of sshd (always root) that hold the open connections of this account.
  - volá: read
  - volajú ju: disconnect, time_tick
- [**tell_sessions**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L962): One line for everybody who sits at this account. The terminal is held by the process of the person, so its owner is checked.
  - volá: read, tell_tty
  - volajú ju: own_cut, time_tick
- [**tell_tty**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L974)
  - volá: plain_frame
  - volajú ju: tell_sessions, kick_out
- [**started**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L985): When the process started, 0 = it is not there any more.
  - volá: read
  - volajú ju: time_tick
- [**disconnect**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L994): Closes the open ssh connections of the account (also with a root shell inside), so a stolen computer does not stay in (owner, 0.9.24). Only connections: services, cron and what was left running in the background go on. but = the connection that is just logging in.
  - volá: ssh_sessions
  - volajú ju: sys_fix, account_job, prog_inner, login_reset, own_cut, kick_out, time_tick, prog_who
- [**keys_as**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L1017): Who may write into .ssh of an account of the system: the account itself, or root when nobody else can reach any directory on the way.
  - volajú ju: sys_fix
- [**sys_fix**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L1034): An account of the system back to what the distribution has: no password, no shell, its SSH keys paused, out of the groups of administrators. Only what NetBox showed to the administrator (codes) and what is still so now. Never an account of a human, never its number: it would lose its files.
  - volá: users, last_admin, have, run, disconnect, as_user, keys_as, members, edit_keys
  - volajú ju: Agent.execute
- [**account_job**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L1078): Everything is checked here again, whatever NetBox says.
  - volá: users, lock_user, as_user, unlock_user, clean_key, have, run, edit_keys, disconnect, ssh_keys
  - volajú ju: Agent.execute
- [**add_user**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L1105): A new account of one person: own home directory, NO password (sudo asks for the code from the phone, see login_on). An account, a group or a directory that is already here is never touched. inner = an account of a program closed from outside (prog_add).
  - volá: clean_key, refresh_metadata, run_job_command, inside_set, run, as_user, manager, have, inside, edit_keys, last_uid
  - volajú ju: prog_add, Agent.execute
- [**prog_add**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L1163): An account of a program (owner, 0.9.56): no password, no key, no rights; inner = nobody logs in to it from outside.
  - volá: add_user, users
  - volajú ju: Agent.execute
- [**prog_inner**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L1177): Closes an account of a program from outside, or opens it again. What runs under it goes on, only SSH connections are closed.
  - volá: users, inside_set, last_admin, disconnect
  - volajú ju: Agent.execute
- [**root_password**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L1195): A new password of root. Only its hash comes here, the password itself never leaves NetBox. Nothing else of root is changed.
  - volá: read
  - volajú ju: Agent.execute
- [**sshd_text**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L1229)
  - volajú ju: root_ssh
- [**sshd_config**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L1233): What sshd really uses for root, {} = no sshd here or its configuration is wrong.
  - volá: run, have, manager
  - volajú ju: system, root_ssh, inside_set, Nobody.write, root_way_in, login_server
- [**match_for_root**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L1249): A file where PermitRootLogin yes is only for some addresses or users (Match): our file cannot win over it.
  - volá: read
  - volajú ju: root_ssh
- [**root_key_works**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L1262): "" or why root could not log in with a key: then the password must stay.
  - volá: read, clean_key
  - volajú ju: root_ssh
- [**reload_sshd**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L1285): True = the running sshd took it (or none runs and it is read at the start, ssh.socket).
  - volá: run
  - volajú ju: root_ssh, inside_set, Nobody.write, login_server
- [**root_ssh**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L1296): on = root only with a key (when a password was enough till now) and a message for who tries it, off = as the server has it itself. Never PermitRootLogin yes from here, "no" stays "no". Open sessions go on.
  - volá: write_sshd, reload_sshd, sshd_config, read, match_for_root, sshd_text, log, root_key_works, notice_frame, root_said
  - volajú ju: Agent.execute
- [**write_sshd**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L1337)
  - volajú ju: root_ssh, root_says_again, inside_set, Nobody.write
- [**root_said**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L1345): Is the message on the disk the one of this version?
  - volá: notice_frame
  - volajú ju: root_ssh, root_says_again
- [**root_says_again**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L1354): After an update of the agent the new text, where the message is on. sshd reads the file at every login, nothing is reloaded.
  - volá: read, root_said, write_sshd, notice_frame, log
  - volajú ju: Agent.contact
- [**inside**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L1369): Names of the accounts that are to be closed.
  - volá: read
  - volajú ju: users, add_user, inside_set, delete_user
- [**inside_text**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L1378)
  - volajú ju: inside_set
- [**inside_good**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L1383): Does sshd really refuse this account?
  - volá: sshd_for
  - volajú ju: users, inside_set
- [**inside_set**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L1389): Checked by sshd itself; when anything differs for the others, the file is put back. ValueError = nothing changed.
  - volá: inside_text, Agent.save, inside, read, sshd_config, write_sshd, Agent.__init__, sshd_for, reload_sshd, run, inside_good
  - volajú ju: add_user, prog_inner, delete_user
- [**Nobody.__init__**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L1434)
- [**Nobody.trouble**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L1438)
  - volá: log
  - volajú ju: Nobody.look
- [**Nobody.match**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L1444): The line Match, or ValueError with the reason why it cannot be here.
  - volá: openssh_version, read
  - volajú ju: Nobody.write
- [**Nobody.look**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L1457)
  - volá: read, Nobody.write, Nobody.trouble
- [**Nobody.really**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L1477)
  - volá: run
  - volajú ju: Nobody.write
- [**Nobody.write**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L1484)
  - volá: read, write_sshd, sshd_config, Nobody.match, notice_frame, Nobody.really, reload_sshd, run, users
  - volajú ju: Nobody.look
- [**lock_file**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L1521)
  - volá: read
  - volajú ju: lock_user, delete_user, backup_restore, unlock_user
- [**last_admin**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L1528)
  - volajú ju: sys_fix, prog_inner, lock_user, deletable, user_check
- [**root_way_in**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L1534): Root gets in over SSH with a key now, so a deleted last administrator does not close the server.
  - volá: sshd_config
  - volajú ju: deletable
- [**lock_user**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L1543): Password off and the account expired, so SSH keys do not work either. Nothing is deleted.
  - volá: Agent.save, last_admin, Agent.__init__, run, lock_file, read
  - volajú ju: account_job, delete_user
- [**delete_check**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L1555): The account may be deleted with its home: raises ValueError why not. Only /home/&lt;name>, a real directory of this very user.
  - volá: read
  - volajú ju: deletable, delete_user
- [**deletable**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L1574): (account, all accounts, passwd entry); ValueError when it may not be deleted whatever runs there.
  - volá: users, last_admin, delete_check, root_way_in
  - volajú ju: user_check, delete_user
- [**live_line**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L1585): False for a comment: group.conf of every Debian has an example with "admin". #include of sudo is no comment.
  - volajú ju: text_line, named_in
- [**program_links**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L1590): What runs under the account; "stop" = it cannot be deleted because of it.
  - volá: cron_line, cron_files, programs, read
  - volajú ju: account_links, delete_user, delete_leftover
- [**account_links**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L1604): [(kind, text)] everything on this server connected with the account. "stop" = it cannot be deleted because of it, the others are a warning.
  - volá: program_links, disk_links, run
  - volajú ju: user_check, delete_user
- [**acl_ids**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L1626): True when the ACL of the file names the user or the group.
  - volajú ju: disk_links
- [**text_line**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L1639): Number of the first line that uses the home, or in settings of the system names the account; 0 = none.
  - volá: live_line
  - volajú ju: disk_links
- [**disk_links**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L1655): One walk over all local disks: files of the user or of the group, rights by ACL, links into the home, scripts and settings that use it.
  - volá: cron_files, login_dir, acl_ids, text_line, read
  - volajú ju: account_links, delete_leftover
- [**outside_files**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L1708): Files elsewhere that go into the backup too: those of the account, links and files that use its home.
  - volajú ju: user_check, delete_user
- [**clean_text**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L1721)
  - volajú ju: user_check, only_new, delete_user, delete_leftover
- [**home_scripts**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L1728): Scripts and programs in the home, so that nobody loses work she did not know of.
  - volajú ju: user_check
- [**cron_files**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L1743)
  - volajú ju: program_links, disk_links, backup_make, only_new, delete_user
- [**kbytes**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L1747): Size of what goes into a backup.
  - volá: run
  - volajú ju: user_check, backup_make
- [**user_check**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L1753): Before an account is deleted: only looks. Lines "kind&lt;tab>text" for NetBox.
  - volá: deletable, last_admin, kbytes, account_links, outside_files, home_scripts, clean_text
  - volajú ju: Agent.execute
- [**backup_dir**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L1778): Only a directory nobody but root can change, all the way from /.
  - volajú ju: backup_make, delete_user, backup_file, cron_save, cron_restore
- [**backup_key**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L1800)
  - volajú ju: delete_user, backup_file, backup_job, Agent.execute
- [**cipher**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L1807)
  - volajú ju: tar_from, backup_files, backup_make, backup_restore
- [**backup_mac**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L1812)
  - volajú ju: backup_make, backup_file
- [**tar_from**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L1821): tar with the decrypted backup on its input. True = everything went well.
  - volá: cipher
  - volajú ju: backup_make, backup_job, backup_restore
- [**backup_files**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L1830): {"files": [[path, size, is it a script], ...], "total": n}: what is in a backup, nothing is written on the disk.
  - volá: cipher
  - volajú ju: backup_make, Agent.execute
- [**backup_make**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L1850): Returns {"path", "size", "mac"}; checked by reading it back and comparing with the disk.
  - volá: backup_dir, write_private, kbytes, cipher, tar_from, backup_files, cron_files, backup_mac, read
  - volajú ju: delete_user
- [**need_openssl**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L1889)
  - volá: have, refresh_metadata, run_job_command, manager
  - volajú ju: delete_user, backup_job, Agent.execute
- [**needed**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L1900)
  - volajú ju: delete_user, delete_leftover
- [**only_new**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L1906): "" = nobody has finished the first login and there is nothing but what every new account has; else what is there. Decides alone whether a backup may be left out, NetBox only asks for it.
  - volá: cron_files, clean_text
  - volajú ju: delete_user
- [**delete_user**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L1942): The account, its group, home, mail and cron are gone (owner, 0.9.7; NetBox asks for the PIN and 2FA), but first there is a checked backup; "fresh" = none, only for an account nobody has used yet (only_new). The work is done by userdel of the system. When anything is against it, the account stays as it was. Returns (status, text, backup).
  - volá: login_state, time_save, menu_forget, rights_forget, lock_file, Agent.save, write_private, deletable, needed, lock_user, have, delete_check, account_links, cron_files, inside, login_dir, Agent.__init__, run, backup_key, need_openssl, program_links, backup_dir, only_new, outside_files, backup_make, inside_set, unlock_user, log, last_uid, clean_text
  - volajú ju: Agent.execute
- [**named_in**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L2023): Settings that name the account, "file:line"; those of an uninstalled package do not count, only logrotate would complain about them every day.
  - volá: dropped_packages, owners, live_line, read
  - volajú ju: delete_leftover
- [**delete_leftover**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L2038): The empty account of a program that is not here any more (owner, 0.9.76). Everything is looked at again here; its files stay as they are, only their list is told. Returns (status, text).
  - volá: needed, disk_links, run, users, program_links, named_in, clean_text
  - volajú ju: Agent.execute
- [**backup_file**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L2068): The path of a backup this agent has made, nothing else can be opened or deleted. check = nobody has changed it.
  - volá: backup_dir, backup_mac, backup_key
  - volajú ju: backup_job, Agent.execute
- [**backup_job**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L2082): open = decrypted into a directory only root can enter; restore = the account comes back, locked; delete = the file is deleted.
  - volá: backup_file, need_openssl, backup_key, backup_restore, tar_from
  - volajú ju: Agent.execute
- [**backup_restore**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L2106)
  - volá: Agent.save, tar_from, cipher, run, Agent.__init__, lock_file, in_group
  - volajú ju: backup_job
- [**last_uid**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L2143)
  - volá: read
  - volajú ju: add_user, delete_user
- [**unlock_user**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L2148): Back to what it was before the lock: the old expiry date, the password only when there was one.
  - volá: run, lock_file
  - volajú ju: account_job, delete_user
- [**login_dir**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L2234)
  - volajú ju: disk_links, delete_user, pam_text, login_server, to_window, login_window
- [**login_state**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L2238): {"cover", "lang", "users": {name: {...}}}. change(state) edits it; the agent, sshd and the window may come at once, so it is locked.
  - volá: write_private, read
  - volajú ju: users, delete_user, login_good, login_states, login_server, to_window, login_apply, login_set, login_root, login_on, login_pin, login_reset, login_unblock, login_check, own_gate, own_cut, own_sync, own_check, own_choose, own_window, own_door, time_hold, time_tick, login_time, login_window, console_why, prog_who, rights_write, sudo_set, login_may, login_menu, root_ways, login_finish, Agent.own_have, Agent.own_late, Agent.own_told, Agent.own_take, Agent.own_switch, write_notice, options_text, write_root_hint
- [**write_private**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L2258): Whole or not at all.
  - volajú ju: backup_make, delete_user, login_state, login_server, etc_file, to_window, time_save, login_window, menus_save, rights_write, rights_forget, sudo_set, Agent.own_take
- [**members**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L2269)
  - volajú ju: sys_fix, login_good, login_states, in_group, login_root, own_gate, own_window, own_door, login_window, prog_who, login_menu
- [**pam_modules**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L2276): The directory of the PAM modules when everything needed is there, else "".
  - volajú ju: login_packages
- [**pam_text**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L2285): /etc/pam.d/sshd or sudo with our block in front of the usual password; everybody outside LOGIN_GROUP jumps over it.
  - volá: login_dir
  - volajú ju: login_server
- [**login_sshd_text**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L2318)
  - volajú ju: login_server
- [**sshd_for**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L2333): What sshd really uses for this user.
  - volá: run
  - volajú ju: inside_good, inside_set, login_good, login_server
- [**login_good**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L2342): "" or what is wrong with the protection of this account: sshd and PAM as they really are.
  - volá: sshd_for, members, read, login_state
  - volajú ju: users, login_root, login_on, prog_who, sudo_set, login_finish
- [**login_states**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L2366): {user: state} for NetBox: setup = waits for the PIN, open = the PIN is allowed, ready = the code is on, broken = somebody changed the server.
  - volá: times, members, login_state
  - volajú ju: users, Agent.contact
- [**openssh_version**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L2376)
  - volajú ju: Nobody.match, login_server
- [**login_packages**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L2385): The module for the code and the program for the QR code. No other package may change by it.
  - volá: refresh_metadata, run, run_job_command, pam_modules, have
  - volajú ju: login_server
- [**login_settings**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L2403): (cover, lang, hours a code is remembered at a login from one address, hours before sudo asks again)
  - volajú ju: login_set, login_on
- [**login_server**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L2411): own = sudo and sshd ask for the own PIN too, None = as it is now. The server part. Checked by sshd itself; when anything differs for root, all files are put back.
  - volá: login_packages, write_private, reload_sshd, sshd_for, login_dir, read, run, etc_file, manager, openssh_version, sshd_config, pam_text, log, login_sshd_text, login_state
  - volajú ju: login_apply, prog_who, Agent.own_switch
- [**etc_file**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L2464): sshd, sudo and PAM skip or never look at a name like this, so a half written file is never used.
  - volá: write_private
  - volajú ju: login_server, rights_write, write_root_hint
- [**in_group**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L2471)
  - volá: run, members
  - volajú ju: backup_restore, to_window, login_root, own_gate, own_door, time_hold, prog_who, login_finish
- [**to_window**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L2477): From now on the key of this account opens only the window. The plain /bin/sh starts no .bashrc; the own shell comes back at the end.
  - volá: login_state, write_private, forget_sudo, run, login_dir, in_group
  - volajú ju: login_on, login_reset
- [**forget_sudo**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L2493): sudo asks for a code again at once.
  - volá: have, run
  - volajú ju: to_window, login_root, login_on, Agent.own_take
- [**login_user**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L2499): The account of a person this may be done with, everything checked here again.
  - volá: users
  - volajú ju: login_root, login_on, login_pin, login_reset, login_unblock, login_time
- [**login_apply**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L2512)
  - volá: login_server, login_state
  - volajú ju: login_set, login_on
- [**login_set**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L2517): How long the server remembers a code. Only where some login with a code already is.
  - volá: login_settings, login_apply, login_state
  - volajú ju: Agent.execute
- [**login_root**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L2529): May this person become root (sudo -i with a code)? Only for an account with a code, so nobody gets there with a password alone.
  - volá: in_group, forget_sudo, foreign_rules, login_user, members, login_good, manager, parse_sudo, login_state, run
  - volajú ju: Agent.execute
- [**login_on**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L2552): Key + code from the phone for one account. The key is added last, so it never works without the protection.
  - volá: login_settings, login_good, clean_key, login_user, to_window, as_user, login_state, forget_sudo, login_apply, edit_keys, ssh_keys
  - volajú ju: Agent.execute
- [**login_pin**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L2583): The first login is allowed for a day. The window asks for the PIN once, only its slow hash comes here; empty = an older NetBox, there the PIN opened the key.
  - volá: login_state, login_user
  - volajú ju: Agent.execute
- [**login_reset**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L2605): A lost phone: the old code ends at once, the key opens only the window again and it waits until NetBox allows it.
  - volá: to_window, login_user, login_state, disconnect
  - volajú ju: Agent.execute
- [**login_unblock**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L2617): Five wrong codes: the administrator does not have to wait 15 minutes. The code, the key and the PIN stay.
  - volá: login_state, time_tick, login_user
  - volajú ju: Agent.execute
- [**totp**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L2630)
  - volajú ju: login_window
- [**pin_hash**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L2636)
  - volajú ju: own_right, own_choose, login_window
- [**login_check**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L2640): Called by PAM as root for one login (PAM_USER). gate: has she a code at all; bad: count the try; good: last word, nobody passes while blocked. The texts are printed only by the gate: sshd shows them above the question, after a refusal most versions lose them.
  - volá: login_state, my_sshd, own_check, own_stale, time_open, plain_frame, login_coded, login_known, time_hold, kick_out, times, time_cut, log, own_sync
  - volajú ju: own_window, main
- [**own_old**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L2733): Is it from yesterday or older? Never while NetBox does not answer.
  - volá: read
  - volajú ju: own_stale
- [**own_stale**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L2742): No PIN of today: cancelled, never chosen or from yesterday.
  - volá: own_old
  - volajú ju: login_check, own_gate, own_window, own_door
- [**own_gate**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L2747): Who has no PIN of today is in NEWPIN_GROUP, so sshd lets her only to own_door (owner, 0.9.45: WinSCP got in with the code alone).
  - volá: login_state, members, log, own_stale, in_group
  - volajú ju: time_tick, Agent.own_take
- [**own_cut**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L2756): Reset PIN closes what is open (owner, 0.9.49): the one inside may be a thief. Who is just logging in stays, no PIN lets her only to the window.
  - volá: login_state, log, tell_sessions, disconnect, my_sshd
  - volajú ju: Agent.own_take
- [**own_sync**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L2767): What another server or NetBox knows newer, right now. The users after it.
  - volá: login_state, Agent.__init__, load_conf
  - volajú ju: login_check, own_choose, own_window, own_door, login_window
- [**own_right**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L2776)
  - volá: pin_hash
  - volajú ju: own_check, own_why, own_window
- [**my_sshd**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L2781): [pid, start] of the connection this process belongs to, [] = none. The one of root, a person cannot make such a process.
  - volá: read
  - volajú ju: login_check, own_cut, login_coded, own_check, own_window
- [**login_known**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L2797): This address has logged in with this very PIN and the code in the last hours (chosen in NetBox). A new PIN ends it, so it never goes over to the next day.
  - volajú ju: login_check
- [**login_coded**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L2803): This very connection has shown the right code in the last two minutes, only the PIN was wrong.
  - volá: my_sshd
  - volajú ju: login_check
- [**own_check**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L2809): The PIN after the right code (sshd) or alone (sudo).
  - volá: own_right, login_state, my_sshd
  - volajú ju: login_check
- [**own_easy**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L2830)
  - volajú ju: own_why
- [**own_many**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L2838): How many last PINs must not come again: 3 to 12, chosen in NetBox for all or for this account (owner, 0.9.50).
  - volajú ju: own_choose
- [**own_why**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L2843): "" or why this PIN cannot be chosen (a key of WORDS["own_why"]). The last PIN is not known here, only its hash, so its neighbours are tried. After "Reset PIN" there is no own one, the cancelled is the first of the recent.
  - volá: own_easy, own_right
  - volajú ju: own_choose
- [**own_choose**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L2858): Asked until it is good, twice the same. Saved here and at once carried by NetBox to the other servers.
  - volá: login_state, own_sync, own_why, plain_frame, own_many, pin_hash
  - volajú ju: own_window, login_window
- [**own_window**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L2882): After the first login of the day (/etc/profile.d) or by hand. Runs as root through one rule of sudo, takes nothing from the command line. 3 = the person did not finish it, the login ends.
  - volá: login_state, own_stale, my_sshd, own_choose, members, own_right, login_check, plain_frame, own_sync
  - volajú ju: own_door, main
- [**own_door**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L2926): The only thing sshd starts for an account without the PIN of today. 0 = she has it now and goes on to what she wanted. WinSCP and every other program without a terminal cannot show the window, so they end here.
  - volá: login_state, in_group, own_stale, own_window, members, read, own_sync, plain_frame
  - volajú ju: main
- [**kick_out**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L2951)
  - volá: tell_tty, disconnect
  - volajú ju: login_check
- [**times**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L2965)
  - volá: read
  - volajú ju: login_states, login_check, time_save, time_tick, login_time, login_window, write_root_hint
- [**time_save**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L2973)
  - volá: times, write_private
  - volajú ju: delete_user, login_time
- [**time_open**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L2983): The window that is open now, or None.
  - volajú ju: login_check, time_tick, login_time, login_window, write_root_hint
- [**time_cut**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L2988): When the open connections end (or have ended) after the last window; 0 = there was none.
  - volajú ju: login_check, time_tick, login_time
- [**time_say**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L2993): A time as people there write it: eu 30.12.2026 14:30, us 12/30/2026 2:30 PM.
  - volajú ju: time_until, time_text, time_tick
- [**time_until**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L3002): The end of a window: only the hour when it is soon.
  - volá: time_say
  - volajú ju: time_tick, write_root_hint
- [**time_why**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L3007)
  - volajú ju: time_text
- [**refused_text**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L3018): What the window says when it lets nobody in: title, one sentence, label and value, what to do. Red frame, green inside (owner, 0.9.31).
  - volá: notice_frame
  - volajú ju: time_text, blocked_text
- [**show**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L3030): The frame is not ASCII and sudo may start us with any locale.
  - volajú ju: login_window
- [**call_whom**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L3036)
  - volajú ju: time_text, blocked_text
- [**time_text**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L3040)
  - volá: refused_text, call_whom, time_say, time_why
  - volajú ju: login_window
- [**blocked_text**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L3048)
  - volá: refused_text, call_whom
  - volajú ju: login_window
- [**time_wait**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L3053): PuTTY closes its window at once, so there must be time to read it.
  - volajú ju: login_window
- [**time_hold**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L3064): closed: the key opens only the window. The shell goes first and comes back last, bash would read .bashrc of the person before the window.
  - volá: login_state, in_group, run
  - volajú ju: login_check, time_tick, login_window
- [**time_tick**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L3084): Opens and closes the accounts, says when the time ends and disconnects.
  - volá: own_gate, write_root_hint, times, login_state, time_cut, time_open, time_hold, tell_sessions, log, ssh_sessions, started, time_until, disconnect, time_say
  - volajú ju: login_unblock, time_keeper, login_time, main
- [**time_keeper**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L3122)
  - volá: time_tick, log
  - volajú ju: daemon
- [**plain**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L3136): Only what every console can show.
  - volajú ju: login_time
- [**login_time**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L3142): The calendar of one account; "time": None = no calendar, open always.
  - volá: time_save, time_tick, login_user, login_state, plain, time_open, time_cut, times
  - volajú ju: Agent.execute
- [**login_window**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L3169): The only thing a key opens before the code from the phone is on. Runs as root through one rule of sudo, takes nothing from the command line.
  - volá: have, write_private, login_state, login_finish, show, time_wait, time_hold, own_choose, members, plain_frame, times, time_open, time_text, blocked_text, login_dir, pin_hash, totp, own_sync
  - volajú ju: main
- [**menus**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L3260): {account of a program: {"people", "restart", "log"}}
  - volá: read
  - volajú ju: users, menu_forget, prog_who, menu_items
- [**menus_save**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L3269)
  - volá: write_private
  - volajú ju: menu_forget, prog_who
- [**menu_forget**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L3273): The account is deleted: a new one of this name must not get anything.
  - volá: menus, menus_save
  - volajú ju: delete_user
- [**console_why**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L3281): "" or why nobody may enter this account from the menu. Asked again at every entry.
  - volá: have, parse_sudo, level_of, login_state, run, groups_of, read
  - volajú ju: prog_who, login_menu
- [**unit_why**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L3300): "" or why this service is never in the menu. Another name of a protected one does not help.
  - volá: run
  - volajú ju: prog_who, sudo_set, login_may, login_menu
- [**prog_who**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L3310): Who may enter an account of a program and what else those people may do; always the whole list. A person who is here for the first time loses her shell and gets the menu for good: to take her out of the list never opens more.
  - volá: login_state, menus, menus_save, console_why, unit_why, login_server, disconnect, level_of, members, login_good, groups_of, foreign_rules, in_group, parse_sudo, run
  - volajú ju: Agent.execute
- [**menu_items**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L3350): [(what, account or service)] this person may do right now.
  - volá: rights, menus
  - volajú ju: login_menu
- [**rights**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L3368): {person: {"restart": [services], "log": [services], "update": bool, "reboot": bool}}
  - volá: read
  - volajú ju: users, menu_items, foreign_rules, rights_write, rights_forget, sudo_set, login_may, options_text
- [**right_commands**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L3377): What sudo lets through, exactly these words.
  - volajú ju: foreign_rules, rights_write
- [**foreign_rules**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L3391): The rules of sudo without our own ones.
  - volá: right_commands, rights
  - volajú ju: users, login_root, prog_who, sudo_set
- [**rights_write**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L3401): The file of sudo is always exactly what rights.json says; a change made there by hand is gone at the next contact.
  - volá: read, write_private, etc_file, run, login_state, right_commands, rights
  - volajú ju: rights_forget, sudo_set, Agent.contact
- [**rights_forget**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L3416)
  - volá: rights, write_private, rights_write, log
  - volajú ju: delete_user
- [**sudo_set**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L3426): The rights of one person, always the whole list.
  - volá: rights, write_private, write_root_hint, rights_write, login_good, level_of, groups_of, foreign_rules, manager, unit_why, login_state, parse_sudo, root_ways, run
  - volajú ju: Agent.execute
- [**show_log**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L3464)
  - volá: menu_note, run
  - volajú ju: login_may, login_menu
- [**person_update**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L3470): All packages, nothing is asked. It writes into a file and has no terminal, so it goes on when the person is disconnected in the middle.
  - volá: menu_note, yes, plain_frame, load_conf, read
  - volajú ju: login_may, login_menu
- [**login_may**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L3503): sudo AGENT --may …: a log or an update for the person who called sudo. The rule of sudo has let through only her own ones, here it is judged again.
  - volá: login_state, show_log, person_update, plain_frame, unit_why, rights
  - volajú ju: main
- [**menu_note**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L3518): One record in the journal, the agent sends it to the audit.
  - volajú ju: show_log, person_update, console, login_menu
- [**menu_event**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L3524)
  - volajú ju: parse_events
- [**console**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L3534): A console of the account in a terminal of its own, so what stays running there never reaches the menu.
  - volá: menu_note
  - volajú ju: login_menu
- [**login_menu**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L3548): The only thing sshd starts for a person of the menu. Runs as root through one rule of sudo, takes nothing from the command line.
  - volá: login_state, menu_items, members, plain_frame, console, console_why, show_log, unit_why, person_update, read, menu_note, run
  - volajú ju: main
- [**root_runs**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L3610): [(who runs it, path)] of files that root starts by itself: services and cron.
  - volá: run, read
  - volajú ju: root_ways
- [**root_ways**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L3643): {account: ["who: path"]}: what root runs and this account can change, so its console is a way to root. Shown in NetBox before somebody is let in.
  - volá: root_runs, login_state, as_user, groups_of
  - volajú ju: sudo_set, inventory
- [**login_finish**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L3675): Out of the window: from the next login on the key and the code are asked.
  - volá: login_state, login_good, in_group, run, plain_frame
  - volajú ju: login_window
- [**services**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L3694)
  - volá: run
  - volajú ju: inventory
- [**ports**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L3706)
  - volá: run
  - volajú ju: inventory
- [**no_secrets**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L3726): A whole command for NetBox without passwords: rather too much is hidden than too little.
  - volajú ju: crons, cron_texts, cron_work, cron_drop
- [**cron_problem**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L3738): Is what should start really there? "missing NAME", "not_exec NAME" or "". Only when it is sure.
  - volajú ju: crons
- [**cron_places**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L3764): [(file, account or "" when the line has its own column with it)]
  - volajú ju: crons, cron_texts, cron_foreign, cron_notes, cron_save, package_stamp
- [**crons**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L3772): Everything that starts by cron, with all it leads to.
  - volá: cron_places, read, no_secrets, cron_problem
  - volajú ju: cron_texts, inventory
- [**cron_texts**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L3809): The text of every file of cron as "cat" shows it, /etc/crontab first (owner, 0.9.68); only passwords are hidden. lines = the commands that may be deleted from NetBox (cron_drop): number of the line, account, what is wrong with it, name when it is from NetBox.
  - volá: crons, cron_known, cron_notes, cron_places, read, no_secrets
  - volajú ju: inventory
- [**cron_when_ok**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L3844)
  - volajú ju: cron_entries
- [**cron_entries**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L3856): Only checked values: [{name, when, user, command, replace}]
  - volá: cron_when_ok
  - volajú ju: cron_work, cron_drop
- [**empty_group**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L3873): Only root is in it (staff of /usr/local on Debian): its right to write gives nobody anything.
  - volajú ju: root_only
- [**root_only**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L3882): Nobody but root can change this file or exchange it, all the way from /.
  - volá: empty_group
  - volajú ju: cron_program
- [**cron_program**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L3895): (words with the full path of the program, "") or (None, why not)
  - volá: root_only
  - volajú ju: cron_work
- [**cron_read**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L3923)
  - volajú ju: cron_foreign, cron_notes, cron_ours, cron_work, cron_hash, cron_save, cron_drop
- [**cron_foreign**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L3928): [(file, number of the line, when, user, command)] of all lines but ours
  - volá: cron_places, cron_read
  - volajú ju: cron_known, cron_work
- [**cron_known**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L3941): cron_foreign and the name of our line at the end, "" = written by hand or left by a program. Without the file of the basic equipment.
  - volá: cron_foreign, cron_ours
  - volajú ju: cron_texts, cron_drop
- [**cron_notes**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L3947): The lines with # in the same form (owner, 0.9.74), without "## name ##" and the headings of our own lines.
  - volá: cron_places, cron_ours, cron_read
  - volajú ju: cron_texts, cron_drop
- [**cron_words**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L3957): The words of a line with one program (what goes to a file is left out), None = something more complicated.
  - volajú ju: cron_work
- [**cron_same_program**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L3963): The same program, and for a script the same script.
  - volajú ju: cron_work
- [**cron_ours**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L3969): {name: number of the line "## name ##"} of our lines in CRON_TABLE; the command is on the next one
  - volá: read, cron_read
  - volajú ju: cron_known, cron_notes, cron_work, cron_save, cron_drop
- [**cron_join**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L3980): The text of CRON_TABLE with our part at one place, where it was before or at the end. Other lines stay as they are, but for drop.
  - volajú ju: cron_work
- [**cron_work**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L3998): (what would change here, {file: its new text}). Nothing is changed. digest = exactly this, cron_apply does nothing else. The new texts stay on the server, they are never sent to NetBox.
  - volá: cron_entries, cron_join, read, cron_ours, cron_program, cron_hash, cron_foreign, cron_words, have, no_secrets, cron_read, cron_same_program, installed
  - volajú ju: cron_plan, cron_apply
- [**cron_plan**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L4055)
  - volá: cron_work
  - volajú ju: Agent.execute
- [**cron_text**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L4059)
  - volajú ju: cron_apply, Agent.execute
- [**cron_write**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L4064): The whole new file or nothing; owner and rights stay. Cron skips names with a dot, so it never reads a half of it.
  - volajú ju: cron_save, cron_restore
- [**cron_hash**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L4080)
  - volá: cron_read
  - volajú ju: cron_work, cron_save, cron_restore
- [**cron_save**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L4084): (name of the copy, "" or why not): a copy of the whole cron, then the new files, all or none
  - volá: put, cron_read, cron_places, backup_dir, cron_write, cron_hash, cron_ours
  - volajú ju: cron_drop, cron_apply
- [**cron_drop**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L4101): One line of cron goes away (owner, 0.9.73), a command with the "## name ##" right above it, a line with # alone. Only a line NetBox has shown and only when it is still there the same; never run-parts of the system, and a line from NetBox only when NetBox does not want it here any more. What the line started stays on the server.
  - volá: cron_save, put, no_secrets, cron_read, cron_known, cron_notes, cron_entries, cron_ours
  - volajú ju: Agent.execute
- [**cron_apply**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L4132): (status, text, name of the copy)
  - volá: cron_work, cron_save, put, cron_text
  - volajú ju: Agent.execute
- [**cron_restore**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L4146): Back before the last change from NetBox. Only files nobody has changed since then.
  - volá: put, backup_dir, cron_write, cron_hash
  - volajú ju: Agent.execute
- [**package_stamp**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L4169): When the list of installed packages and cron were last written: a change made by hand is seen at the next contact.
  - volá: cron_places
  - volajú ju: Agent.send_inventory, Agent.packages_changed
- [**inventory**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L4180)
  - volá: refresh_metadata, system, packages, software, users, services, ports, crons, cron_texts, root_ways, reboot_required
  - volajú ju: Agent.send_inventory, main
- [**safe_command**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L4196): A command for NetBox: never a password or another secret.
  - volajú ju: sudo_event
- [**parse_sudo_line**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L4217): (user, reason of a refusal or "", target user, command) or None
  - volajú ju: sudo_event
- [**sudo_event**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L4223)
  - volá: parse_sudo_line, safe_command
  - volajú ju: parse_events
- [**parse_events**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L4249): Records of the journal -> events. A user can write anything into the journal (logger -t sudo), so only the fields added by journald itself (_UID, _EXE, _PID) decide whether a record is real. units = the services whose start and stop is reported.
  - volá: group_events, sudo_event, menu_event
  - volajú ju: Agent.send_events
- [**group_events**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L4304): The same thing more times in ten minutes = one event with a count; refused logins once for an address and hour.
  - volajú ju: parse_events
- [**read_journal**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L4329): (records after the last read one, new cursor). The first time the last day.
  - volá: have, run
  - volajú ju: Agent.send_events
- [**units_of**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L4351): {service: user} of the services that run under these accounts
  - volá: run, show_units
  - volajú ju: programs, Agent.send_events
- [**show_units**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L4358)
  - volá: run
  - volajú ju: units_of, programs
- [**since**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L4366): Unix time of the start of a running service, 0 = it does not run
  - volajú ju: programs
- [**programs**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L4374): {account: [what runs under it]}: services, other processes and cron
  - volá: units_of, cron_line, show_units, since, run, read
  - volajú ju: mark_leftovers, program_links, Agent.send_events
- [**cron_line**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L4402): (when, command without secrets) or None; user = the line has a column with the user (files in /etc)
  - volajú ju: program_links, programs
- [**good_dir**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L4423): Only a real directory of a program, never the whole system.
  - volajú ju: Agent.send_events
- [**scan_dir**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L4432): {file: "time size"}; links are not followed
  - volajú ju: Agent.send_events
- [**file_events**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L4451): What is different from the last look.
  - volajú ju: Agent.send_events
- [**job_command**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L4467): The command of an update job. names from NetBox are used only when they are in OUR list of updates.
  - volá: manager, native_arch
  - volajú ju: Agent.execute
- [**dist_plan**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L4489): What apt-get dist-upgrade would do, nothing is changed: (packages to remove, readable text).
  - volá: run
  - volajú ju: Agent.execute
- [**dist_command**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L4507): Packages may be removed only when the admin saw and approved exactly these; None = the plan is different now.
  - volajú ju: Agent.execute
- [**installed**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L4521): {package: the roles it has by the distribution (Provides)}
  - volá: manager, run
  - volajú ju: kernel_missing, mark_leftovers, cron_work, source_set, base_plan
- [**in_repositories**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L4529)
  - volá: manager, run
  - volajú ju: other_name, source_set, base_plan
- [**can_install**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L4535): Everything this server can really install, with what it does: "name&lt;tab>summary" on a line. NetBox offers only that (owner, 0.9.65). It is read from the lists the server already has, nothing is downloaded.
  - volá: manager, run
  - volajú ju: Agent.send_offers
- [**other_name**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L4568): (the package this name means here, [similar ones when it is not sure])
  - volá: manager, in_repositories, run
  - volajú ju: base_plan
- [**simulate**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L4582): What the package manager would do: (possible, [removed packages]). Conflicts are known by the distribution, not by us.
  - volá: run
  - volajú ju: source_set, base_plan, base_apply
- [**owners**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L4596): The packages a file belongs to. /usr/bin/x may be written down as /bin/x.
  - volá: run
  - volajú ju: named_in, find_package, drop_plan
- [**find_package**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L4609): (packages, path): a package, a program and a service of this name on this server. All of them: nginx may be only a cover of nginx-light.
  - volá: run, owners
  - volajú ju: drop_plan
- [**removal**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L4617): (possible, [what goes]) of apt-get remove; a removal that would install something else is not the one that was wanted.
  - volá: run
  - volajú ju: drop_plan, base_apply
- [**protected**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L4623): Which of these packages have to stay.
  - volá: run
  - volajú ju: drop_plan
- [**drop_plan**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L4630): All packages that would go away; nothing is changed. What cannot go stays and the reason is in the notes.
  - volá: removal, find_package, protected, owners
  - volajú ju: base_plan
- [**base_params**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L4661): The wish from NetBox, everything checked again here.
  - volajú ju: source_params, base_plan
- [**other_ntpdate**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L4675): A line with ntpdate somebody already has in cron.
  - volá: read
  - volajú ju: base_plan
- [**repositories**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L4689): [(address, origin, own archive of the distribution)] as apt itself knows them; the origin is from the signed Release file.
  - volá: run, os_release
  - volajú ju: mirror_plan, source_set, base_plan
- [**mirror_plan**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L4700): {"from": [addresses], "to": address} or {}
  - volá: manager, native_arch, repositories, os_release
  - volajú ju: base_plan
- [**release_dates**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L4718): {suite: date of its Release file} of the own archive of the distribution
  - volá: read, os_release
  - volajú ju: set_mirror
- [**write_apt**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L4731)
  - volajú ju: set_mirror, source_disable, source_set
- [**set_mirror**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L4739): Change the address and try it; when anything is wrong the old files are back. Returns (ok, text).
  - volá: refresh_metadata, release_dates, read, write_apt
  - volajú ju: base_apply
- [**source_params**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L4772): The source from NetBox, everything checked again here.
  - volá: base_params, os_release
  - volajú ju: source_set
- [**source_files**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L4790)
  - volajú ju: source_disable, source_set
- [**source_disable**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L4794)
  - volá: read, source_files, write_apt
  - volajú ju: source_set, source_off
- [**source_set**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L4801): Add the source, or put everything back when it does not work. Returns (status, text, source is on).
  - volá: source_params, write_apt, refresh_metadata, installed, simulate, run_job_command, manager, source_files, read, source_disable, repositories, in_repositories
  - volajú ju: Agent.execute
- [**source_off**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L4857): The source is switched off, not deleted; installed packages stay.
  - volá: source_disable
  - volajú ju: Agent.execute
- [**base_plan**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L4866): What is missing here and what is in the way; nothing is changed.
  - volá: base_params, mirror_plan, kernel_missing, installed, other_ntpdate, simulate, in_repositories, other_name, manager, have, read, time_cron, drop_plan, repositories, run
  - volajú ju: base_apply, Agent.execute
- [**base_text**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L4943)
  - volajú ju: base_apply, Agent.execute
- [**time_cron**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L4950)
  - volajú ju: base_plan, base_apply
- [**base_apply**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L4955): Exactly what NetBox showed. The time daemon goes away only after ntpdate really got an answer from the server.
  - volá: base_plan, run_job_command, set_mirror, removal, simulate, base_text, manager, time_cron
  - volajú ju: Agent.execute
- [**run_job_command**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L5003): Run the package manager; progress(output so far) every 10 s, so NetBox sees the server is alive.
  - volá: tail
  - volajú ju: add_user, need_openssl, login_packages, source_set, base_apply, Agent.execute
- [**tail**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L5024)
  - volajú ju: run_job_command, tail_or_empty
- [**NoRedirect.redirect_request**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L5034)
- [**Agent.__init__**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L5039)
  - volá: yes
  - volajú ju: inside_set, lock_user, delete_user, backup_restore, own_sync, main
- [**Agent.download**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L5050)
  - volá: machine_id
  - volajú ju: Agent.self_update
- [**Agent.post**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L5056)
  - volá: machine_id
  - volajú ju: Agent.own_pins, Agent.send_offers, Agent.send_inventory, Agent.handle, Agent.execute, Agent.send_events, Agent.refused, Agent.take_token, Agent.checkin
- [**Agent.own_pins**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L5064): The own PINs of the persons, both ways. answer = it came with the check-in; have = what was asked with.
  - volá: Agent.own_have, Agent.own_take, Agent.post
- [**Agent.own_have**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L5072): ({account: time of its PIN}, {account: PIN that NetBox does not know yet})
  - volá: login_state
  - volajú ju: Agent.own_pins, Agent.checkin
- [**Agent.own_late**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L5079): {account: time} who logged in with an old PIN or none and no window came in a minute: WinSCP. NetBox writes a mail.
  - volá: login_state
  - volajú ju: Agent.checkin
- [**Agent.own_told**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L5084)
  - volá: login_state
  - volajú ju: Agent.checkin
- [**Agent.own_take**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L5093)
  - volá: write_private, own_gate, login_state, forget_sudo, own_cut
  - volajú ju: Agent.own_pins, Agent.checkin
- [**Agent.own_switch**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L5127): NetBox says whether this server asks for own PINs; the files of sshd and sudo are changed like at the first person.
  - volá: login_state, write_root_hint, login_server, log, read
  - volajú ju: Agent.contact
- [**Agent.starting**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L5145): After the start until the first answer of NetBox, five minutes at most: the network is just coming up, so it is tried all the time (owner, 0.9.37).
  - volajú ju: Agent.checkin
- [**Agent.back**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L5149): The server was rebooted from NetBox and this is the first contact after it: NetBox learns that before anything else.
  - volá: boot_id, read
  - volajú ju: Agent.contact
- [**Agent.send_offers**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L5159): What can be installed here, only when it changed. Without it NetBox works too.
  - volá: can_install, log, Agent.post
  - volajú ju: Agent.send_inventory
- [**Agent.send_inventory**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L5174)
  - volá: package_stamp, inventory, Agent.post, Agent.send_offers, log
  - volajú ju: Agent.execute, Agent.contact
- [**Agent.handle**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L5185)
  - volá: Agent.post, after_reboot, Agent.save, put, log, Agent.execute, read, run, boot_id, tail_or_empty
  - volajú ju: Agent.contact
- [**Agent.self_update**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L5232): Replace this file by the version bundled in the plugin. It is installed only when the new one can talk to NetBox.
  - volá: Agent.download, put
  - volajú ju: Agent.execute
- [**Agent.save**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L5257)
  - volajú ju: inside_set, lock_user, delete_user, backup_restore, Agent.handle, Agent.execute, Agent.contact, Agent.send_events, Agent.checkin
- [**Agent.execute**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L5264)
  - volá: refresh_metadata, run_job_command, Agent.post, Agent.send_inventory, Agent.self_update, yes, may_reboot, base_plan, dist_plan, job_command, add_user, source_set, source_off, cron_plan, manager, base_apply, dist_command, packages, log, login_on, root_password, cron_text, cron_apply, cron_restore, cron_drop, root_ssh, base_text, login_set, prog_who, sudo_set, sys_fix, prog_add, prog_inner, user_check, delete_leftover, delete_user, need_openssl, Agent.save, backup_files, backup_job, backup_file, backup_key, account_job, login_pin, login_reset, login_unblock, login_root, login_time
  - volajú ju: Agent.handle
- [**Agent.packages_changed**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L5396): Somebody installed or removed something. While it is still being written, the next contact is early enough.
  - volá: package_stamp
  - volajú ju: Agent.contact
- [**Agent.contact**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L5401): One contact with NetBox; returns seconds to the next one.
  - volá: Agent.say, login_states, root_says_again, write_root_hint, Agent.checkin, Agent.take_token, Agent.back, Agent.own_switch, Agent.packages_changed, Agent.send_inventory, Agent.save, rights_write, write_notice, Agent.refused, Agent.handle, log, Agent.send_events, yes
- [**Agent.send_events**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L5451): Logins, sudo, services and changed files since the last time. The place in the journal moves only after NetBox has them.
  - volá: read_journal, parse_events, programs, Agent.post, Agent.save, good_dir, read, units_of, scan_dir, file_events
  - volajú ju: Agent.contact
- [**Agent.say**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L5485)
  - volá: log
  - volajú ju: Agent.contact, Agent.refused, Agent.checkin
- [**Agent.refused**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L5490)
  - volá: Agent.say, save_conf, Agent.post, os_release
  - volajú ju: Agent.contact
- [**Agent.take_token**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L5512): A new token made in NetBox. Both are valid until the new one is used, so it is saved first and then tried.
  - volá: save_conf, Agent.post, log
  - volajú ju: Agent.contact
- [**Agent.checkin**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L5528): With a stamp: a number that only grows. When a smaller one comes, NetBox knows that the server was restored from an old copy.
  - volá: Agent.post, Agent.own_told, Agent.own_have, Agent.own_late, Agent.own_take, yes, Agent.starting, Agent.save, read, Agent.say
  - volajú ju: Agent.contact
- [**notice_frame**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L5555): The text in a frame, the first line is the title. border, inside = numbers of colours. The colours are only from here, control characters from the text are thrown away.
  - volajú ju: root_ssh, root_said, root_says_again, Nobody.write, refused_text, plain_frame, write_notice
- [**plain_frame**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L5569): EVERY message of the agent for a person has a frame (owner, 0.9.61); only questions, lists to choose from and the QR code have none. No colours: sshd does not let them through before the login, and only ASCII: ssh without UTF-8 would print numbers. head = the first line is a title.
  - volá: notice_frame
  - volajú ju: tell_tty, login_check, own_choose, own_window, own_door, login_window, person_update, login_may, login_menu, login_finish, options_text, write_root_hint
- [**write_notice**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L5582): The notice people see after they log in (pam_motd reads /etc/motd.d). Only this one file of the agent; "" = empty file, nothing is shown. /etc/motd, the text of the distribution and sshd are never touched.
  - volá: notice_frame, login_state, log
  - volajú ju: Agent.contact
- [**options_text**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L5610): The command "menu" of a login shell (owner, 0.9.59): what this account may do here, chosen by a number. Only a list, it gives no right: it starts the ordinary sudo of the person, with the PIN. Names come from NetBox and are checked again.
  - volá: login_state, read, plain_frame, rights
  - volajú ju: write_root_hint
- [**write_root_hint**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L5646): After the login: how to become root, only for the persons who may ("su root" wants the password from the envelope). One small file for sh.
  - volá: options_text, login_state, time_open, plain_frame, read, times, etc_file, time_until, log
  - volajú ju: time_tick, sudo_set, Agent.own_switch, Agent.contact
- [**tail_or_empty**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L5672)
  - volá: tail
  - volajú ju: Agent.handle
- [**explain**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L5679)
  - volajú ju: daemon, main
- [**start_early**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L5688): Till 0.9.36 the unit waited for network-online.target, after a boot that may be two minutes. The agent tries on its own until the network is there.
  - volá: read, put, run
  - volajú ju: daemon
- [**daemon**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L5697)
  - volá: log, start_early, time_keeper, explain
  - volajú ju: main
- [**main**](https://github.com/ArK761/Netbox_LinuxAgent/blob/0.9.76/netbox_linux_agent/agent_dist/netbox-linux-agent#L5722)
  - volá: load_conf, Agent.__init__, daemon, save_conf, time_tick, login_check, login_may, run, own_window, own_door, login_menu, login_window, inventory, explain

</details>

## 9. Kontrola inou AI


Si skúsený kontrolór kódu a bezpečnosti. Dostávaš celý program: plugin do NetBoxu 4.7 (Django) a agenta, ktorý beží na Linux serveroch ako root. Kód je v tomto repozitári, verzia 0.9.76.

**Porovnaj tento súbor a [MAP.md](MAP.md) so skutočným kódom a hľadaj chyby.** Mape never, platí kód. Ak niektorý súbor nemáš alebo sa ti nenačítal celý, povedz to hneď a nehádaj, čo v ňom je.

Hľadaj:
1. **Bezpečnosť:** ako sa niekto dostane k rootovi, k cudziemu účtu, kľúču, PIN-u alebo heslu; čo spraví napadnutý server NetBoxu alebo iným serverom; čo spraví používateľ NetBoxu s malým právom; čo ide bez prihlásenia.
2. **Obídenie PIN-u alebo kódu z mobilu (2FA).**
3. **Strata prístupu:** kedy sa správca alebo človek na server už nedostane.
4. **Strata údajov:** mazanie účtov, zálohy, cron, odinštalovanie.
5. **Bežné chyby:** pád, nesprávna podmienka, dve veci naraz, čas a pásma, starší Python 3.6, rozdiel Debian / Ubuntu / Red Hat.
6. **Rozdiel medzi pluginom a agentom:** akcia, názov alebo údaj, ktorý jedna strana pošle a druhá čaká iný.
7. **Rozdiel medzi mapou a kódom.**
8. **Mŕtvy kód:** funkcia, ktorú nikto nevolá (pozor na vysvetlenie pri zozname funkcií).

### Ako odpovedať

Po slovensky, jednoducho. Najhoršie chyby prvé. Ku každej:

| Čo napísať | |
|---|---|
| Závažnosť | kritická / vážna / malá |
| Kde | súbor, funkcia, číslo riadku |
| Citát | presný riadok z kódu |
| Ako sa to stane | konkrétne kroky: kto čo spraví a čo sa pokazí |
| Oprava | čo najmenšia zmena |
| Istota | overené v kóde / iba podozrenie |

Nevymýšľaj si. Čo nevieš ukázať na riadku kódu, tam nepatrí medzi chyby. Nepíš všeobecné rady, pochvaly ani návrhy nových funkcií. Ak v niektorej oblasti chybu nenájdeš, napíš to.

### Toto je zámer, nie chyba

- Agent beží ako root a súbory nemaže cez `rm`.
- NetBox nikdy neposiela agentovi text príkazu. **Jediná výnimka je riadok cronu** (`cron_apply`), s poistkami v agentovi.
- Cron a odinštalovanie chcú iba PIN, bez kódu z mobilu.
- Niektoré akcie idú iba na testovacích serveroch (`Job.TEST_ACTIONS`).
- Nového agenta NetBox sám nehľadá, iba po kliknutí.
- Servery nikdy neposielajú maily, posiela ich iba NetBox.
- Kto má na serveri plného roota, vie agenta zastaviť. Je to známa hranica.

Či sú tieto veci aj **správne naprogramované**, to kontroluj.
