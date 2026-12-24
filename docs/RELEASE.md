# 0.1.0

Prvá verzia. Plugin pre NetBox 4.7 a agent pre Linux servery:

- balíčky, dostupné a bezpečnostné aktualizácie, spúšťanie aktualizácií z NetBoxu (apt, dnf)
- softvér mimo balíčkov (`/opt/netbox`…, snap, docker)
- používatelia a ich práva (sudo, skupiny, SSH kľúče)
- služby, otvorené porty, disky, potreba reštartu

Otestované na NetBoxe 4.7.7, Ubuntu 24.04 a Rocky Linux 9 (dnf iba s testovacími balíčkami). Debian zatiaľ netestovaný. Inštalácia je v README.
