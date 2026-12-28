import os
from decimal import Decimal
from pathlib import Path

from fastapi import HTTPException
from jinja2 import Environment, FileSystemLoader
from weasyprint import HTML, default_url_fetcher

from app.models.company import Company
from app.models.customer import Customer
from app.models.invoice import Invoice
from app.services.storage import LOGOS_DIR


def format_sek(value: float | Decimal | int, decimals: int = 2) -> str:
    """
    Format a number using Swedish locale conventions.
    Uses comma as decimal separator and space as thousands separator.

    Examples:
        1234.56 -> "1 234,56"
        1000 -> "1 000,00"
        0.5 -> "0,50"
    """
    if value is None:
        return ""

    # Convert to float if needed
    num = float(value)

    # Format with specified decimals
    formatted = f"{num:,.{decimals}f}"

    # Replace: comma -> temp, period -> comma, temp -> space (for thousands)
    # Standard format: 1,234.56 -> Swedish: 1 234,56
    formatted = formatted.replace(",", " ").replace(".", ",")

    return formatted


def _embedded_only(url: str, *args, **kwargs) -> dict:
    """Let a PDF use what is inside it (the logo), but never read files on the server or addresses on the network."""
    if not url.startswith("data:"):
        raise ValueError("A PDF may not fetch anything from outside")
    return default_url_fetcher(url, *args, **kwargs)


def render_pdf(template_name: str, context: dict) -> bytes:
    """A template as PDF. Names, descriptions and messages in it are text, never HTML."""
    template_dir = Path(__file__).parent.parent / "templates"
    env = Environment(loader=FileSystemLoader(str(template_dir)), autoescape=True)
    env.filters["format_sek"] = format_sek
    html_content = env.get_template(template_name).render(**context)
    return HTML(string=html_content, url_fetcher=_embedded_only).write_pdf()


def generate_invoice_pdf(invoice: Invoice, customer: Customer, company: Company) -> bytes:
    """
    Generate a PDF for a Swedish invoice

    Args:
        invoice: Invoice model instance with invoice_lines loaded
        customer: Customer model instance
        company: Company model instance

    Returns:
        bytes: PDF file content
    """
    import traceback

    try:
        # Check for company logo
        logo_data = None
        if company.logo_filename:
            logo_path = str(LOGOS_DIR / company.logo_filename)
            if os.path.exists(logo_path):
                import base64

                with open(logo_path, "rb") as logo_file:
                    logo_data = base64.b64encode(logo_file.read()).decode("utf-8")
                    # Determine MIME type
                    extension = company.logo_filename.split(".")[-1].lower()
                    mime_type = "image/png" if extension == "png" else "image/jpeg"
                    logo_data = f"data:{mime_type};base64,{logo_data}"

        return render_pdf(
            "invoice_template.html",
            {"invoice": invoice, "customer": customer, "company": company, "company_logo": logo_data},
        )
    except Exception as e:
        print(f"PDF generation error: {str(e)}")
        print(traceback.format_exc())
        raise HTTPException(status_code=500, detail=f"PDF generation failed: {str(e)}") from e


def save_invoice_pdf(invoice: Invoice, customer: Customer, company: Company, output_dir: str = "/tmp") -> str:
    """
    Generate and save invoice PDF to file

    Args:
        invoice: Invoice model instance
        customer: Customer model instance
        company: Company model instance
        output_dir: Directory to save PDF (default: /tmp)

    Returns:
        str: Path to saved PDF file
    """

    pdf_bytes = generate_invoice_pdf(invoice, customer, company)

    # Create output directory if it doesn't exist
    os.makedirs(output_dir, exist_ok=True)

    # Generate filename
    filename = f"faktura_{invoice.invoice_number}.pdf"
    filepath = os.path.join(output_dir, filename)

    # Save PDF
    with open(filepath, "wb") as f:
        f.write(pdf_bytes)

    return filepath
