"""Loss restriction examples that cannot be checked from the CT600 XML alone."""

from datetime import date

import pytest

from ct600.corptax import InputBundle
from ct600.exceptions import BundleCreationError


def _return(profit, boxes, details=None, *, today=date(2026, 12, 1)):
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
    tree = InputBundle(b'<comps/>', b'<accounts/>', forms, {}, {}).get_return(today=today)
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
    ({170: 0, 172: True, 795: 0.50}, {}, '172.*795'),
])
def test_carry_back_must_reconcile_with_return_even_below_limit(main, details, error):
    main[155] = main.get(275, 0) + main.get(290, 0)
    with pytest.raises(BundleCreationError, match=error):
        _return(0, main, details)


def test_sub_pound_current_trade_loss_cannot_imply_full_carry_back():
    main = {155: 15000000, 275: 4000000, 280: True, 780: 0.50, 285: 10000000}
    with pytest.raises(BundleCreationError, match='trading_loss_carry_back'):
        _return(1000000, main)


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
    split['usable_current_capital_losses'] = 3100000
    assert _return(825000, main, split)['NetChargeableGains'] == '825000.00'
    main.update({215: 8925001, 385: 619876, 475: 156749.81})
    with pytest.raises(BundleCreationError, match='5,825,000'):
        _return(824999, main, split)


def test_reform_applies_excess_post_losses_to_pre_gains_first():
    main = {**_STRADDLE, 210: 9000000, 825: 4000000, 215: 9000000}
    split = {'capital_gains_before_april_2020': 6000000,
             'capital_losses_before_april_2020': 0, 'usable_current_capital_losses': 4000000,
             'deductions_allowance': 0}
    assert _return(0, main, split)['NetChargeableGains'] == '0.00'


@pytest.mark.parametrize(('details', 'error'), [
    ({'capital_gains_before_april_2020': 0}, 'split of box 825'),
    ({'capital_gains_before_april_2020': 101}, 'exceed box 210'),
    ({'capital_gains_before_april_2020': 0, 'capital_losses_before_april_2020': 11}, 'exceed box 825'),
])
def test_reform_split_must_be_backed_by_the_period_totals(details, error):
    with pytest.raises(BundleCreationError, match=error):
        _return(0, {**_STRADDLE, 210: 100, 215: 100, 825: 10}, {**details, 'usable_current_capital_losses': 10})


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
               'unused_capital_losses': 30000000, 'usable_current_capital_losses': 2000000}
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
    ({'insolvent_liquidation_gains': 1}, 'Specify unused_capital_losses'),
    ({'qualifying_lease_credits': 10, 'deductions_allowance': 9}, 'include the statutory increases'),
    ({'loan_deficit_carry_back': -1}, 'non-negative'),
])
def test_local_loss_inputs_cannot_override_statutory_limits(details, message):
    with pytest.raises(BundleCreationError, match=message):
        _return(0, {155: 100, 160: 100}, details)


def test_policyholder_share_cannot_support_streamed_non_trading_losses():
    # £15m trading, £25m non-trading of which £10m belongs to policyholders.
    # The total ceiling permits £15m but the non-trading ceiling is £10m.
    main = {4: 5, 155: 15000000, 170: 25000000, 230: 15000000, 335: 10000000,
            340: 20, 350: 15000000, 355: 25, 475: 5750000}
    details = {'i_e_profit': 10000000}
    with pytest.raises(BundleCreationError, match='non-trading'):
        _return(25000000, main, details)
    main.update({230: 10000000, 350: 20000000, 475: 7000000})
    result = _return(30000000, main, details)
    assert result['TaxPayable'] == '7000000.00'
    main.update({230: 10000001, 350: 19999999, 475: 6999999.75})
    with pytest.raises(BundleCreationError, match='non-trading'):
        _return(29999999, main, details)


