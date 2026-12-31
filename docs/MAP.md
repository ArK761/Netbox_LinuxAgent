# Mapa projektu

Čítaj pred každou zmenou, po zmene ju oprav. Pravidlá majiteľa sú v `CLAUDE.md`, celé zadanie má majiteľ v súbore HLAVNE_ZADANIE.

## Kde čo je

| Stránka | Adresa (za `/plugins/linux-agent/`) | Trieda vo `views.py` | Šablóna | Logika |
|---|---|---|---|---|
| Servery, detail so záložkami | `servers/`, `servers/<pk>/<tab>/` | ServersView, ServerView | servers, server_* | models |
| **Prístup** (jediná záložka o ľuďoch a účtoch, 0.9.30) | `servers/<pk>/access/#acc-<účet>`, stará `…/users/` presmeruje | AccessView | server_access → `_accounts`, `_account_row`, `_account_more` | access (`everybody`, `root`), logins, persons |
| Obálka (záložka) | `servers/<pk>/envelope/` | EnvelopeView | server_envelope | envelope, rootpw |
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
| Testovacie servery, výbava, zdroje | `testing/`, `base/`, `sources/` | TestingView, BaseEquipmentView, SourcesView | | services, pgp |
| **Malý audit** jedného servera | `servers/<pk>/audit/` | ServerView | server_audit, _events | audit |
| Úlohy, audit, mail, nastavenia | `jobs/`, `audit/`, `mail/`, `settings/` | JobsView, AuditView, MailView, SettingsView | | jobs, audit, mailer |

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
| `backups.py` | zmazanie účtu, zálohy, maily o tom, prešifrovanie | UserPIN crypto, persons | agent `user_delete`, `backup_*` |
| `envelope.py`, `rootpw.py` | obálka a heslo roota | UserPIN crypto, mailer | agent `root_password` |
| `keylines.py` | prenos kľúča medzi servermi, iba šifrovane | UserPIN crypto | agent `ssh_keys` |
| `companies.py`, `events.py` | firmy = skupiny kontaktov, udalosti zo serverov | kontakty NetBoxu | agent `parse_events`, `programs` |
| `restored.py` | server obnovený zo starej zálohy | keylines | `Server.stamp` |
| `mailer.py` | posielanie mailov, iba cez overené TLS | nastavenie Mail alebo UserPIN | komu: iba ľudia vybraní správcom |
| `audit.py` | záznam každej akcie | | text kódu v `templatetags/linux_agent.py` |
| `jobs.py` | hodinová a denná práca | envelope, backups, persons | |
| `agent_file.py`, `version.py` | aktualizácia agenta, verzia pluginu | GitHub | `agent/install.sh`, `README.md` |
| `agent_dist/netbox-linux-agent` | celý agent v jednom súbore | nič, iba Python 3.6+ | sha256 v `tests/test_agent.py` |

Hlavné tabuľky: `Server` → `Job`, `Package`, `RootPassword`, `AccountOwner` (čí je účet), `AccountBackup`. `Person` (jeden login) → `KeyOwner` (čí je kľúč), `AccountOwner`. Ten istý človek = rovnaký mail (`Person.twins`).

## Cesta úlohy

stránka → `queue()` vo views.py (jediný strážca: test. server, kritický účet, NEAKTUALIZOVAŤ) → `Job` → agent si ju vezme pri checkin (Nastavenia, predvolene do 60 s) → výsledok → inventory → stránka sa prekreslí.

Nová akcia = `ACTIONS` v agentovi a v `models.Job` (rovnaké poradie), `ACCOUNT_ACTIONS`, prípadne `TEST_ACTIONS` a `STOP_ACTIONS`, text v `templatetags`, audit, test. Zmena agenta = nová `VERSION` a sha256 v `tests/test_agent.py`.

## Prístup človeka krok za krokom

