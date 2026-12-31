# 0.9.56

- **Nový účet programu priamo z NetBoxu:** server → záložka s kladivkom → **Pridať účet**. Potvrdíš PIN-om a kódom z mobilu, účet vytvorí agent
- Účet nemá heslo, kľúč ani práva správcu a hneď je zamrazený ako prevádzkový
- **Prihlásenie iba zvnútra:** cez SSH, WinSCP ani SFTP sa naň zvonka nikto neprihlási, ani keby mu niekto na serveri ručne pridal kľúč alebo heslo
- Prepínač **Iba zvnútra / Povoliť zvonka** aj pre prevádzkový účet, ktorý už na serveri máš. NetBox najprv ukáže jeho kľúče a posledné prihlásenie
- Keď to niekto na serveri zruší, NetBox to ukáže červeným
- Zatiaľ iba na testovacích serveroch. Kto do účtu smie a čo smie cez sudo, príde v ďalšom kroku
- Oprava: keď sa agent reštartoval uprostred úlohy, v chybe bol výpis zo staršej úlohy
- **Treba aktualizovať agenta**
