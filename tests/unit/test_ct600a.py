"""CT600A supplementary page and its effect on the main return."""

import csv
import json
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
import yaml
from lxml import etree as ET

from ct600.config import CT600Config
from ct600.corptax import InputBundle, ct_ns
from ct600.ct600a import prepare_ct600a
from ct600.exceptions import BundleCreationError
from ct600.file_operations import load_form_values
from ct600.submission import create_submission_request

NS = {'ct': ct_ns}
CALC = 'ct:CalculationOfTaxOutstandingOrOverpaid/'
PAGE = 'ct:LoansByCloseCompanies'
AS_OF = date(2026, 12, 1)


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
            315: 10000, 326: 0, 329: True, 330: 2023, 335: 10000, 340: 19,
            440: 1900, 475: 1900, 975: 'Alex Jones', 985: 'Director',
        },
        'ct600a': {
            5: False,
            10: [{'name': 'Alex Jones', 'amount': 2000}],
            25: [{'name': 'Alex Jones', 'repaid': 2000, 'date': '2024-12-31'}],
        },
    }


def calendar_period(forms, year, first_profit=2466):
    """Allocate the fixture's £10,000 across two 19% financial years."""
    forms['ct600'].update({
        30: date(year, 1, 1), 35: date(year, 12, 31),
        326: 0 if year >= 2023 else None, 329: year >= 2023,
        330: year - 1, 335: first_profit, 380: year, 385: 10000 - first_profit, 390: 19,
    })


def render(forms, test_config, schema, today=AS_OF):
    bundle = InputBundle(b'<computation/>', b'<accounts/>', forms, test_config, {})
    request = create_submission_request(
        CT600Config(test_config), '8596148860', bundle.get_return(today=today)
    )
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
    forms['ct600'].update({30: '2022-05-01', 35: '2023-02-28', 326: None, 329: None, 330: 2022})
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
    year = int(start[:4])
    forms['ct600'].update({
        30: start, 35: end, 326: 0 if year >= 2023 else None, 329: year >= 2023,
        330: year, 340: 20 if year < 2017 else 19, 440: None, 475: None,
    })
    del forms['ct600a'][25]
    ctr = render(forms, test_config, schema, today=date(2027, 4, 6))
    assert ctr.findtext(CALC + 'ct:LoansToParticipators', namespaces=NS) == tax
    assert ctr.find(PAGE + '/ct:ReliefEarlierThan', NS) is None


def test_interim_rate_requires_explicit_charge_and_expires(forms):
    forms['ct600'].update({30: '2026-04-06', 35: '2026-06-30', 330: 2026})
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
    calendar_period(forms, 2022)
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
    ({}, {10: [{'name': 'Alex Jones', 'amount': 12.001}]}, 'pounds and pence'),
    ({}, {10: [{'name': 'Alex Jones', 'amount': 0}]}, 'positive'),
    ({}, {10: [{'name': 'Alex Jones', 'amount': 1}] * 1000}, '999'),
    ({}, {15: 1000}, 'A15'),
    ({}, {25: [{'name': 'Alex Jones', 'date': '2024-05-01'}]}, 'repaid or released'),
    ({}, {25: [{'name': 'Alex Jones', 'repaid': 1, 'date': '2024-03-31'}]}, 'after box 35'),
    ({}, {25: [{'name': 'Alex Jones', 'repaid': 1, 'date': '2025-01-01'}]}, 'A25 through'),
    ({}, {25: None, 50: [{'name': 'Alex Jones', 'repaid': 1, 'date': '2024-12-31'}]}, 'A50'),
    ({}, {50: [{'name': 'Alex Jones', 'repaid': 1, 'date': '2025-01-01',
                'period_end': '2025-03-31'}]}, 'exceeds'),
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
        InputBundle(b'', b'', forms, {}, {}).get_return(today=AS_OF)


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
    calendar_period(forms, 2025)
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
        InputBundle(b'', b'', forms, {}, {}).get_return(today=AS_OF)


@pytest.mark.parametrize(('charge', 'relief'), [(650, 641.25), (675, 617.50), (650.02, 641.25)])
def test_mixed_rate_relief_must_be_backed_by_advances(forms, charge, relief):
    calendar_period(forms, 2022)
    forms['ct600a'][25][0].update(repaid=1900, date='2023-09-30')
    forms['ct600a'].update({20: charge, 45: relief})
    with pytest.raises(BundleCreationError, match='rate allocation'):
        prepare_ct600a(forms, today=AS_OF)


def test_mixed_period_with_all_advances_at_old_rate(forms):
    calendar_period(forms, 2022)
    forms['ct600a'][25][0].update(repaid=1900, date='2023-09-30')
    forms['ct600a'].update({20: 650, 45: 617.50})
    _, totals = prepare_ct600a(forms, today=AS_OF)
    assert totals[480] == '32.50'


def test_early_and_late_relief_share_rate_allocation(forms):
    calendar_period(forms, 2022)
    forms['ct600a'][25][0].update(repaid=1000, date='2023-09-30')
    late = {'name': 'Alex Jones', 'repaid': 900, 'date': '2023-10-01', 'period_end': '2023-12-31'}
    forms['ct600a'].update({20: 662.50, 45: 337.50, 50: [late], 70: 303.75})
    with pytest.raises(BundleCreationError, match='rate allocation'):
        prepare_ct600a(forms, today=AS_OF)
    forms['ct600a'][70] = 292.50
    _, totals = prepare_ct600a(forms, today=AS_OF)
    assert totals[480] == '32.50'


@pytest.mark.parametrize('relief', [0, 125, 1900])
def test_net_liability_fallback_is_serialized(forms, test_config, schema, relief):
    forms['ct600'].update({445: relief, 470: relief, 475: None})
    ctr = render(forms, test_config, schema)
    expected = f'{1900 - relief:.2f}'
    assert ctr.findtext(CALC + 'ct:NetCorporationTaxLiability', namespaces=NS) == expected
    assert ctr.findtext(CALC + 'ct:TaxChargeable', namespaces=NS) == expected


def test_plain_return_cannot_omit_positive_net_liability(forms):
    del forms['ct600a']
    del forms['ct600'][475]
    with pytest.raises(BundleCreationError, match='475'):
        InputBundle(b'', b'', forms, {}, {}).get_return(today=AS_OF)


@pytest.mark.parametrize('levy', [{502: 1}, {987: 50}, {502: 0, 987: 0}, {502: 45, 987: 100}])
def test_unsupported_levy_cannot_be_counted_or_dropped(forms, levy):
    forms['ct600'].update(levy)
    with pytest.raises(BundleCreationError, match='502 and 987'):
        InputBundle(b'', b'', forms, {}, {}).get_return(today=AS_OF)