| Krok | Kto | Čo sa stane | Kód |
|---|---|---|---|
| 1 | správca | server má označenie TESTOVACÍ, zmeny účtov, Obálku a nového agenta | `logins.why_not` |
| 2 | správca | Prístup → Pridať človeka → skupina → Vybrať | `companies.people_tree` |
| 3 | správca | login z interného čísla alebo mailu, vyberie úroveň → **súhrn** (nič sa neuloží) → Potvrdiť a vytvoriť | `AccessView.post` (`sure`), `login` (`access.target`: -la alebo -lu), `make` |
| 4 | NetBox | dva maily: polovica PIN-u, kľúč v dvoch tvaroch | `persons.send_pin`, `send_key` |
| 5 | agent | `user_add` s `login`: účet bez hesla, kľúč, okno | `add_user`, `login_on` |
| 6 | správca | zavolá, zadá prvú polovicu, server povolí 24 h, ukáže sa druhá | `PersonView.allow`, `login_pin` |
| 7 | človek | PuTTY alebo ssh s kľúčom → server raz vypýta PIN → QR → kód → odpojí ho → prihlási sa znova | agent `login_window` |
| 8 | človek | `sudo -i` + kód (nápoveda po prihlásení, iba kto do roota smie) | PAM blok v sudo, sudo-i; `write_root_hint` |

Stavy kódu na serveri: `setup` čaká na telefonát, `open` povolené, `ready` hotové, `broken` niekto zmenil ochranu.

## Dohodnuté s majiteľom, nemeniť bez opýtania

- **Záložka Prístup** (0.9.30): riadok root, ľudia, služby a účty bez človeka, systémové zbalené. Každý účet je tam raz. V riadku iba to, čo treba teraz; zvyšok rozbalí šípka (`data-more`), ostane otvorený aj po obnove stránky. Zablokovať, kľúče a kritický sa potvrdia v riadku, pri kritickom účte s PIN + 2FA (`data-ask-pin="2"`).
- **Root a obálka**: funkčná = zelený odkaz na záložku Obálka, inak výstraha (nemá obálku, alebo prečo nie je v poriadku). Záložka Obálka sa nemení. Ďalší účet s uid 0 má červenú výstrahu.
- **Nového agenta NetBox sám nehľadá** (rozhodnuté po 0.9.31): iba tlačidlo Servery → Skontrolovať novú verziu agenta, potom pri serveri Aktualizovať agenta.
- **Šípka Späť** (0.9.36): každá stránka otvorená z účtu ju má vľavo hore nad nadpisom (`base.html`, premenná `back`) a vráti sa na ten istý rozbalený účet (`at_account`). Nová podstránka vždy pošle `back`. Osoba vie, odkiaľ prišla, z `?at=číslo servera`; bez neho sa vráti do Prístupov.
- **NAJMENEJ KLIKNUTÍ** (po 0.9.29, platí pre každú stránku): čo sa robí s vecou, robí sa priamo pri nej. Zapnúť a vypnúť = prepínač v riadku, nie ďalšia stránka. Hľadať sa nemá nič, hlavné tlačidlo je jedno a vidno ho hneď. Žiadne vyskakovacie okná. PIN a 2FA ostávajú tam, kde sú, pýtajú sa v tom istom riadku.
- **PIN je na jedno použitie** (0.9.23). Súbor s kľúčom nemá heslo. PIN pýta iba server v okne prvého nastavenia, raz pri každom nastavení kódu (nový účet, ďalší server, Reset 2FA, Reset konta). NetBox posiela serveru iba jeho pomalý odtlačok (`logins.pin_params`), nový PIN bez nového kľúča robí `persons.one_pin`.
- Potom už stačí **kľúč + kód z mobilu**. Kód sa z toho istého miesta pamätá `Server.login_hours` (12), do roota `root_hours` (4), 0 = vždy. Prvé prihlásenie po nastavení ho pýta vždy.
- **Dva audity:** veľký pre všetko (menu Audit) a malý pri každom serveri (záložka Audit, 0.9.26). Oba čítajú tú istú tabuľku `AuditEvent`, filter je `audit_filter`.
- **Päť zlých kódov pri `sudo`** (aj po troch na jeden príkaz) = účet zablokovaný na 15 minút **a odpojený zo servera** (`kick_out` v agentovi, 0.9.26). Pri prihlasovaní cez ssh sa iba zablokuje, otvorené spojenia ostanú: kto má ukradnutý kľúč, nesmie odpájať majiteľa.
- **Zablokovaný sa na kód vôbec nepýta** (0.9.31): kľúč otvorí iba okno (`blocked_text`, `time_hold`, ten istý stav `held` ako kalendár) s dôvodom, za koľko minút sa odblokuje a že má požiadať správcu. Otvorí ho `time_tick` sám alebo hneď `login_unblock`. Kým okno nie je nastavené, odmietne ho už PAM („gate“ vráti 1).
- **Farby rámčekov** (`notice_frame`): odmietnuté prihlásenie = červený okraj, zelené vnútro; uvítanie po prihlásení = zelené; hláška pre root pred prihlásením bez farieb, ssh ich tam nepustí.
- Päť zlých kódov zablokuje účet na 15 minút, nie adresu. Správca ho odblokuje hneď: záložka Prístup → Odblokovať (`login_unblock`, 0.9.25), kód, kľúč aj PIN ostávajú.
- **Každé nastavenie kódu má v mobile vlastný riadok**: krycie meno + dátum a čas, napr. `LIPA 29.12. 23h05` (`row` v stave agenta, 0.9.25). Po resete ostáva v mobile starý riadok a s rovnakým menom sa nedali rozoznať. Server riadok napíše pred každou otázkou na kód.
- **Reset konta, Reset 2FA, zablokovanie účtu a pozastavenie kľúča odpoja otvorené SSH spojenia účtu** (0.9.24, `disconnect` v agentovi), aj keď je v nich root. Pri kľúči iba vtedy, keď na účte neostal iný platný kľúč (inak by to odpojilo kolegu na firemnom účte). Služby, cron a čo beží na pozadí ide ďalej.
- Zobratie roota meno účtu nemení: `-la` ostane `-la`, iba sa z neho nedá do roota.
- **Zobrazuje sa dôvod**: kto má podľa kalendára zatvorené, vidí na serveri prečo, dokedy a komu volať, vo formáte času z Nastavení (0.9.29).
- Root iba cez obálku, každý človek vlastný účet.

