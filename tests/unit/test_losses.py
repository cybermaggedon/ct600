"""Loss restriction examples that cannot be checked from the CT600 XML alone."""

from datetime import date

import pytest

from ct600.corptax import InputBundle
from ct600.exceptions import BundleCreationError


def _return(profit, boxes, details=None):
    main = {
        1: 'Example Ltd', 3: '8596148860', 4: 0, 30: '2024-04-01', 35: '2025-03-31',
        80: True, 315: profit, 975: 'Alex Jones', 985: 'Director',
    }
    if profit:
        main.update({330: 2024, 335: profit, 340: 25, 475: profit / 4})
    main.update(boxes)
    forms = {'ct600': main}
    if details is not None:
        forms['loss_relief'] = details
    tree = InputBundle(b'<comps/>', b'<accounts/>', forms, {}, {}).get_return(today=date(2026, 12, 1))
    return {element.tag.split('}')[-1]: element.text for element in tree.iter() if not len(element)}


@pytest.mark.parametrize('claim', [160, 263, 285])
def test_policyholder_share_does_not_fund_loss_relief(claim):
    # Of £25m profits, only £15m are ordinary profits. The £10m policyholder
    # share is taxable but cannot raise the ordinary loss ceiling to £15m.
    main = {4: 5, 155: 25000000, claim: 15000000, 340: 20, 475: 2000000}
    with pytest.raises(BundleCreationError, match='10,000,000.*deduction limit'):
        _return(10000000, main)
    main.update({claim: 10000000, 335: 10000000, 350: 5000000, 355: 25, 475: 3250000})
    result = _return(15000000, main)
    assert result['CorporationTax'] == '3250000.00'
    assert result['TaxPayable'] == '3250000.00'


def test_mixed_trade_loss_adds_back_only_the_later_period_share():
    main = {155: 15000000, 275: 4000000, 280: True, 780: 3000000, 285: 10000000}
    with pytest.raises(BundleCreationError, match='trading_loss_carry_back'):
        _return(1000000, main)
    details = {'trading_loss_carry_back': 1000000}
    with pytest.raises(BundleCreationError, match='8,500,000.*deduction limit'):
        _return(1000000, main, details)
    main[285] = 8500000
    result = _return(2500000, main, details)
    assert result['TradingLosses'] == '4000000.00'
    assert result['TaxPayable'] == '625000.00'


def test_entire_box_275_can_be_inferred_when_no_current_loss():
    result = _return(1000000, {155: 15000000, 275: 4000000, 280: True, 285: 10000000})
    assert result['TradingLossesCarriedBack'] == 'yes'
    assert result['TaxPayable'] == '250000.00'


@pytest.mark.parametrize(('main', 'details', 'error'), [
    ({275: 100, 280: True, 780: 20}, {'trading_loss_carry_back': 79}, '275 and 780'),
    ({275: 100, 280: True}, {'trading_loss_carry_back': 101}, '275 and 780'),
    ({275: 100, 780: 100}, {'trading_loss_carry_back': 1}, '280'),
    ({275: 100, 280: True}, {'trading_loss_carry_back': 0}, '280'),
    ({290: 100}, {'capital_allowance_carry_back': 101}, '290'),
    ({170: 0, 172: False}, {'loan_deficit_carry_back': 1}, '172'),
    ({170: 0, 172: True}, {'loan_deficit_carry_back': 0}, '172'),
    ({172: True}, {}, '172.*170'),
    ({170: 0, 172: 'false'}, {}, '172.*true or false'),
    ({170: 0, 172: True, 795: 1}, {}, '172.*795'),
])
def test_carry_back_must_reconcile_with_return_even_below_limit(main, details, error):
    main[155] = main.get(275, 0) + main.get(290, 0)
    with pytest.raises(BundleCreationError, match=error):
        _return(0, main, details)


