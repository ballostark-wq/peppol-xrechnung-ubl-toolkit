#!/usr/bin/env node
/**
 * peppol-xrechnung-ubl-toolkit (Node.js CLI — Zero Dependencies, Zero API Key, 100% Offline)
 * Compiles structured JSON into OASIS UBL 2.1 XML and validates EN 16931 / Peppol BIS 3.0 / XRechnung 3.0.2 locally.
 * License: MIT
 */
import fs from "node:fs";
import path from "node:path";

const VERSION = "2.0.0";

const PROFILES = {
  "xrechnung-3.0": {
    customizationId: "urn:cen.eu:en16931:2017#compliant#urn:xeinkauf.de:kosit:xrechnung_3.0",
    profileId: "urn:fdc:peppol.eu:2017:poacc:billing:01:1.0",
  },
  "xrechnung-3.0.2": {
    customizationId: "urn:cen.eu:en16931:2017#compliant#urn:xeinkauf.de:kosit:xrechnung_3.0",
    profileId: "urn:fdc:peppol.eu:2017:poacc:billing:01:1.0",
  },
  "peppol-bis-3.0": {
    customizationId: "urn:cen.eu:en16931:2017#compliant#urn:fdc:peppol.eu:2017:poacc:billing:3.0",
    profileId: "urn:fdc:peppol.eu:2017:poacc:billing:01:1.0",
  },
};

const ZERO_CATS = new Set(["Z", "E", "AE", "G", "O", "K"]);
const EXEMPT_REASON_CATS = new Set(["E", "AE", "G", "O", "K"]);

// Exact integer cents arithmetic (ROUND_HALF_UP) without floating-point drift
function toCents(val) {
  if (val === null || val === undefined || val === "") return 0n;
  const s = String(val).trim();
  const neg = s.startsWith("-");
  const clean = neg ? s.slice(1) : s.startsWith("+") ? s.slice(1) : s;
  if (!/^\d+(\.\d+)?$/.test(clean)) throw new Error(`Invalid numeric value: ${val}`);
  const [whole, fracRaw = ""] = clean.split(".");
  const frac3 = (fracRaw + "000").slice(0, 3);
  let cents = BigInt(whole) * 100n + BigInt(frac3.slice(0, 2));
  if (Number(frac3[2]) >= 5) cents += 1n;
  return neg ? -cents : cents;
}

// Parse arbitrary decimal string into scaled BigInt (1e6 micro-units) for qty * price / baseQty
function toMicro(val, def = "0") {
  const s = String(val === undefined || val === null || val === "" ? def : val).trim();
  const neg = s.startsWith("-");
  const clean = neg ? s.slice(1) : s.startsWith("+") ? s.slice(1) : s;
  if (!/^\d+(\.\d+)?$/.test(clean)) throw new Error(`Invalid decimal value: ${val}`);
  const [w, f = ""] = clean.split(".");
  const f7 = (f + "0000000").slice(0, 7);
  let m = BigInt(w) * 1000000n + BigInt(f7.slice(0, 6));
  if (Number(f7[6]) >= 5) m += 1n;
  return neg ? -m : m;
}

function microRatioToCents(numMicroSq, denMicro) {
  // (qty_micro * price_micro) / base_micro -> micro result -> round half up to cents (divide by 10000)
  const neg = (numMicroSq < 0n) !== (denMicro < 0n);
  const a = numMicroSq < 0n ? -numMicroSq : numMicroSq;
  const b = denMicro < 0n ? -denMicro : denMicro;
  const denomCents = b * 10000n;
  const q = (a + denomCents / 2n) / denomCents;
  return neg ? -q : q;
}

function taxFromCents(taxableCents, rateCents) {
  // rateCents is percent * 100 (e.g. 19.00% -> 1900n), divide by 10000n with round half up
  const prod = taxableCents * rateCents;
  const neg = prod < 0n;
  const a = neg ? -prod : prod;
  const q = (a + 5000n) / 10000n;
  return neg ? -q : q;
}

function fmtCents(c) {
  const neg = c < 0n;
  const a = neg ? -c : c;
  const whole = a / 100n;
  const rem = a % 100n;
  return `${neg ? "-" : ""}${whole}.${rem.toString().padStart(2, "0")}`;
}

function xmlEsc(v) {
  return String(v)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&apos;");
}

function tag(prefix, name, text, attrs = null, indent = 2) {
  if (text === null || text === undefined || String(text).trim() === "") return "";
  const pad = " ".repeat(indent);
  let attrStr = "";
  if (attrs) {
    for (const [k, v] of Object.entries(attrs)) {
      if (v !== null && v !== undefined && String(v) !== "") {
        attrStr += ` ${k}="${xmlEsc(v)}"`;
      }
    }
  }
  return `${pad}<${prefix}:${name}${attrStr}>${xmlEsc(String(text).trim())}</${prefix}:${name}>`;
}

