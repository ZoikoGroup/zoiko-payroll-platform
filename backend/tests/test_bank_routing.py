"""
tests/test_bank_routing.py
---------------------------
Multi-jurisdiction routing / bank-code abstraction (ZP-MJR-2026-001).

Covers the resolver (bank_routing.py), the schema/property wiring, the
Bank Transfer File exporters' jurisdiction-aware routing column, and the
hard guarantee that India's BTF output stays byte-identical to the
pre-refactor format while every other jurisdiction gets its canonical
routing header and code.
"""

from decimal import Decimal
from datetime import date

from app.modules.payroll import bank_routing as br
from app.modules.payroll.bank_export import BankExportRow, get_exporter


# ── Resolver unit tests ─────────────────────────────────────────────────

def _emp(country=None, ifsc=None, compliance=None):
    from types import SimpleNamespace
    return SimpleNamespace(country_code=country, ifsc=ifsc, compliance_fields=compliance or {})


def test_resolve_routing_india_uses_dedicated_column():
    assert br.resolve_routing(_emp("IN", ifsc="HDFC0001234")) == [
        {"key": "ifsc", "label": "IFSC", "value": "HDFC0001234"},
    ]


def test_resolve_routing_india_empty_ifsc_returns_blank_value():
    assert br.resolve_routing(_emp("IN", ifsc=None)) == [
        {"key": "ifsc", "label": "IFSC", "value": ""},
    ]


def test_resolve_routing_uk_us_from_compliance_fields():
    assert br.resolve_routing(_emp("UK", compliance={"sort_code": "40-12-34"})) == [
        {"key": "sort_code", "label": "Sort code", "value": "40-12-34"},
    ]
    assert br.resolve_routing(_emp("US", compliance={"aba_routing_number": "021000021"})) == [
        {"key": "aba_routing_number", "label": "ABA routing number", "value": "021000021"},
    ]


def test_resolve_routing_canada_returns_transit_and_institution():
    assert br.resolve_routing(_emp("CA", compliance={
        "transit_number": "12345",
        "financial_institution_number": "001",
    })) == [
        {"key": "transit_number", "label": "Transit number", "value": "12345"},
        {"key": "financial_institution_number", "label": "Institution number", "value": "001"},
    ]


def test_resolve_routing_de_and_au():
    assert br.resolve_routing(_emp("DE", compliance={
        "iban": "DE89370400440532013000", "bic": "COBADEFFXXX",
    })) == [
        {"key": "iban", "label": "IBAN", "value": "DE89370400440532013000"},
        {"key": "bic", "label": "BIC", "value": "COBADEFFXXX"},
    ]
    assert br.resolve_routing(_emp("AU", compliance={"bsb_code": "062000"})) == [
        {"key": "bsb_code", "label": "BSB code", "value": "062000"},
    ]


def test_resolve_routing_unknown_country_returns_empty():
    assert br.resolve_routing(_emp(None)) == []
    assert br.resolve_routing(_emp("XX")) == []


def test_resolve_routing_explicit_country_wins():
    obj = _emp(None, ifsc=None)
    assert br.resolve_routing(obj, country="IN") == [
        {"key": "ifsc", "label": "IFSC", "value": ""},
    ]


# ── BTF column label/value unit tests ───────────────────────────────────

def test_btf_routing_label_is_canonical_per_country():
    assert br.btf_routing_label("IN") == "IFSC"
    assert br.btf_routing_label("UK") == "Sort Code"
    assert br.btf_routing_label("US") == "ABA Routing #"
    assert br.btf_routing_label("CA") == "Transit No."
    assert br.btf_routing_label("DE") == "IBAN"
    assert br.btf_routing_label("AU") == "BSB"
    assert br.btf_routing_label("XX") == "Routing Code"


def test_btf_routing_value_single_value_countries():
    assert br.btf_routing_value(_emp("IN", ifsc="HDFC0001234")) == "HDFC0001234"
    assert br.btf_routing_value(_emp("UK", compliance={"sort_code": "40-12-34"})) == "40-12-34"
    assert br.btf_routing_value(_emp("US", compliance={"aba_routing_number": "021000021"})) == "021000021"
    assert br.btf_routing_value(_emp("AU", compliance={"bsb_code": "062000"})) == "062000"


def test_btf_routing_value_canada_combines_transit_institution():
    assert br.btf_routing_value(_emp("CA", compliance={
        "transit_number": "12345", "financial_institution_number": "001",
    })) == "12345-001"
    assert br.btf_routing_value(_emp("CA", compliance={"transit_number": "12345"})) == "12345"
    assert br.btf_routing_value(_emp("CA", compliance={"financial_institution_number": "001"})) == "001"
    assert br.btf_routing_value(_emp("CA", compliance={})) == ""


