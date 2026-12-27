"""CT600A supplementary page and its effect on the main return."""

import json
from datetime import date
from pathlib import Path

import pytest
import yaml
from lxml import etree as ET

from ct600.config import CT600Config
from ct600.corptax import InputBundle, ct_ns
from ct600.ct600a import prepare_ct600a
from ct600.exceptions import BundleCreationError
from ct600.submission import create_submission_request

NS = {'ct': ct_ns}
CALC = 'ct:CalculationOfTaxOutstandingOrOverpaid/'
PAGE = 'ct:LoansByCloseCompanies'


@pytest.fixture(scope='module')
def schema():
    path = Path(__file__).resolve().parents[2] / 'schema' / 'CT-2014-v1-991.xsd'
    return ET.XMLSchema(ET.parse(str(path)))


@pytest.fixture
def forms():
    return {
        'ct600': {
            1: 'Example Ltd', 3: '8596148860', 4: 0, 30: date(2023, 4, 1),
            35: date(2024, 3, 31), 80: True, 155: 10000, 165: 10000,
            315: 10000, 440: 1900, 475: 1900, 975: 'Alex Jones', 985: 'Director',
        },
        'ct600a': {
            5: False,
            10: [{'name': 'Alex Jones', 'amount': 2000}],
            25: [{'name': 'Alex Jones', 'repaid': 2000, 'date': '2024-12-31'}],
        },
    }


def render(forms, test_config, schema):
    bundle = InputBundle(b'<computation/>', b'<accounts/>', forms, test_config, {})
    request = create_submission_request(CT600Config(test_config), '8596148860', bundle.get_return())
    request.add_irmark()
    envelope = ET.fromstring(request.toxml()).find('.//ct:IRenvelope', NS)
    schema.assertValid(envelope)
    return envelope.find('ct:CompanyTaxReturn', NS)


def test_full_repayment_keeps_zero_tax_and_period_end_balance(forms, test_config, schema):
    forms['ct600'].update({95: True, 480: 0, 510: 1900, 600: 1900})
    forms['ct600a'][25][0]['released'] = None
    ctr = render(yaml.safe_load(yaml.safe_dump(forms)), test_config, schema)
    assert ctr.findtext('ct:ReturnInfoSummary/ct:SupplementaryPages/ct:CT600A', namespaces=NS) == 'yes'
    page = ctr.find(PAGE, NS)
    assert page.findtext('ct:BeforeEndPeriod', namespaces=NS) == 'no'
    assert page.findtext('ct:LoansInformation/ct:TaxChargeable', namespaces=NS) == '675.00'
    assert page.findtext('ct:ReliefEarlierThan/ct:ReliefDue', namespaces=NS) == '675.00'
    assert page.find('ct:ReliefEarlierThan/ct:TotalAmountReleasedOrWritten', NS) is None
    assert page.findtext('ct:TotalLoansOutstanding', namespaces=NS) == '2000.00'
    assert page.findtext('ct:TaxPayable', namespaces=NS) == '0.00'
    assert ctr.findtext(CALC + 'ct:LoansToParticipators', namespaces=NS) == '0.00'
    assert ctr.find(CALC + 'ct:CT600AreliefDue', NS) is None
    assert ctr.findtext(CALC + 'ct:TaxPayable', namespaces=NS) == '1900.00'


