# 0.9.68

- **Cron pri serveri vyzerá ako `cat /etc/crontab`**, pod ním sú ostatné súbory cronu. Časovače systému sú preč
- NetBox zapisuje **priamo do `/etc/crontab`**, každý príkaz pod svojím `## názov ##`. Čo bolo v `/etc/cron.d`, sa pri prvom Použiť presunie
- Menu Cron má iba **spoločný** cron. Keď koliduje s individuálnym, individuálny sa zmaže a nahradí spoločným
- Použiť a Vrátiť späť pýta iba PIN, kód z mobilu už nie
- **Treba aktualizovať agenta**
