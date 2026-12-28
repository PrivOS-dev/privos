# A VPN in front of Tor

Tor hides what you do, but the network you are in and your internet provider can see *that* you use Tor. With a VPN in front of it they see a VPN instead:

    this computer  >  VPN server  >  Tor  >  the internet

It is off until you set one up. Everything that leaves the computer goes through it then: Tor, and the apps that you let use the VPN *instead of* Tor (*Settings > Apps*, see [DESKTOP.md](DESKTOP.md)).

## Do you want it?

| Who | sees without a VPN | sees with a VPN |
|---|---|---|
| the network you are in, your internet provider | that you use Tor | that you use a VPN, and how much |
| the VPN company | nothing | your address, and that you use Tor; not what you do in it |
| websites, through Tor | a Tor exit | a Tor exit, the same as before |
| the servers of an app that uses the VPN *instead of* Tor | nothing: without a VPN such an app has no internet | the address of the VPN; and the VPN company sees which servers they are |

It moves the knowledge "this person uses Tor" from your provider to a company you choose. It does not make you harder to recognise on a website, and somebody who watches your line for long may still guess from the amounts and the timing that there is Tor inside. If your network *blocks* Tor, the bridges of the Gateway desktop help without a second company.

## Mullvad

You need an account with time on it from mullvad.net. It is a number with 16 digits, nothing else.

*Settings > VPN*: load the list and choose a place, type the number and root's password, *Set up*. Or in a terminal, as `user`:

    privos-vpn places
    privos-vpn mullvad "Malmö, Sweden"

PrivOS makes a new WireGuard key, reads Mullvad's public list of servers and registers the public half of the key as a device of your account. Both happen through Tor, so Tor has to be connected. Mullvad sees your address only when the VPN is on. The number is not stored. An account can have five devices; mullvad.net shows them and removes old ones.

**Not tried with a real account yet.** This part was written from Mullvad's public lists and the source code of its own programs, and tested against stand-ins. That goes for the rows of servers and for DAITA too. If it fails, get a WireGuard file from mullvad.net and use the way below, which does not need it.

### More settings

The same page has, for Mullvad:

| Setting | What it is good for |
|---|---|
| **Servers, one behind the other** (multihop) | see below |
| **DAITA** | see below |
| **Only servers that belong to Mullvad** | the others are rented |
| **An exact server** | instead of "any server there" |
| **Port** of the first server | some networks block the usual port; 53 or 123 often work |
| **Block** ads, trackers, malware, adult content, gambling, social media | Mullvad's name server then does not answer for them. **Only for apps that use the VPN instead of Tor**: the others ask Tor for names, and Tor blocks nothing |

*Apply* asks for root's password; the key of the computer stays the same. In a terminal, for example:

    privos-vpn server "Malmö" --own --block ads,trackers
    privos-vpn server Norway Zurich Sweden --daita on

**Not there:** Mullvad's *quantum-resistant tunnel* (it cannot be tested without an account, so it was not built).

### Several servers in a row

    this computer  >  server 1  >  server 2  >  ...  >  Tor  >  the internet

*Another server behind it* adds one, as often as you like, up to 16. You choose the place of each one, or leave it at *Any place*. In a terminal, write the places in their order.

| Who | sees |
|---|---|
| your provider | the address of the first server |
| the first server | your address and the second server |
| the ones between | the one before and the one after |
| the last server | the one before it, and where it goes: Tor, or the servers of an app that uses the VPN *instead of* Tor |

What it is good for: with **two**, no single server knows both who you are and where it goes. That is the big step. **More than two** help against somebody who watches or runs single servers, or has a hand on those of one country. They do not help against Mullvad itself: all of them belong to one company or are rented by it. Every server makes the way longer and slower, and Tor adds three more of its own.

Mullvad's own app has two servers in a row at most. The longer rows are PrivOS's: tunnels inside of tunnels, with two servers in each. Every tunnel takes something from the size of a packet, and nearly every one doubles the memory that the kernel needs for it. That is why 8 tunnels, so 16 servers, are the end (15 with DAITA or a port of your choice: the first server has a tunnel for itself then).

