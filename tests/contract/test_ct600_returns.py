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


def _compile_rules(xslt):
    # HMRC uses document('') to look up namespace prefixes only when
    # formatting an error path. Bind the embedded table as a result-tree
    # fragment instead, without allowing file or network reads.
    mappings = xslt.find('{http://www.decisionsoft.com/rim}namespaceMappings')
    if mappings is not None:
        table = ET.SubElement(xslt, '{http://www.w3.org/1999/XSL/Transform}variable',
                              name='rimNamespaces')
        table.append(mappings)
        for lookup in xslt.iter('{http://www.w3.org/1999/XSL/Transform}variable'):
            select = lookup.get('select', '')
            if select.startswith("document('')//dsl-rim:namespaceMapping"):
                lookup.set('select', select.replace("document('')", 'exsl:node-set($rimNamespaces)'))
    return ET.XSLT(xslt, access_control=ET.XSLTAccessControl.DENY_ALL)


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
        return xsd, _compile_rules(xslt)


def _validate(doc, validators):
    schema, rules = validators
    envelope = doc.find('.//ct:IRenvelope', {'ct': ct_ns})
    schema.assertValid(envelope)
    if rules is not None:
        errors = rules(doc).getroot()
        assert len(errors) == 0, ET.tostring(errors, encoding='unicode')
    return envelope


@pytest.mark.parametrize(('profit', 'boxes', 'loan', 'tax'), [
    pytest.param(0, {}, False, '0.00', id='nil'),
    pytest.param(0, {}, True, '675.00', id='nil-with-loan'),
    pytest.param(10000, {326: 0, 329: True, 340: 19}, False, '1900.00', id='small'),
    pytest.param(100000, {326: 0, 329: True, 435: 2250}, False, '22750.00', id='marginal'),
    pytest.param(100000, {326: 0, 329: True, 435: 2250}, True, '23425.00', id='marginal-with-loan'),
    pytest.param(365000, {}, True, '91925.00', id='main-with-loan'),
    pytest.param(2000000, {326: 0, 630: True}, True, '500675.00', id='quarterly-with-loan'),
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
    pytest.param(33400, {
        30: '2023-12-01', 35: '2024-07-31', 326: 0, 329: True,
        330: 2023, 335: 16700, 340: 25, 380: 2024, 385: 16700, 390: 19, 435: 999.50,
    }, False, '6348.50', id='one-marginal-one-small'),
    pytest.param(10000, {
        326: 0, 329: True, 340: 19, 170: 600, 210: 500, 215: 100, 225: 600, 230: 400,
    }, False, '1900.00', id='non-trading-income-fully-offset'),
    pytest.param(10000, {
        326: 0, 329: True, 340: 19, 155: 11000, 165: 11000, 235: 11000, 275: 1000, 280: True,
    }, False, '1900.00', id='carried-back-loss'),
    pytest.param(10000, {
        326: 0, 329: True, 340: 19, 155: 11000, 165: 11000, 235: 11000,
        275: 1000, 280: False, 780: 1000,
    }, False, '1900.00', id='loss-arising-without-carry-back'),
    pytest.param(0, {
        30: '2021-03-01', 35: '2021-04-01', 691: 50, 693: 25, 726: 40, 741: 20,
        743: 15, 751: 10, 772: 100, 773: 80,
    }, False, '0.00', id='first-day-of-new-allowances'),
    pytest.param(0, {
        30: '2025-04-01', 35: '2026-03-31', 713: 10, 726: 20, 737: 30, 751: 40,
    }, False, '0.00', id='ev-allowances-not-balancing-charges'),
    pytest.param(100000, {4: 5, 326: 0, 329: True, 340: 20}, False, '20000.00',
                 id='policyholders-only'),
    pytest.param(180000, {
        4: 5, 326: 0, 329: True, 335: 80000, 350: 100000, 355: 20, 435: 1800, 620: 20000,
    }, False, '38200.00', id='insurance-marginal-relief'),
    pytest.param(365000, {
        4: 5, 30: '2024-10-01', 35: '2025-09-30', 326: 0, 329: True,
        330: 2024, 335: 132137, 340: 20, 350: 49863, 355: 25,
        380: 2025, 385: 50137, 390: 25, 400: 132863, 405: 20, 435: 2250,
    }, False, '75750.00', id='two-year-insurance-relief'),
    pytest.param(10000, {
        326: 0, 329: True, 340: 19, 155: 11000, 165: 11000, 235: 11000, 260: 1000, 795: 1000,
    }, False, '1900.00', id='current-deficit-set-off'),
    pytest.param(0, {692: 50, 742: 25, 693: 100, 743: 75, 773: 350}, False, '0.00',
                 id='disposals-after-super-deduction-expiry'),
    pytest.param(365000, {
        4: 5, 30: '2022-10-01', 35: '2023-09-30', 326: 0, 329: True,
        330: 2022, 335: 54600, 340: 19, 350: 127400, 355: 20,
        380: 2023, 385: 54900, 390: 25, 400: 128100, 405: 20, 435: 1051.50,
    }, False, '74147.50', id='insurance-transition'),
    pytest.param(50001, {
        30: '2024-10-01', 35: '2025-09-30', 326: 0, 329: True,
        330: 2024, 335: 24932, 380: 2025, 385: 25069, 390: 25, 435: 2999.98,
    }, False, '9500.27', id='round-each-financial-year'),
    pytest.param(5000000, {
        145: 15000000, 155: 15000000, 165: 15000000, 235: 15000000,
        285: 10000000, 326: 0, 630: True,
    }, False, '1250000.00', id='restricted-trading-losses'),
])
def test_return_rules(profit, boxes, loan, tax, test_config, validators):
    _check_return(profit, boxes, loan, tax, test_config, validators)