def test_btf_routing_value_de_combines_iban_bic():
    assert br.btf_routing_value(_emp("DE", compliance={
        "iban": "DE89370400440532013000", "bic": "COBADEFFXXX",
    })) == "DE89370400440532013000 COBADEFFXXX"
    assert br.btf_routing_value(_emp("DE", compliance={"iban": "DE89370400440532013000"})) == "DE89370400440532013000"
    assert br.btf_routing_value(_emp("DE", compliance={})) == ""


def test_payment_mode_labels():
    assert br.payment_mode_label("IN") == "NEFT"
    assert br.payment_mode_label("UK") == "BACS"
    assert br.payment_mode_label("US") == "ACH"
    assert br.payment_mode_label("CA") == "EFT"
    assert br.payment_mode_label("DE") == "SEPA"
    assert br.payment_mode_label("AU") == "Direct Entry"
    assert br.payment_mode_label("XX") == "Bank Transfer"


def test_ifsc_warning_is_soft_not_blocking():
    assert br.ifsc_warning("HDFC0001234") is None
    assert br.ifsc_warning("") is None
    assert br.ifsc_warning(None) is None
    assert br.ifsc_warning("not-correct") is not None


# ── DB-integration tests: model property + payslip snapshot ─────────────

def test_employee_routing_property_and_response(db, organization):
    from app.modules.payroll.models import PayrollEmployee
    from app.modules.payroll.schemas import EmployeeResponse

    employee = PayrollEmployee(
        organization_id=organization.id, employee_code="E001", name="Asha Rao",
        country_code="UK", compliance_fields={"sort_code": "40-12-34"},
    )
    db.add(employee)
    db.commit()
    db.refresh(employee)

    # From-attributes serialization picks up the computed `routing` property.
    payload = EmployeeResponse.model_validate(employee).model_dump(by_alias=True)
    assert payload["routing"] == [{"key": "sort_code", "label": "Sort code", "value": "40-12-34"}]
    assert payload["ifscCode"] is None
    assert payload["complianceFields"] == {"sort_code": "40-12-34"}

    india = PayrollEmployee(
        organization_id=organization.id, employee_code="E002", name="Raj Sharma",
        country_code="IN", ifsc="HDFC0001234",
    )
    db.add(india)
    db.commit()
    india_payload = EmployeeResponse.model_validate(india).model_dump(by_alias=True)
    assert india_payload["routing"] == [{"key": "ifsc", "label": "IFSC", "value": "HDFC0001234"}]
    assert india_payload["ifscCode"] == "HDFC0001234"


def test_payslip_serialization_includes_routing(db, organization):
    from app.modules.payroll.models import PayrollEmployee, PayrollRun, PayslipItem
    from app.modules.payroll import service

    employee = PayrollEmployee(
        organization_id=organization.id, employee_code="E003", name="Priya Nair",
        country_code="DE", compliance_fields={"iban": "DE89370400440532013000", "bic": "COBADEFFXXX"},
    )
    db.add(employee)
    db.commit()
    db.refresh(employee)

    run = PayrollRun(
        organization_id=organization.id, period_label="Aug 2026",
        period_start=date(2026, 8, 1), period_end=date(2026, 8, 31), pay_date=date(2026, 8, 31),
        status="Approved", total_gross=100000, total_deductions=20000, total_net=80000,
    )
    db.add(run)
    db.commit()
    db.refresh(run)

    item = PayslipItem(
        payroll_run_id=run.id, employee_id=employee.id, organization_id=organization.id,
        employee_name="Priya Nair", basic_salary=60000, gross_pay=100000,
        net_pay=80000, country_code="DE",
        compliance_fields=dict(employee.compliance_fields),
    )
    db.add(item)
    db.commit()
    db.refresh(item)

    payload = service._serialize_payslip(item, run, country="DE")
    assert payload["routing"] == [
        {"key": "iban", "label": "IBAN", "value": "DE" + "X" * 16 + "3000"},
        {"key": "bic", "label": "BIC", "value": "COBADEFFXXX"},
    ]
    assert payload["ifsc"] is None
    assert payload["complianceFields"] == {"iban": "DE" + "X" * 16 + "3000", "bic": "COBADEFFXXX"}   # payslip: IBAN masked


