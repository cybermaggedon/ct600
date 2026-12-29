
import datetime

from ixbrl_parse.ixbrl import NonNumeric, to_qname
from lxml import etree as ET

from .constants import CT_SCHEMA_PATTERN, INLINE_XBRL_NS
from .exceptions import BundleCreationError


_PERIOD_FACTS = {
    "Accounts": ("http://xbrl.frc.org.uk/cd/",
                 "StartDateForPeriodCoveredByReport", "EndDateForPeriodCoveredByReport"),
    # PeriodOfAccountStartDate/EndDate describe the statutory accounts, not the return.
    "Computations": (CT_SCHEMA_PATTERN, "StartOfPeriodCoveredByReturn", "EndOfPeriodCoveredByReturn"),
}


def _period_date(fact):
    fmt = fact.get("format")
    if not fmt:
        text = "".join(fact.itertext()).strip()
        return datetime.datetime.strptime(text, "%Y-%m-%d").date()

    # Apply the declared iXBRL transformation, not a guessed display format.
    value = NonNumeric()
    value.elements = [fact]
    value.format = to_qname(fact, fmt)
    result = value.to_value().get_value()
    if not isinstance(result, datetime.date):
        raise ValueError("Expected a date transformation")
    return result


def attachment_period(kind, data):
    """Return the attachment's ISO date pair, or None if neither fact is supplied."""
    if not data:
        return None
    try:
        root = ET.fromstring(data, ET.XMLParser(resolve_entities=False, no_network=True))
    except ET.XMLSyntaxError as exc:
        raise BundleCreationError(f"{kind}: invalid iXBRL XML: {exc}") from exc

    namespace, start, end = _PERIOD_FACTS[kind]
    dates = {}
    for fact in root.iter(f"{{{INLINE_XBRL_NS}}}nonNumeric"):
        prefix, _, name = fact.get("name", "").rpartition(":")
        if name != start and name != end:
            continue
        if not fact.nsmap.get(prefix or None, "").startswith(namespace):
            continue
        try:
            value = _period_date(fact)
        except (ValueError, KeyError, IndexError, RuntimeError) as exc:
            raise BundleCreationError(f"{kind}: invalid iXBRL date for {name}") from exc
        if dates.setdefault(name, value) != value:
            raise BundleCreationError(f"{kind}: conflicting dates for {name}")

    if not dates:
        return None
    if start not in dates or end not in dates:
        missing = start if start not in dates else end
        raise BundleCreationError(f"{kind}: missing iXBRL date for {missing}")
    if dates[start] > dates[end]:
        raise BundleCreationError(f"{kind}: period starts after it ends")
    return dates[start].isoformat(), dates[end].isoformat()


def get_values(doc):
    
    values = {}
    ns = {
        "ix": "http://www.xbrl.org/2013/inlineXBRL",
        "xbrli": "http://www.xbrl.org/2003/instance"
    }
    for elt in doc.findall(".//ix:nonNumeric", ns):
        if elt.text:
            values[elt.get("name")] = elt.text
    for elt in doc.findall(".//ix:nonFraction", ns):
        if elt.text:
            values[elt.get("name")] = elt.text

    elt = doc.find(".//xbrli:entity/xbrli:identifier[1]", ns)
    values["uk-core:UKCompaniesHouseRegisteredNumber"] = elt.text

    return values

def to_date(d):
    d = datetime.datetime.strptime(d, "%d %B %Y").date()
    return str(d)

def to_money(v):
    num = str(v).replace(",", "")
    return "%.2f" % float(num)

def to_whole_money(v):
    num = str(v).replace(",", "")
    return "%.2f" % round(float(num))
