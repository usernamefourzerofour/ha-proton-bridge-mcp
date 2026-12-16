# Proton Mail Bridge + MCP – Home Assistant add-on

Den officielle Proton Mail Bridge (v3.27.2, bygget fra kildekode) med en indbygget MCP-server
til AI-agenter. Den understøtter aarch64 og amd64.

## Installation som lokalt add-on

1. Kopiér mappen `proton_bridge_mcp/` til `/addons/` på din Home Assistant
   (via Samba- eller SSH-add-on'et), så du får `/addons/proton_bridge_mcp/config.yaml`.
2. Gå til **Indstillinger → Add-ons → Add-on Store → ⋮ → Søg efter opdateringer**.
3. Add-on'et dukker op under **Lokale add-ons**. Installér og følg `DOCS.md`.

Du kan også lægge hele mappen i et GitHub-repo (der er en `repository.yaml`) og tilføje det
som add-on-repository.

## Licens

MIT – se `LICENSE`. Proton Mail Bridge selv er GPL-3.0 og hentes/bygges fra
[ProtonMail/proton-bridge](https://github.com/ProtonMail/proton-bridge) under docker-build;
dens kildekode ligger ikke i dette repo.
