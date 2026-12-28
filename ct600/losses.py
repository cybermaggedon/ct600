"""Limits on carried-forward losses in a CT600 (CTA 2010 Part 7ZA)."""

from calendar import monthrange
from datetime import date

from .exceptions import BundleCreationError

_REFORM = date(2017, 4, 1)
_CAPITAL_REFORM = date(2020, 4, 1)
_ANNUAL_ALLOWANCE = 5_000_000
_PRE_GAINS = 'capital_gains_before_april_2020'
_PRE_LOSSES = 'capital_losses_before_april_2020'
_FIELDS = {
    'deductions_allowance', 'management_expenses', 'uk_dividends',
    'trading_loss_carry_back', 'capital_allowance_carry_back', 'loan_deficit_carry_back',
    _PRE_GAINS, _PRE_LOSSES, 'qualifying_lease_credits',
    'insolvent_liquidation_gains', 'unused_capital_losses',
    'gain_only_period', 'annual_allowance_used', 'same_year_capital_losses',
}


def _period_allowance(start, end):
    # The allowance belongs to the company, not to each loss or financial year.
    if start.month == 2 and start.day == 29:
        anniversary = date(start.year + 1, 3, 1)
    else:
        anniversary = start.replace(year=start.year + 1)
    days = (end - max(start, _REFORM)).days + 1
    return _ANNUAL_ALLOWANCE * days // (anniversary - start).days


def _capital_claim(pounds, start, end, details):
    """Return restricted losses used and the gains they can relieve."""
    current = pounds(825) + details.get('same_year_capital_losses', 0)
    net = max(0, pounds(210) - current)
    carried = max(0, pounds(215) - current)
    split = start < _CAPITAL_REFORM <= end
    if not split:
        if _PRE_GAINS in details or _PRE_LOSSES in details:
            raise BundleCreationError('The capital split applies only to periods straddling 1 April 2020')
        if end < _CAPITAL_REFORM:
            return 0, 0
        return carried, net

    # FA 2020 Sch 4 para 44: use accrual dates, not days in each part.
    # Offset in-year losses (including excess from the other part) first,
    # then use brought-forward losses against the unrestricted gains first.
    if carried or _PRE_GAINS in details or _PRE_LOSSES in details:
        for field, box in ((_PRE_GAINS, 210), (_PRE_LOSSES, 825)):
            if pounds(box) and field not in details:
                raise BundleCreationError(f'Specify loss_relief.{field} for the split of box {box}')
            if details.get(field, 0) > pounds(box):
                raise BundleCreationError(f'loss_relief.{field} cannot exceed box {box}')
    pre = min(net, max(0, details.get(_PRE_GAINS, 0) - details.get(_PRE_LOSSES, 0)))
    return max(0, carried - pre), net - pre


def _gain_only_allowance(main, pounds, start, end, today, details, capital, gains):
    """CTA 2010 ss269ZYA/B: use the remaining FY pool, not a daily slice."""
    mode = details['gain_only_period']
    year_end = date(start.year + (start.month >= 4), 3, 31)
    if start < _CAPITAL_REFORM or end > year_end:
        raise BundleCreationError('A gain-only period must fall within one financial year from April 2020')
    if 'qualifying_lease_credits' in details or 'insolvent_liquidation_gains' in details:
        raise BundleCreationError('A gain-only period cannot combine allowances with a statutory increase')
    # Test sources before any offset, not merely the net profit in 315.
    income = (145, 155, 170, 175, 180, 185, 190, 195, 205, 780, 790, 795, 805, 815, 820, 830)
    if not pounds(210) or main.get(172) or any(pounds(box) for box in income):
        raise BundleCreationError('A gain-only period requires a disposal and no other source of income')
    if 'annual_allowance_used' not in details:
        raise BundleCreationError('Specify loss_relief.annual_allowance_used, including earlier group claims')
    available = _ANNUAL_ALLOWANCE - details['annual_allowance_used']
    if available < 0:
        raise BundleCreationError('annual_allowance_used cannot exceed £5,000,000')
    if mode == 'alternative':
        if 'unused_capital_losses' in details:
            raise BundleCreationError('An alternative period does not use unused_capital_losses')
        limit = min(available, _period_allowance(start, end))
        allowance = details.get('deductions_allowance', limit)
        if allowance > limit:
            raise BundleCreationError(f'The alternative-period allowance cannot exceed £{limit:,}')
        return allowance

    if mode == 'provisional':
        if today > year_end:
            raise BundleCreationError('Use a gain-only claim after the financial year has ended')
    else:
        last_day = min(end.day, monthrange(end.year + 2, end.month)[1])
        deadline = date(end.year + 2, end.month, last_day)
        if not year_end < today <= deadline:
            raise BundleCreationError(f'An s269ZYA claim must be made after {year_end} and by {deadline}')
    if 'unused_capital_losses' not in details or details['unused_capital_losses'] < capital:
        raise BundleCreationError('Specify unused_capital_losses covering the carried capital losses used')
    allowance = min(available, details['unused_capital_losses'], gains)
    if details.get('deductions_allowance', allowance) != allowance:
        raise BundleCreationError(f'The gain-only deductions allowance must equal £{allowance:,}')
    return allowance


