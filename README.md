# Peppol BIS 3.0 (v3.1.0) & German XRechnung 3.0.2 JSON-to-UBL 2.1 Toolkit (`n8n` + CLI)

Stateless developer CLI, sample fixtures, and **import-ready `n8n` automation workflows** for European **CEN EN 16931** B2B/B2G e-invoicing mandates (**Germany Jan 2027 XRechnung 3.0.2 / ZUGFeRD**, **Belgium B2B Peppol `0208`**, **France Factur-X / UBL**).

- **1-Click Live Browser Compiler & XML Auditor**: [https://invoicespec-edge.pages.dev](https://invoicespec-edge.pages.dev)
- **Get Instant `$9/mo` Edge API Key (2,500 calls/mo · Zero Data Retention)**: [Subscribe via Polar.sh (`$9/mo`)](https://buy.polar.sh/polar_cl_oB1D7unAGjreCKltt7Zbsk95pKOgMaBj337IT3h3v8h)

## Ready-to-Import `n8n` Workflows (`Workflows -> Import from File`)

1. **[`integrations/n8n-stripe-to-xrechnung.json`](integrations/n8n-stripe-to-xrechnung.json)** — Listens to Stripe `invoice.paid` webhooks, normalizes zero-decimal currencies (`KRW`/`JPY`), mixed VAT (`19%` + `7%`), and `BR-27` discount lines, compiles/validates OASIS UBL 2.1 XML via `InvoiceSpec Edge`, and packages a binary `.xml` attachment (with Slack/Ops error routing on `422` Schematron findings). Includes pinned test payload!
2. **[`integrations/n8n-ubl-xml-inbound-auditor.json`](integrations/n8n-ubl-xml-inbound-auditor.json)** — Audits inbound vendor UBL `<Invoice>` & `<CreditNote>` (`381`) XMLs against `PEPPOL-COMMON-R062`, `BR-DE-15/16`, `BR-CO-14`, and ISO 7064 `IBAN-MOD97` before posting normalized JSON to your ERP.
3. **[`docs/TROUBLESHOOTING-EN16931-XRECHNUNG.md`](docs/TROUBLESHOOTING-EN16931-XRECHNUNG.md)** — Exact JSON/XML fixes for `BR-DE-15`, `BR-DE-16` (`BT-32` Steuernummer `FC`), `BR-27` negative unit prices, `BR-CO-14` mixed-VAT rounding drift, and `PEPPOL-COMMON-R062`.

## Why Developers Use InvoiceSpec Edge Instead of €50–€495/mo Enterprise Gateways

| Capability | Legacy E-Invoice APIs | DIY Open-Source Java phive / KoSIT | **InvoiceSpec Edge (`$9/mo`)** |
| :--- | :--- | :--- | :--- |
| **Monthly Cost** | €50 – €495 / mo + setup fee | JVM server RAM ($15–$40/mo VPS) | **`$9 / month` flat (Cancel anytime)** |
| **GDPR / Data Retention** | Stores customer invoices (DPA required) | Self-hosted maintenance burden | **100% Stateless Edge (`0 bytes` stored)** |
| **Rule Coverage** | Varies by tier | Validation only (no JSON compiler) | **Peppol v3.1.0 + KoSIT 3.0.2 + CreditNote `381` + `BT-32` FC** |
| **JSON -> UBL 2.1 Compiler** | Complex XML mapping required | None | **`POST /api/v1/convert` from Stripe/ERP JSON** |

## 30-Second CLI Quickstart

```bash
git clone https://github.com/ballostark-wq/peppol-xrechnung-ubl-toolkit.git
cd peppol-xrechnung-ubl-toolkit

# 1) Offline structural pre-check (Free)
node bin/invoicespec.mjs precheck fixtures/xrechnung-de-2027.json

# 2) Full EN 16931 + BR-DE-01..26 Schematron validation & UBL 2.1 XML compilation
node bin/invoicespec.mjs convert fixtures/xrechnung-de-2027.json --key ISPEC-YOUR-KEY
```

### Related Zero-Retention Developer & CFO Tools by BalloStark Labs
- **[MoR Payout & SaaS Tax CSV Studio](https://mor-payout-pro.pages.dev)** — Compare Polar vs. Paddle vs. Lemon Squeezy vs. Stripe fees & reconcile multi-platform VAT CSVs locally (`$15` Lifetime).
- **[CleanTable Pro](https://cleantable-pro.pages.dev)** — Convert complex merged `rowspan`/`colspan` HTML financial tables into Excel UTF-8 BOM CSV & Notion Markdown locally ([Chrome Web Store](https://chromewebstore.google.com/detail/cleantable-pro-table-to-c/pnlnbomogjpbdnmbejikleglnnciijjo)).
- **[SafeShare Mask Pro](https://safeshare-mask-pro.pages.dev)** — Blur or replace Stripe revenue, IBANs, emails & `sk_live` API keys with demo dummy data during screen shares ([Chrome Web Store](https://chromewebstore.google.com/detail/safeshare-mask-pro-screen/lmkcnabfnndliggmndhlfkhfainokada)).

## Live Browser Validator & Stateless Edge API

- Interactive Playground & EN 16931 Pre-Flight Validator: https://invoicespec-edge.pages.dev
- Germany 2027 XRechnung 3.0.2 Guide: https://invoicespec-edge.pages.dev/germany-xrechnung-2027-api.html
- Peppol BIS 3.0 JSON-to-UBL Guide: https://invoicespec-edge.pages.dev/peppol-bis-3-json-to-ubl-api.html
