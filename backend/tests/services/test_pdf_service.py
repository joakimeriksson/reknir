"""PDFs: what people have written is text, and a PDF never fetches anything."""

from datetime import date
from decimal import Decimal

import fitz
import pytest

from app.models.customer import Customer
from app.models.invoice import Invoice, InvoiceLine
from app.services import pdf_service
from app.services.pdf_service import generate_invoice_pdf, render_pdf
from app.services.report_pdf_service import generate_balance_sheet_pdf, generate_general_ledger_pdf


@pytest.fixture
def secret(tmp_path):
    """A file on the server, and HTML that would put it in the PDF."""
    file = tmp_path / "secret.txt"
    file.write_text("the secret of the server")
    return f'<link rel="attachment" href="{file.as_uri()}"><b>fet</b>'


def _open(pdf: bytes) -> tuple[int, str]:
    """The number of files inside, and the text without line breaks."""
    document = fitz.open(stream=pdf, filetype="pdf")
    return document.embfile_count(), "".join("".join(page.get_text() for page in document).split())


def test_html_on_an_invoice_is_text(test_company, secret):
    line = InvoiceLine(
        description=f"Arbete {secret}",
        quantity=Decimal(1),
        unit="st",
        unit_price=Decimal(100),
        vat_rate=Decimal(25),
        net_amount=Decimal(100),
        vat_amount=Decimal(25),
        total_amount=Decimal(125),
    )
    invoice = Invoice(
        invoice_number=1,
        invoice_series="F",
        invoice_date=date(2025, 3, 10),
        due_date=date(2025, 4, 9),
        message=f"Tack! {secret}",
        net_amount=Decimal(100),
        vat_amount=Decimal(25),
        total_amount=Decimal(125),
        invoice_lines=[line],
    )
    files, text = _open(generate_invoice_pdf(invoice, Customer(name="Berg & Dal <AB>"), test_company))
    assert files == 0
    assert "Berg&Dal<AB>" in text
    assert text.count("<b>fet</b>") == 2


@pytest.mark.parametrize("report", [generate_balance_sheet_pdf, generate_general_ledger_pdf])
def test_html_in_a_report_is_text(db_session, test_company_with_fiscal_year, secret, report):
    company, year = test_company_with_fiscal_year
    company.name = f"Bolaget {secret}"
    files, text = _open(report(db_session, company, year))
    assert files == 0
    assert "<b>fet</b>" in text


def test_a_pdf_fetches_nothing_from_outside(tmp_path):
    """The second lock, in case a template ever lets HTML through."""
    file = tmp_path / "secret.txt"
    file.write_text("the secret of the server")
    for url in (file.as_uri(), "http://127.0.0.1:1/", "https://example.com/"):
        with pytest.raises(ValueError):
            pdf_service._embedded_only(url)
    assert pdf_service._embedded_only("data:text/plain,logo")


def test_the_logo_is_still_shown(test_company):
    pixel = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
    invoice = Invoice(invoice_number=1, invoice_date=date(2025, 3, 10), due_date=date(2025, 4, 9), invoice_lines=[])
    context = {"invoice": invoice, "customer": Customer(name="Kund"), "company": test_company}

    def images(logo):
        pdf = render_pdf("invoice_template.html", {**context, "company_logo": logo})
        return len(fitz.open(stream=pdf, filetype="pdf")[0].get_images())

    assert images(f"data:image/png;base64,{pixel}") == images(None) + 1
