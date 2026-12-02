# Part 8 – Business Partner API from a BTP destination with catalog discovery and Principal Propagation

This part continues the MCP Gateway series. In [Part 7](07-business-partner-updates.md) we updated Business Partners through a **URL-based** OData API artifact. That worked, but with two trade-offs:

- the SAP OData endpoint had to be reachable through a **public URL** (reverse proxy / Web Dispatcher), and
- every backend call ran as a **shared communication user**, with no end-to-end SSO.

Part 8 builds the "right" architecture on what is possible today: create the API artifact **from a BTP destination**, select the OData service from the **SAP Gateway catalog**, reach S/4HANA through the **Cloud Connector**, and propagate the signed-in user with **Principal Propagation**. The OData receiver should also provide **CSRF token handling** for updates.

## Contents

- [Target architecture](#target-architecture)
- [Prerequisites](#prerequisites)
- **[Part A – Create the API artifact](#part-a--create-the-api-artifact)**
  - [Step 1 – Configure the discovery destination (`pm4-bp`)](#step-1--configure-the-discovery-destination-pm4-bp)
  - [Step 2 – Check the runtime destination (`pm4-bp-ssl`)](#step-2--check-the-runtime-destination-pm4-bp-ssl)
  - [Step 3 – Start the API wizard](#step-3--start-the-api-wizard)
  - [Step 4 – Discover the OData service from the catalog](#step-4--discover-the-odata-service-from-the-catalog)
  - [Step 5 – Provide API details](#step-5--provide-api-details)
  - [Step 6 – Fix the API base path (trailing slash)](#step-6--fix-the-api-base-path-trailing-slash)
- **[Part B – Identity: Entra ID → IAS → BTP subaccount → API artifact](#part-b--identity-entra-id--ias--btp-subaccount--api-artifact)**
  - [Step 7 – Check the IAS trust in the subaccount](#step-7--check-the-ias-trust-in-the-subaccount)
  - [Step 8 – Configure the IAS application of the subaccount](#step-8--configure-the-ias-application-of-the-subaccount)
  - [Step 9 – Keep the default authentication and authorization policies](#step-9--keep-the-default-authentication-and-authorization-policies)
  - [Step 10 – Create OAuth client credentials (Process Integration Runtime)](#step-10--create-oauth-client-credentials-process-integration-runtime)
  - [Step 11 – Create the role collection and assign it](#step-11--create-the-role-collection-and-assign-it)
- **[Part C – Test the API (read and update)](#part-c--test-the-api-read-and-update)**
  - [Step 12 – Test from Bruno](#step-12--test-from-bruno)
  - [Step 13 – Update a business partner (PATCH)](#step-13--update-a-business-partner-patch)
- **[Part D – Create the MCP server](#part-d--create-the-mcp-server)**
  - [Step 14 – Prepare the API for the MCP server](#step-14--prepare-the-api-for-the-mcp-server)
  - [Step 15 – Create the MCP server from the API](#step-15--create-the-mcp-server-from-the-api)
  - [Step 16 – Test the MCP server with Bruno](#step-16--test-the-mcp-server-with-bruno)
- **[Part E – Consume the MCP server](#part-e--consume-the-mcp-server)**
  - [Step 17 – Connect Copilot Studio](#step-17--connect-copilot-studio)
  - [Step 18 – Make it available in Microsoft 365 Copilot](#step-18--make-it-available-in-microsoft-365-copilot)
    - [Option A – Publish the Copilot Studio agent (fastest)](#option-a--publish-the-copilot-studio-agent-fastest)
    - [Option B – Microsoft 365 Copilot plugin with a remote MCP server](#option-b--microsoft-365-copilot-plugin-with-a-remote-mcp-server)
- **[Part F – Reference](#part-f--reference)**
  - [Troubleshooting](#troubleshooting)
  - [Default (XSUAA) vs. external IdP – when to use which](#default-xsuaa-vs-external-idp--when-to-use-which)
  - [References](#references)

## Target architecture

![Part 8 architecture: XSUAA sign-in via IAS and Entra ID, followed by MCP and OData API calls through Cloud Connector to S/4HANA as the mapped SAP user](../assets/architecture-bp-sso-update.svg)

[Editable diagram source (Excalidraw)](../assets/architecture-bp-sso-update.excalidraw)

The diagram separates **sign-in** from the **runtime call**: Entra ID authenticates the user via IAS, while XSUAA issues the access token. The API's OData receiver handles CSRF, and Cloud Connector propagates the identity to the mapped SAP user for reads and updates. Bruno can also call the API directly, as shown in steps 12–13.

```
Copilot / Copilot Studio / Bruno
   |  OAuth 2.0 Authorization Code against the BTP subaccount login (XSUAA)
   |  sign-in: XSUAA -> IAS -> Entra ID (MFA, Conditional Access)
   v
Integration Suite – API artifact (Integration Cell)
   |  Authentication policy: default (XSUAA token)
   |  Authorization policy:  scope API.invoke (role collection / Entra group)
   |  OData receiver: CSRF handling
   |  Destination pm4-bp-ssl (OnPremise, PrincipalPropagation)
   v
SAP Cloud Connector (short-lived X.509 user certificate, CN = e-mail)
   v
S/4HANA PM4, client 400 – API_BUSINESS_PARTNER, executed as the real SAP user
```

> 💡 **Why the default (XSUAA) authentication and not the external IdP?**
> With *External OAuth (OIDC)* against IAS, Principal Propagation works for **reading**. **Updates and creates don't work** with the external policy: the write path (OData receiver with CSRF handling) reaches S/4HANA **without a user** and fails with `401`. This is a current limitation of Integration Suite, confirmed by SAP. Because this guide covers updates, it uses the default policy (XSUAA) with IAS as identity provider of the subaccount, as SAP advises. **For read-only scenarios, the external IdP is a valid option** – see the [comparison](#default-xsuaa-vs-external-idp--when-to-use-which) and the [collapsible section in step 9](#step-9--keep-the-default-authentication-and-authorization-policies).

Two destinations have different jobs:

| Destination | Purpose | Authentication | Why |
|---|---|---|---|
| `pm4-bp` | **Design time** – catalog discovery in the API wizard | BasicAuthentication (technical user) | On-premise Gateway discovery supports **only Basic Authentication** |
| `pm4-bp-ssl` | **Runtime** – the actual API calls | PrincipalPropagation | End-to-end user identity |

## Prerequisites

- SAP Integration Suite with the API Management capability and the **Integration Cell** runtime activated.
- Role collection `PI_Integration_Developer` for the developer.
- **Cloud Foundry environment** enabled in the subaccount, with a space (here `POC`). It's needed for the Process Integration Runtime service instance in step 10.

  ![Cloud Foundry environment with space POC](images/08/18-btp-cf-environment-space.png)

- Cloud Connector connected to the subaccount, with a system mapping for the S/4HANA host (here `pm4.internal.ssl:44301`, Location ID `PM4-Sydney`) and **Principal Type = X.509 Certificate**.
- Principal Propagation configured end to end as in [Part 4](04-principal-propagation.md): Cloud Connector CA and system certificates, `STRUST`, `CERTRULE`, `icm/trusted_reverse_proxy_0`, and Cloud Connector trust synchronized with the subaccount.
- IAS federated with Entra ID as in [Part 3](03-sap-ias.md) (corporate identity provider, here *Entra ID – BPS Agents*).
- `API_BUSINESS_PARTNER` active in `/IWFND/MAINT_SERVICE`.
- A technical user (here `MCAPS_AI_POC`) with authorization for `/IWFND/CATALOGSERVICE` and the service metadata (discovery only).
- Cloud Connector access control exposes `/sap/opu/odata/IWFND/CATALOGSERVICE` and `/sap/opu/odata/sap/API_BUSINESS_PARTNER` (path and all sub-paths).

---

# Part A – Create the API artifact

## Step 1 – Configure the discovery destination (`pm4-bp`)

BTP cockpit → subaccount → **Connectivity → Destinations** → `pm4-bp` → **Edit**.

| Field | Value |
|---|---|
| Name | `pm4-bp` |
| Type | HTTP |
| Proxy Type | OnPremise |
| URL | `http://pm4.internal.ssl:44301` (Cloud Connector virtual host, **no path**) |
| Location ID | `PM4-Sydney` |
| Authentication | **BasicAuthentication** |
| User / Password | Technical user (here `MCAPS_AI_POC`) |

**Additional Properties**

| Key | Value |
|---|---|
| `sap-client` | `400` |
| `pathPrefix` | `/sap/opu/odata` |
| `serviceCollectionUrl` | `/IWFND/CATALOGSERVICE;v=2/ServiceCollection` |

Integration Suite concatenates *URL + pathPrefix + serviceCollectionUrl* into the catalog URL:

```
http://pm4.internal.ssl:44301/sap/opu/odata/IWFND/CATALOGSERVICE;v=2/ServiceCollection
```

> 💡 SAP's documentation uses version 1 of the catalog (`/iwfnd/catalogservice/ServiceCollection`). In this test, **version 2 (`;v=2`) worked**: the Cloud Connector log shows the catalog calls on `CATALOGSERVICE;v=2/ServiceCollection` as `MCAPS_AI_POC`.

**Labels**

| Label | Value |
|---|---|
| `IntegrationCell.Include` | `true` |
| `systemType` | `gateway` |

Save and run **Check Connection**.

![Discovery destination pm4-bp with Basic Authentication](images/08/01-destination-pm4-bp-discovery.png)


## Step 2 – Check the runtime destination (`pm4-bp-ssl`)

The runtime destination points to the same virtual host but uses **PrincipalPropagation**. It needs the label `IntegrationCell.Include = true` so that the API wizard offers it. Do **not** add `systemType = gateway` here: Principal Propagation can't be used for discovery, because no user is signed in at design time.

| Field | Value |
|---|---|
| Name | `pm4-bp-ssl` |
| Proxy Type | OnPremise |
| URL | `http://pm4.internal.ssl:44301` |
| Location ID | `PM4-Sydney` |
| Authentication | **PrincipalPropagation** |
| `sap-client` | `400` |
| Label | `IntegrationCell.Include = true` |

![Runtime destination pm4-bp-ssl with Principal Propagation](images/08/02-destination-pm4-bp-ssl-runtime.png)

> ⚠️ **Pitfall:** if you configure discovery properties on a Principal Propagation destination, it may show up under *Discoverable Systems*, but the catalog lookup will fail. Discovery needs Basic Authentication.

## Step 3 – Start the API wizard

Integration Suite → **Design → Integrations and APIs** → open your package (here *BPS Agents – MCP Gateway*) → **Edit** → **Artifacts → Add → API**.

**3.1 Runtime profile:** select **Integration Cell** → **Next**.

![Select runtime profile Integration Cell](images/08/03-add-api-runtime-profile.png)

**3.2 Method:** select **API Provider** ("Create an API artifact either discovering a system or selecting a destination") → **Next**.

![Select method API Provider](images/08/04-add-api-method-api-provider.png)

> The API Provider method is available only for the Integration Cell runtime, not for Edge Integration Cell.

## Step 4 – Discover the OData service from the catalog

**4.1 Select API Provider:** the **Discoverable Systems** tab lists `pm4-bp` as type *SAP Gateway*. Select it → **Next**.

![Discoverable system pm4-bp of type SAP Gateway](images/08/05-add-api-discoverable-system.png)

**4.2 Select APIs:** the wizard reads the Gateway catalog (here 2,161 services). Search for `Business` and select **API_BUSINESS_PARTNER** (OData, version 1) → **Next**.

![Select API_BUSINESS_PARTNER from the catalog](images/08/06-add-api-select-api.png)

**4.3 Select Destination:** the wizard lists every destination labelled `IntegrationCell.Include`, together with its authentication type. Select **`pm4-bp-ssl` (PrincipalPropagation)** as the runtime destination → **Next**.

![Select runtime destination pm4-bp-ssl](images/08/07-add-api-runtime-destination.png)

## Step 5 – Provide API details

![API details pre-filled by the wizard](images/08/08-add-api-details.png)

| Field | Value | Note |
|---|---|---|
| Name | `Update_API_BUSINESS_PARTNER` | Must be unique in the package |
| ID | `Update_API_BUSINESS_PARTNER` | Pre-filled from the name |
| API Provider | `pm4-bp-ssl` | Runtime destination from step 4.3 |
| Relative URL | `/sap/opu/odata/sap/API_BUSINESS_PARTNER/` | Pre-filled from the catalog |
| Service Type | **ODATA** | Needed for the OData receiver and CSRF handling |
| API Base Path | `/api/bp-dest` | ⚠️ **no trailing slash**, see step 6 |
| API State | Active (or Beta) | |
| API Version | 1.0.0 | |
| Runtime Profile | Integration Cell | |
| Virtual Host | Your Integration Cell virtual host | |

If the package already has an artifact with the ID `API_BUSINESS_PARTNER`, the wizard rejects the ID. Choose a unique name such as `Update_API_BUSINESS_PARTNER`.

![Unique ID required](images/08/09-add-api-unique-id.png)

Choose **Add and Open in API Designer**. The artifact is created with the full OpenAPI specification derived from the service metadata.

![API artifact created with the full Business Partner specification](images/08/10-api-artifact-created.png)

> 💡 The generated specification covers the **entire** `API_BUSINESS_PARTNER` surface (addresses, e-mail, contacts, roles, …). Before creating an MCP server, you can reduce the **Resources** to the operations you actually need, for example list, get and PATCH on `A_BusinessPartner`. Otherwise the MCP server can get far too many tools and a much broader write scope.

## Step 6 – Fix the API base path (trailing slash)

Open **Policies**. With a base path such as `/api/update/`, the incoming **ODATA2** connection between *Client* and *Start* shows a red error.

![ODATA2 sender error caused by the trailing slash](images/08/11-policies-odata2-trailing-slash-error.png)

**Fix:** under **Overview → API Base Path**, remove the trailing slash (`/api/update/` → `/api/update`, or here `/api/bp-dest`) and **Save**. The error disappears.

![Policy model without errors after removing the trailing slash](images/08/12-policies-fixed.png)

The same screenshot shows the OData target connection: Type *API Provider*, Destination `pm4-bp-ssl`, Proxy Type *OnPremise*, Location ID `PM4-Sydney`, Authentication *PrincipalPropagation*.

---

# Part B – Identity: Entra ID → IAS → BTP subaccount → API artifact

The API artifact validates tokens issued by the **subaccount's own login (XSUAA)**. XSUAA doesn't authenticate users itself: it forwards the sign-in to **IAS**, and IAS forwards it to **Entra ID**. Steps 7 and 8 make sure that this chain works and that the right user name arrives at the Cloud Connector.

## Step 7 – Check the IAS trust in the subaccount

BTP cockpit → subaccount → **Security → Trust Configuration**.

The IAS tenant must be listed as **Custom Identity Provider for Applications** with protocol **OpenID Connect**. Note its **Origin Key** (here `sap.custom`): it appears later in the token as `origin` and in the login hint.

![Trust configuration with IAS as custom identity provider (origin sap.custom)](images/08/19-btp-trust-configuration-ias.png)

Open the IAS entry and check the parameters:

| Parameter | Value | Why |
|---|---|---|
| Available for User Logon | ✅ | Users can choose IAS at the login page |
| Create Shadow Users on User Logon | ✅ | BTP creates the user automatically at first login. Combined with a group mapping (step 11), nobody has to be created by hand. |

![IAS trust parameters with Create Shadow Users on User Logon](images/08/20-btp-trust-create-shadow-users.png)

## Step 8 – Configure the IAS application of the subaccount

When the trust was established, IAS created an application named **SAP BTP subaccount \<subaccount name\>** (here *SAP BTP subaccount MCAPS_AI_POC*). It has child applications (`das-ias`, `uidm-ap20`, …) that inherit its settings.

IAS admin console → **Applications & Resources → Applications** → *SAP BTP subaccount MCAPS_AI_POC*.

### 8.1 Default identity provider: Entra ID

**Authentication and Access → Default Identity Provider** → select the corporate identity provider that points to Entra ID (here **Entra ID – BPS Agents**).

The list view shows the effect: before the change, the subaccount application used *Identity Authentication* (IAS's own user store, password prompt). The *MCP Router* and *GWSAMPLE A2A Agent* applications already used *Entra ID – BPS Agents*.

![IAS applications with their default identity provider](images/08/21-ias-apps-default-identity-provider.png)

> ⚠️ Child applications inherit this setting. If some users must still sign in with an IAS password, use **Conditional Authentication** instead (for example, route by e-mail domain to Entra ID) rather than changing the default for everyone.

### 8.2 Subject Name Identifier: set it on the corporate identity provider

> ⚠️ **Key learning:** by default, *Identity Federation* (*Use Identity Authentication user store*) is **disabled** on the corporate identity provider. In that mode, SAP documents that the application's user attributes, name ID and default attribute settings in IAS **are not relevant**: IAS forwards the claims it received from Entra ID 1:1, without changing the subject. The Subject Name Identifier on the **application** (Corporate Identity Provider → `email`) therefore had **no effect**. `user_name` stayed the Entra subject (`ifvTMvBcrIuu…`).

Set the identifier on the **corporate identity provider** instead:

IAS admin console → **Identity Providers → Corporate Identity Providers → Entra ID – BPS Agents → Trust**:

1. **OpenID Connect Configuration → Scopes**: `openid`, `profile`, `email`.
2. **Subject Name Identifier** → **Email** (*Use email claim (email) as subject name identifier*) instead of **None** (*Use subject claim (sub)*). The value must match what the S/4HANA `CERTRULE` mapping expects.

![IAS corporate identity provider Entra ID – BPS Agents: scopes openid, profile, email](images/08/37-ias-corporate-idp-scopes-sni.png)

![Corporate identity provider Subject Name Identifier set to Email](images/08/38-ias-corporate-idp-sni-email.png)

Entra ID must send the claim. App registration used by IAS (here *IAS Federation (SAP IAS as client) – my400173*) → **Token configuration → Add optional claim → ID token**: `email` (and `upn`).

![Entra token configuration with the optional claims email and upn](images/08/35-entra-token-config-email-upn.png)

> ⚠️ This setting applies to **every IAS application** that uses this corporate identity provider (see *Trusting Applications*). Retest them after the change. When the subject changes, BTP sees a **new user name**: delete the old shadow user and re-assign role collections (or use the group mapping in step 11).
>
> 💡 Alternatives: overwrite the subject with **Enriched Token Claims** on the corporate identity provider, or enable *Identity Federation*. Then the application-level Subject Name Identifier is used, but only for users that exist in the IAS user store.
>
> ✅ Result: the XSUAA token now carries `user_name: <user>@<domain>` instead of the Entra subject (see step 12.2).

<details>
<summary>Application-level Subject Name Identifier (only effective with Identity Federation enabled)</summary>

![Application Subject Name Identifier: Corporate Identity Provider, email](images/08/22-ias-subject-name-identifier-email.png)

</details>

### 8.3 Pass Entra groups through to BTP (for the group mapping)

With Identity Federation disabled, IAS forwards the Entra `groups` claim unchanged. What matters is the **Entra** side. App registration → **Token configuration → Add groups claim** → **Security groups**. The values are the group **object IDs**.

![Entra: Edit groups claim with Security groups](images/08/36-entra-groups-claim-security-groups.png)

After saving, the token configuration lists `email`, `groups` and `upn`:

![Entra token configuration with email, groups and upn](images/08/39-entra-token-config-email-groups-upn.png)

The groups then appear in the XSUAA token under `xs.system.attributes` → `xs.saml.groups` (object IDs).

> 💡 **Recommended for production:** choose **Groups assigned to the application** instead of *Security groups*. Assign only the relevant groups to the enterprise application. This keeps the token small and avoids exposing every group membership. If a user is in more than 200 groups, Entra ID omits the `groups` claim in the JWT (overage), and the BTP group mapping silently fails.

<details>
<summary>IAS application attribute groups (only effective with Identity Federation enabled)</summary>

![IAS attribute groups from the corporate identity provider](images/08/23-ias-attributes-groups.png)

</details>

## Step 9 – Keep the default authentication and authorization policies

Back in the API artifact → **Policies**.

### 9.1 Authentication policy

| Field | Value |
|---|---|
| External OAuth (OIDC) | ☐ (**unchecked** = default, token from the subaccount's XSUAA) |
| Type | Client Certificate, OAuth |

![Default authentication policy](images/08/24-policy-authentication-default.png)

### 9.2 Authorization policy

| Field | Value |
|---|---|
| Authorization Type | OAuth Scope or Developer Key |
| Scope Key | `scope` |
| Scope | `API.invoke` |
| Trust Upstream MCP Authorization | ☐ (enable later when an MCP server is placed in front) |

![Authorization policy with scope API.invoke](images/08/25-policy-authorization-api-invoke.png)

`API.invoke` is predefined by SAP. In the token it appears with the application prefix, for example `it-rt-<subdomain>!b37.API.invoke`.

**Save → Deploy.** Wait for *Runtime Status: STARTED* and check that the *Deployed on* timestamp is newer than your last change.

<details>
<summary><b>Alternative for read-only scenarios: External OAuth (OIDC) with IAS – why updates fail</b></summary>

This was the first attempt. Token validation and authorization work, and **reads can be propagated**, but the **OData receiver, which handles CSRF for updates, doesn't propagate the user** with this setting, so S/4HANA rejects the call. SAP confirmed this as a current limitation of the external authentication setting for API artifacts. For read-only APIs this variant is fine.

**Authentication policy**

| Field | Value |
|---|---|
| External OAuth (OIDC) | ✅ |
| Configuration Type | Well-Known URL |
| Well-Known URL | `https://<ias-tenant>.accounts.ondemand.com/.well-known/openid-configuration` |
| Audience | `<IAS application client ID>` |
| ClientID Key | `${authn.oidc.jwt.aud}` |
| UserInfo Key | `${authn.oidc.jwt.sub}` |

![Authentication policy with IAS well-known URL](images/08/13-policy-authentication.png)

**Authorization policy**

| Field | Value |
|---|---|
| Authorization Type | OAuth Scope or Developer Key (SAP recommends *OAuth Scope and Developer Key* for External OIDC) |
| Scope Key | `tid` |
| Scope | `API.invoke`, `<Entra tenant ID>` |

![Authorization policy with tid check](images/08/14-policy-authorization.png)

> ⚠️ With `tid` as scope key, **every user of the Entra tenant** passes the authorization check. That's a much weaker control than a role collection.

**Bruno:** Authorization Code against IAS directly (`https://<ias-tenant>.accounts.ondemand.com/oauth2/authorize` and `/oauth2/token`, client of the IAS application from Part 3).

![Decoded IAS user token in Bruno](images/08/15-bruno-token-decoded.png)

**Result:** `401 Unauthorized` from **S/4HANA** (`sap-system: PM4`, `www-authenticate: Basic realm="SAP NetWeaver Application Server [PM4/400]"`).

![401 from S/4HANA in Bruno](images/08/16-bruno-401-from-sap.png)

The Cloud Connector shows the `API_BUSINESS_PARTNER` calls with an **empty User column**, while an HTTP-receiver MCP call through the same Cloud Connector (`/sap/zmcp2/ZMCPX/ALL`) carries the user.

![Cloud Connector: no user on the API artifact calls](images/08/17-cloud-connector-no-user.png)

The OData target connection also shows the warning *"Authorization may not pass XML or None message to OData Receiver. OData Receiver supports XML or None input only"*. Switching to the HTTP receiver would propagate the user but loses the OData receiver's CSRF handling, which updates need.

</details>

## Step 10 – Create OAuth client credentials (Process Integration Runtime)

The client (Bruno, later Copilot Studio) needs a client ID and secret of the subaccount's XSUAA that is allowed to request `API.invoke`.

BTP cockpit → **Services → Instances and Subscriptions → Create**:

| Field | Value |
|---|---|
| Service | **Process Integration Runtime** |
| Plan | **integration-flow** |
| Runtime Environment | Cloud Foundry, space `POC` |
| Instance Name | `bruno-api-artifact-user` |
| Roles | `API.invoke` |
| Grant Types | **Authorization Code** only |
| Redirect URIs | `http://localhost:8080/callback` (Bruno); later add the Copilot Studio redirect URI |

Then create a **service key** (here `bruno-api-artifact-user-sk`, key type ClientId/Secret) and open it. You need:

| Service key field | Used as |
|---|---|
| `clientid` | Client ID |
| `clientsecret` | Client Secret |
| `url` + `/oauth/authorize` | Authorization URL |
| `url` + `/oauth/token` (or `tokenurl`) | Access Token URL |

Here `url` is `https://<subdomain>.authentication.<region>.hana.ondemand.com`.

![Process Integration Runtime instance with service key](images/08/26-pir-instance-service-key.png)

> ⚠️ Keep the instance on **Authorization Code only**. With Client Credentials, anyone holding the secret gets `API.invoke` without being a user. The API's authorization check would pass, but there's no user to propagate.

> 💡 SAP considers credentials from a Process Integration Runtime instance an anti-pattern for API artifacts and recommends the **Developer Hub** instead (per-application keys with their own lifecycle). For a PoC the instance is fine. For customers, use the Developer Hub.

## Step 11 – Create the role collection and assign it

There is **no ready-made role collection** that contains `API.invoke`; the *Assign Role Collection* dialog only offers the `AuthGroup.API.*` collections of the Developer Hub.

![No ready-made API.invoke role collection](images/08/27-btp-assign-role-collection-no-api-invoke.png)

### 11.1 Create the role collection

BTP cockpit → **Security → Role Collections → Create**:

| Field | Value |
|---|---|
| Name | `API_Invoke_Users` |
| Description | Call Integration Suite API and MCP artifacts as a user |
| Role | `APIInvoke` (role template `APIInvoke`, application identifier `it-rt-<subdomain>!b37`) |

### 11.2 Assign it – group mapping (recommended) or user

**Option A – Entra group (recommended):**

1. Entra admin center → **Groups** → your security group (here *MCP - SAP Business Lookup*) → **Properties** → copy the **Object Id**.

   ![Entra security group with its object ID](images/08/40-entra-group-object-id.png)

2. BTP cockpit → role collection `API_Invoke_Users` → **Edit → User Groups** → Identity Provider = your IAS trust (here `my400173.accounts.ondemand.com`), Name = the **object ID** (not the display name).

   ![Role collection User Groups mapped to the Entra group object ID](images/08/41-role-collection-user-groups-mapping.png)

Everyone in the Entra group gets the role collection at sign-in, and removing someone from the group removes the access with their next token. **No user has to be created in the subaccount:** with *Create Shadow Users on User Logon* (step 7), BTP creates the shadow user automatically, and the role collection comes from the group, not from a user assignment.

> ⚠️ The group ID must appear in `xs.system.attributes` → `xs.saml.groups` of the token. If `xs.saml.groups` is filled but `xs.rolecollections` is empty, the ID or the identity provider in the mapping is wrong.

**Option B – individual user (for quick tests):** role collection → **Users** → ID = e-mail address (the Subject Name Identifier from step 8.2), identity provider = your IAS trust.

![Role collection API_Invoke_Users with role APIInvoke and user](images/08/28-role-collection-api-invoke-users.png)

---

# Part C – Test the API (read and update)

Before building the MCP server, prove that the API works end to end: sign in through XSUAA → IAS → Entra ID, read a business partner, and update it as the signed-in user.

## Step 12 – Test from Bruno

### 12.1 Configure OAuth 2.0

Bruno → request → **Auth → OAuth 2.0**:

| Field | Value |
|---|---|
| Grant Type | **Authorization Code** |
| Callback URL | `http://localhost:8080/callback` (must be in the instance's redirect URIs) |
| Authorization URL | `https://<subdomain>.authentication.<region>.hana.ondemand.com/oauth/authorize` |
| Access Token URL | `https://<subdomain>.authentication.<region>.hana.ondemand.com/oauth/token` |
| Client ID / Secret | From the service key (step 10) |
| Scope | empty |
| Add Credentials to | Request Body |

![Bruno OAuth 2.0 configuration against the subaccount XSUAA](images/08/29-bruno-oauth2-xsuaa-config.png)

> ⚠️ The screenshot still has `login_hint=…` appended to the **API URL**. That doesn't belong there. To skip the identity provider chooser, add `login_hint=%7B%22origin%22%3A%22sap.custom%22%7D` (URL-encoded `{"origin":"sap.custom"}`) to the **Authorization URL** only.

Without the login hint, XSUAA shows the identity provider chooser. Choose your IAS tenant; IAS then forwards to Entra ID.

![Login page with identity provider chooser](images/08/30-bruno-login-idp-chooser.png)

> 💡 Bruno caches the login session. After changing IAS or BTP settings, clear the cookies for `*.authentication.<region>.hana.ondemand.com` and `<ias-tenant>.accounts.ondemand.com`, or a new token silently reuses the old login (same `auth_time`).

### 12.2 Check the token

![Decoded XSUAA token with API.invoke and the role collection](images/08/33-bruno-xsuaa-token-with-api-invoke.png)

Final state after steps 8.2, 8.3 and 11 (option A): `user_name` is the e-mail address, `xs.saml.groups` contains the Entra group, `xs.rolecollections` contains `API_Invoke_Users`, and `aud` contains `it-rt-<subdomain>!b37.API`:

![Token with the e-mail as user name and the role collection from the group mapping, 200 OK](images/08/43-bruno-200-token-email-role-collection.png)

| Claim | Expected |
|---|---|
| `iss` | `https://<subdomain>.authentication.<region>.hana.ondemand.com/oauth/token` |
| `origin` | `sap.custom` (the IAS trust) |
| `user_name` / `email` | The user's **e-mail address** (not the Entra subject) |
| `xs.system.attributes.xs.saml.groups` | contains the Entra group object ID from step 11 |
| `xs.system.attributes.xs.rolecollections` | contains `API_Invoke_Users` |
| `scope` | contains `it-rt-<subdomain>!b37.API.invoke` |
| `grant_type` | `authorization_code` |


### 12.3 Call the API

```http
GET https://<integration-cell-virtual-host>/api/bp-dest/A_BusinessPartner?$top=2
Accept: application/json
Accept-Encoding: identity
Authorization: Bearer <XSUAA user token>
```

`Accept-Encoding: identity` avoids the "Decompression failed" issue described in Part 7.

### 12.4 Result

- `200 OK` with two Business Partners.
- **Cloud Connector → Monitor (Cloud to On-Premises) → Most Recent Requests** shows the call with the **e-mail address** in the *User* column.
- Each call appears twice: first the service root `/API_BUSINESS_PARTNER/` (sent by the OData receiver), then `/A_BusinessPartner`.
- In S/4HANA (`STAD`, `/IWFND/TRACES`), the call runs as the **mapped SAP user**, not as the technical user.

The `200 OK` response is shown in the screenshot in step 12.2.

> 💡 The first call right after the group mapping still returned `403` even though the token was correct. Repeating it a few minutes later returned `200`. Integration Suite seems to cache authorization results briefly. Wait a few minutes after role or mapping changes before you troubleshoot further.
>
Cloud Connector → **Monitor (Cloud to On-Premises) → Most Recent Requests** now shows the e-mail address as *User*:

![Cloud Connector monitor with the e-mail address as user](images/08/45-cloud-connector-user-email.png)

![Cloud Connector request details: 200 OK for the propagated user](images/08/46-cloud-connector-request-200-email.png)

> ✅ **Resolved: intermittent `401`.** During initial testing, about every other call returned `401` from S/4HANA, although the Cloud Connector showed the same user. The next morning, 20+ calls in a row returned `200`, with no change in S/4HANA or the API. The issue has not recurred, and subsequent multi-user testing also works. The cause was not confirmed; the historical troubleshooting notes are retained below for reference, not as additional setup steps.

## Step 13 – Update a business partner (PATCH)

`BusinessPartnerFullName` can't be set directly: S/4HANA builds it from the name fields. For an organization (`BusinessPartnerCategory = 2`) you change `OrganizationBPName1`.

In Bruno, create a `PATCH` request with the same OAuth 2.0 configuration as the `GET`:

```http
PATCH https://<integration-suite-host>/api/bp-dest/A_BusinessPartner('10102')
Accept: application/json
Content-Type: application/json

{
  "OrganizationBPName1": "Contoso - Copilot AG 127"
}
```

Send only the fields you change: no `__metadata`, no `to_…` navigation properties, no read-only fields.

**Result:** `204 No Content`, with no response body.

![Bruno: PATCH with OrganizationBPName1 returns 204 No Content](images/08/56-bruno-patch-204-no-content.png)

What you don't need in the client:

- **CSRF token:** Integration Suite fetches it from S/4HANA (`GET` on the service root with `x-csrf-token: fetch`) before it sends the `PATCH`.
- **`If-Match`:** this service accepted the update without an ETag. That also means there's no conflict check: if two users change the same partner, the last write wins. For agent-driven updates, consider sending `If-Match` with the ETag from a preceding `GET`. A wrong ETag then returns `412`.

**Verify:** `GET` the partner again. `OrganizationBPName1` shows the new name (as do `BusinessPartnerName` and `BusinessPartnerFullName`), and `LastChangedByUser` changed from `NOOPUR1` to **`HOBRUCHE`**: the SAP user mapped from the Entra login, not a technical user.

![Bruno: GET after the update, LastChangedByUser = HOBRUCHE and the new OrganizationBPName1](images/08/57-bruno-get-lastchangedbyuser.png)

✅ **Principal Propagation works for writes:** the change is recorded in S/4HANA under the real user. This is what Part 7 couldn't do with a technical user.

---

# Part D – Create the MCP server

Turn the tested API into an MCP server: prepare the API (tools, PATCH, authorization), create and deploy the MCP server, and test it with plain JSON-RPC calls from Bruno.

## Step 14 – Prepare the API for the MCP server

The MCP server is created **on top of** the API artifact. It inherits the API's authentication and calls the API through its own HTTP receiver, so everything from steps 1–13 (destination, XSUAA, Principal Propagation, CSRF) stays in place.

Before you start, check the requirements from SAP Help:

| Requirement | This setup |
|---|---|
| API artifact deployed on the **Integration Cell** | ✅ `Update_API_BUSINESS_PARTNER` |
| OData or REST API | ✅ OData V2 |
| OAuth-based authentication on the API | ✅ default policy (XSUAA, step 9) |
| OpenAPI specification **3.0.0 – 3.0.3** (no Swagger 2.0) | ✅ `openapi: 3.0.0` (generated by the catalog wizard) |
| At most **15 tools** per MCP server | ✅ select only 3 tools in step 15.3 |

### 14.1 Decide which operations to expose (optional: reduce the resources)

The catalog-generated API contains the whole `API_BUSINESS_PARTNER` surface: 175 paths with 375 operations, about 1.3 MB of specification. The MCP server only needs three of them:

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/A_BusinessPartner` | Search partners (`$filter`, `$top`, `$select`) |
| `GET` | `/A_BusinessPartner('{BusinessPartner}')` | Read one partner |
| `PATCH` (or `PUT`) | `/A_BusinessPartner('{BusinessPartner}')` | Update central data (for example `OrganizationBPName1`, `SearchTerm1`); the generated specification only has `PUT`, see step 14.3 |

You don't have to remove the other resources from the API: you select only these three as tools in step 15.3, and the agent only sees those tools. Reducing the API is about the **API**, not the MCP server:

- **It doesn't restrict access by itself.** The resource list documents the API. Whether the API URL still forwards paths that aren't listed, for example `/A_BusinessPartnerBank`, depends on the runtime; test it with Bruno. Anyone with `API.invoke` can call the API URL directly, next to the MCP server.
- **The real limit is in S/4HANA.** With Principal Propagation every call runs as the user, so the user's S/4HANA roles decide what can be read or changed, no matter which path is called.
- **If you want a hard limit at the API**, add a policy that rejects every path and method except the three above (for example a *Raise Fault* with a condition on `proxy.pathsuffix` and `request.verb`).
- **Smaller is easier:** a short specification is quicker to review, to synchronize into the MCP server and to publish in the Developer Hub.

For this guide, we keep the full API and select three tools.

### 14.2 Trust upstream MCP authorization

API artifact → **Edit → Policies** → select **Authorization 1** → **Policy Settings**:

| Field | Value |
|---|---|
| Authorization Type | OAuth Scope or Developer Key |
| Scope Key | `scope` |
| Scope | `API.invoke` |
| Trust Upstream MCP Authorization | ☑ |

![API authorization policy with Trust Upstream MCP Authorization](images/08/58-api-authorization-trust-upstream-mcp.png)

With this flag, the API trusts the authorization decision of the MCP server in front of it, so `API.invoke` isn't checked twice. Direct calls (Bruno, step 12) are still checked by the API itself.

**Save → Deploy**, and wait for *Runtime Status: STARTED* with a new *Deployed on* timestamp.

### 14.3 ⭐ Optional (highly recommended): add a PATCH operation to the API specification

> 🔶 **OPTIONAL – but highly recommended for an agent-facing update tool.** You can keep the SAP-generated specification unchanged. If you skip this step, understand the replacement semantics of the generated `PUT` tool before exposing it; a read-only MCP server avoids that risk. Alternatives are listed below.

**Why this matters.** The specification that the catalog wizard generated (step 4) offers the update of `/A_BusinessPartner('{BusinessPartner}')` only as **`PUT`**; it contains no `patch` operation at all. The MCP server builds its tools **only** from the operations in this specification, and in the MCP server you can change a tool's name, title and description, but not its HTTP method. So without this step the only update tool is `put_…`.

In OData, the two verbs behave very differently:

| | `PUT` | `PATCH` |
|---|---|---|
| Meaning | Replace the whole entity | Change only the fields that are sent |
| Body `{ "OrganizationBPName1": "…" }` | New name, **every other updatable field is reset** | New name, everything else stays |
| Risk with an agent | "Change the name" silently deletes data (step 16.3 shows `SearchTerm1`/`SearchTerm2` wiped) | Only what the user asked for changes |

The API itself already forwards `PATCH` (step 13 worked); only the specification, and therefore the MCP tool list, is missing it. Adding a `patch` operation **next to** the existing `put` is a small, additive change: SAP's operations stay as they were. The specification in the artifact is a generated copy, not SAP's source, so S/4HANA is not affected. Note the change, because regenerating the specification would remove it.

**Steps:**

1. API artifact → **Switch to API Specification** → **Edit** → **Code** view. Search for the path `'/A_BusinessPartner(''{BusinessPartner}'')':` and select its `put:` block (summary, description, tags, requestBody, responses):

   ![API specification: the put block of /A_BusinessPartner('{BusinessPartner}')](images/08/72-api-spec-put-block.png)

2. Copy the block and paste it directly below it, at the same indentation, and rename `put:` to **`patch:`**. Keep the `put:` block. The editor on the left now shows `PATCH` next to `PUT`:

   ```yaml
       patch:
         summary: Updates business partner general data.
         description: Updates business partner general data by using business partner number.
         tags:
           - Business Partner
         requestBody:
           required: true
           description: New property values
           content:
             application/json:
               schema:
                 title: Modified A_BusinessPartnerType
                 type: object
                 properties:
                   d:
                     $ref: >-
                       #/components/schemas/API_BUSINESS_PARTNER.A_BusinessPartnerType-update
         responses:
           '204':
             description: Success
           4XX:
             $ref: '#/components/responses/error'
   ```

   ![API specification: PATCH added next to PUT](images/08/73-api-spec-patch-added.png)

3. **Save** and **Deploy** the API. Wait for *Deployed on … Runtime Status: STARTED* with the new timestamp. ⚠️ Don't forget to deploy: the MCP server reads the specification of the deployed API.

   ![API with PATCH saved and successfully deployed](images/08/74-api-spec-patch-deployed.png)

<details>
<summary>Alternatives if you can't change the specification</summary>

| Option | How | Trade-off |
|---|---|---|
| Rewrite the verb in a policy | API → *Policies* → *TargetEndpoint PreFlow*: *Assign Message* with `<Set><Verb>PATCH</Verb></Set>`, condition `request.verb = "PUT"` | The tool still says `PUT`, and every `PUT` to the API silently becomes `PATCH`. Not tested on the Integration Cell |
| Separate MCP server from a small hand-written specification | *Add → MCP Server → HTTP Endpoint with OpenAPI Specification* with only search, read and `PATCH` | Also gives much smaller tool schemas, but bypasses the API artifact: Principal Propagation and CSRF have to be retested |
| Keep `PUT`, tell the agent to read first and send all fields | Tool description | Fragile: one forgotten field and data is lost. Not recommended |

</details>

## Step 15 – Create the MCP server from the API

### 15.1 Start the wizard

Integration Suite → **Design → Integrations and APIs** → your package → **Edit → Artifacts → Add → MCP Server**.

![Package artifacts: Add → MCP Server](images/08/59-package-add-mcp-server.png)

Source type: **API** (*Create an MCP server from APIs managed within your Integration Suite tenant*) → **Next**.

![Add MCP Server: source type API](images/08/60-mcp-wizard-source-type-api.png)

Open the value help of the *API* field and select `Update_API_BUSINESS_PARTNER`. The dialog lists only eligible APIs; ours shows **375 resources**.

![Select an API: Update_API_BUSINESS_PARTNER with 375 resources](images/08/61-mcp-wizard-select-api.png)

### 15.2 MCP details

| Field | Value |
|---|---|
| API | `Update_API_BUSINESS_PARTNER (BPS Agents - MCP Gateway)` |
| Name | `Business_Partner_MCP` (no spaces allowed) |
| ID | `Business_Partner_MCP` |
| MCP Path | `/bp-mcp` |
| Version | empty (or `1.0.0`) |
| Runtime Profile | Integration Cell |
| Virtual Host | your Integration Cell host |

![Provide MCP details: name, ID, MCP path, runtime profile](images/08/62-mcp-wizard-details.png)

### 15.3 Create the tools – PATCH instead of PUT

The wizard lists all operations of the API as possible tools. Filter on `/A_BusinessPartner` and select:

| Method | Path | Generated tool name |
|---|---|---|
| `GET` | `/A_BusinessPartner` | `get_A_BusinessPartner` |
| `GET` | `/A_BusinessPartner('{BusinessPartner}')` | `get_A_BusinessPartner_BusinessPartner` |
| **`PATCH`** ✅ | `/A_BusinessPartner('{BusinessPartner}')` | `patch_A_BusinessPartner_BusinessPartner` |
| ~~`PUT`~~ ❌ | `/A_BusinessPartner('{BusinessPartner}')` | `put_A_BusinessPartner_BusinessPartner` – **don't select** |

**Add.** The tool names are generated as `<method>_<path>`; the descriptions come from the OpenAPI specification. You can't change the method of a tool, only its name, title and description, so the choice between `PUT` and `PATCH` happens here.

> ⚠️ **Select `PATCH`, not `PUT`.** `PATCH` only exists if you did the optional step 14.3. Without it, the wizard offers only `PUT`, which **replaces the whole business partner** and resets all fields the agent doesn't send (see step 16.3).

Without step 14.3 the wizard looks like this – only `PUT` is available for the update:

![Create tools without step 14.3: GET, GET and PUT selected](images/08/63-mcp-wizard-select-tools.png)

**If you added `PATCH` after creating the MCP server** (as we did), you don't need to recreate it:

1. MCP server → **Edit** → **Synchronize** → **Confirm**. The dialog warns that tools, resources, prompts and the authentication policy are updated from the API; that's expected.

   ![Synchronize the MCP server with the source API](images/08/75-mcp-synchronize-confirm.png)

2. The summary reports no changes to the existing configuration, but *new tools and resources may be available* → **OK**.

   ![Synchronization summary: new tools may be available](images/08/76-mcp-synchronize-summary.png)

3. **MCP Configuration → Tools** still shows the three original tools with `PUT`:

   ![Tools before: get, get and put](images/08/77-mcp-tools-put-only.png)

4. **Add** → search for `patch` → select `PATCH /A_BusinessPartner('{BusinessPartner}')` → **Add**:

   ![Add Tools: search for patch and select the new operation](images/08/78-mcp-add-tool-patch.png)

5. Select `put_A_BusinessPartner_BusinessPartner` → **Delete**, so the agent can't use `PUT` anymore:

   ![Tools: patch added, put selected for deletion](images/08/79-mcp-tools-delete-put.png)

6. **Save** and **Deploy** the MCP server.

> 💡 Whenever the API changes, use **Synchronize** instead of recreating the MCP server.

### 15.4 Policies

The MCP server gets a default policy model: **Agent → MCP → Authentication → Authorization 1 → Request Reply → HTTP → Target**.

The **Authentication** policy is inherited from the API and read-only: *External OAuth (OIDC)* unchecked, *Type* Client Certificate and OAuth, so the same XSUAA token as in step 12 is used.

![MCP server: authentication inherited from the API](images/08/64-mcp-policy-authentication-inherited.png)

The **Authorization** policy requires `API.invoke`:

![MCP server: authorization policy with API.invoke](images/08/65-mcp-policy-authorization.png)

No change needed.

### 15.5 Deploy

**Deploy** → Runtime Profile *Integration Cell*, your virtual host → **Deploy**.

![Deploy the MCP server on the Integration Cell](images/08/66-mcp-deploy-dialog.png)

After a minute the status is *Deployed … Runtime Status: STARTED*. Copy the **MCP URL**:

```text
https://<integration-cell-host>/bp-mcp
```

![Deployed MCP server with MCP URL](images/08/67-mcp-deployed-url.png)

## Step 16 – Test the MCP server with Bruno

Test before connecting Copilot Studio, so you know that errors later aren't on the SAP side.

Create a `POST` request to the MCP URL with the same **OAuth 2.0** configuration as in step 12, and the header:

| Header | Value |
|---|---|
| `Accept` | `application/json, text/event-stream` |

### 16.1 List the tools

```json
{ "jsonrpc": "2.0", "id": 1, "method": "tools/list" }
```

**Result:** `200 OK` with three tools and their input and output schemas.

![Bruno: tools/list on the MCP server](images/08/68-bruno-mcp-tools-list.png)

> 💡 The response is about **300 KB** for three tools: the generated schemas list every field and every `$expand` navigation of `API_BUSINESS_PARTNER`. Keep this in mind for the clients' context size; trimming the schemas in the specification makes the tools lighter.

### 16.2 Read a business partner

Use the tool name exactly as returned by `tools/list`:

```json
{
  "jsonrpc": "2.0", "id": 2, "method": "tools/call",
  "params": {
    "name": "get_A_BusinessPartner_BusinessPartner",
    "arguments": { "BusinessPartner": "10102" }
  }
}
```

**Result:** `200 OK`; the `text` content holds the OData response of `A_BusinessPartner('10102')` (here still *Contoso - Copilot AG 127*, `LastChangedByUser` = `HOBRUCHE`).

![Bruno: MCP tools/call get_A_BusinessPartner_BusinessPartner](images/08/69-bruno-mcp-get-tool-call.png)

### 16.3 Update a business partner – PUT vs. PATCH

The update tools expect the path parameter **and** the body in a property `requestBody`. The body schema is the OData V2 format with the wrapper `d`. Without `requestBody` the MCP server rejects the call before it reaches SAP: `invalid arguments for tool "…": validating root: required: missing properties: ["requestBody"]`.

Before the test, `SearchTerm1` = `HELLO` and `SearchTerm2` = `FROM COPILOT STUDIO`. Both calls send only `OrganizationBPName1`.

#### ❌ With the PUT tool (without step 14.3)

```json
{
  "jsonrpc": "2.0", "id": 3, "method": "tools/call",
  "params": {
    "name": "put_A_BusinessPartner_BusinessPartner",
    "arguments": {
      "BusinessPartner": "10102",
      "requestBody": { "d": { "OrganizationBPName1": "Contoso - Copilot AG 129" } }
    }
  }
}
```

**Result:** `200 OK` with an empty `text` (S/4HANA answers `204 No Content`).

![Bruno: MCP tools/call with the PUT tool](images/08/70-bruno-mcp-put-tool-call.png)

A `GET` shows the new name and `LastChangedByUser` = `HOBRUCHE`, **but `SearchTerm1` and `SearchTerm2` are now empty**: `PUT` replaced the whole entity.

![GET after PUT: new name, SearchTerm1/2 cleared](images/08/71-bruno-get-after-put-searchterms-cleared.png)

(To restore the test data, send a `PATCH` through the API, as in step 13, with `{ "SearchTerm1": "HELLO", "SearchTerm2": "FROM COPILOT STUDIO" }`.)

#### ✅ With the PATCH tool (recommended, after step 14.3)

Same call, only the tool name changes:

```json
{
  "jsonrpc": "2.0", "id": 3, "method": "tools/call",
  "params": {
    "name": "patch_A_BusinessPartner_BusinessPartner",
    "arguments": {
      "BusinessPartner": "10102",
      "requestBody": { "d": { "OrganizationBPName1": "Contoso - Copilot AG 129" } }
    }
  }
}
```

**Result:** `200 OK` with an empty `text`.

![Bruno: MCP tools/call with the PATCH tool](images/08/80-bruno-mcp-patch-tool-call.png)

A `GET` shows the new name, `LastChangedByUser` = `HOBRUCHE`, and **`SearchTerm1` = `HELLO`, `SearchTerm2` = `FROM COPILOT STUDIO` are kept**:

![GET after PATCH: new name, search terms kept](images/08/81-bruno-get-after-patch-searchterms-kept.png)

| | PUT tool | PATCH tool |
|---|---|---|
| Name changed | ✅ | ✅ |
| Runs as the real user (`LastChangedByUser`) | ✅ | ✅ |
| Fields not sent (`SearchTerm1/2`) | ❌ reset to empty | ✅ unchanged |
| Suitable for an agent | ❌ | ✅ |

**Recommendation:** add `PATCH` to the API specification (step 14.3), expose only the `patch_…` tool and delete the `put_…` tool. Check also that the Cloud Connector shows the calls with your e-mail as user.

---

# Part E – Consume the MCP server

Use the MCP server from Microsoft clients: a Copilot Studio agent (step 17) and Microsoft 365 Copilot, either through the published agent or as a plugin with a skill (step 18).

## Step 17 – Connect Copilot Studio

### 17.1 Create and save the agent

Copilot Studio → **Home → Agent**.

![Copilot Studio: create an agent](images/08/82-copilot-studio-new-agent.png)

Give the agent a name (here *Working with Business Partners*) and **save** it right away (disk icon). Some features, including adding MCP tools, are only available for a saved agent.

![Agent name before saving](images/08/83-copilot-studio-agent-name.png)

### 17.2 Add the MCP server as a tool

**Tools → +** → **Add → Model Context Protocol (MCP)**:

![Add a tool: Add → Model Context Protocol (MCP)](images/08/84-copilot-studio-add-tool-mcp.png)

| Field | Value |
|---|---|
| Server name | `SAP Business Partner - CIS` (max. 30 characters) |
| Server description | Searches, reads and updates SAP S/4HANA business partners as the signed-in user. |
| Server URL | MCP URL from step 15.5, e.g. `https://<integration-cell-host>/bp-mcp` |
| Authentication | **OAuth 2.0** |
| Configuration type | **Manual** |

![Add MCP server: name, description, URL, OAuth 2.0, Manual](images/08/85-copilot-studio-mcp-server-details.png)

| OAuth field | Value |
|---|---|
| Client ID / Client secret | From the service key (step 10) |
| Authorization URL | `https://<subdomain>.authentication.<region>.hana.ondemand.com/oauth/authorize` – **no query parameters** (see the warning below) |
| Token URL | `https://<subdomain>.authentication.<region>.hana.ondemand.com/oauth/token` |
| Refresh token URL | Same as the token URL |
| Scopes | Leave empty (XSUAA issues the scopes of the user's role collections) |

![OAuth 2.0 fields of the MCP server](images/08/86-copilot-studio-mcp-oauth-fields.png)

> ⚠️ **Don't copy the Authorization URL from Bruno if it contains `?login_hint=…`.** Copilot Studio appends its own parameters (`client_id`, `redirect_uri`, `state`, …) and doesn't merge them with an existing query string. XSUAA then loses the client ID and shows *Client id must not be empty* after the login (see 17.4). Use the plain `/oauth/authorize` URL.

> ⚠️ The OAuth client is the subaccount's **XSUAA**, not Entra ID. Entra is only the login behind IAS. A token issued by Entra directly isn't accepted by Integration Suite.

**Add.** Copilot Studio shows the **redirect URL** of the generated connector, for example `https://global.consent.azure-apim.net/redirect/new-5fsap-20business-20partner-20-2d-20cis-5f…`. **Copy** it; don't select *Next* yet.

![Save your redirect URL](images/08/87-copilot-studio-redirect-url.png)

### 17.3 Add the redirect URL to the OAuth client

BTP cockpit → **Instances and Subscriptions** → the Process Integration Runtime instance from step 10 → **… → Update**:

![BTP: update the Process Integration Runtime instance](images/08/88-btp-pir-instance-update.png)

In **Parameters**, add the Copilot Studio redirect URL to **Redirect-uris**. Keep the Bruno URI (`http://localhost:8080/callback`). Press **Enter** so the URL becomes its own entry (a chip), then **Update Instance**. Check *View Parameters* afterwards: both URIs must be listed.

| Parameter | Value |
|---|---|
| Roles | `API.invoke` |
| Grant-types | Authorization Code, Refresh Token |
| Redirect-uris | `http://localhost:8080/callback`, `https://global.consent.azure-apim.net/redirect/…` |

![Redirect-uris with the Bruno and the Copilot Studio redirect URL](images/08/89-btp-pir-redirect-uris.png)

> 💡 Add *Refresh Token* as a grant type, so Copilot Studio can renew the token without a new login every hour.

### 17.4 Create the connection

Back in Copilot Studio → **Next** → **Connection → Create new connection**:

![Select a connection: Create new connection](images/08/90-copilot-studio-create-connection.png)

**Create.** A sign-in window opens:

![Creating a connection to SAP Business Partner - CIS](images/08/91-copilot-studio-connection-create.png)

The login goes XSUAA → IAS → Entra ID. Pick the account of the Entra tenant behind IAS (here the `tws22` account, not the Microsoft corporate account):

![Entra ID: pick the account](images/08/92-entra-pick-account.png)

After a successful login the window closes, the connection shows *Connected*, and you select **Add and configure**.

Select **Add**. Copilot Studio adds the tool to the agent:

![Connection to SAP Business Partner - CIS established](images/08/94-copilot-studio-connection-connected.png)

![Adding SAP Business Partner - CIS](images/08/95-copilot-studio-adding-mcp-tool.png)

The agent now lists *SAP Business Partner - CIS* under **Tools**. **Save** the agent.

![Agent with the SAP Business Partner - CIS tool](images/08/96-copilot-studio-agent-with-mcp-tool.png)

> 💡 If the sign-in ends with *Client id must not be empty*, the Authorization URL still contains a query string. See troubleshooting.

### 17.5 Test the agent

Switch to **Preview** (turn on *Debug mode* to see the tool calls) and ask:

> Show me business partner 10102

![Preview: first prompt](images/08/97-copilot-studio-preview-prompt.png)

The agent uses *Retrieves business partner data by using business partner number* (`get_A_BusinessPartner_BusinessPartner`) and shows the partner, including `SearchTerm1` = `HELLO` and `SearchTerm2` = `FROM COPILOT STUDIO`:

![Preview: business partner 10102 read through the MCP server](images/08/98-copilot-studio-read-business-partner.png)

Then:

> Change the name of business partner 10102 to Contoso - Copilot AG 130

The agent calls the `PATCH` tool, reads the record again, and reports the new name and **Last Changed … by HOBRUCHE**: the change from Copilot Studio runs in S/4HANA as the signed-in user.

![Preview: name changed, last changed by HOBRUCHE](images/08/99-copilot-studio-update-business-partner.png)

✅ **End to end:** Copilot Studio → XSUAA (login via IAS and Entra ID) → MCP server → API → Cloud Connector → S/4HANA, reading and updating as the real user, without touching fields that weren't asked for.

> 💡 For production, add agent instructions (for example "confirm every change with the user before calling the update tool") and enable a confirmation for the update tool in its settings. In this test the agent updated directly.

## Step 18 – Make it available in Microsoft 365 Copilot

There are two ways to bring the MCP server into Microsoft 365 Copilot.

### Option A – Publish the Copilot Studio agent (fastest)

Copilot Studio → **Publish** → **Channels → Teams and Microsoft 365 Copilot → Add channel**, then **Share** the agent with the users or the Entra group (the same group as in step 11.2, so the role collection mapping matches). Users add the agent in Microsoft 365 Copilot and sign in once.

### Option B – Microsoft 365 Copilot plugin with a remote MCP server

A plugin connects Microsoft 365 Copilot (including Copilot Cowork) directly to the MCP server, without a Copilot Studio agent in between. The plugin package only contains the connection configuration; the MCP server keeps running in Integration Suite.

#### B.1 Add the Teams redirect URI to the OAuth client

BTP cockpit → Process Integration Runtime instance → **Update** → **Redirect-uris**: add `https://teams.microsoft.com/api/platform/v1.0/oAuthRedirect` (press **Enter** so it becomes its own entry) → **Update Instance**. It's the same URI for every plugin. The field is narrow, so the third entry is hard to see:

![Redirect-uris while editing: the Teams URI is hard to see](images/08/104-btp-pir-redirect-uris-teams.png)

Check with **View Parameters** (JSON): all three URIs must be listed – Bruno, Teams and Copilot Studio – together with the grant types `refresh_token` and `authorization_code`:

![View Parameters: three redirect URIs](images/08/105-btp-pir-view-parameters-three-uris.png)

#### B.2 Register the OAuth client in the Teams Developer Portal

[Teams Developer Portal → Tools → OAuth client registration](https://dev.teams.microsoft.com/tools/oauth-configuration) → **New OAuth client registration**:

![Developer Portal: OAuth client registrations](images/08/100-teams-dev-portal-oauth-list.png)

| Field | Value |
|---|---|
| Registration name | `SAP BP MCP – XSUAA` |
| Base URL | Integration Cell host, e.g. `https://<integration-cell-host>` (Teams only sends the token to URLs that start with this value; the host covers the MCP URL `/bp-mcp`. Optional hardening: use the full MCP URL) |
| Restrict usage by organization | **My organization only** if the plugin is used in the same tenant as this registration; **Any Microsoft 365 organization** if users in another tenant use it (Microsoft's Cowork guide recommends *Any* for plugins that work across tenants) |
| Include personal Microsoft accounts | ☐ |
| Restrict usage by Teams app | *Any Teams app* for testing; switch to the plugin's app ID once it exists |

![OAuth client registration: app settings](images/08/101-teams-oauth-app-settings.png)

| OAuth setting | Value |
|---|---|
| Client ID / Client secret | From the service key (step 10) |
| Authorization endpoint | `https://<subdomain>.authentication.<region>.hana.ondemand.com/oauth/authorize` – **plain, no `login_hint`** (same as in Copilot Studio) |
| Token endpoint | `https://<subdomain>.authentication.<region>.hana.ondemand.com/oauth/token` |
| Refresh endpoint | Same as the token endpoint |
| Scope | **Empty** |
| Enable PKCE | On (default) |

![OAuth client registration: OAuth settings](images/08/102-teams-oauth-settings.png)

> 💡 **Scope and refresh tokens:** leave *Scope* empty. XSUAA then issues all scopes of the user's role collections, including `API.invoke`. Don't enter only `openid`: XSUAA would issue just that scope, and the MCP server answers `403`. **`offline_access` is not needed**: it's an Entra ID (Microsoft identity platform) scope. XSUAA issues a refresh token because the instance has the grant type *Refresh Token* (B.1).

**Save.** Copy the **OAuth client registration ID**: it's the `referenceId` in the app manifest.

![OAuth client registration ID](images/08/103-teams-oauth-registration-id.png)

#### B.3 Create the plugin with Work IQ Dev Tools

[Work IQ Dev Tools (WIQD)](https://microsoft.github.io/wiqd/getting-started/build-a-plugin/) is a CLI (plus optional VS Code extension and a GitHub Copilot CLI plugin) that creates, validates, provisions, packages and shares Microsoft 365 Copilot plugins.

Install and sign in (Windows PowerShell):

```powershell
iex "& { $(irm 'https://aka.ms/wiqd/install.ps1') }"   # or: npm install -g @microsoft/wiqd@latest
wiqd eula accept wiqd
wiqd auth login --interactive
wiqd doctor
```

`wiqd doctor` checks Node.js, npm, the WIQD runtime and the EULA:

![wiqd doctor](images/08/106-wiqd-doctor.png)

![wiqd eula accept wiqd](images/08/107-wiqd-eula-accept.png)

> 💡 If `wiqd auth login` prints an MSAL error *"Error decrypting data"* but ends with *Microsoft 365 (wiqd core): <your account>*, the sign-in still worked; the error comes from an old cached token.

Either describe the plugin to GitHub Copilot CLI with the WIQD plugin installed ("create a standalone plugin … add a connector …"), or run the CLI directly:

```powershell
wiqd plugin create --name sap-business-partner
cd sap-business-partner
wiqd plugin add connector --name "SAP Business Partner" `
  --description "Searches, reads and updates SAP S/4HANA business partners as the signed-in user." `
  --url https://<integration-cell-host>/bp-mcp
```

![wiqd plugin create](images/08/108-wiqd-plugin-create.png)

The connector is added with *Auth: None* and no tool description:

![wiqd plugin add connector](images/08/109-wiqd-add-connector.png)

Then set the connector's authorization to the registration from B.2 in `appPackage/manifest.json` (or check `wiqd plugin add connector --help` for an auth option):

![manifest.json with agentConnectors, OAuthPluginVault and toolDescription.json](images/08/110-plugin-manifest-agentconnectors.png)

```json
"agentConnectors": [
  {
    "id": "sap-bp-mcp",
    "displayName": "SAP Business Partner",
    "description": "Searches, reads and updates SAP S/4HANA business partners as the signed-in user.",
    "toolSource": {
      "remoteMcpServer": {
        "mcpServerUrl": "https://<integration-suite-host>/bp-mcp",
        "authorization": { "type": "OAuthPluginVault", "referenceId": "<oauth-configuration-id>" },
        "mcpToolDescription": { "file": "toolDescription.json" }
      }
    }
  }
]
```

**Tool description file.** The Microsoft docs aren't consistent here: the remote MCP server page says Copilot Cowork requires a tool description file, while the Cowork plugin page says Cowork discovers the tools from the MCP server and doesn't use the file, and that it's optional with manifest version 1.29 (which WIQD generates). Including it does no harm and avoids the WIQD warning. WIQD warns about it when you add the connector without `--tool-description` ("Could not verify connection" in Cowork). The file goes into `appPackage/` next to `manifest.json` and contains the tools from the server's `tools/list` result: name, description and input schema.

Two ways to create it:

- **Exact copy of the server (recommended for consistency):** run `tools/list` in Bruno (step 16.1), save the response as `tools-list.json`, and extract the tools:

  ```powershell
  $r = Get-Content .\tools-list.json -Raw | ConvertFrom-Json
  @{ tools = $r.result.tools } | ConvertTo-Json -Depth 100 |
    Set-Content .\appPackage\toolDescription.json -Encoding utf8
  ```

  The file is large (about 300 KB, because the generated schemas list every field).

  ![Bruno: save the tools/list response as tools-list.json](images/08/111-bruno-save-tools-list.png)
- **Curated version (smaller, better descriptions):** keep the tool names and the argument structure of the server (`BusinessPartner`, `requestBody.d`), but list only the arguments the agent should use and write the descriptions for the model. Example: [`toolDescription.json`](../examples/sap-business-partner/toolDescription.json). Compare the parameter names with your `tools/list` output (the server drops the `$` of the OData options, e.g. `expand`).

Then reference it, either with `wiqd plugin add connector … --tool-description appPackage/toolDescription.json`, or in `manifest.json` as `"mcpToolDescription": { "file": "toolDescription.json" }` (path relative to `appPackage/`).

> ⚠️ Keep the top-level `"id"` of `manifest.json` as generated (`${{TEAMS_APP_ID}}`). Only the `id` inside `agentConnectors` is your own name (e.g. `sap-business-partner`).

> 💡 Sign in to WIQD (`wiqd auth login`) with an account of the tenant where you registered the OAuth client (B.2) and where users run Copilot; the `referenceId` only works in that tenant. If the installer script fails, `npm install -g @microsoft/wiqd@latest` works too. Accept the EULA once with `wiqd eula accept wiqd`.

#### B.3a Add a skill (recommended)

> ⚠️ **Layout matters for the Cowork upload.** The initial connector-only ZIP was rejected (*must contain a 'SKILL.md' file*), as was a standard app package with the skill nested under `skills/<name>/`. The flat package in B.3b puts `SKILL.md` at the root alongside the manifest and connector files; the subsequent Cowork test installed both the skill and the connector (B.5). The standard app-package routes remain in B.4.

![Copilot: Plugins → Add → Upload](images/08/112-copilot-plugins-add-upload.png)

![Upload skill: connector-only package rejected](images/08/113-copilot-upload-missing-skill-md.png)

![Upload skill: SKILL.md must be at the root or in a single top-level folder](images/08/115-copilot-upload-skill-md-not-at-root.png)

A skill is still worth adding to the plugin: it tells Copilot when to use the connector, how to call the tools (`requestBody.d`, `OrganizationBPName1`) and to confirm every change. Add it with WIQD, which creates the folder and the `agentSkills` entry in `manifest.json`:

```powershell
cd C:\dev\sap-business-partner
wiqd plugin add skill --name "SAP Business Partner"
```

Check where WIQD put the skill (`Get-ChildItem -Recurse -Filter SKILL.md`) and what `agentSkills` in `appPackage/manifest.json` points to: the folder must be **inside `appPackage`** and match the `folder` path. If not, move it to `appPackage/skills/sap-business-partner/` and set `"folder": "./skills/sap-business-partner"`. Then replace the generated `appPackage/skills/sap-business-partner/SKILL.md` with the example [`skills/sap-business-partner/SKILL.md`](../examples/sap-business-partner/skills/sap-business-partner/SKILL.md). Rules: the `name` in the front matter must match the folder name exactly (kebab-case), and the `description` should contain the phrases that should trigger the skill.

Without WIQD, create the folder yourself and add to `manifest.json`:

```json
"agentSkills": [ { "folder": "./skills/sap-business-partner" } ]
```

#### B.3b Variant for the Copilot app upload (Plugins → Add → Upload)

**Start from the downloadable sample:** [Cowork upload ZIP](../examples/sap-business-partner/sap-business-partner-cowork-upload.zip) · [standard app-package ZIP](../examples/sap-business-partner/sap-business-partner-app-package.zip) · [source and configuration instructions](../examples/sap-business-partner/README.md).

Both ZIPs are **templates**. Extract the chosen ZIP and edit `manifest.json` before uploading:

| Field | Placeholder | Replace with |
|---|---|---|
| `agentConnectors[0].toolSource.remoteMcpServer.mcpServerUrl` | `https://integration.example.com/bp-mcp` | Your deployed MCP URL (step 15.5) |
| `agentConnectors[0].toolSource.remoteMcpServer.authorization.referenceId` | `YOUR_TEAMS_OAUTH_REFERENCE_ID` | Teams Developer Portal **OAuth client registration ID** (B.2), not the XSUAA client ID or secret |
| `validDomains[0]` | `integration.example.com` | Your MCP hostname, without scheme or path |
| Top-level `id` | `00000000-0000-4000-8000-000000000000` | A new app GUID; generate once with `[guid]::NewGuid().Guid` |
| `developer` | Your organization / `https://example.com/...` | Your publisher name and actual support, privacy and terms URLs |

Keep the new app GUID for later uploads and increment `version`. The OAuth registration's Teams app restriction must allow that GUID. **No live server URL, OAuth registration ID, client secret, token, or SAP password is included in the sample ZIPs.** The sample's update tool assumes that you chose the optional PATCH addition in step 14.3.

Recompress the extracted **contents**, not the enclosing folder, with `manifest.json` and `SKILL.md` at the root. The [sample instructions](../examples/sap-business-partner/README.md) include a packaging command and a dependency-free Python script for rebuilding both layouts from source. Keep tenant-specific copies outside the repository.

**If you already built your own WIQD package**, the equivalent flat-layout conversion is:

The Copilot app's upload expects `SKILL.md` **at the ZIP root** (or in a single top-level folder). For this route, build a second, flat ZIP from the `build` folder (B.4 Option 1 must have run first): `SKILL.md` next to `manifest.json`, and the `agentSkills` entry removed, because it would point to a folder that no longer exists.

```powershell
cd C:\dev\sap-business-partner\appPackage
Remove-Item upload, sap-business-partner-copilot.zip -Recurse -Force -ErrorAction SilentlyContinue
New-Item -ItemType Directory upload | Out-Null
Copy-Item build\color.png, build\outline.png, build\toolDescription.json upload\
Copy-Item skills\sap-business-partner\SKILL.md upload\
$m = Get-Content build\manifest.json -Raw | ConvertFrom-Json
$m.PSObject.Properties.Remove('agentSkills')
$m | ConvertTo-Json -Depth 50 | Set-Content upload\manifest.json -Encoding utf8
Compress-Archive -Path upload\* -DestinationPath sap-business-partner-copilot.zip -Force
```

Upload `sap-business-partner-copilot.zip` in **Copilot → Plugins → Add → Upload**, then check two things:

1. Under **Plugins → Added**, does the plugin show the SAP connector, or only the skill?
2. Ask "Show me business partner 10102". If a sign-in prompt appears and the read tool runs, the connector came along. If Copilot answers without calling SAP, only the skill was imported; then use the admin center upload (B.4) for the connector.

✅ **Result with the configured sample:** Cowork accepts the upload, offers a **Publish** dialog, and installs **SAP Business Partner** with the **SAP Business Partner - Integration Suite** connection. Step B.5 shows the update and the separate verification read.

#### B.4 Option 1 – package by hand and upload (no provisioning)

You don't need `wiqd plugin provision` to test: a Microsoft 365 app package is a ZIP with `manifest.json` and the files it references **at the root**. WIQD's manifest contains placeholders that only `provision` resolves, so replace them first:

| Placeholder | Replace with |
|---|---|
| `"id": "${{TEAMS_APP_ID}}"` | A GUID. Generate it once and keep it: the same ID updates the plugin, a new ID creates a second one |
| `${{APP_NAME_SUFFIX}}` in `name.short` | Empty (or e.g. ` (dev)`) |

Also replace the generated texts (`name.full`, `description.short/full`, developer URLs) with real ones; users see them.

```powershell
cd C:\dev\sap-business-partner\appPackage
Remove-Item build, sap-business-partner.zip -Recurse -Force -ErrorAction SilentlyContinue   # start clean, avoids build\skills\skills
New-Item -ItemType Directory -Force build | Out-Null
# App ID: generated once and stored, so every later upload updates the same plugin
if (-not (Test-Path ..\app-id.txt)) { [guid]::NewGuid().Guid | Set-Content ..\app-id.txt }
$guid = (Get-Content ..\app-id.txt -Raw).Trim()
(Get-Content manifest.json -Raw) -replace '\$\{\{\s*TEAMS_APP_ID\s*\}\}', $guid `
                                 -replace '\$\{\{\s*APP_NAME_SUFFIX\s*\}\}', '' |
  Set-Content build\manifest.json -Encoding utf8
Copy-Item color.png, outline.png, toolDescription.json build\
Copy-Item skills build\ -Recurse -Force
Compress-Archive -Path build\* -DestinationPath sap-business-partner.zip -Force
# Check: the packaged manifest must show the GUID, not ${{TEAMS_APP_ID}}
Select-String -Path build\manifest.json -Pattern '"id"|"short"'
```

**Result:** the packaged manifest has the GUID as `"id"`, the suffix is gone, and the connector keeps its own `id`:

![Packaging script: GUID in build\manifest.json](images/08/114-package-script-guid-check.png)

Two more checks before the upload:

```powershell
Select-String -Path build\manifest.json -Pattern 'agentSkills|referenceId'   # skill and OAuth reference present
Add-Type -AssemblyName System.IO.Compression.FileSystem
[IO.Compression.ZipFile]::OpenRead("$PWD\sap-business-partner.zip").Entries.FullName   # skills/sap-business-partner/SKILL.md with forward slashes
```

> 💡 The script leaves `appPackage\manifest.json` unchanged on purpose (WIQD still needs the placeholders for *Option 2*); only `build\manifest.json` and the ZIP contain the GUID. If you never use WIQD provisioning, you can also put the GUID directly into `appPackage\manifest.json`.

The ZIP then contains:

```text
sap-business-partner.zip
├── manifest.json
├── color.png
├── outline.png
├── toolDescription.json
└── skills/
    └── sap-business-partner/
        └── SKILL.md
```

For each new upload of the same plugin, increase `"version"` in `manifest.json` (e.g. `1.0.1`). Use PowerShell 7 for `Compress-Archive`: Windows PowerShell 5.1 writes backslashes into the ZIP paths, which breaks the `skills/` folder.

Upload the ZIP. Who does what:

| Role | Route | Tooling |
|---|---|---|
| **Admin (once)** – make it available to users | **Microsoft 365 admin center → Agents → Tools → Registry → Upload** (or *Manage apps → Upload custom app*). Approve the MCP connector / consent when asked | None – browser only |
| **End user** | **Copilot → Plugins → Discover** (or *Shared with you*) → select *SAP Business Partner* → **Add**, then sign in once when the first SAP tool runs (XSUAA → IAS → Entra ID) | None |
| **Developer – quick personal test** | **Teams → Apps → Manage your apps → Upload an app → Upload a custom app** (custom app upload must be allowed for you) | None – browser only |
| **Developer – scripted / repeatable** | `atk install --file-path .\sap-business-partner.zip --scope Personal` (Agents Toolkit CLI: `npm install -g @microsoft/m365agentstoolkit-cli`, `atk auth login`), or WIQD (Option 2) | CLI |

> 💡 End users never need a CLI: the developer builds the ZIP once, the admin uploads it, and users add the plugin from the Plugins page like any other plugin. For a small test group, `wiqd plugin share --scope users --email …` puts it under *Shared with you* without an admin upload.

> ⚠️ For the Copilot app's own *Plugins → Cowork → Add → Upload*, use the **flat layout from B.3b**, not this standard app package with a nested skill folder.

Optionally check the ZIP first in the [Developer Portal app package validation](https://dev.teams.microsoft.com/tools/store-validation) or with `wiqd plugin validate --mode package --package-file .\sap-business-partner.zip`.

#### B.4 Option 2 – provision and share with WIQD

```powershell
wiqd plugin validate --mode source --env dev
wiqd plugin provision --env dev
wiqd plugin package --env dev
wiqd plugin validate --env dev --mode package
wiqd plugin share --env dev --scope users --email <you@contoso.com>
```

`provision` registers the plugin in the tenant you signed in to and prints install/test links for Copilot Cowork and Microsoft 365 Copilot Chat; `share` puts it under *Shared with me*.

#### B.5 Test in Microsoft 365 Copilot

The following Cowork test uses the configured sample from B.3b. It demonstrates the plugin connection, the `PATCH` update, and an **additional read after the update** to verify the saved data.

**Upload and connect.** Open **Plugins → Cowork → Add → Upload**, select your configured flat ZIP, and choose **Only you** for the first test → **Publish**:

![Cowork: publish the uploaded sample for Only you](images/08/123-cowork-publish-personal.png)

Open **SAP Business Partner** and connect **SAP Business Partner - Integration Suite**. Sign in through XSUAA → IAS → Entra ID. The plugin details then show **Connected**:

![Cowork: SAP Business Partner - Integration Suite connection is Connected](images/08/124-cowork-connector-connected.png)

**Read first.** Start a **Cowork** conversation and ask:

> Show me the last 10 created business partners

Cowork calls `get_A_BusinessPartner` with `top = 10`, orders by `CreationDate desc, CreationTime desc`, selects the relevant fields, and displays the partners. Approve the read if prompted.

**Update with confirmation.** Choose a designated non-production partner and record its current values so you can restore them afterwards. In this example, partner `1000300` is a **person**. The request is:

> Can you update 1000300 to Holger Bruchelt - Test

Cowork identifies the person's name fields, proposes `FirstName = Holger` and `LastName = Bruchelt - Test`, and asks permission to call **`patch_A_BusinessPartner_BusinessPartner`**. Review the partner number and proposed values before approving. For an organization, use `OrganizationBPName1` instead; don't set the computed `BusinessPartnerFullName`.

![Cowork: PATCH tool permission showing partner 1000300 and the proposed first and last names](images/08/125-cowork-patch-permission.png)

**Read back to verify — not just update and assume success.** After the PATCH call, Cowork makes a **separate `get_A_BusinessPartner_BusinessPartner` call for the same partner**. The permission card shows the fields requested for verification: `FirstName`, `LastName`, `BusinessPartnerFullName`, `LastChangeDate`, `LastChangeTime` and `LastChangedByUser`, along with the partner number.

![Cowork: additional GET after PATCH to read the name and change information back from SAP](images/08/126-cowork-read-back-permission.png)

Cowork then compares the returned values with the requested changes and reports the before/after names. The response explicitly says it checked the record afterwards to confirm the change was saved, and reports SAP user **`HOBRUCHE`** as the changer:

![Cowork: verified before and after names, with the change recorded under the signed-in SAP user](images/08/127-cowork-update-verified.png)

> **The important pattern is read → confirm → PATCH → read again → compare.** A successful update can have an empty response body; it doesn't by itself prove the intended values were saved. The included skill requires the additional read and instructs Cowork to report a failed verification if the read fails or the values differ, rather than claiming success. SAP authorizations and host tool permissions remain the enforcement.

Check that the tool cards name this plugin's `patch_A_BusinessPartner_BusinessPartner` and `get_A_BusinessPartner_BusinessPartner`. For backend tracing, correlate the request with the Integration Suite message monitor for `/bp-mcp` and the backend call in Cloud Connector. Restore the demo record after testing.

> 💡 **Confirmations in Cowork:** Cowork decides from the MCP tool annotations (`readOnlyHint`, `destructiveHint`) whether a call needs the user's confirmation; tools without annotations are treated as destructive. The tools generated by Integration Suite don't carry annotations, so expect confirmations for the read tools too (rolled out progressively for non-Microsoft MCP servers).

> 💡 Alternative for a single agent: a **declarative agent** with an MCP action (*Agents Toolkit → Declarative Agent → Add an Action → Start with an MCP Server → OAuth (with static registration)*). It uses the same XSUAA client and the same Teams redirect URI.

---

# Part F – Reference

## Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| Destination not listed under *Discoverable Systems* | `systemType = gateway` label missing, or authentication isn't Basic | Labels / authentication on the discovery destination |
| Discoverable system listed but no services | Wrong `pathPrefix` / `serviceCollectionUrl`, Cloud Connector path not exposed, missing catalog authorization | Catalog URL, Cloud Connector access control, `SU53` |
| Runtime destination not offered in step 4.3 | `IntegrationCell.Include` label missing | Destination labels |
| "ID is already in use" | An artifact with the same ID exists in the package | Use a unique name / ID |
| Red error on the incoming ODATA2 connection | API base path ends with `/` | Remove the trailing slash |
| Sign-in shows an **IAS password prompt** instead of Entra ID | Default identity provider of the IAS application is *Identity Authentication* | Step 8.1 |
| `403` *"User doesn't have the authorization to perform this operation"*, token `scope` only `openid uaa.user`, `xs.rolecollections` empty | No role collection with `API.invoke` for this user | Step 11 |
| `403` although the token contains `…API.invoke` | Policy change not deployed yet, or Bruno still sends an old token | Redeploy, clear Bruno cookies, get a new token |
| `401` from S/4HANA, Cloud Connector *User* = Entra subject (`ifvTMv…`) | Identity Federation is off, so IAS forwards the Entra `sub`; the application-level Subject Name Identifier is ignored | Subject Name Identifier on the **corporate identity provider** (step 8.2), delete the shadow user, re-assign role collections |
| `403` right after a role collection or group mapping change, although the token contains the role collection | Authorization result cached in Integration Suite | Wait a few minutes and retry |
| Initial intermittent `401` from S/4HANA, despite a user being visible in Cloud Connector (**resolved**) | Cause not confirmed; the issue stopped without a configuration change | No workaround needed in the current setup: the issue has not recurred, and multi-user testing works. Historical traces are retained in the collapsible section below |
| `xs.saml.groups` present, but `xs.rolecollections` empty | User Groups value in the role collection doesn't match a group object ID in the token, or the wrong identity provider was selected | Step 11, option A |
| Copilot Studio connection: XSUAA shows *Client id must not be empty* after the login | The tool's Authorization URL already has a query string (`?login_hint=…`); Copilot Studio appends its parameters without merging | Use the plain `…/oauth/authorize` URL: edit the custom connector (*Security*) or recreate the MCP tool (see the collapsible section below) |
| `401` from S/4HANA, **empty** user in the Cloud Connector (update / OData receiver) | External OAuth (OIDC) authentication policy: no Principal Propagation on the write path (current Integration Suite limitation) | For updates and creates, use the default policy (step 9); read-only APIs can stay on the external IdP |
| `401` from S/4HANA, e-mail visible in the Cloud Connector | `CERTRULE` mapping or user authorizations in S/4HANA | `CERTRULE`, `SU53` |

**Where does the error come from?** Integration Suite answers with a short JSON body (about 100 bytes, `"code": "forbidden"`). Errors from S/4HANA carry the headers `sap-system: PM4` and `www-authenticate: Basic realm=…`.

Screenshots of the errors above:

<details>
<summary>IAS password prompt (wrong default identity provider)</summary>

![IAS password prompt instead of Entra ID](images/08/31-ias-password-prompt-wrong-default-idp.png)

</details>

<details>
<summary>403 – token without API.invoke and without role collection</summary>

![403 with empty role collections](images/08/32-bruno-403-no-role-collection.png)

</details>

<details>
<summary>Cloud Connector shows the Entra subject instead of the e-mail</summary>

![Cloud Connector with the Entra subject as user](images/08/34-cloud-connector-entra-subject-propagated.png)

The matching shadow user in the subaccount is created with the Entra subject as its name:

![BTP shadow user named after the Entra subject](images/08/44-btp-shadow-user-entra-subject.png)

</details>

<details>
<summary>403 right after the group mapping (cached authorization)</summary>

![403 although the token already contains the group](images/08/42-bruno-403-right-after-group-mapping.png)

</details>

<details>
<summary>Copilot Studio: XSUAA shows "Client id must not be empty" after the login</summary>

After the Entra login, the sign-in window shows *Authorization Request Error – Client id must not be empty*:

![XSUAA: Authorization Request Error – Client id must not be empty](images/08/93-xsuaa-client-id-must-not-be-empty.png)

**Cause:** the tool's Authorization URL contains a query string, typically `?login_hint=…` copied from the Bruno setup. Copilot Studio appends its own parameters (`client_id`, `redirect_uri`, `state`, …) without merging them into the existing query string, so XSUAA doesn't receive the client ID. Bruno merges the parameters, which is why the same URL works there.

**Fix:** set the Authorization URL to the plain `https://<subdomain>.authentication.<region>.hana.ondemand.com/oauth/authorize`:

- **Edit the generated connector** (keeps the redirect URL): Power Apps (same environment) → **Custom connectors** → *SAP Business Partner - CIS* → **Edit → Security** → *Authorization URL* → **Update connector**. Then create the connection again.
- **Or delete and recreate the MCP tool** in Copilot Studio. The redirect URL can change, so update the Redirect-uris of the instance (step 17.3) again.

If the subaccount then shows its identity provider chooser, choose the IAS tenant, or make IAS the only identity provider available for user logon in the subaccount's trust configuration.

</details>

<details>
<summary>Intermittent 401 from S/4HANA: analysis (resolved)</summary>

> **Outcome:** the next day all calls returned `200` without any change. The issue has not recurred, and subsequent multi-user testing works. It is considered resolved. The cause was not confirmed; the notes and screenshots below describe the initial investigation, not a current issue or required workaround.


![Cloud Connector request details: 401 for the same user, 8 ms, fewer bytes sent](images/08/47-cloud-connector-request-401-intermittent.png)

During the investigation, turning client cookies off in Bruno (*Preferences → General*) did not eliminate the `401`:

![Bruno preferences: Store and Send Cookies automatically turned off](images/08/48-bruno-cookies-off.png)

![Bruno: 401 from S/4HANA without any client cookie (pre-request script clears the jar)](images/08/49-bruno-401-without-client-cookies.png)

`SICF` *Logon Data*: the OData namespace node and the working MCP node both use the *Standard* procedure, so they aren't the difference:

![SICF /sap/opu/odata/sap: Standard logon procedure](images/08/50-sicf-opu-odata-sap-logon-standard.png)

![SICF /sap/zmcp2: Standard logon procedure](images/08/51-sicf-zmcp2-logon-standard.png)

The leaf service node is *Standard* as well, with no fixed client or user:

![SICF leaf node API_BUSINESS_PARTNER: Standard logon procedure](images/08/52-sicf-api-business-partner-leaf-logon-standard.png)

Adding `sap-client=400` to the URL also did not eliminate the alternating `401` and `200` responses at the time:

![Bruno timeline: 401 with ?sap-client=400](images/08/53-bruno-sap-client-400-still-401.png)

![Bruno timeline: 200 with ?sap-client=400](images/08/54-bruno-sap-client-400-200.png)

The `401` body is S/4HANA's generic logon error page ("Anmeldung fehlgeschlagen", *401 Nicht autorisiert*). It doesn't show the reason:

![Bruno: generic 401 logon error page from S/4HANA](images/08/55-bruno-401-body-generic-logon-error.png)

**What the ICM trace showed.** A failing backend request looked like this (shortened):

```http
GET /sap/opu/odata/sap/API_BUSINESS_PARTNER/ HTTP/1.1
x-csrf-token: fetch
sap-connectivity-scc-location_id: PM4-Sydney
host: pm4.internal.ssl:44301
cookie: sap-ssolist=O2M9c2FwaWRlczFkYl9QTTRfMDFfNDAw; sap-usercontext=sap-client=400;
ssl_client_cert: MIIE5DCC…   (CN=<user e-mail>, issuer: Cloud Connector PM4 Principal Propagation CA)
```

The ICM accepted the forwarded certificate ("Accept trusted forwarded certificate … COPY_CERTHEADER_TO_MPI"), but the ABAP logon rejected the request within milliseconds. A working MCP Router call sent the same kind of certificate, but **no cookies**. `sap-ssolist` decoded to `;c=sapides1db_PM4_01_400`: the list of servers that had rejected a logon ticket from this client.

These observations prompted an investigation into runtime state and backend cookies, but did not establish the cause. No cookie-removal policy or system-wide SSO setting change is needed for the working setup described in this guide.

</details>

---

## Default (XSUAA) vs. external IdP – when to use which

Both variants sign the user in through IAS → Entra ID and can propagate the user to S/4HANA. The deciding difference today is **writes**:

| Aspect | External OAuth (OIDC) with IAS | Default (XSUAA) – this guide |
|---|---|---|
| Principal Propagation – **read** | ✅ | ✅ |
| Principal Propagation – **update / create** | ❌ Not supported today (no user on the write path, `401`). Current Integration Suite limitation | ✅ (step 13, step 16, step 17) |
| Token issuer for the client | IAS | Subaccount XSUAA (sign-in still via IAS → Entra ID) |
| Client credentials | IAS application | Process Integration Runtime instance or Developer Hub |
| API policies | External OIDC settings (well-known URL, audience, claim keys) | Defaults (`API.invoke`) |
| Who may call the API | Whatever the authorization policy checks. With `tid` as scope key: everyone in the Entra tenant. Use a groups or role claim for finer control | Only users with the role collection (mapped from an Entra group) |
| Token reuse from other apps | Configure the audience check, otherwise tokens of other IAS apps may pass | Scope and audience are bound to the Integration Suite application |
| User administration in BTP | None | Role collection once; shadow users are created automatically |

**Recommendation**

- **Read-only scenarios** (lookups, reporting agents): the external IdP is perfectly fine, and simpler – no Process Integration Runtime instance, no role collection, clients use the IAS application directly. Configure an audience check and restrict access with a group or role claim instead of only `tid`. We're not aware of any other restriction for read-only use.
- **Updates and creates**: use the default policy (XSUAA), as in this guide, until Integration Suite supports Principal Propagation for writes with the external policy.

**Security benefits of either variant over Part 7:** real user identity in S/4HANA (authorizations and change documents per user instead of a shared technical user), and no passwords in the destination.

**Watch out for:**
- Entra Conditional Access and MFA apply at **sign-in**. Issued tokens stay valid until they expire, so keep access and refresh token validity short.
- Rotate and protect client secrets; the Developer Hub makes this easier for the XSUAA variant.
- Clients must use the token endpoints of the chosen issuer: XSUAA for the default policy (Copilot Studio, Teams Developer Portal: generic OAuth 2.0 against XSUAA, not Entra ID directly), IAS for the external policy.

---


## References

- SAP Help – [Create an API Artifact Using a Discoverable System](https://github.com/SAP-docs/btp-integration-suite/blob/main/docs/ISuite_Integrations_APIs/create-an-api-artifact-using-a-discoverable-system-bd5c1f4.md)
- SAP Help – [Configure a BTP Destination for API Discovery from an SAP Gateway System (On-Premise)](https://github.com/SAP-docs/btp-integration-suite/blob/main/docs/ISuite_Integrations_APIs/configure-a-btp-destination-for-api-discovery-from-an-sap-gateway-system-on-premise-7e84b0e.md)
- SAP Help – [Configure a Destination for API Invocation of a Discovered API (On-Premise)](https://help.sap.com/docs/integration-suite/isuite-integrations-and-apis/create-destination-for-api-discovered-from-sap-gateway-system-of-type-on-premise)
- SAP Help – [Create an API Artifact Using a Destination](https://github.com/SAP-docs/btp-integration-suite/blob/main/docs/ISuite_Integrations_APIs/create-an-api-artifact-using-a-destination-a0bdfd4.md)
- SAP Help – [Authorization policy](https://github.com/SAP-docs/btp-integration-suite/blob/main/docs/ISuite_Integrations_APIs/authorization-6658409.md)
- SAP Help – [Invoke an API Artifact by Obtaining Credentials through Process Integration Runtime](https://help.sap.com/docs/integration-suite/isuite-integrations-and-apis/invoke-api-artifact-by-obtaining-api-credentials-through-process-integration-runtime?locale=en-US)
- SAP Community – [Principal Propagation for MCP Servers – SAP Integration Suite to SAP S/4HANA On-Premise](https://community.sap.com/t5/technology-blog-posts-by-sap/principal-propagation-for-mcp-servers-sap-integration-suite-to-sap-s-4hana/ba-p/14488140)
- SAP Help – [Configure an MCP Server Created from an API Artifact](https://help.sap.com/docs/integration-suite/isuite-integrations-and-apis/govern-and-manage-mcp-server-created-from-api-artifact?locale=en-US)
- SAP Community – [MCP Servers on SAP Integration Suite: Build Your First MCP Server from an API](https://community.sap.com/t5/integration-blog-posts/mcp-servers-on-sap-integration-suite-build-your-first-mcp-server-from-an/ba-p/14441034)
- Microsoft Learn – [Configure remote MCP servers for Microsoft 365 Copilot plugins](https://learn.microsoft.com/en-us/plugins/configure-plugin-mcp-servers)
- Microsoft Learn – [Configure OAuth 2.0 authentication for plugins](https://learn.microsoft.com/en-us/microsoft-365/copilot/extensibility/plugin-authentication-oauth)
- Microsoft Learn – [Build a plugin for a declarative agent from an MCP server](https://learn.microsoft.com/en-us/microsoft-365/copilot/extensibility/build-mcp-plugins)
- This series: [Part 3 – SAP IAS](03-sap-ias.md) · [Part 4 – Principal Propagation](04-principal-propagation.md) · [Part 7 – Business Partner updates (URL-based)](07-business-partner-updates.md)
