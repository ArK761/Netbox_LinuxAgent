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
```bash
sudo bash -c 'source /opt/netbox/venv/bin/activate && pip install --upgrade --force-reinstall --no-deps "git+https://github.com/ArK761/Netbox_LinuxAgent.git@0.1.0"'
```
Do `/opt/netbox/netbox/netbox/configuration.py` pridaj `"netbox_linux_agent"` do `PLUGINS` (ostatné pluginy nechaj):
```python
PLUGINS = ["netbox_linux_agent"]
```
```bash
sudo bash -c 'source /opt/netbox/venv/bin/activate && cd /opt/netbox/netbox && python manage.py migrate netbox_linux_agent && systemctl restart netbox netbox-rq'
```
Aby plugin ostal aj po aktualizácii NetBoxu, pridaj do `/opt/netbox/local_requirements.txt`:
```
netbox-linux-agent @ git+https://github.com/ArK761/Netbox_LinuxAgent.git@0.1.0
```

## 2. Agent (každý Linux server)
NetBox → **Linux Agent → Servery → Pridať server**. Stránka ukáže hotový príkaz a kľúč servera (iba raz). Príkaz spusti na serveri a vlož kľúč.

| Voľba príkazu | Význam |
|---|---|
| `--ca /cesta/ca.pem` | NetBox má certifikát vlastnej autority |
| `--insecure` | certifikát sa nekontroluje (iba na skúšku) |
| `--allow-http` | povolí http, kľúč ide nešifrovane |
| `--read-only` | NetBox zo servera iba číta, nič neinštaluje |

Na serveri: `netbox-linux-agent --show` (nastavenia), `--print` (čo presne sa posiela), `--set NAZOV hodnota`, `journalctl -u netbox-linux-agent` (log).
Odinštalovanie: `install.sh --uninstall` (s `--purge` aj nastavenia).

## Bezpečnosť
- Agent beží ako root, ale iba sa sám pripája do NetBoxu, na serveri nič nepočúva.
- Pozná len 4 akcie: načítať údaje, aktualizovať všetko, bezpečnostné, vybrané. Vlastné príkazy z NetBoxu poslať nejde.
- Meno balíčka z NetBoxu prijme, len ak je v jeho vlastnom zozname dostupných aktualizácií.
- Každý server má svoj kľúč, NetBox ukladá iba jeho odtlačok. Hashe hesiel ani samotné SSH kľúče sa neposielajú.
- **Kto má v NetBoxe právo `add_job`, môže aktualizovať servery. Právo `view_server` ukáže používateľov a ich práva.** Prideľuj ich s rozumom.
- Pri aktualizácii ostávajú upravené konfiguračné súbory zachované (`--force-confold`). Server sa nikdy sám nereštartuje.

---

# English
NetBox 4.7 plugin and a small agent (Python standard library only) for Linux servers: installed packages, available and security updates
(started from NetBox), software outside packages (`/opt`, containers, snap…), users and their rights, services and ports.
Install the plugin and the agent with the commands above; the language is set in **Linux Agent → Nastavenia**.
The agent only connects out, accepts four fixed actions, and `--read-only` forbids installing anything.

## Development
```bash
python3 -m unittest tests.test_agent
```
```bash
python manage.py test netbox_linux_agent
```
The second one runs in the NetBox directory with the plugin enabled.
