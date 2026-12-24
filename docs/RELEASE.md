# 0.4.2

- server sa **sám prepojí** so svojím strojom v NetBoxe (Devices alebo Virtual Machines) podľa názvu, inak podľa IP adresy. Ručne zvolené prepojenie sa nemení
- **dist-upgrade** (Debian, Ubuntu): najprv ukáže, čo sa odstráni, nainštaluje a aktualizuje, spustí sa až po potvrdení. Odstrániť smie iba balíčky, ktoré si potvrdil
- **Reštartovať**: tlačidlo je tam iba vtedy, keď server reštart naozaj potrebuje, agent si to pred reštartom ešte raz overí. Nové jadro sa zistí aj na Debiane
- po ručnom reštarte to agent hneď oznámi a tlačidlo zmizne
- verzia agenta a **Aktualizovať agenta** sú hneď hore pri serveri

Bez novej migrácie.
