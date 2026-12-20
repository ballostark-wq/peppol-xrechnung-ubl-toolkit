# Peppol BIS Billing 3.0 & German XRechnung 3.0.2 Offline UBL 2.1 Toolkit

**100% Free & Offline Open-Source CLI + Library (`MIT License` · `No API Key Required` · `Zero Telemetry` · `Zero External Dependencies`)**

Deterministic **JSON-to-OASIS UBL 2.1 XML compiler** and **offline CEN EN 16931 / Peppol BIS Billing 3.0 / German KoSIT XRechnung 3.0.2 business-rule validator**, implemented in **both Python 3 standard library (`peppol_toolkit.py`) and Node.js standard library (`bin/invoicespec.mjs`)**.

Every command in this repository runs **100% locally offline on your machine or CI runner** with zero network calls, zero third-party packages to audit, and zero API keys.


## Instant Zero-Install Execution (`npx` · `uvx` · `pip` — Zero Dependencies)

Run directly from GitHub without cloning or installing any third-party packages:

```bash
# Node.js 18+ (Zero-install one-liner via npx)
npx --yes github:ballostark-wq/peppol-xrechnung-ubl-toolkit --selftest

# Python 3.9+ (Install CLI globally via pipx / uv / pip directly from Git)
pip install git+https://github.com/ballostark-wq/peppol-xrechnung-ubl-toolkit.git
invoicespec-cli --selftest
```