### DAITA

Somebody who sees your line cannot read the packets, but can see how big they are and when they come. From such a pattern a program can guess what goes on inside, a certain website for example. Mullvad's answer to that is [DAITA](https://mullvad.net/en/vpn/daita): every packet between you and the first server gets the same size, and there are dummies between them, in both directions.

- It works on the way to the **first server** only. Behind it the packets have their normal size.
- That there is a WireGuard tunnel can still be seen: its handshake, every two minutes, has a size of its own.
- Only some servers have it (in December 2026 about a quarter of them, in some 40 cities). *Any place* chooses one of those.
- It needs more data. How much is shown in Settings: *1.5 MB more*.
- It makes the guessing harder. Nobody can promise that it makes it impossible.
- After the start of the computer, and after it slept, the tunnel takes some seconds longer: every time the computer makes a new key and tells it to the server, inside of the tunnel.
- When a server does not give it although the list says so, nothing gets out, and *Settings > VPN* says why. No tunnel without DAITA takes its place.

The WireGuard of the kernel cannot do this. With DAITA the first tunnel is the work of [GotaTun](https://github.com/mullvad/gotatun), Mullvad's own WireGuard, built from its source like the rest of PrivOS. It runs as a user of its own that has no rights but to use this one tunnel ([SECURITY.md](SECURITY.md)).

## Another provider

Any provider that gives you a **WireGuard** file works. *Settings > VPN > Another provider* shows the `.conf` files in your Downloads folder. Or:

    privos-vpn import Downloads/FILE.conf

The file needs exactly one server, an IPv4 address and `AllowedIPs = 0.0.0.0/0`. There is a secret key in it: delete it after the import.

## Later

| Command | What it does |
|---|---|
| `privos-vpn` | is it on, which server, when did it last answer |
| `privos-vpn server PLACE ...` | other Mullvad servers, one or several in a row; the key stays |
| `privos-vpn off`, `privos-vpn on` | the settings are kept |
| `privos-vpn forget` | deletes the settings and the key |

Every change asks for **root's password**. The bar shows `VPN +` in front of Tor's state.

## If the VPN fails

Then nothing gets out. There is no way back to a direct connection by itself: you wait, choose another server, or switch the VPN off.

The firewall sees to that. While the VPN is on, only two things may leave through the network card: the encrypted packets to the (first) server, and the question for an address in the local network (DHCP). With several servers the packets of each tunnel may only go into the tunnel before it: when one in the middle dies, none is left out. The rules are loaded before the network starts, and they stay when the tunnel is gone. When the file with the settings is damaged, nothing leaves at all and the bar shows `VPN ?`.

`lfs/tools/vpntest.py` checks it in a virtual machine with a real WireGuard server and a sniffer on the wire: while it works, with a silent server, with a deleted tunnel, during a restart of the computer, with a damaged file, and with an app that uses the VPN instead of Tor. For the rows of servers it has 18 of them, each with a network of its own, and looks at what each one gets to see; for DAITA it measures the packets on the wire. It also signs in, at a stand-in for Mullvad: when its certificate is one that nobody vouches for, the account number is not sent. `privos-check` looks at the rules of your own system.

## Good to know

- **Behind a gateway VM** it cannot be used: the VPN belongs into that VM.
- **In a Private session** the VPN works as you set it before, but it cannot be changed.
- **The installer** takes the settings along to the disk, with the key. Two computers with the same key disturb each other: set up the second one anew.
- **A clock that was set back:** a WireGuard server ignores a computer whose clock is earlier than at its last contact. When the clock was wrong and has been corrected, choose another server, or wait as long as it was ahead. Next to Windows, switch on *Hardware clock in local time*.
- **An older PrivOS** (`privos-update back` to a version of 25 or 26 December 2026) does not know the settings: there Tor connects directly.
- Only WireGuard, only IPv4 (IPv6 is off in PrivOS).