@pytest.mark.parametrize(('profit', 'boxes', 'details', 'tax'), [
    pytest.param(15000000, {
        4: 5, 145: 25000000, 155: 25000000, 165: 25000000, 235: 25000000,
        285: 10000000, 335: 10000000, 340: 20, 350: 5000000, 355: 25,
    }, {}, '3250000.00', id='insurance-loss-ceiling'),
    pytest.param(2500000, {
        145: 15000000, 155: 15000000, 165: 15000000, 235: 15000000,
        275: 4000000, 280: True, 780: 3000000, 285: 8500000,
    }, {'trading_loss_carry_back': 1000000}, '625000.00', id='mixed-trade-loss'),
    pytest.param(2000000, {
        30: '2019-10-01', 35: '2020-09-30', 145: 0, 155: 0, 165: 0,
        210: 9000000, 215: 7000000, 330: 2019, 335: 1000000, 340: 19,
        380: 2020, 385: 1000000, 390: 19,
    }, {'capital_gains_before_april_2020': 0}, '380000.00', id='post-commencement-gains'),
    pytest.param(2000000, {
        145: 15000000, 155: 15000000, 165: 15000000, 235: 15000000,
        285: 10000000, 290: 3000000,
    }, {'capital_allowance_carry_back': 3000000}, '500000.00', id='capital-allowance-carry-back'),
    pytest.param(2000000, {
        145: 0, 155: 0, 165: 0, 170: 12000000, 172: True, 230: 10000000,
    }, {'loan_deficit_carry_back': 3000000}, '500000.00', id='loan-deficit-carry-back'),
    pytest.param(0, {
        145: 22000000, 155: 22000000, 160: 22000000,
    }, {'deductions_allowance': 25000000, 'qualifying_lease_credits': 20000000},
        '0.00', id='ctm05280-lease-increase'),
    pytest.param(30000000, {
        4: 5, 145: 15000000, 155: 15000000, 165: 15000000, 170: 25000000, 230: 10000000,
        335: 10000000, 340: 20, 350: 20000000, 355: 25,
    }, {'i_e_profit': 10000000}, '7000000.00', id='non-trading-insurance-ceiling'),
    pytest.param(5000000, {
        145: 0, 155: 0, 165: 0, 195: 15000000, 235: 15000000, 265: 10000000,
    }, {}, '1250000.00', id='brought-forward-intangible-loss'),
    pytest.param(10000000, {
        170: 5000000, 180: 5000000, 225: 5000000, 235: 15000000, 285: 5000000,
    }, {}, '2500000.00', id='unrelated-distributions'),
    pytest.param(0, {
        30: '2025-10-17', 35: '2025-10-17', 210: 3000000, 215: 3000000,
    }, {'gain_only_period': 'claim', 'annual_allowance_used': 0,
        'unused_capital_losses': 6500000, 'deductions_allowance': 3000000},
        '0.00', id='gain-only-one-day'),
    pytest.param(0, {
        4: 3, 210: 15000000, 215: 15000000, 825: 15000000,
    }, {'insolvent_liquidation_gains': 0, 'unused_capital_losses': 20000000,
        'usable_current_capital_losses': 15000000, 'deductions_allowance': 5000000},
        '0.00', id='insolvent-current-losses'),
    pytest.param(3000000, {
        145: 0, 155: 0, 165: 0, 210: 11000000, 215: 8000000, 825: 6000000,
    }, {'usable_current_capital_losses': 0, 'unused_capital_losses': 11000000},
        '750000.00', id='connected-person-loss'),
    pytest.param(34000000, {
        4: 5, 145: 15000000, 155: 15000000, 165: 15000000, 170: 7000000,
        205: 18000000, 230: 6000000, 335: 10000000, 340: 20, 350: 24000000, 355: 25,
    }, {'i_e_profit': 18000000}, '8000000.00', id='mixed-insurance-ie'),
    pytest.param(2493151, {
        30: '2025-10-17', 35: '2025-10-17', 145: 0, 155: 0, 165: 0,
        170: 0.99, 210: 5000000, 215: 2506849,
    }, {'unused_capital_losses': 5000000}, '623287.75', id='pence-disqualify-special-allowance'),
    pytest.param(54700, {
        30: '2025-05-16', 35: '2025-05-16', 145: 0, 155: 0, 165: 0,
        210: 81700, 215: 27000,
    }, {'same_year_capital_losses': [
        {'start': '2025-04-02', 'end': '2025-04-02', 'amount': 8200},
        {'start': '2025-06-06', 'end': '2025-06-06', 'amount': 17600},
        {'start': '2026-02-23', 'end': '2026-02-23', 'amount': 1200},
    ]}, '13675.00', id='same-year-no-special-allowance'),
    pytest.param(10000000, {
        145: 0, 155: 0, 165: 0, 180: 5000000, 190: 15000000, 225: 5000000, 285: 5000000,
        235: 15000000,
    }, {}, '2500000.00', id='trading-allowance-on-dividends'),
    pytest.param(5000000, {
        145: 0, 155: 0, 165: 0, 210: 15000000, 215: 10000000,
    }, {'unused_capital_losses': 15000000}, '1250000.00', id='use-available-losses-to-ceiling'),
])
def test_loss_return_rules(profit, boxes, details, tax, test_config, validators):
    _check_return(profit, boxes, False, tax, test_config, validators, details)


