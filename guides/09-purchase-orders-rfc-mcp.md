# Part 9: One RFC MCP server for purchase-order read, create, and update

Many SAP customers continue to rely on **RFC function modules and BAPIs**, whether they run SAP ECC or SAP S/4HANA. One useful feature of the **MCP Gateway in SAP Integration Suite** is its support for exposing these functions as MCP tools. This lets you bring existing SAP business logic and data into Copilot without first wrapping every RFC in a new HTTP API.

This is not limited to a quick proof of concept. OAuth authorization, encrypted RFC communication through SNC, principal propagation to the individual SAP user, and restricted function access provide building blocks for an enterprise production deployment. Within a Copilot agent, you can combine RFC-based tools with tools backed by other APIs, such as the **OData** service in [Part 8](08-business-partner-api-via-destination.md), choosing the appropriate interface for each business task.

**This guide shows how to build one RFC-based MCP server on Integration Cell for reading, creating, and updating SAP purchase orders.** Start with a configured-user RFC destination and one read-only BAPI. Authenticate the MCP caller through OAuth, then switch the **same server** to principal propagation and verify the backend user. Only then add create and update tools, prove each stage in **Bruno**, and finally connect to **Copilot Studio**, without a custom ABAP wrapper.

> **Start here:** Follow the numbered steps in order. Expand the setup sections where needed: initial connectivity in **step 1**, OAuth/identity configuration in **step 3**, and RFC SNC/principal propagation in **step 6**. No prior completion of this tutorial series is assumed; related guides and official procedures are linked where needed.

## What you will build

| Component | Configuration or task |
|---|---|
| SAP backend | Enable SNC, establish certificate trust, and map propagated identities to SAP users |
| Cloud Connector | Configure an SNC identity, RFC SNC / X.509 mapping, and exact function allowlist |
| BTP destinations | Start with `pm4-rfc-mcp` using Configured User, then create `PM4_RFC_SSO` using PrincipalPropagation and separate repository credentials |
| User authentication | Configure XSUAA, IAS/Entra federation, and group-to-role-collection mapping |
| MCP server | Create one artifact and expand it from read to create and update |
| Clients | Prove each stage in Bruno, then connect and test Copilot Studio |

There is **one server URL**, not a read server, create server, and update server:

| Stage | Tools exposed by the same artifact |
|---|---|
| Configured-user baseline | `BAPI_PO_GETDETAIL1`, executing as the destination's fixed SAP account |
| Principal-propagation read | The same `BAPI_PO_GETDETAIL1`, executing as the mapped end user |
| Create | `BAPI_PO_GETDETAIL1`, `BAPI_PO_CREATE1` |
| Update / final | `BAPI_PO_GETDETAIL1`, `BAPI_PO_CREATE1`, `BAPI_PO_CHANGE` |

**Initial path:** Bruno -> Integration Suite MCP server on **Integration Cell** -> `pm4-rfc-mcp` -> Cloud Connector -> PM4 client `400`, executing as the configured SAP account.

**Final path:** Bruno, later Copilot Studio -> the **same MCP server/URL** -> `PM4_RFC_SSO` -> Cloud Connector **RFC SNC / X.509** -> PM4 client `400`, executing as the mapped SAP user.

**Identity path:** XSUAA issues the user token after sign-in through IAS federated to Entra ID. The gateway checks `API.invoke`. Cloud Connector propagates the user identity; SAP maps it to an ABAP account. Endpoint authorization, certificate mapping, and purchasing authorization are three separate checks.

All system names, hostnames, client numbers, paths, email addresses, and certificate subjects below are **example values**. Substitute your own consistently. Neither destination is supplied automatically by BTP.