## Keď sa niečo pokazí

| Prípad | Riešenie |
|---|---|
| človek chce aj druhý druh účtu | druhý riadok `Person` s rovnakým mailom (`Person.twins`), `kind` la/lu, vlastný PIN a kľúč; mail, meno, telefón a koniec platia pre oba |
| `-lu` a root | nikdy: tlačidlo nie je, `AccessView.change` odmietne |
| zlý login pred účtom | políčko Login vo formulári |
| zlý login, účet už je, nikto sa neprihlásil | Zmeniť login (0.9.5): starý účet sa zablokuje, nový PIN a kľúč |
| zlý login po prvom prihlásení | nemení sa, človek sa ukončí a pridá nanovo |
| PIN vypršal, päť zlých pokusov, stratený kľúč | Nový PIN a kľúč, nový kľúč ide na servery sám; **starý treba pozastaviť ručne** |
| „ma teraz podla kalendara ZATVORENE“ | Prístup → Kalendár → Otvoriť hneď na 1–8 h, alebo Vypnúť kalendár |
| dobrý mobil, ale „nesprávny kód“ | starý riadok v mobile po resete alebo ten istý kód druhýkrát (platí iba raz, aj po okne s QR) |
| stratený mobil | Reset 2FA (hneď odíde mail s novým PIN-om), Zavolať mu |
| nový účet po zmazanom | nový PIN a kľúč (`Person.key_servers` prázdne), starý kľúč sa zahodí v `backups.finished` |
| `ssh root@server` sa pýta na heslo, ktoré nikdy nezoberie | Prístup → riadok root → prepínač **Hláška pre root** (0.9.30, agent `root_ssh`, `ROOT_SAYS`): rámček PROTECTED SERVER, vždy po anglicky, a na heslo sa nepýta. Bez farieb, ssh ich pred prihlásením vypíše ako text; bez mena servera, vidí to hocikto. Nový text si agent po aktualizácii vymení sám (`root_says_again`). `no` ostáva `no`, cudzí Banner sa neprepíše. Hlášku vidí aj ten, kto ide na root kľúčom |
| účet treba preč | Zmazať účet (0.9.7), dá sa obnoviť zo zálohy |
| odchod človeka | Ukončiť prístup. **POZOR: pozastaví všetky jeho kľúče, aj ten na roote. Nikdy, kým je to jediná cesta na server** |

## Reset konta

Tlačidlo na záložke Prístup aj na stránke človeka → PIN správcu (`data-ask-pin` v `base.html`, `accounts.confirm(second=False)`) → `PersonView.restart`: `login_reset` (starý kód končí) → `send_reset` (mail: staré neplatí, čo zmazať; musí ísť pred novým kľúčom, súbor má rovnaké meno) → `send_pin` + `send_key` → `login_on` s novým kľúčom → `key_remove` **všetkých** kľúčov, ktoré na účte boli. Mail človeka treba znova overiť telefonátom. Účet, súbory a práva ostávajú, platí pre všetky servery s týmto loginom. Potom telefonát ako pri novom účte. Reset 2FA mení iba kód, „Nový PIN a kľúč“ iba PIN a kľúč.

