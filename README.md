# NetBox Linux Agent

Plugin pre **NetBox 4.7** a malý agent pre Linux servery. V NetBoxe vidíš, čo na serveroch je, a odtiaľ ich aj aktualizuješ.
*English below.*

## Čo vidíš v NetBoxe
- **Aktualizácie**: nainštalovaná a dostupná verzia, bezpečnostné zvlášť. Spustíš vybrané, len bezpečnostné alebo všetky, aj na viacerých serveroch naraz. Vidíš celý výpis.
- **Balíčky**: všetky nainštalované (apt, dnf) a hľadanie, na ktorom serveri je napr. `openssl` a v akej verzii.
- **Softvér mimo balíčkov**: `/opt`, `/srv`, `/var/www`, `/usr/local`, snap, flatpak, docker/podman. Pri známych (napr. `/opt/netbox`) aj verzia.
- **Používatelia a práva**: root, plné alebo obmedzené sudo aj s pravidlami, skupiny s právami roota (docker, lxd…), stav hesla, SSH kľúče (len typ a komentár).
- **Systém**: OS, kernel, disky, IP, bežiace a chybné služby, otvorené porty, či treba reštart.
- Server sa dá prepojiť so zariadením alebo virtuálnym strojom, stav je potom aj na jeho stránke.

Podporované: Debian, Ubuntu (apt), RHEL, Rocky, Alma, Fedora (dnf). Na serveri treba systemd a Python 3.6+.

## 1. Plugin (NetBox server)
Pri prvej inštalácii najprv pridaj `"netbox_linux_agent"` do `PLUGINS` v `/opt/netbox/netbox/netbox/configuration.py` (ostatné pluginy nechaj):
```python
PLUGINS = ["netbox_linux_agent"]
```
Inštalácia aj aktualizácia:
```bash
sudo bash -c 'source /opt/netbox/venv/bin/activate && pip install --upgrade --force-reinstall --no-deps "git+https://github.com/ArK761/Netbox_LinuxAgent.git@0.9.64" && cd /opt/netbox/netbox && python manage.py linux_agent_update && systemctl restart netbox netbox-rq'
```
Príkaz zapíše do `/opt/netbox/local_requirements.txt` aj tento riadok (ostatné nechá tak), aby plugin ostal po aktualizácii NetBoxu:
```
netbox-linux-agent @ git+https://github.com/ArK761/Netbox_LinuxAgent.git@0.9.64
```

## 2. Agent (každý Linux server)
1. NetBox → **Linux Agent → Servery → Pridať server** → **Kopírovať**. Príkaz je rovnaký pre všetky servery, žiadny token v ňom nie je.
2. Spusti ho na serveri. Dá tam iba malú inštalačku, server sa objaví v NetBoxe medzi čakajúcimi.
3. Klikni **Potvrdiť** a zadaj PIN. Server dostane vlastný token a celého agenta si stiahne z NetBoxu sám. Netreba na ňom nič ďalšie.

Pridávať a odoberať servery môže iba správca: NetBox UserPIN → **Chránené oblasti** → Linux Agent → profil **Administrator**. Ostatným daj **Read**.

**Výmena tokenu:** pri serveri **Vygenerovať nový token**, agent si ho sám stiahne a starý prestane platiť.
Preinštalovaný server sa objaví znova, tlačidlom **Je to preinštalovaný …** si nechá históriu.
**Nová verzia agenta:** v zozname serverov klikni **Skontrolovať novú verziu agenta**. NetBox si ju stiahne z GitHubu, potom označ servery a klikni **aktualizovať agenta**. Plugin treba aktualizovať, iba keď si to nová verzia vyžaduje, NetBox to napíše.

Na serveri: `netbox-linux-agent --show` (nastavenia), `--print` (čo presne sa posiela), `--set NAZOV hodnota`, `journalctl -u netbox-linux-agent` (log).
Iba na čítanie, bez inštalovania z NetBoxu: `sudo netbox-linux-agent --set ALLOW_UPDATES no`. Odinštalovanie: `install.sh --uninstall`.