export function validateIbanMod97(iban) {
  const clean = String(iban || "").replace(/\s+/g, "").toUpperCase();
  if (clean.length < 15 || clean.length > 34 || !/^[A-Z]{2}\d{2}[A-Z0-9]+$/.test(clean)) return false;
  const rearr = clean.slice(4) + clean.slice(0, 4);
  let digits = "";
  for (const ch of rearr) {
    digits += ch >= "0" && ch <= "9" ? ch : String(ch.charCodeAt(0) - 55);
  }
  return BigInt(digits) % 97n === 1n;
}

export function computeLeitwegCheckDigits(coarse, fine = "") {
  const raw = String(coarse || "").trim() + String(fine || "").trim();
  let digits = "";
  for (const ch of raw.toUpperCase()) {
    if (ch >= "0" && ch <= "9") digits += ch;
    else if (ch >= "A" && ch <= "Z") digits += String(ch.charCodeAt(0) - 55);
    else throw new Error(`Invalid Leitweg-ID character: ${ch}`);
  }
  const rem = Number(BigInt(digits + "00") % 97n);
  return String(98 - rem).padStart(2, "0");
}

export function validateLeitwegId(lw) {
  const m = String(lw || "").trim().match(/^(\d{2,12})(?:-([0-9A-Z]{1,30}))?-(\d{2})$/);
  if (!m) return { valid: false, detail: "Must match <2-12 digits>[-<1-30 alnum>]-<2 check digits>" };
  const expected = computeLeitwegCheckDigits(m[1], m[2] || "");
  if (m[3] !== expected) return { valid: false, detail: `Mod 97-10 mismatch: expected -${expected}, got -${m[3]}` };
  return { valid: true, detail: "OK" };
}

export function validateBelgianKbo0208(val) {
  const s = String(val || "").trim();
  if (!/^[01]\d{9}$/.test(s)) return { valid: false, detail: "Belgian 0208 KBO must be 10 digits starting with 0 or 1 (no BE prefix)" };
  const first8 = Number(s.slice(0, 8));
  const last2 = Number(s.slice(8));
  let exp = 97 - (first8 % 97);
  if (exp === 0) exp = 97;
  return last2 === exp ? { valid: true, detail: "OK" } : { valid: false, detail: `Expected check digits ${String(exp).padStart(2, "0")}` };
}

