# Peppol BIS 3.0 (v3.1.0) & German XRechnung 3.0.2 JSON-to-UBL 2.1 Toolkit

Stateless developer CLI, sample fixtures, and **n8n / Stripe / GitHub Actions** templates for European **CEN EN 16931** B2B e-invoicing mandates (**Germany Jan 2027 XRechnung / ZUGFeRD**, **Belgium B2B Peppol 0208**, **France Factur-X / UBL**).

- **1-Click Live Browser Compiler & XML Auditor**: [https://invoicespec-edge.pages.dev](https://invoicespec-edge.pages.dev)
- **Get Instant `$9/mo` Edge API Key (2,500 calls/mo · Zero Data Retention)**: [Subscribe via Polar.sh (`$9/mo`)](https://buy.polar.sh/polar_cl_oB1D7unAGjreCKltt7Zbsk95pKOgMaBj337IT3h3v8h)

## Why Developers Use InvoiceSpec Edge Instead of €50–€495/mo Enterprise Gateways

| Capability | Legacy E-Invoice APIs | DIY Open-Source Java phive / KoSIT | **InvoiceSpec Edge (`$9/mo`)** |
| :--- | :--- | :--- | :--- |
| **Monthly Cost** | €50 – €495 / mo + setup fee | JVM server RAM ($15–$40/mo VPS) | **`$9 / month` flat (Cancel anytime)** |
| **GDPR / Data Retention** | Stores customer invoices (DPA required) | Self-hosted maintenance burden | **100% Stateless Edge (`0 bytes` stored)** |
| **Semi-Annual Rule Updates** | Manual contract tiers | Breaks every May & Nov OpenPeppol release | **Auto-updated (Peppol v3.1.0 & KoSIT 3.0.2)** |
| **JSON -> UBL 2.1 Compiler** | Complex XML mapping required | Validation only (no JSON compiler) | **`POST /api/v1/convert` from Stripe/ERP JSON** |

## 30-Second Quickstart

```bash
git clone https://github.com/ballostark-wq/peppol-xrechnung-ubl-toolkit.git
cd peppol-xrechnung-ubl-toolkit

# 1) Offline structural pre-check (Free)
node bin/invoicespec.mjs precheck fixtures/xrechnung-de-2027.json

# 2) Full EN 16931 + BR-DE-01..26 Schematron validation & UBL 2.1 XML compilation
node bin/invoicespec.mjs convert fixtures/xrechnung-de-2027.json --key ISPEC-YOUR-KEY
```

### Related Zero-Retention Developer & CFO Tools by BalloStark Labs
- **[MoR Payout & SaaS Tax CSV Studio](https://mor-payout-pro.pages.dev)** — Compare Polar vs. Paddle vs. Lemon Squeezy vs. Stripe fees & reconcile multi-platform VAT CSVs locally.
- **[CleanTable Pro](https://cleantable-pro.pages.dev)** — Convert complex merged `rowspan`/`colspan` HTML financial tables into Excel UTF-8 BOM CSV & Notion Markdown locally.
- **[SafeShare Mask Pro](https://safeshare-mask-pro.pages.dev)** — Blur or replace Stripe revenue, emails & `sk_live` API keys with demo dummy data during screen shares.