def test_build_bank_export_rows_sets_routing_per_item(db, organization):
    from app.modules.payroll.models import PayrollRun, PayslipItem
    from app.modules.payroll import service

    organization.country = "UK"
    db.commit()

    run = PayrollRun(
        organization_id=organization.id, period_label="Sep 2026",
        period_start=date(2026, 9, 1), period_end=date(2026, 9, 30), pay_date=date(2026, 9, 30),
        status="Approved", total_gross=100000, total_deductions=10000, total_net=90000,
    )
    db.add(run)
    db.commit()
    db.refresh(run)

    uk_item = PayslipItem(
        payroll_run_id=run.id, employee_id=1, organization_id=organization.id,
        employee_name="UK Worker", bank_name="HSBC", bank_account="11223344",
        net_pay=50000, country_code="UK",
        compliance_fields={"sort_code": "40-12-34"},
    )
    db.add(uk_item)

    ca_item = PayslipItem(
        payroll_run_id=run.id, employee_id=2, organization_id=organization.id,
        employee_name="CA Worker", bank_name="RBC", bank_account="1234567",
        net_pay=40000, country_code="CA",
        compliance_fields={"transit_number": "12345", "financial_institution_number": "001"},
    )
    db.add(ca_item)
    db.commit()

    rows = service._build_bank_export_rows(db, run, [uk_item, ca_item], organization.id)
    assert rows[0].routing_label == "Sort Code"
    assert rows[0].routing_value == "40-12-34"
    assert rows[1].routing_label == "Transit No."
    assert rows[1].routing_value == "12345-001"
    # Legacy backwards-compat slot stays populated as before.
    assert rows[0].ifsc == ""


# ── Exporter tests ──────────────────────────────────────────────────────

def _row(employee_name="Asha Rao", label="IFSC", value="HDFC0001234", ifsc="HDFC0001234", amount=50000.0, currency="INR"):
    return BankExportRow(
        employee_name=employee_name, employee_id="1", bank_name="XYZ Bank",
        account_number="9876543210", ifsc=ifsc, branch=None, amount=amount,
        reference_number="PSL-1", narration="Salary Aug 2026",
        payment_date="2026-08-31", currency=currency, company_name="Test Co",
        routing_label=label, routing_value=value,
    )


def test_csv_exporter_india_output_byte_identical():
    # Same bytes as before apart from the UTF-8 byte-order mark, which lets
    # Excel read accented names; banks ignore it.
    exporter = get_exporter("csv")
    raw = exporter.generate([_row()])
    assert raw.startswith(b"\xef\xbb\xbf")
    out = raw.decode("utf-8-sig")
    expected = (
        "Employee Name,Employee ID,Bank Name,Account Number,IFSC,Branch,"
        "Amount,Reference Number,Narration,Payment Date,Currency,Company Name\r\n"
        "Asha Rao,1,XYZ Bank,9876543210,HDFC0001234,,50000.00,PSL-1,"
        "Salary Aug 2026,2026-08-31,INR,Test Co\r\n"
    )
    assert out == expected


def test_txt_exporter_india_output_byte_identical():
    exporter = get_exporter("txt")
    out = exporter.generate([_row()]).decode("utf-8")
    expected = (
        "EMPLOYEE_NAME|EMPLOYEE_ID|BANK_NAME|ACCOUNT_NUMBER|IFSC|BRANCH|"
        "AMOUNT|REFERENCE_NUMBER|NARRATION|PAYMENT_DATE|CURRENCY|COMPANY_NAME\n"
        "Asha Rao|1|XYZ Bank|9876543210|HDFC0001234||50000.00|PSL-1|"
        "Salary Aug 2026|2026-08-31|INR|Test Co\n"
    )
    assert out == expected


def test_csv_exporter_multi_jurisdiction_headers_and_values():
    exporter = get_exporter("csv")
    out = exporter.generate([
        _row(employee_name="UK Worker", label="Sort Code", value="40-12-34", ifsc="", currency="GBP"),
        _row(employee_name="CA Worker", label="Transit No.", value="12345-001", ifsc="", currency="CAD"),
        _row(employee_name="DE Worker", label="IBAN", value="DE89370400440532013000 COBADEFFXXX", ifsc="", currency="EUR"),
    ]).decode("utf-8-sig")
    lines = out.splitlines()
    assert lines[0] == (
        "Employee Name,Employee ID,Bank Name,Account Number,Sort Code,Branch,"
        "Amount,Reference Number,Narration,Payment Date,Currency,Company Name"
    )
    assert "UK Worker,1,XYZ Bank,9876543210,40-12-34,," in out
    assert "CA Worker,1,XYZ Bank,9876543210,12345-001,," in out
    assert "DE Worker,1,XYZ Bank,9876543210,DE89370400440532013000 COBADEFFXXX,," in out


