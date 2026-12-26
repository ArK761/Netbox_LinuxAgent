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
sudo bash -c 'source /opt/netbox/venv/bin/activate && pip install --upgrade --force-reinstall --no-deps "git+https://github.com/ArK761/Netbox_LinuxAgent.git@0.7.3" && cd /opt/netbox/netbox && python manage.py migrate netbox_linux_agent && systemctl restart netbox netbox-rq'
```
Aby plugin ostal aj po aktualizácii NetBoxu, daj do `/opt/netbox/local_requirements.txt`:
```
netbox-linux-agent @ git+https://github.com/ArK761/Netbox_LinuxAgent.git@0.7.3
```

## 2. Agent (každý Linux server)
1. NetBox → **Linux Agent → Servery → Pridať server** → **Kopírovať**. Príkaz je rovnaký pre všetky servery, žiadny token v ňom nie je.
2. Spusti ho na serveri. Server sa sám objaví v NetBoxe medzi čakajúcimi.
3. Klikni **Potvrdiť**. NetBox vygeneruje token iba pre tento server a agent si ho sám stiahne.

**Výmena tokenu:** pri serveri **Vygenerovať nový token**, agent si ho sám stiahne a starý prestane platiť.
Preinštalovaný server sa objaví znova, tlačidlom **Je to preinštalovaný …** si nechá históriu.
**Nová verzia agenta:** v zozname serverov klikni **Skontrolovať novú verziu agenta**. NetBox si ju stiahne z GitHubu, potom označ servery a klikni **aktualizovať agenta**. Plugin treba aktualizovať, iba keď si to nová verzia vyžaduje, NetBox to napíše.

Na serveri: `netbox-linux-agent --show` (nastavenia), `--print` (čo presne sa posiela), `--set NAZOV hodnota`, `journalctl -u netbox-linux-agent` (log).
Iba na čítanie, bez inštalovania z NetBoxu: `sudo netbox-linux-agent --set ALLOW_UPDATES no`. Odinštalovanie: `install.sh --uninstall`.

## SSH kľúče, používatelia a audit
- **Audit** (iba správca): kto, kedy, z akej IP a čo spravil a ako to dopadlo. Aj zmeny, ktoré sa stali priamo na serveri: nový alebo zmiznutý používateľ, zmena práv, SSH kľúče, reštart.
- **SSH kľúče**: ktorý kľúč je na ktorom serveri, či je silný, stredný alebo slabý, pridanie, **pozastavenie** (kľúč ostane v súbore, iba s `#` na začiatku) a odobratie na viacerých naraz. Nový pár vznikne v prehliadači, súkromný kľúč NetBox ani server nikdy nedostanú.
- **Zablokovať / odblokovať používateľa**: prestane fungovať heslo aj kľúče, nič sa nemaže.

Zapnutie: **Nastavenia → Integrácia s NetBox UserPIN** (treba plugin NetBox_UserPIN) a **Správa SSH kľúčov a používateľov**. Potom v NetBoxe označíš servery, na ktorých to má platiť. Na serveroch netreba nič nastavovať, stačí agent 0.7.1.
PIN (a 2FA, ak ju máš) zadáš raz a platí, kým s NetBoxom pracuješ. Časy nastavíš v UserPIN. Kto nie je správca (právo `manage_server`), nevidí používateľov, kľúče ani audit.

## Bezpečnosť
- Agent beží ako root, ale iba sa sám pripája do NetBoxu, na serveri nič nepočúva.
- Pozná len pevný zoznam akcií (aktualizácie, reštart keď ho treba, SSH kľúče a blokovanie). Vlastné príkazy z NetBoxu poslať nejde.
- Nový agent sa nasadí, len ak sedí jeho SHA-256 a otestuje si spojenie s NetBoxom, inak ostáva starý. **Kto ovládne NetBox server, môže takto podvrhnúť agenta.** Na citlivých serveroch to vypni: `netbox-linux-agent --set ALLOW_SELF_UPDATE no`.
- **Každý server má vlastný token.** Pri prvom pripojení sa naviaže na daný stroj, skopírovaný inde nefunguje. Keď sa začne používať, NetBox si nechá iba jeho odtlačok.
- **Agent nemaže adresáre ani súbory servera** (žiadne `rm`, `rmtree`), stráži to test. Apt beží s `--no-remove`: aktualizácia, ktorá by chcela nejaký balíček odstrániť, sa zastaví. Jediná výnimka je **dist-upgrade**: ukáže, čo sa odstráni, a smie odstrániť iba to, čo si potvrdil.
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
