# 0.9.39

- **Vlastný PIN** (iba testovacie servery): 6 číslic, ktoré má človek iba v hlave. Zvolí si ho na serveri a každý deň nový, platí na všetkých jeho serveroch
- **`sudo -i` pýta PIN**, nie kód z mobilu. Pri prihlásení sa píše PIN a hneď za ním kód z mobilu; kým si server prihlásenie pamätá, nepýta sa nič
- **Reset PIN** pri účte. Kľúč aj kód z mobilu ostávajú
- Dvojdielny kód z mailu a telefonátu sa už nevolá PIN, ale **aktivačný kód**
- Účet človeka: preč sú Pridať kľúč (keď ho má), Kritický a Správcovia. Pod menom je vidno, kam patrí podľa kontaktov (Firma / Úsek / Oddelenie), a kto sa 30 dní neprihlásil
- Služby a root: Kritický sa volá **Chrániť pred vypnutím**, Správcovia **Kto zodpovedá**
- **Agenta treba aktualizovať** na 0.9.39, inak sa PIN pýtať nebude