@pytest.mark.parametrize(('supplied', 'box'), [
    ({570: 1100}, 570),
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
        prepare_ct600a(forms, today=AS_OF)


def test_assessment_consumes_credits_in_order(forms, test_config, schema):
    forms['ct600'].update({30: '2019-04-01', 35: '2020-03-31', 40: True, 326: None, 329: None, 330: 2019,
                           550: 2700, 565: 300, 595: 125,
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
            prepare_ct600a(forms, today=AS_OF)
        del forms['ct600'][box]


def test_income_tax_refund_matches_new_loan_charge(forms, test_config, schema):
    forms['ct600'].update({40: True, 515: 3000, 870: 425})
    del forms['ct600a'][25]
    ctr = render(forms, test_config, schema)
    assert ctr.findtext(CALC + 'ct:IncomeTax/ct:TaxRepayable', namespaces=NS) == '425.00'
    assert ctr.findtext(CALC + 'ct:TaxPayable', namespaces=NS) == '0.00'


@pytest.mark.parametrize('kind', ['repaid', 'released'])
def test_late_claim_expires_at_financial_year_deadline(forms, kind):
    calendar_period(forms, 2020, first_profit=2486)
    row = {'name': 'Alex Jones', kind: 2000, 'date': '2021-11-30', 'period_end': '2021-12-31'}
    forms['ct600a'].update({25: None, 50: [row]})
    for day in (date(2022, 10, 1), date(2026, 3, 31)):
        page, _ = prepare_ct600a(forms, today=day)
        assert page['LoanLaterReliefNow']['ReliefDue'] == '650.00'
    for day in (date(2026, 4, 1), AS_OF):
        with pytest.raises(BundleCreationError, match='deadline was 2026-03-31'):
            prepare_ct600a(forms, today=day)


@pytest.mark.parametrize('kind', ['repaid', 'released'])
def test_early_relief_uses_each_events_financial_year(forms, kind):
    calendar_period(forms, 2021)
    rows = [{'name': 'Alex Jones', kind: 1000, 'date': day}
            for day in ('2022-04-01', '2022-03-31')]
    forms['ct600a'][25] = rows
    with pytest.raises(BundleCreationError, match='row 2.*2026-03-31'):
        prepare_ct600a(forms, today=AS_OF)
    rows.pop()
    _, totals = prepare_ct600a(forms, today=date(2027, 3, 31))
    assert totals[480] == '325.00'
    with pytest.raises(BundleCreationError, match='2027-03-31'):
        prepare_ct600a(forms, today=date(2027, 4, 1))


def test_mixed_rate_split_can_contain_pence(forms, test_config, schema):
    calendar_period(forms, 2022)
    # £998.40 at 32.5% plus £1,001.60 at 33.75%, on one £2,000 account.
    forms['ct600a'].update({20: 662.52, 25: None})
    ctr = render(forms, test_config, schema)
    assert ctr.findtext(PAGE + '/ct:LoansInformation/ct:TaxChargeable', namespaces=NS) == '662.52'
    assert ctr.findtext(CALC + 'ct:LoansToParticipators', namespaces=NS) == '662.52'
    forms['ct600a'].update({
        25: [{'name': 'Alex Jones', 'repaid': 1000, 'date': '2023-09-30'}],
        45: 325.02,
    })
    _, totals = prepare_ct600a(forms, today=AS_OF)
    assert totals[480] == '337.50'


def test_mixed_rate_rounding_intervals_must_overlap(forms):
    calendar_period(forms, 2022)
    forms['ct600a'] = {
        5: False, 10: [{'name': 'Alex Jones', 'amount': 4}], 20: 1.33,
        25: [{'name': 'Alex Jones', 'repaid': 2, 'date': '2023-09-30'}], 45: 0.67,
        50: [{'name': 'Alex Jones', 'repaid': 2, 'date': '2023-10-01',
              'period_end': '2023-12-31'}], 70: 0.67,
    }
    # £1.20 at the higher rate in each repayment: 66.5p rounds to 67p
    # twice, though the unrounded total tax is only £1.33.
    _, totals = prepare_ct600a(forms, today=AS_OF)
    assert totals[480] == '0.00'
    forms['ct600a'][20] = 1.32
    with pytest.raises(BundleCreationError, match='rate allocation'):
        prepare_ct600a(forms, today=AS_OF)


@pytest.mark.parametrize('key', ['+515', "'+515'", '0x203', '5_15', '0515'])
def test_yaml_integer_keys_preserve_deductions(tmp_path, forms, test_config, schema, key):
    del forms['ct600a'][25]
    path = tmp_path / 'return.yaml'
    path.write_text(yaml.safe_dump(forms).replace('ct600:', f'ct600:\n  {key}: 300'))
    ctr = render(load_form_values(path), test_config, schema)
    assert ctr.findtext(CALC + 'ct:IncomeTax/ct:DeductedIncomeTax', namespaces=NS) == '300.00'
    assert ctr.findtext(CALC + 'ct:TaxPayable', namespaces=NS) == '2275.00'


def test_missing_relief_subtotal_is_emitted_before_net_tax(forms, test_config, schema):
    forms['ct600'].update({445: 100, 470: None, 475: None})
    ctr = render(forms, test_config, schema)
    assert ctr.findtext('.//ct:TotalReliefsAndDeductions', namespaces=NS) == '100.00'
    assert ctr.findtext(CALC + 'ct:NetCorporationTaxLiability', namespaces=NS) == '1800.00'
    assert ctr.findtext(CALC + 'ct:TaxPayable', namespaces=NS) == '1800.00'
    forms['ct600'][475] = 1900
    with pytest.raises(BundleCreationError, match='475 must equal 1800.00'):
        prepare_ct600a(forms, today=AS_OF)


def test_component_totals_flow_through_to_reconciliation(forms, test_config, schema):
    forms['ct600'].update({
        330: 2023, 335: 8000, 340: 19, 345: 1520, 350: 2000, 355: 19, 360: 380,
        440: None, 445: 50, 450: 35, 465: 15, 475: None,
        495: 155, 496: 25, 471: 100, 472: 40, 473: 10, 474: 5,
        550: 2150, 555: 50,
    })
    ctr = render(forms, test_config, schema)
    assert ctr.xpath('.//ct:Details/ct:Tax/text()', namespaces=NS) == ['1520.00', '380.00']
    for field, expected in {
        'CorporationTax': '1900.00', 'NetCorporationTaxChargeable': '1900.00',
        'TotalReliefsAndDeductions': '100.00', 'CFCandBankLevyTotal': '180.00',
        'TaxChargeable': '1980.00', 'CJRSoverpaymentsNowDue': '55.00',
        'TaxPayableIncludingRestitutionTax': '2035.00',
        'LandOrLifeCredit': '2200.00', 'LandOrLifeCreditPayable': '220.00',
    }.items():
        assert ctr.findtext('.//ct:' + field, namespaces=NS) == expected


@pytest.mark.parametrize(('component', 'subtotal'), [
    (345, 430), (430, 440), (445, 470), (495, 500), (471, 526), (550, 560),
])
def test_stale_subtotals_fail_before_assessment(forms, component, subtotal):
    if component in (345, 430):
        forms['ct600'].update({155: 400, 165: 400, 315: 400, 329: False, 330: 2023, 335: 400, 340: 25})
    forms['ct600'].update({component: 100, subtotal: 0})
    with pytest.raises(BundleCreationError, match=f'box {subtotal} must equal 100.00'):
        prepare_ct600a(forms, today=AS_OF)


def test_other_coronavirus_overpayments_have_a_complete_subtotal(forms, test_config, schema):
    forms['ct600'][474] = 45
    ctr = render(forms, test_config, schema)
    assert ctr.findtext('.//ct:CJRSreceived', namespaces=NS) == '0.00'
    assert ctr.findtext(CALC + 'ct:CJRSoverpaymentsNowDue', namespaces=NS) == '45.00'
    assert ctr.findtext(CALC + 'ct:TaxPayableIncludingRestitutionTax', namespaces=NS) == '1945.00'
    forms['ct600'][472] = 10
    with pytest.raises(BundleCreationError, match='471'):
        prepare_ct600a(forms, today=AS_OF)


@pytest.mark.parametrize('box', [25, 50])
def test_check_repayments_before_reporting_account_total(forms, box):
    march = {'name': 'Alex Jones', 'repaid': 1000, 'date': '2022-03-31'}
    april = {'name': 'Alex Jones', 'repaid': 1000, 'date': '2022-04-01'}
    if box == 50:
        forms['ct600'].update({30: '2020-04-01', 35: '2021-03-31', 326: None, 329: None, 330: 2020})
        march['period_end'] = '2022-03-31'
        april['period_end'] = '2023-03-31'
        del forms['ct600a'][25]
    else:
        calendar_period(forms, 2021)
    forms['ct600a'][box] = [march, april]
    section = 'ReliefEarlierThan' if box == 25 else 'LoanLaterReliefNow'
    page, _ = prepare_ct600a(forms, today=date(2026, 3, 31))
    assert page[section]['Loan'] == [
        {'Name': 'Alex Jones', 'AmountRepaid': '2000.00', 'Date': '2022-04-01'}
    ]
    with pytest.raises(BundleCreationError, match='row 1.*2026-03-31'):
        prepare_ct600a(forms, today=AS_OF)
    forms['ct600a'][box] = [april]
    page, totals = prepare_ct600a(forms, today=AS_OF)
    assert page[section]['ReliefDue'] == '325.00'
    assert totals[480] == '325.00'


def test_group_by_account_not_input_order_and_keep_write_offs_separate(forms, test_config, schema):
    forms['ct600a'][10].append({'name': 'Other Director', 'amount': 100})
    forms['ct600a'][25] = [
        {'name': 'Alex Jones', 'repaid': 499.75, 'date': '2024-09-02'},
        {'name': 'Other Director', 'repaid': 100, 'date': '2024-11-01'},
        {'name': 'Alex Jones', 'repaid': 500.25, 'date': '2024-05-04'},
        {'name': 'Alex Jones', 'released': 100, 'date': '2024-10-01'},
        {'name': 'Alex Jones', 'released': 200, 'date': '2024-10-02'},
    ]
    ctr = render(forms, test_config, schema)
    early = ctr.find(PAGE + '/ct:ReliefEarlierThan', NS)
    assert early.xpath('ct:Loan/ct:AmountRepaid/text()', namespaces=NS) == ['1000.00', '100.00']
    assert early.xpath('ct:Loan[ct:AmountRepaid]/ct:Date/text()', namespaces=NS) == [
        '2024-09-02', '2024-11-01',
    ]
    assert early.xpath('ct:Loan/ct:AmountReleasedOrWrittenOff/text()', namespaces=NS) == [
        '100.00', '200.00',
    ]
    assert early.findtext('ct:TotalLoans', namespaces=NS) == '1400.00'


@pytest.mark.parametrize('with_loans', [False, True])
def test_no_profits_do_not_require_financial_year_placeholders(forms, test_config, schema, with_loans):
    main = forms['ct600']
    main.update({155: None, 165: None, 315: 0, 326: None, 329: None, 330: 2023,
                 335: 0, 340: 0, 345: 0, 440: None, 475: None, 495: 0})
    if with_loans:
        del forms['ct600a'][25]
    else:
        del forms['ct600a']
        main[525] = 0
    ctr = render(forms, test_config, schema)
    assert ctr.find('.//ct:FinancialYearOne', NS) is None
    assert ctr.findtext('.//ct:NetCorporationTaxChargeable', namespaces=NS) == '0.00'
    assert ctr.find(CALC + 'ct:CFCandBankLevyTotal', NS) is None
    if with_loans:
        assert ctr.findtext(CALC + 'ct:NetCorporationTaxLiability', namespaces=NS) == '0.00'
        assert ctr.findtext(CALC + 'ct:TaxPayable', namespaces=NS) == '675.00'
    else:
        assert ctr.find(CALC + 'ct:TaxChargeable', NS) is None


def test_plain_levy_total_has_matching_tax_chargeable(forms, test_config, schema):
    del forms['ct600a']
    forms['ct600'].update({495: 100, 525: 2000})
    ctr = render(forms, test_config, schema)
    assert ctr.findtext(CALC + 'ct:CFCandBankLevyTotal', namespaces=NS) == '100.00'
    assert ctr.findtext(CALC + 'ct:TaxChargeable', namespaces=NS) == '2000.00'


@pytest.mark.parametrize('with_loans', [False, True])
def test_active_fy_rows_calculate_tax_and_skip_zero_rows(forms, test_config, schema, with_loans):
    forms['ct600'].update({
        330: 2023, 335: 8000, 340: 19, 345: 1520,
        350: 2000, 355: 19, 360: None, 365: 0, 370: 0, 375: 0,
        380: 2024, 385: 0, 390: 19, 395: 0, 400: 0, 425: 0,
        430: None, 440: None,
    })
    if with_loans:
        del forms['ct600a'][25]
        forms['ct600'][475] = None
    else:
        del forms['ct600a']
        forms['ct600'][525] = 1900
    ctr = render(forms, test_config, schema)
    assert ctr.xpath('.//ct:Details/ct:Tax/text()', namespaces=NS) == ['1520.00', '380.00']
    assert ctr.find('.//ct:FinancialYearTwo', NS) is None
    assert ctr.findtext('ct:CompanyTaxCalculation/ct:CorporationTax', namespaces=NS) == '1900.00'
    assert ctr.findtext(CALC + 'ct:TaxChargeable', namespaces=NS) == (
        '2575.00' if with_loans else '1900.00'
    )


@pytest.mark.parametrize(('values', 'error'), [
    ({360: 0}, '360 must equal 380.00'), ({355: None}, '355'), ({355: 0}, '355'),
    ({330: None}, '330'), ({315: 8000}, '315'),
])
def test_active_fy_rows_cannot_understate_tax(forms, values, error):
    forms['ct600'].update({330: 2023, 335: 8000, 340: 19, 350: 2000, 355: 19})
    forms['ct600'].update(values)
    with pytest.raises(BundleCreationError, match=error):
        prepare_ct600a(forms, today=AS_OF)


@pytest.mark.parametrize('with_loans', [False, True])
@pytest.mark.parametrize('value', [0, 100])
def test_box_535_must_be_absent(forms, with_loans, value):
    if not with_loans:
        del forms['ct600a']
    forms['ct600'][535] = value
    with pytest.raises(BundleCreationError, match='535 must be blank'):
        InputBundle(b'', b'', forms, {}, {}).get_return(today=AS_OF)


def test_zero_apportionment_still_has_a_rated_row_in_a_required_year(forms, test_config, schema):
    forms['ct600'].update({
        30: '2024-03-31', 35: '2024-04-30', 155: 1, 165: 1, 315: 1,
        330: 2023, 335: 0, 340: 19, 345: 0, 350: 0, 355: 0, 360: 0,
        380: 2024, 385: 1, 390: 19, 395: None, 440: None, 475: None,
    })
    ctr = render(forms, test_config, schema)
    assert ctr.xpath('.//ct:Details/ct:Tax/text()', namespaces=NS) == ['0.00', '0.19']
    assert ctr.findtext('.//ct:NetCorporationTaxChargeable', namespaces=NS) == '0.19'


def test_reportable_row_limit_applies_after_grouping(forms):
    forms['ct600a'][25] = [
        {'name': 'Alex Jones', 'repaid': 1, 'date': '2024-04-03'} for _ in range(1000)
    ]
    page, _ = prepare_ct600a(forms, today=AS_OF)
    assert page['ReliefEarlierThan']['Loan'] == [
        {'Name': 'Alex Jones', 'AmountRepaid': '1000.00', 'Date': '2024-04-03'}
    ]
    forms['ct600a'][25] = [
        {'name': 'Alex Jones', 'released': 1, 'date': '2024-04-03'} for _ in range(1000)
    ]
    with pytest.raises(BundleCreationError, match='999 reportable rows'):
        prepare_ct600a(forms, today=AS_OF)


@pytest.mark.parametrize('with_loans', [False, True])
def test_calendar_2023_uses_actual_days_not_equal_shares(forms, test_config, schema, with_loans):
    main = forms['ct600']
    main.update({
        30: '2023-01-01', 35: '2023-12-31', 155: 365000, 165: 365000, 315: 365000,
        326: None, 329: None,
        330: 2022, 335: 182500, 340: 19, 380: 2023, 385: 182500, 390: 25,
        440: None, 475: 80300, 525: 80300,  # Consistent with the incorrect 50:50 split.
    })
    if with_loans:
        forms['ct600a'][25][0]['date'] = '2024-06-30'
    else:
        del forms['ct600a']
    with pytest.raises(BundleCreationError, match='90000.*90/365'):
        render(forms, test_config, schema)
    main.update({335: 80000, 350: 10000, 355: 19, 385: 275000, 475: 85850, 525: 85850})
    ctr = render(forms, test_config, schema)
    assert ctr.findtext(CALC + 'ct:TaxPayable', namespaces=NS) == '85850.00'
    assert ctr.xpath('.//ct:Details/ct:Tax/text()', namespaces=NS) == ['15200.00', '1900.00', '68750.00']


def test_leap_day_included_in_financial_year_share(forms):
    main = forms['ct600']
    main.update({30: '2024-01-01', 35: '2024-12-31', 155: 366, 165: 366, 315: 366,
                 330: 2023, 335: 91, 340: 19, 380: 2024, 385: 275, 390: 19,
                 440: None, 475: None})
    del forms['ct600a'][25]
    _, totals = prepare_ct600a(forms, today=AS_OF)
    assert totals[345] == '17.29'
    assert totals[395] == '52.25'
    main.update({335: 90, 385: 276})
    with pytest.raises(BundleCreationError, match='91/366'):
        prepare_ct600a(forms, today=AS_OF)


@pytest.mark.parametrize(('end', 'first', 'second'), [
    ('2024-04-01', 1, 0),  # Exactly half a pound rounds up in FY1.
    ('2024-04-30', 0, 1),
])
def test_required_zero_share_in_second_rate_row(forms, test_config, schema, end, first, second):
    forms['ct600'].update({
        30: '2024-03-31', 35: end, 155: 1, 165: 1, 315: 1,
        330: 2023, 335: None, 340: None, 350: first, 355: 19,
        380: 2024, 400: second, 405: 19, 440: None, 475: None,
    })
    ctr = render(forms, test_config, schema)
    assert ctr.xpath('.//ct:Details/ct:Profit/text()', namespaces=NS) == [f'{first}.00', f'{second}.00']
    assert ctr.findtext(CALC + 'ct:TaxPayable', namespaces=NS) == '0.19'


@pytest.mark.parametrize('count', [0, 3])
@pytest.mark.parametrize('profit_box', [335, 350, 365])
def test_nil_profit_preserves_associated_companies(forms, test_config, schema, count, profit_box):
    forms['ct600'].update({155: 0, 165: 0, 315: 0, 326: count, 330: 2023, 335: None, 340: None,
                           profit_box: 0, profit_box + 5: 19, 440: None, 475: None})
    ctr = render(forms, test_config, schema)
    assert ctr.findtext('.//ct:AssociatedCompanies/ct:ThisPeriod', namespaces=NS) == str(count)
    assert ctr.xpath('.//ct:FinancialYearOne/ct:Details/ct:Tax/text()', namespaces=NS) == ['0.00']


def test_associated_companies_cannot_be_dropped_without_a_rated_row(forms):
    forms['ct600'].update({155: 0, 165: 0, 315: 0, 326: 2, 330: 2023, 335: 0, 340: 0, 345: 0})
    with pytest.raises(BundleCreationError, match='330 requires a rated row'):
        prepare_ct600a(forms, today=AS_OF)


def test_same_name_accounts_keep_dates_and_round_separately(forms, test_config, schema):
    forms['ct600a'] = {
        5: False,
        10: [{'name': 'Alex Jones', 'account_id': 'cash', 'amount': 1001},
             {'name': 'Alex Jones', 'account_id': 'expenses', 'amount': 999}],
        25: [{'name': 'Alex Jones', 'account_id': 'cash', 'repaid': 250.55, 'date': '2024-08-08'},
             {'name': 'Alex Jones', 'account_id': 'expenses', 'repaid': 499.80, 'date': '2024-10-08'},
             {'name': 'Alex Jones', 'account_id': 'cash', 'repaid': 250.25, 'date': '2024-05-08'}],
    }
    ctr = render(forms, test_config, schema)
    section = ctr.find(PAGE + '/ct:ReliefEarlierThan', NS)
    assert section.xpath('ct:Loan/ct:Date/text()', namespaces=NS) == ['2024-08-08', '2024-10-08']
    assert section.xpath('ct:Loan/ct:AmountRepaid/text()', namespaces=NS) == ['500.00', '499.00']
    assert section.findtext('ct:TotalAmountRepaid', namespaces=NS) == '999.00'
    assert section.findtext('ct:ReliefDue', namespaces=NS) == '337.16'
    forms['ct600a'][50] = [{'name': 'Alex Jones', 'account_id': 'cash', 'repaid': 500.21,
                            'date': '2025-01-20', 'period_end': '2025-03-31'}]
    with pytest.raises(BundleCreationError, match='exceeds'):
        prepare_ct600a(forms, today=AS_OF)


@pytest.mark.parametrize(('first', 'second', 'payment'), [
    (None, None, None), ('one', None, 'one'), (None, 'two', 'two'),
    ('one', 'one', 'one'), ('one', 'two', None), ('one', 'two', 'unknown'),
])
def test_ambiguous_or_unmatched_accounts_are_rejected(forms, first, second, payment):
    loans = forms['ct600a'][10] = []
    for account in (first, second):
        loan = {'name': 'Alex Jones', 'amount': 1000}
        if account is not None:
            loan['account_id'] = account
        loans.append(loan)
    row = forms['ct600a'][25][0]
    row['repaid'] = 500
    if payment is not None:
        row['account_id'] = payment
    with pytest.raises(BundleCreationError, match='account_id'):
        prepare_ct600a(forms, today=AS_OF)


def test_both_relief_tables_debit_the_unrounded_balance(forms):
    forms['ct600a'][25][0]['repaid'] = 1000.75
    late = {'name': 'Alex Jones', 'repaid': 1000.75,
            'date': '2025-01-01', 'period_end': '2025-03-31'}
    forms['ct600a'][50] = [late]
    with pytest.raises(BundleCreationError, match='A50.*exceeds'):
        prepare_ct600a(forms, today=AS_OF)
    forms['ct600a'][10][0]['amount'] = 2000.75
    late['repaid'] = 1000.01
    with pytest.raises(BundleCreationError, match='A50.*exceeds'):
        prepare_ct600a(forms, today=AS_OF)
    late['repaid'] = 1000
    page, totals = prepare_ct600a(forms, today=AS_OF)
    assert page['LoansInformation']['TotalLoans'] == '2000.00'
    assert totals[480] == '0.00'


@pytest.mark.parametrize(('values', 'box'), [
    ({495: 100, 525: 1900}, 525),
    ({515: 2000, 525: 1}, 525),
    ({471: 50, 528: 1900}, 528),
    ({471: 80, 526: 80, 528: 1900}, 528),
    ({528: 1901}, 528),
    ({515: 2000, 520: 200}, 520),
])
def test_ordinary_ct600_rejects_stale_assessment(forms, values, box):
    del forms['ct600a']
    forms['ct600'].update(values)
    with pytest.raises(BundleCreationError, match=f'box {box}'):
        InputBundle(b'', b'', forms, {}, {}).get_return(today=AS_OF)


def test_ordinary_ct600_derives_missing_assessment_without_loan_boxes(forms, test_config, schema):
    del forms['ct600a']
    forms['ct600'].update({495: 100, 515: 300, 471: 50, 472: 10})
    ctr = render(forms, test_config, schema)
    assert ctr.findtext(CALC + 'ct:TaxChargeable', namespaces=NS) == '2000.00'
    assert ctr.findtext(CALC + 'ct:TaxPayable', namespaces=NS) == '1700.00'
    assert ctr.findtext(CALC + 'ct:TaxPayableIncludingRestitutionTax', namespaces=NS) == '1740.00'
    assert ctr.find(CALC + 'ct:LoansToParticipators', NS) is None
    assert ctr.find(CALC + 'ct:CT600AreliefDue', NS) is None


@pytest.mark.parametrize('with_loans', [True, False])
def test_positive_profits_cannot_bypass_financial_years(forms, test_config, schema, with_loans):
    main = forms['ct600']
    main.update({
        30: '2025-04-01', 35: '2026-03-31', 155: 365000, 165: 365000, 315: 365000,
        326: None, 329: None, 330: None, 335: None, 340: None, 440: 0, 475: 0,
    })
    if with_loans:
        del forms['ct600a'][25]
    else:
        del forms['ct600a']
    with pytest.raises(BundleCreationError, match='330'):
        render(forms, test_config, schema)
    main.update({330: 2025, 335: 365000, 340: 25, 440: None, 475: 91250})
    ctr = render(forms, test_config, schema)
    assert ctr.findtext(CALC + 'ct:TaxPayable', namespaces=NS) == (
        '91925.00' if with_loans else '91250.00'
    )


def test_a75_aggregates_pence_before_truncation_and_before_repayments(forms, test_config, schema):
    forms['ct600a'][10] = [
        {'name': 'Alex Jones', 'account_id': i, 'amount': amount}
        for i, amount in enumerate((100.66, 100.67, 100.67))
    ]
    forms['ct600a'][25][0].update(account_id=0, repaid=100.66)
    page = render(forms, test_config, schema).find(PAGE, NS)
    assert page.findtext('ct:LoansInformation/ct:TotalLoans', namespaces=NS) == '300.00'
    assert page.findtext('ct:TotalLoansOutstanding', namespaces=NS) == '302.00'
    assert page.findtext('ct:ReliefEarlierThan/ct:TotalAmountRepaid', namespaces=NS) == '100.00'
    forms['ct600a'][75] = 301
    with pytest.raises(BundleCreationError, match='A75'):
        prepare_ct600a(forms, today=AS_OF)
    forms['ct600a'][75] = 402
    assert prepare_ct600a(forms, today=AS_OF)[0]['TotalLoansOutstanding'] == '402.00'


@pytest.mark.parametrize('with_loans', [True, False])
@pytest.mark.parametrize('boxes', [{527: 0}, {527: 25}, {141: True}, {141: True, 527: 25}])
def test_unsupported_restitution_stops_generation(forms, with_loans, boxes):
    if not with_loans:
        del forms['ct600a']
    forms['ct600'].update(boxes)
    with pytest.raises(BundleCreationError, match='CT600K.*527'):
        InputBundle(b'', b'', forms, {}, {}).get_return(today=AS_OF)


@pytest.mark.parametrize(('year', 'company', 'rate', 'small'), [
    (2015, 0, 20, False),
    (2017, 6, 19, False),
    (2022, 2, 19, False),
    (2023, 2, 25, False),
    (2023, 0, 19, True),
    (2023, 1, 20, False),
    (2023, 5, 20, False),
    (2023, 6, 19, True),
    (2023, 11, 25, False),
])
def test_applicable_company_rates(forms, year, company, rate, small):
    forms['ct600'].update({
        4: company, 30: date(year, 4, 1), 35: date(year + 1, 3, 31),
        326: 0 if small else None, 329: small,
        330: year, 340: rate, 440: None, 475: rate * 100,
    })
    del forms['ct600a']
    _, totals = prepare_ct600a(forms, today=AS_OF)
    assert totals[525] == f'{rate * 100}.00'


@pytest.mark.parametrize('with_loan', [False, True])
@pytest.mark.parametrize(('profit', 'small'), [(10000, True), (2000000, False)])
def test_ordinary_company_cannot_use_policyholder_rate(forms, test_config, schema, with_loan, profit, small):
    set_profit(forms, profit)
    if not with_loan:
        del forms['ct600a']
    forms['ct600'].update({4: 0, 329: small, 340: 20, 440: profit // 5, 475: profit // 5})
    with pytest.raises(BundleCreationError, match='340.*20%.*company type 0'):
        render(forms, test_config, schema)


@pytest.mark.parametrize(('company', 'rate'), [
    (0, 0.19), (0, 19), (0, 30), (1, 25), (2, 19), (6, 20), (11, 19),
])
def test_invalid_rates_fail_even_if_tax_arithmetic_matches(forms, company, rate):
    forms['ct600'].update({4: company, 326: None, 329: None, 340: rate,
                           440: rate * 100, 475: rate * 100})
    with pytest.raises(BundleCreationError, match='340.*FY 2023'):
        prepare_ct600a(forms, today=AS_OF)


def test_rate_checked_in_each_financial_year_and_row(forms):
    calendar_period(forms, 2022)
    forms['ct600a'].update({20: 662.50, 25: None})
    forms['ct600'].update({385: 7000, 400: 534, 405: 25, 440: None, 475: None})
    with pytest.raises(BundleCreationError, match='405.*FY 2022'):
        prepare_ct600a(forms, today=AS_OF)


@pytest.mark.parametrize(('fields', 'error'), [
    ({326: None}, '329 requires'),
    ({326: 0, 327: 0, 328: 0}, '326 cannot'),
    ({326: None, 327: 1}, '327 and 328'),
    ({326: None, 328: 0}, '327 and 328'),
    ({326: -1}, '326 must'),
    ({326: 1.5}, '326 must'),
    ({326: True}, '326 must'),
    ({4: 2, 340: 25}, '329 is not available'),
    ({30: '2022-04-01', 35: '2023-03-31', 330: 2022}, '326.*329'),
])
def test_associated_company_constraints(forms, fields, error):
    del forms['ct600a']
    forms['ct600'].update(fields)
    with pytest.raises(BundleCreationError, match=error):
        prepare_ct600a(forms, today=AS_OF)


def test_paired_counts_preserve_zero_in_first_year(forms, test_config, schema):
    calendar_period(forms, 2023)
    del forms['ct600a'][25]
    forms['ct600'].update({326: None, 327: 0, 328: 1})
    ctr = render(forms, test_config, schema)
    counts = ctr.find('.//ct:AssociatedCompaniesFinancialYears', NS)
    assert counts.findtext('ct:FirstYear', namespaces=NS) == '0'
    assert counts.findtext('ct:SecondYear', namespaces=NS) == '1'


@pytest.mark.parametrize('relief', [25000, 25000.01])
def test_marginal_relief_must_be_less_than_gross_tax(forms, relief):
    set_profit(forms, 100000)
    forms['ct600'].update({340: 25, 435: relief, 440: 0, 475: 0})
    with pytest.raises(BundleCreationError, match='435 must be less than box 430'):
        prepare_ct600a(forms, today=AS_OF)


def test_marginal_relief_requires_entitlement_indicator(forms):
    forms['ct600'].update({329: False, 340: 25, 435: 100, 440: 2400, 475: 2400})
    with pytest.raises(BundleCreationError, match='435 requires box 329'):
        prepare_ct600a(forms, today=AS_OF)


@pytest.mark.parametrize('with_loans', [False, True])
def test_marginal_relief_cannot_also_use_the_small_profits_rate(forms, test_config, schema, with_loans):
    if not with_loans:
        del forms['ct600a']
    main = forms['ct600']
    main.update({145: 100000, 155: 100000, 165: 100000, 235: 100000, 300: 100000,
                 315: 100000, 335: 100000, 340: 19, 435: 2250, 440: 16750, 475: 16750})
    with pytest.raises(BundleCreationError, match='340.*25%'):
        render(forms, test_config, schema)
    main.update({340: 25, 440: None, 475: 22750})
    ctr = render(forms, test_config, schema)
    assert ctr.findtext('ct:CompanyTaxCalculation/ct:CorporationTax', namespaces=NS) == '25000.00'
    assert ctr.findtext(CALC + 'ct:TaxPayable', namespaces=NS) == '22750.00'


def test_relief_preserves_pre_april_2023_main_rate(forms, test_config, schema):
    del forms['ct600a']
    forms['ct600'].update({
        30: '2023-01-01', 35: '2023-12-31', 145: 100000, 155: 100000, 165: 100000,
        235: 100000, 300: 100000, 315: 100000, 330: 2022, 335: 24658, 340: 19,
        380: 2023, 385: 75342, 390: 25, 435: 1687.49, 440: None, 475: 21833.03,
    })
    ctr = render(forms, test_config, schema)
    assert ctr.xpath('.//ct:Details/ct:Tax/text()', namespaces=NS) == ['4685.02', '18835.50']
    assert ctr.findtext(CALC + 'ct:TaxPayable', namespaces=NS) == '21833.03'
    forms['ct600'][390] = 19
    with pytest.raises(BundleCreationError, match='390.*25%'):
        render(forms, test_config, schema)


@pytest.fixture
def nil_forms(forms):
    forms['ct600'].update({
        145: 0, 155: 0, 165: 0, 235: 0, 300: 0, 315: 0, 326: None, 329: None,
        330: None, 335: None, 340: None, 440: None, 475: None,
    })
    del forms['ct600a'][25]
    return forms


@pytest.mark.parametrize('with_loans', [False, True])
@pytest.mark.parametrize('zero_row', [False, True])
def test_nil_return_cannot_reuse_stale_gross_tax(nil_forms, test_config, schema, with_loans, zero_row):
    if not with_loans:
        del nil_forms['ct600a']
    main = nil_forms['ct600']
    if zero_row:
        main.update({330: 2023, 335: 0, 340: 0, 345: 0})
    main.update({430: 1900, 440: 1900, 475: 1900})
    with pytest.raises(BundleCreationError, match='430 must equal 0.00'):
        render(nil_forms, test_config, schema)
    main.update({430: None, 440: None, 475: None})
    ctr = render(nil_forms, test_config, schema)
    assert ctr.findtext('.//ct:NetCorporationTaxChargeable', namespaces=NS) == '0.00'
    assert ctr.findtext(CALC + 'ct:TaxPayable', namespaces=NS) == ('675.00' if with_loans else '0.00')


@pytest.mark.parametrize('with_loans', [False, True])
@pytest.mark.parametrize('fields', [
    {135: True}, {320: 0}, {320: 10000}, {505: 0}, {585: 100}, {590: 100},
    {4: 5, 320: 10000, 340: 30, 440: 3000, 475: 3000},
    {4: 5, 340: 30, 440: 3000, 475: 3000},
])
def test_unsupported_ring_fence_fields_rejected(forms, test_config, schema, with_loans, fields):
    if not with_loans:
        del forms['ct600a']
    forms['ct600'].update(fields)
    with pytest.raises(BundleCreationError, match='CT600I'):
        render(forms, test_config, schema)


def test_no_ring_fence_supplement_can_be_silently_discarded(forms):
    forms['ct600i'] = {'I70': 100}
    with pytest.raises(BundleCreationError, match='CT600I'):
        prepare_ct600a(forms, today=AS_OF)


@pytest.mark.parametrize(('year', 'second'), [(2023, 0), (2024, 1), (2025, 1)])
def test_split_counts_require_a_change_in_limits_and_counts(forms, year, second):
    calendar_period(forms, year, first_profit=2486 if year == 2024 else 2466)
    del forms['ct600a']
    forms['ct600'].update({326: None, 327: 0, 328: second})
    with pytest.raises(BundleCreationError, match='327 and 328 require different counts'):
        prepare_ct600a(forms, today=AS_OF)


def test_split_counts_require_two_financial_years(forms):
    forms['ct600'].update({326: None, 327: 0, 328: 1})
    with pytest.raises(BundleCreationError, match='327 and 328'):
        prepare_ct600a(forms, today=AS_OF)


@pytest.mark.parametrize('flag', [630, 631])
def test_quarterly_payer_must_use_period_count_even_across_transition(forms, test_config, schema, flag):
    calendar_period(forms, 2023)
    del forms['ct600a']
    main = forms['ct600']
    main.update({flag: True, 329: None, 326: None, 390: 25, 440: None, 475: 2352.04})
    with pytest.raises(BundleCreationError, match='326'):
        render(forms, test_config, schema)
    main.update({327: 0, 328: 1})
    with pytest.raises(BundleCreationError, match='326'):
        render(forms, test_config, schema)
    main.update({327: None, 328: None, 326: 0})
    ctr = render(forms, test_config, schema)
    assert ctr.findtext('.//ct:AssociatedCompanies/ct:ThisPeriod', namespaces=NS) == '0'
    main[625] = 1
    with pytest.raises(BundleCreationError, match='625'):
        render(forms, test_config, schema)


@pytest.mark.parametrize('flag', [630, 631])
def test_quarterly_payer_count_before_april_2023(forms, test_config, schema, flag):
    del forms['ct600a']
    main = forms['ct600']
    main.update({30: '2022-04-01', 35: '2023-03-31', flag: True, 326: None, 329: None, 330: 2022})
    for count in (None, 0, -1, False):
        main[625] = count
        with pytest.raises(BundleCreationError, match='625'):
            render(forms, test_config, schema)
    main[625] = 1
    ctr = render(forms, test_config, schema)
    assert ctr.findtext('.//ct:NumberOf51groupCompanies', namespaces=NS) == '1'


@pytest.mark.parametrize('fields', [{630: True, 631: True}, {630: 'false'}, {631: 1}])
def test_invalid_quarterly_indicators(forms, fields):
    forms['ct600'].update(fields)
    with pytest.raises(BundleCreationError, match='630|631'):
        prepare_ct600a(forms, today=AS_OF)


@pytest.mark.parametrize('with_loans', [False, True])
@pytest.mark.parametrize(('fields', 'error'), [
    ({4: None}, 'box 4'), ({4: False}, 'box 4'), ({4: 12}, 'box 4'), ({4: -1}, 'box 4'),
    ({30: None}, 'box 30'), ({35: None}, 'box 35'), ({30: '2023-4-1'}, 'box 30'),
    ({30: '2015-03-31', 35: '2016-03-30'}, '1 April 2015'),
    ({30: '2024-04-01', 35: '2024-03-31'}, 'at most 12 months'),
    ({30: '2023-04-01', 35: '2024-04-01'}, 'at most 12 months'),
    ({30: AS_OF, 35: AS_OF}, 'before today'),
    ({30: '2026-01-01', 35: '2026-12-31'}, 'future'),
])
def test_nil_return_does_not_bypass_header_checks(nil_forms, with_loans, fields, error):
    if not with_loans:
        del nil_forms['ct600a']
    nil_forms['ct600'].update(fields)
    with pytest.raises(BundleCreationError, match=error):
        InputBundle(b'', b'', nil_forms, {}, {}).get_return(today=AS_OF)


def test_liquidation_allows_a_future_end_but_not_a_future_start(nil_forms, test_config, schema):
    del nil_forms['ct600a']
    nil_forms['ct600'].update({4: 3, 30: '2026-01-01', 35: '2026-12-31'})
    ctr = render(nil_forms, test_config, schema)
    assert ctr.findtext('.//ct:PeriodCovered/ct:To', namespaces=NS) == '2026-12-31'
    nil_forms['ct600'][30] = '2026-12-02'
    with pytest.raises(BundleCreationError, match='before today'):
        render(nil_forms, test_config, schema)


def set_profit(forms, amount):
    main = forms['ct600']
    main.update({box: amount for box in (145, 155, 165, 235, 300, 315, 335)})
    main.update({440: None, 475: None})


@pytest.mark.parametrize('loan', [False, True])
def test_small_profits_rate_is_not_a_free_election(forms, test_config, schema, loan):
    set_profit(forms, 2000000)
    main = forms['ct600']
    if loan:
        del forms['ct600a'][25]
    else:
        del forms['ct600a']
    main.update({440: 380000, 475: 380000, 630: True})
    with pytest.raises(BundleCreationError, match='340.*19.*25%'):
        render(forms, test_config, schema)
    main.update({329: False, 340: 25, 440: 500000, 475: 500000})
    ctr = render(forms, test_config, schema)
    assert ctr.findtext(CALC + 'ct:TaxPayable', namespaces=NS) == (
        '500675.00' if loan else '500000.00'
    )


@pytest.mark.parametrize(('profit', 'associates', 'distributions', 'end'), [
    (50000, 0, 0, '2026-03-31'),
    (25000, 1, 0, '2026-03-31'),
    (20000, 1, 5000, '2026-03-31'),
    (24931, 0, 0, '2025-09-29'),  # 182 days out of 365.
])
def test_adjusted_small_profit_limit(forms, profit, associates, distributions, end):
    del forms['ct600a'][25]
    main = forms['ct600']
    main.update({30: '2025-04-01', 35: end, 330: 2025, 326: associates, 620: distributions})
    set_profit(forms, profit)
    _, totals = prepare_ct600a(forms, today=AS_OF)
    assert totals[430] == f'{profit * 19 / 100:.2f}'
    set_profit(forms, profit + 1)
    with pytest.raises(BundleCreationError, match='340.*19'):
        prepare_ct600a(forms, today=AS_OF)


@pytest.mark.parametrize('loan', [True, False])
@pytest.mark.parametrize('claimed', [None, 0, 0.01, 2249.99, 2250.01, 24999.99])
def test_marginal_relief_must_equal_amount_due(forms, loan, claimed):
    set_profit(forms, 100000)
    if not loan:
        del forms['ct600a']
    net = round(25000 - (claimed or 0), 2)
    forms['ct600'].update({340: 25, 435: claimed, 440: net, 475: net})
    with pytest.raises(BundleCreationError, match='435.*2250.00'):
        prepare_ct600a(forms, today=AS_OF)


@pytest.mark.parametrize(('profit', 'associates', 'distributions', 'due'), [
    (50000, 0, 0, 0), (250000, 0, 0, 0), (250001, 0, 0, 0),
    (100000, 1, 0, 375), (80000, 0, 20000, 1800), (80000, 1, 20000, 300),
])
def test_marginal_relief_uses_augmented_profits_and_associates(forms, profit, associates,
                                                            distributions, due):
    set_profit(forms, profit)
    main = forms['ct600']
    rate = 19 if profit == 50000 else 25
    main.update({340: rate, 435: due, 326: associates, 620: distributions})
    _, totals = prepare_ct600a(forms, today=AS_OF)
    assert totals[440] == f'{profit * rate / 100 - due:.2f}'
    main[435] = due + 0.01
    with pytest.raises(BundleCreationError, match='435.*must equal'):
        prepare_ct600a(forms, today=AS_OF)


def test_short_period_relief_rounded_once(forms):
    set_profit(forms, 54293)
    del forms['ct600a'][25]
    main = forms['ct600']
    main.update({30: '2025-04-06', 35: '2026-03-31', 330: 2025, 340: 25, 435: 2884.24})
    _, totals = prepare_ct600a(forms, today=AS_OF)
    assert totals[440] == '10689.01'
    main[435] = 2884.25
    with pytest.raises(BundleCreationError, match='435.*2884.24'):
        prepare_ct600a(forms, today=AS_OF)


@pytest.mark.parametrize('loan', [False, True])
def test_taxable_profits_cannot_disappear_after_box_300(nil_forms, loan):
    if not loan:
        del nil_forms['ct600a']
    nil_forms['ct600'].update({145: 365000, 155: 365000, 165: 365000, 235: 365000, 300: 365000})
    with pytest.raises(BundleCreationError, match='315 must equal 365000'):
        prepare_ct600a(nil_forms, today=AS_OF)


def test_taxable_profits_reconcile_reliefs_and_donations(forms, test_config, schema):
    main = forms['ct600']
    main.update({155: 13000, 165: 13000, 235: 13000, 245: 1500, 255: 500, 295: 2000,
                 300: 11000, 305: 1000})
    ctr = render(forms, test_config, schema)
    assert ctr.findtext('.//ct:ChargeableProfits', namespaces=NS) == '10000.00'
    for box in (295, 300, 315):
        expected = main[box]
        main[box] = 0
        with pytest.raises(BundleCreationError, match='295|300|315'):
            prepare_ct600a(forms, today=AS_OF)
        main[box] = expected


@pytest.mark.parametrize('box', [96, 100, 105, 110, 115, 120, 125, 130, 140, 142, 143, 144])
def test_unsupported_supplement_indicators_stop_generation(forms, box):
    forms['ct600'][box] = True
    with pytest.raises(BundleCreationError, match=f'CT600[A-Z].*{box}'):
        InputBundle(b'', b'', forms, {}, {}).get_return(today=AS_OF)


@pytest.mark.parametrize('box', [65, 200, 310, 312, 490, 497, 530, 540, 541, 663, 665,
                                 856, 857, 858, 875, 880, 885, 886])
def test_unrepresentable_supplement_amount_rejected_even_without_indicator(forms, box):
    forms['ct600'][box] = 2000
    with pytest.raises(BundleCreationError, match=f'CT600[A-Z].*{box}'):
        InputBundle(b'', b'', forms, {}, {}).get_return(today=AS_OF)


def test_unknown_credit_or_supplement_must_not_disappear(forms, test_config, schema):
    forms['ct600p'] = {'P190': 2000}
    with pytest.raises(BundleCreationError, match='CT600P'):
        render(forms, test_config, schema)
    del forms['ct600p']
    forms['ct600'][9999] = 2000
    with pytest.raises(BundleCreationError, match='9999'):
        render(forms, test_config, schema)


def test_export_response_is_transmitted(forms, test_config, schema):
    forms['ct600'][617] = True
    ctr = render(forms, test_config, schema)
    assert ctr.findtext('.//ct:ExporterInformation/ct:ServicesExported', namespaces=NS) == 'yes'
    forms['ct600'][618] = True
    with pytest.raises(BundleCreationError, match='618'):
        render(forms, test_config, schema)


def test_allowances_and_charges_are_not_discarded_or_interchanged(forms, test_config, schema):
    main = forms['ct600']
    del forms['ct600a']
    main.update({30: '2022-04-01', 35: '2023-03-31', 326: None, 329: None, 330: 2022,
                 690: 200, 691: 50, 692: 10, 693: 40, 694: 12,
                 741: 20, 742: 11, 743: 25, 744: 15, 772: 80, 773: 90})
    ctr = render(forms, test_config, schema)
    assert ctr.xpath('.//ct:MachineryAndPlantSuperDeduction/ct:CapitalAllowances/text()',
                     namespaces=NS) == ['50.00', '20.00']
    assert ctr.xpath('.//ct:MachineryAndPlantSpecialRateAllowance/ct:BalancingCharges/text()',
                     namespaces=NS) == ['12.00', '15.00']
    assert ctr.findtext('.//ct:QualifyingExpenditure/ct:MachineryAndPlantSuperDeduction',
                        namespaces=NS) == '80.00'
    del main[773]
    with pytest.raises(BundleCreationError, match='773'):
        render(forms, test_config, schema)


def test_unsupported_page_flags_may_be_unticked(forms, test_config, schema):
    forms['ct600'].update({8: False, 65: False, 96: False, 142: False})
    ctr = render(forms, test_config, schema)
    assert ctr.xpath('count(.//ct:SupplementaryPages/*)', namespaces=NS) == 1
    assert ctr.findtext('.//ct:SupplementaryPages/ct:CT600A', namespaces=NS) == 'yes'


def test_omitted_profit_subtotals_cannot_hide_income(forms, test_config, schema):
    main = forms['ct600']
    main.update({155: 10100.99, 160: 100, 165: None, 170: 100.45, 210: 1000,
                 215: 200, 245: 400, 305: 500, 315: 0})
    with pytest.raises(BundleCreationError, match='315 must equal 10000'):
        render(forms, test_config, schema)
    main[315] = None
    ctr = render(forms, test_config, schema)
    for name, value in [('NetProfits', 10000), ('NetChargeableGains', 800),
                        ('ProfitsBeforeOtherDeductions', 10900), ('DeductionsAndReliefs/ct:Total', 400),
                        ('ProfitsBeforeDonationsAndGroupRelief', 10500), ('ChargeableProfits', 10000)]:
        assert ctr.findtext('.//ct:' + name, namespaces=NS) == f'{value}.00'
    assert ctr.findtext(CALC + 'ct:TaxPayable', namespaces=NS) == '1900.00'


@pytest.mark.parametrize('loan', [False, True])
def test_unsupported_deduction_cannot_wipe_out_tax(nil_forms, test_config, schema, loan):
    if not loan:
        del nil_forms['ct600a']
    main = nil_forms['ct600']
    main.update({145: 365000, 155: 365000, 165: 365000, 235: 365000, 295: 365000})
    with pytest.raises(BundleCreationError, match='295 must equal 0'):
        render(nil_forms, test_config, schema)
    main.update({295: 0, 300: 365000, 315: 365000, 330: 2023, 335: 365000, 340: 25, 475: 91250})
    ctr = render(nil_forms, test_config, schema)
    assert ctr.findtext(CALC + 'ct:TaxPayable', namespaces=NS) == (
        '91925.00' if loan else '91250.00'
    )


@pytest.mark.parametrize('box', [165, 220, 235, 295, 300, 315])
def test_subtotal_without_components_cannot_create_income_or_deductions(nil_forms, box):
    nil_forms['ct600'][box] = 1
    with pytest.raises(BundleCreationError, match=f'box {box} must equal 0'):
        prepare_ct600a(nil_forms, today=AS_OF)


@pytest.mark.parametrize('box', [225, 230])
def test_carried_losses_cannot_consume_trading_profits(forms, box):
    forms['ct600'].update({box: 10000, 315: 0, 335: 0, 440: 0, 475: 0})
    with pytest.raises(BundleCreationError, match=f'box {box}.*non-trading'):
        prepare_ct600a(forms, today=AS_OF)


def test_loss_claims_share_net_non_trading_profits(forms, test_config, schema):
    main = forms['ct600']
    main.update({170: 100, 180: 500, 190: 100, 210: 500, 215: 200, 225: 600, 230: 400})
    ctr = render(forms, test_config, schema)
    assert ctr.findtext('.//ct:ProfitsBeforeOtherDeductions', namespaces=NS) == '10000.00'
    # Keep taxable profits at £10,000 even if an unsupported £1 is used.
    main.update({155: 10001, 165: 10001, 230: 401})
    with pytest.raises(BundleCreationError, match='box 230.*£400'):
        render(forms, test_config, schema)
    main.update({225: 601, 230: 400})
    with pytest.raises(BundleCreationError, match='box 225.*£600'):
        render(forms, test_config, schema)


@pytest.mark.parametrize(('fields', 'message'), [
    ({275: 100}, '275.*780'),
    ({275: 100, 780: 99, 280: False}, '275.*780'),
    ({280: True}, '280.*275'),
    ({275: 100, 280: 'false'}, '280 must be true or false'),
])
def test_trading_loss_needs_an_arising_loss_or_genuine_carry_back(forms, fields, message):
    gross = 10000 + fields.get(275, 0)
    forms['ct600'].update({155: gross, 165: gross})
    forms['ct600'].update(fields)
    with pytest.raises(BundleCreationError, match=message):
        prepare_ct600a(forms, today=AS_OF)


@pytest.mark.parametrize('carry_back', [False, True])
def test_trading_loss_at_limit_or_carried_back(forms, test_config, schema, carry_back):
    forms['ct600'].update({155: 11000, 165: 11000, 275: 1000, 280: carry_back,
                           780: 200 if carry_back else 1000})
    ctr = render(forms, test_config, schema)
    assert ctr.findtext('.//ct:TradingLossesCarriedBack', namespaces=NS) == ('yes' if carry_back else None)
    assert ctr.findtext('.//ct:DeductionsAndReliefs/ct:Total', namespaces=NS) == '1000.00'
    assert ctr.findtext('.//ct:ChargeableProfits', namespaces=NS) == '10000.00'


@pytest.fixture
def mixed_years(forms):
    main = forms['ct600']
    set_profit(forms, 33400)
    # 122 days in each FY. Annualised augmented profits are £50,100 in
    # the 366-day FY and under £50,000 in the 365-day FY.
    main.update({30: '2023-12-01', 35: '2024-07-31', 335: 16700, 340: 25,
                 380: 2024, 385: 16700, 390: 19, 435: 999.50, 475: 6348.50})
    return forms


@pytest.mark.parametrize('loan', [False, True])
def test_marginal_relief_in_only_one_of_two_financial_years(mixed_years, test_config, schema, loan):
    if not loan:
        del mixed_years['ct600a']
    ctr = render(mixed_years, test_config, schema)
    assert ctr.xpath('.//ct:Details/ct:Tax/text()', namespaces=NS) == ['4175.00', '3173.00']
    assert ctr.findtext(CALC + 'ct:TaxPayable', namespaces=NS) == '6348.50'


def test_relief_does_not_force_other_year_to_main_rate(mixed_years, test_config, schema):
    main = mixed_years['ct600']
    main.update({390: 25, 475: 7350.50})
    with pytest.raises(BundleCreationError, match='390.*19%'):
        render(mixed_years, test_config, schema)
    main.update({340: 19, 390: 19, 475: None})
    with pytest.raises(BundleCreationError, match='340.*25%'):
        render(mixed_years, test_config, schema)


@pytest.mark.parametrize('box', [5, 6, 7, 8, 325, 586])
def test_northern_ireland_fields_unavailable(forms, box):
    forms['ct600'][box] = True if box < 10 else 0
    with pytest.raises(BundleCreationError, match=f'box {box}.*Northern Ireland'):
        InputBundle(b'', b'', forms, {}, {}).get_return(today=AS_OF)


def test_ni_activity_cannot_be_enabled_by_claiming_sme_status(forms):
    forms['ct600'].update({5: True, 6: True})
    with pytest.raises(BundleCreationError, match='Northern Ireland'):
        InputBundle(b'', b'', forms, {}, {}).get_return(today=AS_OF)


@pytest.mark.parametrize(('opening', 'boxes'), [
    (date(2016, 11, 23), (713, 714, 737, 738)),
    (date(2018, 10, 29), (711, 736, 771)),
    (date(2021, 4, 1), (691, 692, 693, 694, 726, 727, 741, 742, 743, 744, 751, 752, 772, 773)),
])
def test_capital_allowance_opening_dates_use_the_period_end(nil_forms, test_config, schema, opening, boxes):
    del nil_forms['ct600a']
    main = nil_forms['ct600']
    main.update({30: opening - timedelta(days=31), 35: opening - timedelta(days=1)})
    for box in boxes:
        main[box] = 0
        # Supply the linked expenditure so a missing 772/773 cannot mask
        # the date check on an otherwise complete allowance claim.
        required = {691: 772, 741: 772, 693: 773, 743: 773}.get(box)
        if required:
            main[required] = 100
        with pytest.raises(BundleCreationError, match=f'box {box}.*{opening}'):
            prepare_ct600a(nil_forms, today=AS_OF)
        del main[box]
        if required:
            del main[required]
    main[35] = opening
    main.update({box: box for box in boxes})
    ctr = render(nil_forms, test_config, schema)
    amounts = ctr.xpath('ct:AllowancesAndCharges//text() | ct:NotIncluded//text() | '
                        'ct:QualifyingExpenditure//text()', namespaces=NS)
    assert sorted(amounts) == sorted(f'{box}.00' for box in boxes)


@pytest.mark.parametrize(('closing', 'boxes'), [
    (date(2017, 4, 1), (715, 720, 740, 745)),
    (date(2020, 4, 1), (765,)),
    (date(2023, 4, 1), (691, 741, 772)),
    (date(2024, 4, 1), (721, 722, 746, 747)),
    (date(2025, 4, 1), (714, 723, 724, 727, 738, 748, 749, 752)),
    (date(2026, 4, 1), (713, 726, 737, 751)),
])
def test_capital_allowance_closing_dates_use_the_period_start(nil_forms, test_config, schema, closing, boxes):
    del nil_forms['ct600a']
    main = nil_forms['ct600']
    main.update({30: closing, 35: closing + timedelta(days=31)})
    for box in boxes:
        main[box] = 10
        with pytest.raises(BundleCreationError, match=f'box {box}.*{closing}'):
            prepare_ct600a(nil_forms, today=AS_OF)
        del main[box]
    main[30] = closing - timedelta(days=1)
    main.update({box: box for box in boxes})
    ctr = render(nil_forms, test_config, schema)
    if closing.year == 2026:
        assert ctr.xpath('.//ct:ElectricChargePoints/ct:CapitalAllowances/text()', namespaces=NS) == [
            '713.00', '737.00',
        ]
    amounts = ctr.xpath('ct:AllowancesAndCharges//text() | ct:NotIncluded//text() | '
                        'ct:QualifyingExpenditure//text()', namespaces=NS)
    assert sorted(amounts) == sorted(f'{box}.00' for box in boxes)


@pytest.mark.parametrize('loan', [False, True])
def test_policyholder_only_is_taxed_but_cannot_earn_relief(forms, test_config, schema, loan):
    if not loan:
        del forms['ct600a']
    set_profit(forms, 100000)
    main = forms['ct600']
    main.update({4: 5, 340: 20, 435: 2250, 440: 17750, 475: 17750})
    with pytest.raises(BundleCreationError, match='435.*£0[.]00'):
        render(forms, test_config, schema)
    main.update({435: None, 440: 20000, 475: 20000})
    ctr = render(forms, test_config, schema)
    assert ctr.find('.//ct:MarginalReliefForRingFenceTrades', NS) is None
    assert ctr.findtext(CALC + 'ct:TaxPayable', namespaces=NS) == '20000.00'


@pytest.mark.parametrize(('profit', 'rate', 'distribution', 'relief', 'net'), [
    (40000, 19, 10000, None, '27600.00'),
    (80000, 25, 20000, 1800, '38200.00'),
    (100000, 25, 0, 2250, '42750.00'),
])
def test_insurer_uses_shareholder_profits_for_both_limits_and_relief(
    forms, test_config, schema, profit, rate, distribution, relief, net
):
    set_profit(forms, 100000 + profit)
    forms['ct600'].update({4: 5, 335: profit, 340: rate, 350: 100000, 355: 20,
                           435: relief, 620: distribution})
    ctr = render(forms, test_config, schema)
    assert ctr.findtext(CALC + 'ct:TaxPayable', namespaces=NS) == net
    assert ctr.findtext('.//ct:ChargeableProfits', namespaces=NS) == f'{100000 + profit}.00'


def test_insurance_relief_uses_all_policyholder_rows_in_both_years(forms, test_config, schema):
    del forms['ct600a']
    set_profit(forms, 365000)
    # 182 days then 183. Of £365,000 only the £100,000 shareholder
    # share is included in the annual marginal relief computation.
    forms['ct600'].update({
        4: 5, 30: '2024-10-01', 35: '2025-09-30',
        330: 2024, 335: 132137, 340: 20, 350: 49863, 355: 25,
        380: 2025, 385: 50137, 390: 25, 400: 80000, 405: 20, 415: 52863, 420: 20,
        435: 2250, 475: 75750,
    })
    ctr = render(forms, test_config, schema)
    assert ctr.findtext('.//ct:CorporationTax', namespaces=NS) == '78000.00'
    assert ctr.findtext(CALC + 'ct:TaxPayable', namespaces=NS) == '75750.00'


@pytest.mark.parametrize('arising', [None, 0, 364999])
def test_current_deficit_cannot_exceed_box_795(nil_forms, test_config, schema, arising):
    nil_forms['ct600'].update({145: 365000, 155: 365000, 165: 365000, 235: 365000,
                               260: 365000, 295: 365000, 795: arising})
    with pytest.raises(BundleCreationError, match='260.*795'):
        render(nil_forms, test_config, schema)
    nil_forms['ct600'].update({260: None, 295: None, 300: 365000, 315: 365000,
                               330: 2023, 335: 365000, 340: 25})
    ctr = render(nil_forms, test_config, schema)
    assert ctr.findtext(CALC + 'ct:NetCorporationTaxLiability', namespaces=NS) == '91250.00'
    assert ctr.findtext(CALC + 'ct:TaxPayable', namespaces=NS) == '91925.00'


@pytest.mark.parametrize('claim', [0, 500, 1000])
def test_current_and_brought_forward_deficits_are_distinct(forms, test_config, schema, claim):
    forms['ct600'].update({155: 12000, 165: 12000, 260: claim, 263: 2000 - claim, 795: 1000})
    ctr = render(forms, test_config, schema)
    assert ctr.findtext('.//ct:DeductionsAndReliefs/ct:Total', namespaces=NS) == '2000.00'
    assert ctr.findtext('.//ct:ChargeableProfits', namespaces=NS) == '10000.00'


@pytest.mark.parametrize('fields', [{691: 130, 772: 100}, {741: 130, 772: 100}, {772: 100}])
def test_super_deduction_expenditure_after_expiry(forms, fields):
    forms['ct600'].update(fields)
    with pytest.raises(BundleCreationError, match='2023-04-01'):
        prepare_ct600a(forms, today=AS_OF)


def test_post_expiry_disposals_and_special_rate_allowances_remain_reportable(forms, test_config, schema):
    forms['ct600'].update({692: 50, 742: 25, 693: 100, 743: 75, 773: 350})
    ctr = render(forms, test_config, schema)
    assert ctr.xpath('.//ct:MachineryAndPlantSuperDeduction/ct:BalancingCharges/text()',
                     namespaces=NS) == ['50.00', '25.00']
    assert ctr.xpath('.//ct:MachineryAndPlantSpecialRateAllowance/ct:CapitalAllowances/text()',
                     namespaces=NS) == ['100.00', '75.00']


@pytest.mark.parametrize('loan', [False, True])
def test_insurance_ordinary_profits_cannot_be_shifted_into_lower_rate_year(forms, test_config, schema, loan):
    if loan:
        forms['ct600a'][25][0]['date'] = '2024-05-01'
    else:
        del forms['ct600a']
    set_profit(forms, 365000)
    main = forms['ct600']
    # The overall £182k / £183k split is correct in both returns. Moving
    # £54,900 out of the 25% year must not save £3,294 of tax.
    main.update({
        4: 5, 30: '2022-10-01', 35: '2023-09-30',
        330: 2022, 335: 109500, 340: 19, 350: 72500, 355: 20,
        380: 2023, 385: 183000, 390: 20, 435: 1051.50, 440: 70853.50, 475: 70853.50,
    })
    with pytest.raises(BundleCreationError, match='54600.*ordinary profits'):
        render(forms, test_config, schema)
    main.update({335: 54600, 350: 127400, 385: 128100, 400: 54900, 405: 25,
                 440: 74147.50, 475: 74147.50})
    ctr = render(forms, test_config, schema)
    assert ctr.findtext(CALC + 'ct:TaxPayable', namespaces=NS) == '74147.50'


def _calculator_vectors():
    path = Path(__file__).resolve().parents[1] / 'fixtures' / 'hmrc-marginal-relief.csv'
    with path.open(newline='') as source:
        next(source)  # Source commit
        for row in csv.DictReader(source):
            label = '-'.join(row[key] for key in ('start', 'end', 'profit', 'distributions', 'associates'))
            yield pytest.param(row, id=label)


@pytest.mark.parametrize('row', _calculator_vectors())
def test_hmrc_scala_calculator_results(row):
    """Replay the published calculator's independent, rounded FY outputs."""
    start = date(*map(int, row['start'].split('-')))
    year = start.year - (start.month < 4)
    profit = int(row['profit'])
    first = int(row['fy1_profit'])
    second = profit - first
    rate1 = int(row['rate1'])
    rate2 = int(row['rate2'] or 0)
    relief = Decimal(row['relief1']) + Decimal(row['relief2'] or '0')
    net = Decimal(first * rate1 + second * rate2) / 100 - relief
    main = {
        1: 'Example Ltd', 3: '8596148860', 4: 0, 30: start, 35: row['end'], 80: True,
        145: profit, 155: profit, 315: profit, 326: int(row['associates']), 329: True,
        330: year, 335: first, 340: rate1, 435: relief, 475: net,
        620: int(row['distributions']), 975: 'Alex Jones', 985: 'Director',
    }
    if rate2:
        main.update({380: year + 1, 385: second, 390: rate2})
    tree = InputBundle(b'', b'', {'ct600': main}, {}, {}).get_return(today=AS_OF)
    reported = tree.findtext('.//ct:MarginalReliefForRingFenceTrades', namespaces=NS)
    assert (reported or '0.00') == f'{relief:.2f}'
    assert tree.findtext('.//' + CALC + 'ct:TaxPayable', namespaces=NS) == f'{net:.2f}'


@pytest.mark.parametrize(('start', 'end', 'year', 'profit', 'first', 'dividends', 'associates',
                          'due', 'incorrect', 'net'), [
    # HMRC marginal-relief-calculator-frontend de14666, DualResult.roundValsUp.
    # The first two cases move in opposite directions vs rounding the sum.
    ('2024-10-01', '2025-09-30', 2024, 50001, 24932, 0, 0, 2999.98, 2999.99, '9500.27'),
    ('2023-09-01', '2024-08-31', 2023, 97999, 57032, 2000, 0, 2205.02, 2205.01, '22294.73'),
    # DECIMAL128 intermediate division matters at exact half-penny boundaries.
    ('2023-12-01', '2024-07-31', 2023, 27146, 13573, 0, 1, 844.52, 844.53, '5941.98'),
    ('2023-12-01', '2024-07-31', 2023, 54750, 27375, 0, 1, 430.46, 430.47, '13257.04'),
])
def test_marginal_relief_rounds_each_year_like_hmrc(
    forms, test_config, schema, start, end, year, profit, first, dividends, associates, due, incorrect, net
):
    del forms['ct600a']
    set_profit(forms, profit)
    main = forms['ct600']
    main.update({30: start, 35: end, 326: associates, 330: year, 335: first, 340: 25,
                 380: year + 1, 385: profit - first, 390: 25, 435: due, 475: float(net), 620: dividends})
    ctr = render(forms, test_config, schema)
    assert ctr.findtext(CALC + 'ct:TaxPayable', namespaces=NS) == net
    main[435] = incorrect
    with pytest.raises(BundleCreationError, match='435 must equal'):
        prepare_ct600a(forms, today=AS_OF)


@pytest.mark.parametrize('source', [175, 185, 190, 195, 205, 210])
def test_box_225_cannot_shelter_unrelated_income_or_gains(nil_forms, source, test_config, schema):
    nil_forms['ct600'].update({source: 365000, 225: 365000})
    with pytest.raises(BundleCreationError, match='225.*interest and dividends'):
        prepare_ct600a(nil_forms, today=AS_OF)
    if source == 210:
        del nil_forms['ct600a']
        nil_forms['ct600'].update({225: None, 235: 365000, 300: 365000, 315: 365000, 330: 2023,
                                   335: 365000, 340: 25, 475: 91250})
        ctr = render(nil_forms, test_config, schema)
        assert ctr.findtext(CALC + 'ct:TaxPayable', namespaces=NS) == '91250.00'


def test_box_225_only_uses_declared_dividends_from_other_income(forms, test_config, schema):
    forms['ct600'].update({205: 1000, 225: 300, 230: 700})
    forms['loss_relief'] = {'uk_dividends': 300}
    ctr = render(forms, test_config, schema)
    assert ctr.findtext('.//ct:ProfitsBeforeOtherDeductions', namespaces=NS) == '10000.00'
    for dividends in (299, 1001):
        forms['loss_relief']['uk_dividends'] = dividends
        with pytest.raises(BundleCreationError, match='225|205'):
            prepare_ct600a(forms, today=AS_OF)


@pytest.mark.parametrize(('profit', 'deficit'), [(1, 1), (100, 1000), (0.01, 1), (1, 0.01)])
def test_net_non_trading_result_cannot_have_both_signs(forms, profit, deficit):
    forms['ct600'].update({170: profit, 795: deficit, 225: int(profit)})
    with pytest.raises(BundleCreationError, match='170 and 795'):
        prepare_ct600a(forms, today=AS_OF)


@pytest.mark.parametrize(('profit', 'deficit'), [(0, 1000), (1000, 0), (0, 0)])
def test_zero_is_not_a_conflicting_loan_result(forms, test_config, schema, profit, deficit):
    forms['ct600'].update({170: profit, 795: deficit, 225: profit})
    ctr = render(forms, test_config, schema)
    assert ctr.findtext(CALC + 'ct:TaxPayable', namespaces=NS) == '1900.00'


@pytest.mark.parametrize(('income', 'claim'), [
    (155, 160), (170, 225), (170, 230), (155, 263), (155, 285), (210, 215),
])
def test_carried_forward_losses_restricted_before_calculating_tax(forms, test_config, schema, income, claim):
    del forms['ct600a']
    main = forms['ct600']
    main.update({155: None, 165: None, 315: 0, 326: None, 329: None, 330: None,
                 335: None, 340: None, 440: 0, 475: 0, income: 15000000, claim: 15000000})
    with pytest.raises(BundleCreationError, match='10,000,000.*deduction limit'):
        render(forms, test_config, schema)
    main.update({claim: 10000000, 315: 5000000, 330: 2023, 335: 5000000,
                 340: 25, 440: 1250000, 475: 1250000})
    ctr = render(forms, test_config, schema)
    assert ctr.findtext(CALC + 'ct:TaxPayable', namespaces=NS) == '1250000.00'
    main.update({claim: 10000001, 315: 4999999, 335: 4999999, 440: 1249999.75, 475: 1249999.75})
    with pytest.raises(BundleCreationError, match='deduction limit'):
        prepare_ct600a(forms, today=AS_OF)


def test_shared_ceiling_after_in_year_relief_and_streamed_losses(forms, test_config, schema):
    # HMRC CTM05270: £25m after current capital losses, £1m current
    # deficit, £14.5m maximum including £13m of streamed losses.
    del forms['ct600a']
    forms['ct600'].update({
        30: '2024-04-01', 35: '2025-03-31', 155: 12000000, 160: 6000000, 165: 6000000,
        190: 4000000, 210: 10000000, 215: 7000000, 825: 1000000,
        230: 1000000, 260: 1000000, 795: 1000000, 263: 500000, 285: 1000000,
        315: 9500000, 329: None, 330: 2024, 335: 9500000, 340: 25, 440: None, 475: 2375000,
    })
    forms['loss_relief'] = {'usable_current_capital_losses': 1000000}
    ctr = render(forms, test_config, schema)
    assert ctr.findtext('.//ct:ChargeableProfits', namespaces=NS) == '9500000.00'
    forms['ct600'].update({285: 1000001, 315: 9499999, 335: 9499999, 475: 2374999.75})
    with pytest.raises(BundleCreationError, match='14,500,000'):
        prepare_ct600a(forms, today=AS_OF)


def test_streams_cannot_each_spend_the_same_deductions_allowance(forms):
    del forms['ct600a']
    # Property income leaves capacity overall, but each of the other
    # streams would require £4m of the same £5m allowance.
    forms['ct600'].update({155: 8000000, 160: 6000000, 165: 2000000, 190: 10000000,
                           210: 8000000, 215: 6000000, 315: 14000000, 329: None,
                           335: 14000000, 340: 25, 440: None, 475: 3500000})
    with pytest.raises(BundleCreationError, match='shared'):
        prepare_ct600a(forms, today=AS_OF)


def test_group_deductions_allowance_and_short_period_limit(forms):
    del forms['ct600a']
    main = forms['ct600']
    main.update({30: '2025-04-01', 35: '2025-09-29', 60: True, 155: 15000000, 165: 15000000,
                 285: 8000000, 315: 7000000, 329: None, 330: 2025, 335: 7000000,
                 340: 25, 440: None, 475: 1750000})
    with pytest.raises(BundleCreationError, match='group allocation'):
        prepare_ct600a(forms, today=AS_OF)
    forms['loss_relief'] = {'deductions_allowance': 1000000}
    assert prepare_ct600a(forms, today=AS_OF)[1][525] == '1750000.00'
    forms['loss_relief']['deductions_allowance'] = 0
    with pytest.raises(BundleCreationError, match='7,500,000'):
        prepare_ct600a(forms, today=AS_OF)
    forms['loss_relief']['deductions_allowance'] = 5000000
    with pytest.raises(BundleCreationError, match='allowance cannot exceed'):
        prepare_ct600a(forms, today=AS_OF)


def test_short_period_receives_only_proportional_deductions_allowance(forms):
    # 73 days: £1m allowance and half of the other £14m.
    del forms['ct600a']
    main = forms['ct600']
    main.update({30: '2025-04-01', 35: '2025-06-12', 155: 15000000, 165: 15000000,
                 285: 8000000, 315: 7000000, 329: None, 330: 2025, 335: 7000000,
                 340: 25, 440: None, 475: 1750000})
    assert prepare_ct600a(forms, today=AS_OF)[1][525] == '1750000.00'
    main.update({285: 8000001, 315: 6999999, 335: 6999999, 475: 1749999.75})
    with pytest.raises(BundleCreationError, match='8,000,000'):
        prepare_ct600a(forms, today=AS_OF)


@pytest.mark.parametrize(('claim', 'arising'), [(215, 825), (250, 805), (265, 830)])
def test_in_year_losses_are_not_restricted_as_brought_forward(nil_forms, claim, arising):
    main = nil_forms['ct600']
    if claim == 215:
        main[210] = 15000000
        nil_forms['loss_relief'] = {'usable_current_capital_losses': 15000000}
    else:
        main.update({155: 15000000, 165: 15000000, 235: 15000000})
    main.update({claim: 15000000, arising: 15000000})
    assert prepare_ct600a(nil_forms, today=AS_OF)[1][525] == '675.00'
    main[arising] = 0
    nil_forms.pop('loss_relief', None)
    with pytest.raises(BundleCreationError, match='10,000,000'):
        prepare_ct600a(nil_forms, today=AS_OF)


def test_management_expenses_split_required_when_it_changes_the_limit(nil_forms):
    nil_forms['ct600'].update({155: 15000000, 165: 15000000, 235: 15000000, 245: 15000000})
    with pytest.raises(BundleCreationError, match='management_expenses'):
        prepare_ct600a(nil_forms, today=AS_OF)
    nil_forms['loss_relief'] = {'management_expenses': 0}
    assert prepare_ct600a(nil_forms, today=AS_OF)[1][525] == '675.00'
    nil_forms['loss_relief']['management_expenses'] = 15000000
    with pytest.raises(BundleCreationError, match='10,000,000'):
        prepare_ct600a(nil_forms, today=AS_OF)


def test_earlier_periods_observe_start_dates_of_restrictions(nil_forms):
    del nil_forms['ct600a']
    main = nil_forms['ct600']
    main.update({30: '2016-04-01', 35: '2017-03-31', 155: 15000000, 160: 15000000})
    assert prepare_ct600a(nil_forms, today=AS_OF)[1][525] == '0.00'
    main.update({30: '2017-04-01', 35: '2018-03-31'})
    with pytest.raises(BundleCreationError, match='10,000,000'):
        prepare_ct600a(nil_forms, today=AS_OF)
    main.update({30: '2019-04-01', 35: '2020-03-31', 155: 0, 160: None, 210: 15000000, 215: 15000000})
    assert prepare_ct600a(nil_forms, today=AS_OF)[1][525] == '0.00'
    main.update({30: '2020-04-01', 35: '2021-03-31'})
    with pytest.raises(BundleCreationError, match='10,000,000'):
        prepare_ct600a(nil_forms, today=AS_OF)
