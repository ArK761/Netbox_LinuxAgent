# 0.9.60

- **Práva sudo pre človeka:** server → Prístup → pri človeku **Práva sudo**. Zaškrtneš, čo smie: reštart, zapnutie a vypnutie vybraných služieb, log služieb, aktualizácia balíkov, reštart servera. PIN + 2FA
- Do roota sa nedostane, všetko ostatné sudo odmietne. Pýta sa jeho vlastný PIN a v audite je jeho meno
- Príkaz `menu` na serveri mu jeho práva ukáže a číslom ich spustí. Kto má iba ponuku, vidí ich v nej
- NEAKTUALIZOVAŤ platí aj preňho
- Zatiaľ iba na testovacích serveroch. **Treba aktualizovať agenta**