## SSH kľúče, používatelia a audit
- **Audit** (iba správca): kto, kedy, z akej IP a čo spravil a ako to dopadlo. Aj zmeny, ktoré sa stali priamo na serveri: nový alebo zmiznutý používateľ, zmena práv, SSH kľúče, reštart. A čo ľudia na serveroch robili: prihlásenia aj odmietnuté, príkazy cez sudo (heslá v príkazoch sa neposielajú), prechod do iného účtu. Osobu určí jej SSH kľúč alebo komu patrí účet. Filtre: firma, osoba, server, dátum.
- **SSH kľúče**: jeden riadok na kľúč, či je silný, stredný alebo slabý a komu patrí. Šípka rozbalí servery, kde je, a tam zaškrtneš, kde ho chceš **pozastaviť** (ostane v súbore, iba s `#` na začiatku), obnoviť alebo odobrať. Pri pridaní vyberieš, komu kľúč patrí (osoba z kontaktov alebo účtov NetBoxu, prípadne služba). Nový pár vznikne v prehliadači, súkromný kľúč NetBox ani server nikdy nedostanú.
- **Zablokovať / odblokovať používateľa**: prestane fungovať heslo aj kľúče, nič sa nemaže.
- **Zmazať účet** (zatiaľ iba na testovacích serveroch, s PIN a 2FA): agent ukáže väzby účtu na serveri, urobí zašifrovanú a overenú zálohu a až potom ho zmaže. Zálohu v NetBoxe vidíš aj s cestou, dá sa rozbaliť, obnoviť alebo zmazať. Kľúč k nej má iba NetBox. Záloha je na tom istom serveri: keď zanikne server alebo ho zmažeš z NetBoxu, už ju nikto neotvorí.

Zapnutie: **Nastavenia → Integrácia s NetBox UserPIN** (treba plugin NetBox_UserPIN) a **Správa SSH kľúčov a používateľov**. Potom v NetBoxe označíš servery, na ktorých to má platiť. Na serveroch netreba nič nastavovať, stačí agent 0.7.1.
PIN (a 2FA, ak ju máš) zadáš raz a platí, kým s NetBoxom pracuješ. Časy nastavíš v UserPIN. Kto nie je správca (právo `manage_server`), nevidí používateľov, kľúče ani audit.

## Dôležité účty

**Linux Agent → Dôležité účty** (iba správca): prevádzkové účty, účty firiem a účty, o ktoré sa niekto stará, s kontaktom na správcu. Kto zodpovedá, určíš na serveri v záložke Prístup: vyberieš oddelenie z kontaktov NetBoxu, ukážu sa všetci jeho ľudia a označíš, kto je **Hlavný** (poruchy) a kto **Rieši a pridáva**. Nový účet programu vytvoríš v záložke Prevádzkové účty (kladivko) → **Pridať účet**; prihlásenie iba zvnútra zakáže SSH zvonka.

**Prevádzkové účty** (záložka servera s kladivkom): účet programu, bez ktorého program nejde, označíš v záložke Prístup tlačidlom **Prevádzkový**. V NetBoxe sa už nedá zablokovať, zmazať ani mu zmeniť kľúč, späť ho vráti iba **Odomknúť** s PIN-om a 2FA. Keď ho niekto zmení priamo na serveri, uvidíš čo. Na tej istej záložke sa ukáže systémový účet, na ktorom niečo nesedí (heslo, shell, SSH kľúč, práva, číslo účtu): **Opraviť** (zatiaľ iba testovacie servery) alebo **Ignorovať**. **Pridať účet** vytvorí nový účet programu a **Kto smie dnu** (oboje zatiaľ iba testovacie servery) určí, ktorí ľudia sa doň dostanú: po prihlásení uvidia iba ponuku s konzolou účtu a s reštartom alebo logom služieb, ktoré im vyberieš.