> **Need a Zero-Install Browser Studio, Batch XML Auditor, or Stateless Edge REST/MCP API for Teammates?**
> Companion Web & Edge API Edition: **[https://invoicespec.app](https://invoicespec.app)** — *Free ($0) single-file browser validator · $5 24-Hour Instant Pass (no subscription) · Starter ($9/mo or $79/yr · Save 27%, 2,500 API calls/mo) · Pro Team ($49/mo or $390/yr · Save 34%, up to 5 seats & 24h SLA) · Business Bundle ($149/mo or $1,190/yr · Save 33%, unlimited internal seats & full 4-tool CFO/Privacy suite)*. Key Activation: **[https://invoicespec.app/activate](https://invoicespec.app/activate)** · Support: **[hello@invoicespec.app](mailto:hello@invoicespec.app)**. *(This CLI repository itself remains 100% free, offline, and MIT-licensed forever.)*

## 3-Second Offline Quickstart (No API Key, No `npm install` / `pip install`)

```bash
git clone https://github.com/ballostark-wq/peppol-xrechnung-ubl-toolkit.git
cd peppol-xrechnung-ubl-toolkit

# 1) Run built-in offline compliance self-tests (Python 3 or Node.js)
python3 peppol_toolkit.py --selftest
node bin/invoicespec.mjs --selftest

# 2) Compile JSON -> standards-compliant German XRechnung 3.0 / Peppol BIS 3.0 UBL 2.1 XML locally
python3 peppol_toolkit.py compile fixtures/xrechnung-de-2027.json -o /tmp/invoice.xml
python3 peppol_toolkit.py compile fixtures/peppol-bis3-reverse-charge-ae.json -o /tmp/peppol-ae.xml

# 3) Validate any UBL 2.1 <Invoice> or <CreditNote> XML offline (non-zero exit code on rule violations)
python3 peppol_toolkit.py validate fixtures/xrechnung-de-sample.xml --strict-leitweg
node bin/invoicespec.mjs validate fixtures/xrechnung-de-sample.xml --json

# 4) Offline checksum verification for SEPA IBAN, German Leitweg-ID (Mod 97-10), and Belgian 0208 KBO
python3 peppol_toolkit.py check-id leitweg 04011000-12345-25
python3 peppol_toolkit.py check-id kbo0208 0403170701
python3 peppol_toolkit.py check-id iban DE89370400440532013000
```

## What Runs 100% Locally Offline (MIT Open-Source Core)

1. **Deterministic JSON → OASIS UBL 2.1 XML Compiler (`compile`)**:
   - Emits clean OASIS UBL 2.1 `<Invoice>` (`380`, `384`, `389`) and `<CreditNote>` (`381`) XML with zero empty tags (`PEPPOL-EN16931-R008`).
   - Built-in specification profiles for **German XRechnung 3.0** (`urn:cen.eu:en16931:2017#compliant#urn:xeinkauf.de:kosit:xrechnung_3.0`, ready for the `2027-01-01` German B2B e-invoicing mandate) and **Peppol BIS Billing 3.0** (`urn:cen.eu:en16931:2017#compliant#urn:fdc:peppol.eu:2017:poacc:billing:3.0`).
   - Exact `ROUND_HALF_UP` decimal monetary math (`decimal.Decimal` in Python / `BigInt` cents in Node.js) across mixed VAT buckets (`19%` + `7%`), document/line `AllowanceCharge` (`BG-20`/`BG-21`), Reverse Charge (`AE`), Exempt (`E`), Zero-rated (`Z`), and German `Steuernummer` (`BT-32`, `TaxScheme=FC`).
2. **Offline EN 16931 / XRechnung / Peppol Business-Rule Validator (`validate`)**:
   - Rejects DTD / XXE entity payloads safely before XML parsing.
   - Audits `CustomizationID`/`ProfileID` (`BR-01`), mandatory XRechnung seller contact (`BR-DE-2`, `BR-DE-5..7`), seller VAT/FC tax registration (`BR-DE-16`), `BuyerReference` / `OrderReference` (`BR-DE-15` / `PEPPOL-EN16931-R003`), German **Leitweg-ID** ISO 7064 Mod 97-10 check digits, electronic address `@schemeID` (`PEPPOL-EN16931-R010/R020`), Belgian **KBO/BCE `0208`** Mod-97 checksum (`PEPPOL-COMMON-R062`), non-negative unit prices (`BR-27`), full monetary cross-checks (`BR-CO-10` through `BR-CO-17`), VAT category constraints (`BR-S-*`, `BR-Z-*`, `BR-E-*`, `BR-AE-*`), and SEPA **IBAN** ISO 13616 Mod-97 checksums (`BR-DE-19`).
3. **Python Library API**:
   ```python
   import json
   from peppol_toolkit import compile_ubl_xml, validate_ubl_xml

   payload = json.load(open("fixtures/xrechnung-de-2027.json", encoding="utf-8"))
   ubl_xml = compile_ubl_xml(payload)
   report = validate_ubl_xml(ubl_xml, strict_leitweg=True)
   assert report["valid"], report["errors"]
   ```

## Repository Structure

- `peppol_toolkit.py` — Standalone Python 3 stdlib CLI & importable library (`--selftest`, `compile`, `validate`, `check-id`).
- `bin/invoicespec.mjs` — Standalone Node.js ESM stdlib CLI (`--selftest`, `compile`, `validate`, `precheck`).
- `fixtures/xrechnung-de-2027.json` — Mixed-VAT (`19%` + `7%`) German XRechnung 3.0 B2B/B2G invoice fixture with valid Mod 97-10 Leitweg-ID.
- `fixtures/peppol-bis3-reverse-charge-ae.json` — Cross-border DE → BE (`0208` KBO) Peppol BIS Billing 3.0 Reverse Charge (`AE`) fixture.
- `fixtures/xrechnung-de-sample.xml` — Ready-to-validate OASIS UBL 2.1 XML sample.
- `docs/TROUBLESHOOTING-EN16931-XRECHNUNG.md` — Engineering reference for resolving common EN 16931 & KoSIT rejection codes.
- `integrations/` — Reference `n8n` workflow templates.

## Open-Core Scope & Optional Managed Webhook API

- **Always Free & Local (`MIT` Open-Source)**: Local JSON-to-UBL 2.1 compilation, offline EN 16931 / XRechnung 3.0 / Peppol BIS 3.0 core rule & checksum validation, fixtures, and CI/pre-commit execution require **no account and no API key**.
- **Optional Managed Stateless Edge REST & MCP API ([InvoiceSpec Edge](https://invoicespec.app))**: For no-code/low-code and finance teams (`n8n`, `Make`, `Zapier`, CI/CD, AI agents) needing stateless HTTPS endpoints (`/api/v1/convert`, `/validate`, `/inspect`, `/mcp`), printable PDF/JSON EN 16931 compliance certificates, and multi-seat licensing (`--cloud` opt-in flag; `$5` one-time 24h Pass · Starter `$9/mo` or `$79/yr` · Pro Team `$49/mo` or `$390/yr` · Business Bundle `$149/mo` or `$1,190/yr`; activation at [https://invoicespec.app/activate](https://invoicespec.app/activate), engineering support via [hello@invoicespec.app](mailto:hello@invoicespec.app)).

## Remote MCP Server (Streamable HTTP · Claude Code / Cursor / Official MCP Registry)

Registry ID: **`io.github.ballostark-wq/peppol-xrechnung-ubl-mcp`** (`https://invoicespec.app/mcp`)

Connect any MCP client directly over stateless Streamable HTTP (`validate_en16931_einvoice_xml` + `compile_json_to_peppol_ubl`, `0` bytes retained):

```bash
# Claude Code 1-line remote MCP setup
claude mcp add --transport http peppol-xrechnung-ubl-mcp https://invoicespec.app/mcp
```

**Example MCP Prompts:**
- *"Validate this XRechnung XML against EN 16931 and list every failing business rule with line-level fix guidance."*
- *"Check whether this UBL 2.1 invoice passes Peppol BIS 3.0 mandatory tax and participant ID rules."*
- *"Audit these EU B2B XML invoices for missing mandatory fields before submitting to our Peppol Access Point."*

## License

Released under the [MIT License](LICENSE).
