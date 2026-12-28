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

**Not tried with a real account yet.** This part was written from Mullvad's public list and the source code of its own app, and tested against a stand-in. If it fails, get a WireGuard file from mullvad.net and use the way below, which does not need it.

### More settings

The same page has, for Mullvad:

| Setting | What it is good for |
|---|---|
| **Two servers in a row** (multihop) | the first server sees your address and not where it goes, the second one sees where it goes and not your address. A little slower |
| **Only servers that belong to Mullvad** | the others are rented |
| **An exact server** | instead of "any server there" |
| **Port** | some networks block the usual port; 53 or 123 often work. Not with two servers in a row |
| **Block** ads, trackers, malware, adult content, gambling, social media | Mullvad's name server then does not answer for them. **Only for apps that use the VPN instead of Tor**: the others ask Tor for names, and Tor blocks nothing |

*Apply* asks for root's password; the key of the computer stays the same. In a terminal, for example:

    privos-vpn server Sweden --entry Norway
    privos-vpn server "Malmö" --own --block ads,trackers

**Not there:** Mullvad's *DAITA* (it needs Mullvad's own version of WireGuard) and its *quantum-resistant tunnel* (it cannot be tested without an account, so it was not built).

## Another provider

Any provider that gives you a **WireGuard** file works. *Settings > VPN > Another provider* shows the `.conf` files in your Downloads folder. Or:

    privos-vpn import Downloads/FILE.conf

The file needs exactly one server, an IPv4 address and `AllowedIPs = 0.0.0.0/0`. There is a secret key in it: delete it after the import.

## Later

| Command | What it does |
|---|---|
| `privos-vpn` | is it on, which server, when did it last answer |
| `privos-vpn server PLACE` | another Mullvad server; the key stays |
| `privos-vpn off`, `privos-vpn on` | the settings are kept |
| `privos-vpn forget` | deletes the settings and the key |

Every change asks for **root's password**. The bar shows `VPN +` in front of Tor's state.

## If the VPN fails

Then nothing gets out. There is no way back to a direct connection by itself: you wait, choose another server, or switch the VPN off.

The firewall sees to that. While the VPN is on, only two things may leave through the network card: the encrypted packets to the one server, and the question for an address in the local network (DHCP). The rules are loaded before the network starts, and they stay when the tunnel is gone. When the file with the settings is damaged, nothing leaves at all and the bar shows `VPN ?`.

`lfs/tools/vpntest.py` checks it in a virtual machine with a real WireGuard server and a sniffer on the wire: while it works, with a silent server, with a deleted tunnel, during a restart of the computer, with a damaged file, and with an app that uses the VPN instead of Tor. It also signs in, at a stand-in for Mullvad: when its certificate is one that nobody vouches for, the account number is not sent. `privos-check` looks at the rules of your own system.

## Good to know

- **Behind a gateway VM** it cannot be used: the VPN belongs into that VM.
- **In a Private session** the VPN works as you set it before, but it cannot be changed.
- **The installer** takes the settings along to the disk, with the key. Two computers with the same key disturb each other: set up the second one anew.
- **A clock that was set back:** a WireGuard server ignores a computer whose clock is earlier than at its last contact. When the clock was wrong and has been corrected, choose another server, or wait as long as it was ahead. Next to Windows, switch on *Hardware clock in local time*.
- **An older PrivOS** (`privos-update back` to a version of 25 or 26 December 2026) does not know the settings: there Tor connects directly.
- Only WireGuard, only IPv4 (IPv6 is off in PrivOS).
