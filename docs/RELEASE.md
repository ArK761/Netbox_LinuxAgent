# 0.9.57

- **Kto smie do účtu programu:** server → záložka s kladivkom → pri účte **Kto smie dnu**. Zaškrtneš ľudí a potvrdíš PIN-om a kódom z mobilu. To isté je aj rovno na stránke **Pridať účet**
- **Ponuka namiesto konzoly:** vybraný človek sa prihlási ako doteraz (kľúč, kód z mobilu, PIN) a vyberie si, do ktorého účtu chce ísť. Napíše `exit` a je späť v ponuke
- **Reštart a log služby:** vyberieš, ktoré služby smie reštartovať a ktorých smie vidieť log. Agenta, SSH, sieť a systémové služby vybrať nejde
- Koho odoberieš, toho agent hneď odpojí. Root, účet správcu ani účet iného človeka sa v ponuke nikdy neukáže
- **Pozor:** kto raz dostane ponuku, má na tom serveri iba ju. Vlastnú konzolu ani WinSCP už nemá, ani keď ho odoberieš
- NetBox červeným ukáže, keď sa cez účet dá dostať k rootovi: root spúšťa súbor, ktorý ten účet smie zmeniť
- V audite je kto, do ktorého účtu a na ako dlho vošiel, čo reštartoval a ktorý log videl
- Zatiaľ iba na testovacích serveroch a iba pre účty `-lu`
- **Treba aktualizovať agenta**
