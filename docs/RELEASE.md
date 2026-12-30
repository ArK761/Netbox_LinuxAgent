# 0.9.32

- **Riadok do `local_requirements.txt` je pod verziou vysvetlený**: ukáže súbor `/opt/netbox/local_requirements.txt`, presný riadok, ktorý v ňom musí byť, a upozornenie, že po každej aktualizácii ho treba prepísať na novú verziu
- **Kontrola súboru**: plugin súbor iba prečíta a ukáže zelenú značku, keď tam presne tento riadok je, alebo červenú, keď je tam iný alebo chýba. Nikdy do súboru nepíše. Keď ho nevie prečítať, nič nezobrazí
- Agent sa nemení (ostáva 0.9.31), servery netreba aktualizovať. Plugin treba aktualizovať