export function compileUblXml(payload) {
  const profileKey = String(payload.target_profile || "xrechnung-3.0").trim().toLowerCase();
  const prof = PROFILES[profileKey];
  if (!prof) throw new Error(`Unsupported target_profile: ${profileKey}`);

  const inv = payload.invoice && typeof payload.invoice === "object" ? payload.invoice : payload;
  const typeCode = String(inv.type_code || "380").trim();
  const isCn = typeCode === "381";
  const rootName = isCn ? "CreditNote" : "Invoice";
  const rootNs = isCn
    ? "urn:oasis:names:specification:ubl:schema:xsd:CreditNote-2"
    : "urn:oasis:names:specification:ubl:schema:xsd:Invoice-2";
  const typeTag = isCn ? "CreditNoteTypeCode" : "InvoiceTypeCode";
  const lineTag = isCn ? "CreditNoteLine" : "InvoiceLine";
  const qtyTag = isCn ? "CreditedQuantity" : "InvoicedQuantity";

  const currency = String(inv.currency || "EUR").trim().toUpperCase();
  const dueDate = String(inv.due_date || "").trim();
  let paymentTerms = String(inv.payment_terms || (inv.payment && inv.payment.terms) || "").trim();
  if (!dueDate && !paymentTerms) paymentTerms = "Payable within 14 days without deduction.";

  const buckets = new Map();
  const linesOut = [];
  let lineExtSum = 0n;

  for (let i = 0; i < (inv.lines || []).length; i++) {
    const ln = inv.lines[i];
    const qtyStr = String(ln.quantity ?? 1);
    const baseStr = String(ln.base_quantity ?? 1);
    const qtyM = toMicro(qtyStr, "1");
    const baseM = toMicro(baseStr, "1");
    const priceM = toMicro(ln.net_unit_price ?? 0, "0");
    const priceCents = toCents(ln.net_unit_price ?? 0);
    const lAllow = toCents(ln.allowance_amount ?? 0);
    const lCharge = toCents(ln.charge_amount ?? 0);
    const lineNet = microRatioToCents(qtyM * priceM, baseM) - lAllow + lCharge;
    lineExtSum += lineNet;

    const cat = String(ln.vat_category || "S").trim().toUpperCase();
    const rateCents = toCents(ln.vat_rate ?? (cat === "S" ? 19 : 0));
    const exCode = String(ln.exemption_reason_code || (cat === "AE" ? "VATEX-EU-AE" : "")).trim();
    const exReason = String(
      ln.exemption_reason || (cat === "AE" ? "Reverse charge" : EXEMPT_REASON_CATS.has(cat) ? "Exempt supply" : "")
    ).trim();
    const bKey = `${cat}|${rateCents}`;
    const prev = buckets.get(bKey) || { cat, rateCents, taxable: 0n, exCode, exReason };
    prev.taxable += lineNet;
    buckets.set(bKey, prev);

    linesOut.push({
      id: String(ln.id || i + 1),
      name: String(ln.name || `Item ${i + 1}`),
      description: String(ln.description || ""),
      qtyStr,
      baseStr,
      unitCode: String(ln.unit_code || "C62"),
      priceCents,
      lAllow,
      lCharge,
      lineNet,
      cat,
      rateCents,
    });
  }

  let allowTotal = 0n;
  let chargeTotal = 0n;
  const acOut = [];
  for (const ac of inv.allowances_charges || []) {
    const isCharge = Boolean(ac.is_charge);
    const amt = toCents(ac.amount ?? 0);
    const cat = String(ac.vat_category || "S").trim().toUpperCase();
    const rateCents = toCents(ac.vat_rate ?? (cat === "S" ? 19 : 0));
    if (isCharge) chargeTotal += amt;
    else allowTotal += amt;
    const bKey = `${cat}|${rateCents}`;
    const prev = buckets.get(bKey) || { cat, rateCents, taxable: 0n, exCode: "", exReason: "" };
    prev.taxable += isCharge ? amt : -amt;
    buckets.set(bKey, prev);
    acOut.push({ isCharge, amt, reason: String(ac.reason || (isCharge ? "Surcharge" : "Discount")), cat, rateCents });
  }

  const taxExcl = lineExtSum - allowTotal + chargeTotal;
  let totalTax = 0n;
  const subtotals = [];
  for (const b of buckets.values()) {
    const taxAmt = ZERO_CATS.has(b.cat) ? 0n : taxFromCents(b.taxable, b.rateCents);
    totalTax += taxAmt;
    subtotals.push({ ...b, taxAmt });
  }
  const taxIncl = taxExcl + totalTax;
  const prepaid = toCents(inv.prepaid_amount ?? 0);
  const rounding = toCents(inv.payable_rounding_amount ?? 0);
  const payable = taxIncl - prepaid + rounding;

  const out = [
    '<?xml version="1.0" encoding="UTF-8"?>',
    `<${rootName} xmlns="${rootNs}" xmlns:cac="urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2" xmlns:cbc="urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2">`,
    tag("cbc", "CustomizationID", prof.customizationId, null, 2),
    tag("cbc", "ProfileID", prof.profileId, null, 2),
    tag("cbc", "ID", inv.number, null, 2),
    tag("cbc", "IssueDate", inv.issue_date, null, 2),
  ];
  if (dueDate && !isCn) out.push(tag("cbc", "DueDate", dueDate, null, 2));
  out.push(tag("cbc", typeTag, typeCode, null, 2));
  if (inv.note) out.push(tag("cbc", "Note", inv.note, null, 2));
  out.push(tag("cbc", "DocumentCurrencyCode", currency, null, 2));
  if (inv.buyer_reference) out.push(tag("cbc", "BuyerReference", inv.buyer_reference, null, 2));
  if (inv.order_reference) {
    out.push("  <cac:OrderReference>", tag("cbc", "ID", inv.order_reference, null, 4), "  </cac:OrderReference>");
  }

  function emitParty(wrap, p, withContact) {
    out.push(`  <cac:${wrap}>`, "    <cac:Party>");
    if (p?.endpoint_id?.value) {
      out.push(tag("cbc", "EndpointID", p.endpoint_id.value, { schemeID: p.endpoint_id.scheme || "" }, 6));
    }
    const pname = p?.trading_name || p?.name || "";
    if (pname) out.push("      <cac:PartyName>", tag("cbc", "Name", pname, null, 8), "      </cac:PartyName>");
    const addr = p?.address || {};
    out.push("      <cac:PostalAddress>");
    if (addr.street) out.push(tag("cbc", "StreetName", addr.street, null, 8));
    if (addr.city) out.push(tag("cbc", "CityName", addr.city, null, 8));
    if (addr.postal_code) out.push(tag("cbc", "PostalZone", addr.postal_code, null, 8));
    out.push("        <cac:Country>", tag("cbc", "IdentificationCode", (addr.country || "DE").toUpperCase(), null, 10), "        </cac:Country>", "      </cac:PostalAddress>");
    if (p?.vat_id) {
      out.push("      <cac:PartyTaxScheme>", tag("cbc", "CompanyID", p.vat_id, null, 8), "        <cac:TaxScheme>", "          <cbc:ID>VAT</cbc:ID>", "        </cac:TaxScheme>", "      </cac:PartyTaxScheme>");
    }
    if (p?.tax_registration_id) {
      out.push("      <cac:PartyTaxScheme>", tag("cbc", "CompanyID", p.tax_registration_id, null, 8), "        <cac:TaxScheme>", "          <cbc:ID>FC</cbc:ID>", "        </cac:TaxScheme>", "      </cac:PartyTaxScheme>");
    }
    out.push("      <cac:PartyLegalEntity>", tag("cbc", "RegistrationName", p?.legal_name || p?.name || "", null, 8), "      </cac:PartyLegalEntity>");
    const c = p?.contact || {};
    if (withContact && (c.name || c.phone || c.email)) {
      out.push("      <cac:Contact>");
      if (c.name) out.push(tag("cbc", "Name", c.name, null, 8));
      if (c.phone) out.push(tag("cbc", "Telephone", c.phone, null, 8));
      if (c.email) out.push(tag("cbc", "ElectronicMail", c.email, null, 8));
      out.push("      </cac:Contact>");
    }
    out.push("    </cac:Party>", `  </cac:${wrap}>`);
  }

  emitParty("AccountingSupplierParty", inv.seller || {}, true);
  emitParty("AccountingCustomerParty", inv.buyer || {}, Boolean(inv.buyer?.contact));

  const pm = inv.payment || {};
  const meansCode = String(pm.means_code || "58");
  const iban = String(pm.iban || "").replace(/\s+/g, "").toUpperCase();
  out.push("  <cac:PaymentMeans>", tag("cbc", "PaymentMeansCode", meansCode, null, 4));
  if (inv.number) out.push(tag("cbc", "PaymentID", pm.remittance_id || inv.number, null, 4));
  if (iban) {
    out.push("    <cac:PayeeFinancialAccount>", tag("cbc", "ID", iban, null, 6), "    </cac:PayeeFinancialAccount>");
  }
  out.push("  </cac:PaymentMeans>");

  if (paymentTerms) out.push("  <cac:PaymentTerms>", tag("cbc", "Note", paymentTerms, null, 4), "  </cac:PaymentTerms>");

  for (const ac of acOut) {
    out.push(
      "  <cac:AllowanceCharge>",
      `    <cbc:ChargeIndicator>${ac.isCharge ? "true" : "false"}</cbc:ChargeIndicator>`,
      tag("cbc", "AllowanceChargeReason", ac.reason, null, 4),
      tag("cbc", "Amount", fmtCents(ac.amt), { currencyID: currency }, 4),
      "    <cac:TaxCategory>",
      tag("cbc", "ID", ac.cat, null, 6),
      tag("cbc", "Percent", fmtCents(ac.rateCents), null, 6),
      "      <cac:TaxScheme>",
      "        <cbc:ID>VAT</cbc:ID>",
      "      </cac:TaxScheme>",
      "    </cac:TaxCategory>",
      "  </cac:AllowanceCharge>"
    );
  }

  out.push("  <cac:TaxTotal>", tag("cbc", "TaxAmount", fmtCents(totalTax), { currencyID: currency }, 4));
  for (const st of subtotals) {
    out.push(
      "    <cac:TaxSubtotal>",
      tag("cbc", "TaxableAmount", fmtCents(st.taxable), { currencyID: currency }, 6),
      tag("cbc", "TaxAmount", fmtCents(st.taxAmt), { currencyID: currency }, 6),
      "      <cac:TaxCategory>",
      tag("cbc", "ID", st.cat, null, 8),
      tag("cbc", "Percent", fmtCents(st.rateCents), null, 8)
    );
    if (st.exCode) out.push(tag("cbc", "TaxExemptionReasonCode", st.exCode, null, 8));
    if (st.exReason) out.push(tag("cbc", "TaxExemptionReason", st.exReason, null, 8));
    out.push("        <cac:TaxScheme>", "          <cbc:ID>VAT</cbc:ID>", "        </cac:TaxScheme>", "      </cac:TaxCategory>", "    </cac:TaxSubtotal>");
  }
  out.push("  </cac:TaxTotal>");

  out.push(
    "  <cac:LegalMonetaryTotal>",
    tag("cbc", "LineExtensionAmount", fmtCents(lineExtSum), { currencyID: currency }, 4),
    tag("cbc", "TaxExclusiveAmount", fmtCents(taxExcl), { currencyID: currency }, 4),
    tag("cbc", "TaxInclusiveAmount", fmtCents(taxIncl), { currencyID: currency }, 4)
  );
  if (allowTotal !== 0n) out.push(tag("cbc", "AllowanceTotalAmount", fmtCents(allowTotal), { currencyID: currency }, 4));
  if (chargeTotal !== 0n) out.push(tag("cbc", "ChargeTotalAmount", fmtCents(chargeTotal), { currencyID: currency }, 4));
  if (prepaid !== 0n) out.push(tag("cbc", "PrepaidAmount", fmtCents(prepaid), { currencyID: currency }, 4));
  if (rounding !== 0n) out.push(tag("cbc", "PayableRoundingAmount", fmtCents(rounding), { currencyID: currency }, 4));
  out.push(tag("cbc", "PayableAmount", fmtCents(payable), { currencyID: currency }, 4), "  </cac:LegalMonetaryTotal>");

  for (const ln of linesOut) {
    out.push(
      `  <cac:${lineTag}>`,
      tag("cbc", "ID", ln.id, null, 4),
      tag("cbc", qtyTag, ln.qtyStr, { unitCode: ln.unitCode }, 4),
      tag("cbc", "LineExtensionAmount", fmtCents(ln.lineNet), { currencyID: currency }, 4),
      "    <cac:Item>",
      ln.description ? tag("cbc", "Description", ln.description, null, 6) : "",
      tag("cbc", "Name", ln.name, null, 6),
      "      <cac:ClassifiedTaxCategory>",
      tag("cbc", "ID", ln.cat, null, 8),
      tag("cbc", "Percent", fmtCents(ln.rateCents), null, 8),
      "        <cac:TaxScheme>",
      "          <cbc:ID>VAT</cbc:ID>",
      "        </cac:TaxScheme>",
      "      </cac:ClassifiedTaxCategory>",
      "    </cac:Item>",
      "    <cac:Price>",
      tag("cbc", "PriceAmount", fmtCents(ln.priceCents), { currencyID: currency }, 6),
      "    </cac:Price>",
      `  </cac:${lineTag}>`
    );
  }
  out.push(`</${rootName}>`);
  return out.filter(Boolean).join("\n") + "\n";
}

