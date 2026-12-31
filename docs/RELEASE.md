# 0.9.51

- **Nová záložka servera s kladivkom: Prevádzkové účty.** Účet programu, bez ktorého program nejde, označíš v Prístupe tlačidlom **Prevádzkový**. V NetBoxe sa potom nedá zablokovať, zmazať ani mu zmeniť kľúč. Späť ho vráti iba **Odomknúť** s PIN-om a kódom z mobilu. Na serveri sa nič nemení
- Keď ho niekto zmení priamo na serveri, záložka ukáže červeným, čo sa zmenilo
- **Prevádzkový nahradil „Chrániť pred vypnutím“.** Chránené účty programov sa zmenia samy. Root a účty ľudí sa zamraziť nedajú, tým sa stará ochrana skončí
- **Systémové účty už nevidno.** Ukáže sa iba ten, na ktorom niečo nesedí: má heslo, dá sa ním prihlásiť, má SSH kľúč, práva správcu alebo iné číslo účtu. **Ignorovať** ho skryje, kým sa nezmení niečo ďalšie
- **Treba aktualizovať agenta** (tlačidlo Aktualizovať agenta), bez toho kontrola systémových účtov nie je úplná
