# Mapa projektu

Schémy, závislosti súborov a všetky funkcie: [STRUCTURE.md](STRUCTURE.md).

**Návod na prácu (majiteľ, po 0.9.69): najprv pozri sem, potom do kódu.** Čítaj pred každou zmenou aj odpoveďou o plugine, po zmene ju oprav a porovnaj s kódom. Pravidlá majiteľa sú v `CLAUDE.md`, celé zadanie má majiteľ v súbore HLAVNE_ZADANIE.

## Kde čo je

| Stránka | Adresa (za `/plugins/linux-agent/`) | Trieda vo `views.py` | Šablóna | Logika |
|---|---|---|---|---|
| Servery, detail so záložkami | `servers/`, `servers/<pk>/<tab>/` | ServersView, ServerView | servers, server_* | models |
| **Prístup** (jediná záložka o ľuďoch a účtoch, 0.9.30) | `servers/<pk>/access/#acc-<účet>`, stará `…/users/` sem presmeruje, keď je správa účtov zapnutá; keď nie je, Prístup presmeruje na ňu | AccessView | server_access → `_accounts`, `_account_row`, `_account_more` | access (`everybody`, `root`), logins, persons |
| Inštalovať / Odinštalovať jedného servera (záložka, 0.9.63) | `servers/<pk>/base/` | BaseEquipmentView | server_equipment → `_base_plan`, `_base_js` (spoločné s base_equipment) | catalog |
| **Cron**: spoločný v menu, záložka jedného servera, jeden príkaz | `cron/`, `servers/<pk>/cron/`, `cron/add/`, `cron/<pk>/` | CronView, CronEntryView | cron, server_cron, cron_entry → `_cron_plan`, `_cron_name` | models (`cron_want`, `beaten`), services (`clean_cron`), plans |
| Ponuka balíkov pri písaní | `base/offers/`, `servers/<pk>/offers/` | OffersView | `_base_js` | offers |
| Obálka (záložka) | `servers/<pk>/envelope/` | EnvelopeView | server_envelope | envelope, rootpw |
| Obálka pre vybraného človeka, ktorý nie je správca; zobraziť heslo | `servers/<pk>/envelope/`, `…/envelope/show/` | EnvelopeMineView, RootPasswordShowView | server_envelope, root_password_show | envelope, rootpw |
| Prepínač Hláška pre root | `servers/<pk>/root-ssh/` (iba POST, inak späť na Prístup) | RootSshView | `_accounts` | rootpw |
| Zmazať účet, záloha účtu | `servers/<pk>/delete-account/`, `servers/<pk>/backup/<id>/` | DeleteAccountView, BackupView | account_delete, backup | backups |
| Akcie s účtom a kľúčom | `servers/accounts/<akcia>/`, `keys/key_*/` | AccountView | account | accounts |
| SSH kľúče | `keys/` | KeysView | keys | accounts, keylines |
| **Prístupy** (zoznam ľudí) | `persons/` | PersonsView | persons | persons |
| Človek: PIN, kľúč, telefonát, koniec | `persons/<pk>/` | PersonView | person | persons, logins |
| Upraviť, mail, vlastný kľúč | `persons/<pk>/edit\|mail\|key/` | PersonFormView | form | forms, persons |
| Výber z NetBoxu | `persons/add/…` | PersonChooseView, PersonAddView | person_choose, form | companies, persons |
| Komu patrí kľúč / účet | `persons/owner/` | OwnerView | owner, key_owner | |
| Firmy, dôležité účty | `companies/`, `important/` | CompaniesView, CompanyView, ImportantView | | companies, events |
| Pridať server, potvrdiť, upraviť, nový token, zmazať | `servers/add/`, `servers/<pk>/approve/`, `…/edit/`, `…/token/`, `…/delete/` | InstallView, ServerApproveView, ServerEditView, ServerTokenView, ServerDeleteView | install | models, services |
| Tlačidlá na stránke servera (iba POST) | `…/run/`, `…/restored/`, `…/alarm/`, `…/kernel/`, `…/still-no-update/` | RunView, RestoredView, AlarmView, KernelView, ServerNoUpdateView | server_overview, server_base | restored, guard |
| Účty bez správy (iba na čítanie) | `servers/<pk>/users/`, zapnutie `…/accounts/` | ServerView, AccountsHereView | server_users, accounts_here | accounts |
| **Prevádzkové účty** (záložka s kladivkom, 0.9.51) | `servers/<pk>/ops/` | OpsView | server_ops → `_account_more` | ops |
| **Kto smie dnu** (kladivko → účet, 0.9.57) | `servers/<pk>/ops/who/?user=` | ProgramWhoView | program_who → `_program_who` (ten istý kus je aj v `program_add`) | ops |
| Nový účet programu | `servers/<pk>/ops/add/` | ProgramAddView | program_add | ops, accounts |
| Kto zodpovedá | `servers/<pk>/caretakers/` | CaretakersView | caretakers, _care | companies, accounts |
| Kalendár účtu | `servers/<pk>/calendar/<id>/` | CalendarView | calendar | times |
| **Správa účtov** (na ktorých serveroch) | `account-servers/` | AccountSwitchView | account_switch | accounts |
| Hľadať balíčky | `packages/` | PackagesView | packages | |
| Texty mailov a Kontakt na správcu | `persons/mails/` | PersonTextsView | form | persons |
| Skontrolovať novú verziu agenta | `agent/fetch/` (iba POST) | AgentFetchView | servers | agent_file |
| Testovacie servery, výbava, zdroje | `testing/`, `base/`, `sources/`, `sources/<pk>/` | TestingView, BaseEquipmentView, SourcesView, SourceView | | services, pgp |
| **Malý audit** jedného servera | `servers/<pk>/audit/` | ServerView | server_audit, _events | audit |
| Čo práve beží (pás hore na každej stránke) | `live/` | LiveView | `base.html` | |
| Úlohy, audit, mail, nastavenia | `jobs/`, `jobs/<pk>/`, `…/cancel/`, `audit/`, `mail/`, `settings/` | JobsView, JobView, JobCancelView, AuditView, MailView, SettingsView | | jobs, audit, mailer |

Adresa stránky musí začínať adresou jej položky v menu. Texty akcií a stavov: `templatetags/linux_agent.py`. Časti s `data-live` sa prekresľujú samy.

**Hold** (`apt-mark hold`, `Package.held`): počet na záložke Aktualizácie a v zozname serverov, názvy v Prehľade, v Balíčkoch aj ten, ktorý nie je nainštalovaný, celá tabuľka dole v Aktualizáciách. Zmenu balíčkov aj hold si agent všimne sám pri najbližšom hlásení.

Vpravo hore na každej stránke je verzia (`plugin_version`). Pod ňou rámček o súbore `/opt/netbox/local_requirements.txt` (0.9.33, vzhľad podľa pluginu ISC DHCP): **červený na každej stránke**, kým je v súbore iná verzia alebo riadok chýba (čo tam je, čo tam má byť), **zelený iba v Nastaveniach**, keď sedí. Neprečítateľný súbor: žltý v Nastaveniach. Stránka súbor iba číta (`version.requirements_state`). **Zapisuje ho inštalačný príkaz** (0.9.34): `manage.py linux_agent_update` = databáza + riadok (`requirements_write`), ostatné riadky, práva aj vlastník súboru ostanú. Keď sa zapísať nedá, príkaz pokračuje a povie to stránka.

## Čo na čo nadväzuje

| Súbor | Na čo je | Používa | Keď ho meníš, pozri aj |
|---|---|---|---|
| `models.py` | tabuľky, `Job.ACTIONS` a zoznamy akcií | | migrácia, agent, `templatetags`, `backups._secrets()` |
| `views.py` | všetky stránky a `queue()` | skoro všetko | `urls.py`, `navigation.py`, šablóna |
| `api/` + `services.py` | čo pošle agent → databáza (nič sa mu neverí) | models, restored, events, logins | agent `inventory`, `clean_inventory` |
| `access.py` | záložka Prístup: aké účty (-la, -lu) sa dajú vytvoriť | persons, logins, accounts | `AccessView`, `server_access.html` |
| `persons.py` | človek, PIN, kľúč, texty mailov a príkazy pre Linux (`setup_commands`), login z mailu, zakázané mená | keyfiles, mailer, UserPIN | `forms.PersonForm`, `Person.key_name` |
| `logins.py` | kód z mobilu (2FA), krycie meno servera | audit, mailer | agent `login_*` |
| `accounts.py` | brána (správca + PIN + 2FA), `confirm()`, sila kľúčov | UserPIN | každá stránka s účtami |
| `ownpin.py` | vlastný PIN človeka: šifrovaný odtlačok, roznesenie na servery, Reset PIN | persons, UserPIN crypto | agent `own_*`, `api PinsView` |
| `backups.py` | zmazanie účtu, zálohy, maily o tom, prešifrovanie | UserPIN crypto, persons | agent `user_delete`, `backup_*` |
| `envelope.py`, `rootpw.py` | obálka a heslo roota | UserPIN crypto, mailer | agent `root_password` |
| `keylines.py` | prenos kľúča medzi servermi, iba šifrovane | UserPIN crypto | agent `ssh_keys` |
| `companies.py`, `events.py` | firmy = skupiny kontaktov, udalosti zo serverov | kontakty NetBoxu | agent `parse_events`, `programs` |
| `restored.py` | server obnovený zo starej zálohy | keylines | `Server.stamp` |
| `mailer.py` | posielanie mailov, iba cez overené TLS | nastavenie Mail alebo UserPIN | komu: iba ľudia vybraní správcom |
| `guard.py` | ktorý agent je správny, poplach, návrat správneho | audit, mailer, snapshot | agent `Guard`, `_alarm.html` |
| `snapshot.py` | posledný dobrý stav servera a porovnanie po návrate agenta | audit | agent `Prints`, `api/views.py`, `_alarm.html` |
| `audit.py` | záznam každej akcie | | text kódu v `templatetags/linux_agent.py` |
| `jobs.py` | hodinová a denná práca | envelope, backups, persons | |
| `agent_file.py`, `version.py` | aktualizácia agenta, verzia pluginu | GitHub | `agent/install.sh`, `README.md` |
| `agent_dist/netbox-linux-agent` | celý agent v jednom súbore | nič, iba Python 3.6+ | sha256 v `tests/test_agent.py` |

