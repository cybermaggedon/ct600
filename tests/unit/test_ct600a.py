"""CT600A supplementary page and its effects on the main assessment."""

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
            345: 1900, 430: 1900, 440: 1900, 475: 1900, 975: 'Alex Jones', 985: 'Director',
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
        326: 0 if year >= 2023 else None, 329: True if year >= 2023 else None,
        330: year - 1, 335: first_profit, 345: first_profit * 19 / 100,
        380: year, 385: 10000 - first_profit, 390: 19, 395: (10000 - first_profit) * 19 / 100,
    })


def render(forms, test_config, schema, today=AS_OF):
    bundle = InputBundle(b'<computation/>', b'<accounts/>', forms, test_config, {}, today=today)
    request = create_submission_request(
        CT600Config(test_config), '8596148860', bundle.get_return()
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
    ctr = render(forms, test_config, schema)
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


def test_blank_supplement_does_not_change_ordinary_return(forms):
    forms['ct600'].update({95: False, 485: False, 525: 1900})
    del forms['ct600a']
    plain = InputBundle(b'<c/>', b'<a/>', forms, {}, {}).get_return()
    forms['ct600a'] = {5: None, 10: None, 25: None, 50: None, 75: None}
    other = InputBundle(b'<c/>', b'<a/>', forms, {}, {}).get_return()
    assert ET.tostring(plain) == ET.tostring(other)
    assert plain.find('.//ct:LoansByCloseCompanies', NS) is None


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
        30: start, 35: end, 326: 0 if year >= 2023 else None, 329: True if year >= 2023 else None,
        330: year, 340: 20 if year < 2017 else 19,
        345: 2000 if year < 2017 else 1900, 430: 2000 if year < 2017 else 1900,
        440: 2000 if year < 2017 else 1900, 475: 2000 if year < 2017 else 1900,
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
        InputBundle(b'', b'', forms, {}, {}, today=AS_OF).get_return()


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


@pytest.mark.parametrize('other_account', [False, True])
@pytest.mark.parametrize('kind', ['repaid', 'released'])
def test_a50_rejects_conflicting_period_ends_on_one_date(forms, other_account, kind):
    name = 'Other Director' if other_account else 'Alex Jones'
    if other_account:
        forms['ct600a'][10].append({'name': name, 'amount': 1000})
    rows = [
        {'name': 'Alex Jones', 'repaid': 1000, 'date': '2025-01-01', 'period_end': '2025-03-31'},
        {'name': name, kind: 1000, 'date': date(2025, 1, 1), 'period_end': '2025-12-31'},
    ]
    forms['ct600a'].update({25: None, 50: rows})
    for order in (rows, rows[::-1]):
        forms['ct600a'][50] = order
        with pytest.raises(BundleCreationError, match='A50 row 2.*period_end.*2025-01-01'):
            prepare_ct600a(forms, today=AS_OF)


def test_a50_same_day_repayments_with_matching_period_ends_combine(forms, test_config, schema):
    forms['ct600a'].update({25: None, 50: [
        {'name': 'Alex Jones', 'repaid': 1200, 'date': '2025-01-01', 'period_end': '2025-03-31'},
        {'name': 'Alex Jones', 'repaid': 800, 'date': date(2025, 1, 1), 'period_end': date(2025, 3, 31)},
    ]})
    ctr = render(forms, test_config, schema)
    late = ctr.find(PAGE + '/ct:LoanLaterReliefNow', NS)
    assert late.xpath('ct:Loan/ct:AmountRepaid/text()', namespaces=NS) == ['2000.00']
    assert late.findtext('ct:ReliefDue', namespaces=NS) == '675.00'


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


@pytest.mark.parametrize('reliefs', [{445: 100}, {445: 40.25, 450: 30.50, 465: 29.25}])
def test_box_470_checked_even_when_440_is_supplied(forms, test_config, schema, reliefs):
    del forms['ct600a'][25]
    main = forms['ct600']
    main.update({440: 1900, 470: 0, 475: None, **reliefs})
    with pytest.raises(BundleCreationError, match='box 470 must equal 100[.]00'):
        prepare_ct600a(forms, today=AS_OF)

    for subtotal in (None, 100):
        main[470] = subtotal
        ctr = render(forms, test_config, schema)
        assert ctr.findtext('.//ct:TotalReliefsAndDeductions', namespaces=NS) == '100.00'
        assert ctr.findtext(CALC + 'ct:NetCorporationTaxLiability', namespaces=NS) == '1800.00'
        assert ctr.findtext(CALC + 'ct:TaxChargeable', namespaces=NS) == '2475.00'


@pytest.mark.parametrize('relief', [0, 125.25, 1900])
def test_missing_440_is_emitted_before_adding_the_loan_charge(forms, test_config, schema, relief):
    del forms['ct600a'][25]
    main = forms['ct600']
    del main[440]
    main[475] = 1900 - relief
    if relief:
        main[445] = relief
    ctr = render(forms, test_config, schema)
    assert ctr.findtext('ct:CompanyTaxCalculation/ct:NetCorporationTaxChargeable', namespaces=NS) == '1900.00'
    assert ctr.findtext(CALC + 'ct:NetCorporationTaxLiability', namespaces=NS) == f'{1900 - relief:.2f}'
    assert ctr.findtext(CALC + 'ct:LoansToParticipators', namespaces=NS) == '675.00'
    assert ctr.findtext(CALC + 'ct:TaxChargeable', namespaces=NS) == f'{2575 - relief:.2f}'


def test_missing_440_includes_supplied_reliefs(forms, test_config, schema):
    forms['ct600'].update({440: None, 445: 125, 470: 125, 475: 1775})
    ctr = render(forms, test_config, schema)
    assert ctr.findtext('.//ct:NetCorporationTaxChargeable', namespaces=NS) == '1900.00'
    assert ctr.findtext(CALC + 'ct:TaxChargeable', namespaces=NS) == '1775.00'


@pytest.mark.parametrize('fields', [{435: 100}, {430: None}])
def test_missing_440_rejects_conflicting_liability(forms, fields):
    forms['ct600'].update({440: None, 475: 1900, **fields})
    with pytest.raises(BundleCreationError, match='475 plus 470.*430 minus 435'):
        prepare_ct600a(forms, today=AS_OF)


def test_missing_440_is_emitted_for_zero_profit(forms, test_config, schema):
    del forms['ct600a'][25]
    forms['ct600'].update({155: 0, 165: 0, 315: 0, 326: None, 329: None, 330: None,
                           335: None, 340: None, 345: None, 430: None, 440: None, 475: 0})
    ctr = render(forms, test_config, schema)
    assert ctr.findtext('ct:CompanyTaxCalculation/ct:NetCorporationTaxChargeable', namespaces=NS) == '0.00'
    assert ctr.findtext(CALC + 'ct:TaxChargeable', namespaces=NS) == '675.00'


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