def test_policyholders_cannot_fund_a_small_streamed_claim_either():
    main = {4: 5, 155: 10000000, 205: 10000000, 230: 1000000, 335: 10000000,
            340: 20, 350: 9000000, 355: 25, 475: 4250000}
    with pytest.raises(BundleCreationError, match='230.*non-trading'):
        _return(19000000, main, {'i_e_profit': 10000000})


@pytest.mark.parametrize(('gain', 'loss'), [(15000000, 15000000), (0.01, 1), (1, 0.01)])
def test_intangibles_have_one_current_net_result(gain, loss):
    main = {195: gain, 265: int(gain), 830: loss}
    with pytest.raises(BundleCreationError, match='195 and 830'):
        _return(0, main)


def test_intangible_gain_can_still_use_brought_forward_losses():
    main = {195: 15000000, 265: 15000000, 830: 0}
    with pytest.raises(BundleCreationError, match='10,000,000'):
        _return(0, main)
    main[265] = 10000000
    assert _return(5000000, main)['TaxPayable'] == '1250000.00'
    assert _return(0, {155: 15000000, 195: 0, 265: 15000000, 830: 15000000})['TaxPayable'] == '0.00'


@pytest.mark.parametrize('dividend_box', [180, 205])
def test_trade_related_interest_does_not_cancel_dividend_exclusion(dividend_box):
    # The £5m s46 loss is set against £5m of interest, not the separate
    # £5m distribution. The combined limit is £10m rather than £12.5m.
    main = {155: 10000000, 170: 5000000, dividend_box: 5000000, 225: 5000000, 285: 7500000}
    details = {'uk_dividends': 5000000} if dividend_box == 205 else {}
    with pytest.raises(BundleCreationError, match='10,000,000'):
        _return(7500000, main, details)
    main[285] = 5000000
    assert _return(10000000, main, details)['TaxPayable'] == '2500000.00'


def test_dividends_cannot_extend_the_trade_stream_either():
    main = {155: 10000000, 160: 7500000, 170: 5000000, 180: 5000000,
            190: 10000000, 225: 5000000}
    with pytest.raises(BundleCreationError, match='shared'):
        _return(17500000, main)


def test_insolvency_must_use_current_losses_before_increasing_the_allowance():
    main = {4: 3, 210: 15000000, 825: 15000000}
    details = {'insolvent_liquidation_gains': 15000000, 'unused_capital_losses': 20000000,
               'deductions_allowance': 20000000, 'usable_current_capital_losses': 15000000}
    with pytest.raises(BundleCreationError, match='215.*825'):
        _return(15000000, main, details)
    main[215] = 15000000
    with pytest.raises(BundleCreationError, match='exceed net gains'):
        _return(0, main, details)
    details['insolvent_liquidation_gains'] = 0
    with pytest.raises(BundleCreationError, match='cannot exceed £5,000,000'):
        _return(0, main, details)
    details['deductions_allowance'] = 5000000
    assert _return(0, main, details)['NetChargeableGains'] == '0.00'


@pytest.mark.parametrize('arising', [10000000, 20000000])
def test_partial_use_of_usable_capital_losses_is_rejected(arising):
    with pytest.raises(BundleCreationError, match='215.*825'):
        _return(5000000, {210: 10000000, 215: 5000000, 825: arising}, {'usable_current_capital_losses': arising})


_DISPOSAL = {30: '2025-10-17', 35: '2025-10-17', 210: 3000000, 215: 3000000}
_CLAIM = {'gain_only_period': 'claim', 'annual_allowance_used': 0,
          'unused_capital_losses': 6500000, 'deductions_allowance': 3000000}


def test_gain_only_claim_replaces_daily_limit_not_an_automatic_election():
    # HMRC CG-APP17, example 23.
    with pytest.raises(BundleCreationError, match='13,698'):
        _return(0, _DISPOSAL, {'deductions_allowance': 3000000})
    result = _return(0, _DISPOSAL, _CLAIM)
    assert result['NetChargeableGains'] == '0.00'
    assert result['TaxPayable'] == '0.00'
    with pytest.raises(BundleCreationError, match='must equal £3,000,000'):
        _return(0, _DISPOSAL, {**_CLAIM, 'deductions_allowance': 3000001})