def test_multiple_loans_both_reliefs_and_half_penny_rounding(forms, test_config, schema):
    forms['ct600'][515] = 7.95
    forms['ct600a'] = {
        5: True,
        10: [{'name': 'Alex Jones', 'amount': 1000}, {'name': 'A & B', 'amount': 2}],
        25: [{'name': 'Alex Jones', 'repaid': 50, 'date': '2024-04-01'},
             {'name': 'A & B', 'released': 2, 'date': '2024-06-30'}],
        50: [{'name': 'Alex Jones', 'repaid': 150, 'released': 50,
              'date': '2025-01-01', 'period_end': '2025-03-31'}],
        75: 1602,
    }
    ctr = render(json.loads(json.dumps(forms, default=str)), test_config, schema)
    page = ctr.find(PAGE, NS)
    assert page.findtext('ct:BeforeEndPeriod', namespaces=NS) == 'yes'
    assert page.xpath('ct:LoansInformation/ct:Loan/ct:Name/text()', namespaces=NS) == ['Alex Jones', 'A & B']
    assert page.findtext('ct:LoansInformation/ct:TotalLoans', namespaces=NS) == '1002.00'
    assert page.findtext('ct:LoansInformation/ct:TaxChargeable', namespaces=NS) == '338.18'
    early = page.find('ct:ReliefEarlierThan', NS)
    assert early.findtext('ct:TotalAmountRepaid', namespaces=NS) == '50.00'
    assert early.findtext('ct:TotalAmountReleasedOrWritten', namespaces=NS) == '2.00'
    assert early.findtext('ct:ReliefDue', namespaces=NS) == '17.55'
    assert page.findtext('ct:LoanLaterReliefNow/ct:ReliefDue', namespaces=NS) == '67.50'
    assert page.findtext('ct:TotalLoansOutstanding', namespaces=NS) == '1602.00'
    assert page.findtext('ct:TaxPayable', namespaces=NS) == '253.13'
    assert ctr.findtext(CALC + 'ct:CT600AreliefDue', namespaces=NS) == 'yes'
    assert ctr.findtext(CALC + 'ct:LoansToParticipators', namespaces=NS) == '253.13'
    assert ctr.findtext(CALC + 'ct:TaxChargeable', namespaces=NS) == '2153.13'
    assert ctr.findtext(CALC + 'ct:TaxPayable', namespaces=NS) == '2145.18'
    assert ctr.findtext(CALC + 'ct:TaxPayableIncludingRestitutionTax', namespaces=NS) == '2145.18'


def test_unchanged_return_with_blank_supplement(forms, test_config, schema):
    forms['ct600'].update({95: False, 485: False, 525: 1900})
    forms['ct600a'] = {5: None, 10: None, 25: None, 50: None, 75: None}
    ctr = render(forms, test_config, schema)
    assert ctr.find(PAGE, NS) is None
    assert ctr.find('.//ct:CT600A', NS) is None
    assert ctr.find(CALC + 'ct:LoansToParticipators', NS) is None
    assert ctr.find(CALC + 'ct:CT600AreliefDue', NS) is None


def test_february_month_end_includes_last_day_of_november(forms, test_config, schema):
    forms['ct600'].update({30: '2022-05-01', 35: '2023-02-28'})
    forms['ct600a'][25][0]['date'] = date(2023, 11, 30)
    ctr = render(forms, test_config, schema)
    assert ctr.findtext(PAGE + '/ct:ReliefEarlierThan/ct:Loan/ct:Date', namespaces=NS) == '2023-11-30'


@pytest.mark.parametrize(('start', 'end', 'tax'), [
    ('2015-04-01', '2016-03-31', '500.00'),
    ('2016-04-06', '2017-03-31', '650.00'),
    ('2022-04-06', '2023-03-31', '675.00'),
    ('2026-04-06', '2026-06-30', '715.00'),
])
def test_unrepaid_loan_at_rate_when_made(forms, test_config, schema, start, end, tax):
    forms['ct600'].update({30: start, 35: end})
    del forms['ct600a'][25]
    ctr = render(forms, test_config, schema)
    assert ctr.findtext(CALC + 'ct:LoansToParticipators', namespaces=NS) == tax
    assert ctr.find(PAGE + '/ct:ReliefEarlierThan', NS) is None