def test_exporter_legacy_row_without_routing_falls_back_to_ifsc():
    exporter = get_exporter("csv")
    legacy = BankExportRow(
        employee_name="Asha Rao", employee_id="1", bank_name="XYZ Bank",
        account_number="9876543210", ifsc="HDFC0001234", branch=None, amount=50000.0,
        reference_number="PSL-1", narration="Salary Aug 2026",
        payment_date="2026-08-31", currency="INR", company_name="Test Co",
    )
    out = exporter.generate([legacy]).decode("utf-8-sig")
    assert "IFSC,Branch" in out.splitlines()[0]
    assert "HDFC0001234," in out.splitlines()[1]


def test_excel_and_pdf_exporters_accept_routing():
    rows = [_row(label="BSB", value="062000", ifsc="", currency="AUD")]
    assert get_exporter("xlsx").generate(rows)[:2] == b"PK"
    pdf = get_exporter("pdf").generate(rows)
    assert pdf.startswith(b"%PDF")


# ── Per-country routing columns, text safety, PDF layout, one data set ──

def _cols_row(country, compliance=None, ifsc=None, account="00123456", name="Worker", amount=1234.5, currency="EUR"):
    obj = _emp(country=country, ifsc=ifsc, compliance=compliance)
    return BankExportRow(
        employee_name=name, employee_id="007", bank_name="Bank", account_number=account,
        ifsc=ifsc or "", branch=None, amount=amount, reference_number="PSL-0001",
        narration="Salary Oct 2026", payment_date="2026-10-31", currency=currency, company_name="Test Co",
        routing_label=br.btf_routing_label(country), routing_value=br.btf_routing_value(obj, country),
        routing_columns=br.btf_routing_columns(obj, country),
    )


def _csv_lines(rows):
    import csv
    import io
    return list(csv.reader(io.StringIO(get_exporter("csv").generate(rows).decode("utf-8-sig"))))


def test_routing_columns_one_column_per_code():
    assert br.btf_routing_columns(_emp(ifsc="HDFC0001234"), "IN") == [("IFSC", "HDFC0001234")]
    assert br.btf_routing_columns(_emp(compliance={"iban": "DE89370400440532013000", "bic": "COBADEFFXXX"}), "DE") == [
        ("IBAN", "DE89370400440532013000"), ("BIC", "COBADEFFXXX")]
    # France / Ireland used to lose the BIC (first routing field only).
    for code in ("FR", "IE"):
        assert ("BIC", "BNPAFRPP") in br.btf_routing_columns(_emp(compliance={"iban": "X", "bic": "BNPAFRPP"}), code)
    assert br.btf_routing_columns(_emp(compliance={"transit_number": "12345", "financial_institution_number": "001"}), "CA") == [
        ("Transit No.", "12345"), ("Institution No.", "001")]
    assert br.btf_routing_columns(_emp(compliance={"sort_code": "40-12-34"}), "UK") == [("Sort Code", "40-12-34")]
    # No routing code captured for these countries: no empty column.
    assert br.btf_routing_columns(_emp(), "SG") == []
    # The account itself never repeats as a routing column (MY / ZA / BR).
    assert br.btf_routing_columns(_emp(compliance={"swift_bic": "MBBEMYKL", "bank_account": "1"}), "MY") == [("SWIFT / BIC", "MBBEMYKL")]
    assert br.btf_routing_columns(_emp(compliance={"branch_code": "250655", "account_number": "1"}), "ZA") == [("Branch Code", "250655")]
    assert "Account" not in [h for h, _ in br.btf_routing_columns(_emp(compliance={"bank_account": "1"}), "BR")]


def test_csv_columns_follow_the_country():
    de = _csv_lines([_cols_row("DE", {"iban": "DE89370400440532013000", "bic": "COBADEFFXXX"})])
    assert de[0][3:6] == ["Account Number", "IBAN", "BIC"]
    assert de[1][4:6] == ["DE89370400440532013000", "COBADEFFXXX"]
    ca = _csv_lines([_cols_row("CA", {"transit_number": "12345", "financial_institution_number": "001"}, currency="CAD")])
    assert ca[0][4:6] == ["Transit No.", "Institution No."]
    sg = _csv_lines([_cols_row("SG", currency="SGD")])
    assert sg[0][3:5] == ["Account Number", "Branch"]          # no "Routing Code" column
    jp = _csv_lines([_cols_row("JP", amount=250000, currency="JPY")])
    assert jp[1][jp[0].index("Amount")] == "250000"            # yen has no decimals


