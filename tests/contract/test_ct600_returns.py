"""Validate complete CT600 submissions locally, optionally against an HMRC RIM ZIP."""

import os
from datetime import date
from pathlib import Path
from zipfile import ZipFile

import pytest
from lxml import etree as ET

from ct600.config import CT600Config
from ct600.corptax import InputBundle, ct_ns
from ct600.submission import create_submission_request


@pytest.fixture(scope='module')
def validators():
    archive = os.environ.get('CT600_RIM_ZIP')
    if not archive:
        path = Path(__file__).resolve().parents[2] / 'schema' / 'CT-2014-v1-991.xsd'
        return ET.XMLSchema(ET.parse(str(path))), None

    with ZipFile(archive) as pack:
        (schema,) = (name for name in pack.namelist() if Path(name).match('CT-2014-v*.xsd'))
        parser = ET.XMLParser(resolve_entities=False, no_network=True)
        xsd = ET.XMLSchema(ET.fromstring(pack.read(schema), parser))
        xslt = ET.fromstring(pack.read(schema[:-4] + '.xslt'), parser)
        return xsd, ET.XSLT(xslt, access_control=ET.XSLTAccessControl.DENY_ALL)


@pytest.mark.parametrize(('profit', 'boxes', 'loan', 'tax'), [
    pytest.param(0, {}, False, '0.00', id='nil'),
    pytest.param(0, {}, True, '675.00', id='nil-with-loan'),
    pytest.param(10000, {326: 0, 329: True, 340: 19}, False, '1900.00', id='small'),
    pytest.param(100000, {326: 0, 329: True, 435: 2250}, False, '22750.00', id='marginal'),
    pytest.param(100000, {326: 0, 329: True, 435: 2250}, True, '23425.00', id='marginal-with-loan'),
    pytest.param(365000, {}, True, '91925.00', id='main-with-loan'),
    pytest.param(2000000, {326: 0, 630: True}, False, '500000.00', id='quarterly'),
    pytest.param(2000000, {
        30: '2022-04-01', 35: '2023-03-31', 330: 2022, 340: 19, 625: 1, 630: True,
    }, False, '380000.00', id='historical-quarterly'),
    pytest.param(10000, {
        30: '2023-01-01', 35: '2023-12-31', 327: 0, 328: 1, 329: True,
        330: 2022, 335: 2466, 340: 19, 380: 2023, 385: 7534, 390: 19,
    }, False, '1900.00', id='split-associates'),
    pytest.param(100000, {
        30: '2023-01-01', 35: '2023-12-31', 326: 0, 329: True,
        330: 2022, 335: 24658, 340: 19, 380: 2023, 385: 75342, 390: 25, 435: 1687.49,
    }, False, '21833.03', id='transition-main-rates'),
])
def test_return_rules(profit, boxes, loan, tax, test_config, validators):
    main = {
        1: 'Example Ltd', 3: '8596148860', 4: 0, 30: '2025-04-01', 35: '2026-03-31',
        80: True, 145: profit, 155: profit, 165: profit, 235: profit, 300: profit,
        315: profit, 975: 'Alex Jones', 985: 'Director',
    }
    if profit:
        main.update({330: 2025, 335: profit, 340: 25})
    main.update(boxes)
    values = {'ct600': main}
    if loan:
        values['ct600a'] = {5: False, 10: [{'name': 'Alex Jones', 'amount': 2000}]}
    elif profit:
        main[475] = float(tax)

    bundle = InputBundle(b'<computation/>', b'<accounts/>', values, test_config, {})
    request = create_submission_request(
        CT600Config(test_config), main[3], bundle.get_return(today=date(2026, 12, 1))
    )
    request.add_irmark()
    doc = ET.fromstring(request.toxml())
    envelope = doc.find('.//ct:IRenvelope', {'ct': ct_ns})
    schema, rules = validators
    schema.assertValid(envelope)
    if rules is not None:
        errors = rules(doc).getroot()
        assert len(errors) == 0, ET.tostring(errors, encoding='unicode')
    assert envelope.findtext('.//ct:CalculationOfTaxOutstandingOrOverpaid/ct:TaxPayable',
                             namespaces={'ct': ct_ns}) == tax