// Lightweight zero-dependency recursive XML tree parser for UBL 2.1 validation
function parseXmlTree(xml) {
  const cleaned = xml.replace(/<\?xml[\s\S]*?\?>/g, "").replace(/<!--[\s\S]*?-->/g, "").trim();
  const tokenRe = /<(\/?)([A-Za-z0-9_:-]+)([^>]*?)(\/?)>|([^<]+)/g;
  const rootStack = [{ name: "__root__", attrs: {}, children: [], text: "" }];
  let m;
  while ((m = tokenRe.exec(cleaned)) !== null) {
    if (m[5] !== undefined) {
      rootStack[rootStack.length - 1].text += m[5];
      continue;
    }
    const [, closing, rawName, rawAttrs, selfClose] = m;
    const local = rawName.includes(":") ? rawName.split(":")[1] : rawName;
    if (closing) {
      if (rootStack.length > 1) rootStack.pop();
      continue;
    }
    const attrs = {};
    const attrRe = /([A-Za-z0-9_:-]+)\s*=\s*"([^"]*)"/g;
    let am;
    while ((am = attrRe.exec(rawAttrs)) !== null) {
      const ak = am[1].includes(":") ? am[1].split(":")[1] : am[1];
      attrs[ak] = am[2];
    }
    const node = { name: local, attrs, children: [], text: "", selfClosed: selfClose === "/" };
    rootStack[rootStack.length - 1].children.push(node);
    if (selfClose !== "/") rootStack.push(node);
  }
  if (rootStack.length !== 1 || rootStack[0].children.length !== 1) {
    throw new Error("Malformed XML structure");
  }
  return rootStack[0].children[0];
}