## Firmy

**Linux Agent → Firmy** (iba správca). Firmu vyberieš zo skupín kontaktov NetBoxu. Uvidíš jej ľudí, ich účty na serveroch a posledné prihlásenie. Priradíš jej účet, pod ktorým beží jej program, a uvidíš jeho služby, procesy a cron, kto službu reštartoval a zmenené súbory v priečinkoch, ktoré určíš (iba že sa zmenili a kedy). Na serveri sa nič nemení, agent iba číta systémový žurnál.

## Prístup ľudí na server
**Server → záložka Prístup** (iba správca s PIN, zatiaľ iba testovacie servery). Vyberieš firmu, oddelenie a človeka zo skupín kontaktov NetBoxu a čo smie: bežný účet, alebo smie prejsť do roota. Účet sa vytvorí a človeku prídu dva maily, prvá polovica aktivačného kódu a kľúč. **Linux Agent → Prístupy** je zoznam, kto a kam má prístup. Kto v NetBoxe nie je, toho najprv založ ako kontakt. Meno, mail a telefón sa skopírujú, neskoršia zmena v NetBoxe iba ukáže upozornenie.
1. **Poslať prvú polovicu aktivačného kódu**: osobe príde mailom a vznikne kľúč. **Aktivačný kód je na jedno použitie**: server si ho vypýta raz, pred QR kódom.
2. **Kľúč**: príde v oboch tvaroch naraz, pre PuTTY/WinSCP (`.ppk`) aj OpenSSH. PuTTY treba 0.75 alebo novšie.
3. **Telefonát**: zavoláš na uložené číslo, osoba prečíta prvú polovicu, až potom vidíš druhú. Päť zlých pokusov = nový aktivačný kód.

- Maily idú cez server nastavený v **Linux Agent → Mail** (keď je prázdny, cez UserPIN → Mail) a iba so šifrovaním STARTTLS alebo SSL/TLS s platným certifikátom. Texty a kontakt na správcu zmeníš v **Prístupy → Texty mailov**.
- **Obnova zo starej zálohy**: NetBox ju spozná, nastaví nové heslo roota a ponúkne odobrať kľúče, ktoré sa vrátili, a vrátiť tie, čo chýbajú.
- **Preinštalovaný server** pri potvrdení priradíš k tomu, ktorý už máš. Ostane mu všetko okrem tokenu.
- **Kľúč, ktorý už je na inom serveri**, stačí vybrať zo zoznamu. NetBox ho iba prenesie, šifrovane a iba verejnú časť. Kľúč s obmedzeniami (`command=`, `from=`) sa neprenáša.
- Kľúč človeka sa na server pridá iba spolu s kódom z mobilu (2FA). Môže mať aj vlastný kľúč. Root na testovacích serveroch kľúč nedostane, má iba obálku.
- Pri kľúčoch a účtoch na serveroch určíš, **komu patria** (osoba alebo služba). Na serveri sa tým nič nemení.
- **Ukončiť prístup**: jeho kľúče sa všade pozastavia, neposlaný sa zahodí. Jeho údaje sa po roku zmažú, audit ostáva.

**NEAKTUALIZOVAŤ** (server → Upraviť): server s dôvodom sa z NetBoxu neaktualizuje, ani hromadne. Čo mu chýba, vidíš ďalej, a každého pol roka sa NetBox opýta, či dôvod ešte platí.

