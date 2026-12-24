# 0.3.0

- **Vlastný token pre každý server**, vytvorí sa pri pridaní servera. Naviaže sa na daný stroj, inde nefunguje
- **výmena tokenu z NetBoxu**: agent si nový sám stiahne a použije
- čistá inštalácia ako pri ISC DHCP: inštalácia, `--set-url`, `--set-token`, každý príkaz s tlačidlom Kopírovať. Bez volieb pre certifikáty a bez spoločného tokenu
- **bezpečnosť**: agent nemaže žiadne adresáre ani súbory servera, stráži to test. Apt nikdy neodstráni balíček (`--no-remove`)

Nová migrácia 0003: nepotvrdené registrácie z 0.2.0 sa zmažú, pripojené servery fungujú ďalej a agenta aktualizuješ z NetBoxu.
