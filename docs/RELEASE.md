# 0.9.24

- **Reset konta, Reset 2FA, zablokovanie účtu a pozastavenie kľúča odpoja otvorené SSH spojenia** toho účtu, aj keď je v nich root. Ukradnutý notebook tak neostane pripojený
- Pri pozastavení kľúča sa spojenia odpoja, iba ak na účte neostal iný platný kľúč, aby to neodpojilo kolegu na spoločnom účte
- Služby, cron a čo beží na pozadí ide ďalej

**Agenta aktualizuj na 0.9.24.** Databáza sa od 0.9.16 nemení, pri prechode zo staršej verzie si ju najprv zálohuj.
