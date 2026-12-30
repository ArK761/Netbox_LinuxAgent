# 0.9.28

- **Hláška pre root**: kto skúsi `ssh root@server`, uvidí „Server je pod ochranou Linux Agent“ a čo má spraviť. Server sa už nepýta na heslo, ktoré by aj tak neprijal
- Zapína sa pri serveri: Používatelia → root → SSH prihlásenie. Ide aj na serveri, kde je root cez SSH zakázaný úplne, a nič neoslabí. Zatiaľ iba na testovacích serveroch

**Agenta aktualizuj na 0.9.28.** Databáza sa od 0.9.16 nemení, pri prechode zo staršej verzie si ju najprv zálohuj.