## Maily človeku podľa akcie

Každá akcia má vlastný predmet a text, čo sa stalo a čo treba spraviť. Nikdy v nich nie je meno servera, iba krycie. Nová akcia s účtom = doplniť sem aj do kódu.

| Akcia | Mail | Kód |
|---|---|---|
| nový účet | (1/2) polovica PIN-u, (2/2) kľúč a postup | `send_pin` „new“, `send_key` |
| účet na ďalšom serveri | jeden mail s PIN-om, kľúč ostáva | `one_pin` „server“ |
| Reset 2FA | jeden mail „Reset 2FA“: starý kód neplatí, PIN, postup. Vždy nový PIN | `one_pin` „2fa“ |
| Reset konta | (1/3) čo zmazať, (2/3) polovica PIN-u, (3/3) kľúč | `send_reset`, `send_pin` „reset“, `send_key` |
| Nový PIN (nestihol to) | jeden mail s PIN-om, kľúč ostáva | `send_pin` „again“ |
| kód nastavený | „Kód z mobilu je nastavený“ | `logins.tell` |
| päť zlých kódov * | „Prihlásenie je zablokované“, človeku aj správcom | `logins.tell` |
| odblokovanie, zablokovanie a povolenie účtu alebo kľúča, dať a zobrať root, zmazanie účtu * | jedna veta | `logins.told_owner` |

| Kalendár: pravidlo, dni, predĺženie, vypnutie * | jedna veta a čo platí; obnova po 30 dňoch nič neposiela | `logins.told_owner`, `params.mail` |
\* vypína sa v Linux Agent → Mail (`Settings.mail_owner`). Vlastný text správcu (Texty mailov) platí iba pre nový účet a mail s kľúčom.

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
- Reset 2FA, Reset konta a Zobrať root kalendár nemenia, zmazanie účtu ho zmaže.
- Účet s rootom (`-la`) má mimo času zatvorené tiež: vtedy ostáva Predĺžiť v NetBoxe alebo konzola a obálka.

## Zmazanie účtu

**Nepoužitý účet** (`backups.fresh`: stav kódu `setup` alebo `open`, nikto nedokončil prvé prihlásenie, agent ≥ 0.9.16) → iba PIN + 2FA → `user_delete` s `fresh`, **bez zálohy**. Agent si to overí sám (`only_new`: iba súbory z `/etc/skel` a kľúč, žiadna pošta, cron ani súbory inde), inak nezmaže nič a hodinu sa ponúka iba cesta so zálohou. **Používaný účet**, vždy so zálohou:

`user_check` (väzby, nič nemení) → stránka ukáže väzby → PIN + 2FA → `backups.new` (kľúč zálohy) → `user_delete`: zablokuje, prehľadá znova (`account_links`), zálohuje aj súbory inde (`outside_files`, bez rekurzie), prečíta zálohu späť, `userdel -r` → `backups.finished`. Kľúč ide agentovi až pri checkin (`backups.params`). Zoznam súborov príde so zálohou (`AccountBackup.files`), pri starej zálohe cez `backup_list`; výsledok `user_check` ostáva v `AccountBackup.report`. Rozbaliť, Obnoviť, Zmazať zálohu = `backup_open`, `backup_restore`, `backup_delete`. Obnovený účet je zablokovaný a bez skupín. Posledný správca sa dá zmazať, iba keď root vie práve teraz dnu kľúčom (`root_way_in` v agentovi), inak nie.

Mail o výsledku: vždy ten, kto mazal, a ľudia vybraní na stránke Mail (`backups.mail_people`). Majiteľ zmazaného alebo zablokovaného účtu a pozastaveného kľúča dostane vlastný mail bez názvu servera (`logins.tell_owner`, vypína sa v `Settings.mail_owner`), službe nechodí nič.

Nový šifrovaný údaj v pluginu = doplniť do `backups._secrets()`, inak sa po zmene kľúča UserPIN stratí.

## Čo ešte chýba


- **ÚLOHA: bezpečnostné opravy 1–7** (z prechodu kódu po 0.9.36). Postup s majiteľom: najprv sa každý bod sám vysvetlí a dohodne, až potom sa všetky opravia naraz v jednom vydaní. Podrobnosti sú mimo repozitára, sem prídu až s opravou.
  - stav: 1 dohodnutý (správcov serverov určuje majiteľ, profil Administrator v UserPIN; ostatní Read, iba pozerajú), 2 dohodnutý, 3 až 7 dohodnuté; **dve vydania** (rozhodol majiteľ): 1. opravy 1–7, hláška, inštalačka, stráženie agenta; 2. vlastný PIN