## Bezpečnosť
- NetBox si celý aktivačný kód nepamätá: z prvej polovice iba odtlačok, druhá je zašifrovaná a najneskôr dva dni po telefonáte sa zmaže. Súkromný kľúč je uložený zašifrovaný, najviac 30 dní, a zmaže sa deň po telefonáte. V maile ide bez hesla: bez jednorazového aktivačného kódu alebo kódu z mobilu sa ním nikto neprihlási. Výnimka: kým si server kód pamätá, z tej istej adresy stačí kľúč.
- Agent beží ako root, ale iba sa sám pripája do NetBoxu, na serveri nič nepočúva.
- Pozná len pevný zoznam akcií (aktualizácie, reštart keď ho treba, SSH kľúče a blokovanie). Vlastné príkazy z NetBoxu poslať nejde.
- Nový agent sa nasadí, len ak sedí jeho SHA-256 a otestuje si spojenie s NetBoxom, inak ostáva starý. **Kto ovládne NetBox server, môže takto podvrhnúť agenta.** Na citlivých serveroch to vypni: `netbox-linux-agent --set ALLOW_SELF_UPDATE no`.
- **Každý server má vlastný token.** Pri prvom pripojení sa naviaže na daný stroj, skopírovaný inde nefunguje. Keď sa začne používať, NetBox si nechá iba jeho odtlačok.
- **Agent nemaže adresáre ani súbory servera** (žiadne `rm`, `rmtree`), stráži to test. Domovský priečinok zmaže iba systémový `userdel` pri **Zmazať účet**, vždy len `/home/<účet>` a po overenej zálohe. Apt beží s `--no-remove`: aktualizácia, ktorá by chcela nejaký balíček odstrániť, sa zastaví. Výnimky sú tri, **dist-upgrade**, časový démon a **Odinštalovať** v **Základnej výbave** (zatiaľ iba na testovacích serveroch, s PIN-om a 2FA; jadro, SSH, sudo, Python, sieť a pod. sa odinštalovať nedajú): najprv ukážu, čo sa odstráni, a smú odstrániť iba to, čo si potvrdil.
- **Účet pre osobu** (zatiaľ iba na testovacích serveroch): vznikne bez hesla, s vlastným domovským priečinkom, voliteľne so sudo. Existujúceho účtu, skupiny ani priečinka sa agent nedotkne.
- **Prihlásenie s kódom z mobilu** (zatiaľ iba na testovacích serveroch): osoba má vlastný účet, prihlási sa kľúčom a kódom z mobilu, na každom serveri iným. Pri prvom prihlásení server ukáže QR kód (najprv si raz vypýta aktivačný kód). Do roota sa ide cez `sudo -i` a vlastný PIN. Prihlásenie sa pamätá 12 hodín pre jedno miesto a 4 hodiny pre roota, mení sa pri každom serveri. Kód overuje server sám, aj keď NetBox nejde. Root a ostatné účty sa prihlasujú ako doteraz. Debian 12, 13 a Ubuntu 22.04, 24.04.
- **Vlastný PIN** (zatiaľ iba na testovacích serveroch): 6 číslic, ktoré má človek iba v hlave. Zvolí si ho na serveri a každý deň nový, platí na všetkých jeho serveroch. Nesmie sa zhodovať s posledných 6, číslo 3 až 12 zmeníš v Nastaveniach alebo pri účte. Pri prihlásení sa naň server opýta po kóde z mobilu, pri `sudo -i` stačí sám PIN. NetBox PIN nepozná, prenáša iba šifrovaný odtlačok. Zabudnutý zrušíš tlačidlom **Reset PIN**, otvorené spojenia sa pritom odpoja.
- **Stratený súbor s kľúčom:** kto má kľúč na Linuxe a chýba mu `.ppk`, dostane tlačidlom **Poslať návod na PPK** mail s hotovým príkazom. Kto stratil oba súbory, dostane tlačidlom **Nový kľúč** nový, starý prestane platiť, kód z mobilu aj PIN ostanú.
- **Obálka** (zatiaľ iba na testovacích serveroch): NetBox vygeneruje heslo roota, uloží ho zašifrované a ty ho vytlačíš do trezora, aj s QR kódom. Samo sa nemení.
- Pri každom serveri sú dva zoznamy: **kto môže heslo vidieť** (s PIN a 2FA, správca automaticky nie) a **komu iba chodia maily**. Keď heslo niekto uvidí alebo ho pozná niekto, kto už nesmie, pripomína sa, kým niekto nepotvrdí novú obálku.
- **Hláška po prihlásení** (zapína sa pri serveri): kto sa prihlási, uvidí, že server stráži Linux Agent a spravuje NetBox. Text je v Nastaveniach (`/etc/motd.d/netbox-linux-agent`). Text distribúcie, `/etc/motd` ani sshd sa nemenia.
- **Root cez SSH iba kľúčom** (zatiaľ iba na testovacích serveroch): agent na to má vlastný súbor `/etc/ssh/sshd_config.d/00-netbox-linux-agent.conf`, `sshd_config` nemení. Bez platného kľúča roota to odmietne, a keď sshd nastavenie neprijme, vráti ho.
- **Jadro:** keď na serveri chýba balík, ktorý prináša nové jadrá (`linux-image-amd64`, na Ubuntu `linux-image-generic` / `virtual`), NetBox to ukáže a Základná výbava ho doplní.
- **Čo práve beží**, vidno hore na stránke servera aj v zozname: čaká, beží, hotovo a zmizne. Stránka sa obnoví sama.
- **Testovacie servery** majú vlastnú stránku a medzi produkčnými sa neukazujú.
- **Zdroje balíkov:** ďalší zdroj s vlastným podpisovým kľúčom (balíky firmy, Docker) sa pridá na vybrané servery iba s PIN a 2FA. Rovnaký balík z distribúcie má prednosť, kým to nepovolíš inak. Keď zdroj nejde, agent vráti pôvodný stav.
- **Cron:** čo sa na serveri spúšťa podľa hodín, a spoločné príkazy pre všetky alebo vybrané servery (zápis zatiaľ iba na testovacích). Pred zmenou agent cron zálohuje a dá sa vrátiť späť.
- **Základná výbava:** oficiálne zrkadlo podľa štátu (alebo vlastné zrkadlo jedného servera), balíky a čas cez ntpdate v crone, raz nastavené pre všetky servery, každý server sa môže líšiť. Aplikácie sa vyberajú zo zoznamu s vyhľadávaním. Agent sa najprv pozrie a NetBox ukáže, čo pribudne a čo koliduje (podľa údajov samotnej distribúcie), až potom sa to potvrdí pre jeden alebo viac serverov.
- Hashe hesiel ani samotné SSH kľúče sa neposielajú.
- **Kto má v NetBoxe právo `add_job`, môže aktualizovať servery. Používateľov, kľúče a audit vidí iba `manage_server`.** Prideľuj ich s rozumom.
- SSH kľúče a účty agent mení iba na serveroch, ktoré na to správca v NetBoxe zapol s PIN. **Kto ovládne NetBox server, mohol by to zneužiť**: na citlivom serveri to natrvalo zakážeš príkazom `sudo netbox-linux-agent --set FORBID_ACCOUNTS yes`. Root, systémové účty a posledný správca sa zablokovať nedajú. Do `authorized_keys` zapisuje s právami daného používateľa, nie ako root.
- Pri aktualizácii ostávajú upravené konfiguračné súbory zachované (`--force-confold`). Server sa nikdy sám nereštartuje.

---

# English
NetBox 4.7 plugin and a small agent (Python standard library only) for Linux servers: installed packages, available and security updates
(started from NetBox), software outside packages (`/opt`, containers, snap…), users and their rights, services and ports.
Install the plugin and the agent with the commands above; the language is set in **Linux Agent → Nastavenia**.
The agent only connects out, has its own token bound to its machine, accepts only fixed actions, and `ALLOW_UPDATES=no` forbids installing anything.

## Development
```bash
python3 -m unittest tests.test_agent
```
```bash
python manage.py test netbox_linux_agent
```
The second one runs in the NetBox directory with the plugin enabled.
