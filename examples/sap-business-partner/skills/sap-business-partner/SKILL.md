---
name: sap-business-partner
description: |
  Searches, reads and updates SAP S/4HANA business partners as the signed-in user
  through the SAP Business Partner connector. Use when the user asks to "find a
  business partner", "show business partner 10102", "who changed this partner",
  "rename the business partner", "change the search term" or similar requests
  about SAP customers, suppliers or business partners.
metadata:
  author: Holger Bruchelt
  version: "1.0"
---

# SAP Business Partner

## What this skill does

Works with business partners in SAP S/4HANA (API_BUSINESS_PARTNER) through the
SAP Business Partner MCP connector. Every call runs in SAP as the signed-in user,
so SAP authorizations and the change history apply to that user.

## Tools

- `get_A_BusinessPartner` – search partners. Always set `top` (20 or less) and
  `select` only the fields you need, e.g. BusinessPartner, BusinessPartnerFullName,
  BusinessPartnerCategory, SearchTerm1. Filter example:
  `substringof('Contoso',BusinessPartnerFullName)`.
- `get_A_BusinessPartner_BusinessPartner` – read one partner by its number
  (`BusinessPartner`, a string such as "10102").
- `patch_A_BusinessPartner_BusinessPartner` – change central data of one partner.

## Workflow for reading

1. If the user gives a number, read the partner with
   `get_A_BusinessPartner_BusinessPartner`. Otherwise search with
   `get_A_BusinessPartner` and let the user pick if there are several hits.
2. Show the result as a table: number, name, category (1 = person,
   2 = organization, 3 = group), grouping, search terms, last changed by and on.

## Workflow for changes

1. Read the partner first and show the current values of the fields to change.
2. Show the planned change (old → new) and ask the user to confirm.
   Never change data without an explicit confirmation.
3. Call `patch_A_BusinessPartner_BusinessPartner` with `BusinessPartner` and
   `requestBody: { "d": { <only the fields to change> } }`.
   - An organization's name is `OrganizationBPName1` (and `OrganizationBPName2`).
     For a person (`BusinessPartnerCategory = 1`), use `FirstName` and `LastName`.
     `BusinessPartnerFullName` can't be set directly.
   - Send only the fields that change. Never send read-only fields such as
     CreatedByUser, LastChangedByUser, LastChangeDate or ETag.
4. Make a separate call to `get_A_BusinessPartner_BusinessPartner` after the
   update. Compare the returned field values with the confirmed changes and
   report the verified values and `LastChangedByUser`. An empty successful
   update response alone is not verification. If the read fails or the values
   differ, explicitly report that verification failed; do not claim success
   or automatically repeat the update.

## Errors

- 401/403: the user isn't allowed to read or change this partner in SAP. Say so;
  don't retry with other tools.
- 400: show the SAP error message and which field caused it.