Spoločný základ stránok o účtoch vo `views.py`: `AccountBase` (správca + PIN), `AccountOnServer` (jeden účet jedného servera).

Hlavné tabuľky: `Server` → `Job`, `Package`, `RootPassword`, `AccountOwner` (čí je účet), `AccountBackup`, `CronEntry`, `SourceOnServer` (zdroj balíkov na serveri), `CompanyAccount` (účet firmy), `KeyLine` (šifrovaný riadok kľúča), `ServerPlans` (plánované úlohy servera: schválený a terajší stav), `ServerSnapshot` (odtlačky servera a posledný dobrý stav). `Person` (jeden login) → `KeyOwner` (čí je kľúč), `AccountOwner`. Ten istý človek = rovnaký mail (`Person.twins`).

## Kde sa pýta kód z mobilu (2FA) a kto to chcel

Zapísané po 0.9.70: kód pri crone a odinštalovaní bol v mape omylom ako želanie majiteľa. **Nový krok s kódom iba po jeho áno.** Základ je PIN správcu.

| Kde | Kto to chcel |
|---|---|
| zmazať účet (aj po odinštalovanom programe), zmazať zálohu, odomknúť prevádzkový účet | majiteľ |
| obálka (nové heslo roota, kto ho smie vidieť, zobraziť) | návrh, majiteľ sa k nemu nevyjadril |
| rozbaliť a obnoviť zálohu účtu | návrh |
| nový účet programu, Kto smie dnu, Iba zvnútra, Práva sudo | návrh |
| vypnúť hlášku pre root, iný zdroj balíkov | návrh |
| cron, odinštalovanie | iba PIN (majiteľ, 0.9.68 a 0.9.71) |
| plánované úlohy: Vrátiť späť, Akceptovať zmenu | iba PIN (majiteľ, 0.9.77) |
| Akceptovať zmeny po zmene agenta | iba PIN (majiteľ, 0.9.78) |

## Cesta úlohy

stránka → `queue()` vo views.py (jediný strážca: test. server, zamrazený prevádzkový účet, NEAKTUALIZOVAŤ) → `Job` → agent si ju vezme pri checkin (Nastavenia, predvolene do 60 s) → výsledok → inventory → stránka sa prekreslí.

Nová akcia = `ACTIONS` v agentovi a v `models.Job` (rovnaké poradie), `ACCOUNT_ACTIONS`, prípadne `TEST_ACTIONS`, text v `templatetags`, audit, test. Zmena agenta = nová `VERSION` a sha256 v `tests/test_agent.py`.

### Základné akcie

Ostatné (`cron_*`, `plans_back`, `user_*`, `login_*`, `backup_*`, `prog_*`, `sys_fix`, `sudo_set`, `root_*`) sú pri svojej časti nižšie.

| Akcia | Čo robí |
|---|---|
| `refresh` | načíta údaje zo servera znova |
| `update_all`, `update_security`, `update_packages` | aktualizuje všetko, iba bezpečnostné opravy, iba vybrané balíky |
| `dist_check` → `dist_upgrade` | zistí, čo by spravil dist-upgrade (nič nemení) → spustí ho |
| `reboot` | reštartuje server |
| `update_agent` | aktualizuje agenta |
| `base_check` → `base_apply` | kontrola pri Inštalovať / Odinštalovať (nič nemení) → Použiť |
| `source_set`, `source_off` | pridá alebo zmení zdroj balíkov, vypne ho |
| `key_add`, `key_remove`, `key_pause`, `key_resume` | pridá, odoberie, pozastaví a obnoví SSH kľúč |
| `user_lock`, `user_unlock` | zablokuje a odblokuje účet |
| `login_root` | dá alebo zoberie človeku právo prejsť do roota |
| `login_set` | ako dlho si server pamätá kód z mobilu a PIN (`login_hours`, `root_hours`) |

## Server: pridanie, stráženie, reštart (0.9.37)

- **Kto:** servery pridáva a odoberá iba správca (UserPIN → Chránené oblasti → Linux Agent → profil **Administrator**). „Potvrdiť“, „Je to tento“ a zmazanie servera chcú PIN v riadku (`accounts.confirm_server`). Ostatní majú Read. Kto má v NetBoxe právo iba na niektoré servery, iné nevidí (`accounts.servers_of`).
- **Cron z NetBoxu** (majiteľ, 0.9.64, **na všetkých serveroch od 0.9.70**): menu **Cron** (`cron/`, `CronView`, `CronEntryView`, `cron.html`, `cron_entry.html`, `_cron_plan.html`, `CronEntry`). **V menu je iba spoločný cron** (majiteľ, 0.9.68): názov, kedy, pod kým, príkaz, všetky servery alebo vybrané. Individuálny (`CronEntry.only`) je iba v záložke Cron svojho servera. **Spoločný je silnejší:** pri uložení zmaže a nahradí individuálny s rovnakým názvom alebo programom (`CronEntry.beaten`, audit, hláška), a individuálny, ktorý by s ním kolidoval, sa uložiť nedá
  - Uloženie samo zaradí `cron_check` (iba pozerá) → stavy `done` je v crone, `same` rovnaký príkaz tam už je a nič sa nerobí, `new`, `replace` starý riadok s tým istým programom sa prepíše (dá sa vypnúť), `bad` program chýba alebo sa nesmie, `gone` v NetBoxe už nie je
  - Použiť = **iba PIN** správcu, bez kódu z mobilu (majiteľ, 0.9.68; 2FA tu bola návrh, nie požiadavka) → `cron_apply` urobí iba presne ukázanú zmenu (`digest`). Naše riadky sú **priamo v `/etc/crontab`** (majiteľ, 0.9.68; dovtedy vlastný súbor v `/etc/cron.d`, ten sa pri prvom Použiť vyprázdni) pod `## názov ##`, na konci `>/dev/null 2>&1`, inak by cron po každom behu posielal mail. Spoločné sú pod nadpisom `## Global agent cron ##`, individuálne pod `## Individual agent cron ##` (majiteľ, 0.9.69; `CRON_HEADS`, `cron_join`; nadpis iba keď pod ním niečo je, riadky písané ručne ostávajú, kde sú). Ktoré sú naše, drží `cron.json` agenta (`cron_ours`), ručne písaný riadok s rovnakou poznámkou náš nie je (mriežky pridá plugin; keď ich niekto napíše do názvu, zoberú sa, majiteľ, 0.9.67). **Pridať zo záložky Cron jedného servera je iba pre ten server**: iný sa neponúkne ani neprijme, po uložení späť na záložku (`CronForm.only`, majiteľ, 0.9.67). Nahradený starý riadok zo súboru zmizne, ostáva v zálohe
  - **Kôš pri starom príkaze** (majiteľ, 0.9.73, záložka Cron servera, `_cron_text.html`, agent `cron_drop`, iba PIN): **NetBox sám zistí, čo to je** (`CronView.lines`): **Global** = odkaz do menu Cron, maže sa pre všetky; **Individual** = zmaže ho zo servera aj z NetBoxu; starý (nie z NetBoxu) = iba zo servera. Zmaže jeden príkaz aj s poznámkou `## … ##` hneď nad ním; `/etc/crontab`, `/etc/cron.d`, crontaby účtov. Ponúka iba riadky, ktoré poslal agent (`cron_known` → `cron_files[…]["lines"]`), a zmaže ho, iba keď je stále rovnaký. **Aj riadok s `#`** sa dá zmazať, sám (majiteľ, 0.9.74; dovtedy vynechaný bez opýtania; `cron_notes`), okrem nadpisov a názvov našich príkazov. Kôš nemá `run-parts` systému (návrh), `SHELL=`, `PATH=` ani starý riadok zamrazeného prevádzkového účtu. Program na serveri ostáva. Chýbajúci program je napísaný hneď pri riadku. PIN sa pýta hneď pod riadkom (`data-at`)
  - Záloha celého cronu pred každou zmenou: `/var/backups/netbox-linux-agent/cron/` (iba root). **Vrátiť späť** (iba PIN, `cron_restore`) vráti stav pred poslednou zmenou, ak súbory medzitým nikto nezmenil
  - V menu Cron sú pred Použiť vopred označené iba testovacie servery, prevádzkový označí správca sám
  - Poistky v agentovi: jeden program a jednoduché parametre, žiadny shell ani program, ktorý spúšťa iný, maže alebo mení práva (`CRON_BLOCKED`, aj cez odkaz), pod rootom iba súbor, ktorý smie meniť iba root (`root_only`). Nie je to úplná ochrana: aj bežný program vie ako root narobiť škodu, preto aspoň PIN
  - Chýbajúci program má tlačidlo **Nainštalovať** (majiteľ, 0.9.65: jeden klik; dovtedy iba vyplnilo políčko a nenainštalovalo nič): `base_apply` s `must` (čo sa nepodarí, je chyba), nič sa nedá odinštalovať, po úspechu sa cron sám znova skontroluje. Na tlačidle je **skutočný balík zo zoznamu toho servera** (`offers.package`, majiteľ, 0.9.66: `ntpsec-ntpdate`, nie príkaz `ntpdate`); bez zoznamu alebo bez zhody tlačidlo nie je. Pri ntpdate upozorní na iný časový démon; odinštalovanie je vecou Inštalovať / Odinštalovať
