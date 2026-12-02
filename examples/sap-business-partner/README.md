# SAP Business Partner Cowork sample

This sample accompanies [Part 8](../../guides/08-business-partner-api-via-destination.md#b3b-variant-for-the-copilot-app-upload-plugins--add--upload).
It includes a plugin manifest, icons, three tool descriptions, and a skill that
requires confirmation before an update and a **separate read afterwards** to
verify that SAP actually saved the requested values.

## Download and configure

- [Cowork upload ZIP](sap-business-partner-cowork-upload.zip): `SKILL.md` at the
  root, alongside `manifest.json`, `toolDescription.json` and the icons.
- [Standard app-package ZIP](sap-business-partner-app-package.zip): the same
  connector, with the skill under `skills/sap-business-partner/` and an
  `agentSkills` entry. Use for Teams or Microsoft 365 admin-center app upload.

**Both ZIPs are templates, not ready-to-connect packages.** They contain no live
MCP server URL, OAuth registration ID, client secret, token, or SAP password.
Extract the ZIP for your chosen route, edit `manifest.json`, and replace:

| Field | Sample value | Your value |
|---|---|---|
| `agentConnectors[0].toolSource.remoteMcpServer.mcpServerUrl` | `https://integration.example.com/bp-mcp` | Deployed HTTPS MCP URL from step 15.5 |
| `agentConnectors[0].toolSource.remoteMcpServer.authorization.referenceId` | `YOUR_TEAMS_OAUTH_REFERENCE_ID` | **OAuth client registration ID** from Teams Developer Portal (step B.2), not the XSUAA client ID or secret |
| `validDomains[0]` | `integration.example.com` | Hostname of your MCP endpoint, without scheme or path |
| `id` | `00000000-0000-4000-8000-000000000000` | A new app GUID; generate once with `[guid]::NewGuid().Guid` |
| `developer` | Your organization / `https://example.com/...` | Your publisher name and actual support, privacy and terms URLs |

Keep the app GUID for subsequent uploads and increment `version`. The two ZIPs
are alternative layouts for the same app, not two separate apps.

Compress the **contents** of the extracted folder, not the enclosing folder,
so `manifest.json` and (for Cowork) `SKILL.md` stay at the ZIP root. Use
PowerShell 7 or a ZIP tool that preserves forward-slash archive paths:

```powershell
# Run inside the extracted Cowork sample folder.
Compress-Archive -Path manifest.json, SKILL.md, toolDescription.json, color.png, outline.png `
  -DestinationPath ..\sap-business-partner-configured.zip -Force
```

Upload that configured ZIP through **Plugins → Cowork → Add → Upload**.
Choose **Only you** for the first test, publish, open the plugin, and connect
**SAP Business Partner - Integration Suite** using your SAP-federated sign-in.
This flat layout installed both the skill and connector in the demonstrated
Cowork test. If your host imports only the skill, use the standard app package
through Teams or the admin center instead.

The OAuth registration must be usable in the target Microsoft 365 tenant and
its Teams app restriction must allow your new app GUID. The XSUAA client needs
the Teams callback `https://teams.microsoft.com/api/platform/v1.0/oAuthRedirect`
and the authorization-code / refresh-token configuration described in Part 8.
Uploading the ZIP does not create that OAuth registration or deploy the MCP server.
**Never put the OAuth client secret in this sample.**

## Read, confirm, update, read again

First ask for a partner or the ten most recently created partners. Before
testing updates, choose a non-production partner and record its current values.
The sample uses `patch_A_BusinessPartner_BusinessPartner`, so the optional PATCH
operation from step 14.3 must be available to use this sample's update tool.
Compare the supplied tool descriptions with your server's `tools/list`.

The intended sequence is:

1. Read the current partner and identify the fields to change.
2. Show the planned change and obtain explicit confirmation.
3. Call `patch_A_BusinessPartner_BusinessPartner`, sending only changed fields.
4. **Call `get_A_BusinessPartner_BusinessPartner` again** and compare the returned
   values with the requested changes. Report the verified values and
   `LastChangedByUser`, rather than treating an empty successful update response
   as proof that the data is correct.

Cowork may ask for permission for the verification read as well as the update.
If the read fails or the values differ, the skill must report that verification
failed, not claim that the change was verified. The instructions guide agent
behavior; SAP authorizations and host tool permissions remain the enforcement.
Restore the demo partner afterwards.

## Rebuild from source

Python 3 is sufficient; no dependencies, WIQD sign-in, or provisioning needed:

```powershell
python .\examples\sap-business-partner\build-package.py
```

This reproduces both placeholder ZIPs from the adjacent source files. To build
configured packages, copy this sample folder outside your checkout, edit that
copy's `manifest.json`, then run its `build-package.py`. Do not commit tenant
configuration back to the public sample. The included generic icons are not
official SAP branding.
