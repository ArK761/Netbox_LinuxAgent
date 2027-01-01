"""Programs offered while typing in the basic equipment: {package: (sk, en)}. Only a help, any other name can be typed too. Names are those of Debian and Ubuntu."""
TEXT = """
htop|procesy a zaťaženie prehľadne|processes and load at a glance
btop|výkon servera v grafoch|performance in graphs
atop|výkon aj spätne, zapisuje históriu|performance with history
glances|celý server na jednej obrazovke|the whole server on one screen
iotop|kto zaťažuje disk|who loads the disk
iotop-c|kto zaťažuje disk, rýchlejšia verzia|who loads the disk, faster version
iftop|kto zaťažuje sieť|who loads the network
nethogs|sieť podľa programov|network by programs
nload|zaťaženie sieťovej karty|load of the network card
bmon|zaťaženie sieťových kariet v grafe|load of network cards in a graph
vnstat|koľko dát prešlo za deň a mesiac|traffic per day and month
iptraf-ng|sledovanie sieťovej prevádzky|watching network traffic
sysstat|iostat, sar: disk a procesor|iostat, sar: disk and processor
dstat|disk, sieť a procesor v jednom výpise|disk, network and processor in one list
procps|ps, top, free, uptime|ps, top, free, uptime
psmisc|killall, pstree, fuser|killall, pstree, fuser
lsof|kto má otvorený súbor alebo port|who has a file or a port open
strace|čo program robí so systémom|what a program asks from the system
ltrace|volania knižníc programu|library calls of a program
numactl|pamäť a procesory|memory and processors
stress-ng|záťažový test servera|load test of the server
wget|sťahovanie súborov|downloading files
curl|sťahovanie a skúšanie webu|downloading and testing the web
aria2|sťahovanie z viacerých zdrojov|downloading from more sources
tcpdump|zachytenie sieťovej prevádzky|capture of network traffic
tshark|Wireshark v konzole|Wireshark in the console
ngrep|hľadanie textu v prevádzke|search for a text in the traffic
net-tools|ifconfig, netstat, route|ifconfig, netstat, route
nmap|otvorené porty iných strojov|open ports of other machines
masscan|rýchle hľadanie portov|fast search for ports
arp-scan|stroje v miestnej sieti|machines in the local network
arping|ping cez ARP|ping with ARP
fping|ping na veľa strojov naraz|ping to many machines at once
hping3|vlastné sieťové pakety|own network packets
iputils-ping|ping|ping
iputils-tracepath|cesta paketov|path of packets
iputils-arping|ping cez ARP|ping with ARP
traceroute|cesta k inému stroju|the way to another machine
mtr-tiny|traceroute a ping naraz|traceroute and ping together
mtr|traceroute a ping naraz, aj okno|traceroute and ping together, with a window
iperf3|meranie rýchlosti siete|measuring the speed of the network
iperf|meranie rýchlosti siete, staršia verzia|measuring the speed, older version
speedtest-cli|rýchlosť internetu|speed of the internet
netcat-openbsd|nc: skúška portu|nc: trying a port
ncat|nc z balíka nmap|nc from nmap
socat|prepojenie portov a súborov|connecting ports and files
telnet|skúška portu|trying a port
inetutils-telnet|telnet, novší balík|telnet, newer package
telnetd|telnet server, nebezpečný|telnet server, unsafe
bind9-dnsutils|dig, nslookup|dig, nslookup
bind9-host|host: otázka na DNS|host: a question to DNS
dnsutils|dig, nslookup, starší názov|dig, nslookup, older name
ldnsutils|drill: otázka na DNS|drill: a question to DNS
whois|komu patrí doména a IP|who owns a domain and an IP
ethtool|nastavenie sieťovej karty|settings of the network card
bridge-utils|brctl: sieťové mosty|brctl: network bridges
vlan|VLAN siete|VLAN networks
ipcalc|výpočet IP rozsahov|calculation of IP ranges
sipcalc|výpočet IP rozsahov aj IPv6|calculation of IP ranges with IPv6
conntrack|spojenia vo firewalle|connections in the firewall
ipset|zoznamy adries pre firewall|lists of addresses for the firewall
iptables|firewall|firewall
nftables|novší firewall|newer firewall
ufw|jednoduchý firewall|simple firewall
fail2ban|blokuje opakované zlé prihlásenia|blocks repeated wrong logins
snmp|otázky cez SNMP|questions with SNMP
snmpd|SNMP server pre monitoring|SNMP server for monitoring
lldpd|na akom porte switcha server je|on which port of the switch the server is
wireguard-tools|VPN WireGuard|VPN WireGuard
openvpn|VPN OpenVPN|VPN OpenVPN
ntpdate|nastavenie času zo servera|time from a server
ntpsec-ntpdate|nastavenie času, novší balík|time from a server, newer package
ntp|časová služba|time service
ntpsec|časová služba, novší balík|time service, newer package
chrony|časová služba|time service
systemd-timesyncd|časová služba systému|time service of the system
mc|Midnight Commander|Midnight Commander
vim|editor|editor
vim-tiny|malý vim|small vim
neovim|editor, novší vim|editor, newer vim
nano|jednoduchý editor|simple editor
micro|editor ako v okne|editor like in a window
emacs-nox|editor Emacs bez okien|editor Emacs without windows
joe|editor|editor
ne|jednoduchý editor|simple editor
less|prezeranie súborov|reading files
bat|cat s farbami|cat with colours
most|prezeranie súborov|reading files
tree|priečinky ako strom|directories as a tree
ncdu|čo zaberá miesto na disku|what takes space on the disk
duf|voľné miesto prehľadne|free space at a glance
file|aký typ má súbor|what type a file has
ripgrep|rýchle hľadanie v súboroch|fast search in files
fd-find|rýchle hľadanie súborov|fast search for files
fzf|vyhľadávanie pri písaní|search while typing
silversearcher-ag|rýchle hľadanie v súboroch|fast search in files
plocate|locate: nájde súbor podľa mena|locate: finds a file by name
jq|práca s JSON|work with JSON
yq|práca s YAML|work with YAML
xmlstarlet|práca s XML|work with XML
moreutils|sponge, ts a iné drobnosti|sponge, ts and other small tools
pv|priebeh kopírovania|progress of copying
parallel|veľa príkazov naraz|many commands at once
bc|kalkulačka|calculator
dos2unix|konce riadkov z Windows|line ends from Windows
screen|konzola, ktorá beží ďalej|a console that goes on
tmux|konzola, ktorá beží ďalej|a console that goes on
byobu|tmux s lištou|tmux with a bar
bash-completion|dopĺňanie príkazov tabulátorom|completion of commands with Tab
zsh|iný shell|another shell
fish|iný shell|another shell
lnav|prezeranie logov|reading logs
multitail|viac logov naraz|more logs at once
ccze|farebné logy|logs in colours
logwatch|denný prehľad logov|daily summary of logs
logrotate|otáčanie logov|rotation of logs
rsyslog|zápis logov|writing of logs
tar|archívy tar|tar archives
zip|vytvorenie zip|making zip
unzip|rozbalenie zip|unpacking zip
p7zip-full|archívy 7z|7z archives
7zip|archívy 7z, novší balík|7z archives, newer package
unrar-free|rozbalenie rar|unpacking rar
xz-utils|archívy xz|xz archives
zstd|rýchla kompresia|fast compression
pigz|gzip na všetkých procesoroch|gzip on all processors
rsync|kopírovanie a synchronizácia|copying and synchronization
rclone|kopírovanie do cloudu|copying to the cloud
lftp|FTP klient|FTP client
ftp|FTP klient, nešifrovaný|FTP client, not encrypted
sshfs|priečinok cez SSH|a directory over SSH
sshpass|heslo pre ssh v skripte|password for ssh in a script
cifs-utils|pripojenie priečinka z Windows|mounting a directory from Windows
smbclient|súbory z Windows|files from Windows
nfs-common|pripojenie NFS|mounting NFS
nfs-kernel-server|NFS server|NFS server
restic|šifrované zálohy|encrypted backups
borgbackup|šifrované zálohy|encrypted backups
parted|oddiely disku|partitions of a disk
gdisk|oddiely GPT|GPT partitions
fdisk|oddiely disku|partitions of a disk
smartmontools|zdravie diskov|health of disks
hdparm|nastavenie disku|settings of a disk
nvme-cli|disky NVMe|NVMe disks
fio|meranie rýchlosti disku|measuring the speed of a disk
testdisk|obnova oddielov a súborov|recovery of partitions and files
gddrescue|kópia chybného disku|copy of a broken disk
dosfstools|disky FAT|FAT disks
exfatprogs|disky exFAT|exFAT disks
ntfs-3g|disky NTFS|NTFS disks
lsscsi|zoznam SCSI diskov|list of SCSI disks
pciutils|lspci: karty v serveri|lspci: cards in the server
usbutils|lsusb: USB zariadenia|lsusb: USB devices
dmidecode|výrobca, sériové číslo, pamäte|vendor, serial number, memory
lshw|celý hardvér|the whole hardware
hwinfo|podrobný hardvér|hardware in detail
inxi|prehľad hardvéru|summary of hardware
lm-sensors|teploty a ventilátory|temperatures and fans
ipmitool|ovládanie servera cez IPMI|control of the server with IPMI
qemu-guest-agent|agent pre KVM a Proxmox|agent for KVM and Proxmox
open-vm-tools|agent pre VMware|agent for VMware
git|správa verzií|version control
make|zostavenie programov|building programs
build-essential|prekladač a nástroje|compiler and tools
python3-pip|balíky pre Python|packages for Python
python3-venv|prostredia pre Python|environments for Python
sqlite3|databáza v súbore|database in a file
postgresql-client|klient PostgreSQL|client of PostgreSQL
mariadb-client|klient MariaDB a MySQL|client of MariaDB and MySQL
redis-tools|klient Redis|client of Redis
apache2|webový server|web server
nginx|webový server|web server
postfix|poštový server|mail server
exim4-base|poštový server|mail server
mailutils|príkaz mail|the command mail
apache2-utils|ab, htpasswd|ab, htpasswd
gnupg|šifrovanie a podpisy|encryption and signatures
pwgen|generovanie hesiel|making passwords
lynis|bezpečnostná kontrola servera|security check of the server
rkhunter|hľadanie rootkitov|search for rootkits
chkrootkit|hľadanie rootkitov|search for rootkits
clamav|antivírus|antivirus
aide|stráži zmeny súborov|watches changes of files
auditd|záznam udalostí systému|record of system events
acl|podrobné práva na súbory|detailed rights to files
debsums|kontrola súborov balíkov|check of files of packages
apt-file|v ktorom balíku je súbor|which package has a file
needrestart|čo treba po aktualizácii reštartovať|what to restart after an update
unattended-upgrades|automatické aktualizácie|automatic updates
software-properties-common|add-apt-repository|add-apt-repository
lsb-release|verzia distribúcie|version of the distribution
neofetch|systém s logom|system with a logo
fastfetch|systém s logom, novší|system with a logo, newer
figlet|veľké písmená|big letters
cowsay|krava hovorí|a cow says
fortune-mod|citát pre radosť|a quote for fun
sl|vláčik pri preklepe ls|a train for a typo of ls
cmatrix|padajúce znaky ako v Matrixe|falling letters like in Matrix
"""
PROGRAMS = {name: (sk, en) for name, sk, en in (x.split("|") for x in TEXT.strip().split("\n"))}