- **Stráženie plánovaných úloh** (majiteľ, 0.9.77, všetky servery): `/etc/crontab`, `/etc/cron.d`, crony účtov, `/etc/anacrontab`, skripty v `cron.hourly` až `cron.monthly`, časovače systemd (zapnuté alebo bežiace) a úlohy `at`. Zoznam zakázaných programov v crone sa nemenil
  - Cesta: agent `plans_now` pri každom kontakte → keď má NetBox iné odtlačky (`plans` v odpovedi na checkin), pošle `plans/` (`PlansView`) → `plans.save` → `ServerPlans` (`now` terajší, `ok` schválený) a `Server.plans_bad`. Prvý raz sa za správny berie stav, ktorý na serveri je
  - Zmena na serveri = **červený výkričník** v zozname serverov a na záložke Cron, tam čo pribudlo a ubudlo, kedy a kto bol vtedy prihlásený cez SSH (`Here`, 2 minúty dozadu; viacerí = všetci). Keď to niekto na serveri vráti, výkričník zhasne sám, audit (`seen_plans`) ostane
  - **Vrátiť späť** (iba PIN) → úloha `plans_back`: agent má celý schválený stav u seba (`/var/lib/netbox-linux-agent/plans.json`), overí ho odtlačkom z NetBoxu a urobí iba to, čo správca videl. Nový časovač vypne, nový súbor cronu vyprázdni, novému skriptu vezme právo spustiť, nový odkaz premenuje (bodka na začiatku), úlohu `at` zruší. Nič nemaže, kópia toho, čo tam bolo, je v `/var/backups/netbox-linux-agent/cron/plans-*.json`. Čo sa vrátiť nedá (súbor z balíka sa zmenil), to napíše a výkričník ostane
  - **Akceptovať zmenu** (iba PIN): na serveri nič, terajší stav je správny
  - Zmena úlohou z NetBoxu je správna hneď, výkričník nerobí, v maile a audite je s menom (`plans_after_job`; ručná zmena v tom istom súbore čaká ďalej, `plan_merge`)
  - **Jeden mail za server** ľuďom zo stránky Mail, `Settings.plans_hours` (3) hodín po prvej zmene: časová os a výsledok (`mail_text`). Posiela sa pri kontakte, tichý server hodinová úloha; keď mail nejde, o hodinu znova
  - NetBox nevidí: heslá (`no_secrets`), text skriptov (iba „zmenil sa obsah“), obsah jednotiek systemd. Odtlačok je so soľou z NetBoxu
  - Nestráži: časovače `systemctl --user`, slučku vo vlastnej službe, zmenu, ktorú niekto do minúty vráti
- **Cron, záložka pri serveri** (majiteľ, 0.9.63, iba správca): **hore čo sa zmení, kolízia s časovým démonom a tlačidlá** (to isté ako v menu Cron; majiteľ, 0.9.69), pod tým **presne text ako `cat /etc/crontab`** (majiteľ, 0.9.68), pod ním ostatné neprázdne súbory (`/etc/cron.d/`, crontaby účtov, `/etc/anacrontab`): agent `cron_texts` → `Server.cron_files`, `server_cron.html`. Časovače systemd sa neukazujú (boli pridané bez opýtania). Agent ďalej číta aj `cron.hourly` až `cron.monthly` (`crons` → `Server.crons`) a overí, či program na serveri je (`cron_problem`, hneď pri riadku; pri `cron.hourly` a podobných dole). Heslá skryje už agent (`no_secrets`); heslo napísané ako obyčajné slovo bez mena nespozná a nič zložitejšie sa na to nerobí (majiteľ). Zmenu cronu si všimne pri najbližšom kontakte (`package_stamp`)
- **Inštalovať / Odinštalovať** (do 0.9.72 „Základná výbava“, majiteľ: strašný názov; v kóde ostáva `base`) (`base/`, `BaseEquipmentView`, `Settings.base_*`): čo má mať každý server. Ponuka pri písaní je zo serverov (nižšie), výber je `forms.Pick` + skript v `base_equipment.html`. **Pri Odinštalovať je iba to, čo na serveri naozaj je** (majiteľ, 0.9.76): vlastný názov sa nedá napísať ani poslať (`only_here`), skôr uložený názov, ktorý tam nie je, sa dá iba odobrať (`data-gone`). Binárka sa dá odinštalovať cez svoj balík
  - **Ponúka sa iba to, čo servery naozaj vedia nainštalovať** (majiteľ, 0.9.65; dovtedy ručne písaný zoznam ponúkal aj `ntpdate`, ktorý na Debiane 13 nie je). Agent (`can_install`, `send_offers`) pošle všetky názvy s krátkym popisom zo zoznamov, ktoré server už má, nič nesťahuje; iba keď sa zmenili a rovnaký systém iba raz (`Offers`, `Server.offers`, odtlačok). Hľadá `offers.find` podľa názvu, popisu aj programu vnútri (dig → `bind9-dnsutils`), adresy `base/offers/`, `servers/<pk>/offers/`. `catalog.py` dáva iba slovenské popisy. **Nikdy neponúkať názov, ktorý neprišiel zo servera**
  - **Iný názov balíka** rieši agent (`OTHER_NAMES`, `other_name`): ntpdate → `ntpsec-ntpdate`; keď to nie je isté, nič neinštaluje a ukáže podobné. Zelené „Hotovo, má všetko“ iba keď sa naozaj splnilo všetko (`NOT_DONE`)
  - Uloženie nastavenia jedného servera ho hneď samo skontroluje, ostáva iba Použiť (0.9.65)
  - **Úloha ukazuje iba to, čo sa naozaj zmení** (majiteľ, 0.9.72): „Odinštaluje: …“, „Nainštaluje: …“ (`Job.changes`, `Job.plan` z poslednej kontroly), nie celé želanie
  - **Kontrola povie, čo sa malo odinštalovať a čo našla** (majiteľ, 0.9.75): čo na serveri nie je, je napísané aj s podobnými balíkmi, ktoré tam sú (`not_here`), nikdy nie zelené „Hotovo“. PIN sa pýta až pri Použiť, kontrola nič nemení
  - **Každý server sa môže líšiť** (majiteľ, 0.9.62): záložka **Inštalovať / Odinštalovať** pri serveri (majiteľ, 0.9.63: všetko pre jeden server je pri ňom), `servers/<pk>/base/`, `server_equipment.html` → `Server.base_own` (navyše nainštalovať, navyše odinštalovať, tu nerobiť, vlastný čas, čas neriešiť) a `Server.mirror`. Výsledné želanie počíta iba `Server.base_want`, vlastné má prednosť
  - **Odinštalovať** hocičo (majiteľ, 0.9.62, **na všetkých serveroch od 0.9.70**): balík alebo službu zo zoznamu toho, čo na serveri je (majiteľ, 0.9.76; dovtedy aj napísanú binárku), agent nájde balík služby (`find_package`). Skontrolovať ukáže presný zoznam (`drop`), Použiť pýta **iba PIN** (majiteľ, 0.9.71; kód z mobilu bol návrh, nie požiadavka) raz za všetky označené servery a agent neodstráni nič, čo v zozname nebolo. Nastavenia programu ostanú (`apt remove`, nikdy purge), súbor bez balíka agent nemaže
  - nikdy: `KEEP_PACKAGES` (jadro, systemd, SSH, sudo, PAM, Python, cron, apt, sieť, disky), balíky, ktoré distribúcia volá essential alebo required, shelly účtov a to, čo sa má podľa výbavy nainštalovať; platí to aj pre balíky, ktoré by zmizli s nimi
- **Pridanie:** príkaz dá na server iba malú inštalačku (bash v `agent/install.sh`) → `enroll/` ohlási meno a systém a čaká → Potvrdiť s PIN-om → odpoveď nesie token a odtlačok → stiahne sa celý agent (`self/`), overí sa a inštalačku nahradí. Keď sa to nepodarí, dôvod vidno na stránke servera (`system.problem`). Kým sa server k NetBoxu nedostane, dôvod napíše na obrazovku servera: prvý riadok `curl`, pri chybe 60 že neverí certifikátu (0.9.61). Najviac 5 čakajúcich z jednej adresy, čakajúci bez kontaktu zmizne po dni.
- **Token** v databáze nie je: je tam iba náhodné číslo, token sa z neho vyrobí so `SECRET_KEY` (`Server.next_token`).
- **Agent stráži svoj súbor** (`Guard` v agentovi, `guard.py` v plugine): do 15 s vráti správny, ohlási to, **nikoho neodpája**. Hranica: plný root vie agenta najprv zastaviť. Súbor agenta otvorí iba root (0700).
  - **Správny je iba posledný agent, ktorého dal NetBox** (majiteľ, 0.9.78; predtým posledných päť). `Server.agent_sha` = správny, ktorý tam naozaj bežal, `agent_shas` = ten a novší, ktorý si server stiahol. Keď nový raz beží, starší už neplatí; keď sa aktualizácia nepodarí, platia oba, takže bez poplachu. Novšia verzia, na ktorú server čaká, poplach nie je. Agent do 0.9.36 odtlačok neposiela: poplach je to iba tam, kde už novší bežal
  - **Kým agent nesedí** (`Server.agent_wrong`): NetBox z neho **nič neukladá** (`AgentView.wrong_too`), nič mu neposiela (PIN-y, kľúče, úlohy, token) okrem správneho agenta, sám a bez kliknutia (`heal`, úloha `update_agent` bez človeka; keď ho neprijme, o hodinu znova). Rozbehnuté úlohy skončia ako neúspešné, čakajúce počkajú. Po 10 minútach je na stránke odkaz na inštalačný príkaz
  - Poplach = výkričník v zozname aj pri serveri (`_alarm.html`), audit, jeden mail vybraným ľuďom. Obnova zo starej zálohy (staré číslo `stamp`) sa napíše ako obnova, ostatné je rovnaké
  - **Porovnanie** (`snapshot.py`, `ServerSnapshot`) po návrate správneho agenta, aj keď si súbor vrátil sám: účty, skupiny, sudo, heslá (iba že sa zmenili), SSH kľúče, balíky, softvér mimo balíkov, služby, porty, čo sa spúšťa pri štarte, súbory, ktoré spúšťa root (`root_runs`), nastavenia prihlásenia a štartu (`LOGIN_FILES`), systémové programy, setuid a kontrola balíkov (`dpkg --verify`, `rpm -Va`). Cron a časovače majú svoju záložku (`plans.py`)
  - Prvé porovnanie nájde rozdiely, ďalšie z nich už iba uberajú, čo je opravené. Keď je všetko rovnaké, napíše to. Inak **Akceptovať zmeny** (iba PIN). Samo sa nič nemaže
  - Odtlačky (`Prints` v agentovi, POST `prints/`) sú s kľúčom servera `prints.key`, text ani hash hesla server neopustí. Ľahká časť ide po každom zozname, ťažká (setuid, kontrola balíkov) raz za deň, po zmene balíkov, po Načítať znova a keď si ju NetBox vypýta
  - Hranice: nebezpečný skript od dobrého sa nerozozná, ukáže sa každý nový a zmenený. Porovná sa iba to, čo bolo v poslednom dobrom stave. Root, ktorý klame všade rovnako, sa schová; pri vážnom náleze treba server preinštalovať