def _allowance(start, end, details, specified_profits, capital, gains):
    """Validate the declared total, not just its ordinary s269ZR/ZW component."""
    # s269ZX: only eligible rescue credits, capped at specified profits
    # (before in-year reliefs and including I-E profits).
    increase = min(details.get('qualifying_lease_credits', 0), max(0, specified_profits))
    # s269ZWA: the qualifying net gains and unused losses in an insolvent
    # winding up cannot be inferred from the company type or box 215 alone.
    if 'insolvent_liquidation_gains' in details or 'unused_capital_losses' in details:
        if start < _CAPITAL_REFORM:
            raise BundleCreationError('The insolvency increase requires a period starting from 1 April 2020')
        if 'insolvent_liquidation_gains' not in details or 'unused_capital_losses' not in details:
            raise BundleCreationError('Specify both insolvent_liquidation_gains and unused_capital_losses')
        if details['insolvent_liquidation_gains'] > gains:
            raise BundleCreationError('insolvent_liquidation_gains exceed net gains before carried losses')
        if details['unused_capital_losses'] < capital:
            raise BundleCreationError('unused_capital_losses cannot be less than the carried losses used')
        increase += min(details['insolvent_liquidation_gains'], details['unused_capital_losses'])

    limit = _period_allowance(start, end) + increase
    allowance = details.get('deductions_allowance', limit)
    if allowance > limit:
        raise BundleCreationError(f'The deductions allowance cannot exceed £{limit:,} for this period')
    if allowance < increase:
        raise BundleCreationError('deductions_allowance must include the statutory increases')
    return allowance


def _carry_backs(main, pounds, details):
    """Amounts from later periods, not the whole value of a mixed claim."""
    trading = details.get('trading_loss_carry_back')
    if trading is not None:
        if bool(trading) != bool(main.get(280)):
            raise BundleCreationError('trading_loss_carry_back must agree with box 280')
        if trading > pounds(275) or pounds(275) - trading > pounds(780):
            raise BundleCreationError('trading_loss_carry_back must reconcile with boxes 275 and 780')
    elif not main.get(280):
        trading = 0
    elif not pounds(780):
        trading = pounds(275)

    capital = details.get('capital_allowance_carry_back', 0)
    if capital > pounds(290):
        raise BundleCreationError('capital_allowance_carry_back cannot exceed box 290')

    loan = details.get('loan_deficit_carry_back')
    if loan is not None and bool(loan) != bool(main.get(172)):
        raise BundleCreationError('loan_deficit_carry_back must agree with box 172')
    if not main.get(172):
        loan = 0
    return trading, capital, loan