def test_gain_only_company_and_group_share_fy_pool():
    # CG-APP17 example 24: £3m already claimed, £2m allowance left,
    # £3m of losses usable on a further £4m gain.
    main = {30: '2025-12-03', 35: '2025-12-03', 60: True, 210: 4000000, 215: 3000000, 330: 2025}
    details = {**_CLAIM, 'annual_allowance_used': 3000000, 'deductions_allowance': 2000000,
               'unused_capital_losses': 3500000}
    assert _return(1000000, main, details)['TaxPayable'] == '250000.00'
    main[215] += 1
    with pytest.raises(BundleCreationError, match='3,000,000.*limit'):
        _return(999999, main, details)


def test_gain_only_deducts_current_and_other_same_year_losses_before_earlier_losses():
    main = {**_DISPOSAL, 825: 500000}
    source = {'start': '2025-05-02', 'end': '2025-05-02', 'amount': 750000}
    details = {**_CLAIM, 'usable_current_capital_losses': 500000, 'same_year_capital_losses': [source],
               'deductions_allowance': 1750000}
    assert _return(0, main, details)['TaxPayable'] == '0.00'
    with pytest.raises(BundleCreationError, match='1,750,000'):
        _return(0, main, {**details, 'deductions_allowance': 2500000})
    with pytest.raises(BundleCreationError, match='same_year_capital_losses'):
        _return(0, main, {**details, 'same_year_capital_losses': [{**source, 'amount': 2500001}]})


def test_gain_only_ceiling_includes_the_available_earlier_losses():
    main = {**_DISPOSAL, 215: 1000000, 330: 2025}
    details = {**_CLAIM, 'unused_capital_losses': 1000000, 'deductions_allowance': 1000000}
    assert _return(2000000, main, details)['TaxPayable'] == '500000.00'
    with pytest.raises(BundleCreationError, match='1,000,000'):
        _return(2000000, main, {**details, 'deductions_allowance': 1000001})


def test_gain_only_claim_and_provisional_declaration_windows():
    provisional = {**_CLAIM, 'gain_only_period': 'provisional'}
    assert _return(0, _DISPOSAL, provisional, today=date(2026, 3, 31))['TaxPayable'] == '0.00'
    with pytest.raises(BundleCreationError, match='after the financial year'):
        _return(0, _DISPOSAL, provisional, today=date(2026, 4, 1))
    for day in (date(2026, 4, 1), date(2027, 10, 17)):
        assert _return(0, _DISPOSAL, _CLAIM, today=day)['TaxPayable'] == '0.00'
    for day in (date(2026, 3, 31), date(2027, 10, 18)):
        with pytest.raises(BundleCreationError, match='2026-03-31.*2027-10-17'):
            _return(0, _DISPOSAL, _CLAIM, today=day)


def test_alternative_period_is_capped_by_both_remaining_pool_and_time():
    details = {'gain_only_period': 'alternative', 'annual_allowance_used': 4992000}
    main = {**_DISPOSAL, 210: 8000, 215: 8000}
    assert _return(0, main, details)['TaxPayable'] == '0.00'
    with pytest.raises(BundleCreationError, match='8,000'):
        _return(0, main, {**details, 'deductions_allowance': 8001})
    with pytest.raises(BundleCreationError, match='13,698'):
        _return(0, main, {**details, 'annual_allowance_used': 1000000, 'deductions_allowance': 13699})