- **Hláška pre človeka bez účtu** (`Nobody` v agentovi): meno, ktoré na serveri nie je, dostane rámček STOP - ACCESS DENIED a na heslo sa server nepýta. Nový sshd (10+) to pozná sám, starší dostane zoznam účtov a agent ho prepíše do 15 s po zmene `/etc/passwd`. Nedá sa na server s doménovými účtami. Do auditu ide „nemá tu účet“, každé meno zvlášť. Nikdy nepíše, kde prístup má, ani meno servera. Kto vidí hlášku, vie, že také meno na serveri nie je. SSHGuard sa nedáva (blokuje aj kolegov za tou istou adresou).
- **Po reštarte sa server ohlási hneď** (majiteľ: „zbytočne sa čaká dlho“). Tri veci, ktoré sa nesmú vrátiť:
  1. služba nečaká na `network-online.target` (vie trvať 2 minúty), agent si starý súbor služby opraví sám (`start_early`)
  2. kým NetBox prvýkrát neodpovie, skúša to každé 2 s, najviac 5 minút; potom ako predtým po 60 s
  3. výsledok reštartu ide **prvý** (`Agent.back`), zoznam balíkov až po ňom; NetBox hneď zruší „treba reštart“
  Odmerané v kontajneri: 0,6 s od zapnutia. Na skutočnom serveri k tomu treba prirátať jeho štart.

## Prístup človeka krok za krokom

| Krok | Kto | Čo sa stane | Kód |
|---|---|---|---|
| 1 | správca | server má označenie TESTOVACÍ, zmeny účtov, Obálku a nového agenta | `logins.why_not` |
| 2 | správca | Prístup → Pridať človeka → skupina → Vybrať | `companies.people_tree` |
| 3 | správca | login z interného čísla alebo mailu, vyberie úroveň → **súhrn** (nič sa neuloží) → Potvrdiť a vytvoriť | `AccessView.post` (`sure`), `login` (`access.target`: -la alebo -lu), `make` |
| 4 | NetBox | dva maily: polovica aktivačného kódu, kľúč v dvoch tvaroch | `persons.send_pin`, `send_key` |
| 5 | agent | `user_add` s `login`: účet bez hesla, kľúč, okno | `add_user`, `login_on` |
| 6 | správca | zavolá, zadá prvú polovicu, server povolí 24 h, ukáže sa druhá | `PersonView.allow`, `login_pin` |
| 7 | človek | PuTTY alebo ssh s kľúčom → server raz vypýta aktivačný kód → QR → kód z mobilu → zvolí si vlastný PIN → odpojí ho → prihlási sa znova (kód z mobilu, potom PIN) | agent `login_window` |
| 8 | človek | `sudo -i` + **PIN** (nápoveda po prihlásení, iba kto do roota smie) | PAM blok v sudo, sudo-i; `write_root_hint` |

Stavy kódu na serveri: `setup` čaká na telefonát, `open` povolené, `ready` hotové, `broken` niekto zmenil ochranu.

## Dohodnuté s majiteľom, nemeniť bez opýtania

- **Záložka Prístup** (0.9.30): riadok root, ľudia, služby a účty bez človeka. Prevádzkové a systémové tam od 0.9.51 nie sú (pozri nižšie). Každý účet je tam raz. V riadku iba to, čo treba teraz; zvyšok rozbalí šípka (`data-more`), ostane otvorený aj po obnove stránky. Zablokovať, kľúče a Prevádzkový sa potvrdia v riadku.
- **Prevádzkové účty, záložka s kladivkom** (majiteľ, 0.9.51, `ops.py`; nahradilo „Chrániť pred vypnutím“). Účet programu, bez ktorého program nejde, označí správca v Prístupe tlačidlom **Prevádzkový**. Je zamrazený: `queue()` odmietne každú akciu s účtom (okrem práce so zálohou zmazaného, `ops.FREE`). Späť iba **Odomknúť** s PIN + 2FA. Na serveri sa nič nemení. Kto zodpovedá ostáva meniteľné.
  - **Kto zodpovedá** (majiteľ, 0.9.54, `companies.caretakers`, `_care.html`): vyberie sa oddelenie z kontaktov NetBoxu a ukážu sa **všetci** jeho ľudia, aj z pododdelení. Bez oddelenia nikto. **Hlavný** (poruchy, iba jeden) a **Rieši a pridáva** (aj viac) = `Caretaker.role`; každý klik sa uloží hneď. Kto v kontaktoch odíde z oddelenia, zmizne aj tu. Všade sa píše celá cesta organizácia / oddelenie. Mená všetkých s telefónom sú vidieť hneď, nič nie je pod šípkou (majiteľ, 0.9.55)
  - `Server.frozen` = účet → kto, kedy, ako vyzeral (`ops.state`). Pri každom inventári `ops.seen` porovná; keď ho niekto zmenil na serveri, je tam červené upozornenie, čo sa zmenilo, a zápis v audite. Nový stav sa berie za správny, až keď ho správca odomkne a znova označí
  - nedá sa zamraziť root (má obálku) ani účet človeka; zamrazený účet sa dá prideliť osobe iba ako služba. Účty firiem sa zamrazia samy
  - jediná výnimka: Ukončiť osobu pozastaví jej kľúč aj na zamrazenom účte (`ended=True`), za cudziu zmenu sa to neráta (`left`)
  - **Účet programu z NetBoxu** (majiteľ, 0.9.56, iba testovacie servery): kladivko → **Pridať účet** (`ProgramAddView`, PIN + 2FA) → agent `prog_add`. Účet nemá heslo, kľúč ani práva a hneď je zamrazený (`ops.prog_done`). Meno nesmie byť skupina s právami (`admin` má na Ubuntu sudo), meno osoby ani `-la`/`-lu`
  - **Iba zvnútra** (majiteľ, 0.9.56): `Match User … DenyUsers *` v našom súbore `00-netbox-linux-agent-inside.conf`, zoznam má agent v `inside.json`; overí to sám sshd (`inside_good`), inak vráti pôvodný stav. Neplatí kľúč ani heslo, ani ručne pridané. Základ pri novom účte, prepínač aj pre účet, ktorý už je zamrazený (`prog_inner`, vždy PIN + 2FA; zamrazenému účtu sa dá zmeniť iba toto a Kto smie dnu; ukáže kľúče a posledné prihlásenie). Keď to niekto na serveri zruší, je to červené (`frozen[…]["inner"]`). Účet s kódom z mobilu ani posledný správca sa zatvoriť nedá
  - **Kto smie dnu a ponuka** (majiteľ, 0.9.57, iba testovacie servery): kladivko → účet → **Kto smie dnu**, alebo rovno pri Pridať účet (jedna úloha: `prog_add` s `who`). Zaškrtnú sa ľudia a vyberú služby na reštart a na log; vždy sa posiela celý stav účtu, PIN + 2FA, agent `prog_who`, zoznam v `menus.json`
    - vybrať sa dá iba človek s účtom `-lu` a kódom z mobilu na tom serveri (`ops.may_enter`). Kto je vybraný prvý raz, dostane skupinu `nb-ssh-menu` a shell `/bin/sh`: sshd mu namiesto konzoly spustí iba `--login-menu`. Ponuka je natrvalo; kto je odobratý odvšadiaľ, vidí „nič nemáte povolené“, normálnu konzolu už nedostane (ani po resete 2FA, ani po obnove zo zálohy). WinSCP, SFTP, príkaz ani tunel mu nejdú
    - ponuka (`login_menu`, beží ako root cez jedno pravidlo sudo): konzola účtu (`runuser --pty`, vlastný terminál), reštart služby, log (200 riadkov, bez prehliadača, z ktorého sa dá spustiť shell), koniec. Každá voľba sa overí znova. Koho správca odoberie, toho agent hneď odpojí
    - konzola nikdy do roota, do účtu so sudo alebo skupinou správcov, do účtu človeka, do zablokovaného a bez shellu (`console_why`). Služby, na ktorých stojí server alebo prihlásenie (agent, sshd, systemd, sieť, cron, firewall …), sa vybrať nedajú: `KEEP_UNITS` je rovnaký v agentovi aj v `ops.py`, stráži to test
    - cesta k rootovi: agent hľadá súbory, ktoré spúšťa root (služby, cron) a tento účet ich smie zmeniť (`root_ways`); NetBox to ukáže červeným pri účte aj na stránke Kto smie dnu. Povolenie tým nie je zakázané, rozhodne správca
    - keď to niekto zmení na serveri, je to červené (stav `console` v `frozen[…]["state"]`), aj keď má vybraný človek namiesto ponuky normálnu konzolu
    - audit: kto, do ktorého účtu, odkedy a koľko minút, reštart a log (`ev_console`, `ev_console_end`, `ev_menu_*`); agent to píše do journalu so značkou `nla-menu`, počíta sa iba záznam od roota
