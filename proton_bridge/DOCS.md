# Proton Mail Bridge

Kører den **officielle Proton Mail Bridge** (bygget fra kildekode, v3.27.2) i Home Assistant.
Sammen med integrationen **Proton Mail (Bridge)** fra samme repo får Assist og HA's
MCP-server værktøjerne `proton_mail_*`.

> Bridge kræver et betalt Proton-abonnement.

## 1. Log ind i Bridge

1. Start add-on'et. Første build tager tid, fordi Bridge kompileres
   (ca. 5–10 min på en NUC, 20–40 min på en Raspberry Pi).
2. Åbn panelet **Proton Bridge** i sidemenuen. Du får Bridge-kommandolinjen (`>>>`).
3. Skriv `login`, og indtast din Proton-mail, adgangskode og evt. 2FA-kode.
4. Skriv `info`. Notér **Username** og **Password**: det er Bridge-adgangskoden, *ikke* din
   Proton-adgangskode.

Du kan bare lukke panelet, for Bridge kører videre. `exit` stopper Bridge, men den starter
igen inden for 10 sekunder.

## 2. Sæt integrationen op

1. Installér integrationen **Proton Mail (Bridge)** (HACS eller `custom_components/proton_mail`).
2. Gå til **Indstillinger → Enheder & tjenester → Tilføj integration → Proton Mail (Bridge)**.
3. **Vært:** add-on'ets *Hostname* fra dets Info-side, fx `1a2b3c4d-proton-bridge`.
   Portene er 2143 (IMAP) og 2525 (SMTP). Brugernavn og adgangskode er dem fra `info`.

Se repoets README for værktøjerne, tilladelserne og instrukserne til AI-agenter.

## 3. Andre programmer (valgfrit)

Portene 2143 og 2525 kan nås af Home Assistant uden videre. Skal noget uden for HA bruge
Bridge, kan du give dem en port under add-on'ets **Netværk**. De kan bruges til HA's egne
`smtp`-notifikationer og IMAP-integrationen (STARTTLS, verify SSL fra, Bridge-login).

## Kendte begrænsninger

- Proton kan kræve **CAPTCHA** ved login fra en ny server. Det kan Bridge-CLI'en ikke vise.
  Prøv igen senere, eller log ind én gang fra desktop-Bridge eller webmail på samme netværk.
- Kun **aarch64** og **amd64**.
- Ny Bridge-version: workflowet *Bridge update* tjekker hver mandag og åbner en PR, der hæver
  `ARG BRIDGE_VERSION` i `Dockerfile` og `version` i `config.yaml`. Flet den, og opdater add-on'et.
