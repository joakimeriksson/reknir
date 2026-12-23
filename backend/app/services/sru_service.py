"""SRU files for Skatteverket's e-tjänst Filöverföring.

A submission is always two files, uploaded together under these exact names:
INFO.SRU (who submits) and BLANKETTER.SRU (the forms). Both are ISO 8859-1 text.
Amounts are whole kronor without spaces; fields that are zero are left out.

Format per Skatteverket's "Teknisk information om filöverföring": the
identity is the person or organisation number as 12 digits (SSÅÅMMDDNNNK),
organisation numbers with the prefix 16.
"""

from __future__ import annotations

from datetime import date, datetime

from app import __version__
from app.models.company import Company


class SruError(ValueError):
    pass


def identity_number(org_number: str, today: date | None = None) -> str:
    """12 digits: 16 + organisation number, or the century + personnummer."""
    digits = "".join(ch for ch in (org_number or "") if ch.isdigit())
    if len(digits) == 12:
        return digits
    if len(digits) != 10:
        raise SruError("Organisationsnumret ska ha tio siffror")
    if digits[2] in "01":  # a personnummer (sole trader)
        today = today or date.today()
        century = "19" if int(digits[:2]) > today.year % 100 else "20"
        return century + digits
    return "16" + digits


def _text(value: str | None) -> str:
    """Free text: no '#' (reserved for posts), no line breaks, Latin-1 only."""
    cleaned = (value or "").replace("#", " ").replace("\r", " ").replace("\n", " ").strip()
    return cleaned.encode("iso-8859-1", errors="replace").decode("iso-8859-1")


def _postal_code(value: str | None) -> str:
    digits = "".join(ch for ch in (value or "") if ch.isdigit())
    if len(digits) != 5:
        raise SruError("Fyll i företagets postnummer (fem siffror) under Företagsinställningar")
    return digits


def info_sru(company: Company, now: datetime | None = None) -> bytes:
    now = now or datetime.now()
    if not company.city:
        raise SruError("Fyll i företagets ort under Företagsinställningar")
    lines = [
        "#DATABESKRIVNING_START",
        "#PRODUKT SRU",
        f"#SKAPAD {now:%Y%m%d} {now:%H%M%S}",
        f"#PROGRAM Reknir {_text(__version__)}",
        "#FILNAMN BLANKETTER.SRU",
        "#DATABESKRIVNING_SLUT",
        "#MEDIELEV_START",
        f"#ORGNR {identity_number(company.org_number, now.date())}",
        f"#NAMN {_text(company.name)}",
    ]
    if company.address:
        lines.append(f"#ADRESS {_text(company.address)}")
    lines += [f"#POSTNR {_postal_code(company.postal_code)}", f"#POSTORT {_text(company.city)}"]
    if company.email:
        lines.append(f"#EMAIL {_text(company.email)}")
    if company.phone:
        lines.append(f"#TELEFON {_text(company.phone)[:15]}")
    lines.append("#MEDIELEV_SLUT")
    return ("\r\n".join(lines) + "\r\n").encode("iso-8859-1")


def blanketter_sru(
    company: Company,
    blocks: list[tuple[str, dict[str, int | str]]],
    period: str,
    fiscal_year_start: date,
    fiscal_year_end: date,
    now: datetime | None = None,
) -> bytes:
    now = now or datetime.now()
    identity = identity_number(company.org_number, now.date())
    lines: list[str] = []
    for index, (form, fields) in enumerate(blocks):
        stamp = now.replace(microsecond=0)
        seconds = stamp.hour * 3600 + stamp.minute * 60 + stamp.second + index
        hh, rest = divmod(seconds % 86400, 3600)
        mm, ss = divmod(rest, 60)
        lines += [
            f"#BLANKETT {form}-{period}",
            f"#IDENTITET {identity} {stamp:%Y%m%d} {hh:02d}{mm:02d}{ss:02d}",
            f"#NAMN {_text(company.name)}",
            f"#UPPGIFT 7011 {fiscal_year_start:%Y%m%d}",
            f"#UPPGIFT 7012 {fiscal_year_end:%Y%m%d}",
        ]
        for code, amount in fields.items():
            if amount:
                lines.append(f"#UPPGIFT {code} {amount}")
        lines.append("#BLANKETTSLUT")
    lines.append("#FIL_SLUT")
    return ("\r\n".join(lines) + "\r\n").encode("iso-8859-1")