- **Príkaz `menu`** (majiteľ, 0.9.59): riadok o ňom je v rámčeku po prihlásení (`write_notice`), funkcia je v `/etc/profile.d/netbox-linux-agent.sh` (`options_text`). Ukáže iba to, na čo má účet právo, a číslom sa to spustí: `-la` root a prevádzkové účty (`sudo -i`, `sudo -iu účet`, pýta sa PIN ako vždy), root prevádzkové účty (`su - účet`), bežný účet a účet programu iba seba. Sám nedáva žiadne právo a nebeží ako root. Mená posiela NetBox v odpovedi na checkin (`ops` = zamrazené účty), agent ich overí a účty ľudí, root a účty bez shellu vynechá. Kto má iba ponuku, tomu sa riadok neukáže, ponuku vidí hneď
- **Práva sudo pre človeka** (majiteľ, 0.9.60, iba testovacie servery): niektoré práva roota bez vstupu do roota. Prístup → pri človeku **Práva sudo** (`RightsView`, `rights.html`, `ops.why_no_rights`, `rights_chosen`) → PIN + 2FA → úloha `sudo_set`, vždy celý zoznam
  - práva: reštart/zapnutie/vypnutie služby, log služby, aktualizácie, reštart servera. Patria **človeku** (jeho PIN, jeho meno v audite), nie účtu programu; kto už je root, ten ich nedostane
  - agent: `rights.json` → `/etc/sudoers.d/netbox-linux-agent-rights` (`rights_write`, pri každom checkin sa ručná zmena prepíše), presné príkazy (`right_commands`). Log a aktualizácia idú cez `AGENT --may` (`login_may`), lebo `less` a otázky dpkg vedia otvoriť shell roota. Služby z `KEEP_UNITS` a tie, čo si človek vie sám prepísať (`root_ways`), sa nedajú
  - vlastné pravidlá sa nerátajú ako práva správcu (`foreign_rules`), server ich hlási v `rights` pri účte. Ukáže ich `menu` aj ponuka (`menu_items`). NEAKTUALIZOVAŤ posiela checkin (`no_update`). Zmazanie účtu ich zoberie (`rights_forget`)
- **Systémové účty** (majiteľ, 0.9.51) nie sú v Prístupe. Agent pošle, čo o nich hovorí distribúcia (`base` z passwd.master, `system`, deň hesla `pw_day`), a záložka s kladivkom ukáže iba, čo nesedí (`ops.findings`): heslo alebo prázdne heslo, dá sa ním prihlásiť, SSH kľúč, práva správcu, iné číslo. Hash neopustí server. **Ignorovať** platí iba na to, čo bolo vidno (`Server.ignored`); nová vec, alebo tá istá po náprave, sa ukáže znova. Kto bol skontrolovaný (aj `www-data`), je na záložke dole pod prevádzkovými účtami, „skontrolované: N“, zoznam je vždy otvorený (majiteľ, 0.9.55: v zbalenom ho nenašiel). Účet z balíka, ktorý má shell normálne (napríklad databáza), nález nie je a ostáva v Prístupe, aby sa dal zamraziť
  - **Opraviť** (majiteľ, 0.9.53, iba testovacie servery, agent `sys_fix`): opraví iba to, čo správca na stránke videl a čo tam ešte je: vypne heslo, vráti shell z distribúcie, pozastaví kľúč, odoberie z `ADMIN_GROUPS`, odpojí SSH. Nikdy účet človeka, roota ani posledného správcu. Číslo účtu nemení (stratil by súbory), práva zo sudoers ohlási ako nehotové. Do priečinka `.ssh` píše ako root, iba keď doň nikto iný písať nemôže (`keys_as`)
- **Root a obálka**: funkčná = zelený odkaz na záložku Obálka, inak výstraha (nemá obálku, alebo prečo nie je v poriadku). Záložka Obálka sa nemení. Ďalší účet s uid 0 má červenú výstrahu.
- **Nového agenta NetBox sám nehľadá** (rozhodnuté po 0.9.31): iba tlačidlo Servery → Skontrolovať novú verziu agenta, potom pri serveri Aktualizovať agenta.
- **Šípka Späť** (0.9.36): každá stránka otvorená z účtu ju má vľavo hore nad nadpisom (`base.html`, premenná `back`) a vráti sa na ten istý rozbalený účet (`at_account`). Nová podstránka vždy pošle `back`. Osoba vie, odkiaľ prišla, z `?at=číslo servera`; bez neho sa vráti do Prístupov.
- **NAJMENEJ KLIKNUTÍ** (po 0.9.29, platí pre každú stránku): čo sa robí s vecou, robí sa priamo pri nej. Zapnúť a vypnúť = prepínač v riadku, nie ďalšia stránka. Hľadať sa nemá nič, hlavné tlačidlo je jedno a vidno ho hneď. Žiadne vyskakovacie okná. PIN a 2FA ostávajú tam, kde sú, pýtajú sa v tom istom riadku.
- **Aktivačný kód** (do 0.9.38 sa volal PIN) je na jedno použitie (0.9.23), 16 znakov, polovica mailom a polovica telefonátom. Pýta ho iba okno prvého nastavenia, raz pri každom nastavení kódu (nový účet, ďalší server, Reset 2FA, Reset konta). NetBox posiela serveru iba jeho pomalý odtlačok (`logins.pin_params`), nový bez nového kľúča robí `persons.one_pin`. V kóde sa polia volajú ďalej `pin_*`.
- **Vlastný PIN** je niečo iné, pozri „Vlastný PIN človeka“. Prvé prihlásenie z novej IP adresy = kľúč + kód z mobilu + PIN; z tej istej adresy potom `Server.login_hours` (12), najviac do nového PIN-u, stačí kľúč (rozhodnutie majiteľa: 2FA iba raz za čas). Miesto = IP adresa, nie počítač. `sudo -i` = iba PIN, **v každej novej relácii znova** (majiteľ, 0.9.77, `timestamp_type=tty`), v tej istej relácii si ho server pamätá `root_hours` (4). 0 = vždy. Bez terminálu (`ssh server sudo …`) sa nepamätá nič.
- **Tlačidlá pri účte** (majiteľ, 0.9.39). Účet **človeka**: Kalendár, Reset 2FA, Reset PIN, **Poslať návod na PPK**, **Nový kľúč** (0.9.42), Reset konta, Komu patrí, Zablokovať účet, Zmazať účet. Pridať kľúč iba keď kľúč nemá. Prevádzkový a „Kto zodpovedá“ pri človeku nie sú, za svoj účet zodpovedá sám; správcovia, ktorí tam už boli, ostávajú. **Služby**: Pridať kľúč, **Prevádzkový** (0.9.51) a **Kto zodpovedá** (do 0.9.38 „Správcovia“, v kóde `caretakers`).
- **Patrí pod** (0.9.39): pod menom človeka je Firma / Úsek / Oddelenie zo skupín kontaktov NetBoxu, všetky úrovne (`companies.under`). Nič sa neukladá: kto sa presunie v kontaktoch, presunie sa aj tu. Kto v kontaktoch nie je, má to napísané, nič sa neháda.
- **Každý odoslaný mail je v audite** (majiteľ, 0.9.43): „Odišiel mail“, predmet, komu a kto to spustil. Text mailu, kód ani kľúč tam nikdy nie sú. Zapisuje to `mailer.send` samo, nový mail musí poslať `server=` alebo `person=`. Neodoslaný je „Mail neodišiel“ aj s dôvodom. Malý audit servera (`audit_of`) ukáže aj to, čo nepatrí jednému serveru, ale človeku, ktorý tam má účet: maily, nový kľúč, Reset PIN.
- **Dva audity:** veľký pre všetko (menu Audit) a malý pri každom serveri (záložka Audit, 0.9.26). Oba čítajú tú istú tabuľku `AuditEvent`, filter je `audit_filter`.
- **Päť zlých pokusov pri `sudo`** (PIN, aj po troch na jeden príkaz) = účet zablokovaný na 15 minút **a odpojený zo servera** (`kick_out` v agentovi, 0.9.26). Pri prihlasovaní cez ssh sa iba zablokuje, otvorené spojenia ostanú: kto má ukradnutý kľúč, nesmie odpájať majiteľa.
- **Zablokovaný sa na kód vôbec nepýta** (0.9.31): kľúč otvorí iba okno (`blocked_text`, `time_hold`, ten istý stav `held` ako kalendár) s dôvodom, za koľko minút sa odblokuje a že má požiadať správcu. Otvorí ho `time_tick` sám alebo hneď `login_unblock`. Kým okno nie je nastavené, odmietne ho už PAM („gate“ vráti 1).
- **Rámček „Od vášho posledného prihlásenia“** (majiteľ, 0.9.77): prihlásenia (čas, IP, s kódom alebo iba kľúč), zlý PIN a zlý kód, najviac 5 riadkov, rovnaké sú spočítané (`login_note`, `login_said`, `log` v `login.json`). Terajšie prihlásenie v ňom nie je, ukáže sa až pri ďalšom. Kto sa prihlási prvý, ten ho vidí; v audite ostane všetko. Iba okno s konzolou, WinSCP ho neukáže. Mail pri zlom PIN-e nie je, iba po piatich
- **Každá hláška agenta pre človeka má rámček** (majiteľ, 0.9.61, stráži to test `PlainFrame`): pred prihlásením, v oknách, v ponuke, pri sudo aj pri odpájaní (`plain_frame`, bez farieb, iba ASCII, dlhý riadok sa zalomí). Bez rámčeka sú iba otázky (PIN, kód, áno/nie), zoznamy na výber, QR kód a výpis logu alebo aktualizácie
- **Farby rámčekov** (`notice_frame`): odmietnuté prihlásenie = červený okraj, zelené vnútro; uvítanie po prihlásení = zelené; hláška pre root pred prihlásením bez farieb, ssh ich tam nepustí. Hláška po Reset PIN pred kódom z mobilu: rám bez farieb a iba zo znakov ASCII (`plain_frame`, 0.9.58), lebo `ssh` bez UTF-8 by ozdobné znaky vypísal ako čísla.
- Päť zlých kódov zablokuje účet na 15 minút, nie adresu. Správca ho odblokuje hneď: záložka Prístup → Odblokovať (`login_unblock`, 0.9.25), kód, kľúč aj PIN ostávajú.
- **Každé nastavenie kódu má v mobile vlastný riadok**: krycie meno + dátum a čas, napr. `LIPA 29.12. 23h05` (`row` v stave agenta, 0.9.25). Po resete ostáva v mobile starý riadok a s rovnakým menom sa nedali rozoznať. Server riadok napíše pred každou otázkou na kód.
- **Reset konta, Reset 2FA, zablokovanie účtu a pozastavenie kľúča odpoja otvorené SSH spojenia účtu** (0.9.24, `disconnect` v agentovi), aj keď je v nich root. Pri kľúči iba vtedy, keď na účte neostal iný platný kľúč (inak by to odpojilo kolegu na firemnom účte). Služby, cron a čo beží na pozadí ide ďalej.
- Zobratie roota meno účtu nemení: `-la` ostane `-la`, iba sa z neho nedá do roota.
- **Zobrazuje sa dôvod**: kto má podľa kalendára zatvorené, vidí na serveri prečo, dokedy a komu volať, vo formáte času z Nastavení (0.9.29).
- Root iba cez obálku, každý človek vlastný účet.