def test_interim_rate_requires_explicit_charge_and_expires(forms):
    forms['ct600'].update({30: '2026-04-06', 35: '2026-06-30'})
    forms['ct600a'][25][0].update(repaid=1000, date='2026-09-30')
    filing_day = date(2027, 4, 5)
    with pytest.warns(UserWarning, match='35.75%.*6 April 2027'):
        _, statutory = prepare_ct600a(forms, today=filing_day)
    assert statutory[480] == '357.50'

    forms['ct600a'][20] = 675
    with pytest.warns(UserWarning, match='amend the return'):
        page, interim = prepare_ct600a(forms, today=filing_day)
    assert page['ReliefEarlierThan']['ReliefDue'] == '337.50'
    assert interim[480] == '337.50'
    with pytest.raises(BundleCreationError, match='A20 must equal 715.00'):
        prepare_ct600a(forms, today=date(2027, 4, 6))

    forms['ct600a'][20] = 700
    with pytest.raises(BundleCreationError, match='A20 must equal 715.00'):
        prepare_ct600a(forms, today=filing_day)


def test_mixed_rate_period_requires_explicit_calculation(forms, test_config, schema):
    forms['ct600'].update({30: '2022-01-01', 35: '2022-12-31'})
    forms['ct600a'][25][0].update(repaid=1000, date='2023-09-30')
    with pytest.raises(BundleCreationError, match='A20'):
        render(forms, test_config, schema)
    forms['ct600a'].update({20: 662.50, 45: 325})
    ctr = render(forms, test_config, schema)
    assert ctr.findtext(CALC + 'ct:LoansToParticipators', namespaces=NS) == '337.50'


@pytest.mark.parametrize(('main', 'page', 'error'), [
    ({95: True}, None, '95'),
    ({480: 0}, None, '480'),
    ({95: False}, {}, '95'),
    ({485: True}, {}, '485'),
    ({480: 1}, {}, '480'),
    ({510: 1900}, {25: None}, '510'),
    ({600: 1900}, {25: None}, '600'),
    ({}, {5: None}, 'A5'),
    ({}, {10: [{'name': 'Alex Jones', 'amount': 12.01}]}, 'whole pounds'),
    ({}, {10: [{'name': 'Alex Jones', 'amount': 0}]}, 'positive'),
    ({}, {10: [{'name': 'Alex Jones', 'amount': 1}] * 1000}, '999'),
    ({}, {15: 1000}, 'A15'),
    ({}, {25: [{'name': 'Alex Jones', 'date': '2024-05-01'}]}, 'repaid or released'),
    ({}, {25: [{'name': 'Alex Jones', 'repaid': 1, 'date': '2024-03-31'}]}, 'after box 35'),
    ({}, {25: [{'name': 'Alex Jones', 'repaid': 1, 'date': '2025-01-01'}]}, 'A25 through'),
    ({}, {25: None, 50: [{'name': 'Alex Jones', 'repaid': 1, 'date': '2024-12-31'}]}, 'A50'),
    ({}, {50: [{'name': 'Alex Jones', 'repaid': 1, 'date': '2025-01-01'}]}, 'exceeds'),
    ({}, {45: 674.99}, 'A45'),
    ({}, {75: 1000}, 'A75'),
    ({}, {80: 1}, 'A80'),
])
def test_reject_inconsistent_return(forms, main, page, error):
    forms['ct600'].update(main)
    if page is None:
        del forms['ct600a']
    else:
        forms['ct600a'].update(page)
    with pytest.raises(BundleCreationError, match=error):
        InputBundle(b'', b'', forms, {}, {}).get_return()


def test_separately_rounded_reliefs_cannot_create_a_negative_charge(forms, test_config, schema):
    forms['ct600a'][10][0]['amount'] = 4
    forms['ct600a'][25][0]['repaid'] = 2
    forms['ct600a'][50] = [{'name': 'Alex Jones', 'released': 2,
                           'date': '2025-02-20', 'period_end': '2025-03-31'}]
    ctr = render(forms, test_config, schema)
    page = ctr.find(PAGE, NS)
    assert page.findtext('ct:LoansInformation/ct:TaxChargeable', namespaces=NS) == '1.35'
    assert page.xpath('.//ct:ReliefDue/text()', namespaces=NS) == ['0.68', '0.68']
    assert ctr.findtext(CALC + 'ct:LoansToParticipators', namespaces=NS) == '0.00'