- **ÚLOHA: hláška „tu nemáš prístup“** (majiteľ, pri bode 2). Kto sa cez SSH prihlási menom, ktoré na serveri nie je, dostane rámček, že tam nemá prístup, a na heslo sa server nepýta. Pokus ide do auditu aj s menom osoby, ak taký login patrí osobe z NetBoxu.
  - rovnaký spôsob ako hláška pre root (vlastný súbor agenta, `sshd_config` sa nemení); overené v kontajneri, že sshd hlášku ukáže aj menu, ktoré neexistuje
  - text zdôrazní, že sa tu nemá prihlasovať; **nikdy nepíše, kde prístup má**, ani meno servera (dalo by sa zneužiť). Žiadna možnosť zadať heslo sa nesmie ukázať
  - majiteľ chce červený rámček a zelené písmo; pred prihlásením ssh farby nepustí (overené), preto zdôraznenie iba textom a rámčekom
  - SSHGuard sa **nedáva** (rozhodol majiteľ): blokuje celú adresu aj s kolegami za ňou. Hláška blokovanie adresy nespomína
  - nesmie sa dotknúť účtov, ktoré na serveri sú, ani servera s doménovými účtami; najprv iba testovacie servery
- **ÚLOHA: inštalačka a plná verzia agenta** (majiteľ, pri bode 3). Inštalačný príkaz dá na server iba inštalačku (bash): ohlási meno servera a systém a čaká na token, nič iné nerobí ani nečíta. Správca potvrdí s PIN-om → token → až potom sa z NetBoxu stiahne plná verzia, overí sa jej odtlačok a inštalačku nahradí
  - plná verzia ostáva čitateľný text, **nie binárka** (dohodnuté): v kóde nie je tajomstvo a chráni ju odtlačok. Súbor agenta otvorí iba root (0700)
- **ÚLOHA: agent stráži sám seba** (majiteľ, pri bode 3)
  - bežiaca plná verzia sleduje svoj súbor; keď ho zmení niekto iný ako aktualizácia, vráti správny a ohlási to do NetBoxu (audit aj s tým, kto bol prihlásený, výstraha pri serveri, mail vybraným). **Nikoho neodpája** (rozhodol majiteľ)
  - NetBox pozná správny odtlačok a porovná ho pri každom kontakte
  - aktualizácia z NetBoxu ani nový inštalačný príkaz nesmú spustiť poplach
  - hranica: kto má plný root, vie agenta najprv zastaviť. Úplná ochrana je až Uzavretý root
- **ÚLOHA: vlastný PIN človeka** (majiteľ). Tretia poistka popri kľúči a kóde z mobilu: nosí ho iba v hlave, pre prípad ukradnutého mobilu spolu s kľúčom
  - 6 číslic. Zakázané: rovnaké číslice (111111), rad (123456, 654321), opakovanie (121212, 123123), posledné použité a taký, čo sa od včerajšieho skoro nelíši
  - zvolí si ho pri prvom prihlásení hneď po overení kódu z mobilu, zadá ho dvakrát; píše to mail aj okno na serveri
  - **mení sa každý deň** (rozhodol majiteľ: papierik prestane platiť). Pri prvom prihlásení dňa starý PIN platí iba na zmenu. To isté po dlhšej neprítomnosti, aj po týždni
  - server má iba pomalý odtlačok; zlý PIN a zlý kód majú rovnakú hlášku; 5 zlých = 15 minút
  - Reset PIN v NetBoxe, overenie človeka v tej chvíli ako pri Reset 2FA. Pozor: v ukradnutom mobile je aj pošta, preto spoznať hlas alebo osobne
  - dnešný PIN z mailu a telefonátu premenovať na aktivačný kód, aby sa to neplietlo
  - **jeden účet = jeden PIN na všetkých serveroch.** Zmení sa raz, NetBox roznesie odtlačok na ostatné
  - **keď NetBox nejde, PIN platí všade ďalej:** server vtedy zmenu nepýta, inak by mal každý server iný PIN. Zmena sa vypýta, keď NetBox zase ide
  - dlhá neprítomnosť, aj 30 dní: prihlási sa starým PIN-om a kódom a hneď si zvolí nový; správca v NetBoxe vidí, kto sa 30 dní neprihlásil
  - WinSCP a iný prenos súborov okno neukáže (server to pozná, spojenie nemá obrazovku). Keď treba zmenu PIN-u, človeku raz za deň príde z NetBoxu mail, že si ho má najprv zmeniť cez PuTTY alebo ssh