## Keď sa niečo pokazí

| Prípad | Riešenie |
|---|---|
| človek chce aj druhý druh účtu | druhý riadok `Person` s rovnakým mailom (`Person.twins`), `kind` la/lu, vlastný aktivačný kód, PIN a kľúč; mail, meno, telefón a koniec platia pre oba |
| `-lu` a root | nikdy: tlačidlo nie je, `AccessView.change` odmietne |
| zlý login pred účtom | políčko Login vo formulári |
| zlý login, účet už je, nikto sa neprihlásil | Zmeniť login (0.9.5): starý účet sa zablokuje, nový aktivačný kód a kľúč |
| zlý login po prvom prihlásení | nemení sa, človek sa ukončí a pridá nanovo |
| aktivačný kód vypršal, päť zlých pokusov pri telefonáte | Nový aktivačný kód a kľúč, nový kľúč ide na servery sám; **starý treba pozastaviť ručne** |
| má kľúč na Linuxe, chýba mu .ppk (alebo naopak) | Poslať návod na PPK (0.9.42). Kľúč ostáva, na serveri sa nič nemení |
| stratil oba súbory s kľúčom | Nový kľúč (0.9.42). Najprv spoznať hlas alebo osobne. Ukradnutý počítač alebo mobil: Reset konta |
| „ma teraz podla kalendara ZATVORENE“ | Prístup → Kalendár → Otvoriť hneď na 1–8 h, alebo Vypnúť kalendár |
| dobrý mobil, ale „nesprávny kód“ | starý riadok v mobile po resete alebo ten istý kód druhýkrát (platí iba raz, aj po okne s QR) |
| stratený mobil | Reset 2FA (hneď odíde mail s novým aktivačným kódom), vlastný PIN ostáva, Zavolať mu |
| zabudnutý PIN | Reset PIN (0.9.39). Najprv spoznať hlas alebo osobne, mail je aj v ukradnutom mobile |
| `sudo -i` hovorí, že PIN je zo včera | okno ostalo otvorené cez polnoc: odhlásiť a prihlásiť, alebo `sudo netbox-linux-agent --login-newpin` |
| nový účet po zmazanom | nový aktivačný kód a kľúč (`Person.key_servers` prázdne), starý kľúč sa zahodí v `backups.finished` |
| `ssh root@server` sa pýta na heslo, ktoré nikdy nezoberie | Prístup → riadok root → prepínač **Hláška pre root** (0.9.30, agent `root_ssh`, `ROOT_SAYS`): rámček PROTECTED SERVER, vždy po anglicky, a na heslo sa nepýta. Bez farieb, ssh ich pred prihlásením vypíše ako text; bez mena servera, vidí to hocikto. Nový text si agent po aktualizácii vymení sám (`root_says_again`). `no` ostáva `no`, cudzí Banner sa neprepíše. Hlášku vidí aj ten, kto ide na root kľúčom |
| účet treba preč | Zmazať účet (0.9.7), dá sa obnoviť zo zálohy |
| odchod človeka | Ukončiť prístup. **POZOR: pozastaví všetky jeho kľúče, aj ten na roote. Nikdy, kým je to jediná cesta na server** |

## Reset konta

Tlačidlo na záložke Prístup aj na stránke človeka → PIN správcu (`data-ask-pin` v `base.html`, `accounts.confirm(second=False)`) → `PersonView.restart`: `login_reset` (starý kód končí) → `send_reset` (mail: staré neplatí, čo zmazať; musí ísť pred novým kľúčom, súbor má rovnaké meno) → `send_pin` + `send_key` → `login_on` s novým kľúčom → `key_remove` **všetkých** kľúčov, ktoré na účte boli. Mail človeka treba znova overiť telefonátom. Účet, súbory a práva ostávajú, platí pre všetky servery s týmto loginom. Potom telefonát ako pri novom účte. Zruší aj vlastný PIN. Reset 2FA mení iba kód z mobilu, Reset PIN iba PIN, „Nový aktivačný kód a kľúč“ iba tie dva.

## Stratený súbor s kľúčom (majiteľ, 0.9.42)

Súbory sú dva, kľúč je jeden: `login.ppk` (PuTTY, WinSCP) a `id_ed25519_<login>` (Linux, Mac). NetBox súkromný kľúč po odovzdaní maže a server má iba verejný, preto sa **ten istý kľúč znova poslať nedá** a ukladať sa nebude. Správca sa opýta: „Máte kľúč na Linuxe?“

- **Áno → Poslať návod na PPK** (`persons.send_guide`, bez PIN-u, lebo v maile nie je nič tajné a nič sa nemení). Mail má hotový príkaz s menom jeho súboru (`ppk_commands`), spúšťa sa na počítači človeka, nikdy nie na serveri. Je v ňom aj opačný smer.
- **Nie → Nový kľúč** (PIN správcu, `PersonView.replace_key`): `persons.replace_key` → `login_on` s novým kľúčom → `key_remove` všetkých starých kľúčov človeka (aj pozastavených; cudzí kľúč na účte ostane) → až nakoniec mail s oboma súbormi. Všetko alebo nič, na všetkých serveroch s týmto loginom. Súkromný kľúč sa do databázy vôbec neuloží. **Aktivačný kód, kód z mobilu, PIN aj overenie mailu ostávajú.** Agent zabudne zapamätané adresy (`seen`) a sudo, takže si kód aj PIN vypýta znova. Otvorené spojenia neodpája. Ak starý kľúč funguje aj na inom účte (firemný), NetBox to napíše a nechá ho tak.
- Kto má vlastný kľúč (`own_key`), tlačidlá nemá, NetBox jeho kľúč nevyrobil.

## Rýchlosť stránok

Jazyk a formát času sa pri zobrazení stránky zisťujú raz (`i18n.chosen`, pamätá sa v požiadavke GET). Predtým bol na každé slovo dotaz do databázy a audit sa načítaval aj 10 sekúnd (0.9.43).

## Čo sa stane po kliknutí (majiteľ, 0.9.43)

Každé tlačidlo, prepínač aj šípka pri prejdení myšou ukáže okienko s vetou, čo sa po kliknutí stane. Text je v `title` pri tlačidle, inak sa zoberie otázka z `data-ask` bez posledného „Pokračovať?“. Kreslí to jeden skript v `base.html` (`#la-tip`), funguje aj z klávesnice. **Nové tlačidlo bez vysvetlenia neprejde testom** (`Tips`). Text hovorí, čo sa stane, nie ako sa tlačidlo volá.

## Maily človeku podľa akcie

Každá akcia má vlastný predmet a text, čo sa stalo a čo treba spraviť. Nikdy v nich nie je meno servera, iba krycie. Nová akcia s účtom = doplniť sem aj do kódu.

**Postup pre WinSCP je v každom maile, kde ide o kľúč** (majiteľ, 0.9.44): nový prístup 2/2, Reset konta 3/3, Nový kľúč, návod na PPK. Jeden text `persons.winscp_steps`, značka `{winscp}`: adresa servera a meno účtu, **heslo nechať prázdne**, kde vybrať `.ppk` (slovenské aj anglické názvy), zrušiť „Odpovedať heslom na prvú výzvu“ (uložené heslo by sa poslalo namiesto kódu a rátalo sa ako zlý pokus), potom kód z mobilu a PIN. Kto má v Nastaveniach vlastný text mailu bez `{winscp}`, tomu sa postup pridá na koniec.

| Akcia | Mail | Kód |
|---|---|---|
| nový účet | (1/2) polovica aktivačného kódu, (2/2) kľúč a postup | `send_pin` „new“, `send_key` |
| účet na ďalšom serveri | jeden mail s aktivačným kódom, kľúč ostáva | `one_pin` „server“ |
| Reset 2FA | jeden mail „Reset 2FA“: starý kód neplatí, aktivačný kód, postup. Vždy nový | `one_pin` „2fa“ |
| Reset konta | (1/3) čo zmazať, (2/3) polovica aktivačného kódu, (3/3) kľúč | `send_reset`, `send_pin` „reset“, `send_key` |
| Poslať návod na PPK | jeden mail s príkazom, bez kľúča | `persons.send_guide` |
| Nový kľúč | jeden mail s oboma súbormi: starý neplatí, čo zmazať, kód a PIN ostávajú | `persons.send_new_key` |
| PIN zvolený prvýkrát alebo po Reset PIN | „PIN je nastavený“: kde a ako často sa zadáva. Pri dennej zmene nič | `ownpin.told` |
| pokus cez WinSCP bez dnešného PIN-u alebo s nenastavenou 2FA | „NIE cez WinSCP: najprv…“. **Príde vždy**, aj po zlom kóde z mobilu (majiteľ, 0.9.46): po správnom kóde do minúty, po zlom asi po 2 až 3 minútach. Najviac raz za 15 minút (`MAIL_AGAIN`, do 0.9.46 raz za deň), po každom Reset PIN hneď znova. **Každý pokus je v audite** servera červeným „Nepustený: najprv treba PuTTY“ (majiteľ, 0.9.47) | `ownpin.no_window`, `late` v agentovi |
| Reset PIN | jeden mail: PIN zrušený, otvorené spojenia sa odpoja, kľúč aj kód ostávajú, nový si zvolí na serveri | `ownpin.reset` |
| Nový aktivačný kód (nestihol to) | jeden mail s aktivačným kódom, kľúč ostáva | `send_pin` „again“ |
| kód nastavený | „Kód z mobilu je nastavený“ | `logins.tell` |
| päť zlých pokusov * | „Prihlásenie na účet … je zablokované“, človeku aj správcom | `logins.tell` |
| odblokovanie, zablokovanie a povolenie účtu alebo kľúča, dať a zobrať root, zmazanie účtu * | jedna veta | `logins.told_owner` |
| Kalendár: pravidlo, dni, predĺženie, vypnutie * | jedna veta a čo platí; obnova po 30 dňoch nič neposiela | `logins.told_owner`, `params.mail` |