def _check_return(profit, boxes, loan, tax, test_config, validators, details=None):
    main = {
        1: 'Example Ltd', 3: '8596148860', 4: 0, 30: '2025-04-01', 35: '2026-03-31',
        80: True, 145: profit, 155: profit, 165: profit, 235: profit, 300: profit,
        315: profit, 975: 'Alex Jones', 985: 'Director',
    }
    if profit:
        main.update({330: 2025, 335: profit, 340: 25})
    main.update(boxes)
    values = {'ct600': main}
    if details:
        values['loss_relief'] = details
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
    envelope = _validate(doc, validators)
    assert envelope.findtext('.//ct:CalculationOfTaxOutstandingOrOverpaid/ct:TaxPayable',
                             namespaces={'ct': ct_ns}) == tax


def test_hmrc_error_includes_code_and_box_path(test_config, validators):
    if validators[1] is None:
        pytest.skip('Set CT600_RIM_ZIP to exercise HMRC error reporting')
    main = {
        1: 'Example Ltd', 3: '8596148860', 4: 0, 30: '2025-04-01', 35: '2026-03-31',
        80: True, 145: 0, 155: 0, 165: 0, 235: 0, 300: 0, 315: 0,
        975: 'Alex Jones', 985: 'Director',
    }
    bundle = InputBundle(b'<computation/>', b'<accounts/>', {'ct600': main}, test_config, {})
    request = create_submission_request(
        CT600Config(test_config), main[3], bundle.get_return(today=date(2026, 12, 1))
    )
    request.add_irmark()
    doc = ET.fromstring(request.toxml())
    # Corrupt the XML after generation to exercise HMRC's negative path.
    doc.find('.//ct:ProfitsBeforeDonationsAndGroupRelief', {'ct': ct_ns}).text = '365000.00'
    with pytest.raises(AssertionError, match='9335') as error:
        _validate(doc, validators)
    assert 'ct:ProfitsBeforeDonationsAndGroupRelief' in str(error.value)


def test_rule_diagnostics_do_not_enable_external_reads():
    sheet = ET.XML(b'''<xsl:stylesheet xmlns:xsl="http://www.w3.org/1999/XSL/Transform" version="1.0">
      <xsl:template match="/"><xsl:value-of select="document('file:///not-a-rim-resource')"/></xsl:template>
    </xsl:stylesheet>''')
    with pytest.raises(ET.XSLTApplyError, match='read rights|read for .* refused'):
        _compile_rules(sheet)(ET.XML(b'<return/>'))