**Jump to:** [Configured-user setup](#1-prepare-the-environment) | [Create the read server](#2-create-the-new-mcp-server-with-only-the-read-tool) | [Bruno OAuth](#3-configure-bruno-oauth-and-verify-the-caller) | [Initialize](#4-initialize-a-fresh-mcp-session) | [Baseline read](#5-discover-and-read-in-bruno) | [Switch to SSO](#6-switch-to-principal-propagation-and-prove-per-user-sso) | [Create](#7-add-create-to-the-same-server-and-test-in-bruno) | [Update](#8-add-update-to-the-same-server-and-test-in-bruno) | [Copilot Studio](#9-final-step-connect-this-server-to-copilot-studio) | [Validation checklist](#10-validation-checklist-and-troubleshooting)

## 1. Prepare the environment

Use a **non-production client** and approved purchasing data. You need an SAP ECC or S/4HANA backend, SAP BTP/Integration Suite, IAS, and an Entra tenant, with the appropriate subscriptions, administrator access, and Basis support. Install Bruno for the first tests and arrange SAP GUI display access to the same backend client.

Start with a fixed SAP account to separate connectivity from end-user propagation. This is a **read-only diagnostic baseline**, not the final security model. Do not enable write tools until step 6 proves principal propagation.

<details>
<summary><strong>Provision Integration Suite and connect Cloud Connector</strong></summary>

### Enable the services and connect Cloud Connector

1. Provision Integration Suite in your BTP subaccount, activate **API Management** and **Integration Cell**, and use a service plan supporting RFC-based MCP servers. Assign the `PI_Integration_Developer` role collection and create an integration package. See SAP's [RFC MCP prerequisites](https://github.com/SAP-docs/btp-integration-suite/blob/main/docs/ISuite_Integrations_APIs/create-an-mcp-server-by-referring-to-an-rfc-based-backend-cbb8b78.md) and [Part 1](01-integration-suite.md) for the Integration Suite starting point. The runtime here is **Integration Cell**, not Edge Integration Cell.
2. Install Cloud Connector on a supported host that can reach the ABAP gateway (and its SNC gateway for step 6). Use SAP's [Linux installation procedure](https://github.com/SAP-docs/btp-connectivity/blob/main/docs/1-connectivity-documentation/installation-on-linux-os-f069840.md) and [initial configuration](https://github.com/SAP-docs/btp-connectivity/blob/main/docs/1-connectivity-documentation/initial-configuration-db9170a.md). Sign in to its administration UI, change the initial password, and select the installation role required for your topology.
3. Choose **Add Subaccount**. Enter the BTP region, subaccount ID, an authorized setup user's credentials, and a Location ID if required (example `PM4-Sydney`). Configure an outbound HTTPS proxy only if your network requires one. Use the same Location ID later in the destination.
4. Verify the subaccount connection is established and appears in **BTP cockpit -> Connectivity -> Cloud Connectors**. An open tunnel does not expose backend functions until you create an access-control mapping below.

The example screenshots use Cloud Connector `2.19.2` on Linux and CommonCryptoLib `8.6.6.1`; these are not minimum-version requirements. Substitute your own paths, accounts, hostnames, and identities consistently. Schedule daemon and SAP profile changes with their owners because other integrations may share these systems.

</details>

### Create the configured-user RFC destination

In **BTP cockpit -> Connectivity -> Destinations -> Create**, configure the baseline destination:

| Field | Example value / instruction |
|---|---|
| Name | `pm4-rfc-mcp` |
| Type / Proxy Type | `RFC` / `OnPremise` |
| Authentication | **Configured User** (`CONFIGURED_USER`) |
| User / Password | Approved, least-privilege SAP test account; enter its password privately |
| Location ID | `PM4-Sydney`, matching the connector |
| Connection type | Direct connection |
| Virtual application server | `sapides1db`, matching the connector mapping below |
| System number / Client | `01` / `400` |
| Label | **Labels -> `IntegrationCell.Include` = `true`** |

Use your own SAP values. The configured user is the account that will execute business RFCs even when a different person signs in to the MCP endpoint. An HTTP destination cannot be turned into this RFC destination by adding a label.

![Configured-user RFC destination in BTP cockpit](images/09/baseline-rfc-destination.png)

*The baseline destination uses Configured User authentication. Its virtual host, system number, client, and Location ID must match your backend mapping.*

<details>
<summary><strong>Configure the baseline RFC mapping and restricted resources</strong></summary>

In **Cloud Connector -> your subaccount -> Cloud To On-Premises -> Access Control -> Add System Mapping**, choose **ABAP System**, **RFC**, and a direct application-server connection. Use your environment's equivalents of these example values:

| Mapping field | Example value |
|---|---|
| Internal host / instance | `sapides1db` / `01` |
| Virtual host / instance | `sapides1db` / `01` |
| Gateway service in the mapping summary | `sapgw01` |
| System ID | `PM4` |

The virtual and physical names happen to match here; an alias can hide the internal hostname. Save the mapping and use **Check Availability**. Its green result confirms reachability, not SAP logon authorization or successful BAPI execution.

This baseline uses plain RFC. It does **not** encrypt the connector-to-backend leg with SNC. Use it only with explicit security approval in an isolated test environment; never downgrade an existing secure mapping. If SNC is required by your policy, complete the SNC setup in step 6 first and use an approved SNC mapping for this configured-user baseline as well.

![Baseline Cloud Connector RFC system mapping with SNC disabled](images/09/baseline-rfc-system-mapping.png)

*This screen illustrates the baseline host and gateway mapping only. The wildcard resource visible behind the dialog is not the recommended configuration: replace it with the exact-name resources below before proceeding.*

Under **Resources**, add and activate these **Exact Name** entries for discovery and the initial read:

```text
RFC_FUNCTION_SEARCH
SWO_QUERY_API_METHODS
RFC_METADATA_GET
RFC_GET_STRUCTURE_DEFINITION
BAPI_TRANSACTION_COMMIT
BAPI_TRANSACTION_ROLLBACK
BAPI_PO_GETDETAIL1
```

Do **not** permit a wildcard `*`: restrict resources even in a sandbox. Allowing transaction support does not mean publishing it as an agent tool. Create/change will be allowed on the separate SNC mapping later, not exposed by this baseline.

</details>

Save the destination, run **Check Connection**, and verify that it appears in the RFC MCP wizard. If it is missing, check the selected subaccount, Location ID, label, runtime support, and discovery permissions.

Select one readable test PO. For the later write stages, arrange approved company code, supplier, purchasing organization/group, material, plant, currency, unit, price, and future delivery date. Do not grant broad administrator roles just to pass the baseline.

## 2. Create the new MCP server with only the read tool

Follow SAP's [RFC MCP creation procedure](https://github.com/SAP-docs/btp-integration-suite/blob/main/docs/ISuite_Integrations_APIs/create-an-mcp-server-by-referring-to-an-rfc-based-backend-cbb8b78.md). The runtime is **Integration Cell**, not Edge Integration Cell.

### 2.1 Select RFC and the baseline destination

Open **Design -> Integrations and APIs**, select your integration package, and choose **Edit -> Artifacts -> Add -> MCP Server**.

![Add an MCP Server artifact to the integration package](images/09/baseline-add-mcp-server.png)

Select source type **RFC**.

![Select RFC as the MCP server source](images/09/baseline-select-rfc-source.png)

Select **`pm4-rfc-mcp`**, the configured-user destination from step 1. Do not select the principal-propagation destination yet.

![Select the configured-user destination rather than the SSO destination](images/09/baseline-select-configured-user-destination.png)

### 2.2 Select the read BAPI and create the artifact

Search for `BAPI_PO_GETDETAIL1`, select **only that function**, and continue. A broader search such as `BAPI_PO_GETDETAIL` also returns the older function without the trailing `1`; select the exact function shown below.

![Select BAPI_PO_GETDETAIL1 from the RFC search results](images/09/baseline-select-po-getdetail1.png)

Give the artifact a name and ID, for example **`BAPI_PO`**, and a unique MCP path, for example **`/mcp-rfc/BAPI_PO`**, matching the screenshots. If an ID is already in use, choose a unique ID/prefix rather than replacing an existing artifact. Select the **Integration Cell** runtime profile and its virtual host.

![MCP artifact name, ID, path, and Integration Cell runtime profile](images/09/baseline-mcp-artifact-details.png)

Create the artifact. In **MCP Configuration -> Source**, confirm the destination.

![New RFC MCP artifact using the configured-user destination before deployment](images/09/baseline-mcp-source.png)

In **Tools**, confirm there is exactly one tool, named `BAPI_PO_GETDETAIL1`, and inspect its generated `inputSchema`.

![The MCP server initially contains only the purchase-order detail tool](images/09/baseline-single-read-tool.png)

Inspect the **RFC receiver adapter** connection destination too. If the UI exposes it separately from Source, both must point to `pm4-rfc-mcp` for this baseline. Discovery settings alone are not proof of the deployed execution destination.

### 2.3 Set the policies and deploy

Configure OAuth authentication using the subaccount's **XSUAA** setup. This walkthrough uses XSUAA-issued user tokens; do not switch to External OAuth or weaken authorization to bypass a failed test.

![Authentication policy with OAuth enabled and External OAuth disabled](images/09/baseline-xsuaa-authentication-policy.png)

Set the Authorization policy's scope key to **`scope`** and scope to **`API.invoke`**, as in Part 8.

![Authorization policy requiring API.invoke in the scope claim](images/09/baseline-api-invoke-policy.png)

Save and deploy to **Integration Cell**. Wait for successful deployment and runtime readiness. Copy the **published MCP server URL** into `mcpUrl` and use it for every request below.

![Deploy the MCP artifact to Integration Cell](images/09/baseline-deploy-integration-cell.png)

Do not append `/BAPI_PO_GETDETAIL1` or a different BAPI name to this URL. A JSON-RPC `tools/call` request selects the tool; its name does not require a separate endpoint path.

Use a purchase-order name rather than naming the artifact/path after the read BAPI alone. This accommodates create and change later: **one artifact, one endpoint, multiple tools**.

**Capture during this run:** Source and receiver destination, the single read tool/schema, policies, deployed artifact name/version, and actual endpoint URL. Use that URL, rather than a guessed URL based on the example path.

## 3. Configure Bruno OAuth and verify the caller

The inbound OAuth setup does not change when you later replace the configured-user destination with principal propagation. It establishes **who calls the MCP endpoint**; step 6 establishes who executes in SAP.

<details>
<summary><strong>Set up IAS/Entra federation, the OAuth client, and invocation roles</strong></summary>

### Configure XSUAA sign-in through IAS and Entra ID

The caller authenticates to **XSUAA**, with sign-in brokered through **IAS -> Entra ID**. The access token sent to this MCP endpoint is XSUAA-issued, not an Entra token sent directly to SAP.

1. If IAS/Entra federation is not configured, provision an IAS tenant and register Entra as its corporate identity provider. [Part 3, steps 0-1](03-sap-ias.md#0-clean-slate-provision-ias-from-your-btp-subaccount) explains that initial federation. Use only its tenant/federation setup here: **do not create its separate IAS MCP OAuth client or copy its External OIDC gateway policy**. This chapter uses XSUAA.
2. Establish trust between the **BTP subaccount and IAS**. In **BTP cockpit -> Security -> Trust Configuration**, use **Establish Trust** for the IAS tenant according to SAP's account setup procedure. Make the custom identity provider available for user logon; enable shadow-user creation if that matches your account policy. Note the trust's origin key (example `sap.custom`).
3. In the IAS application for the BTP subaccount, configure Entra as the default corporate identity provider or use conditional authentication. Do not change a shared provider's default without checking its other applications.
4. In **IAS -> Identity Providers -> Corporate Identity Providers -> your Entra provider -> Trust**, set **OpenID Connect Configuration -> Scopes** to `openid`, `profile`, and `email`, then **Subject Name Identifier -> Email**. With Identity Federation disabled in the documented setup, application-level IAS subject settings alone did not change the forwarded subject.
5. In **Entra -> App registrations -> the application used by IAS -> Token configuration**, add the optional **ID token** claim `email` (and `upn` if needed). Add a **groups claim** using group object IDs. For least disclosure, choose **Groups assigned to the application** and assign the relevant group to the enterprise application; if your setup uses **Security groups**, check for group overage. Assign the test users to the intended security group.

See [Part 8, steps 7-8](08-business-partner-api-via-destination.md#step-7--check-the-ias-trust-in-the-subaccount) for the detailed screens and identity-claim settings. You do not need to build its OData artifact. Use the resulting user name/email for the SAP certificate mapping you configure in step 6.

![IAS corporate identity provider using OpenID Connect and an email subject identifier](images/09/oauth-ias-entra-subject.png)

*In the Entra corporate identity provider, check the OIDC scopes and Subject Name Identifier together; the example uses Email.*

#### Create the OAuth client for Bruno and Copilot Studio

For the reproducible lab pattern, create a **Process Integration Runtime** service instance in your subaccount's Cloud Foundry space:

| Field | Lab configuration |
|---|---|
| Service / Plan | Process Integration Runtime / `integration-flow` |
| Instance name | For example `bruno-api-artifact-user` |
| Roles | `API.invoke` |
| Grant types | **Authorization Code**; enable **Refresh Token** when needed for Copilot renewal |
| Redirect URIs | Exact Bruno callback, example `http://localhost:8080/callback`; add the generated Copilot redirect later |

![Process Integration Runtime client parameters with authorization code, refresh token, redirect URIs, and API.invoke](images/09/oauth-runtime-client-parameters.png)

*Register the exact callback used by your client. Preserve any existing redirect URIs needed by other clients.*

Create a ClientId/Secret **service key** and keep its contents private:

![Process Integration Runtime service-key OAuth fields with the secret fully redacted](images/09/oauth-bruno-authorization-code.png)

*Open the service instance's credentials to obtain the OAuth fields. The client secret is fully covered here; identifier middles and tenant-specific URL portions are also redacted.*

| Service-key value | Used for |
|---|---|
| `oauth.clientid` | Client ID |
| `oauth.clientsecret` | Client secret |
| `oauth.authorizationurl` | Full authorization URL; store as `authorizationUrl` |
| `oauth.tokenurl` | Full token URL; store as `tokenUrl` |
| `oauth.url` | Integration runtime URL in this service-key format; **not** the XSUAA authorization base |

These dotted names refer to fields inside the service key's `oauth` object. If your key exposes the OAuth fields at the top level, use the corresponding `clientid`, `clientsecret`, `authorizationurl`, and `tokenurl` values there. Prefer the explicit authorization/token endpoints: **do not append `/oauth/authorize` or `/oauth/token` to the runtime `url`**. If an older key omits an endpoint, obtain the confirmed XSUAA endpoint from your administrator rather than guessing it from the runtime host.

Do not use the Client Credentials grant for this per-user propagation test: it does not establish an end-user identity. Keep secrets in the client's private storage, not request bodies exported to Git.

This service-instance client reproduces the lab. For a maintained enterprise deployment, use your approved application/client lifecycle; [Part 8, step 10](08-business-partner-api-via-destination.md#step-10--create-oauth-client-credentials-process-integration-runtime) discusses SAP's Developer Hub recommendation for API clients. Using enterprise security features in this lab is not a claim that its demonstration credentials/certificates are a complete production operating model.

#### Grant invocation permission to users

1. In **BTP cockpit -> Security -> Role Collections**, create **`API_Invoke_Users`**.
2. Add the `APIInvoke` role/template from your Integration Suite application's identifier, for example `it-rt-<subdomain>!b37`. Use your tenant's actual application.
3. In the role collection's **User Groups** mapping, select the IAS trust and enter the Entra security group's **object ID**, not its display name.
4. Assign both cloud test users to that group in Entra. For an individual-user lab assignment instead, use the matching IAS identity-provider entry and intended user identifier.
5. Obtain fresh user tokens after changing group/role assignments. In the XSUAA claims, verify the expected group, `API_Invoke_Users`, and the application-qualified `.API.invoke` scope, as well as issuer/audience and the intended user.

See [Part 8, step 11](08-business-partner-api-via-destination.md#step-11--create-the-role-collection-and-assign-it) for the role-collection screens. Gateway authorization is distinct from SAP account/email mapping and purchasing permissions: all must succeed.

![Entra security group overview showing the group object ID](images/09/oauth-entra-group-object-id.png)

*Copy the group's object ID, not its display name.*

![BTP API_Invoke_Users role collection with APIInvoke and an IAS user-group mapping](images/09/oauth-btp-api-invoke-role-collection.png)

*Map that same object ID under the intended IAS identity provider, and include the APIInvoke role from your Integration Suite application.*

For the MCP artifact created in step 2, keep the default XSUAA authentication pattern and authorization scope key **`scope`**, scope **`API.invoke`**. Leave the client **Scope field empty for this lab client**, then verify what XSUAA actually issued. Earlier suggestions to request bare or fully qualified `API.invoke` caused `invalid_scope` here; do not use those failed experiments as required setup steps, and do not disable authorization to work around them.

</details>

Prepare these Bruno variables. Use private/local secret storage for credentials and tokens; do not export them.

| Variable / value to record | Purpose |
|---|---|
| `mcpUrl` | Full deployed URL of the server from step 2; retain it through the destination switch |
| `authorizationUrl`, `tokenUrl` | Full OAuth endpoints from the service key's `authorizationurl` and `tokenurl` fields, normally inside `oauth`; not its runtime `url` |
| `clientId`, `clientSecret` | Approved authorization-code OAuth client configured above; secret stays private |
| `readPo` | A known readable PO in your target client (example `400`), keeping leading zeros |
| `createdPo` | Initially unset; populate only from a confirmed create result |
| `mcpSessionId`, `mcpProtocolVersion` | Negotiated in step 4, kept separately for each user/session |
| Purchasing values | Approved values to replace every `YOUR_...` placeholder in step 7 |

In the new Bruno collection, use descriptive request names such as `01 Initialize`, `02 Initialized`, `03 List tools`, `04 Read`, `05 Create - MANUAL`, `06 Read created`, `07 Change - MANUAL`, and `08 Read changed`. Duplicate the read request for read-backs; do not run the collection unattended or include write requests in an automatic retry/runner sequence.

Use the identity setup and OAuth client configured above. [Part 8, step 12](08-business-partner-api-via-destination.md#step-12--test-from-bruno) describes the same Bruno sign-in pattern.

For each request, use **POST** to `{{mcpUrl}}`. Configure **Auth -> OAuth 2.0**:

| Field | Value |
|---|---|
| Grant Type | Authorization Code |
| Callback URL | Exact Bruno callback registered on the OAuth client, for example `http://localhost:8080/callback` |
| Authorization URL | `{{authorizationUrl}}` |
| Access Token URL | `{{tokenUrl}}` |
| Client ID / Client Secret | Client configured above; keep the secret private |
| Scope | **Leave empty for the XSUAA client configuration used in this walkthrough** |
| Add Credentials to | Request Body |

![Bruno authorization-code OAuth configuration with Scope left empty and the client secret masked](images/09/oauth-create-service-key.png)

Choose **Get Access Token**. If XSUAA presents an identity-provider chooser, select the configured **IAS tenant**, then continue through its Entra federation.

![XSUAA sign-in page offering the configured IAS tenant](images/09/oauth-xsuaa-select-ias.png)

Sign in through Entra with the intended test account and complete any required MFA.

![Microsoft sign-in for the intended test account](images/09/oauth-entra-sign-in.png)

Ensure Bruno sends the resulting access token as **one** `Authorization: Bearer ...` header. Avoid a manual Authorization header overriding the OAuth selection.

Inspect claims **locally**, without uploading the token to a decoder website. Confirm the intended user, issuer, expiry, audience for the Integration Suite application, the assigned role collection, and a scope ending in `.API.invoke`. XSUAA uses an application-qualified value, for example `it-rt-<subdomain>!b37.API.invoke`.

![Locally decoded XSUAA token claims in Bruno](images/09/oauth-bruno-decoded-claims.png)

*Check the user identity, authorization-code grant, role collection, and qualified API.invoke scope. These inbound claims do not yet prove which SAP account executes the RFC.*

**Do not change the policy to that full tenant-qualified string just because it appears in the token.** Keep the policy scope `API.invoke`. With the client configuration used here, explicitly requesting bare or qualified `API.invoke` can produce `invalid_scope`; leave Scope empty and verify the issued claims. This is not a universal rule for every XSUAA client.

If a user receives `403` and the token lacks the scope/role collection, assign the Entra group mapped to `API_Invoke_Users` and obtain a fresh token. That grants gateway access; SAP user mapping is still required separately.

**When switching users:** obtain a token for the other account and verify its claims. Use an account chooser or a separate browser sign-in session if the login silently selects the old account. Remove old MCP session headers and initialize a separate MCP session. Do not clear unrelated cookies, reuse one user's MCP session for another, or assume a new JSON-RPC ID changes the signed-in user.

## 4. Initialize a fresh MCP session

Use these headers on the POST requests:

```http
Content-Type: application/json
Accept: application/json, text/event-stream
```

The OAuth configuration supplies Authorization. Do not copy tokens or session identifiers into the tutorial.

Send `initialize`, initially **without** an old `Mcp-Session-Id`:

```json
{
  "jsonrpc": "2.0",
  "id": 1,
  "method": "initialize",
  "params": {
    "protocolVersion": "2025-03-26",
    "capabilities": {},
    "clientInfo": {
      "name": "bruno-po-rfc",
      "version": "1.0.0"
    }
  }
}
```

Check `result.protocolVersion`. Use a version supported by the server; do not continue with a rejected negotiation. Record the negotiated value as `mcpProtocolVersion`. If the initialization response returns an **`Mcp-Session-Id` HTTP header**, save its value and send it on all subsequent requests in that session. If none is returned, omit the header entirely; do not invent one or send an empty value. For subsequent requests also send `MCP-Protocol-Version` with the negotiated value when required by the deployed protocol version.

Then POST the initialized notification to the same URL with the same bearer and negotiated headers:

```json
{
  "jsonrpc": "2.0",
  "method": "notifications/initialized"
}
```

An accepted notification normally returns **202 with no JSON-RPC response body**. It has no request ID. For an expired/invalid MCP session, reinitialize without the old session ID; do not blindly retry a write.

Bruno can receive JSON directly or an SSE-framed response containing the JSON-RPC result. Allowing `text/event-stream` here does not mean configuring Copilot Studio's deprecated standalone HTTP+SSE transport; the server uses **Streamable HTTP**.

**Important:** a new MCP session does not reset runtime RFC connection pools and is not an SAP LUW/transaction boundary.

## 5. Discover and read in Bruno

### 5.1 List tools

```json
{
  "jsonrpc": "2.0",
  "id": 2,
  "method": "tools/list"
}
```

Confirm the new server returns **only `BAPI_PO_GETDETAIL1`**. If the result has `nextCursor`, follow it using `params.cursor` and inspect all pages. Check the generated input schema rather than assuming an older artifact's schema applies. Keep the exact tool names used below; if you deliberately rename them, change the request bodies accordingly.

![Bruno tools/list response containing the purchase-order detail tool and schema](images/09/baseline-bruno-tools-list.png)

*This response confirms tool discovery, not execution of a purchase-order BAPI.*

### 5.2 Read a known PO

Replace `readPo` with a known PO in the selected client. In Bruno, the variable remains a string so leading zeros are preserved.

```json
{
  "jsonrpc": "2.0",
  "id": 3,
  "method": "tools/call",
  "params": {
    "name": "BAPI_PO_GETDETAIL1",
    "arguments": {
      "import": {
        "PURCHASEORDER": "{{readPo}}",
        "ACCOUNT_ASSIGNMENT": "X",
        "DELIVERY_ADDRESS": "X",
        "HEADER_TEXT": "X",
        "ITEM_TEXT": "X"
      }
    }
  }
}
```

`PURCHASEORDER` identifies the PO; the flags request additional detail. Match the exact generated schema for your server, including types and any required groups; do not add `changing` or `tables` objects unless the schema requires them.

![Bruno tools/call request for BAPI_PO_GETDETAIL1 and the beginning of its response](images/09/baseline-bruno-read-po.png)

*The example calls the detail BAPI for a known PO. The visible HTTP 200 and header are not sufficient on their own: inspect the full result using the checks below.*

Check all three layers of outcome:

| Layer | What must be checked |
|---|---|
| HTTP | Authentication/authorization and transport status; **200 alone is insufficient** |
| JSON-RPC / MCP | No JSON-RPC `error`; `result.isError` must not be `true`; inspect the tool content, including JSON embedded in text |
| BAPI | Inspect `RETURN` messages: `E`, `A`, or `X` are failures; evaluate warnings and the actual returned data |

Open `/nME23N` in **the same SAP client**, display the same PO, and compare the item number, quantity, unit, and relevant header fields. `CREATED_BY` in a PO header identifies the document's creator, **not necessarily the current RFC caller**.

**Capture:** `tools/list`, the read request/result, and the same PO in `ME23N`. Record the artifact revision, user, UTC time, and any returned correlation ID, without including tokens.

### 5.3 Compare the MCP caller with the baseline SAP user

Open **Cloud Connector -> your subaccount -> Monitor (Cloud to On-Premises) -> Most Recent Requests**. Correlate the actual **`BAPI_PO_GETDETAIL1`** call by timestamp and the baseline virtual host. With the configured-user destination, its SAP execution account should be the fixed account from step 1, not necessarily the cloud account that signed in through Entra.

Do not use a `tools/list` or metadata row as proof of the business caller. Tool discovery can use technical credentials; a successful PO `tools/call` and its correlated business RFC row are the meaningful comparison.

![Cloud Connector baseline monitor showing the PO detail BAPI executed as the configured SAP user](images/09/baseline-monitor-fixed-sap-user.png)

*The baseline example shows BAPI_PO_GETDETAIL1 executing as HOBRUCHE, the configured account, despite the different cloud sign-in identity. This is the fixed-user behavior that step 6 replaces.*

**Baseline gate:** one read tool, a successful PO read matching `ME23N`, and the expected fixed SAP account. This proves the configured-user path, **not end-user SSO**. Keep the toolset read-only and continue by changing the destination of this same server.

## 6. Switch to principal propagation and prove per-user SSO

Now replace fixed-account execution with the signed-in user's SAP identity. Keep the artifact, tool name, OAuth client, policy, and **`mcpUrl`**; create a **separate** SNC mapping/destination rather than overwriting the baseline or unrelated HTTP connections.

Complete the following setup sections in order if this is your first RFC SSO configuration. The commands retain the captured Linux CryptoLib/PSE examples; follow the linked SAP procedures for your backend release and operating system. Reuse an equivalent working setup without regenerating its PSE or restarting shared services just to repeat the tutorial.

<details>
<summary><strong>Configure backend SNC, CryptoLib, SECUDIR, and the connector PSE</strong></summary>

### Distinguish the three identities

Identify the ABAP backend's SNC name and choose a distinct SNC system identity for Cloud Connector. Keep both separate from the propagated end-user certificate:

| Identity | Example value | Purpose |
|---|---|---|
| ABAP backend SNC partner | `p:CN=HE4, O=Kerberos` | SNC identity of PM4's application server |
| Cloud Connector system SNC identity | `p:CN=SCC-PM4-RFC` | Trusted external system establishing the SNC connection |
| Propagated end user | `CN=Walldorf@tws22.onmicrosoft.com` | Short-lived identity mapped to SAP user `WALLDORF` |

#### Create the end-user certificate issuer and subject pattern

1. In **Cloud Connector -> Configuration -> On-Premises -> Principal Propagation**, open **CA Certificate**. If an appropriate issuer is already configured, inspect and reuse it; replacing it can break other integrations.
2. For a new **lab-only** issuer, choose **Create and import a self-signed certificate** and enter a distinct subject, for example `CN=Cloud Connector PM4 Principal Propagation CA`. Save and inspect its subject, issuer, and validity. For an organizational CA, use the CSR or PKCS#12 import procedure instead. SAP requires an RSA CA certificate with `keyCertSign`; follow [Configure a CA Certificate](https://github.com/SAP-docs/btp-connectivity/blob/main/docs/1-connectivity-documentation/configure-a-ca-certificate-d0c4d56.md).
3. In **Principal Propagation -> Subject Pattern Rules**, create or edit the applicable rule and set subject attribute **CN** to `${name}`. Save it. On a shared connector, scope/order the rule appropriately instead of changing every application's fallback.
4. For the email-based mapping below, confirm that `${name}` resolves to the intended user's email. For business tokens it selects `user_name` before `email`, so a populated email claim alone is not enough if `user_name` still contains an opaque subject. Use the claims configured in step 3 and verify the resulting token.
5. Keep certificate validity/expiration tolerance within your organization's policy. Only use identity attributes controlled by your identity administrators, not self-editable user fields. See [Configure Subject Patterns](https://github.com/SAP-docs/btp-connectivity/blob/main/docs/1-connectivity-documentation/configure-subject-patterns-58803a2.md). Generate sample leaf certificates from this rule in the certificate-to-user mapping section below.

This end-user issuer is separate from the SNC PSE you create below. Never map `CN=SCC-PM4-RFC` to a business user. `O=Kerberos` is simply part of the example backend certificate's subject; it does not require setting up Kerberos for this exercise.

If you have configured HTTP principal propagation, you can reuse compatible issuer/subject-pattern and user-mapping settings. **HTTP principal propagation does not automatically configure RFC SNC.** Follow the RFC-specific trust procedure linked below rather than copying the HTTP reverse-proxy/ICM settings from Part 4.

### Configure backend SNC and export its public certificate

Have Basis configure the ABAP system for SNC using SAP's [Configure Identity Propagation for RFC](https://github.com/SAP-docs/btp-connectivity/blob/main/docs/1-connectivity-documentation/configure-identity-propagation-for-rfc-33a2f37.md) and the release-specific instructions it links. Both ends must use compatible SNC implementations.

Identify the target client, application-server host, instance number, and SNC partner name. For orientation, the example backend is PM4, client `400`, instance `01`, host `sapides1db`, with these profile settings:

```text
snc/enable=1
snc/extid_login_rfc=1
snc/gssapi_lib=$(SAPCRYPTOLIB)
snc/identity/as=p:CN=HE4, O=Kerberos
```

Confirm the **effective RZ11 values**, not just the RZ10 profile entries. Use your actual library and identity, and schedule any required activation/restart with Basis.

In `/nSTRUST`, select **SNC SAPCryptolib**, inspect the backend's own certificate, and export its **public certificate**, for example as `he4-pm4-snc.cer`. Import it into the connector PSE in the next section. Never export/share the backend's private PSE.

![STRUST SNC SAPCryptolib own certificate showing the backend subject](images/09/02-strust-backend-snc-certificate.png)

*The backend's own certificate has subject `CN=HE4, O=Kerberos`. Use the corresponding `p:CN=HE4, O=Kerberos` as the mapping's SNC partner name, not the connector's identity.*

### Prepare CryptoLib, SECUDIR, and the connector PSE

Use SAP's [Initial Configuration (RFC)](https://github.com/SAP-docs/btp-connectivity/blob/main/docs/1-connectivity-documentation/initial-configuration-rfc-f09eefe.md) and Linux [Extending the Daemon](https://github.com/SAP-docs/btp-connectivity/blob/main/docs/1-connectivity-documentation/installation-on-linux-os-f069840.md) as the authoritative procedures. The commands below use the captured example paths and service account. Run privileged commands only as an authorized host administrator; substitute your own values before executing them.

#### Download and inspect CommonCryptoLib

Download **SAPCRYPTOLIB / CommonCryptoLib** for the Cloud Connector host's operating system and CPU architecture from [SAP Software Downloads](https://support.sap.com/en/my-support/software-downloads.html). Keep its companion libraries together. Do not copy an ABAP backend's private PSE or modify its crypto installation.

Extract the downloaded package into a dedicated directory. If supplied as a SAR archive, use SAPCAR, for example:

```bash
mkdir -p /home/pm4adm/crypto
cd /home/pm4adm/crypto
SAPCAR -xvf /path/to/your-downloaded-SAPCRYPTOLIB.SAR
```

Replace the archive filename with the actual download; SAPCAR must be installed and on PATH, or invoked with its full path. The example directory is a lab location. Prefer an administrator-controlled software directory for a maintained installation, readable/executable but not writable by the service account.

Inspect the extracted files and the host architecture:

```bash
uname -m
ls -l /home/pm4adm/crypto
file /home/pm4adm/crypto/sapgenpse \
  /home/pm4adm/crypto/libsapcrypto.so \
  /home/pm4adm/crypto/libslcryptokernel.so
systemctl status scc_daemon --no-pager
ps -eo user,pid,args | grep '[c]om.sap.scc'
id sccadmin
```

The captured package was Linux x86-64, CommonCryptoLib `8.6.6.1`, patch `8606`; both shared libraries were present. Use the manifest supplied with your package to identify its version. Architecture/file presence checks do not establish SAP-supported compatibility or a successful SNC handshake.

Identify the **actual operating-system user of the Cloud Connector Java process**; the example is `sccadmin`, group `sccgroup`. Do not assume it is the SAP application account or the root user running the setup shell. Ensure the service account can traverse the parent directories and read/load the library files.

Copy the **SAP-supplied** helper scripts from the Cloud Connector installation directory beside the extracted library tools. Do not invent replacements for the helpers:

```bash
cp -i /opt/sap/scc/snc_create_pse.sh /home/pm4adm/crypto/
cp -i /opt/sap/scc/snc_import_ca_response.sh /home/pm4adm/crypto/
ls -l /home/pm4adm/crypto/snc_create_pse.sh \
  /home/pm4adm/crypto/snc_import_ca_response.sh
```

#### Create a private SECUDIR

In the authorized administrator shell:

```bash
install -d -o sccadmin -g sccgroup -m 700 /opt/sap/scc/sec-rfc
export SECUDIR=/opt/sap/scc/sec-rfc
ls -ld "$SECUDIR"
ls -la "$SECUDIR"
```

**Stop if this directory already contains an in-use `scc.pse` or `cred_v2`.** Reuse the configured identity or agree a migration with the service owner; this is not a reset procedure. A different SECUDIR can also replace the identity used by other RFC SNC connections.

Copy only the backend's **public certificate** exported above:

```bash
cp -i /path/to/exported/he4-pm4-snc.cer "$SECUDIR/he4-pm4-snc.cer"
ls -l "$SECUDIR/he4-pm4-snc.cer"
```

#### Set SECUDIR for the service, not just the shell

Inspect or create the optional daemon extension:

```bash
vi /opt/sap/scc/scc_daemon_extension.sh
```

Preserve any existing initialization commands. Add or update the SECUDIR export to the intended path; the file must **not** contain a shebang:

```bash
export SECUDIR=/opt/sap/scc/sec-rfc
```

Protect and inspect the file, then activate the extension using SAP's daemon reinstall procedure during a maintenance window:

```bash
chown root:root /opt/sap/scc/scc_daemon_extension.sh
chmod 644 /opt/sap/scc/scc_daemon_extension.sh
cat /opt/sap/scc/scc_daemon_extension.sh
export JAVA_HOME=/usr/lib/jvm/sapmachine-21-jdk
/opt/sap/scc/daemon.sh reinstallSystemd
systemctl status scc_daemon --no-pager
```

`JAVA_HOME` must match the JVM used by **your** connector. For a non-systemd installation use SAP's corresponding `daemon.sh reinstall` procedure. The expected reinstall output includes **Including custom scc_daemon extension**.

Reinstalling the daemon does not necessarily restart its current Java process; a still-running process with an old start time is not proof that the new environment is active. The restart after PSE preparation below completes this setup.

#### Generate the PSE interactively

With Cloud Connector running, invoke the helper from the crypto directory using the same SECUDIR:

```bash
export SECUDIR=/opt/sap/scc/sec-rfc
cd /home/pm4adm/crypto
umask 077
./snc_create_pse.sh
```

Check its detected SECUDIR and service user **before continuing**:

| Interactive prompt / output | Example answer / expected check |
|---|---|
| Detected SECUDIR | `/opt/sap/scc/sec-rfc` |
| Cloud Connector operating-system account | `sccadmin` |
| Own certificate name | `CN=SCC-PM4-RFC` |
| PSE password | Strong private passphrase; never include it in evidence |
| Partner certificate filename in SECUDIR | `he4-pm4-snc.cer` |
| Import CA response now? | `n` for this self-signed lab route only |

For an organizational CA, follow the helper's CSR/CA-response procedure and supply the required chain; do not choose a self-signed identity as a production default. SAP also supplies `snc_import_ca_response.sh` for importing a CA response later.

Selected output from the completed setup session:

```text
Using defined SECUDIR /opt/sap/scc/sec-rfc from /usr/local/sbin/rcscc_daemon.
Cloud Connector is running with user sccadmin
PSE creation finished.
creating credentials for secondary user "sccadmin" ...
Added SSO-credentials for PSE "/opt/sap/scc/sec-rfc/scc.pse"
Export finished.
PKList updated (1 entries total, 1 newly added)
Completed.
```

Inspect the generated files, then restrict the private PSE and credential store to the service account:

```bash
ls -l /opt/sap/scc/sec-rfc
chown sccadmin:sccgroup /opt/sap/scc/sec-rfc/scc.pse \
  /opt/sap/scc/sec-rfc/cred_v2
chmod 600 /opt/sap/scc/sec-rfc/scc.pse \
  /opt/sap/scc/sec-rfc/cred_v2
```

| File | Purpose / handling |
|---|---|
| `scc.pse` | Connector SNC identity, including private key; never share |
| `cred_v2` | Service-account credential store; never share |
| `scc.crt` | Public connector certificate to import into backend STRUST |
| `sccCertificateRequest.p10` | CSR for CA issuance, if used |
| `he4-pm4-snc.cer` | Backend public certificate imported into the connector PSE |

Verify credential access under the **actual service account**, not only root:

```bash
sudo -u sccadmin env \
  SECUDIR=/opt/sap/scc/sec-rfc \
  LD_LIBRARY_PATH=/home/pm4adm/crypto \
  /home/pm4adm/crypto/sapgenpse get_my_name \
  -p /opt/sap/scc/sec-rfc/scc.pse
```

Expected output includes:

```text
SSO for USER "sccadmin"
Subject : CN=SCC-PM4-RFC
```

This check succeeded without entering a PIN in the setup session. Root-side export/import messages saying **No SSO credentials found** did not invalidate that service-account result: the credentials had been created for `sccadmin`. Investigate errors under the actual service account rather than recreating the PSE blindly.

#### Restart and save the connector SNC settings

During the agreed maintenance window:

```bash
systemctl restart scc_daemon
systemctl status scc_daemon --no-pager
```

Verify an active service with a new start time. **The restart interrupts existing connector traffic, including other integrations.** No restart is required merely to repeat later Bruno tests.

In **Cloud Connector -> Configuration -> On-Premises -> SNC**, enter your library path and connector identity, select the desired protection, and save. Check the displayed SECUDIR:

| Field | Example value |
|---|---|
| Library | `/home/pm4adm/crypto/libsapcrypto.so` |
| SECUDIR | `/opt/sap/scc/sec-rfc` |
| My Name | `p:CN=SCC-PM4-RFC` |
| Quality of Protection | Maximum Protection |

![Cloud Connector SNC identity and end-user subject pattern](images/09/08-cloud-connector-snc-saved.png)

*The SNC section identifies the connector as `p:CN=SCC-PM4-RFC`. The separate Principal Propagation section uses `CN=${name}` for end-user subjects; do not interchange these identities.*

Local credential access proves neither mutual backend trust nor an end-user SAP logon; complete the next steps. Monitor expiry of the SNC PSE certificate separately, renew it before expiration, and protect the private files and passphrase according to organizational policy.

</details>

<details>
<summary><strong>Configure STRUST/SNC0 trust and certificate-to-user mapping</strong></summary>

### Trust the connector and configure end-user mapping

In `/nSTRUST`, import the connector's **public** `scc.crt` into the backend's **SNC SAPCryptolib certificate list**. Preserve the backend's own certificate; do not replace it with the connector certificate. Add the certificate to the list and **save**.

![Connector public certificate added to the backend SNC certificate list](images/09/03-strust-connector-certificate-added.png)

*The certificate list contains `CN=SCC-PM4-RFC`, while the backend's Own Certificate remains `CN=HE4, O=Kerberos`. Complete the import and save in your own system.*

In `/nSNC0`, create a system entry with an arbitrary system ID (example `SCC`) and the **connector's** SNC name (example **`p:CN=SCC-PM4-RFC`**). Save it, open Details, enable **Entry for RFC activated** and **Entry for certificate activated**, and save again. Leave unrelated ACL entries intact.

![SNC0 system ACL overview containing the SCC connector identity](images/09/sso-snc0-system-overview.png)

*Select the SCC entry and open Details to check the certificate flag. The overview's CPIC column is a different setting, not the certificate flag.*

![Saved SNC0 entry trusting the Cloud Connector SNC system identity](images/09/05-snc0-saved-details.png)

This trusts the connector to present user certificates; it does not assign all callers to one SAP user. Follow SAP's [RFC identity-propagation procedure](https://github.com/SAP-docs/btp-connectivity/blob/main/docs/1-connectivity-documentation/configure-identity-propagation-for-rfc-33a2f37.md).

For email-based user mapping:

1. In the **target SAP client** (example `400`), have Basis enable rule-based certificate mapping with effective `login/certificate_mapping_rulebased=1`. Apply it using your release's supported activation procedure; arrange a restart if required.
2. In `/nSU01`, create or maintain the intended SAP users and assign the email addresses to be looked up. Give each the required RFC and purchasing permissions, not broad administrator roles.
3. In `/nCERTRULE`, import a **sample end-user certificate** generated from Cloud Connector's `CN=${name}` subject pattern. Supply the intended user's email when generating it. Do not import the connector's CA or SNC system certificate as if it were the end user.
4. Create or reuse a rule restricted to your **actual principal-propagation issuer** (example `CN=Cloud Connector PM4 Principal Propagation CA`), extract subject attribute `CN`, and select **Logon With E-Mail**. Save and test it using SAP's [Rule-Based Mapping of Certificates](https://github.com/SAP-docs/btp-connectivity/blob/main/docs/1-connectivity-documentation/rule-based-mapping-of-certificates-4f8540f.md) procedure.
5. Confirm the result resolves to the intended SAP account. If the rule matches but reports **Mapped email does not exist**, correct/create the user/email in this client; do not create a duplicate rule to work around a missing user.
6. Repeat for the second user and confirm it resolves to a **different** intended SAP account.

![CERTRULE example resolving the sample email to WALLDORF in client 400](images/09/certrule-walldorf-mapping-success.png)

In the example, creating `WALLDORF` and assigning `walldorf@tws22.onmicrosoft.com` made the existing rule resolve `CN=Walldorf@tws22.onmicrosoft.com` correctly. Do not map the connector identity or a second cloud user to `HOBRUCHE` just to make a test succeed.

If your environment uses explicit DN mappings instead, use `/nEXTID_DN` according to SAP's RFC procedure rather than introducing a second mechanism unnecessarily. A sample tests its supplied subject, not the live token or forwarded certificate; the live tests at the end of step 6 verify actual execution identity.

</details>

<details>
<summary><strong>Create the RFC SNC mapping, restricted allowlist, and SSO destination</strong></summary>

### Create the RFC SNC mapping and function allowlist

In Cloud Connector, select the Integration Suite subaccount and open **Cloud To On-Premises -> Access Control -> Add System Mapping**. Select **ABAP System**, **RFC SNC**, and a direct application-server connection for this example. Enter the backend host/instance, a virtual host alias/instance, **X.509 Certificate** as principal type, and the **backend's** SNC partner identity.

| Field | Example value |
|---|---|
| Backend type / connection | ABAP System / direct application server |
| Protocol / principal type | **RFC SNC / X.509 Certificate** |
| Internal host / instance | `sapides1db` / `01` |
| Internal secure gateway shown in summary | `sapides1db:sapgw01s` |
| Virtual host / instance | `pm4-rfc-sso` / `01` |
| Virtual address shown in summary | `pm4-rfc-sso:sapgw01` |
| SNC partner name | **Backend** identity `p:CN=HE4, O=Kerberos` |
| System ID / Location ID | `PM4` / `PM4-Sydney` |

![Cloud Connector RFC mapping with Use SNC enabled, an X.509 principal, and the backend partner name](images/09/13-mapping-summary.png)

*In the edit dialog, Protocol reads RFC and **Use SNC** is checked; the mapping list identifies the resulting protocol as RFC SNC. The internal secure gateway is `sapgw01s`, while the virtual port remains `sapgw01`.*

Finish and save the mapping, then run its availability check. Resolve networking/SNC errors before proceeding, and preserve any separate HTTP or technical-user mappings.

The virtual alias need not resolve in DNS. The backend SNC gateway for instance `01` normally uses service `sapgw01s` (port `4801`), not plain RFC `sapgw01` (port `3301`). Confirm the actual backend services/network configuration with Basis rather than changing the virtual system number.

Under **Resources** for the mapping, add and activate these **Exact Name** entries. Do not enable a broad `*` prefix:

| Backend functions | Why allowed |
|---|---|
| `RFC_FUNCTION_SEARCH`, `SWO_QUERY_API_METHODS`, `RFC_METADATA_GET`, `RFC_GET_STRUCTURE_DEFINITION` | RFC discovery and metadata required by SAP's RFC MCP procedure |
| `BAPI_TRANSACTION_COMMIT`, `BAPI_TRANSACTION_ROLLBACK` | Backend BAPI transaction support required by that procedure |
| `BAPI_PO_GETDETAIL1`, `BAPI_PO_CREATE1`, `BAPI_PO_CHANGE` | The three intended business operations |
| `STFC_CONNECTION` | Optional connection diagnostic shown in the screenshot; not required as a tool in this server |

![Exact purchase-order and infrastructure RFC allowlist with wildcard disabled](images/09/20-mapping-purchase-order-allowlist.png)

*The wildcard row is disabled; the intended BAPIs and supporting functions use Exact Name entries. The list is scrollable, so verify every required entry rather than only the visible rows.*

Save and verify the required entries are active. Allowing all three business BAPIs now lets you add tools incrementally without repeating connector changes. Backend resource availability does **not** automatically publish a function as an MCP tool. See [Configure Access Control (RFC)](https://github.com/SAP-docs/btp-connectivity/blob/main/docs/1-connectivity-documentation/configure-access-control-rfc-ca58689.md).

### Create the BTP RFC destination

In the Integration Suite subaccount, open **Connectivity -> Destinations -> Create**. Name the destination **`PM4_RFC_SSO`**, or use your own name consistently. Configure it against the **virtual RFC SNC mapping above**, not the baseline or backend's physical address:

| Setting | Example value / instruction |
|---|---|
| Name | `PM4_RFC_SSO` |
| Type / Proxy Type | `RFC` / `OnPremise` |
| Authentication | **PrincipalPropagation** |
| `jco.client.ashost` | `pm4-rfc-sso` |
| `jco.client.sysnr` | `01` |
| `jco.client.client` | `400` |
| Language | EN |
| Location ID | `PM4-Sydney` |
| Label | Add `IntegrationCell.Include` with value `true` in the **Labels** section |
| Repository Configuration Type | **Repository Basic Credentials** |
| Repository User / Password | Enter an approved metadata user's credentials privately; the example environment uses `hobruche` |
| Fixed business execution credentials | Do not configure a shared business user/password; use the propagated user |

![PM4_RFC_SSO destination using PrincipalPropagation and the virtual RFC SNC host](images/09/sso-rfc-destination.png)

*The destination retains RFC/OnPremise connectivity but uses PrincipalPropagation, virtual host `pm4-rfc-sso`, system number `01`, and client `400`.*

![Separate Repository Basic Credentials configuration for RFC metadata](images/09/sso-repository-credentials.png)

*Repository Basic Credentials supply the metadata user, with its password hidden. They are separate from the propagated business execution identity.*

Save and run **Check Connection**. Verify that this new destination is available in the existing MCP server's destination selection before switching it below.

![Saved PM4_RFC_SSO destination and successful backend reachability check](images/09/19-destination-backend-reachable.png)

The label enables Integration Cell discovery. Do not add `IntegrationCell.Provides=mcp`: that describes a destination to an existing remote MCP server, not this RFC backend destination.

Repository credentials retrieve metadata separately from the end-user business connection; do not copy them into business logon fields. Restrict the metadata user's permissions according to SAP's [Repository Configuration](https://github.com/SAP-docs/btp-connectivity/blob/main/docs/1-connectivity-documentation/repository-configuration-4c4b83b.md) guidance.

**Check Connection** confirms backend reachability, not the caller's mapped SAP account or purchasing authorization. Tool discovery also does not prove end-user execution. Verify both users' business RFC calls in step 6.

</details>

<details>
<summary><strong>Synchronize cloud identity trust and check SSO readiness</strong></summary>

#### Trust the forwarded identity in Cloud Connector

After establishing/changing the subaccount trust:

1. Select the Integration Suite **subaccount** in Cloud Connector.
2. Open **Cloud To On-Premises -> Principal Propagation -> Trust Configuration** and choose **Synchronize**.
3. Inspect the synchronized entries and mark the required identity provider/application **Trusted** for this scenario. Do not trust every entry or remove trust used by other integrations.
4. Save and resynchronize after cloud-side trust/signing-key changes. Consider automatic synchronization with the security owner, especially when automatic signing-key rotation is enabled.

This is trust in the **cloud identity/token issuer**, not the backend's SNC certificate or the connector's local user-certificate CA. A connected tunnel alone does not establish it. Follow SAP's [Set Up Trust](https://github.com/SAP-docs/btp-connectivity/blob/main/docs/1-connectivity-documentation/set-up-trust-a4ee70f.md).

### Check readiness and prepare test data

| Check | Expected result before proceeding |
|---|---|
| Cloud Connector tunnel | Connected to the Integration Suite subaccount |
| Cloud identity trust | Required identity provider/application synchronized and trusted for principal propagation |
| Local SNC identity | `sapgenpse get_my_name` works as the connector service account |
| Trust and RFC mapping | STRUST/SNC0 saved; RFC SNC / X.509 mapping reachable |
| Function allowlist | Required exact-name infrastructure and PO functions active; no active wildcard |
| Destination | RFC/OnPremise/PrincipalPropagation, matching virtual address/client/Location ID, label saved |
| Two user mappings | Sample certificates resolve to two distinct intended SAP accounts |
| Inbound permission | Both users receive `API_Invoke_Users` and the qualified scope at fresh sign-in |

Arrange SAP GUI display access to the **same client** for independent checks. Select a readable PO and approved company code, supplier, purchasing organization/group, material, plant, currency, unit, price, and future delivery date for the create test. Do not copy production documents or grant broad permissions just to bypass errors.

The live SSO/authorization checks follow the destination switch below; this table does not replace them.

</details>

### 6.1 Change the destination and redeploy the same artifact

1. In the existing MCP artifact, open **MCP Configuration -> Source -> Destination** and select **`PM4_RFC_SSO`** instead of `pm4-rfc-mcp`.
2. Inspect the **RFC receiver adapter** destination too if exposed separately. Both discovery and business execution must use the intended new configuration.
3. Save and deploy the **same artifact**. Wait for successful deployment and runtime readiness. Keep the endpoint URL unchanged.
4. Verify the intended cloud account's token, initialize a separate/fresh MCP session as needed, and rerun `tools/list`. It should still return just the read tool.
5. Repeat the exact PO **`tools/call` from step 5.2**, then correlate that business RFC's identity. Do not compare an old metadata request with a new business call.

![Change the existing BAPI_PO artifact destination to PM4_RFC_SSO](images/09/sso-change-mcp-destination.png)

*Select the PrincipalPropagation destination, confirm the change, then save and redeploy. Keep the existing artifact and MCP URL.*

**Do not treat waiting as an identity fix.** Tool discovery and business execution can use different credentials, so compare the same business BAPI before and after the switch. If your business call still uses the fixed account, inspect the deployed Source/receiver destinations, token, session, and correlated logs. Do not repeatedly retry writes, weaken authorization, or assume caching, a restart, or a cache flush explains or resolves the issue without evidence.

### 6.2 Verify two distinct users before enabling writes

In Cloud Connector select the subaccount and open **Monitor (Cloud to On-Premises) -> Most Recent Requests**. Find the call by its time and your configured virtual host (example `pm4-rfc-sso:sapgw01`).

1. Run the read as the first cloud account and record the `BAPI_PO_GETDETAIL1` user.
2. Sign in as the second cloud account, verify its bearer identity, initialize its own MCP session, and repeat the same read.
3. Alternate between the two separate user/session contexts for several reads. Each business RFC must show the expected distinct SAP user. Record each call's time and result; correlate runtime/backend logs if the connector view cannot distinguish concurrent traffic.

For example, the business RFC requests should show the mapped user as follows:

![Example live business RFC requests as WALLDORF](images/09/second-user-monitor-walldorf-success.png)

*Example: `BAPI_PO_GETDETAIL1` and `BAPI_TRANSACTION_COMMIT` show `WALLDORF`. Correlate your own request times and bearer identities with the business RFC rows; an image containing both user names is not by itself a complete user-isolation test.*

Separate repository credentials may account for metadata activity under a technical account. They do **not** justify a business `BAPI_PO_GETDETAIL1` executing as the wrong user.

**Stop before writes if identities alternate unexpectedly.** Correlate the actual bearer identity, MCP session, deployed receiver destination, and business RFC user. Do not assume cookies, configuration synchronization, or connection pooling is the cause without evidence. A single correct call does not establish consistent user isolation.

**Read-stage gate:** one tool on the new server, readable data matching SAP, and repeated calls showing the correct SAP user for both cloud identities.

## 7. Add create to the same server and test in Bruno

In the **same artifact**, open **MCP Configuration -> Tools -> Add**, search for `BAPI_PO_CREATE1`, and add it. This function is included in the SNC allowlist configured in step 6; no further connector or destination changes are needed. Ensure the executing user has approved create authorization.

If RFC discovery fails, inspect the repository credentials, metadata permissions, allowlist, and selected destination. Do not assume caching is the cause without supporting evidence. Metadata lookup uses repository credentials; it is not supposed to wait for a business user's principal propagation to become available.

Save and redeploy. Wait for readiness, then initialize again if the server invalidated the session. Use the **same `mcpUrl`**, rerun `tools/list`, and confirm exactly the read and create tools. Inspect the create schema, especially `import.POHEADER`, `import.POHEADERX`, and the item/schedule tables.

### 7.1 Create one approved test PO

Use the following example request. **Replace every `YOUR_...` value before sending.** Confirm the schema's numeric types: this example uses numeric strings. Use your generated schema if it requires numbers instead.

Use the material's valid order unit and a future date in the format accepted by your backend. A technical unit such as `ST` may display as `PC` in SAP GUI; verify the configured unit rather than assuming the labels are interchangeable. Check required partner, account-assignment, tax, or other fields with your purchasing team.

```json
{
  "jsonrpc": "2.0",
  "id": 5,
  "method": "tools/call",
  "params": {
    "name": "BAPI_PO_CREATE1",
    "arguments": {
      "import": {
        "POHEADER": {
          "COMP_CODE": "YOUR_COMPANY_CODE",
          "DOC_TYPE": "NB",
          "VENDOR": "YOUR_VENDOR",
          "PURCH_ORG": "YOUR_PURCH_ORG",
          "PURCH_GROUP": "YOUR_PURCH_GROUP",
          "CURRENCY": "YOUR_CURRENCY"
        },
        "POHEADERX": {
          "COMP_CODE": "X",
          "DOC_TYPE": "X",
          "VENDOR": "X",
          "PURCH_ORG": "X",
          "PURCH_GROUP": "X",
          "CURRENCY": "X"
        }
      },
      "tables": {
        "POITEM": [
          {
            "PO_ITEM": "00010",
            "MATERIAL": "YOUR_MATERIAL",
            "PLANT": "YOUR_PLANT",
            "QUANTITY": "51",
            "PO_UNIT": "YOUR_ORDER_UNIT",
            "NET_PRICE": "YOUR_NET_PRICE",
            "PRICE_UNIT": "1"
          }
        ],
        "POITEMX": [
          {
            "PO_ITEM": "00010",
            "PO_ITEMX": "X",
            "MATERIAL": "X",
            "PLANT": "X",
            "QUANTITY": "X",
            "PO_UNIT": "X",
            "NET_PRICE": "X",
            "PRICE_UNIT": "X"
          }
        ],
        "POSCHEDULE": [
          {
            "PO_ITEM": "00010",
            "SCHED_LINE": "0001",
            "DELIVERY_DATE": "YOUR_DELIVERY_DATE",
            "QUANTITY": "51"
          }
        ],
        "POSCHEDULEX": [
          {
            "PO_ITEM": "00010",
            "SCHED_LINE": "0001",
            "PO_ITEMX": "X",
            "SCHED_LINEX": "X",
            "DELIVERY_DATE": "X",
            "QUANTITY": "X"
          }
        ]
      }
    }
  }
}
```

The X structures identify the values to adopt. Review the complete request and submit **once**, manually, with the approved user. Do not use a production supplier or create against an existing PO number. If you use `TESTRUN` for a simulation, follow its generated schema and do not treat that result as a persisted creation.

Inspect HTTP, MCP, and BAPI results. For example, `06 017` can indicate creation and `ME 329` can warn about a missing supplier partner role `VN`; a warning is not blanket permission to ignore purchasing rules. Record the returned PO number from your response as **`createdPo`**. Use that number, not a PO number copied from a screenshot, for the following read/change steps.

![Bruno BAPI_PO_CREATE1 request and response with a returned purchase-order number](images/09/po-bruno-create-result.png)

*The example response returns PO `4500003762` and a header creator of `WALLDORF`. Inspect the complete MCP/BAPI result and independently verify persistence below; the visible response is only an excerpt.*

**Ambiguous result or timeout:** do not resubmit. Have the SAP owner check whether the PO was created using the request time, user, supplier, material, and other identifying details. A JSON-RPC ID is not a business idempotency key.

### 7.2 Read back the created PO independently

Send a **new POST** to the same MCP URL:

```json
{
  "jsonrpc": "2.0",
  "id": 6,
  "method": "tools/call",
  "params": {
    "name": "BAPI_PO_GETDETAIL1",
    "arguments": {
      "import": {
        "PURCHASEORDER": "{{createdPo}}"
      }
    }
  }
}
```

Confirm item `00010` has quantity **51**, the expected order unit, and the intended supplier/material/plant. Open that returned PO independently in `/nME23N`, in the target client (example `400`), and compare. Record the business RFC user in Cloud Connector too.

![ME23N displaying the newly created PO with item quantity 51 PC](images/09/po-me23n-created-quantity-51.png)

*The SAP display shows example PO `4500003762`, item `10`, quantity `51 PC`, and creator `WALLDORF`. Use your own returned PO number, and retain the separate MCP read-back as well as this GUI check.*

**Create-stage gate:** two tools on the same endpoint, one new PO number, no unaccepted business errors/warnings, a fresh MCP read showing **51**, and an independent `ME23N` display. A success message without persisted data is not a pass.

**Capture:** two-tool discovery, sanitized create request/response with messages and returned number, timestamped MCP read-back, `ME23N`, and correlated RFC user.

## 8. Add update to the same server and test in Bruno

In the **same artifact**, add `BAPI_PO_CHANGE` through **MCP Configuration -> Tools -> Add**. Keep the read and create tools. Save and redeploy, wait for readiness, and rediscover using the **same endpoint**.

![Add BAPI_PO_CHANGE through the MCP server's Add Tools dialog](images/09/po-add-change-tool.png)

*Search for and select the change BAPI. Retain the read and create tools already configured for this stage.*

The complete tool list must now contain exactly:

```text
BAPI_PO_GETDETAIL1
BAPI_PO_CREATE1
BAPI_PO_CHANGE
```

Do not add commit/rollback or discovery functions as agent tools. Inspect the generated change schema and verify the executing user's change authorization.

![One BAPI_PO MCP artifact containing create, change, and detail tools](images/09/po-three-tools.png)

*The final toolset has three purchase-order operations under the same MCP URL. The design-time list does not replace deployed `tools/list` verification.*

### 8.1 Establish the before state

Rerun the read-back from step 7.2 using a new request ID. Confirm **`createdPo` is the PO just created in this run**, item `00010` exists, and the current quantity is **51**. Record any schedule lines before changing the item. Do not change an unrelated or already processed business document.

### 8.2 Change quantity from 51 to 55

> [!IMPORTANT]
> **Editing is not spending approval.** A buyer may change 51 units to 55 without authority to approve the extra cost. Agent confirmation does not replace SAP approval.
>
> An approval-aware agent would show the buyer the current order value, proposed value, and additional cost before submitting the change. Afterwards, it would retrieve SAP's saved value and approval status, including whose approval is still needed where available. **This tutorial does not yet implement or test that behavior.**
>
> If further approval is required, **SAP must block supplier transmission** until it is complete. Successful `BAPI_PO_CHANGE` execution is not approval; reapproval depends on configured tolerances/workflow restart rules.
>
> **Not tested here:** use a buyer who can edit but cannot approve the increase; verify pending approval and blocked output. `BAPI_PO_GETRELINFO` is a read-only candidate for classic release information, not necessarily named approvers; Flexible Workflow needs a supported workflow/status interface. Keep approval execution outside the buyer agent. See [SAP release procedures](https://learning.sap.com/courses/exploring-operational-procurement-in-sap-s-4hana/processing-release-procedures-for-purchase-orders_b4d10eab-5570-4b08-b90f-e236ddddb2ae).

Use this minimal item-quantity change request, matching it to your generated schema:

```json
{
  "jsonrpc": "2.0",
  "id": 8,
  "method": "tools/call",
  "params": {
    "name": "BAPI_PO_CHANGE",
    "arguments": {
      "import": {
        "PURCHASEORDER": "{{createdPo}}"
      },
      "tables": {
        "POITEM": [
          {
            "PO_ITEM": "00010",
            "QUANTITY": "55"
          }
        ],
        "POITEMX": [
          {
            "PO_ITEM": "00010",
            "PO_ITEMX": "X",
            "QUANTITY": "X"
          }
        ]
      }
    }
  }
}
```

Submit once and inspect all `RETURN` messages. If schedule-line changes are required, use the actual lines and generated `POSCHEDULE`/`POSCHEDULEX` schema; do not overwrite multiple schedules with a one-line example.

![Bruno BAPI_PO_CHANGE request setting the created PO item quantity to 55](images/09/po-bruno-change-quantity-55.png)

*The request targets the same example PO and item `00010`, with quantity `55`. The screenshot shows only part of the request/response; include the X structure from the example above and inspect all returned messages.*

### 8.3 Read back the after state

Repeat step 7.2 as another fresh read with a new request ID. Verify **the same PO, same item, quantity 55**, expected unit, and consistent schedules. Refresh or reopen the document in `ME23N` to avoid mistaking an old GUI display for the result.

![ME23N showing the same PO item after its quantity changed to 55 PC](images/09/po-me23n-changed-quantity-55.png)

*The same example PO `4500003762` and item now show `55 PC`, compared with `51 PC` after creation. Its unchanged Created by heading identifies the original creator, not the user performing this change.*

Record before/read time, change time, after/read time, `RETURN` messages, and the Cloud Connector business-call user. If available, inspect the PO change history to corroborate who changed it. Do not infer the current caller from the original PO `CREATED_BY`.

![Cloud Connector showing purchase-order read, create, change, and commit requests as WALLDORF](images/09/po-monitor-create-change-user.png)

*The monitor shows `BAPI_PO_GETDETAIL1`, `BAPI_PO_CREATE1`, `BAPI_PO_CHANGE`, and subsequent commit requests as `WALLDORF` on `pm4-rfc-sso:sapgw01`. Correlate each business row with your request; metadata calls as `HOBRUCHE` on the separate baseline host are not business-call identity evidence.*

**Update-stage gate:** three tools, one unchanged endpoint, timestamped **51 -> change -> 55** MCP evidence, matching `ME23N`, and the intended SAP execution identity.

### Verify persistence and understand commit handling

SAP's RFC MCP prerequisites explicitly require allowing `BAPI_TRANSACTION_COMMIT` and `BAPI_TRANSACTION_ROLLBACK` through Cloud Connector. The example monitor capture also shows commit requests after the business BAPI. These are **backend resource permissions/runtime observations**, not instructions to publish a fourth commit tool.

Use the independent read-backs above to establish that both writes persisted. Neither a shared MCP session nor the presence of a commit entry establishes a general LUW guarantee across separate MCP tool calls. Do not add a separate `BAPI_TRANSACTION_COMMIT` call as a speculative fix for missing persistence. Check the complete BAPI result, client, document/item, test-run settings, runtime revision, and backend logs first.

## 9. Final step: connect this server to Copilot Studio

Complete all Bruno gates before starting this section. The examples below show Copilot Studio onboarding, a PO read-tool trace, and an agent response reporting a quantity update. They do not establish the complete create/confirmation/user-isolation checks required at the end of this section. No infrastructure rebuild and no second MCP server are needed.

Use Microsoft's [MCP onboarding instructions](https://learn.microsoft.com/en-us/microsoft-copilot-studio/mcp-add-existing-server-to-agent) and [Part 8, step 17](08-business-partner-api-via-destination.md#step-17--connect-copilot-studio) for the established XSUAA connection pattern. UI labels can differ by Copilot Studio release.

### 9.1 Connect once and discover all three tools

#### Add the MCP server

Create and save a new test agent. Enable **generative orchestration**. Use an environment whose data policies permit this custom connector.

Open **Tools -> Add a tool -> New tool -> Model Context Protocol**. In the UI shown here, choose **Add a tool -> Add -> Model Context Protocol (MCP)**.

![Copilot Studio Add a tool menu with Model Context Protocol selected](images/09/copilot-add-mcp-tool.png)

Enter a name such as `SAP Purchase Order Information`, a description of its three business operations, and the **same `mcpUrl` proven in Bruno**. Use Streamable HTTP, **OAuth 2.0 -> Manual**.

![Copilot Studio MCP server form with the existing server URL and manual OAuth configuration](images/09/copilot-manual-oauth.png)

*The server URL points to the existing purchase-order artifact, not a separate endpoint for each BAPI. The client ID and secret are masked by the UI; the tenant-specific part of the URL is redacted.*

Enter the XSUAA client ID/secret from step 3 privately. Use the service key's full **`authorizationurl`** and **`tokenurl`** endpoints recorded as `authorizationUrl` and `tokenUrl`, and that token URL for refresh if the UI requests it. **No `login_hint` or other query string** on the authorization URL. Do not construct OAuth endpoints from the integration runtime `url`. Leave **Scopes empty for this client**, matching your Bruno configuration. Scroll down in the form to complete those fields; they are below the visible portion of the screenshot.

#### Register the redirect URI

Copy the **exact callback/redirect URI generated for this connector**. In BTP cockpit, open the OAuth service instance and update its parameters to add that URI to **Redirect-uris**, preserving the Bruno callback and any other entries. If token renewal is needed, confirm the client permits the Refresh Token grant.

![BTP service-instance update form with API.invoke, authorization-code and refresh grants, and redirect URIs](images/09/copilot-register-redirect.png)

*Paste your connector's complete generated redirect URI, not the partially redacted example. Keep the existing roles, grants, and callbacks, save the instance update, and wait for it to complete.*

#### Add the server and create a user connection

Finish registering the MCP server, then choose **Add** on its tool card.

![Copilot Studio tool card for the SAP Purchase Order Information MCP server](images/09/copilot-server-card.png)

Create a **new user connection**, sign in through XSUAA -> IAS -> Entra as the intended account, and add the MCP server to the agent. Use user authentication rather than distributing one maker's business connection to everyone.

![Create a user connection for the purchase-order MCP server](images/09/copilot-create-user-connection.png)

*Choose an optional connection display name, then Create to start the connection/sign-in flow. The dialog alone does not establish a successful SAP business call.*

Confirm discovery includes all three intended tools and their input schemas. Save the agent. The connection is to **one server with multiple tools**, not three server registrations.

If discovery fails, inspect the actual redirect URI, OAuth URLs, user token permissions, connector state, and deployed endpoint before changing SAP policies or adding guessed scopes. Create a fresh user connection after correcting OAuth configuration; connection creation alone does not validate the PO tools.

### 9.2 Set explicit write safeguards

Configure agent instructions along these lines, and use any available platform tool-confirmation controls:

```text
Use BAPI_PO_GETDETAIL1 to read purchase orders.
Use only user-supplied or verified SAP master-data values; never invent
supplier, material, organization, plant, currency, price, unit, or delivery date.
Before BAPI_PO_CREATE1, show all proposed header, item and schedule values,
including quantity, unit, price and date, and ask for explicit confirmation.
Before BAPI_PO_CHANGE, read the PO, show PO number, item, current and proposed
values, and ask for explicit confirmation. Do not write after a denial.
After either write, read the same returned/changed PO and verify the result.
Inspect SAP RETURN messages and MCP errors; do not claim success from HTTP 200.
Never retry a create automatically after a timeout or ambiguous result.
If the outcome is uncertain, stop and request an SAP-side check.
```

Instructions alone are not an authorization boundary. SAP permissions remain the enforcement layer. Restrict this agent to approved sandbox users/data, and verify in the trace that confirmation occurs **before** a write.

### 9.3 Test read, then create, then update

First ask:

> Show purchase order [known test PO], including its item numbers, quantities and units.

Inspect the tool trace and Cloud Connector user. In **Preview**, expand the tool invocation to check the selected BAPI, input PO number, and actual output.

![Copilot Studio Preview debug trace invoking BAPI_PO_GETDETAIL1 for the example PO](images/09/copilot-read-tool-trace.png)

*The trace shows `BAPI_PO_GETDETAIL1` called for example PO `4500003762`. Inspect the full output for MCP errors and BAPI messages; the PO header's creator is not proof of the current RFC execution user.*

![Copilot Studio summary of the example purchase order showing item quantity 55](images/09/copilot-read-po-summary.png)

*The response summarizes the PO after the Bruno quantity change to `55`. Compare it with the tool output and SAP display; do not treat model-calculated totals as SAP-returned values.*

On an approved existing test PO, you can separately test the change tool without creating another document first. Show the current and proposed values and obtain explicit confirmation before execution.

![Copilot Studio response reporting a quantity change from 55 to 70 and a subsequent read](images/09/copilot-change-po-response.png)

*This example response reports a `55 -> 70` change and read-back, and surfaces the supplier's missing `VN` partner-role warning. It does not show the underlying change/read-back trace, a separate confirmation step, or independent SAP verification. Check those explicitly; do not copy this short prompt as the write-safeguard pattern.*

For the complete create-and-update sequence, prepare one approved sandbox creation:

> Prepare a purchase order with these approved values: [company code, supplier, purchasing organization/group, material, plant, currency, unit, price, future delivery date], quantity 51. Show the complete proposal and wait for confirmation before creating it. After creation, read back the returned PO.

Confirm only after checking the proposal. This creates a **separate** test PO from the Bruno PO; record its returned number. Next ask:

> Read purchase order [new Copilot-created PO], item 00010. Propose changing its quantity from 51 to 55, wait for my confirmation, and then read it back.

Confirm deliberately, inspect the change and read-back tool calls, and verify the final state independently in `ME23N`. Also try a denied confirmation and verify **no write tool runs**.

For both user accounts, establish their own connection/sign-in and repeat read-only identity checks. Correlate each business RFC with its expected SAP account. A successful response for the maker alone is not proof of per-user execution for other users.

**Copilot-stage gate:** all three tools discovered on one connection; read, confirmed create, confirmed update, read-backs, denied-write behavior, and correct per-user identity demonstrated. The read and reported-update examples above do not establish this complete gate; record each remaining check as pending until actually run.

## 10. Validation checklist and troubleshooting

Use this checklist to record your results. Capture the artifact name/version, UTC timestamps, and available runtime correlation IDs so each result can be correlated with your deployment. Do not capture client secrets, raw tokens, cookies, authorization codes, or private PSE/credential files.

| Checkpoint | Pass evidence to capture | Your result |
|---|---|---|
| New read-only deployment | Artifact/version, source + receiver destination, actual URL, one-tool list | Pending |
| Configured-user baseline | Known PO matches `ME23N`; business RFC uses the fixed SAP account | Pending |
| Principal-propagation switch | Same artifact/URL; Source + receiver use `PM4_RFC_SSO`; read still succeeds | Pending |
| Bruno user isolation | Repeated first/second-user reads show their distinct expected RFC users | Pending |
| Create enabled | Same artifact/URL; exactly two tools | Pending |
| Bruno create | Returned new number; fresh read and `ME23N` show 51 | Pending |
| Update enabled | Same artifact/URL; exactly three tools | Pending |
| Bruno update | Timestamped before 51 / change / after 55; SAP confirmation | Pending |
| Copilot onboarding | Exact redirect registered; user connection; all three tools | Pending |
| Copilot read/create/update | Confirmations, tool trace, returned PO, read-backs, `ME23N` | Pending |
| Copilot safeguards/identity | Denial causes no write; distinct user connections map correctly | Pending |

| Symptom | Check before changing configuration |
|---|---|
| Destination missing from RFC wizard | Correct subaccount, saved `IntegrationCell.Include=true`, discovery permissions and supported runtime |
| Discovery works, execution identity does not | Actual deployed RFC receiver destination as well as Source; business-call user versus metadata user |
| `403`, no `.API.invoke` in token | Entra group -> BTP role collection mapping; then obtain a fresh user token |
| `invalid_scope` after manually adding a scope | Restore the proven empty Scope field for this client; keep policy `API.invoke`; verify issued claims |
| `Client id must not be empty` during Copilot sign-in | Plain XSUAA authorization URL, no copied Bruno query parameters, correct connector redirect |
| HTTP 200, `isError:true`, `RFC_LOGON_FAILURE` / no suitable SAP user for X.509 | Inspect certificate mapping in the target client, account/email existence, and actual propagated subject |
| Correct CERTRULE sample, wrong live RFC user | A sample is not a live forwarded identity; correlate bearer, session, deployment and business RFC logs |
| Intermittent wrong business user | Stop writes; repeat fixed read-only requests with explicit user tokens/separate sessions; collect sanitized evidence for SAP support if persistent |
| Create/change message but no persisted result | Full `RETURN`, correct PO/item/client, simulation flags, runtime/backend evidence; never blindly retry create or expose a standalone commit tool |
| SAP purchasing/RFC authorization error | Have the SAP owner inspect the relevant authorization evidence for the executing user; do not weaken the certificate rule |

After testing, have the purchasing owner close or mark the sandbox documents for deletion according to local procedures; do not assume there is a generic rollback tool for an already committed PO. Keep all existing shared infrastructure unchanged.

## References

- SAP: [Create an MCP Server by Referring to an RFC-Based Backend](https://github.com/SAP-docs/btp-integration-suite/blob/main/docs/ISuite_Integrations_APIs/create-an-mcp-server-by-referring-to-an-rfc-based-backend-cbb8b78.md) - prerequisites, discovery functions, destination label, and creation wizard.
- SAP: [Configure an MCP Server Created from an RFC-Based Backend](https://github.com/SAP-docs/btp-integration-suite/blob/main/docs/ISuite_Integrations_APIs/configure-an-mcp-server-created-from-an-rfc-based-backend-8e51574.md) - multiple tools in one artifact, mandatory policies, Source and receiver configuration.
- SAP: [Initial Configuration (RFC)](https://github.com/SAP-docs/btp-connectivity/blob/main/docs/1-connectivity-documentation/initial-configuration-rfc-f09eefe.md), [Linux daemon extension](https://github.com/SAP-docs/btp-connectivity/blob/main/docs/1-connectivity-documentation/installation-on-linux-os-f069840.md), and [RFC principal propagation](https://github.com/SAP-docs/btp-connectivity/blob/main/docs/1-connectivity-documentation/configure-identity-propagation-for-rfc-33a2f37.md) - authoritative infrastructure procedures.
- SAP: [Rule-Based Mapping of Certificates](https://github.com/SAP-docs/btp-connectivity/blob/main/docs/1-connectivity-documentation/rule-based-mapping-of-certificates-4f8540f.md) - certificate-user mapping.
- MCP: [Streamable HTTP and session management](https://modelcontextprotocol.io/specification/2025-03-26/basic/transports).
- Microsoft: [Connect an existing MCP server to Copilot Studio](https://learn.microsoft.com/en-us/microsoft-copilot-studio/mcp-add-existing-server-to-agent) and [MCP overview/prerequisites](https://learn.microsoft.com/en-us/microsoft-copilot-studio/agent-extend-action-mcp).
- [Part 8](08-business-partner-api-via-destination.md) - reusable XSUAA / IAS / Entra setup and Copilot OAuth onboarding. Its OData/CSRF behavior is not a substitute for this chapter's RFC checks.

Before sharing your own screenshots, review hostnames, emails, certificate subjects, browser chrome, and business data for disclosure approval. Do not include terminal captures containing secrets or any private key material.