\* vypína sa v Linux Agent → Mail (`Settings.mail_owner`). Vlastný text správcu (Texty mailov) platí iba pre nový účet a mail s kľúčom.

## Vlastný PIN človeka (0.9.39, iba testovacie servery)

**Overil majiteľ na svojom testovacom serveri** (0.9.40): najprv kód, potom PIN; `sudo -i` pýta iba PIN. Ešte neoveril: zmenu na ďalší deň, Reset PIN, maily.

Tretia poistka popri kľúči a kóde z mobilu, pre prípad ukradnutého mobilu spolu s kľúčom. Rozhodol majiteľ. NetBox: `ownpin.py`, `Person.own_pin`, `own_pin_at`; agent: časť „the own PIN of a person“.

| Kedy | Čo sa pýta |
|---|---|
| prihlásenie | najprv kód z mobilu, **potom zvlášť PIN**, nikdy nie naraz (majiteľ, 0.9.40). Zlý PIN: v tom istom spojení sa pýta už iba PIN. Kým si server miesto pamätá (12 h, najviac do nového PIN-u), nič |
| `sudo -i` | iba PIN; v každej novej relácii znova, v tej istej sa pamätá 4 h, aj cez dennú zmenu PIN-u. Hneď sa zabudne po Reset PIN, Reset 2FA, Reset konta a pri novom kľúči (`forget_sudo`) |
| prvé prihlásenie dňa | nový PIN dvakrát (`own_window`, spúšťa ho `/etc/profile.d`). Keď si server prihlásenie pamätal, najprv doterajší PIN. **Iba cez PuTTY alebo ssh**, WinSCP dovtedy nepustí (0.9.45) |
| prvé prihlásenie vôbec | po QR kóde alebo po kóde z mobilu si ho zvolí |

- 6 číslic. Zakázané: rovnaké, rad, opakovanie, posledné použité a líšiaci sa iba jednou číslicou od posledného (`own_why`), aj od zrušeného cez Reset PIN.
- **Koľko posledných sa nesmie opakovať** (majiteľ, 0.9.50): 3 až 12, základ 6 (`PIN_MANY`). `Settings.pin_history` pre všetkých, `Person.pin_history` iba pre jeden účet na všetkých jeho serveroch (prázdne = podľa Nastavení), výber v rozbalenom riadku účtu sa uloží hneď (`AccessView.many`, audit `own_pin_many`). Na server ide s PIN-mi (`many` v `ownpin.exchange`), agent drží posledných 12 odtlačkov (`OWN_MANY`), väčšie číslo teda platí hneď. História je na serveri, server, ktorý bol dlho vypnutý, pozná iba to, čo dostal.
- **Jeden účet = jeden PIN na všetkých serveroch.** Server pošle nový odtlačok hneď (`agent/pins/`), ostatné ho dostanú pri kontakte, a keď človek stojí pri dverách so starým, server sa NetBoxu opýta vtedy. Novší čas vyhráva, čas určuje NetBox. `-la` a `-lu` sú dva účty, teda dva PIN-y.
- **NetBox nejde = nič sa nemení a zmena sa nepýta** (`own_old`, podľa posledného kontaktu), inak by mal každý server iný PIN. Deň sa počíta podľa polnoci NetBoxu.
- **NetBox PIN nevidí.** Šesť číslic sa z odtlačku dá uhádnuť, preto je iba šifrovaný (`backups._secrets`), nikdy v úlohe, audite ani maile. Kto je root na serveri, k odtlačku sa dostane; na prihlásenie však PIN sám nikdy nestačí, treba kľúč a mobil (alebo miesto, ktoré si server ešte pamätá).
- Päť zlých pokusov dokopy (kód aj PIN) = 15 minút.
- Slovo `Password:` pod výzvou na PIN píše systém (`pam_exec`), zmeniť sa nedá. Preto je nad ním naša veta.
- **Reset PIN**: PIN správcu, mail človeku, servery do minúty zahodia PIN aj pamäť prihlásenia, takže sa server najprv opýta na kód z mobilu a potom si človek zvolí nový PIN. Reset 2FA PIN nechá. Reset konta, ukončenie človeka a zmazanie posledného účtu ho zrušia.
- **PIN zmenený druhýkrát v ten istý deň** (majiteľ, 0.9.77): mail človeku (`ownpin.again`, kedy, krycie meno servera) a audit `own_pin_again`. Denná zmena a Reset PIN ho neposielajú
- **Reset PIN odpojí otvorené spojenia účtu** (majiteľ, 0.9.49; dovtedy ostávali): PuTTY, WinSCP aj root vnútri, na každom serveri pri najbližšom kontakte, teda do minúty. V PuTTY najprv vidno dôvod (`own_cut` v agentovi). Služby, cron a procesy na pozadí idú ďalej. Kto sa práve prihlasuje a server sa o Resete dozvie vtedy, toho nechá dôjsť po okno na nový PIN. Reset konta odpája tiež (`login_reset`). Ukončenému človeku sa PIN na servery už neposiela, odpojí ho pozastavenie kľúča.
- Zapína sa samo: checkin `own_pin` (testovací server so zmenami účtov) → `own_switch` prepíše PAM a sudoers rovnako ako pri prvom človeku. Vypnutie označenia TESTOVACÍ vráti pôvodný stav.
- **PAM v sshd:** za našimi krokmi (okrem Google) nesmie byť `pam_deny`. sshd nastavuje prihlásenie v inom procese, `pam_exec` tam odpovie „ignore“, preskočenie sa nestane a deny odpojí správneho človeka. Stráži `OwnPin.test_pam`.
- Okno na serveri ukazuje naraz iba jednu vec: zatvorený kalendár → zablokovaný účet → nastavenie kódu alebo zmena PIN-u.
- **Bez dnešného PIN-u sa nedostane dnu nič okrem okna na jeho zvolenie** (majiteľ, 0.9.45). Platí po Reset PIN, keď PIN nikdy nebol, aj keď je zo včera. Do 0.9.44 tu mapa protirečila sama sebe: prihlásenie malo chcieť PIN, ale WinSCP bez neho púšťal na kľúč a kód z mobilu.
  - Kto nemá dnešný PIN, je v skupine `nb-ssh-pin` (`own_gate`, po každom kontakte s NetBoxom a každých 15 s). sshd mu spustí iba `own_door`: v termináli okno na nový PIN a hneď potom shell (kto má ponuku, ten ponuku), bez terminálu (WinSCP, scp, príkaz) koniec. Tunely nejdú, kým sa neprihlási znova.
  - Zapamätané miesto platí iba s PIN-om, s ktorým vzniklo (`login_known`), cez polnoc teda neprejde. Miesto, kde si človek nový PIN zvolil, sa zapamätá hneď, WinSCP odtiaľ ide bez otázok.
  - **Zvláštne vynucovanie PIN-u iba pre WinSCP nerobiť** (majiteľ, po 0.9.47): po zvolení PIN-u ide z toho istého miesta bez otázok, kým platí zapamätanie (12 h). Overil majiteľ v skutočnom WinSCP: bez PIN-u nepustí, mail príde, po zvolení pustí. Všetko stráži server, na verzii WinSCP to nezávisí.
  - Dôvod vidno nad otázkou na kód. Pri zapamätanom mieste sa WinSCP nič nepýta a iba skončí, dôvod je v maile.
  - NetBox nejde: PIN zo včera platí ďalej aj pre WinSCP. Zrušený nie.
- Keď sa cez WinSCP niekto pokúsi bez dnešného PIN-u (`late`), aj so zlým kódom z mobilu (0.9.46: vtedy asi po 2 minútach, dovtedy server nevie, či niekto iba nepíše kód v PuTTY), NetBox pošle mail „NIE cez WinSCP: najprv si zvoľte nový PIN“, najviac raz za 15 minút, po každom Reset PIN hneď znova (0.9.47); každý pokus je aj v audite, WinSCP sám píše iba nezrozumiteľné „Nemožno inicializovať protokol SFTP“. Pri nenastavenom kóde z mobilu WinSCP nepustí server vôbec (QR kód neukáže) a mail povie to isté o 2FA. Inak WinSCP kód aj PIN pýtať vie.
- **Odznak PIN pri účte** ukazuje, čo vie NetBox (`logins.with_pin`), nie výpis zo servera, ten býva starší (0.9.43). Zelený PIN = zvolený, „PIN zrušený, nový si zvolí pri prihlásení“ = po Reset PIN alebo Reset konta, „PIN ešte nie je zvolený“ = nikdy ho nemal.
- **Server vždy povie, prečo sa pýta** (majiteľ, 0.9.41): po Reset PIN „správca zrušil váš PIN“ nad otázkou na kód, po Reset 2FA a Reset konta „správca resetoval vaše prihlásenie“ v okne (`again`). Kto nečítal mail, musí to vedieť odtiaľ.
- „bez prihlásenia dní: 30“ a viac pri účte (`access.IDLE`), nič sa samo nevypína.

## Kalendár účtu (0.9.29, iba testovacie servery)

Server → Prístup → **Kalendár** pri účte s kódom (tlačidlo v riadku „Kalendár: pravidlo“ aj medzi tlačidlami pod účtom, 0.9.35) (`CalendarView`, `times.py`, `AccessTime`; bez riadka alebo `on=False` = dá sa vždy).

| Čo | Ako |
|---|---|
| pravidlo | pracovné dni a hodiny bez sviatkov (`week`), iba vybrané dni (`days`), každý deň (`all`); k tomu platí od – do |
| dni dopredu | označiť viac dní naraz → Zapnúť (hodiny alebo celý deň), Vypnúť, Vrátiť podľa pravidla (`special`), silnejšie ako pravidlo |
| Predĺžiť / Otvoriť hneď | 1, 2, 4, 8 h (`extra_from`, `extra_to`), silnejšie ako všetko, aj ako platí do |
| sviatky a pracovné dni | UserPIN `netbox_user_pin/work.py`, druhý kalendár nerobiť. Bez knižnice `holidays` sa krajina nedá uložiť a stránka to hlási |
| pásmo | pri účte, predvolene pásmo NetBoxu; keď je UTC a jazyk slovenský, Europe/Bratislava |
| dátum a čas | Nastavenia → EU `31.12.2026 14:30` / USA `12/31/2026 2:30 PM` (`Settings.time_format`): stránky, maily, server. V kóde `i18n.stamp`, filtre `dt`, `dts`, `day`, nikdy nie `date:"d.m.Y"` |