def test_capital_allowances_only_restore_the_carried_back_part():
    main = {155: 15000000, 285: 10000000, 290: 3000000}
    for amount in (0, 2999999):
        with pytest.raises(BundleCreationError, match='deduction limit'):
            _return(2000000, main, {'capital_allowance_carry_back': amount})
    result = _return(2000000, main, {'capital_allowance_carry_back': 3000000})
    assert result['NonTradeCapitalAllowances'] == '3000000.00'
    assert result['TaxPayable'] == '500000.00'


def test_loan_deficit_carry_back_restores_total_and_non_trading_capacity():
    # £15m gross loan profits less a £3m carry-back are reported net in 170.
    main = {170: 12000000, 172: True, 230: 10000000}
    with pytest.raises(BundleCreationError, match='loan_deficit_carry_back'):
        _return(2000000, main)
    with pytest.raises(BundleCreationError, match='deduction limit'):
        _return(2000000, main, {'loan_deficit_carry_back': 2999999})
    result = _return(2000000, main, {'loan_deficit_carry_back': 3000000})
    assert result['NonTradingLoanProfitsAndGains'] == '12000000.00'
    assert result['IncomeStatedNet'] == 'yes'
    assert result['TaxPayable'] == '500000.00'
    assert 'IncomeStatedNet' not in _return(0, {170: 0, 172: False})


def test_multiple_carry_backs_are_added_once():
    main = {155: 9000000, 170: 4000000, 172: True, 275: 2000000, 280: True,
            780: 1000000, 290: 1000000, 285: 9500000}
    details = {'loan_deficit_carry_back': 2000000, 'trading_loss_carry_back': 1000000,
               'capital_allowance_carry_back': 1000000}
    assert _return(500000, main, details)['TaxPayable'] == '125000.00'
    main[285] += 1
    with pytest.raises(BundleCreationError, match='9,500,000'):
        _return(499999, main, details)


_STRADDLE = {30: '2019-10-01', 35: '2020-09-30'}


def test_reform_uses_accrual_not_fifty_fifty_calendar_split():
    main = {**_STRADDLE, 210: 9000000, 215: 9000000}
    with pytest.raises(BundleCreationError, match='capital_gains_before_april_2020'):
        _return(0, main)
    post_only = {'capital_gains_before_april_2020': 0}
    with pytest.raises(BundleCreationError, match='7,000,000'):
        _return(0, main, post_only)
    # Same accounting period, but all disposals before commencement.
    assert _return(0, main, {'capital_gains_before_april_2020': 9000000})['TaxPayable'] == '0.00'
    main.update({215: 7000000, 330: 2019, 335: 1000000, 340: 19,
                 380: 2020, 385: 1000000, 390: 19, 475: 380000})
    assert _return(2000000, main, post_only)['TaxPayable'] == '380000.00'


@pytest.mark.parametrize(('before_gains', 'before_losses'), [(1250000, 2600000), (0, 0)])
def test_reform_hmrc_cg_app17_examples_8_and_9(before_gains, before_losses):
    # Both splits leave £6.65m post-commencement gains, including the case
    # where £1.35m excess pre-commencement losses cross the dividing date.
    main = {30: '2020-01-01', 35: '2020-12-31', 210: 9750000, 825: 3100000,
            215: 8925000, 330: 2019, 335: 205123, 340: 19, 380: 2020,
            385: 619877, 390: 19, 475: 156750}
    split = {'capital_gains_before_april_2020': before_gains,
             'capital_losses_before_april_2020': before_losses}
    assert _return(825000, main, split)['NetChargeableGains'] == '825000.00'
    main.update({215: 8925001, 385: 619876, 475: 156749.81})
    with pytest.raises(BundleCreationError, match='5,825,000'):
        _return(824999, main, split)


def test_reform_applies_excess_post_losses_to_pre_gains_first():
    main = {**_STRADDLE, 210: 9000000, 825: 4000000, 215: 9000000}
    split = {'capital_gains_before_april_2020': 6000000,
             'capital_losses_before_april_2020': 0, 'deductions_allowance': 0}
    assert _return(0, main, split)['NetChargeableGains'] == '0.00'