- **KOLÍZIE pred vlastným PIN-om** (skontrolované pred prvým vydaním, vyriešiť pred druhým):
  - *kód sa z toho istého miesta pamätá 12 hodín* × *PIN chráni pri ukradnutom kľúči*: v tých hodinách by sa nepýtal ani PIN, stačil by kľúč. **Musí rozhodnúť majiteľ**
  - *PIN je na jedno použitie, potom stačí kľúč a kód* × *PIN každý deň*: nové platí, staré vety v tejto mape, v mailoch a v okne prepísať; prvý sa volá aktivačný kód
  - *NetBox PIN nevidí* × *NetBox roznáša odtlačok*: 6 číslic sa z odtlačku dá uhádnuť, preto odtlačok iba šifrovane (`backups._secrets`), nikdy v `Job.params` ani v audite
  - okno na serveri ukazuje naraz iba jednu vec, poradie: zablokovaný → zatvorený kalendár → zmena PIN-u
  - človek s `-la` aj `-lu` má dva účty, teda dva PIN-y (jeden účet = jeden PIN)
  - Reset 2FA nechá PIN a vypýta si ho; Reset konta zruší aj PIN; zmazanie účtu ho zmaže
  - vyriešiť: či PIN pýta aj `sudo -i`
- zobrať človeku prístup iba na jednom serveri (tlačidlo na záložke Prístup)
- po novom kľúči ponúknuť pozastavenie starého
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
- **Tajomstvo nikdy nie je v `Job.params`, v audite, vo výpise úlohy ani v maile** okrem dohodnutého (prvá polovica PIN-u, nový kľúč osoby).
- **Každá stránka má `perm`.** Čo mení, kto sa kam dostane alebo ktorý stroj je ktorý server, chce `manage_server` a potvrdenie cez `accounts.confirm`, nie iba právo na úpravu.
- **Platia aj obmedzenia práv z NetBoxu** (právo iba na niektoré objekty), nielen áno/nie. Skúša sa to testom s obmedzeným používateľom.
- **Čo príde od servera, je cudzí text**: meno, komentár kľúča, verzia, výpis. Skontrolovať, skrátiť, nikdy `|safe` ani skladanie HTML, a pri výbere ukázať, odkiaľ pochádza.
- **Čo ide bez prihlásenia, má strop**: veľkosť, počet, čas. Najprv overiť kľúč, až potom rozbaľovať a ukladať.
- **Pokusy sa počítajú a posudzujú naraz pod jedným zámkom.** Rátať s tým, že niekto otvorí veľa spojení súčasne.
- **Agent je root a NetBoxu neverí**: akcia iba zo zoznamu, každý údaj overí znova, žiadny shell, žiadne `rm`. Do priečinka používateľa píše iba ako ten používateľ (`as_user`), súbory otvára s `O_NOFOLLOW`.
- **Agent hovorí iba cez overené https**, bez presmerovania a bez proxy z prostredia.
- **Vydanie = kód, ktorý pobeží ako root na všetkých serveroch.** Účet na GitHube s 2FA, do vydania iba cez main, cudzie akcie vo workflow čo najmenej a pevnou verziou. Vydaný tag sa už neprepisuje, každá oprava má nové číslo (dohodnuté).

## Pred vydaním

0. **Repozitár je verejný.** Žiadne osobné údaje nikoho (mená, maily, telefóny, loginy, kľúče). V kóde, testoch, poznámkach, správach commitov ani vydaniach nesmie byť nič o organizácii majiteľa: názov, oddelenia, tvar interných čísel, ľudia, servery, adresy. Iba vymyslené údaje (`firma.sk`, `example`, `192.0.2.x`).
1. Prejdi zmenený postup ako človek, ktorý ho vidí prvýkrát, **aj s údajmi, ktoré už v NetBoxe má** (starý login, starý kľúč, účet s rovnakým menom).
2. Pri každej obrazovke: vidí všetko, čo sa potom nedá zmeniť? Dá sa chyba vrátiť?
3. Prejdi časť Bezpečnosť vyššie.
4. Testy pluginu a agenta, živá skúška v kontajneri, `docs/RELEASE.md`, zadanie, táto mapa.
