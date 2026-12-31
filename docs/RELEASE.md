# 0.9.45

- **WinSCP bez dnešného PIN-u nepustí.** Po Resete PIN sa cez WinSCP dalo prihlásiť iba kľúčom a kódom z mobilu, včerajší PIN tiež stačil. Teraz si treba najprv zvoliť nový PIN cez PuTTY alebo ssh, potom WinSCP ide
- To isté platí pre scp, príkazy a tunely
- Zapamätaný počítač platí iba do nového PIN-u, cez noc už neprejde
- Mail o Resete PIN hovorí, že prvé prihlásenie nesmie ísť cez WinSCP
- **Agenta treba aktualizovať**
