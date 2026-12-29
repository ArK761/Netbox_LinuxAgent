# 0.9.23

- **PIN je na jedno použitie.** Server si ho vypýta raz, pred QR kódom, a potom už nikdy. Ďalej stačí kľúč a kód z mobilu. Súbor s kľúčom už nie je zamknutý PIN-om
- **Reset 2FA** a účet na ďalšom serveri pošlú nový jednorazový PIN samy, tlačidlo „Povoliť prvé prihlásenie“ už netreba
- Kto smie do roota, vidí po prihlásení nápovedu: `sudo -i` a kód z mobilu
- Maily aj okno prvého prihlásenia hovoria nový postup. Kto si texty mailov upravil, nech si ich prejde

**Agenta aktualizuj na 0.9.23.** Kto má kľúč zamknutý ešte starým PIN-om, dostane nový cez **Reset konta**. Databáza sa od 0.9.16 nemení, pri prechode zo staršej verzie si ju najprv zálohuj.