const child = (n, name) => (n ? n.children.find((c) => c.name === name) || null : null);
const children = (n, name) => (n ? n.children.filter((c) => c.name === name) : []);
function pathNode(n, p) {
  let cur = n;
  for (const seg of p.split("/")) {
    cur = child(cur, seg);
    if (!cur) return null;
  }
  return cur;
}
const pathText = (n, p) => (pathNode(n, p)?.text || "").trim();

export function validateUblXml(xmlText, { strictLeitweg = false } = {}) {
  const errors = [];
  const err = (rule_id, term, message) => errors.push({ rule_id, term, severity: "FATAL", message });

  if (/<!DOCTYPE|<!ENTITY/i.test(xmlText)) {
    err("XML-SEC-XXE", "XML", "DOCTYPE and ENTITY declarations are forbidden.");
    return { valid: false, errors };
  }
  let root;
  try {
    root = parseXmlTree(xmlText);
  } catch (e) {
    err("XML-SYNTAX", "XML", e.message);
    return { valid: false, errors };
  }
  if (root.name !== "Invoice" && root.name !== "CreditNote") {
    err("UBL-ROOT", "Document", `Expected <Invoice> or <CreditNote>, got <${root.name}>`);
    return { valid: false, errors };
  }
  const isCn = root.name === "CreditNote";

  function walkEmpty(node) {
    if (node.children.length === 0 && node.text.trim() === "") {
      err("PEPPOL-EN16931-R008", node.name, `Empty XML element <${node.name}> is forbidden.`);
    }
    for (const c of node.children) walkEmpty(c);
  }
  walkEmpty(root);

  const custId = pathText(root, "CustomizationID");
  const profId = pathText(root, "ProfileID");
  const isXr = custId.toLowerCase().includes("xrechnung");
  if (!custId) err("BR-01", "BT-24", "Missing CustomizationID");
  if (!profId) err("PEPPOL-EN16931-R001", "BT-23", "Missing ProfileID");

  const invId = pathText(root, "ID");
  if (!invId) err("BR-02", "BT-1", "Missing ID (BT-1)");
  const issueDate = pathText(root, "IssueDate");
  if (!/^\d{4}-\d{2}-\d{2}$/.test(issueDate)) err("BR-03", "BT-2", "Invalid or missing YYYY-MM-DD IssueDate");
  const currency = pathText(root, "DocumentCurrencyCode");
  if (!/^[A-Z]{3}$/.test(currency)) err("BR-05", "BT-5", "Invalid ISO 4217 DocumentCurrencyCode");

  const buyerRef = pathText(root, "BuyerReference");
  const orderRef = pathText(root, "OrderReference/ID");
  if (isXr && !buyerRef) err("BR-DE-15", "BT-10", "XRechnung requires BuyerReference (BT-10)");
  else if (!buyerRef && !orderRef) err("PEPPOL-EN16931-R003", "BT-10/BT-13", "BuyerReference or OrderReference/ID required");

  const sup = pathNode(root, "AccountingSupplierParty/Party");
  const cus = pathNode(root, "AccountingCustomerParty/Party");
  const supEp = child(sup, "EndpointID");
  const cusEp = child(cus, "EndpointID");
  if (!supEp || !supEp.text.trim() || !supEp.attrs.schemeID) err("PEPPOL-EN16931-R020", "BT-34", "Seller EndpointID with @schemeID required");
  if (!cusEp || !cusEp.text.trim() || !cusEp.attrs.schemeID) err("PEPPOL-EN16931-R010", "BT-49", "Buyer EndpointID with @schemeID required");
  if (cusEp?.attrs?.schemeID === "0208") {
    const kbo = validateBelgianKbo0208(cusEp.text);
    if (!kbo.valid) err("PEPPOL-COMMON-R062", "BT-49", kbo.detail);
  }
  if ((cusEp?.attrs?.schemeID === "0204" || strictLeitweg) && buyerRef) {
    const lw = validateLeitwegId(buyerRef);
    if (!lw.valid) err("BR-DE-15-LEITWEG", "BT-10", lw.detail);
  }

  let supVat = "";
  let supFc = "";
  for (const pts of children(sup, "PartyTaxScheme")) {
    const sc = pathText(pts, "TaxScheme/ID");
    if (sc === "VAT") supVat = pathText(pts, "CompanyID");
    if (sc === "FC") supFc = pathText(pts, "CompanyID");
  }
  let cusVat = "";
  for (const pts of children(cus, "PartyTaxScheme")) {
    if (pathText(pts, "TaxScheme/ID") === "VAT") cusVat = pathText(pts, "CompanyID");
  }
  if (isXr) {
    if (!supVat && !supFc) err("BR-DE-16", "BT-31/BT-32", "Seller VAT or FC tax ID required");
    const ct = child(sup, "Contact");
    if (!ct || !pathText(ct, "Name") || !pathText(ct, "Telephone") || !pathText(ct, "ElectronicMail")) {
      err("BR-DE-2", "BG-6", "XRechnung requires Seller Contact Name, Telephone, and ElectronicMail");
    }
  }

  for (const pm of children(root, "PaymentMeans")) {
    const code = pathText(pm, "PaymentMeansCode");
    const iban = pathText(pm, "PayeeFinancialAccount/ID");
    if (code === "58" || code === "30") {
      if (!iban || !validateIbanMod97(iban)) err("BR-DE-19", "BT-84", `Invalid or missing SEPA IBAN: ${iban}`);
    }
  }

  const lines = children(root, isCn ? "CreditNoteLine" : "InvoiceLine");
  if (lines.length === 0) err("BR-16", "BG-25", "At least one line item required");
  let sumLines = 0n;
  for (const ln of lines) {
    const lnet = toCents(pathText(ln, "LineExtensionAmount") || "0");
    sumLines += lnet;
    const pAmt = toCents(pathText(ln, "Price/PriceAmount") || "0");
    if (pAmt < 0n) err("BR-27", "BT-146", "Item net PriceAmount shall not be negative");
  }

  let docAllow = 0n;
  let docCharge = 0n;
  for (const ac of children(root, "AllowanceCharge")) {
    const amt = toCents(pathText(ac, "Amount") || "0");
    if (pathText(ac, "ChargeIndicator") === "true") docCharge += amt;
    else docAllow += amt;
  }

  const lmt = child(root, "LegalMonetaryTotal");
  if (!lmt) {
    err("BR-12", "BG-22", "Missing LegalMonetaryTotal");
  } else {
    const bt106 = toCents(pathText(lmt, "LineExtensionAmount"));
    const bt107 = toCents(pathText(lmt, "AllowanceTotalAmount"));
    const bt108 = toCents(pathText(lmt, "ChargeTotalAmount"));
    const bt109 = toCents(pathText(lmt, "TaxExclusiveAmount"));
    const bt112 = toCents(pathText(lmt, "TaxInclusiveAmount"));
    const bt113 = toCents(pathText(lmt, "PrepaidAmount"));
    const bt114 = toCents(pathText(lmt, "PayableRoundingAmount"));
    const bt115 = toCents(pathText(lmt, "PayableAmount"));

    if (bt106 !== sumLines) err("BR-CO-10", "BT-106", `LineExtensionAmount ${fmtCents(bt106)} != sum of lines ${fmtCents(sumLines)}`);
    if (bt109 !== bt106 - bt107 + bt108) err("BR-CO-13", "BT-109", "TaxExclusiveAmount mismatch");

    const tt = child(root, "TaxTotal");
    const docTax = toCents(pathText(tt, "TaxAmount"));
    let subTaxSum = 0n;
    for (const sn of children(tt, "TaxSubtotal")) {
      const stTaxable = toCents(pathText(sn, "TaxableAmount"));
      const stTax = toCents(pathText(sn, "TaxAmount"));
      const scat = pathText(sn, "TaxCategory/ID").toUpperCase();
      const srate = toCents(pathText(sn, "TaxCategory/Percent"));
      subTaxSum += stTax;
      const expTax = ZERO_CATS.has(scat) ? 0n : taxFromCents(stTaxable, srate);
      if (stTax !== expTax) err("BR-CO-17", "BT-117", `TaxSubtotal TaxAmount ${fmtCents(stTax)} != ${fmtCents(expTax)}`);
      if (scat === "AE" && (!supVat || !cusVat)) err("BR-AE-02", "BT-31/BT-48", "Reverse charge AE requires Seller & Buyer VAT IDs");
    }
    if (docTax !== subTaxSum) err("BR-CO-14", "BT-110", "TaxTotal != sum of TaxSubtotals");
    if (bt112 !== bt109 + docTax) err("BR-CO-15", "BT-112", "TaxInclusiveAmount != TaxExclusiveAmount + TaxAmount");
    if (bt115 !== bt112 - bt113 + bt114) err("BR-CO-16", "BT-115", "PayableAmount mismatch");
  }

  return {
    valid: errors.length === 0,
    root_type: root.name,
    profile_detected: isXr ? "xrechnung-3.0" : custId.includes("peppol") ? "peppol-bis-3.0" : "en16931",
    invoice_id: invId,
    errors_count: errors.length,
    errors,
  };
}

