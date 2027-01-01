# 0.9.65

- **Ponuka balíkov je zo serverov:** agent pošle všetko, čo sa na serveri dá nainštalovať, aj s popisom. Čo server nemá, sa neponúkne. Hľadá sa podľa názvu, popisu aj programu (dig nájde bind9-dnsutils)
- **Iný názov balíka** rieši agent sám: ntpdate je na Debiane 13 `ntpsec-ntpdate`. Keď to nie je isté, ukáže podobné
- **Nainštalovať v Crone** je jeden klik, cron sa potom sám znova skontroluje
- Uloženie výbavy jedného servera ho hneď samo skontroluje
- Opravené: „Hotovo, má všetko“ sa ukázalo, aj keď sa niečo nainštalovať nedalo
- **Treba aktualizovať agenta**