@pytest.mark.parametrize(('boxes', 'details', 'message'), [
    ({155: 1, 160: 1}, {}, 'no other source'),
    ({170: 1, 230: 1}, {}, 'no other source'),
    ({30: '2025-03-31'}, {}, 'one financial year'),
    ({30: '2019-10-17', 35: '2019-10-17'}, {}, 'from April 2020'),
    ({}, {'annual_allowance_used': 5000001}, 'annual_allowance_used'),
    ({}, {'unused_capital_losses': 2999999}, 'unused_capital_losses'),
    ({}, {'qualifying_lease_credits': 1}, 'statutory increase'),
    ({}, {'gain_only_period': True}, 'gain_only_period'),
])
def test_gain_only_claim_conditions(boxes, details, message):
    with pytest.raises(BundleCreationError, match=message):
        _return(0, {**_DISPOSAL, **boxes}, {**_CLAIM, **details})


def test_restricted_current_losses_cannot_inflate_the_brought_forward_limit():
    # £6m of connected-party losses (825), none against this buyer.
    # All of the £11m gain is subject to the carried-forward loss ceiling.
    main = {210: 11000000, 215: 11000000, 825: 6000000}
    with pytest.raises(BundleCreationError, match='usable_current_capital_losses'):
        _return(0, main)
    details = {'usable_current_capital_losses': 0, 'unused_capital_losses': 11000000}
    with pytest.raises(BundleCreationError, match='8,000,000'):
        _return(0, main, details)
    main[215] = 8000000
    result = _return(3000000, main, details)
    assert result['NetChargeableGains'] == '3000000.00'
    assert result['TaxPayable'] == '750000.00'


def test_only_eligible_current_losses_are_mandatory():
    main = {210: 9000000, 215: 3000000, 825: 8000000}
    details = {'usable_current_capital_losses': 3000000}
    assert _return(6000000, main, details)['NetChargeableGains'] == '6000000.00'
    with pytest.raises(BundleCreationError, match='215.*825'):
        _return(6000001, {**main, 215: 2999999}, details)
    with pytest.raises(BundleCreationError, match='unused_capital_losses'):
        _return(5999999, {**main, 215: 3000001}, details)
    with pytest.raises(BundleCreationError, match='exceed box 825'):
        _return(6000000, main, {'usable_current_capital_losses': 8000001})


def test_restricted_opening_pool_is_not_automatically_deductible():
    main = {210: 8000000, 215: 1000000}
    details = {'unused_capital_losses': 6000000, 'usable_carried_capital_losses': 1000000}
    assert _return(7000000, main, details)['TaxPayable'] == '1750000.00'
    with pytest.raises(BundleCreationError, match='less than the carried losses'):
        _return(6999999, {**main, 215: 1000001}, details)
    with pytest.raises(BundleCreationError, match='covered by unused_capital_losses'):
        _return(7000000, main, {**details, 'usable_carried_capital_losses': 6000001})


def test_mixed_insurance_excludes_all_ie_only_from_streamed_capacity():
    # £25m non-trading includes £10m policyholder and £8m shareholder I-E.
    # Only £7m provides capacity for 230: £5m + 50% of £2m = £6m.
    main = {4: 5, 155: 15000000, 170: 7000000, 205: 18000000, 230: 10000000,
            335: 10000000, 340: 20, 350: 20000000, 355: 25, 475: 7000000}
    with pytest.raises(BundleCreationError, match='i_e_profit'):
        _return(30000000, main)
    details = {'i_e_profit': 18000000}
    with pytest.raises(BundleCreationError, match='non-trading'):
        _return(30000000, main, details)
    main.update({230: 6000000, 350: 24000000, 475: 8000000})
    assert _return(34000000, main, details)['TaxPayable'] == '8000000.00'
    main.update({230: 6000001, 350: 23999999, 475: 7999999.75})
    with pytest.raises(BundleCreationError, match='non-trading'):
        _return(33999999, main, details)
    # For total-profits relief the £8m shareholder share still counts.
    main.update({230: 6000000, 285: 11500000, 350: 12500000, 475: 5125000})
    assert _return(22500000, main, details)['TaxPayable'] == '5125000.00'


