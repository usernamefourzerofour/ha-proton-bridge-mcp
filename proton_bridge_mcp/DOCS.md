# Proton Mail Bridge + MCP

Kører den **officielle Proton Mail Bridge** (bygget fra kildekode, v3.27.2) i Home Assistant og
lægger en **MCP-server** ovenpå, så en AI-agent kan læse dine mails, skrive kladder og – hvis du
tillader det – sende mails.

> Bridge kræver et betalt Proton-abonnement.

## 1. Første opstart og login

1. Start add-on'et. Første build tager tid, fordi Bridge kompileres fra kildekode
   (ca. 5–10 min på en NUC, 20–40 min på en Raspberry Pi).
2. Åbn panelet **Proton Bridge** i sidemenuen. Du får Bridge-kommandolinjen (`>>>`).
3. Skriv `login` og indtast din Proton-mail, adgangskode og evt. 2FA-kode.
4. Skriv `info`. Kopiér **Username** og **Password** (Bridge-adgangskoden, *ikke* din Proton-adgangskode).
5. Gå til add-on'ets **Konfiguration**, og sæt `imap_username` og `imap_password`. Genstart add-on'et.

Tips:
- Du kan bare lukke panelet. Bridge kører videre i baggrunden.
- Skriver du `exit`, stopper Bridge, men add-on'et starter den igen inden for 10 sekunder.
- `help` viser alle Bridge-kommandoer (fx `change mode` for split/combined-adresser).

## 2. Forbind en AI-agent via MCP

- **URL:** `http://<din-ha-ip>:8765/mcp` (streamable HTTP)
- **Header:** `Authorization: Bearer <token>`

Tokenet sætter du selv i `mcp_token`, eller også genereres det automatisk og vises i add-on'ets log.

Eksempel med Claude Code:

```bash
claude mcp add --transport http proton http://homeassistant.local:8765/mcp \
  --header "Authorization: Bearer DIT_TOKEN"
```

MCP-serveren er kun til dit lokale netværk (ren HTTP). Skal den nås udefra, så sæt den bag
HTTPS, fx en reverse proxy eller tunnel, og hold tokenet hemmeligt.

## 3. Værktøjer

| Værktøj | Hvad | Kræver |
|---|---|---|
| `list_folders` | Mapper og labels | – |
| `list_messages` | Nyeste mails i en mappe | – |
| `search_messages` | Søg på afsender, emne, tekst, dato, ulæst | – |
| `get_message` | Læs én mail (tekst + vedhæftningsnavne) | – |
| `create_draft` | Ny kladde i Proton-kladder | – |
| `create_reply_draft` | Svar-kladde i samme tråd, med citat | – |
| `send_email` | Send direkte | `allow_send` |
| `mark_read` | Markér som læst/ulæst | `allow_modify` |
| `move_message` | Flyt (fx til Archive/Trash) | `allow_modify` |

Læsning markerer **ikke** mails som læst.

**Anbefalet:** Lad `allow_send` være slået fra. Så kan AI'en kun lave kladder, som du selv
gennemser og sender fra Proton-appen.

## 4. Sende mails fra Home Assistant selv (valgfrit)

Slå `expose_smtp` til. Så åbnes port 2525 til Bridge'ens SMTP. Eksempel i `configuration.yaml`:

```yaml
notify:
  - name: proton
    platform: smtp
    server: <din-ha-ip>
    port: 2525
    encryption: starttls
    verify_ssl: false
    username: !secret proton_bridge_user
    password: !secret proton_bridge_password
    sender: din@proton.me
    recipient: din@proton.me
```

Med `expose_imap` åbnes port 2143 til HA's IMAP-integration (STARTTLS, verify SSL fra), så
automatiseringer kan reagere på indkomne mails.

## 5. Kendte begrænsninger

- Proton kan kræve **CAPTCHA** ved login fra en ny server. Det kan Bridge-CLI'en ikke vise.
  Prøv igen senere, eller log ind én gang fra desktop-Bridge/webmail fra samme netværk først.
- Kun **armv8/aarch64** og **amd64**, ikke 32-bit armv7.
- Kladder og afsendte mails er ren tekst. Vedhæftninger kan ikke sendes endnu.
- Ny Bridge-version: ret `BRIDGE_VERSION` i `build.yaml`, hæv `version` i `config.yaml`, og genbyg.
