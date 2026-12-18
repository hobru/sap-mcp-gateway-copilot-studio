# SAP × Microsoft Copilot Studio — MCP Gateway guides

A step-by-step series on connecting **Microsoft Copilot Studio** to SAP through the **MCP Gateway** on SAP Integration Suite — one of two integration architectures explicitly **endorsed by SAP** in the [SAP API Policy](https://help.sap.com/doc/sap-api-policy/latest/en-US/API_Policy_latest.pdf). (find more details in the SAP Architecture Center [here](https://architecture.learning.sap.com/docs/ref-arch/d2e34e))

Each part builds on the previous one. In Parts 1–3 the MCP server stays the same (the public **Star Wars API**, same exposed tools) and what changes is **how identity flows to SAP**; Part 4 keeps that identity chain and swaps the **backend** for **your own on-premise SAP system**, running each call as the **real ABAP user**. Part 5 scales the **Part 3** IAS pattern from one hand-built connector to **all 21** SAP MCP Gateway connectors, created unattended. Part 6 takes a **different, lighter architecture**: the MCP server runs **inside your ABAP system** (the [`abap-ai/mcp2`](https://github.com/abap-ai/mcp2) SDK), fronted by the [BTP Router app](https://github.com/hobru/CAP-Routing-App) for the **same** SSO + principal-propagation chain.

Part 7 returns to Integration Suite and adds the missing write path. A URL-based **OData API artifact** calls `API_BUSINESS_PARTNER` with a dedicated SAP communication user stored in Integration Suite security material and handles the backend CSRF-token exchange. The caller still uses the established Entra ID-federated IAS sign-in, while the MCP client never handles SAP credentials, cookies, or CSRF tokens.

**Part 8 brings it all together: a full end-to-end SSO update scenario.** From Copilot Studio sign-in to the Business Partner change in S/4HANA, calls execute as the **signed-in user's mapped SAP user**, with that user recorded in the change history. It replaces the public backend URL and shared communication user with **BTP destination discovery**, **Cloud Connector**, and **Principal Propagation**. **XSUAA** issues the token after sign-in via IAS federated to Entra ID; the OData receiver handles CSRF for updates. The chapter also describes a Microsoft 365 Copilot plugin with a skill.

**Part 9 moves to RFC purchase-order BAPIs:** start with a configured-user RFC destination and one read tool, configure OAuth, then switch the same MCP server to principal propagation before adding create and update. Test each stage in Bruno before connecting Copilot Studio. Contextual collapsible sections explain initial connectivity, OAuth, and the complete SNC/SSO setup, including CryptoLib/PSE commands. Screenshots cover the setup, Bruno tests, Copilot onboarding, a Copilot read-tool trace, and a response reporting an update; explicit confirmation, independent persistence checks, and per-user identity verification remain required gates.

> The principal-propagation / SSO steps shown here aren't limited to the MCP Gateway — the same identity chain (SAP IAS → Cloud Connector → X.509 → real ABAP user) applies to **any service running on SAP BTP** that fronts an on-premise backend. Using **SAP API Management** (with the **Integration Cell**) instead of the MCP Gateway would be another obvious choice.

| # | Guide | What it adds | Identity at the gateway | Video |
|---|---|---|---|---|
| 1 | [MCP Gateway on SAP Integration Suite](./guides/01-integration-suite.md) | Build the MCP server; connect via **Azure API Management** using `client_credentials` | Shared technical account | [▶️ watch](https://youtu.be/1m12OVONavA) |
| 2 | [User authentication with Microsoft Entra ID](./guides/02-entra-id.md) | **OAuth 2.0 authorization code** with Entra ID; connect **directly** to the gateway | Real user — **Entra ID** | [▶️ watch](https://www.youtube.com/watch?v=jE-qlg2vZ6I) |
| 3 | [User authentication with SAP IAS (federated to Entra ID)](./guides/03-sap-ias.md) | **SAP IAS** issues the token (Entra federated into IAS); the foundation for **on-prem principal propagation** | Real user — **SAP IAS** (SAP-native) | [▶️ watch](https://youtu.be/7Y4TH2DWIoo) |
| 4 | [On-prem principal propagation to your own SAP backend](./guides/04-principal-propagation.md) | Swap SWAPI for **your on-prem SAP** (`API_BUSINESS_PARTNER`) via **Cloud Connector** — a Basic-Auth foil, then **end-to-end X.509 principal propagation** | Real user — **SAP IAS**, propagated to the **real ABAP user** on-prem | [▶️ watch](https://youtu.be/x64gVHRdVMQ) |
| 5 | [Bulk connector automation](./guides/05-bulk-connector-automation.md) | Automate creating all 21 Copilot Studio MCP connectors for the SAP MCP Gateway endpoints via `pac connector create` (OAuth + custom C# script embedded in one call) | Real user — **SAP IAS** (same chain as Part 3) | — |
| 6 | [Your own ABAP MCP server (`zmcp2`) via the BTP Router](./guides/06-abap-mcp-server-btp-router.md) | Run the MCP server **inside ABAP** ([`abap-ai/mcp2`](https://github.com/abap-ai/mcp2)) and front it with the [BTP Router](https://github.com/hobru/CAP-Routing-App) — a lighter alternative to the Integration Suite MCP Gateway | Real user — **SAP IAS**, propagated to the **real ABAP user** on-prem | [▶️ watch](https://youtu.be/az4TIbpmMFI) |
| 7 | [Business Partner updates through an OData API artifact](./guides/07-business-partner-updates.md) | Use a URL-based OData receiver with stored backend credentials and automatic **CSRF-token handling**, prove GET + PATCH, then expose both as MCP tools | Real user at the gateway; dedicated **SAP communication user** in the backend | [▶️ watch](https://www.youtube.com/watch?v=jP9r2HfOgyI) |
| 8 | [Full end-to-end SSO updates via a BTP destination](./guides/08-business-partner-api-via-destination.md) | **Full end-to-end SSO update scenario:** Copilot Studio → MCP → OData API → Cloud Connector → S/4HANA, with reads and writes as the signed-in user | Real user — **XSUAA**, sign-in via **IAS → Entra ID**, propagated to the **real ABAP user** on-prem | — |
| 9 | [One RFC MCP server for purchase-order read, create, and update](./guides/09-purchase-orders-rfc-mcp.md) | **RFC** SNC setup and three **BAPI tools** on one server; Bruno tests, Copilot onboarding, read/update examples, and write safeguards | **XSUAA**, sign-in via **IAS → Entra ID**, propagated through **RFC SNC / X.509** to the mapped SAP user | — |

## Where to start

- 🚀 **New here?** Begin with **[Part 1](./guides/01-integration-suite.md)** to build the MCP server, then follow the series in order.
- 🔑 **Already have the MCP server?** Jump to **[Part 2](./guides/02-entra-id.md)** (Entra ID) or **[Part 3](./guides/03-sap-ias.md)** (SAP IAS).
- 💡 **Which sign-in path should you choose?** Both give you *user context* at the gateway, but only the **IAS** token from Part 3 supports on-prem principal propagation.
- 🔗 **Want end-to-end user identity into your own SAP backend?** **[Part 4](./guides/04-principal-propagation.md)** builds directly on Part 3 — same front door, real on-prem execution as the signed-in user.
- ⚙️ **Want to run the MCP server inside ABAP instead?** **[Part 6](./guides/06-abap-mcp-server-btp-router.md)** uses the [`abap-ai/mcp2`](https://github.com/abap-ai/mcp2) SDK plus the [BTP Router](https://github.com/hobru/CAP-Routing-App) — a fast, lighter path for trials and PoCs that reuses the same identity chain.
- ✏️ **Want to add updates while keeping user sign-in at the gateway?** **[Part 7](./guides/07-business-partner-updates.md)** reuses the Entra ID-federated IAS authentication from Part 3, uses stored credentials for the backend call, and delegates CSRF-token handling to a URL-based OData API artifact.
- 🛡️ **Want the full end-to-end SSO update scenario?** **[Part 8](./guides/08-business-partner-api-via-destination.md)** connects Copilot Studio to S/4HANA for reads and updates as the real SAP user, using catalog discovery, XSUAA-based sign-in and Principal Propagation through Cloud Connector — without a public backend URL or shared runtime SAP user.
- 📦 **Want purchase-order tools backed by RFC/BAPIs?** **[Part 9](./guides/09-purchase-orders-rfc-mcp.md)** builds one MCP server for read, create, and update, starting with a configured-user baseline before adding SNC/X.509 principal propagation and Copilot Studio.

## Supporting artifacts

- [`swapi-openapi-301.yaml`](./openapi/swapi-openapi-301.yaml) — the OpenAPI 3.0.1 spec used to generate the MCP server (Parts 1–3).
- [`custom-connector-script.csx`](./scripts/custom-connector-script.csx) — C# fix for the `Content-Type: application/json; charset=utf-8` rejection in the auto-created custom connector (Parts 2–3).
- [`entra-id-auth.http`](./http/entra-id-auth.http) — REST Client snippets for the Entra ID OAuth flow (Part 2).
- [`verify-step1-discovery.http`](./http/verify-step1-discovery.http) · [`verify-step2-ias-token.http`](./http/verify-step2-ias-token.http) — REST Client snippets to verify the IAS flow (Part 3).
- [`api-business-partner-simple.yaml`](./openapi/api-business-partner-simple.yaml) — the tested, focused OpenAPI contract recommended for Business Partner MCP tools (Parts 4 and 7).
- [`api-business-partner-full.yaml`](./openapi/api-business-partner-full.yaml) — the sanitized full-scope `API_BUSINESS_PARTNER` export for reference; do not expose every operation as MCP tools without a deliberate authorization review.
- [`principal-propagation.http`](./http/principal-propagation.http) — REST Client snippets to verify the backend (Basic-Auth foil) and the gateway calls (Part 4).
- [`business-partner-updates.http`](./http/business-partner-updates.http) — REST Client sequence for reading through the OData API artifact, updating one demo BP, and reading it back with an IAS user token while Integration Suite authenticates separately to SAP (Part 7).
- [`Generate-Connectors.py`](./scripts/Generate-Connectors.py) — generates per-connector `apiDefinition` / `apiProperties` / `settings` files for all 21 endpoints (Part 5).
- [`Deploy-Connectors.ps1`](./scripts/Deploy-Connectors.ps1) — bulk `pac connector create` with `-Only` / `-Area` / `-Solution` and a secure IAS-secret prompt (Part 5).
- [`Collect-Redirects.ps1`](./scripts/Collect-Redirects.ps1) — optional: list connector redirect URLs (Part 5).
- [`integration-packages/`](./integration-packages/) — importable SAP Integration Suite content packages — example Sales / Finance / Procurement MCP Gateway flows, 1:1 with the 21 connectors (Part 5).
- [`architecture-pp-flow.svg`](./assets/architecture-pp-flow.svg) — sequence diagram of the Part 4 end-to-end principal-propagation authentication flow.
- [`architecture-bp-sso-update.svg`](./assets/architecture-bp-sso-update.svg) — Part 8 sign-in and runtime architecture, from Copilot clients to S/4HANA updates as the real user ([editable Excalidraw source](./assets/architecture-bp-sso-update.excalidraw)).
- [Cowork sample packages and setup](./examples/sap-business-partner/README.md) — downloadable ZIP templates with placeholders, manifest, icons, tool descriptions and a skill for **confirm → update → read back → verify** (Part 8).

> The `.http` files ship with **placeholders only** — never commit real client secrets or authorization codes.

## License

Licensed under the [MIT License](./LICENSE).