@pytest.mark.parametrize(('details', 'error'), [
    ({'capital_gains_before_april_2020': 0}, 'split of box 825'),
    ({'capital_gains_before_april_2020': 101}, 'exceed box 210'),
    ({'capital_gains_before_april_2020': 0, 'capital_losses_before_april_2020': 11}, 'exceed box 825'),
])
def test_reform_split_must_be_backed_by_the_period_totals(details, error):
    with pytest.raises(BundleCreationError, match=error):
        _return(0, {**_STRADDLE, 210: 100, 215: 100, 825: 10}, details)


def test_hmrc_ctm05280_lease_reversal_increases_allowance():
    main = {155: 22000000, 160: 22000000}
    with pytest.raises(BundleCreationError, match='13,500,000'):
        _return(0, main)
    with pytest.raises(BundleCreationError, match='allowance cannot exceed'):
        _return(0, main, {'deductions_allowance': 25000000})
    details = {'deductions_allowance': 25000000, 'qualifying_lease_credits': 20000000}
    assert _return(0, main, details)['TaxPayable'] == '0.00'
    details['deductions_allowance'] += 1
    with pytest.raises(BundleCreationError, match='25,000,000'):
        _return(0, main, details)


def test_lease_increase_is_capped_at_specified_profits_not_credit_or_net_taxable_profit():
    details = {'deductions_allowance': 27000000, 'qualifying_lease_credits': 30000000}
    main = {155: 22000000, 245: 3000000, 285: 19000000}
    assert _return(0, main, details)['TaxPayable'] == '0.00'
    details['deductions_allowance'] += 1
    with pytest.raises(BundleCreationError, match='27,000,000'):
        _return(0, main, details)


def test_insolvent_winding_up_increase_uses_lesser_of_eligible_gains_and_opening_losses():
    main = {4: 3, 210: 22000000, 215: 22000000, 825: 2000000}
    details = {'deductions_allowance': 25000000, 'insolvent_liquidation_gains': 20000000,
               'unused_capital_losses': 30000000}
    assert _return(0, main, details)['TaxPayable'] == '0.00'
    details['insolvent_liquidation_gains'] -= 1
    with pytest.raises(BundleCreationError, match='24,999,999'):
        _return(0, main, details)
    details.update(insolvent_liquidation_gains=20000001)
    with pytest.raises(BundleCreationError, match='exceed net gains'):
        _return(0, main, details)


def test_insolvency_increase_cannot_exceed_unused_losses():
    main = {4: 3, 210: 30000000, 215: 20000000}
    details = {'insolvent_liquidation_gains': 30000000, 'unused_capital_losses': 20000000,
               'deductions_allowance': 25000000}
    assert _return(10000000, main, details)['TaxPayable'] == '2500000.00'
    details['deductions_allowance'] += 1
    with pytest.raises(BundleCreationError, match='25,000,000'):
        _return(10000000, main, details)
    details['unused_capital_losses'] -= 1
    with pytest.raises(BundleCreationError, match='less than the carried losses'):
        _return(10000000, main, details)


def test_lease_increase_does_not_give_a_group_company_the_full_base_allowance():
    main = {60: True, 155: 22000000, 160: 22000000}
    details = {'qualifying_lease_credits': 20000000}
    with pytest.raises(BundleCreationError, match='group allocation'):
        _return(0, main, details)
    # £1m allocated plus £20m of qualifying credits gives £21.5m capacity.
    details['deductions_allowance'] = 21000000
    with pytest.raises(BundleCreationError, match='21,500,000'):
        _return(0, main, details)
    main[160] = 21500000
    assert _return(500000, main, details)['TaxPayable'] == '125000.00'


@pytest.mark.parametrize(('details', 'message'), [
    ({'capital_gains_before_april_2020': 0}, 'straddling'),
    ({'unused_capital_losses': 1}, 'Specify both'),
    ({'qualifying_lease_credits': 10, 'deductions_allowance': 9}, 'include the statutory increases'),
    ({'loan_deficit_carry_back': -1}, 'non-negative'),
])
def test_local_loss_inputs_cannot_override_statutory_limits(details, message):
    with pytest.raises(BundleCreationError, match=message):
        _return(0, {155: 100, 160: 100}, details)