- NetBox vypočíta úseky na 366 dní a pošle ich (`login_time`); server ich stráži sám, aj keď NetBox nejde. `times.renew` každú hodinu: nové po 30 dňoch, alebo keď má server iný kalendár (`code.cal` ≠ `sent`); bez mailu, po chybe raz za deň.
- Agent (`time_tick` každých 15 s): zatvorené = kľúč otvorí iba okno s dôvodom a najbližším časom (`time_text`), stav `held`. `login_check` sa pozerá na hodiny aj sám, keby agent meškal. Kto je dnu, dostane na konci správu a **30 minút** (`TIME_GRACE`), v nich ide aj `sudo`, potom `disconnect`. Služby a cron idú ďalej.
- Po prihlásení mu server napíše, že účet je viazaný na kalendár a dokedy má otvorené.
- Reset 2FA, Reset konta a vypnutie prepínača Root kalendár nemenia, zmazanie účtu ho zmaže.
- Účet s rootom (`-la`) má mimo času zatvorené tiež: vtedy ostáva Predĺžiť v NetBoxe alebo konzola a obálka.

## Zmazanie účtu

**Účet po odinštalovanom programe** (majiteľ, 0.9.76; zatiaľ iba testovacie servery, `TEST_ACTIONS`): Debian účty programov pri odinštalovaní nemaže. Agent ho spozná (`mark_leftovers`: číslo pod 1000, bez prihlásenia, hesla a kľúča, nič pod ním nebeží, distribúcia taký program pozná a nie je tu), v Prístupe je „Ostal po odinštalovanom programe“ a kôš priamo v riadku → PIN + 2FA → `user_leftover`. Agent (`delete_leftover`) všetko overí znova (služby, cron, nastavenia `named_in`, ACL, procesy), `userdel` **bez** `-r`: súbory ostanú, ako sú, a úloha ich vypíše. Bez zálohy. Ručne urobený účet sa neoznačí. Iba Debian a Ubuntu

**Nepoužitý účet** (`backups.fresh`: stav kódu `setup` alebo `open`, nikto nedokončil prvé prihlásenie, agent ≥ 0.9.16) → iba PIN + 2FA → `user_delete` s `fresh`, **bez zálohy**. Agent si to overí sám (`only_new`: iba súbory z `/etc/skel` a kľúč, žiadna pošta, cron ani súbory inde), inak nezmaže nič a hodinu sa ponúka iba cesta so zálohou. **Používaný účet**, vždy so zálohou:

`user_check` (väzby, nič nemení) → stránka ukáže väzby → PIN + 2FA → `backups.new` (kľúč zálohy) → `user_delete`: zablokuje, prehľadá znova (`account_links`), zálohuje aj súbory inde (`outside_files`, bez rekurzie), prečíta zálohu späť, `userdel -r` → `backups.finished`. Kľúč ide agentovi až pri checkin (`backups.params`). Zoznam súborov príde so zálohou (`AccountBackup.files`), pri starej zálohe cez `backup_list`; výsledok `user_check` ostáva v `AccountBackup.report`. Rozbaliť, Obnoviť, Zmazať zálohu = `backup_open`, `backup_restore`, `backup_delete`. Obnovený účet je zablokovaný a bez skupín. Posledný správca sa dá zmazať, iba keď root vie práve teraz dnu kľúčom (`root_way_in` v agentovi), inak nie.

Mail o výsledku: vždy ten, kto mazal, a ľudia vybraní na stránke Mail (`backups.mail_people`). Majiteľ zmazaného alebo zablokovaného účtu a pozastaveného kľúča dostane vlastný mail bez názvu servera (`logins.tell_owner`, vypína sa v `Settings.mail_owner`), službe nechodí nič.

Nový šifrovaný údaj v pluginu = doplniť do `backups._secrets()`, inak sa po zmene kľúča UserPIN stratí.

## Čo ešte chýba

- ďalšie právo sudo sa pridá iba po dohode s majiteľom: pevné v agentovi, nikdy text príkazu z NetBoxu a nikdy „všetko okrem“ (cez editor alebo parameter sa z toho dá dostať k plnému rootovi)
- hláška pre človeka bez účtu na všetky servery, zatiaľ iba testovacie (`nobody` v odpovedi na checkin)
- vlastný PIN na ostré servery, keď ho majiteľ vyskúša na testovacích
- zobrať človeku prístup iba na jednom serveri (tlačidlo na záložke Prístup)
- po „Nový aktivačný kód a kľúč“ ponúknuť pozastavenie starého (Nový kľúč ho odoberie sám, 0.9.42)
- úroveň Iba určené veci pre dodávateľa, porovnanie práv so serverom
- Uzavretý root, zatvorenie roota cez SSH, odobratie jeho kľúča
- **platnosť, ešte nie je hotová** (stráži ju sám server, aj keď NetBox nejde; pri účte vidno oba dátumy; nič sa nemaže):
  - koniec PRIHLÁSENIA: nedá sa prihlásiť, služby a cron bežia ďalej
  - koniec ÚČTU: zablokuje sa celý aj s cronom
  - platnosť KĽÚČA do dátumu; kľúč nepoužitý 7 dní od telefonátu sa pozastaví
  - mail osobe aj správcovi 14, 7 a 1 deň vopred a v deň konca, v NetBoxe tlačidlo PREDĹŽIŤ
- **ÚLOHA: root na čas a `-la` po zobratí roota** (majiteľ chce, zapísané po 0.9.24; prístup podľa kalendára je hotový v 0.9.29)
  - root na čas rovnakým kalendárom (`times.py`), po skončení zanikne sám
  - po zobratí roota ostane `-la` ešte 30 dní, koniec sa posunie na najbližší pracovný deň, potom sa zablokuje, nemaže sa; vopred mail
  - najprv iba testovacie servery
- ZABLOKOVAŤ PRIHLÁSENIE, prenos účtu
- maily s heslom a oznámenia, jump server

## Bezpečnosť: pravidlá, aby sa chyby neopakovali

Celý kód bol prejdený ako útočník po 0.9.36. Pred každou zmenou prejdi tento zoznam. **Presný opis diery, ktorá ešte nie je opravená, sem nepatrí** (repozitár je verejný), zapíše sa až s opravou.

- **Žiadny kľúč, heslo ani token v kóde, testoch a histórii.** Pred vydaním hľadať aj v histórii, nielen v súboroch.
- **Tajomstvo v databáze je zašifrované** (`netbox_user_pin.crypto`, vlastné `AAD`) **alebo iba odtlačok.** Platí aj pre to, čo je tam iba na chvíľu. Nový zašifrovaný údaj pridať do `backups._secrets`, inak neprežije zmenu kľúča.
- **Tajomstvo nikdy nie je v `Job.params`, v audite, vo výpise úlohy ani v maile** okrem dohodnutého (prvá polovica aktivačného kódu, nový kľúč osoby).
- **Každá stránka má `perm`.** Čo mení, kto sa kam dostane alebo ktorý stroj je ktorý server, chce `manage_server` a potvrdenie cez `accounts.confirm`, nie iba právo na úpravu.
- **Platia aj obmedzenia práv z NetBoxu** (právo iba na niektoré objekty), nielen áno/nie: server vždy cez `PluginView.server()`, zoznam cez `accounts.servers_of`. Skúša sa to testom s obmedzeným používateľom.
- **Čo príde od servera, je cudzí text**: meno, komentár kľúča, verzia, výpis. Skontrolovať, skrátiť, nikdy `|safe` ani skladanie HTML, a pri výbere ukázať, odkiaľ pochádza.
- **Čo ide bez prihlásenia, má strop**: veľkosť, počet, čas. Najprv overiť kľúč, až potom rozbaľovať a ukladať.
- **Pokusy sa počítajú a posudzujú naraz pod jedným zámkom.** Rátať s tým, že niekto otvorí veľa spojení súčasne.
- **Agent je root a NetBoxu neverí**: akcia iba zo zoznamu, každý údaj overí znova, žiadny shell, žiadne `rm`. Do priečinka používateľa píše iba ako ten používateľ (`as_user`), súbory otvára s `O_NOFOLLOW`.
- **Agent hovorí iba cez overené https**, bez presmerovania a bez proxy z prostredia.
- **Vydanie = kód, ktorý pobeží ako root na všetkých serveroch.** Účet na GitHube s 2FA, do vydania iba cez main, cudzie akcie vo workflow čo najmenej a pevnou verziou. Vydaný tag sa už neprepisuje, každá oprava má nové číslo; workflow existujúce číslo odmietne a cudziu akciu nepoužíva žiadnu.

## Pred vydaním

0. **Repozitár je verejný.** Žiadne osobné údaje nikoho (mená, maily, telefóny, loginy, kľúče). V kóde, testoch, poznámkach, správach commitov ani vydaniach nesmie byť nič o organizácii majiteľa: názov, oddelenia, tvar interných čísel, ľudia, servery, adresy. Iba vymyslené údaje (`firma.sk`, `example`, `192.0.2.x`).
1. Prejdi zmenený postup ako človek, ktorý ho vidí prvýkrát, **aj s údajmi, ktoré už v NetBoxe má** (starý login, starý kľúč, účet s rovnakým menom).
2. Pri každej obrazovke: vidí všetko, čo sa potom nedá zmeniť? Dá sa chyba vrátiť?
3. **Dátum a čas** vždy cez `dt`, `dts`, `day` alebo `ago` (`unixtime` sám nestačí, vypíše americký tvar). Stráži to test `test_dates_as_chosen`.
4. Prejdi časť Bezpečnosť vyššie a **celý zmenený kód ako útočník**: čo pošlem bez prihlásenia, s cudzím kľúčom, s malým právom, z napadnutého servera, veľakrát naraz.
5. Testy pluginu a agenta, živá skúška v kontajneri, `docs/RELEASE.md`, zadanie, táto mapa.
