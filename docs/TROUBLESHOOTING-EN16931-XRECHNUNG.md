# EN 16931, Peppol BIS 3.0 (v3.1.0) & German XRechnung 3.0.2 Troubleshooting Guide

Instant diagnostic reference for the 10 most common Schematron & KoSIT rejections in European B2B/B2G e-invoicing (**Germany Jan 2027 mandate**, **Belgium Peppol 0208**, **France Factur-X / UBL**).

- **Test & Fix Any XML/JSON Live in Browser**: [https://invoicespec-edge.pages.dev](https://invoicespec-edge.pages.dev)
- **Stateless Edge Validation & JSON-to-UBL Compiler API (`$9/mo`)**: [Get API Key on Polar.sh](https://buy.polar.sh/polar_cl_oB1D7unAGjreCKltt7Zbsk95pKOgMaBj337IT3h3v8h)

## Top 10 Production Schematron Errors & Exact Fixes

| Rule ID | Business Term | Why Your UBL 2.1 XML Was Rejected | Exact Fix |
| :--- | :--- | :--- | :--- |
| **`BR-DE-15`** | `BT-10` / `0204` | Missing `cbc:BuyerReference` or malformed German `Leitweg-ID` when buyer EAS scheme is `0204`. | Format `BT-10` as `<CoarseRouting>-[<FineRouting>]-<2DigitCheck>` (e.g. `04011000-12345-03`). |
| **`BR-DE-16` / `BR-S-02`** | `BT-31` / `BT-32` | Seller lacks both EU VAT ID (`BT-31`) and local German `Steuernummer` (`BT-32`). | Emit `<cac:PartyTaxScheme>` with `<cbc:ID>VAT</cbc:ID>` (`DE123456789`) OR `<cbc:ID>FC</cbc:ID>` (`27/123/45678` for local/Kleinunternehmer sellers). |
| **`BR-DE-02`** | `BG-6` (`BT-41..43`) | `AccountingSupplierParty/Party/Contact` is missing `Name`, `Telephone`, or `ElectronicMail`. | Populate all 3 fields under `seller.contact` (`name`, `phone`, `email`) on every XRechnung 3.0.2 invoice. |
| **`BR-27`** | `BT-146` | Negative `<cbc:PriceAmount>` emitted on a discount or coupon line (e.g. `-50.00`). | EN 16931 strictly forbids negative unit prices! Use negative `<cbc:InvoicedQuantity>-1</cbc:InvoicedQuantity>` with positive `<cbc:PriceAmount>50.00</cbc:PriceAmount>`, or document-level `<cac:AllowanceCharge>`. |
| **`BR-CO-14` / `BR-CO-15`** | `BT-110` / `BT-112` | `0.01–0.02 EUR` rounding drift on mixed `19%` + `7%` VAT invoices when summing pre-rounded line taxes. | Group line net amounts by `(vat_category, vat_rate)` bucket first, compute `round2(bucketTaxable * rate / 100)` per `<cac:TaxSubtotal>`, then sum subtotals for header `<cbc:TaxAmount>`. |
| **`PEPPOL-COMMON-R062`** | `BT-34` / `BT-49` | Belgian `0208` KBO/BCE enterprise number failed Mod-97 check digit or included `"BE"` prefix. | Strip `"BE"` in `schemeID="0208"` (10 digits starting with `0` or `1`, where `last2 == 97 - (first8 % 97)`). |
| **`PEPPOL-EN16931-R008`** | XML Syntax | Empty self-closing or whitespace-only tag (e.g. `<cbc:DueDate/>` or `<cbc:BuyerReference></cbc:BuyerReference>`). | Omit optional tags completely when values are null/empty. |
| **`BR-CO-13`** | `BT-109` | Document-level `<cac:AllowanceCharge>` discount not subtracted from `TaxExclusiveAmount`. | Enforce `TaxExclusiveAmount = LineExtensionAmount - AllowanceTotalAmount + ChargeTotalAmount`. |
| **`BR-AE-02` / `BR-AE-05`** | `BT-119` | Cross-border EU Reverse Charge (`AE`) line carries non-zero VAT % or missing Buyer VAT ID (`BT-48`). | Set `vat_category: "AE"`, `vat_rate: 0`, `TaxExemptionReasonCode: "VATEX-EU-AE"`, and include both `seller.vat_id` and `buyer.vat_id`. |
| **`BR-DE-19`** | `BT-84` | SEPA Credit Transfer (`PaymentMeansCode = 58`) IBAN failed ISO 7064 Mod-97 checksum. | Pre-validate IBAN via `POST /api/v1/identifiers/check` before generating final UBL XML. |

## Import Ready-to-Run `n8n` Workflows

1. **Stripe `invoice.paid` -> XRechnung 3.0.2 & Peppol UBL 2.1 XML**: [`integrations/n8n-stripe-to-xrechnung.json`](../integrations/n8n-stripe-to-xrechnung.json) (`Workflows -> Import from File` in n8n v1.x — includes pinned test Stripe payload!)
2. **Inbound Supplier UBL 2.1 XML & CreditNote (`381`) Compliance Gate**: [`integrations/n8n-ubl-xml-inbound-auditor.json`](../integrations/n8n-ubl-xml-inbound-auditor.json)
