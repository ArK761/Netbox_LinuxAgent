# 0.9.26

- **Audit pri serveri**: nová záložka Audit ukazuje iba tento server, kto sa prihlásil, kto išiel do roota, čo sa menilo a čo zlyhalo. Celý audit ostáva v menu
- **Päť zlých kódov pri `sudo -i`** účet zablokuje na 15 minút a hneď ho odpojí zo servera
- **Každá akcia má vlastný mail**: v predmete je, čo sa stalo, a v texte, čo treba spraviť. Reset 2FA, Reset konta, ďalší server aj nový PIN už nechodia s textom pre nový účet
- **PIN je v mailoch vysvetlený**: má 16 znakov, prvých 8 je v maile a druhých 8 povie správca telefonicky
- Reset konta a nový účet majú maily očíslované (1/3, 2/3, 3/3)
- **Reset 2FA** pošle vždy nový PIN, aj keď predošlý ešte nikto nepoužil
- Nové maily človeku: zablokované prihlásenie po piatich zlých kódoch, odblokovanie, znova povolený účet alebo kľúč, daný a zobratý root. Vypína sa v Linux Agent → Mail

**Agenta aktualizuj na 0.9.26.** Databáza sa od 0.9.16 nemení, pri prechode zo staršej verzie si ju najprv zálohuj.
