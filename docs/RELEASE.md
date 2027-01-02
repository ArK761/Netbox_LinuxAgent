# 0.9.77

- **Stráženie plánovaných úloh**: cron, `cron.daily` a podobné, crony účtov, časovače systemd a jednorazové úlohy `at`. Keď ich niekto zmení priamo na serveri, v NetBoxe svieti výkričník: čo pribudlo, čo ubudlo, kedy a kto bol prihlásený. Tlačidlá **Vrátiť späť** a **Akceptovať zmenu**, obe s PIN-om
- **Jeden mail za server** s časovou osou zmien, predvolene 3 hodiny po prvej zmene (Nastavenia). Chodí iba ľuďom vybraným na stránke Mail
- `sudo -i` si vypýta PIN v každej novej relácii. V tej istej si ho server pamätá ako doteraz
- Po prihlásení na server je rámček, čo sa s účtom dialo od posledného prihlásenia
- Keď sa PIN človeka zmení druhýkrát v ten istý deň, dostane mail
- Dva čakajúce servery s rovnakým menom majú červené upozornenie
- Dajú sa nainštalovať aj programy s veľkým písmenom v názve (Red Hat)
- **Treba aktualizovať agenta**
