# 0.9.34

- **Inštalačný príkaz prepíše riadok v `local_requirements.txt` sám**. Ostatné riadky v súbore ostanú, ako sú. Súbor už netreba upravovať ručne
- V príkaze je namiesto `migrate netbox_linux_agent` nové `linux_agent_update`, ktoré spraví databázu aj ten riadok
- Agent sa nemení (ostáva 0.9.31), servery netreba aktualizovať. Plugin treba aktualizovať