def test_in_period_repayments_only_do_not_create_empty_loan_tables(forms, test_config, schema):
    forms['ct600a'] = {5: True}
    ctr = render(forms, test_config, schema)
    page = ctr.find(PAGE, NS)
    assert page.findtext('ct:BeforeEndPeriod', namespaces=NS) == 'yes'
    assert page.find('ct:LoansInformation', NS) is None
    assert page.find('ct:TotalLoansOutstanding', NS) is None
    assert page.findtext('ct:TaxPayable', namespaces=NS) == '0.00'


@pytest.mark.parametrize('kind', ['repaid', 'released'])
def test_late_relief_matures_after_repayment_period(forms, kind):
    forms['ct600'].update({30: '2025-01-01', 35: '2025-12-31'})
    row = {'name': 'Alex Jones', kind: 2000, 'date': '2026-11-30', 'period_end': '2026-12-31'}
    forms['ct600a'].update({25: None, 50: [row]})
    for day in (date(2026, 11, 30), date(2027, 9, 30)):
        with pytest.raises(BundleCreationError, match='2027-10-01'):
            prepare_ct600a(forms, today=day)
    page, totals = prepare_ct600a(forms, today=date(2027, 10, 1))
    assert page['LoanLaterReliefNow']['ReliefDue'] == '675.00'
    assert totals[480] == '0.00'


@pytest.mark.parametrize('end', [None, '2025-01-31', '2026-02-01'])
def test_late_relief_requires_period_containing_payment(forms, end):
    row = {'name': 'Alex Jones', 'repaid': 2000, 'date': '2025-02-01'}
    if end is not None:
        row['period_end'] = end
    forms['ct600a'].update({25: None, 50: [row]})
    with pytest.raises(BundleCreationError, match='period_end'):
        prepare_ct600a(forms, today=date(2027, 1, 1))


@pytest.mark.parametrize('quoted_first', [True, False])
def test_mixed_numeric_keys_are_order_independent(forms, test_config, schema, quoted_first):
    main = forms['ct600']
    forms['ct600'] = {'515': 300, **main} if quoted_first else {**main, '515': 300}
    del forms['ct600a'][25]
    ctr = render(forms, test_config, schema)
    assert ctr.findtext(CALC + 'ct:IncomeTax/ct:DeductedIncomeTax', namespaces=NS) == '300.00'
    assert ctr.findtext(CALC + 'ct:TaxPayable', namespaces=NS) == '2275.00'


def test_quoted_repayment_table_after_numeric_loan_box(forms, test_config, schema):
    page = forms['ct600a']
    page['25'] = page.pop(25)
    ctr = render(forms, test_config, schema)
    assert ctr.findtext(CALC + 'ct:LoansToParticipators', namespaces=NS) == '0.00'
    assert ctr.findtext(PAGE + '/ct:ReliefEarlierThan/ct:ReliefDue', namespaces=NS) == '675.00'


@pytest.mark.parametrize(('section', 'key'), [('ct600', '0475'), ('ct600a', '10')])
def test_duplicate_box_in_supplied_mapping(forms, section, key):
    forms[section][key] = None
    with pytest.raises(BundleCreationError, match='Duplicate form key'):
        InputBundle(b'', b'', forms, {}, {}).get_return()


@pytest.mark.parametrize(('charge', 'relief'), [(650, 641.25), (675, 617.50), (650.02, 617.50)])
def test_mixed_rate_relief_must_be_backed_by_advances(forms, charge, relief):
    forms['ct600'].update({30: '2022-01-01', 35: '2022-12-31'})
    forms['ct600a'][25][0].update(repaid=1900, date='2023-09-30')
    forms['ct600a'].update({20: charge, 45: relief})
    with pytest.raises(BundleCreationError, match='rate allocation|whole-pound split'):
        prepare_ct600a(forms)


def test_mixed_period_with_all_advances_at_old_rate(forms):
    forms['ct600'].update({30: '2022-01-01', 35: '2022-12-31'})
    forms['ct600a'][25][0].update(repaid=1900, date='2023-09-30')
    forms['ct600a'].update({20: 650, 45: 617.50})
    _, totals = prepare_ct600a(forms)
    assert totals[480] == '32.50'