@pytest.mark.parametrize('ie', [9999999, 25000001])
def test_ie_must_include_policyholders_but_not_exceed_non_trading_income(ie):
    main = {4: 5, 155: 15000000, 170: 25000000, 230: 10000000, 335: 10000000,
            340: 20, 350: 20000000, 355: 25, 475: 7000000}
    with pytest.raises(BundleCreationError, match='i_e_profit'):
        _return(30000000, main, {'i_e_profit': ie})


@pytest.mark.parametrize('mode', ['claim', 'provisional', 'alternative'])
@pytest.mark.parametrize('income', [0.01, 0.99])
def test_gain_only_rejects_income_before_whole_pound_conversion(mode, income):
    main = {**_DISPOSAL, 170: income, 210: 5000000, 215: 5000000}
    details = {**_CLAIM, 'gain_only_period': mode, 'deductions_allowance': 5000000}
    with pytest.raises(BundleCreationError, match='no other source'):
        _return(0, main, details)
    # Without the special allowance a one-day ceiling is £13,698.
    main.update({215: 2506849, 330: 2025})
    assert _return(2493151, main)['TaxPayable'] == '623287.75'


def test_same_year_losses_are_not_a_special_allowance_election():
    # HMRC CG-APP17 example 30. Offset excess losses of other disposal
    # periods before restricting carried losses. No s269ZYA claim needed.
    main = {30: '2025-05-16', 35: '2025-05-16', 210: 81700, 215: 27000, 330: 2025}
    details = {'same_year_capital_losses': [
        {'start': '2025-06-06', 'end': '2025-06-06', 'amount': 17600},
        {'start': date(2025, 4, 2), 'end': date(2025, 4, 2), 'amount': 8200},
        {'start': '2026-02-23', 'end': '2026-02-23', 'amount': 1200},
    ]}
    assert _return(54700, main, details)['NetChargeableGains'] == '54700.00'
    with pytest.raises(BundleCreationError, match='no other source'):
        _return(54700, {**main, 170: 0.99}, details)
    with pytest.raises(BundleCreationError, match='same_year_capital_losses'):
        _return(54701, {**main, 215: 26999}, details)


@pytest.mark.parametrize(('first', 'last', 'message'), [
    ('2025-10-16', '2025-10-17', 'overlap'),
    ('2025-10-17', '2025-10-17', 'overlap'),
    ('2025-10-16', '2025-10-19', 'overlap'),
    ('2025-03-31', '2025-04-02', 'same financial year'),
    ('2026-03-31', '2026-04-01', 'same financial year'),
    ('2025-12-02', '2025-12-01', 'same financial year'),
])
def test_same_year_loss_period_cannot_overlap_or_cross_a_boundary(first, last, message):
    details = {'same_year_capital_losses': [{'start': first, 'end': last, 'amount': 3000000}]}
    with pytest.raises(BundleCreationError, match=message):
        _return(0, _DISPOSAL, details)


def test_same_year_sources_cannot_overlap_one_another_or_fill_an_entire_year():
    first = {'start': '2025-04-01', 'end': '2025-04-02', 'amount': 1500000}
    details = {'same_year_capital_losses': [first, {**first, 'start': '2025-04-02'}]}
    with pytest.raises(BundleCreationError, match='overlap'):
        _return(0, _DISPOSAL, details)
    with pytest.raises(BundleCreationError, match='overlap'):
        _return(0, {**_DISPOSAL, 30: '2025-04-01', 35: '2026-03-31'},
                {**_CLAIM, 'same_year_capital_losses': [first]})
    with pytest.raises(BundleCreationError, match='dated source periods'):
        _return(0, _DISPOSAL, {'same_year_capital_losses': 3000000})


