# 0.2.0

- **Registrácia ako pri Wazuhu:** jeden inštalačný príkaz pre všetky servery (tlačidlo Kopírovať), agent sa objaví v NetBoxe a pracuje až po potvrdení
- každý agent si vytvorí vlastný kľúč, kontrolný kód na porovnanie, odmietnutie servera, nahradenie po preinštalovaní
- **aktualizácia agenta z NetBoxu**, aj na viacerých serveroch naraz
- self-signed certifikát NetBoxu: `--trust-cert`, agent verí iba jemu
- verzia pluginu a commit na každej stránke pluginu
- presná verzia Debianu (napr. 12.15), posledné prihlásenia aj na Debiane 13

Nová migrácia 0002. Otestované na NetBoxe 4.7.7, Debiane 12 a 13 a Ubuntu 24.04. Agent 0.1.0 treba nainštalovať znova príkazom z NetBoxu.
