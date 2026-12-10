#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
peppol_toolkit.py — 100% Offline, Zero-API-Key, Zero-Dependency Open-Source Engine
for CEN EN 16931, Peppol BIS Billing 3.0, and German XRechnung 3.0.2 (OASIS UBL 2.1).

License: MIT
Telemetry / Network Calls in Default Mode: 0 bytes (100% Python 3 Standard Library)
"""

from __future__ import annotations

import argparse
import datetime as dt
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import json
from pathlib import Path
import re
import sys
import unittest
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from xml.sax.saxutils import escape as xml_escape
from typing import Any, Dict, List, Optional, Tuple

VERSION = "2.0.0"

PROFILES: Dict[str, Dict[str, str]] = {
    "xrechnung-3.0": {
        "customization_id": "urn:cen.eu:en16931:2017#compliant#urn:xeinkauf.de:kosit:xrechnung_3.0",
        "profile_id": "urn:fdc:peppol.eu:2017:poacc:billing:01:1.0",
    },
    "xrechnung-3.0.2": {
        "customization_id": "urn:cen.eu:en16931:2017#compliant#urn:xeinkauf.de:kosit:xrechnung_3.0",
        "profile_id": "urn:fdc:peppol.eu:2017:poacc:billing:01:1.0",
    },
    "peppol-bis-3.0": {
        "customization_id": "urn:cen.eu:en16931:2017#compliant#urn:fdc:peppol.eu:2017:poacc:billing:3.0",
        "profile_id": "urn:fdc:peppol.eu:2017:poacc:billing:01:1.0",
    },
}

UBL_INVOICE_NS = "urn:oasis:names:specification:ubl:schema:xsd:Invoice-2"
UBL_CREDITNOTE_NS = "urn:oasis:names:specification:ubl:schema:xsd:CreditNote-2"
CAC_NS = "urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2"
CBC_NS = "urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2"

VALID_INVOICE_TYPES = {"380", "384", "389", "326", "751"}
VALID_CREDITNOTE_TYPES = {"381"}
ZERO_RATE_CATEGORIES = {"Z", "E", "AE", "G", "O", "K"}
EXEMPTION_REASON_CATEGORIES = {"E", "AE", "G", "O", "K"}
SEPA_CREDIT_MEANS = {"58", "30"}
ISO_CURRENCY_RE = re.compile(r"^[A-Z]{3}$")


def d_dec(val: Any, default: str = "0") -> Decimal:
    if val is None or val == "":
        return Decimal(default)
    if isinstance(val, Decimal):
        return val
    try:
        return Decimal(str(val).strip())
    except (InvalidOperation, ValueError) as exc:
        raise ValueError(f"Invalid decimal amount: {val!r}") from exc


def round2(val: Decimal) -> Decimal:
    return val.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def fmt2(val: Decimal) -> str:
    return f"{round2(val):.2f}"


def fmt_qty(val: Decimal) -> str:
    norm = val.normalize()
    s = format(norm, "f")
    return s if "." in s else f"{s}.0"


def compute_iban_mod97(iban: str) -> bool:
    cleaned = re.sub(r"\s+", "", (iban or "")).upper()
    if len(cleaned) < 15 or len(cleaned) > 34 or not re.match(r"^[A-Z]{2}[0-9]{2}[A-Z0-9]+$", cleaned):
        return False
    rearranged = cleaned[4:] + cleaned[:4]
    digits = []
    for ch in rearranged:
        if ch.isdigit():
            digits.append(ch)
        else:
            digits.append(str(ord(ch) - 55))
    return int("".join(digits)) % 97 == 1


def compute_leitweg_check_digits(coarse: str, fine: Optional[str] = None) -> str:
    raw = (coarse or "").strip() + ((fine or "").strip())
    digits = []
    for ch in raw.upper():
        if ch.isdigit():
            digits.append(ch)
        elif "A" <= ch <= "Z":
            digits.append(str(ord(ch) - 55))
        else:
            raise ValueError(f"Invalid character in Leitweg-ID body: {ch!r}")
    rem = int("".join(digits) + "00") % 97
    check = 98 - rem
    return f"{check:02d}"


def validate_leitweg_id(leitweg_id: str) -> Tuple[bool, str]:
    s = (leitweg_id or "").strip()
    m = re.match(r"^([0-9]{2,12})(?:-([0-9A-Z]{1,30}))?-([0-9]{2})$", s)
    if not m:
        return False, "Leitweg-ID must match <2-12 digits>[-<1-30 alphanumeric>]-<2 check digits>"
    coarse, fine, actual_cd = m.group(1), m.group(2), m.group(3)
    expected_cd = compute_leitweg_check_digits(coarse, fine)
    if actual_cd != expected_cd:
        return False, f"Leitweg-ID ISO 7064 Mod 97-10 checksum mismatch (expected -{expected_cd}, got -{actual_cd})"
    return True, "OK"


def validate_belgian_kbo_0208(endpoint: str) -> Tuple[bool, str]:
    s = (endpoint or "").strip()
    if not re.match(r"^[01][0-9]{9}$", s):
        return False, "PEPPOL-COMMON-R062: Belgian 0208 KBO/BCE identifier must be 10 digits starting with 0 or 1 (no 'BE' prefix)"
    first8 = int(s[:8])
    last2 = int(s[8:])
    expected = 97 - (first8 % 97)
    if expected == 0:
        expected = 97
    if last2 != expected:
        return False, f"PEPPOL-COMMON-R062: Belgian 0208 Mod-97 checksum mismatch (expected {expected:02d}, got {last2:02d})"
    return True, "OK"


def _tag(prefix: str, name: str, text: Optional[str], attrs: Optional[Dict[str, str]] = None, indent: int = 2) -> str:
    if text is None or str(text).strip() == "":
        return ""
    pad = " " * indent
    attr_str = ""
    if attrs:
        attr_str = "".join(f' {k}="{xml_escape(str(v), {chr(34): "&quot;"})}"' for k, v in attrs.items() if v is not None and str(v) != "")
    return f"{pad}<{prefix}:{name}{attr_str}>{xml_escape(str(text))}</{prefix}:{name}>"


def compile_ubl_xml(payload: Dict[str, Any], default_profile: str = "xrechnung-3.0") -> str:
    """
    Deterministically compiles a structured JSON invoice/credit-note dictionary
    into an OASIS UBL 2.1 XML document compliant with EN 16931 / Peppol BIS 3.0 / XRechnung 3.0.
    100% local & offline; zero external network requests.
    """
    profile_key = str(payload.get("target_profile") or default_profile).strip().lower()
    if profile_key not in PROFILES:
        raise ValueError(f"Unsupported target_profile {profile_key!r}. Supported: {sorted(PROFILES)}")
    prof = PROFILES[profile_key]

    inv = payload.get("invoice") if isinstance(payload.get("invoice"), dict) else payload
    type_code = str(inv.get("type_code") or "380").strip()
    is_credit_note = type_code in VALID_CREDITNOTE_TYPES

    root_name = "CreditNote" if is_credit_note else "Invoice"
    root_ns = UBL_CREDITNOTE_NS if is_credit_note else UBL_INVOICE_NS
    type_tag = "CreditNoteTypeCode" if is_credit_note else "InvoiceTypeCode"
    line_tag = "CreditNoteLine" if is_credit_note else "InvoiceLine"
    qty_tag = "CreditedQuantity" if is_credit_note else "InvoicedQuantity"

    inv_number = str(inv.get("number") or "").strip()
    issue_date = str(inv.get("issue_date") or "").strip()
    due_date = str(inv.get("due_date") or "").strip()
    currency = str(inv.get("currency") or "EUR").strip().upper()
    buyer_ref = str(inv.get("buyer_reference") or "").strip()
    order_ref = str(inv.get("order_reference") or "").strip()
    note_text = str(inv.get("note") or "").strip()
    delivery_date = str((inv.get("delivery") or {}).get("actual_date") or inv.get("delivery_date") or "").strip()
    payment_terms_note = str(inv.get("payment_terms") or (inv.get("payment") or {}).get("terms") or "").strip()

    if not due_date and not payment_terms_note:
        payment_terms_note = "Payable within 14 days without deduction."

    seller = inv.get("seller") or {}
    buyer = inv.get("buyer") or {}
    payment = inv.get("payment") or {}
    raw_lines = inv.get("lines") or []
    allowances_charges = inv.get("allowances_charges") or []

    # Pre-calculate line extensions and VAT buckets using exact Decimal arithmetic
    tax_buckets: Dict[Tuple[str, Decimal, str, str], Decimal] = {}
    compiled_lines: List[Dict[str, Any]] = []
    line_ext_sum = Decimal("0.00")

    for idx, ln in enumerate(raw_lines, start=1):
        lid = str(ln.get("id") or idx).strip()
        qty = d_dec(ln.get("quantity"), "1")
        base_qty = d_dec(ln.get("base_quantity"), "1")
        unit_code = str(ln.get("unit_code") or "C62").strip()
        unit_price = d_dec(ln.get("net_unit_price"), "0")
        line_allowance = round2(d_dec(ln.get("allowance_amount"), "0"))
        line_charge = round2(d_dec(ln.get("charge_amount"), "0"))

        gross_line = (qty * unit_price) / base_qty
        line_net = round2(gross_line - line_allowance + line_charge)
        line_ext_sum = round2(line_ext_sum + line_net)

        cat = str(ln.get("vat_category") or "S").strip().upper()
        rate = round2(d_dec(ln.get("vat_rate"), "19" if cat == "S" else "0"))
        ex_code = str(ln.get("exemption_reason_code") or ("VATEX-EU-AE" if cat == "AE" else "")).strip()
        ex_reason = str(ln.get("exemption_reason") or ("Reverse charge" if cat == "AE" else ("Exempt / Zero-rated supply" if cat in EXEMPTION_REASON_CATEGORIES else ""))).strip()

        bkey = (cat, rate, ex_code, ex_reason)
        tax_buckets[bkey] = round2(tax_buckets.get(bkey, Decimal("0.00")) + line_net)

        compiled_lines.append({
            "id": lid,
            "name": str(ln.get("name") or f"Item {idx}").strip(),
            "description": str(ln.get("description") or "").strip(),
            "seller_item_id": str(ln.get("seller_item_id") or "").strip(),
            "qty": qty,
            "base_qty": base_qty,
            "unit_code": unit_code,
            "unit_price": unit_price,
            "line_allowance": line_allowance,
            "line_charge": line_charge,
            "line_net": line_net,
            "cat": cat,
            "rate": rate,
        })

    allowance_total = Decimal("0.00")
    charge_total = Decimal("0.00")
    compiled_ac: List[Dict[str, Any]] = []
    for ac in allowances_charges:
        is_charge = bool(ac.get("is_charge", False))
        amt = round2(d_dec(ac.get("amount"), "0"))
        cat = str(ac.get("vat_category") or "S").strip().upper()
        rate = round2(d_dec(ac.get("vat_rate"), "19" if cat == "S" else "0"))
        ex_code = str(ac.get("exemption_reason_code") or ("VATEX-EU-AE" if cat == "AE" else "")).strip()
        ex_reason = str(ac.get("exemption_reason") or ("Reverse charge" if cat == "AE" else "")).strip()
        reason = str(ac.get("reason") or ("Surcharge" if is_charge else "Discount")).strip()

        if is_charge:
            charge_total = round2(charge_total + amt)
            delta = amt
        else:
            allowance_total = round2(allowance_total + amt)
            delta = -amt

        # Match existing bucket for (cat, rate) if present
        matched_key = next((k for k in tax_buckets if k[0] == cat and k[1] == rate), (cat, rate, ex_code, ex_reason))
        tax_buckets[matched_key] = round2(tax_buckets.get(matched_key, Decimal("0.00")) + delta)
        compiled_ac.append({
            "is_charge": is_charge,
            "amount": amt,
            "reason": reason,
            "cat": cat,
            "rate": rate,
        })

    tax_exclusive = round2(line_ext_sum - allowance_total + charge_total)
    subtotals: List[Dict[str, Any]] = []
    total_tax = Decimal("0.00")
    for (cat, rate, ex_code, ex_reason), taxable in tax_buckets.items():
        tax_amt = Decimal("0.00") if cat in ZERO_RATE_CATEGORIES else round2(taxable * rate / Decimal("100"))
        total_tax = round2(total_tax + tax_amt)
        subtotals.append({
            "cat": cat,
            "rate": rate,
            "taxable": taxable,
            "tax_amt": tax_amt,
            "ex_code": ex_code,
            "ex_reason": ex_reason,
        })

    tax_inclusive = round2(tax_exclusive + total_tax)
    prepaid = round2(d_dec(inv.get("prepaid_amount"), "0"))
    rounding_amt = round2(d_dec(inv.get("payable_rounding_amount"), "0"))
    payable = round2(tax_inclusive - prepaid + rounding_amt)

    out: List[str] = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        f'<{root_name} xmlns="{root_ns}" xmlns:cac="{CAC_NS}" xmlns:cbc="{CBC_NS}">',
        _tag("cbc", "CustomizationID", prof["customization_id"], indent=2),
        _tag("cbc", "ProfileID", prof["profile_id"], indent=2),
        _tag("cbc", "ID", inv_number, indent=2),
        _tag("cbc", "IssueDate", issue_date, indent=2),
    ]
    if due_date and not is_credit_note:
        out.append(_tag("cbc", "DueDate", due_date, indent=2))
    out.append(_tag("cbc", type_tag, type_code, indent=2))
    if note_text:
        out.append(_tag("cbc", "Note", note_text, indent=2))
    out.append(_tag("cbc", "DocumentCurrencyCode", currency, indent=2))
    if buyer_ref:
        out.append(_tag("cbc", "BuyerReference", buyer_ref, indent=2))
    if order_ref:
        out.extend([
            "  <cac:OrderReference>",
            _tag("cbc", "ID", order_ref, indent=4),
            "  </cac:OrderReference>",
        ])

    def _emit_party(tag_wrapper: str, p: Dict[str, Any], include_contact: bool) -> None:
        out.append(f"  <cac:{tag_wrapper}>")
        out.append("    <cac:Party>")
        ep = p.get("endpoint_id") or {}
        if isinstance(ep, dict) and ep.get("value"):
            out.append(_tag("cbc", "EndpointID", str(ep["value"]).strip(), {"schemeID": str(ep.get("scheme") or "").strip()}, indent=6))
        pname = str(p.get("trading_name") or p.get("name") or "").strip()
        if pname:
            out.extend([
                "      <cac:PartyName>",
                _tag("cbc", "Name", pname, indent=8),
                "      </cac:PartyName>",
            ])
        addr = p.get("address") or {}
        out.append("      <cac:PostalAddress>")
        if addr.get("street"):
            out.append(_tag("cbc", "StreetName", str(addr["street"]).strip(), indent=8))
        if addr.get("additional_street"):
            out.append(_tag("cbc", "AdditionalStreetName", str(addr["additional_street"]).strip(), indent=8))
        if addr.get("city"):
            out.append(_tag("cbc", "CityName", str(addr["city"]).strip(), indent=8))
        if addr.get("postal_code"):
            out.append(_tag("cbc", "PostalZone", str(addr["postal_code"]).strip(), indent=8))
        country_code = str(addr.get("country") or "DE").strip().upper()
        out.extend([
            "        <cac:Country>",
            _tag("cbc", "IdentificationCode", country_code, indent=10),
            "        </cac:Country>",
            "      </cac:PostalAddress>",
        ])
        if p.get("vat_id"):
            out.extend([
                "      <cac:PartyTaxScheme>",
                _tag("cbc", "CompanyID", str(p["vat_id"]).strip(), indent=8),
                "        <cac:TaxScheme>",
                "          <cbc:ID>VAT</cbc:ID>",
                "        </cac:TaxScheme>",
                "      </cac:PartyTaxScheme>",
            ])
        if p.get("tax_registration_id"):
            out.extend([
                "      <cac:PartyTaxScheme>",
                _tag("cbc", "CompanyID", str(p["tax_registration_id"]).strip(), indent=8),
                "        <cac:TaxScheme>",
                "          <cbc:ID>FC</cbc:ID>",
                "        </cac:TaxScheme>",
                "      </cac:PartyTaxScheme>",
            ])
        legal_name = str(p.get("legal_name") or p.get("name") or "").strip()
        out.append("      <cac:PartyLegalEntity>")
        out.append(_tag("cbc", "RegistrationName", legal_name, indent=8))
        if p.get("company_id"):
            out.append(_tag("cbc", "CompanyID", str(p["company_id"]).strip(), indent=8))
        out.append("      </cac:PartyLegalEntity>")

        contact = p.get("contact") or {}
        if include_contact and any(contact.get(k) for k in ("name", "phone", "email")):
            out.append("      <cac:Contact>")
            if contact.get("name"):
                out.append(_tag("cbc", "Name", str(contact["name"]).strip(), indent=8))
            if contact.get("phone"):
                out.append(_tag("cbc", "Telephone", str(contact["phone"]).strip(), indent=8))
            if contact.get("email"):
                out.append(_tag("cbc", "ElectronicMail", str(contact["email"]).strip(), indent=8))
            out.append("      </cac:Contact>")

        out.append("    </cac:Party>")
        out.append(f"  </cac:{tag_wrapper}>")

    _emit_party("AccountingSupplierParty", seller, include_contact=True)
    _emit_party("AccountingCustomerParty", buyer, include_contact=bool(buyer.get("contact")))

    if delivery_date:
        out.extend([
            "  <cac:Delivery>",
            _tag("cbc", "ActualDeliveryDate", delivery_date, indent=4),
            "  </cac:Delivery>",
        ])

    means_code = str(payment.get("means_code") or "58").strip()
    iban = re.sub(r"\s+", "", str(payment.get("iban") or "")).upper()
    bic = re.sub(r"\s+", "", str(payment.get("bic") or "")).upper()
    payment_id = str(payment.get("remittance_id") or inv_number).strip()
    out.append("  <cac:PaymentMeans>")
    out.append(_tag("cbc", "PaymentMeansCode", means_code, indent=4))
    if payment_id:
        out.append(_tag("cbc", "PaymentID", payment_id, indent=4))
    if iban:
        out.append("    <cac:PayeeFinancialAccount>")
        out.append(_tag("cbc", "ID", iban, indent=6))
        if payment.get("account_name"):
            out.append(_tag("cbc", "Name", str(payment["account_name"]).strip(), indent=6))
        if bic:
            out.extend([
                "      <cac:FinancialInstitutionBranch>",
                _tag("cbc", "ID", bic, indent=8),
                "      </cac:FinancialInstitutionBranch>",
            ])
        out.append("    </cac:PayeeFinancialAccount>")
    out.append("  </cac:PaymentMeans>")

    if payment_terms_note:
        out.extend([
            "  <cac:PaymentTerms>",
            _tag("cbc", "Note", payment_terms_note, indent=4),
            "  </cac:PaymentTerms>",
        ])

    for ac in compiled_ac:
        out.extend([
            "  <cac:AllowanceCharge>",
            f"    <cbc:ChargeIndicator>{'true' if ac['is_charge'] else 'false'}</cbc:ChargeIndicator>",
            _tag("cbc", "AllowanceChargeReason", ac["reason"], indent=4),
            _tag("cbc", "Amount", fmt2(ac["amount"]), {"currencyID": currency}, indent=4),
            "    <cac:TaxCategory>",
            _tag("cbc", "ID", ac["cat"], indent=6),
            _tag("cbc", "Percent", fmt2(ac["rate"]), indent=6),
            "      <cac:TaxScheme>",
            "        <cbc:ID>VAT</cbc:ID>",
            "      </cac:TaxScheme>",
            "    </cac:TaxCategory>",
            "  </cac:AllowanceCharge>",
        ])

    out.append("  <cac:TaxTotal>")
    out.append(_tag("cbc", "TaxAmount", fmt2(total_tax), {"currencyID": currency}, indent=4))
    for st in subtotals:
        out.extend([
            "    <cac:TaxSubtotal>",
            _tag("cbc", "TaxableAmount", fmt2(st["taxable"]), {"currencyID": currency}, indent=6),
            _tag("cbc", "TaxAmount", fmt2(st["tax_amt"]), {"currencyID": currency}, indent=6),
            "      <cac:TaxCategory>",
            _tag("cbc", "ID", st["cat"], indent=8),
            _tag("cbc", "Percent", fmt2(st["rate"]), indent=8),
        ])
        if st["ex_code"]:
            out.append(_tag("cbc", "TaxExemptionReasonCode", st["ex_code"], indent=8))
        if st["ex_reason"]:
            out.append(_tag("cbc", "TaxExemptionReason", st["ex_reason"], indent=8))
        out.extend([
            "        <cac:TaxScheme>",
            "          <cbc:ID>VAT</cbc:ID>",
            "        </cac:TaxScheme>",
            "      </cac:TaxCategory>",
            "    </cac:TaxSubtotal>",
        ])
    out.append("  </cac:TaxTotal>")

    out.append("  <cac:LegalMonetaryTotal>")
    out.append(_tag("cbc", "LineExtensionAmount", fmt2(line_ext_sum), {"currencyID": currency}, indent=4))
    out.append(_tag("cbc", "TaxExclusiveAmount", fmt2(tax_exclusive), {"currencyID": currency}, indent=4))
    out.append(_tag("cbc", "TaxInclusiveAmount", fmt2(tax_inclusive), {"currencyID": currency}, indent=4))
    if allowance_total != Decimal("0.00"):
        out.append(_tag("cbc", "AllowanceTotalAmount", fmt2(allowance_total), {"currencyID": currency}, indent=4))
    if charge_total != Decimal("0.00"):
        out.append(_tag("cbc", "ChargeTotalAmount", fmt2(charge_total), {"currencyID": currency}, indent=4))
    if prepaid != Decimal("0.00"):
        out.append(_tag("cbc", "PrepaidAmount", fmt2(prepaid), {"currencyID": currency}, indent=4))
    if rounding_amt != Decimal("0.00"):
        out.append(_tag("cbc", "PayableRoundingAmount", fmt2(rounding_amt), {"currencyID": currency}, indent=4))
    out.append(_tag("cbc", "PayableAmount", fmt2(payable), {"currencyID": currency}, indent=4))
    out.append("  </cac:LegalMonetaryTotal>")

    for ln in compiled_lines:
        out.append(f"  <cac:{line_tag}>")
        out.append(_tag("cbc", "ID", ln["id"], indent=4))
        out.append(_tag("cbc", qty_tag, fmt_qty(ln["qty"]), {"unitCode": ln["unit_code"]}, indent=4))
        out.append(_tag("cbc", "LineExtensionAmount", fmt2(ln["line_net"]), {"currencyID": currency}, indent=4))
        if ln["line_allowance"] != Decimal("0.00"):
            out.extend([
                "    <cac:AllowanceCharge>",
                "      <cbc:ChargeIndicator>false</cbc:ChargeIndicator>",
                "      <cbc:AllowanceChargeReason>Line discount</cbc:AllowanceChargeReason>",
                _tag("cbc", "Amount", fmt2(ln["line_allowance"]), {"currencyID": currency}, indent=6),
                "    </cac:AllowanceCharge>",
            ])
        if ln["line_charge"] != Decimal("0.00"):
            out.extend([
                "    <cac:AllowanceCharge>",
                "      <cbc:ChargeIndicator>true</cbc:ChargeIndicator>",
                "      <cbc:AllowanceChargeReason>Line surcharge</cbc:AllowanceChargeReason>",
                _tag("cbc", "Amount", fmt2(ln["line_charge"]), {"currencyID": currency}, indent=6),
                "    </cac:AllowanceCharge>",
            ])
        out.append("    <cac:Item>")
        if ln["description"]:
            out.append(_tag("cbc", "Description", ln["description"], indent=6))
        out.append(_tag("cbc", "Name", ln["name"], indent=6))
        if ln["seller_item_id"]:
            out.extend([
                "      <cac:SellersItemIdentification>",
                _tag("cbc", "ID", ln["seller_item_id"], indent=8),
                "      </cac:SellersItemIdentification>",
            ])
        out.extend([
            "      <cac:ClassifiedTaxCategory>",
            _tag("cbc", "ID", ln["cat"], indent=8),
            _tag("cbc", "Percent", fmt2(ln["rate"]), indent=8),
            "        <cac:TaxScheme>",
            "          <cbc:ID>VAT</cbc:ID>",
            "        </cac:TaxScheme>",
            "      </cac:ClassifiedTaxCategory>",
            "    </cac:Item>",
            "    <cac:Price>",
            _tag("cbc", "PriceAmount", fmt2(ln["unit_price"]), {"currencyID": currency}, indent=6),
        ])
        if ln["base_qty"] != Decimal("1"):
            out.append(_tag("cbc", "BaseQuantity", fmt_qty(ln["base_qty"]), {"unitCode": ln["unit_code"]}, indent=6))
        out.extend([
            "    </cac:Price>",
            f"  </cac:{line_tag}>",
        ])

    out.append(f"</{root_name}>")
    return "\n".join(line for line in out if line != "") + "\n"


def _local_name(tag: str) -> str:
    return tag.split("}", 1)[1] if "}" in tag else tag


def _find_child(elem: Optional[ET.Element], local: str) -> Optional[ET.Element]:
    if elem is None:
        return None
    for ch in elem:
        if _local_name(ch.tag) == local:
            return ch
    return None


def _find_children(elem: Optional[ET.Element], local: str) -> List[ET.Element]:
    if elem is None:
        return []
    return [ch for ch in elem if _local_name(ch.tag) == local]


def _find_path(elem: Optional[ET.Element], path: str) -> Optional[ET.Element]:
    cur = elem
    for seg in path.split("/"):
        cur = _find_child(cur, seg)
        if cur is None:
            return None
    return cur


def _text_path(elem: Optional[ET.Element], path: str) -> str:
    node = _find_path(elem, path)
    return (node.text or "").strip() if node is not None else ""


def validate_ubl_xml(xml_text: str, strict_leitweg: bool = False) -> Dict[str, Any]:
    """
    Validates an OASIS UBL 2.1 <Invoice> or <CreditNote> XML string 100% locally offline
    against core CEN EN 16931, Peppol BIS Billing 3.0, and German KoSIT XRechnung 3.0 rules.
    """
    errors: List[Dict[str, str]] = []
    warnings: List[Dict[str, str]] = []

    def add_err(rule_id: str, bt: str, msg: str) -> None:
        errors.append({"rule_id": rule_id, "term": bt, "severity": "FATAL", "message": msg})

    def add_warn(rule_id: str, bt: str, msg: str) -> None:
        warnings.append({"rule_id": rule_id, "term": bt, "severity": "WARNING", "message": msg})

    if "<!DOCTYPE" in xml_text.upper() or "<!ENTITY" in xml_text.upper():
        add_err("XML-SEC-XXE", "XML", "DOCTYPE and ENTITY declarations are forbidden in UBL 2.1 e-invoices.")
        return {"valid": False, "profile_detected": "unknown", "errors": errors, "warnings": warnings}

    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError as exc:
        add_err("XML-SYNTAX", "XML", f"Malformed XML syntax: {exc}")
        return {"valid": False, "profile_detected": "unknown", "errors": errors, "warnings": warnings}

    root_local = _local_name(root.tag)
    if root_local not in ("Invoice", "CreditNote"):
        add_err("UBL-ROOT", "Document", f"Root element must be UBL 2.1 <Invoice> or <CreditNote>, got <{root_local}>.")
        return {"valid": False, "profile_detected": "unknown", "errors": errors, "warnings": warnings}

    is_cn = root_local == "CreditNote"

    # PEPPOL-EN16931-R008: Document MUST NOT contain empty elements
    for node in root.iter():
        if len(node) == 0 and len(node.attrib) == 0 and ((node.text or "").strip() == ""):
            add_err("PEPPOL-EN16931-R008", _local_name(node.tag), f"Document MUST NOT contain empty XML element <{_local_name(node.tag)}/>.")
        elif len(node) == 0 and ((node.text or "").strip() == ""):
            add_err("PEPPOL-EN16931-R008", _local_name(node.tag), f"Element <{_local_name(node.tag)}> has attributes but empty text value.")

    cust_id = _text_path(root, "CustomizationID")
    prof_id = _text_path(root, "ProfileID")
    is_xrechnung = "xrechnung" in cust_id.lower()
    profile_detected = "xrechnung-3.0" if is_xrechnung else ("peppol-bis-3.0" if "peppol.eu" in cust_id.lower() else ("en16931" if "en16931" in cust_id.lower() else "custom"))

    if not cust_id:
        add_err("BR-01", "BT-24", "An Invoice shall have a Specification identifier (cbc:CustomizationID).")
    elif "urn:cen.eu:en16931:2017" not in cust_id:
        add_warn("PEPPOL-EN16931-R004", "BT-24", f"CustomizationID {cust_id!r} does not reference urn:cen.eu:en16931:2017.")
    if not prof_id:
        add_err("PEPPOL-EN16931-R001", "BT-23", "Business process type (cbc:ProfileID) MUST be provided.")

    inv_id = _text_path(root, "ID")
    if not inv_id:
        add_err("BR-02", "BT-1", "An Invoice shall have an Invoice number (cbc:ID).")

    issue_date = _text_path(root, "IssueDate")
    if not issue_date:
        add_err("BR-03", "BT-2", "An Invoice shall have an Invoice issue date (cbc:IssueDate).")
    else:
        try:
            dt.date.fromisoformat(issue_date)
        except ValueError:
            add_err("PEPPOL-EN16931-F001", "BT-2", f"IssueDate {issue_date!r} must be a valid YYYY-MM-DD calendar date.")

    type_code = _text_path(root, "CreditNoteTypeCode" if is_cn else "InvoiceTypeCode")
    if not type_code:
        add_err("BR-04", "BT-3", "An Invoice shall have an Invoice type code.")
    elif is_cn and type_code not in VALID_CREDITNOTE_TYPES:
        add_err("BR-04", "BT-3", f"Invalid CreditNoteTypeCode {type_code!r} (expected '381').")
    elif not is_cn and type_code not in VALID_INVOICE_TYPES:
        add_warn("BR-04", "BT-3", f"Uncommon InvoiceTypeCode {type_code!r}.")

    currency = _text_path(root, "DocumentCurrencyCode")
    if not currency or not ISO_CURRENCY_RE.match(currency):
        add_err("BR-05", "BT-5", f"DocumentCurrencyCode (BT-5) must be a valid 3-letter ISO 4217 code, got {currency!r}.")

    # PEPPOL-EN16931-R051: All currencyID attributes must match DocumentCurrencyCode (except TaxTotal in tax currency)
    if currency:
        for node in root.iter():
            cid = node.attrib.get("currencyID")
            if cid and cid != currency:
                add_err("PEPPOL-EN16931-R051", _local_name(node.tag), f"All currencyID attributes must match DocumentCurrencyCode {currency!r}, got {cid!r}.")

    buyer_ref = _text_path(root, "BuyerReference")
    order_ref = _text_path(root, "OrderReference/ID")
    if is_xrechnung:
        if not buyer_ref:
            add_err("BR-DE-15", "BT-10", "XRechnung 3.0 requires a Buyer reference / Leitweg-ID (cbc:BuyerReference, BT-10).")
    else:
        if not buyer_ref and not order_ref:
            add_err("PEPPOL-EN16931-R003", "BT-10 / BT-13", "A buyer reference (cbc:BuyerReference) or purchase order reference (cac:OrderReference/cbc:ID) MUST be provided.")

    # Supplier & Customer checks
    sup_party = _find_path(root, "AccountingSupplierParty/Party")
    cus_party = _find_path(root, "AccountingCustomerParty/Party")

    sup_legal = _text_path(sup_party, "PartyLegalEntity/RegistrationName")
    cus_legal = _text_path(cus_party, "PartyLegalEntity/RegistrationName")
    if not sup_legal:
        add_err("BR-06", "BT-27", "An Invoice shall contain the Seller name (PartyLegalEntity/RegistrationName).")
    if not cus_legal:
        add_err("BR-07", "BT-44", "An Invoice shall contain the Buyer name (PartyLegalEntity/RegistrationName).")

    sup_ep = _find_child(sup_party, "EndpointID")
    if sup_ep is None or not (sup_ep.text or "").strip():
        add_err("PEPPOL-EN16931-R020", "BT-34", "Seller electronic address (cbc:EndpointID) MUST be provided.")
    elif not sup_ep.attrib.get("schemeID"):
        add_err("PEPPOL-EN16931-R020", "BT-34-1", "Seller EndpointID MUST carry a non-empty @schemeID attribute.")
    elif sup_ep.attrib.get("schemeID") == "0208":
        ok_kbo, kbo_msg = validate_belgian_kbo_0208((sup_ep.text or "").strip())
        if not ok_kbo:
            add_err("PEPPOL-COMMON-R062", "BT-34", kbo_msg)

    cus_ep = _find_child(cus_party, "EndpointID")
    if cus_ep is None or not (cus_ep.text or "").strip():
        add_err("PEPPOL-EN16931-R010", "BT-49", "Buyer electronic address (cbc:EndpointID) MUST be provided.")
    elif not cus_ep.attrib.get("schemeID"):
        add_err("PEPPOL-EN16931-R010", "BT-49-1", "Buyer EndpointID MUST carry a non-empty @schemeID attribute.")
    else:
        c_scheme = cus_ep.attrib.get("schemeID", "")
        c_val = (cus_ep.text or "").strip()
        if c_scheme == "0208":
            ok_kbo, kbo_msg = validate_belgian_kbo_0208(c_val)
            if not ok_kbo:
                add_err("PEPPOL-COMMON-R062", "BT-49", kbo_msg)
        if (c_scheme == "0204" or strict_leitweg) and buyer_ref:
            ok_lw, lw_msg = validate_leitweg_id(buyer_ref)
            if not ok_lw:
                add_err("BR-DE-15-LEITWEG", "BT-10", lw_msg)

    # Postal addresses
    for label, pnode, rule_country, rule_city_zip in (
        ("Seller", sup_party, "BR-09", ("BR-DE-3", "BR-DE-4")),
        ("Buyer", cus_party, "BR-11", ("BR-DE-8", "BR-DE-9")),
    ):
        addr = _find_child(pnode, "PostalAddress")
        cc = _text_path(addr, "Country/IdentificationCode")
        if not cc:
            add_err(rule_country, "PostalAddress", f"{label} PostalAddress must include Country/IdentificationCode.")
        if is_xrechnung:
            if not _text_path(addr, "CityName"):
                add_err(rule_city_zip[0], "PostalAddress", f"XRechnung requires {label} PostalAddress/CityName.")
            if not _text_path(addr, "PostalZone"):
                add_err(rule_city_zip[1], "PostalAddress", f"XRechnung requires {label} PostalAddress/PostalZone.")

    # Tax IDs (BT-31 VAT / BT-32 FC)
    sup_vat_id = ""
    sup_fc_id = ""
    for pts in _find_children(sup_party, "PartyTaxScheme"):
        cid = _text_path(pts, "CompanyID")
        scheme = _text_path(pts, "TaxScheme/ID")
        if scheme == "VAT":
            sup_vat_id = cid
        elif scheme == "FC":
            sup_fc_id = cid

    cus_vat_id = ""
    for pts in _find_children(cus_party, "PartyTaxScheme"):
        if _text_path(pts, "TaxScheme/ID") == "VAT":
            cus_vat_id = _text_path(pts, "CompanyID")

    if is_xrechnung:
        if not sup_vat_id and not sup_fc_id:
            add_err("BR-DE-16", "BT-31 / BT-32", "XRechnung requires Seller VAT identifier (BT-31) or tax registration identifier (BT-32, TaxScheme=FC).")
        contact = _find_child(sup_party, "Contact")
        if contact is None:
            add_err("BR-DE-2", "BG-6", "XRechnung requires Seller Contact (cac:Contact).")
        else:
            if not _text_path(contact, "Name"):
                add_err("BR-DE-5", "BT-41", "XRechnung requires Seller Contact point (cac:Contact/cbc:Name).")
            if not _text_path(contact, "Telephone"):
                add_err("BR-DE-6", "BT-42", "XRechnung requires Seller Contact telephone number (cac:Contact/cbc:Telephone).")
            if not _text_path(contact, "ElectronicMail"):
                add_err("BR-DE-7", "BT-43", "XRechnung requires Seller Contact email address (cac:Contact/cbc:ElectronicMail).")

    # PaymentMeans & IBAN check (BR-DE-1 / BR-DE-19)
    pmeans = _find_children(root, "PaymentMeans")
    if is_xrechnung and not pmeans:
        add_err("BR-DE-1", "BG-16", "XRechnung requires Payment instructions (cac:PaymentMeans).")
    for pm in pmeans:
        pm_code = _text_path(pm, "PaymentMeansCode")
        iban_txt = _text_path(pm, "PayeeFinancialAccount/ID")
        if pm_code in SEPA_CREDIT_MEANS:
            if not iban_txt:
                add_err("BR-DE-19", "BT-84", f"PaymentMeansCode {pm_code} (SEPA Credit Transfer) requires PayeeFinancialAccount/ID (IBAN).")
            elif not compute_iban_mod97(iban_txt):
                add_err("BR-DE-19", "BT-84", f"Payee IBAN {iban_txt!r} failed ISO 13616 / ISO 7064 Modulo-97 check.")

    # Lines & Monetary Totals (BR-16, BR-27, PEPPOL-EN16931-R120, BR-CO-10..17)
    line_nodes = _find_children(root, "CreditNoteLine" if is_cn else "InvoiceLine")
    if not line_nodes:
        add_err("BR-16", "BG-25", "An Invoice shall have at least one Invoice line.")

    seen_line_ids = set()
    sum_line_net = Decimal("0.00")
    bucket_taxable: Dict[Tuple[str, Decimal], Decimal] = {}

    for idx, ln in enumerate(line_nodes, start=1):
        lid = _text_path(ln, "ID")
        if not lid:
            add_err("BR-21", "BT-126", f"Line #{idx} is missing cbc:ID.")
        elif lid in seen_line_ids:
            add_err("BR-21", "BT-126", f"Duplicate InvoiceLine ID {lid!r}.")
        else:
            seen_line_ids.add(lid)

        qnode = _find_child(ln, "CreditedQuantity" if is_cn else "InvoicedQuantity")
        qty = Decimal("0")
        if qnode is None or not (qnode.text or "").strip():
            add_err("BR-22", "BT-129", f"Line {lid or idx} is missing InvoicedQuantity.")
        else:
            if not qnode.attrib.get("unitCode"):
                add_err("BR-23", "BT-130", f"Line {lid or idx} InvoicedQuantity must have a @unitCode attribute.")
            qty = d_dec(qnode.text, "0")

        lnet_txt = _text_path(ln, "LineExtensionAmount")
        lnet = d_dec(lnet_txt, "0") if lnet_txt else Decimal("0.00")
        sum_line_net = round2(sum_line_net + lnet)

        if not _text_path(ln, "Item/Name"):
            add_err("BR-25", "BT-153", f"Line {lid or idx} must have an Item Name (cac:Item/cbc:Name).")

        price_txt = _text_path(ln, "Price/PriceAmount")
        base_q_txt = _text_path(ln, "Price/BaseQuantity")
        base_q = d_dec(base_q_txt, "1") if base_q_txt else Decimal("1")
        if not price_txt:
            add_err("BR-26", "BT-146", f"Line {lid or idx} must have an Item net price (cac:Price/cbc:PriceAmount).")
        else:
            p_amt = d_dec(price_txt, "0")
            if p_amt < Decimal("0"):
                add_err("BR-27", "BT-146", f"Line {lid or idx} Item net price (BT-146) shall NOT be negative (got {p_amt}). Use negative quantity or AllowanceCharge.")
            # Line net calculation check (PEPPOL-EN16931-R120)
            l_allow = Decimal("0.00")
            l_charge = Decimal("0.00")
            for lac in _find_children(ln, "AllowanceCharge"):
                ind = _text_path(lac, "ChargeIndicator").lower() == "true"
                a_val = d_dec(_text_path(lac, "Amount"), "0")
                if ind:
                    l_charge = round2(l_charge + a_val)
                else:
                    l_allow = round2(l_allow + a_val)
            expected_lnet = round2((qty * p_amt / base_q) - l_allow + l_charge)
            if abs(expected_lnet - lnet) > Decimal("0.01"):
                add_err("PEPPOL-EN16931-R120", "BT-131", f"Line {lid or idx} net amount {fmt2(lnet)} does not match calculated {fmt2(expected_lnet)}.")

        lcat = _text_path(ln, "Item/ClassifiedTaxCategory/ID").upper()
        lrate_txt = _text_path(ln, "Item/ClassifiedTaxCategory/Percent")
        lrate = round2(d_dec(lrate_txt, "0")) if lrate_txt else Decimal("0.00")
        if not lcat:
            add_err("BR-CO-04", "BT-151", f"Line {lid or idx} must specify Item/ClassifiedTaxCategory/ID.")
        else:
            bucket_taxable[(lcat, lrate)] = round2(bucket_taxable.get((lcat, lrate), Decimal("0.00")) + lnet)

    # Document-level AllowanceCharge
    doc_allow = Decimal("0.00")
    doc_charge = Decimal("0.00")
    for ac in _find_children(root, "AllowanceCharge"):
        is_c = _text_path(ac, "ChargeIndicator").lower() == "true"
        amt = round2(d_dec(_text_path(ac, "Amount"), "0"))
        acat = _text_path(ac, "TaxCategory/ID").upper()
        arate = round2(d_dec(_text_path(ac, "TaxCategory/Percent"), "0"))
        if is_c:
            doc_charge = round2(doc_charge + amt)
            if acat:
                bucket_taxable[(acat, arate)] = round2(bucket_taxable.get((acat, arate), Decimal("0.00")) + amt)
        else:
            doc_allow = round2(doc_allow + amt)
            if acat:
                bucket_taxable[(acat, arate)] = round2(bucket_taxable.get((acat, arate), Decimal("0.00")) - amt)

    lmt = _find_child(root, "LegalMonetaryTotal")
    if lmt is None:
        add_err("BR-12", "BG-22", "LegalMonetaryTotal is required.")
    else:
        bt106 = round2(d_dec(_text_path(lmt, "LineExtensionAmount"), "0"))
        bt107 = round2(d_dec(_text_path(lmt, "AllowanceTotalAmount"), "0"))
        bt108 = round2(d_dec(_text_path(lmt, "ChargeTotalAmount"), "0"))
        bt109 = round2(d_dec(_text_path(lmt, "TaxExclusiveAmount"), "0"))
        bt112 = round2(d_dec(_text_path(lmt, "TaxInclusiveAmount"), "0"))
        bt113 = round2(d_dec(_text_path(lmt, "PrepaidAmount"), "0"))
        bt114 = round2(d_dec(_text_path(lmt, "PayableRoundingAmount"), "0"))
        bt115 = round2(d_dec(_text_path(lmt, "PayableAmount"), "0"))

        if bt106 != sum_line_net:
            add_err("BR-CO-10", "BT-106", f"LineExtensionAmount ({fmt2(bt106)}) must equal sum of InvoiceLine net amounts ({fmt2(sum_line_net)}).")
        if bt107 != doc_allow:
            add_err("BR-CO-11", "BT-107", f"AllowanceTotalAmount ({fmt2(bt107)}) must equal sum of document allowances ({fmt2(doc_allow)}).")
        if bt108 != doc_charge:
            add_err("BR-CO-12", "BT-108", f"ChargeTotalAmount ({fmt2(bt108)}) must equal sum of document charges ({fmt2(doc_charge)}).")

        expected_bt109 = round2(bt106 - bt107 + bt108)
        if bt109 != expected_bt109:
            add_err("BR-CO-13", "BT-109", f"TaxExclusiveAmount ({fmt2(bt109)}) must equal LineExtension - Allowance + Charge ({fmt2(expected_bt109)}).")

        tax_totals = _find_children(root, "TaxTotal")
        doc_tax_total = Decimal("0.00")
        if not tax_totals:
            add_err("BR-13", "BT-110", "At least one cac:TaxTotal element is required.")
        else:
            tt = tax_totals[0]
            doc_tax_total = round2(d_dec(_text_path(tt, "TaxAmount"), "0"))
            sub_nodes = _find_children(tt, "TaxSubtotal")
            sum_sub_tax = Decimal("0.00")
            ae_count = 0

            for sn in sub_nodes:
                st_taxable = round2(d_dec(_text_path(sn, "TaxableAmount"), "0"))
                st_tax = round2(d_dec(_text_path(sn, "TaxAmount"), "0"))
                scat = _text_path(sn, "TaxCategory/ID").upper()
                srate = round2(d_dec(_text_path(sn, "TaxCategory/Percent"), "0"))
                ex_reason = _text_path(sn, "TaxCategory/TaxExemptionReason")
                ex_code = _text_path(sn, "TaxCategory/TaxExemptionReasonCode")
                sum_sub_tax = round2(sum_sub_tax + st_tax)

                expected_bucket_taxable = bucket_taxable.get((scat, srate))
                if expected_bucket_taxable is not None and st_taxable != expected_bucket_taxable:
                    add_err(f"BR-{scat}-08", "BT-116", f"TaxSubtotal TaxableAmount ({fmt2(st_taxable)}) for ({scat}, {fmt2(srate)}%) does not match bucket sum ({fmt2(expected_bucket_taxable)}).")

                expected_st_tax = Decimal("0.00") if scat in ZERO_RATE_CATEGORIES else round2(st_taxable * srate / Decimal("100"))
                if st_tax != expected_st_tax:
                    add_err("BR-CO-17", "BT-117", f"TaxSubtotal TaxAmount ({fmt2(st_tax)}) must equal TaxableAmount * Percent ({fmt2(expected_st_tax)}).")

                if scat == "S":
                    if srate <= Decimal("0"):
                        add_err("BR-S-05", "BT-119", "Standard rated (S) VAT category must have a VAT rate > 0.")
                    if not sup_vat_id and not sup_fc_id:
                        add_err("BR-S-02", "BT-31", "Invoice with Standard rated (S) VAT requires Seller VAT ID or tax registration.")
                elif scat in ZERO_RATE_CATEGORIES:
                    if srate != Decimal("0.00"):
                        add_err(f"BR-{scat}-05", "BT-119", f"VAT category {scat} must have a VAT rate of 0.00% (got {fmt2(srate)}%).")
                    if st_tax != Decimal("0.00"):
                        add_err(f"BR-{scat}-09", "BT-117", f"VAT category {scat} must have TaxAmount 0.00 (got {fmt2(st_tax)}).")
                    if scat in EXEMPTION_REASON_CATEGORIES and not ex_reason and not ex_code:
                        add_err(f"BR-{scat}-10", "BT-120 / BT-121", f"VAT category {scat} requires TaxExemptionReason or TaxExemptionReasonCode.")
                    if scat == "AE":
                        ae_count += 1
                        if not sup_vat_id or not cus_vat_id:
                            add_err("BR-AE-02", "BT-31 / BT-48", "Reverse charge (AE) invoice requires both Seller VAT ID (BT-31) and Buyer VAT ID (BT-48).")

            if ae_count > 1:
                add_err("BR-AE-01", "BG-23", "An Invoice with Reverse charge (AE) shall have at most one AE TaxSubtotal.")

            if doc_tax_total != sum_sub_tax:
                add_err("BR-CO-14", "BT-110", f"TaxTotal/TaxAmount ({fmt2(doc_tax_total)}) must equal sum of TaxSubtotal/TaxAmount ({fmt2(sum_sub_tax)}).")

        expected_bt112 = round2(bt109 + doc_tax_total)
        if bt112 != expected_bt112:
            add_err("BR-CO-15", "BT-112", f"TaxInclusiveAmount ({fmt2(bt112)}) must equal TaxExclusiveAmount + TaxAmount ({fmt2(expected_bt112)}).")

        expected_bt115 = round2(bt112 - bt113 + bt114)
        if bt115 != expected_bt115:
            add_err("BR-CO-16", "BT-115", f"PayableAmount ({fmt2(bt115)}) must equal TaxInclusive - Prepaid + Rounding ({fmt2(expected_bt115)}).")

        if bt115 > Decimal("0.00") and not is_cn:
            due_date = _text_path(root, "DueDate")
            pterms = _text_path(root, "PaymentTerms/Note")
            if not due_date and not pterms:
                add_err("BR-CO-25", "BT-9 / BT-20", "When PayableAmount > 0, either Payment due date (BT-9) or Payment terms (BT-20) must be present.")

    return {
        "valid": len(errors) == 0,
        "root_type": root_local,
        "profile_detected": profile_detected,
        "invoice_id": inv_id,
        "errors_count": len(errors),
        "warnings_count": len(warnings),
        "errors": errors,
        "warnings": warnings,
    }


def optional_cloud_call(endpoint_path: str, payload: Dict[str, Any], api_key: str, base_url: str) -> Dict[str, Any]:
    """Optional opt-in helper ONLY used when the user explicitly passes `--cloud`."""
    if not api_key:
        raise RuntimeError("--cloud mode requires `--key` or `INVOICESPEC_API_KEY`. Omit `--cloud` to run 100% locally offline for free.")
    req = urllib.request.Request(
        url=base_url.rstrip("/") + endpoint_path,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json; charset=utf-8",
            "X-License-Key": api_key,
            "User-Agent": f"peppol-xrechnung-ubl-toolkit/{VERSION}",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=25) as resp:
        return json.loads(resp.read().decode("utf-8"))


# ================= BUILT-IN OFFLINE SELF-TEST SUITE =================
class PeppolToolkitSelfTests(unittest.TestCase):
    def _sample_xrechnung_json(self) -> Dict[str, Any]:
        cd = compute_leitweg_check_digits("04011000", "12345")
        lw = f"04011000-12345-{cd}"
        return {
            "target_profile": "xrechnung-3.0",
            "invoice": {
                "number": "INV-2027-0042",
                "issue_date": "2027-01-04",
                "due_date": "2027-01-18",
                "currency": "EUR",
                "buyer_reference": lw,
                "order_reference": "PO-2027-991",
                "seller": {
                    "name": "CloudTools GmbH",
                    "vat_id": "DE298417523",
                    "endpoint_id": {"scheme": "9930", "value": "DE298417523"},
                    "address": {"street": "Friedrichstr. 88", "city": "Berlin", "postal_code": "10117", "country": "DE"},
                    "contact": {"name": "Billing Ops", "phone": "+49-30-5550192", "email": "billing@cloudtools.de"},
                },
                "buyer": {
                    "name": "Mittelstand Maschinenbau AG",
                    "vat_id": "DE129483710",
                    "endpoint_id": {"scheme": "0204", "value": lw},
                    "address": {"street": "Maximilianstr. 12", "city": "Munich", "postal_code": "80539", "country": "DE"},
                },
                "payment": {"means_code": "58", "iban": "DE89370400440532013000"},
                "lines": [
                    {"id": "1", "name": "Annual B2B SaaS Subscription", "quantity": 1, "unit_code": "C62", "net_unit_price": "1200.00", "vat_category": "S", "vat_rate": 19},
                    {"id": "2", "name": "Printed Compliance Handbook", "quantity": 2, "unit_code": "C62", "net_unit_price": "25.50", "vat_category": "S", "vat_rate": 7},
                ],
                "allowances_charges": [
                    {"is_charge": False, "amount": "100.00", "reason": "Annual prepay discount", "vat_category": "S", "vat_rate": 19}
                ],
            },
        }

    def test_01_compile_and_validate_xrechnung_mixed_vat(self) -> None:
        xml_out = compile_ubl_xml(self._sample_xrechnung_json())
        res = validate_ubl_xml(xml_out, strict_leitweg=True)
        self.assertTrue(res["valid"], f"Expected valid XRechnung 3.0 XML, got errors: {res['errors']}")
        self.assertEqual(res["profile_detected"], "xrechnung-3.0")
        # Net 19% = 1200 - 100 = 1100 -> VAT 209.00; Net 7% = 51.00 -> VAT 3.57; Total Tax = 212.57; Payable = 1151 + 212.57 = 1363.57
        self.assertIn("<cbc:TaxAmount currencyID=\"EUR\">212.57</cbc:TaxAmount>", xml_out)
        self.assertIn("<cbc:PayableAmount currencyID=\"EUR\">1363.57</cbc:PayableAmount>", xml_out)

    def test_02_peppol_bis3_reverse_charge_and_belgian_0208_kbo(self) -> None:
        # Valid Belgian KBO: 0403170701 -> 4031707 % 97 = 96 -> 97 - 96 = 01
        payload = {
            "target_profile": "peppol-bis-3.0",
            "invoice": {
                "number": "EU-RC-2027-01",
                "issue_date": "2027-02-01",
                "due_date": "2027-02-15",
                "currency": "EUR",
                "order_reference": "BE-PO-774",
                "seller": {
                    "name": "CloudTools GmbH",
                    "vat_id": "DE298417523",
                    "endpoint_id": {"scheme": "9930", "value": "DE298417523"},
                    "address": {"street": "Friedrichstr. 88", "city": "Berlin", "postal_code": "10117", "country": "DE"},
                },
                "buyer": {
                    "name": "Antwerp Logistics NV",
                    "vat_id": "BE0403170701",
                    "endpoint_id": {"scheme": "0208", "value": "0403170701"},
                    "address": {"street": "Meir 24", "city": "Antwerpen", "postal_code": "2000", "country": "BE"},
                },
                "payment": {"means_code": "58", "iban": "DE89370400440532013000"},
                "lines": [
                    {
                        "id": "1",
                        "name": "Cross-Border API Integration Retainer",
                        "quantity": 10,
                        "unit_code": "HUR",
                        "net_unit_price": "95.00",
                        "vat_category": "AE",
                        "vat_rate": 0,
                        "exemption_reason_code": "VATEX-EU-AE",
                        "exemption_reason": "Reverse charge pursuant to Art. 196 Council Directive 2006/112/EC",
                    }
                ],
            },
        }
        xml_out = compile_ubl_xml(payload)
        res = validate_ubl_xml(xml_out)
        self.assertTrue(res["valid"], f"Expected valid Peppol BIS 3.0 AE XML, got: {res['errors']}")
        self.assertEqual(res["profile_detected"], "peppol-bis-3.0")

    def test_03_credit_note_381_roundtrip(self) -> None:
        doc = self._sample_xrechnung_json()
        doc["invoice"]["type_code"] = "381"
        doc["invoice"]["number"] = "CN-2027-0001"
        xml_out = compile_ubl_xml(doc)
        self.assertIn("<CreditNote ", xml_out)
        res = validate_ubl_xml(xml_out)
        self.assertTrue(res["valid"], f"CreditNote 381 failed validation: {res['errors']}")

    def test_04_negative_rules_catch_real_violations(self) -> None:
        valid_xml = compile_ubl_xml(self._sample_xrechnung_json())

        # 1) 1-cent PayableAmount drift -> BR-CO-16
        bad_math = valid_xml.replace("1363.57</cbc:PayableAmount>", "1363.58</cbc:PayableAmount>")
        r1 = validate_ubl_xml(bad_math)
        self.assertFalse(r1["valid"])
        self.assertTrue(any(e["rule_id"] == "BR-CO-16" for e in r1["errors"]))

        # 2) Corrupted IBAN check digit -> BR-DE-19
        bad_iban = valid_xml.replace("DE89370400440532013000", "DE00370400440532013000")
        r2 = validate_ubl_xml(bad_iban)
        self.assertFalse(r2["valid"])
        self.assertTrue(any(e["rule_id"] == "BR-DE-19" for e in r2["errors"]))

        # 3) Negative unit price -> BR-27
        bad_price = valid_xml.replace(">25.50</cbc:PriceAmount>", ">-25.50</cbc:PriceAmount>")
        r3 = validate_ubl_xml(bad_price)
        self.assertFalse(r3["valid"])
        self.assertTrue(any(e["rule_id"] == "BR-27" for e in r3["errors"]))

        # 4) Empty XML tag -> PEPPOL-EN16931-R008
        bad_empty = valid_xml.replace("</cbc:IssueDate>", "</cbc:IssueDate>\n  <cbc:Note/>")
        r4 = validate_ubl_xml(bad_empty)
        self.assertFalse(r4["valid"])
        self.assertTrue(any(e["rule_id"] == "PEPPOL-EN16931-R008" for e in r4["errors"]))

        # 5) Invalid Leitweg-ID check digit -> BR-DE-15-LEITWEG
        bad_lw = re.sub(r"04011000-12345-[0-9]{2}", "04011000-12345-99", valid_xml)
        r5 = validate_ubl_xml(bad_lw, strict_leitweg=True)
        self.assertFalse(r5["valid"])
        self.assertTrue(any(e["rule_id"] == "BR-DE-15-LEITWEG" for e in r5["errors"]))


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="peppol_toolkit.py",
        description="100% Offline, Zero-API-Key CEN EN 16931 / Peppol BIS 3.0 / XRechnung 3.0.2 UBL 2.1 Compiler & Validator",
    )
    parser.add_argument("--selftest", action="store_true", help="Run offline unit & compliance self-tests (no API key, no network)")
    parser.add_argument("--version", action="version", version=f"peppol-xrechnung-ubl-toolkit {VERSION}")

    sub = parser.add_subparsers(dest="command")

    p_comp = sub.add_parser("compile", aliases=["convert"], help="Compile JSON invoice/credit-note into OASIS UBL 2.1 XML locally")
    p_comp.add_argument("input", help="Input JSON file path")
    p_comp.add_argument("-o", "--out", default="", help="Output UBL XML file path (prints to stdout if omitted)")
    p_comp.add_argument("--profile", default="", help="Override profile: xrechnung-3.0 or peppol-bis-3.0")
    p_comp.add_argument("--no-validate", action="store_true", help="Skip post-compile EN 16931 rule check")
    p_comp.add_argument("--cloud", action="store_true", help="Optional: send to hosted stateless API instead of local engine")
    p_comp.add_argument("--key", default="", help="API key (ONLY used when --cloud is explicitly requested)")

    p_val = sub.add_parser("validate", help="Validate UBL 2.1 XML file locally offline against EN 16931 / XRechnung / Peppol rules")
    p_val.add_argument("input", help="Input UBL 2.1 XML file path")
    p_val.add_argument("--strict-leitweg", action="store_true", help="Enforce ISO 7064 Mod 97-10 Leitweg-ID checksum on BT-10")
    p_val.add_argument("--json", action="store_true", help="Emit structured JSON validation report")
    p_val.add_argument("--cloud", action="store_true", help="Optional: validate via hosted stateless API instead of local engine")
    p_val.add_argument("--key", default="", help="API key (ONLY used when --cloud is explicitly requested)")

    p_id = sub.add_parser("check-id", help="Offline checksum validator for IBAN, German Leitweg-ID, or Belgian 0208 KBO")
    p_id.add_argument("kind", choices=["iban", "leitweg", "kbo0208"], help="Identifier type")
    p_id.add_argument("value", help="Identifier string")

    args = parser.parse_args(argv)

    if args.selftest:
        suite = unittest.defaultTestLoader.loadTestsFromTestCase(PeppolToolkitSelfTests)
        result = unittest.TextTestRunner(stream=sys.stdout, verbosity=2).run(suite)
        return 0 if result.wasSuccessful() else 1

    if not args.command:
        parser.print_help()
        return 0

    if args.command == "check-id":
        if args.kind == "iban":
            ok = compute_iban_mod97(args.value)
            print(json.dumps({"kind": "iban", "value": args.value, "valid": ok}, indent=2))
            return 0 if ok else 2
        if args.kind == "leitweg":
            ok, msg = validate_leitweg_id(args.value)
            print(json.dumps({"kind": "leitweg", "value": args.value, "valid": ok, "detail": msg}, indent=2))
            return 0 if ok else 2
        ok, msg = validate_belgian_kbo_0208(args.value)
        print(json.dumps({"kind": "kbo0208", "value": args.value, "valid": ok, "detail": msg}, indent=2))
        return 0 if ok else 2

    in_path = Path(args.input)
    if not in_path.is_file():
        print(f"Error: input file not found: {in_path}", file=sys.stderr)
        return 1

    if args.command in ("compile", "convert"):
        payload = json.loads(in_path.read_text(encoding="utf-8-sig"))
        if args.profile:
            payload["target_profile"] = args.profile
        if args.cloud:
            api_key = args.key or os.environ.get("INVOICESPEC_API_KEY", "")
            base_url = os.environ.get("INVOICESPEC_API_URL", "https://invoicespec-edge.pages.dev/api/v1")
            res = optional_cloud_call("/convert", payload, api_key, base_url)
            print(json.dumps(res, indent=2))
            return 0 if res.get("valid", True) else 2

        xml_str = compile_ubl_xml(payload)
        if not args.no_validate:
            report = validate_ubl_xml(xml_str)
            if not report["valid"]:
                print(json.dumps(report, indent=2), file=sys.stderr)
                return 2
        if args.out:
            out_p = Path(args.out)
            out_p.parent.mkdir(parents=True, exist_ok=True)
            out_p.write_text(xml_str, encoding="utf-8", newline="\n")
            print(f"[OFFLINE COMPILE & VALIDATE PASS] Wrote {len(xml_str)} bytes -> {out_p}")
        else:
            sys.stdout.write(xml_str)
        return 0

    if args.command == "validate":
        xml_str = in_path.read_text(encoding="utf-8-sig")
        if args.cloud:
            api_key = args.key or os.environ.get("INVOICESPEC_API_KEY", "")
            base_url = os.environ.get("INVOICESPEC_API_URL", "https://invoicespec-edge.pages.dev/api/v1")
            res = optional_cloud_call("/validate", {"xml": xml_str}, api_key, base_url)
            print(json.dumps(res, indent=2))
            return 0 if res.get("valid") else 2

        report = validate_ubl_xml(xml_str, strict_leitweg=args.strict_leitweg)
        if args.json:
            print(json.dumps(report, indent=2))
        else:
            status = "PASS" if report["valid"] else "FAIL"
            print(f"[OFFLINE EN16931 VALIDATION {status}] root={report['root_type']} profile={report['profile_detected']} id={report['invoice_id'] or '(none)'}")
            for err in report["errors"]:
                print(f"  [FATAL] {err['rule_id']} ({err['term']}): {err['message']}")
            for warn in report["warnings"]:
                print(f"  [WARN]  {warn['rule_id']} ({warn['term']}): {warn['message']}")
        return 0 if report["valid"] else 2

    return 0


if __name__ == "__main__":
    import os
    sys.exit(main())