def test_csv_keeps_accented_names():
    lines = _csv_lines([_cols_row("PL", {"iban": "PL00000000000000000000000000"}, name="Zażółć Gęślą", currency="PLN")])
    assert lines[1][0] == "Zażółć Gęślą"


def test_xlsx_keeps_codes_as_text_and_amount_as_number():
    import io
    from openpyxl import load_workbook
    rows = [_cols_row("MX", {"clabe": "032180000118359719"}, account="000123456789012345", amount=1500.75, currency="MXN")]
    ws = load_workbook(io.BytesIO(get_exporter("xlsx").generate(rows)))["Bank Transfer"]
    headers = [c.value for c in ws[1]]
    account = ws.cell(row=2, column=headers.index("Account Number") + 1)
    clabe = ws.cell(row=2, column=headers.index("CLABE") + 1)
    amount = ws.cell(row=2, column=headers.index("Amount") + 1)
    assert account.value == "000123456789012345" and account.number_format == "@"
    assert clabe.value == "032180000118359719" and clabe.number_format == "@"
    assert ws.cell(row=2, column=headers.index("Employee ID") + 1).value == "007"
    assert amount.value == 1500.75 and isinstance(amount.value, float)


def test_pdf_long_values_wrap_over_pages_and_keep_every_value():
    import io
    from pypdf import PdfReader
    rows = [
        _cols_row("DE", {"iban": f"DE8937040044053201{i:04d}", "bic": "COBADEFFXXX"}, account=f"ACC{i:06d}",
                  name=f"Very Long Employee Name Number {i} With Several Middle Names", amount=1000 + i)
        for i in range(80)
    ]
    reader = PdfReader(io.BytesIO(get_exporter("pdf").generate(rows)))
    text = "".join(page.extract_text() for page in reader.pages).replace("\n", "")
    assert len(reader.pages) > 1
    assert f"Page 1 of {len(reader.pages)}" in text
    for i in range(80):
        assert f"ACC{i:06d}" in text
    assert f"{sum(1000 + i for i in range(80)):,.2f}" in text


def test_csv_xlsx_pdf_carry_the_same_data():
    import io
    from openpyxl import load_workbook
    from pypdf import PdfReader
    rows = [_cols_row("UK", {"sort_code": f"40-12-{i:02d}"}, account=f"0{i}345678", name=f"Worker {i}", amount=2000 + i,
                      currency="GBP") for i in range(5)]
    csv_rows = _csv_lines(rows)
    ws = load_workbook(io.BytesIO(get_exporter("xlsx").generate(rows)))["Bank Transfer"]
    xlsx_rows = [["" if c.value is None else c.value for c in row] for row in ws.iter_rows()]  # empty cell reads None
    assert csv_rows[0] == xlsx_rows[0]
    amount_col = csv_rows[0].index("Amount")
    for c_row, x_row in zip(csv_rows[1:], xlsx_rows[1:]):
        assert [v for i, v in enumerate(c_row) if i != amount_col] == [v for i, v in enumerate(x_row) if i != amount_col]
        assert float(c_row[amount_col]) == x_row[amount_col]
    pdf_text = "".join(p.extract_text() for p in PdfReader(io.BytesIO(get_exporter("pdf").generate(rows))).pages)
    for row in csv_rows[1:]:
        for value in (row[0], row[3], row[4], row[amount_col]):
            assert value in pdf_text


def test_build_bank_export_rows_india_keeps_ifsc_slot(db, organization):
    from app.modules.payroll.models import PayrollRun, PayslipItem
    from app.modules.payroll import service

    organization.country = "IN"
    db.commit()
    run = PayrollRun(
        organization_id=organization.id, period_label="Oct 2026",
        period_start=date(2026, 10, 1), period_end=date(2026, 10, 31), pay_date=date(2026, 10, 31),
        status="Approved", total_gross=100000, total_deductions=10000, total_net=90000,
    )
    db.add(run)
    db.commit()
    db.refresh(run)
    item = PayslipItem(
        payroll_run_id=run.id, employee_id=1, organization_id=organization.id,
        employee_name="IN Worker", bank_name="HDFC", bank_account="123456789",
        ifsc="HDFC0001234", net_pay=90000, country_code="IN",
    )
    db.add(item)
    db.commit()
    db.refresh(item)

    rows = service._build_bank_export_rows(db, run, [item], organization.id)
    assert rows[0].routing_label == "IFSC"
    assert rows[0].routing_value == "HDFC0001234"
    assert rows[0].ifsc == "HDFC0001234"