# 0.9.78

- **Správny je iba posledný agent, ktorého dal NetBox.** Starší, zmenený alebo bez odtlačku spustí poplach: výkričník, audit a mail
- Kým agent nesedí, NetBox z toho servera **nič neukladá a nič mu neposiela**, iba správneho agenta, sám a bez kliknutia. Vidno posledné dobré údaje s dátumom
- Keď je správny agent späť, NetBox **porovná server s posledným dobrým stavom** a vypíše, čo pribudlo, ubudlo a zmenilo sa: účty, práva, kľúče, heslá, balíky, služby, porty, súbory, ktoré spúšťa root, nastavenia prihlásenia a systémové programy. Nič sa samo nemaže, tlačidlo **Akceptovať zmeny** chce PIN
- Aktualizácia, ktorá sa nepodarí, poplach nespustí. Obnova zo starej zálohy sa napíše ako obnova
- **Treba aktualizovať agenta**