function runSelfTest() {
  const cd = computeLeitwegCheckDigits("04011000", "12345");
  const sample = {
    target_profile: "xrechnung-3.0",
    invoice: {
      number: "INV-2027-0042",
      issue_date: "2027-01-04",
      due_date: "2027-01-18",
      currency: "EUR",
      buyer_reference: `04011000-12345-${cd}`,
      seller: {
        name: "CloudTools GmbH",
        vat_id: "DE298417523",
        endpoint_id: { scheme: "9930", value: "DE298417523" },
        address: { street: "Friedrichstr. 88", city: "Berlin", postal_code: "10117", country: "DE" },
        contact: { name: "Billing Ops", phone: "+49-30-5550192", email: "billing@cloudtools.de" },
      },
      buyer: {
        name: "Mittelstand Maschinenbau AG",
        vat_id: "DE129483710",
        endpoint_id: { scheme: "0204", value: `04011000-12345-${cd}` },
        address: { street: "Maximilianstr. 12", city: "Munich", postal_code: "80539", country: "DE" },
      },
      payment: { means_code: "58", iban: "DE89370400440532013000" },
      lines: [
        { id: "1", name: "Annual B2B SaaS Subscription", quantity: 1, unit_code: "C62", net_unit_price: 1200, vat_category: "S", vat_rate: 19 },
      ],
    },
  };
  const xml = compileUblXml(sample);
  const res = validateUblXml(xml, { strictLeitweg: true });
  if (!res.valid) throw new Error("Self-test valid invoice failed: " + JSON.stringify(res.errors));
  const bad = validateUblXml(xml.replace("1428.00</cbc:PayableAmount>", "1428.05</cbc:PayableAmount>"));
  if (bad.valid || !bad.errors.some((e) => e.rule_id === "BR-CO-16")) throw new Error("Self-test failed to catch BR-CO-16 drift");
  console.log(`[SELFTEST PASS] peppol-xrechnung-ubl-toolkit v${VERSION} (Node.js 100% offline engine, 0 API keys, 0 network calls)`);
}