def test_early_and_late_relief_share_rate_allocation(forms):
    forms['ct600'].update({30: '2022-01-01', 35: '2022-12-31'})
    forms['ct600a'][25][0].update(repaid=1000, date='2023-09-30')
    late = {'name': 'Alex Jones', 'repaid': 900, 'date': '2023-10-01', 'period_end': '2023-12-31'}
    forms['ct600a'].update({20: 662.50, 45: 337.50, 50: [late], 70: 303.75})
    with pytest.raises(BundleCreationError, match='rate allocation'):
        prepare_ct600a(forms)
    forms['ct600a'][70] = 292.50
    _, totals = prepare_ct600a(forms)
    assert totals[480] == '32.50'


@pytest.mark.parametrize('relief', [0, 125, 1900])
def test_net_liability_fallback_is_serialized(forms, test_config, schema, relief):
    forms['ct600'].update({470: relief, 475: None})
    ctr = render(forms, test_config, schema)
    expected = f'{1900 - relief:.2f}'
    assert ctr.findtext(CALC + 'ct:NetCorporationTaxLiability', namespaces=NS) == expected
    assert ctr.findtext(CALC + 'ct:TaxChargeable', namespaces=NS) == expected


def test_plain_return_cannot_omit_positive_net_liability(forms):
    del forms['ct600a']
    del forms['ct600'][475]
    with pytest.raises(BundleCreationError, match='475'):
        InputBundle(b'', b'', forms, {}, {}).get_return()


@pytest.mark.parametrize('levy', [{502: 1}, {987: 50}, {502: 0, 987: 0}, {502: 45, 987: 100}])
def test_unsupported_levy_cannot_be_counted_or_dropped(forms, levy):
    forms['ct600'].update(levy)
    with pytest.raises(BundleCreationError, match='502 and 987'):
        InputBundle(b'', b'', forms, {}, {}).get_return()


@pytest.mark.parametrize(('supplied', 'box'), [
    ({545: 3000, 570: 1100}, 570),
    ({550: 3000, 560: 3000, 575: 1100}, 575),
    ({550: 3000, 560: 3000, 890: 1100}, 890),
    ({515: 3000, 870: 1100}, 870),
    ({515: 2000, 870: 100}, 870),
    ({595: 3000, 865: 1100}, 865),
])
def test_stale_credits_and_repayments_rejected(forms, supplied, box):
    del forms['ct600a'][25]
    forms['ct600'].update(supplied)
    with pytest.raises(BundleCreationError, match=f'box {box}'):
        prepare_ct600a(forms)


def test_assessment_consumes_credits_in_order(forms, test_config, schema):
    forms['ct600'].update({30: '2019-04-01', 35: '2020-03-31', 40: True,
                           545: 1500, 560: 1200, 565: 300, 595: 125,
                           865: 125, 890: 150, 895: 300})
    del forms['ct600a'][25]
    ctr = render(forms, test_config, schema)
    assert ctr.findtext(CALC + 'ct:TaxPayable', namespaces=NS) == '2550.00'
    assert ctr.findtext('.//ct:LandOrLifeCreditPayable', namespaces=NS) == '150.00'
    assert ctr.findtext('.//ct:CapitalAllowancesFirstYearCreditPayable', namespaces=NS) == '300.00'
    assert ctr.findtext('.//ct:TaxOverpaid', namespaces=NS) == '575.00'
    for box in (580, 895):
        forms['ct600'][box] = 100
        with pytest.raises(BundleCreationError, match=f'box {box}'):
            prepare_ct600a(forms)
        del forms['ct600'][box]


def test_income_tax_refund_matches_new_loan_charge(forms, test_config, schema):
    forms['ct600'].update({40: True, 515: 3000, 870: 425})
    del forms['ct600a'][25]
    ctr = render(forms, test_config, schema)
    assert ctr.findtext(CALC + 'ct:IncomeTax/ct:TaxRepayable', namespaces=NS) == '425.00'
    assert ctr.findtext(CALC + 'ct:TaxPayable', namespaces=NS) == '0.00'
