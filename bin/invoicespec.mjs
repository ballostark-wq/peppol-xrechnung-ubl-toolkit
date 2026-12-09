#!/usr/bin/env node
/**
 * InvoiceSpec Edge CLI — Zero-dependency EU EN 16931 / Peppol v3.1.0 / XRechnung 3.0.2 Helper
 * Live Studio & API Key ($9/mo): https://invoicespec-edge.pages.dev
 */
import fs from "node:fs";

const API_BASE = process.env.INVOICESPEC_API_URL || "https://invoicespec-edge.pages.dev/api/v1";
const args = process.argv.slice(2);
const cmd = args[0] || "help";

function getFlag(name) {
  const i = args.indexOf(name);
  return i >= 0 && args[i + 1] ? args[i + 1] : "";
}

function localPreCheckJson(doc) {
  const inv = doc.invoice || doc;
  const profile = doc.target_profile || "peppol-bis-3.0";
  const issues = [];
  if (!inv.number) issues.push("BR-02: Missing invoice.number (BT-1)");
  if (!inv.issue_date || !/^\d{4}-\d{2}-\d{2}$/.test(inv.issue_date)) {
    issues.push("BR-03: Missing/invalid YYYY-MM-DD invoice.issue_date (BT-2)");
  }
  if (!inv.seller || (!inv.seller.vat_id && !inv.seller.tax_registration_id)) {
    issues.push("BR-DE-16 / BR-S-02: Missing seller.vat_id (BT-31) or seller.tax_registration_id (BT-32 Steuernummer)");
  }
  if (profile === "xrechnung-3.0.2") {
    const c = (inv.seller && inv.seller.contact) || {};
    if (!c.name || !c.phone || !c.email) {
      issues.push("BR-DE-02: XRechnung 3.0.2 mandates seller.contact.{name, phone, email} (BG-6)");
    }
    if (!inv.buyer_reference) {
      issues.push("BR-DE-15: XRechnung 3.0.2 mandates invoice.buyer_reference (BT-10 / Leitweg-ID)");
    }
  }
  if (!inv.buyer || !inv.buyer.endpoint_id) {
    issues.push("PEPPOL-EN16931-R010: Missing buyer.endpoint_id (BT-49)");
  }
  if (!Array.isArray(inv.lines) || inv.lines.length === 0) {
    issues.push("BR-16: Invoice must have at least 1 line item");
  }
  return issues;
}

async function main() {
  if (cmd === "help" || cmd === "--help" || cmd === "-h") {
    console.log([
      "InvoiceSpec Edge CLI (EN 16931 · Peppol BIS 3.0 v3.1.0 · Germany XRechnung 3.0.2)",
      "",
      "Commands:",
      "  node bin/invoicespec.mjs precheck fixtures/xrechnung-de-2027.json   (Offline structural pre-check)",
      "  node bin/invoicespec.mjs convert  fixtures/xrechnung-de-2027.json --key ISPEC-XXXX",
      "  node bin/invoicespec.mjs validate invoice.xml --key ISPEC-XXXX",
      "",
      "Interactive Browser Studio : https://invoicespec-edge.pages.dev",
      "Get $9/mo Developer API Key: https://buy.polar.sh/polar_cl_oB1D7unAGjreCKltt7Zbsk95pKOgMaBj337IT3h3v8h"
    ].join("\n"));
    return;
  }

  const file = args[1];
  if (!file || !fs.existsSync(file)) {
    console.error("Error: Input file not found ->", file || "(none)");
    process.exit(1);
  }
  const raw = fs.readFileSync(file, "utf8");

  if (cmd === "precheck") {
    const parsed = JSON.parse(raw);
    const issues = localPreCheckJson(parsed);
    if (issues.length === 0) {
      console.log("[LOCAL PRECHECK PASS] Core BT/BR-DE fields present. Run `convert --key ISPEC-...` for full Schematron validation & UBL 2.1 XML compilation.");
      console.log("Get an instant $9/mo API key -> https://buy.polar.sh/polar_cl_oB1D7unAGjreCKltt7Zbsk95pKOgMaBj337IT3h3v8h");
      return;
    }
    console.error("[LOCAL PRECHECK FAIL]", issues);
    process.exit(2);
  }

  const key = getFlag("--key") || process.env.INVOICESPEC_KEY || "";
  if (!key) {
    console.error("Missing API key. Pass `--key ISPEC-...` or set INVOICESPEC_KEY.");
    console.error("Subscribe for $9/mo (2,500 stateless Edge calls/mo, cancel anytime): https://buy.polar.sh/polar_cl_oB1D7unAGjreCKltt7Zbsk95pKOgMaBj337IT3h3v8h");
    process.exit(1);
  }

  const endpoint = cmd === "convert" ? "/convert" : "/validate";
  const payload = cmd === "convert" ? JSON.parse(raw) : { xml: raw };
  const resp = await fetch(API_BASE + endpoint, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "X-License-Key": key
    },
    body: JSON.stringify(payload)
  });
  const out = await resp.json();
  console.log(JSON.stringify(out, null, 2));
  if (!resp.ok || out.valid === false) process.exit(2);
}

main().catch((e) => {
  console.error(e.message || e);
  process.exit(1);
});