async function cli() {
  const args = process.argv.slice(2);
  if (args.includes("--selftest")) {
    runSelfTest();
    return;
  }
  const cmd = args[0] || "help";
  if (cmd === "help" || cmd === "--help" || cmd === "-h") {
    console.log([
      `peppol-xrechnung-ubl-toolkit v${VERSION} — 100% Offline MIT Open-Source CLI (No API Key Required)`,
      "",
      "Offline Local Commands:",
      "  node bin/invoicespec.mjs --selftest",
      "  node bin/invoicespec.mjs compile  fixtures/xrechnung-de-2027.json -o out.xml",
      "  node bin/invoicespec.mjs validate fixtures/xrechnung-de-sample.xml",
      "  node bin/invoicespec.mjs precheck fixtures/xrechnung-de-2027.json",
    ].join("\n"));
    return;
  }
  const file = args[1];
  if (!file || !fs.existsSync(file)) {
    console.error("Error: Input file not found ->", file || "(none)");
    process.exit(1);
  }
  const raw = fs.readFileSync(file, "utf8");
  if (cmd === "compile" || cmd === "convert" || cmd === "precheck") {
    const payload = JSON.parse(raw);
    const xml = compileUblXml(payload);
    const report = validateUblXml(xml);
    if (!report.valid) {
      console.error(JSON.stringify(report, null, 2));
      process.exit(2);
    }
    const outIdx = args.indexOf("-o") >= 0 ? args.indexOf("-o") : args.indexOf("--out");
    if (outIdx >= 0 && args[outIdx + 1]) {
      fs.writeFileSync(args[outIdx + 1], xml, "utf8");
      console.log(`[OFFLINE COMPILE & VALIDATE PASS] Wrote ${xml.length} bytes -> ${args[outIdx + 1]}`);
    } else if (cmd === "precheck") {
      console.log(`[OFFLINE VALIDATION PASS] Compiled & verified ${report.profile_detected} UBL 2.1 XML (${xml.length} bytes, 0 errors).`);
    } else {
      process.stdout.write(xml);
    }
    return;
  }
  if (cmd === "validate") {
    const report = validateUblXml(raw, { strictLeitweg: args.includes("--strict-leitweg") });
    if (args.includes("--json")) {
      console.log(JSON.stringify(report, null, 2));
    } else {
      console.log(`[OFFLINE EN16931 VALIDATION ${report.valid ? "PASS" : "FAIL"}] profile=${report.profile_detected} id=${report.invoice_id}`);
      for (const e of report.errors) console.log(`  [FATAL] ${e.rule_id} (${e.term}): ${e.message}`);
    }
    if (!report.valid) process.exit(2);
  }
}

if (import.meta.url === `file://${path.resolve(process.argv[1] || "")}`) {
  cli().catch((e) => {
    console.error(e.message || e);
    process.exit(1);
  });
}
