# 0.9.37

**Servery treba aktualizovať:** po aktualizácii pluginu v zozname serverov označ servery a klikni **aktualizovať agenta na 0.9.37**.

- **Po reštarte sa server ohlási hneď**, ako mu nabehne sieť. Predtým sa čakalo aj niekoľko minút
- **Servery pridáva a odoberá iba správca** a potvrdí to PIN-om priamo v riadku. Správca = profil Administrator v NetBox UserPIN (Chránené oblasti → Linux Agent)
- **Každý vidí iba servery, na ktoré má právo** v NetBoxe
- **Inštalačný príkaz dá na server iba malú inštalačku.** Celý agent príde z NetBoxu až po potvrdení
- **Agent stráži svoj súbor.** Keď ho niekto zmení, vráti správny a NetBox to ukáže pri serveri, v audite a pošle mail vybraným správcom. Nikoho neodpája
- **Kto na serveri nemá účet**, dostane pri SSH hlášku STOP - ACCESS DENIED a na heslo sa ho server nepýta. Pokus je v audite. Zatiaľ iba testovacie servery
- **Kľúč, ktorý nikomu nepatrí**, sa nedá poslať na server, najprv ho treba priradiť osobe
- Bezpečnosť: najviac 5 čakajúcich serverov z jednej adresy, token servera nie je v databáze čitateľný, limit pokusov platí aj pri viacerých oknách naraz
- Vydaná verzia sa už nikdy neprepíše, aj najmenšia oprava dostane nové číslo