def test_five_million_trading_allowance_can_cover_excluded_dividend():
    # With no qualifying trading profit the allowance still covers the
    # full trade deduction, rather than requiring twice that allocation.
    main = {180: 5000000, 190: 15000000, 225: 5000000, 285: 5000000}
    assert _return(10000000, main)['TaxPayable'] == '2500000.00'
    with pytest.raises(BundleCreationError, match='deduction limit'):
        _return(9999999, {**main, 285: 5000001})


@pytest.mark.parametrize('used', [None, 0, 1, 2999999])
def test_declared_capital_losses_must_be_used_up_to_limit(used):
    main = {**_DISPOSAL, 215: used, 330: 2025}
    with pytest.raises(BundleCreationError, match='215 omits'):
        _return(3000000 - (used or 0), main, _CLAIM)


def test_unused_loss_check_observes_statutory_caps_and_available_pool():
    details = {'unused_capital_losses': 15000000}
    main = {210: 15000000, 215: 10000000}
    assert _return(5000000, main, details)['TaxPayable'] == '1250000.00'
    with pytest.raises(BundleCreationError, match='215 omits £1 '):
        _return(5000001, {**main, 215: 9999999}, details)
    result = _return(14000000, {**main, 215: 1000000}, {'unused_capital_losses': 1000000})
    assert result['TaxPayable'] == '3500000.00'
    with pytest.raises(BundleCreationError, match='215 omits'):
        _return(15000000, {**main, 215: 0}, {'unused_capital_losses': 1000000})


def test_insolvent_company_cannot_omit_eligible_loss_deductions():
    details = {'unused_capital_losses': 15000000, 'insolvent_liquidation_gains': 10000000}
    with pytest.raises(BundleCreationError, match='215 omits £10,000,000'):
        _return(10000000, {4: 3, 210: 10000000}, details)


def test_declared_earlier_losses_cannot_be_left_out_of_the_company_pool():
    main = {**_DISPOSAL, 210: 4000000, 215: 2999999, 330: 2025}
    details = {**_CLAIM, 'annual_allowance_used': 3000000, 'deductions_allowance': 2000000}
    with pytest.raises(BundleCreationError, match='215 omits £1 '):
        _return(1000001, main, details)


def test_restricted_current_loss_must_not_reduce_net_gain_for_insolvency_limit():
    main = {4: 3, 210: 15000000, 215: 15000000, 825: 15000000}
    details = {'usable_current_capital_losses': 0, 'insolvent_liquidation_gains': 15000000,
               'unused_capital_losses': 15000000, 'deductions_allowance': 20000000}
    assert _return(0, main, details)['TaxPayable'] == '0.00'


def test_future_source_and_sub_pound_interest_both_disqualify_same_year_offset():
    source = {'start': '2026-01-02', 'end': '2026-01-02', 'amount': 3000000}
    details = {'same_year_capital_losses': [source]}
    with pytest.raises(BundleCreationError, match='ended'):
        _return(0, _DISPOSAL, details, today=date(2025, 12, 31))
    with pytest.raises(BundleCreationError, match='no other source'):
        _return(0, {**_DISPOSAL, 170: 0.99}, details)


def test_sub_pound_capital_loss_still_requires_an_eligibility_decision():
    main = {210: 1000000, 825: 0.99}
    with pytest.raises(BundleCreationError, match='usable_current_capital_losses'):
        _return(1000000, main)
    assert _return(1000000, main, {'usable_current_capital_losses': 0})['TaxPayable'] == '250000.00'


def test_sub_pound_gain_requires_a_transition_split_when_losses_declared():
    main = {**_STRADDLE, 210: 0.99}
    with pytest.raises(BundleCreationError, match='capital_gains_before_april_2020'):
        _return(0, main, {'unused_capital_losses': 1000})
    result = _return(0, main, {'unused_capital_losses': 1000, 'capital_gains_before_april_2020': 0})
    assert result['TaxPayable'] == '0.00'
