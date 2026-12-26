# 0.7.0

- **Audit**: kto, kedy, odkiaľ a čo spravil, ako to dopadlo, a tiež čo sa zmenilo priamo na serveroch (používatelia, práva, SSH kľúče, reštart, verzia agenta)
- **Integrácia s NetBox UserPIN**: zapneš ju v Nastaveniach, do pluginu sa potom vstupuje s PIN
- **SSH kľúče**: prehľad, kde ktorý kľúč je, pridanie a odobratie aj na viacerých serveroch, vygenerovanie nového kľúča v prehliadači
- **Zablokovať / odblokovať používateľa**
- kto nie je správca, nevidí používateľov, kľúče ani audit

Správa kľúčov a používateľov je vypnutá, kým ju nezapneš v Nastaveniach a na danom serveri (`sudo netbox-linux-agent --set ALLOW_ACCOUNTS yes`).

Aktualizuj plugin aj agenta. Obsahuje migráciu.