def _check_restriction(main, pounds, start, end, details, excluded, non_trading, ordinary, today):
    """Check the overall ceiling and feasibility of a shared allowance allocation."""
    trading_back, allowances_back, loan_back = _carry_backs(main, pounds, details)
    capital, gains = _capital_claim(pounds, start, end, details)
    mode = details.get('gain_only_period')
    if not mode and end < _REFORM:
        if details.get('qualifying_lease_credits'):
            raise BundleCreationError('The lease credit increase is not available before 1 April 2017')
        return

    # Box 850 reports excess expenses, not the in-year amount used.
    investment = pounds(225)
    trading = pounds(160) + investment
    days = (end - start).days + 1
    other = pounds(230) + capital
    general = (pounds(263) + pounds(285) + max(pounds(250) - pounds(805), 0)
               + max(pounds(265) - pounds(830), 0) + details.get('management_expenses', 0))
    claimed = trading + other + general
    if mode:
        allowance = _gain_only_allowance(main, pounds, start, end, today, details, capital, gains)
    else:
        if loan_back is None and details.get('qualifying_lease_credits'):
            raise BundleCreationError('Specify loss_relief.loan_deficit_carry_back for box 172')
        specified = pounds(235) + trading + other + (loan_back or 0) - excluded
        allowance = _allowance(start, end, details, specified, capital, gains)
    if 'management_expenses' not in details and pounds(245) and claimed + pounds(245) > allowance:
        raise BundleCreationError(
            'Specify the carried-forward part of box 245 in loss_relief.management_expenses '
            '(zero if all expenses arose this period)'
        )
    if not claimed:
        return
    if (mode not in ('claim', 'provisional') and 'deductions_allowance' not in details
            and (main.get(60) or main.get(635))):
        raise BundleCreationError('Specify the group allocation in loss_relief.deductions_allowance')
    if claimed <= allowance:
        return

    # s269ZF(5): restore only relief originating in later periods. Box
    # 170 is already net of its carry-back, unlike the gross profit inputs.
    if trading_back is None:
        raise BundleCreationError('Specify loss_relief.trading_loss_carry_back for the mixed box 275 claim')
    if loan_back is None:
        raise BundleCreationError('Specify loss_relief.loan_deficit_carry_back for box 172')
    # s269ZFB: ordinary already excludes policyholders' taxable I-E profits.
    qualifying = max(0, ordinary + claimed + trading_back + allowances_back + loan_back - excluded)
    # Only interest can move between the streams after the dividend
    # exclusion. Do not subtract the same dividend a second time in 225.
    interest = min(pounds(170), max(0, non_trading - excluded))
    trading_profit = pounds(155) + (interest if investment else 0)
    other_profit = max(0, non_trading - min(investment, interest) + capital + loan_back - excluded)

    # For a period straddling April 2017 only the post-reform share is
    # restricted. The general rule for a full period is C <= A + (P-A)/2.
    prior_days = max(0, (_REFORM - start).days)

    def required(loss, profit):
        # Minimum allowance needed for this stream, before sharing the cap.
        return max(0, 2 * loss - profit - profit * prior_days // days)

    if required(claimed, qualifying) > allowance:
        maximum = (qualifying + qualifying * prior_days // days + allowance) // 2
        raise BundleCreationError(
            f'Carried-forward losses of £{claimed:,} exceed the £{maximum:,} total deduction limit'
        )
    # Capital is a subset of non-trading profit; any allowance allocated
    # to gains counts towards the wider non-trading limit as well.
    trade_needed = required(trading, trading_profit)
    other_needed = max(required(other, other_profit), required(capital, gains))
    if trade_needed + other_needed > allowance:
        raise BundleCreationError(
            'Carried-forward losses exceed the shared trading, non-trading and capital deduction limits'
        )


def check_losses(main, pounds, start, end, details, ordinary, today):
    """Validate available income and the claims made against it, in whole pounds."""
    if details is None:
        details = {}
    if not isinstance(details, dict):
        raise BundleCreationError('loss_relief must be a mapping')
    for name, amount in details.items():
        if name not in _FIELDS:
            raise BundleCreationError(f'Unknown loss_relief field {name}')
        if name == 'gain_only_period':
            if amount not in ('claim', 'provisional', 'alternative'):
                raise BundleCreationError('gain_only_period must be claim, provisional or alternative')
            continue
        if type(amount) is not int or amount < 0:
            raise BundleCreationError(f'loss_relief.{name} must be a non-negative whole-pound amount')
    if 'gain_only_period' not in details and (
        'annual_allowance_used' in details or 'same_year_capital_losses' in details
    ):
        raise BundleCreationError('Annual capital loss details require loss_relief.gain_only_period')
    if details.get('same_year_capital_losses', 0) > max(0, pounds(215) - pounds(825)):
        raise BundleCreationError('same_year_capital_losses must be included in box 215 after box 825')
    if details.get('uk_dividends', 0) > pounds(205):
        raise BundleCreationError('loss_relief.uk_dividends cannot exceed box 205')
    if details.get('management_expenses', 0) > pounds(245):
        raise BundleCreationError('Carried management expenses cannot exceed box 245')

    investment = pounds(225)
    # The policyholders' share remains in box 315, but cannot provide
    # capacity for streamed non-trading losses (s269ZF(4)(d)).
    policyholders = pounds(315) - ordinary
    non_trading = max(0, pounds(235) - pounds(165) + investment + pounds(230) - policyholders)
    # CTA 2010 s46 covers only trade-related interest and taxable dividends.
    # Box 205 contains miscellaneous income as well as taxable UK dividends.
    # s269ZF(4)(a): exclude Part 9A distributions independently of box
    # 225. That deduction can be supported entirely by unrelated interest.
    dividends = pounds(180) + details.get('uk_dividends', 0)
    eligible = min(non_trading, pounds(170) + dividends)
    if investment > eligible:
        raise BundleCreationError(
            f'CT600 box 225 exceeds eligible non-trading interest and dividends of £{eligible}'
        )
    if pounds(230) > non_trading - investment:
        raise BundleCreationError(
            f'CT600 box 230 exceeds the remaining non-trading profits of £{non_trading - investment}'
        )
    _check_restriction(main, pounds, start, end, details, dividends, non_trading, ordinary, today)
