"""Tax return data from the year-end closing.

Aktiebolag: Inkomstdeklaration 2 in three parts. INK2R (räkenskapsschema) is
the balance sheet and income statement mapped from BAS accounts, INK2S
(skattemässiga justeringar) comes from the closing's tax computation, and INK2
page 1 carries the surplus or deficit (1.1 / 1.2).

Enskild firma: the NE appendix to Inkomstdeklaration 1, with the income
statement (R1-R11), the balance sheet (B1-B16) and the tax adjustments (R12-R48).

Field codes are Skatteverket's (fältnamnstabeller INK2_, INK2R_, INK2S_
SKV2002-33-01-24-04 and NE_SKV2161-13-02-25-02 in the 2025P4 package). The BAS
to INK2R coupling follows BAS's kopplingstabell. Amounts are whole kronor with
öre dropped; income and cost rows are reported positive (the sign printed on
the form applies), balance rows with their actual sign. Rows that are zero are
left out.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import ROUND_DOWN, Decimal

from sqlalchemy.orm import Session

from app.models.account import Account
from app.models.company import Company
from app.models.fiscal_year import FiscalYear
from app.models.year_end_closing import ClosingStatus, YearEndClosing
from app.services import company_forms, fiscal_year_service, year_end_closing_service

ZERO = Decimal("0")


def _whole(amount: Decimal) -> int:
    return int(Decimal(amount).quantize(Decimal("1"), rounding=ROUND_DOWN))


@dataclass(frozen=True)
class Field:
    code: str
    row: str
    label: str


# ---------------------------------------------------------------------------
# INK2R
# ---------------------------------------------------------------------------

INK2R_FIELDS = {
    f.code: f
    for f in [
        Field(
            "7201", "2.1", "Koncessioner, patent, licenser, varumärken, hyresrätter, goodwill och liknande rättigheter"
        ),
        Field("7202", "2.2", "Förskott avseende immateriella anläggningstillgångar"),
        Field("7214", "2.3", "Byggnader och mark"),
        Field("7215", "2.4", "Maskiner, inventarier och övriga materiella anläggningstillgångar"),
        Field("7216", "2.5", "Förbättringsutgifter på annans fastighet"),
        Field("7217", "2.6", "Pågående nyanläggningar och förskott avseende materiella anläggningstillgångar"),
        Field("7230", "2.7", "Andelar i koncernföretag"),
        Field("7231", "2.8", "Andelar i intresseföretag och gemensamt styrda företag"),
        Field("7233", "2.9", "Ägarintressen i övriga företag och andra långfristiga värdepappersinnehav"),
        Field("7232", "2.10", "Fordringar hos koncern-, intresse- och gemensamt styrda företag"),
        Field("7234", "2.11", "Lån till delägare eller närstående"),
        Field(
            "7235",
            "2.12",
            "Fordringar hos övriga företag som det finns ett ägarintresse i och andra långfristiga fordringar",
        ),
        Field("7241", "2.13", "Råvaror och förnödenheter"),
        Field("7242", "2.14", "Varor under tillverkning"),
        Field("7243", "2.15", "Färdiga varor och handelsvaror"),
        Field("7244", "2.16", "Övriga lagertillgångar"),
        Field("7245", "2.17", "Pågående arbeten för annans räkning"),
        Field("7246", "2.18", "Förskott till leverantörer"),
        Field("7251", "2.19", "Kundfordringar"),
        Field("7252", "2.20", "Fordringar hos koncern-, intresse- och gemensamt styrda företag"),
        Field("7261", "2.21", "Fordringar hos övriga företag som det finns ett ägarintresse i och övriga fordringar"),
        Field("7262", "2.22", "Upparbetad men ej fakturerad intäkt"),
        Field("7263", "2.23", "Förutbetalda kostnader och upplupna intäkter"),
        Field("7270", "2.24", "Andelar i koncernföretag"),
        Field("7271", "2.25", "Övriga kortfristiga placeringar"),
        Field("7281", "2.26", "Kassa, bank och redovisningsmedel"),
        Field("7301", "2.27", "Bundet eget kapital"),
        Field("7302", "2.28", "Fritt eget kapital"),
        Field("7321", "2.29", "Periodiseringsfonder"),
        Field("7322", "2.30", "Ackumulerade överavskrivningar"),
        Field("7323", "2.31", "Övriga obeskattade reserver"),
        Field("7331", "2.32", "Avsättningar för pensioner och liknande förpliktelser enligt lag (1967:531)"),
        Field("7332", "2.33", "Övriga avsättningar för pensioner och liknande förpliktelser"),
        Field("7333", "2.34", "Övriga avsättningar"),
        Field("7350", "2.35", "Obligationslån"),
        Field("7351", "2.36", "Checkräkningskredit"),
        Field("7352", "2.37", "Övriga skulder till kreditinstitut"),
        Field("7353", "2.38", "Skulder till koncern-, intresse- och gemensamt styrda företag"),
        Field("7354", "2.39", "Skulder till övriga företag som det finns ett ägarintresse i och övriga skulder"),
        Field("7360", "2.40", "Checkräkningskredit"),
        Field("7361", "2.41", "Övriga skulder till kreditinstitut"),
        Field("7362", "2.42", "Förskott från kunder"),
        Field("7363", "2.43", "Pågående arbeten för annans räkning"),
        Field("7364", "2.44", "Fakturerad men ej upparbetad intäkt"),
        Field("7365", "2.45", "Leverantörsskulder"),
        Field("7366", "2.46", "Växelskulder"),
        Field("7367", "2.47", "Skulder till koncern-, intresse- och gemensamt styrda företag"),
        Field("7369", "2.48", "Skulder till övriga företag som det finns ett ägarintresse i och övriga skulder"),
        Field("7368", "2.49", "Skatteskulder"),
        Field("7370", "2.50", "Upplupna kostnader och förutbetalda intäkter"),
        Field("7410", "3.1", "Nettoomsättning"),
        Field("7411", "3.2", "Förändring av lager av produkter i arbete, färdiga varor och pågående arbete (+)"),
        Field("7510", "3.2", "Förändring av lager av produkter i arbete, färdiga varor och pågående arbete (−)"),
        Field("7412", "3.3", "Aktiverat arbete för egen räkning"),
        Field("7413", "3.4", "Övriga rörelseintäkter"),
        Field("7511", "3.5", "Råvaror och förnödenheter"),
        Field("7512", "3.6", "Handelsvaror"),
        Field("7513", "3.7", "Övriga externa kostnader"),
        Field("7514", "3.8", "Personalkostnader"),
        Field("7515", "3.9", "Av- och nedskrivningar av materiella och immateriella anläggningstillgångar"),
        Field("7516", "3.10", "Nedskrivningar av omsättningstillgångar utöver normala nedskrivningar"),
        Field("7517", "3.11", "Övriga rörelsekostnader"),
        Field("7414", "3.12", "Resultat från andelar i koncernföretag (+)"),
        Field("7518", "3.12", "Resultat från andelar i koncernföretag (−)"),
        Field("7415", "3.13", "Resultat från andelar i intresseföretag och gemensamt styrda företag (+)"),
        Field("7519", "3.13", "Resultat från andelar i intresseföretag och gemensamt styrda företag (−)"),
        Field("7423", "3.14", "Resultat från övriga företag som det finns ett ägarintresse i (+)"),
        Field("7530", "3.14", "Resultat från övriga företag som det finns ett ägarintresse i (−)"),
        Field("7416", "3.15", "Resultat från övriga finansiella anläggningstillgångar (+)"),
        Field("7520", "3.15", "Resultat från övriga finansiella anläggningstillgångar (−)"),
        Field("7417", "3.16", "Övriga ränteintäkter och liknande resultatposter"),
        Field("7521", "3.17", "Nedskrivning av finansiella anläggningstillgångar och kortfristiga placeringar"),
        Field("7522", "3.18", "Räntekostnader och liknande resultatposter"),
        Field("7524", "3.19", "Lämnade koncernbidrag"),
        Field("7419", "3.20", "Mottagna koncernbidrag"),
        Field("7420", "3.21", "Återföring av periodiseringsfond"),
        Field("7525", "3.22", "Avsättning till periodiseringsfond"),
        Field("7421", "3.23", "Förändring av överavskrivningar (+)"),
        Field("7526", "3.23", "Förändring av överavskrivningar (−)"),
        Field("7422", "3.24", "Övriga bokslutsdispositioner (+)"),
        Field("7527", "3.24", "Övriga bokslutsdispositioner (−)"),
        Field("7528", "3.25", "Skatt på årets resultat"),
        Field("7450", "3.26", "Årets resultat, vinst"),
        Field("7550", "3.27", "Årets resultat, förlust"),
    ]
}

# (first, last, field) for balance sheet accounts; assets report the debit
# balance, equity and liabilities the credit balance.
INK2R_BALANCE: list[tuple[int, int, str]] = [
    (1000, 1087, "7201"),
    (1088, 1088, "7202"),
    (1089, 1099, "7201"),
    (1100, 1119, "7214"),
    (1120, 1129, "7216"),
    (1130, 1179, "7214"),
    (1180, 1189, "7217"),
    (1190, 1199, "7214"),
    (1200, 1279, "7215"),
    (1280, 1289, "7217"),
    (1290, 1299, "7215"),
    (1300, 1309, "7235"),
    (1310, 1319, "7230"),
    (1320, 1329, "7232"),
    (1330, 1335, "7231"),
    (1336, 1337, "7233"),
    (1338, 1339, "7231"),
    (1340, 1345, "7232"),
    (1346, 1347, "7235"),
    (1348, 1349, "7232"),
    (1350, 1359, "7233"),
    (1360, 1369, "7234"),
    (1370, 1399, "7235"),
    (1400, 1429, "7241"),
    (1430, 1449, "7242"),
    (1450, 1469, "7243"),
    (1470, 1479, "7245"),
    (1480, 1489, "7246"),
    (1490, 1499, "7244"),
    (1500, 1559, "7251"),
    (1560, 1572, "7252"),
    (1573, 1573, "7261"),
    (1574, 1579, "7252"),
    (1580, 1589, "7251"),
    (1590, 1619, "7261"),
    (1620, 1629, "7262"),
    (1630, 1659, "7261"),
    (1660, 1672, "7252"),
    (1673, 1673, "7261"),
    (1674, 1679, "7252"),
    (1680, 1699, "7261"),
    (1700, 1799, "7263"),
    (1800, 1859, "7271"),
    (1860, 1869, "7270"),
    (1870, 1899, "7271"),
    (1900, 1999, "7281"),
    (2000, 2089, "7301"),
    (2090, 2099, "7302"),
    (2100, 2139, "7321"),
    (2140, 2149, "7323"),
    (2150, 2159, "7322"),
    (2160, 2199, "7323"),
    (2200, 2209, "7333"),
    (2210, 2219, "7331"),
    (2220, 2229, "7333"),
    (2230, 2239, "7332"),
    (2240, 2299, "7333"),
    (2300, 2309, "7354"),
    (2310, 2329, "7350"),
    (2330, 2339, "7351"),
    (2340, 2359, "7352"),
    (2360, 2372, "7353"),
    (2373, 2373, "7354"),
    (2374, 2379, "7353"),
    (2380, 2399, "7354"),
    (2400, 2409, "7369"),
    (2410, 2419, "7361"),
    (2420, 2429, "7362"),
    (2430, 2439, "7363"),
    (2440, 2449, "7365"),
    (2450, 2459, "7364"),
    (2460, 2479, "7367"),
    (2480, 2489, "7360"),
    (2490, 2491, "7369"),
    (2492, 2492, "7366"),
    (2493, 2499, "7369"),
    (2500, 2599, "7368"),
    (2600, 2859, "7369"),
    (2860, 2879, "7367"),
    (2880, 2899, "7369"),
    (2900, 2999, "7370"),
]

# (first, last, kind, field, minus field). kind: "income" reports the credit
# balance, "cost" the debit balance, "net" picks the field by the net amount.
INK2R_INCOME: list[tuple[int, int, str, str, str | None]] = [
    (3000, 3799, "income", "7410", None),
    (3800, 3899, "income", "7412", None),
    (3900, 3999, "income", "7413", None),
    (4000, 4599, "cost", "7511", None),
    (4600, 4699, "cost", "7512", None),
    (4700, 4899, "cost", "7511", None),
    (4900, 4909, "net", "7411", "7510"),
    (4910, 4929, "cost", "7511", None),
    (4930, 4959, "net", "7411", "7510"),
    (4960, 4969, "cost", "7512", None),
    (4970, 4979, "net", "7411", "7510"),
    (4980, 4989, "cost", "7512", None),
    (4990, 4999, "net", "7411", "7510"),
    (5000, 6999, "cost", "7513", None),
    (7000, 7699, "cost", "7514", None),
    (7700, 7739, "cost", "7515", None),
    (7740, 7749, "cost", "7516", None),
    (7750, 7789, "cost", "7515", None),
    (7790, 7799, "cost", "7516", None),
    (7800, 7899, "cost", "7515", None),
    (7900, 7999, "cost", "7517", None),
    (8000, 8069, "net", "7414", "7518"),
    (8070, 8089, "cost", "7521", None),
    (8090, 8099, "net", "7414", "7518"),
    (8100, 8112, "net", "7415", "7519"),
    (8113, 8113, "net", "7423", "7530"),
    (8114, 8117, "net", "7415", "7519"),
    (8118, 8118, "net", "7423", "7530"),
    (8119, 8122, "net", "7415", "7519"),
    (8123, 8123, "net", "7423", "7530"),
    (8124, 8132, "net", "7415", "7519"),
    (8133, 8133, "net", "7423", "7530"),
    (8134, 8169, "net", "7415", "7519"),
    (8170, 8189, "cost", "7521", None),
    (8190, 8199, "net", "7415", "7519"),
    (8200, 8269, "net", "7416", "7520"),
    (8270, 8289, "cost", "7521", None),
    (8290, 8299, "net", "7416", "7520"),
    (8300, 8369, "income", "7417", None),
    (8370, 8389, "cost", "7521", None),
    (8390, 8399, "income", "7417", None),
    (8400, 8499, "cost", "7522", None),
    (8500, 8799, "net", "7417", "7522"),
    (8810, 8810, "net", "7420", "7525"),
    (8811, 8811, "cost", "7525", None),
    (8812, 8818, "net", "7420", "7525"),
    (8819, 8819, "income", "7420", None),
    (8820, 8829, "income", "7419", None),
    (8830, 8839, "cost", "7524", None),
    (8840, 8849, "net", "7422", "7527"),
    (8850, 8859, "net", "7421", "7526"),
    (8860, 8899, "net", "7422", "7527"),
    (8900, 8989, "cost", "7528", None),
]


def _range_for(number: int, table):
    for row in table:
        if row[0] <= number <= row[1]:
            return row
    return None


def ink2r(balances: dict[int, Decimal], final_result: Decimal) -> dict[str, int]:
    fields: dict[str, Decimal] = {}
    nets: dict[tuple[str, str], Decimal] = {}
    for number, balance in balances.items():
        if not balance:
            continue
        if number < 3000:
            row = _range_for(number, INK2R_BALANCE)
            if row is None:
                continue
            code = row[2]
            value = balance if number < 2000 else -balance
            fields[code] = fields.get(code, ZERO) + value
        elif number < 8990:
            row = _range_for(number, INK2R_INCOME)
            if row is None:
                continue
            _, _, kind, code, minus = row
            if kind == "income":
                fields[code] = fields.get(code, ZERO) - balance
            elif kind == "cost":
                fields[code] = fields.get(code, ZERO) + balance
            else:
                nets[(code, minus)] = nets.get((code, minus), ZERO) - balance
    for (plus, minus), net in nets.items():
        if net >= 0:
            fields[plus] = fields.get(plus, ZERO) + net
        else:
            fields[minus] = fields.get(minus, ZERO) - net
    if final_result >= 0:
        fields["7450"] = final_result
    else:
        fields["7550"] = -final_result
    return {code: _whole(v) for code, v in fields.items() if _whole(v) != 0}


# ---------------------------------------------------------------------------
# INK2S and INK2
# ---------------------------------------------------------------------------

INK2S_FIELDS = {
    f.code: f
    for f in [
        Field("7650", "4.1", "Årets resultat, vinst"),
        Field("7750", "4.2", "Årets resultat, förlust"),
        Field("7651", "4.3a", "Skatt på årets resultat"),
        Field("7653", "4.3c", "Andra bokförda kostnader som inte ska dras av"),
        Field("7754", "4.5c", "Andra bokförda intäkter som inte ska tas upp"),
        Field("7654", "4.6a", "Schablonintäkt på periodiseringsfonder vid beskattningsårets ingång"),
        Field("7673", "4.6d", "Uppräknat belopp vid återföring av periodiseringsfond"),
        Field("7763", "4.14a", "Outnyttjat underskott från föregående år"),
        Field("7670", "4.15", "Överskott (flyttas till p. 1.1 på sid. 1)"),
        Field("7770", "4.16", "Underskott (flyttas till p. 1.2 på sid. 1)"),
    ]
}

INK2_FIELDS = {
    f.code: f
    for f in [
        Field("7104", "1.1", "Överskott av näringsverksamhet"),
        Field("7114", "1.2", "Underskott av näringsverksamhet"),
    ]
}


def _d(value) -> Decimal:
    return Decimal(str(value)) if value not in (None, "") else ZERO


def ink2s(tax: dict, final_result: Decimal, booked_tax: Decimal) -> dict[str, int]:
    fields = {
        "7650": final_result if final_result >= 0 else ZERO,
        "7750": -final_result if final_result < 0 else ZERO,
        "7651": booked_tax,
        "7653": _d(tax.get("non_deductible")),
        "7754": _d(tax.get("tax_free")),
        "7654": _d(tax.get("schablon")),
        "7673": _d(tax.get("uplift")),
        "7763": _d(tax.get("previous_loss")),
    }
    taxable = _d(tax.get("taxable"))
    fields["7670"] = taxable if taxable > 0 else ZERO
    fields["7770"] = -taxable if taxable < 0 else ZERO
    return {code: _whole(v) for code, v in fields.items() if _whole(v) != 0}


def ink2(ink2s_fields: dict[str, int]) -> dict[str, int]:
    out = {}
    if ink2s_fields.get("7670"):
        out["7104"] = ink2s_fields["7670"]
    if ink2s_fields.get("7770"):
        out["7114"] = ink2s_fields["7770"]
    return out


# ---------------------------------------------------------------------------
# NE
# ---------------------------------------------------------------------------

NE_FIELDS = {
    f.code: f
    for f in [
        Field("7200", "B1", "Immateriella anläggningstillgångar"),
        Field("7210", "B2", "Byggnader och markanläggningar"),
        Field("7211", "B3", "Mark och andra tillgångar som inte får skrivas av"),
        Field("7212", "B4", "Maskiner och inventarier"),
        Field("7213", "B5", "Övriga anläggningstillgångar"),
        Field("7240", "B6", "Varulager"),
        Field("7250", "B7", "Kundfordringar"),
        Field("7260", "B8", "Övriga fordringar"),
        Field("7280", "B9", "Kassa och bank"),
        Field("7300", "B10", "Eget kapital (tillgångar − skulder)"),
        Field("7320", "B11", "Obeskattade reserver"),
        Field("7330", "B12", "Avsättningar"),
        Field("7380", "B13", "Låneskulder"),
        Field("7381", "B14", "Skatteskulder"),
        Field("7382", "B15", "Leverantörsskulder"),
        Field("7383", "B16", "Övriga skulder"),
        Field("7400", "R1", "Försäljning och utfört arbete samt övriga momspliktiga intäkter"),
        Field("7401", "R2", "Momsfria intäkter"),
        Field("7402", "R3", "Bil- och bostadsförmån m.m."),
        Field("7403", "R4", "Ränteintäkter m.m."),
        Field("7500", "R5", "Varor, material och tjänster"),
        Field("7501", "R6", "Övriga externa kostnader"),
        Field("7502", "R7", "Anställd personal"),
        Field("7503", "R8", "Räntekostnader m.m."),
        Field("7504", "R9", "Av- och nedskrivningar byggnader och markanläggningar"),
        Field("7505", "R10", "Av- och nedskrivningar maskiner, inventarier och immateriella tillgångar"),
        Field("7440", "R11", "Bokfört resultat"),
        Field("7600", "R12", "Bokfört resultat"),
        Field("7601", "R13", "Bokförda kostnader som inte ska dras av"),
        Field("7700", "R14", "Bokförda intäkter som inte ska tas upp"),
        Field("7705", "R24", "Outnyttjat underskott från föregående beskattningsår"),
        Field("7608", "R32", "Återföring av periodiseringsfond"),
        Field("7709", "R34", "Avsättning till periodiseringsfond"),
        Field("7610", "R40", "Medgivna avdrag för egenavgifter och särskild löneskatt föregående år"),
        Field("7713", "R41", "Påförda egenavgifter och särskild löneskatt enligt slutskattebesked"),
        Field("7714", "R43", "Årets beräknade avdrag för egenavgifter och särskild löneskatt"),
        Field("7630", "R47", "Överskott"),
        Field("7730", "R48", "Underskott"),
    ]
}

NE_ROW_CODES = {f.row: f.code for f in NE_FIELDS.values()}


def _ne_balance_field(number: int) -> str | None:
    if 1000 <= number <= 1099:
        return "B1"
    if 1100 <= number <= 1129 or 1150 <= number <= 1199:
        return "B2"
    if 1130 <= number <= 1149:
        return "B3"
    if 1200 <= number <= 1299:
        return "B4"
    if 1300 <= number <= 1399:
        return "B5"
    if 1400 <= number <= 1499:
        return "B6"
    if 1500 <= number <= 1599:
        return "B7"
    if 1600 <= number <= 1899:
        return "B8"
    if 1900 <= number <= 1999:
        return "B9"
    if 2000 <= number <= 2099:
        return "B10"
    if 2100 <= number <= 2199:
        return "B11"
    if 2200 <= number <= 2299:
        return "B12"
    if 2300 <= number <= 2399 or 2410 <= number <= 2419 or 2480 <= number <= 2489:
        return "B13"
    if 2500 <= number <= 2599:
        return "B14"
    if 2440 <= number <= 2449:
        return "B15"
    if 2400 <= number <= 2999:
        return "B16"
    return None


def _ne_income_field(number: int, name: str, vat_registered: bool) -> tuple[str, str]:
    """(field, kind): kind income reports the credit balance, cost the debit balance."""
    lowered = (name or "").lower()
    if 3000 <= number <= 3999:
        if not vat_registered or "momsfri" in lowered or 3980 <= number <= 3989:
            return "R2", "income"
        return "R1", "income"
    if 4000 <= number <= 4999:
        return "R5", "cost"
    if 7000 <= number <= 7699:
        return "R7", "cost"
    if 7720 <= number <= 7729 or 7820 <= number <= 7829:
        return "R9", "cost"
    if 7700 <= number <= 7899:
        return "R10", "cost"
    if 8000 <= number <= 8399:
        return "R4", "income"
    if 8400 <= number <= 8499:
        return "R8", "cost"
    return "R6", "cost"  # 5000-6999, 7900-7999 and the rest


def ne(
    balances: dict[int, Decimal],
    accounts: dict[int, Account],
    company: Company,
    ne_values: dict,
) -> dict[str, int]:
    rows: dict[str, Decimal] = {}
    for number, balance in balances.items():
        if not balance:
            continue
        if number < 3000:
            field = _ne_balance_field(number)
            if field is None:
                continue
            value = balance if number < 2000 else -balance
            rows[field] = rows.get(field, ZERO) + value
        elif number < 8990:
            name = accounts[number].name if number in accounts else ""
            field, kind = _ne_income_field(number, name, company.is_vat_registered)
            value = -balance if kind == "income" else balance
            rows[field] = rows.get(field, ZERO) + value
    # an income field that went negative is really a cost, and the other way round
    for income, cost in (("R4", "R8"),):
        if rows.get(income, ZERO) < 0:
            rows[cost] = rows.get(cost, ZERO) - rows.pop(income)
    income_total = sum((rows.get(r, ZERO) for r in ("R1", "R2", "R3", "R4")), ZERO)
    cost_total = sum((rows.get(r, ZERO) for r in ("R5", "R6", "R7", "R8", "R9", "R10")), ZERO)
    rows["R11"] = income_total - cost_total
    for row in ("R12", "R13", "R14", "R24", "R32", "R34", "R40", "R41", "R43", "R47", "R48"):
        rows[row] = _d(ne_values.get(row))
    out = {}
    for row, value in rows.items():
        whole = _whole(value)
        if whole != 0:
            out[NE_ROW_CODES[row]] = whole
    return out


# ---------------------------------------------------------------------------
# the declaration for a closing
# ---------------------------------------------------------------------------


def _field_rows(fields: dict[str, int], catalogue: dict[str, Field]) -> list[dict]:
    order = list(catalogue)
    return [
        {"code": code, "row": catalogue[code].row, "label": catalogue[code].label, "amount": amount}
        for code, amount in sorted(fields.items(), key=lambda kv: order.index(kv[0]) if kv[0] in order else 999)
    ]


def declaration(db: Session, company: Company, fiscal_year: FiscalYear, closing: YearEndClosing) -> dict:
    """The return's fields, from the booked closing (or the plan, before it is booked)."""
    profile = company_forms.get_profile(company)
    if profile is None:
        raise year_end_closing_service.ClosingError("Bolagsform saknas")
    accounts = {a.account_number: a for a in db.query(Account).filter(Account.fiscal_year_id == fiscal_year.id)}
    if closing.status == ClosingStatus.COMPLETED:
        balances = fiscal_year_service.closing_balances(db, fiscal_year)
        summary = closing.get_summary()
        tax = summary.get("tax", {})
        final_result = _d(summary.get("final_result"))
        preliminary = False
    else:
        plan = year_end_closing_service.build_plan(db, company, fiscal_year, closing)
        balances = plan.balances_after
        tax = plan.tax
        final_result = plan.final_result
        preliminary = True

    period = {"start": fiscal_year.start_date, "end": fiscal_year.end_date}
    if profile.tax_return == "INK2":
        booked_tax = sum((v for n, v in balances.items() if 8900 <= n <= 8989), ZERO)
        r = ink2r(balances, final_result)
        s = ink2s(tax, final_result, booked_tax)
        main = ink2(s)
        return {
            "form": "INK2",
            "preliminary": preliminary,
            "period": period,
            "blocks": [
                {"form": "INK2", "title": "Inkomstdeklaration 2, sidan 1", "fields": _field_rows(main, INK2_FIELDS)},
                {"form": "INK2R", "title": "INK2R – räkenskapsschema", "fields": _field_rows(r, INK2R_FIELDS)},
                {"form": "INK2S", "title": "INK2S – skattemässiga justeringar", "fields": _field_rows(s, INK2S_FIELDS)},
            ],
            "raw": {"INK2": main, "INK2R": r, "INK2S": s},
        }
    ne_fields = ne(balances, accounts, company, tax.get("ne", {}))
    return {
        "form": "NE",
        "preliminary": preliminary,
        "period": period,
        "blocks": [
            {"form": "NE", "title": "NE – inkomst av näringsverksamhet", "fields": _field_rows(ne_fields, NE_FIELDS)}
        ],
        "raw": {"NE": ne_fields},
        # 7021 Jag har bedrivit passiv näringsverksamhet (a cross, not an amount)
        "crosses": ["7021"] if tax.get("contribution_category", {}).get("key") == "passive" else [],
    }


def sru_blocks(decl: dict) -> list[tuple[str, dict[str, int | str]]]:
    if decl["form"] == "INK2":
        return [("INK2", decl["raw"]["INK2"]), ("INK2R", decl["raw"]["INK2R"]), ("INK2S", decl["raw"]["INK2S"])]
    return [("NE", {**dict.fromkeys(decl["crosses"], "X"), **decl["raw"]["NE"]})]


def period_code(end: date) -> str:
    """Skatteverket's period suffix: the year the fiscal year ends and P1 (Jan-Apr),
    P2 (May-Jun), P3 (Jul-Aug) or P4 (Sep-Dec)."""
    month = end.month
    part = 1 if month <= 4 else 2 if month <= 6 else 3 if month <= 8 else 4
    return f"{end.year}P{part}"
