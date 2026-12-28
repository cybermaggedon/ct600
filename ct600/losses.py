"""Limits on carried-forward losses in a CT600 (CTA 2010 Part 7ZA)."""

from calendar import monthrange
from datetime import date

from .exceptions import BundleCreationError
from .file_operations import form_date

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
    'usable_current_capital_losses', 'usable_carried_capital_losses', 'i_e_profit',
}


def _period_allowance(start, end):
    # The allowance belongs to the company, not to each loss or financial year.
    if start.month == 2 and start.day == 29:
        anniversary = date(start.year + 1, 3, 1)
    else:
        anniversary = start.replace(year=start.year + 1)
    days = (end - max(start, _REFORM)).days + 1
    return _ANNUAL_ALLOWANCE * days // (anniversary - start).days


def _disposal_period(main, pounds, start, end):
    """Conditions shared by TCGA s2A offsets and the separate s269ZYA allowance."""
    year_end = date(start.year + (start.month >= 4), 3, 31)
    if start < _CAPITAL_REFORM or end > year_end:
        raise BundleCreationError('A gain-only period must fall within one financial year from April 2020')
    # Source eligibility is independent of the rounding used in the XML.
    income = (145, 155, 170, 175, 180, 185, 190, 195, 205, 780, 790, 795, 805, 815, 820, 830)
    if (not pounds(210, include_pence=True) or main.get(172)
            or any(pounds(b, include_pence=True) for b in income)):
        raise BundleCreationError('A gain-only period requires a disposal and no other source of income')
    return year_end


def _same_year_losses(periods, start, end, year_end, today):
    """TCGA s2A(3)–(4): excess losses from distinct disposal-only periods."""
    if not isinstance(periods, list) or not periods:
        raise BundleCreationError('same_year_capital_losses requires dated source periods')
    year_start = date(year_end.year - 1, 4, 1)
    intervals = [(start, end)]
    total = 0
    for index, period in enumerate(periods, 1):
        label = f'same_year_capital_losses row {index}'
        if not isinstance(period, dict) or period.keys() != {'start', 'end', 'amount'}:
            raise BundleCreationError(f'{label} requires start, end and amount')
        first = form_date(period['start'], label + ' start')
        last = form_date(period['end'], label + ' end')
        if not year_start <= first <= last <= min(year_end, today):
            raise BundleCreationError(f'{label} must have ended within the same financial year')
        amount = period['amount']
        if type(amount) is not int or amount <= 0:
            raise BundleCreationError(f'{label} requires a positive whole-pound amount')
        intervals.append((first, last))
        total += amount
    intervals.sort()
    previous_end = None
    for first, last in intervals:
        if previous_end is not None and first <= previous_end:
            raise BundleCreationError('same_year_capital_losses periods must not overlap each other or the return')
        previous_end = last
    return total


def _capital_claim(pounds, start, end, details, same_year):
    """Return carried losses used, gains before that use, and any declared usable pool."""
    gain_value = pounds(210, include_pence=True)
    loss_value = pounds(825, include_pence=True)
    gross = int(gain_value)
    # Box 825 includes losses that cannot be used against these disposals,
    # e.g. losses on sales to another connected person (TCGA s18).
    current = details.get('usable_current_capital_losses')
    if current is None:
        if gain_value and loss_value:
            raise BundleCreationError(
                'Specify loss_relief.usable_current_capital_losses for boxes 210 and 825'
            )
        current = 0
    if current > loss_value:
        raise BundleCreationError('usable_current_capital_losses cannot exceed box 825')
    used = pounds(215)
    current_used = min(gross, current)
    if used < current_used:
        raise BundleCreationError(f'CT600 box 215 must include £{current_used:,} of usable losses from box 825')
    if same_year > used - current_used:
        raise BundleCreationError('same_year_capital_losses must be included in box 215 after usable current losses')
    net = gross - current_used - same_year
    carried = used - current_used - same_year
    opening = details.get('unused_capital_losses')
    available = details.get('usable_carried_capital_losses', opening)
    if available is not None:
        if opening is None or available > opening:
            raise BundleCreationError('usable_carried_capital_losses must be covered by unused_capital_losses')
        if available < carried:
            raise BundleCreationError('Eligible unused_capital_losses cannot be less than the carried losses used')
    elif carried and current < min(gross, int(loss_value)):
        raise BundleCreationError('Specify unused_capital_losses to support box 215 beyond usable current losses')

    if not start < _CAPITAL_REFORM <= end:
        if _PRE_GAINS in details or _PRE_LOSSES in details:
            raise BundleCreationError('The capital split applies only to periods straddling 1 April 2020')
        if end >= _CAPITAL_REFORM:
            return carried, net, available
        pre = net
    else:
        # FA 2020 Sch 4 para 44: apply usable current losses across the
        # two parts before applying carried losses to the earlier part first.
        if carried or available or _PRE_GAINS in details or _PRE_LOSSES in details:
            for field, amount, box in ((_PRE_GAINS, gain_value, 210), (_PRE_LOSSES, current, 825)):
                if amount and field not in details:
                    raise BundleCreationError(f'Specify loss_relief.{field} for the split of box {box}')
                if details.get(field, 0) > amount:
                    raise BundleCreationError(f'loss_relief.{field} cannot exceed box {box} usable amount')
        pre = min(net, max(0, details.get(_PRE_GAINS, 0) - details.get(_PRE_LOSSES, 0)))
    if available is not None:
        if carried < min(pre, available):
            raise BundleCreationError('CT600 box 215 omits available pre-April 2020 capital losses')
        available = max(0, available - pre)
    return max(0, carried - pre), net - pre, available


def _gain_only_allowance(start, end, today, year_end, details, gains):
    """CTA 2010 ss269ZYA/B: use the remaining FY pool, not a daily slice."""
    mode = details['gain_only_period']
    if 'qualifying_lease_credits' in details or 'insolvent_liquidation_gains' in details:
        raise BundleCreationError('A gain-only period cannot combine allowances with a statutory increase')
    if 'annual_allowance_used' not in details:
        raise BundleCreationError('Specify loss_relief.annual_allowance_used, including earlier group claims')
    available = _ANNUAL_ALLOWANCE - details['annual_allowance_used']
    if available < 0:
        raise BundleCreationError('annual_allowance_used cannot exceed £5,000,000')
    if mode == 'alternative':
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
    if 'unused_capital_losses' not in details:
        raise BundleCreationError('Specify unused_capital_losses for the gain-only allowance')
    allowance = min(available, details['unused_capital_losses'], gains)
    if details.get('deductions_allowance', allowance) != allowance:
        raise BundleCreationError(f'The gain-only deductions allowance must equal £{allowance:,}')
    return allowance


def _allowance(start, end, details, specified_profits, gains):
    """Validate the declared total, not just its ordinary s269ZR/ZW component."""
    # s269ZX: only eligible rescue credits, capped at specified profits
    # (before in-year reliefs and including I-E profits).
    increase = min(details.get('qualifying_lease_credits', 0), max(0, specified_profits))
    # s269ZWA: the qualifying net gains and unused losses in an insolvent
    # winding up cannot be inferred from the company type or box 215 alone.
    if 'insolvent_liquidation_gains' in details:
        if start < _CAPITAL_REFORM:
            raise BundleCreationError('The insolvency increase requires a period starting from 1 April 2020')
        if 'unused_capital_losses' not in details:
            raise BundleCreationError('Specify unused_capital_losses for the insolvency increase')
        if details['insolvent_liquidation_gains'] > gains:
            raise BundleCreationError('insolvent_liquidation_gains exceed net gains before carried losses')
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
    elif not pounds(780, include_pence=True):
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
    mode = details.get('gain_only_period')
    same_year = 0
    if mode or 'same_year_capital_losses' in details:
        year_end = _disposal_period(main, pounds, start, end)
        if 'same_year_capital_losses' in details:
            same_year = _same_year_losses(details['same_year_capital_losses'], start, end, year_end, today)
    capital, gains, available = _capital_claim(pounds, start, end, details, same_year)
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
        allowance = _gain_only_allowance(start, end, today, year_end, details, gains)
    else:
        if loan_back is None and details.get('qualifying_lease_credits'):
            raise BundleCreationError('Specify loss_relief.loan_deficit_carry_back for box 172')
        specified = pounds(235) + trading + other + (loan_back or 0) - excluded
        allowance = _allowance(start, end, details, specified, gains)
    if 'management_expenses' not in details and pounds(245) and claimed + pounds(245) > allowance:
        raise BundleCreationError(
            'Specify the carried-forward part of box 245 in loss_relief.management_expenses '
            '(zero if all expenses arose this period)'
        )
    possible = min(available, gains) if available is not None else capital
    if ((claimed or possible) and mode not in ('claim', 'provisional') and 'deductions_allowance' not in details
            and (main.get(60) or main.get(635))):
        raise BundleCreationError('Specify the group allocation in loss_relief.deductions_allowance')
    if claimed <= allowance and capital == possible:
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

    def adjusted(profit):
        return profit + profit * prior_days // days

    def maximum(profit, allocated):
        # Relevant profit cannot be negative. An allowance can therefore
        # fund a deduction even when a Part 9A dividend is excluded.
        return allocated + max(0, adjusted(profit) - allocated) // 2

    overall = maximum(qualifying, allowance)
    if claimed > overall:
        raise BundleCreationError(
            f'Carried-forward losses of £{claimed:,} exceed the £{overall:,} total deduction limit'
        )
    # Invert s269ZB(5): either use the allowance alone or allocate just
    # enough for half the remaining trading profits to cover the balance.
    trade_needed = min(trading, max(0, 2 * trading - adjusted(trading_profit)))
    remaining = allowance - trade_needed
    if remaining < 0:
        raise BundleCreationError('Carried-forward losses exceed the shared trading deduction limit')
    other_max = maximum(other_profit, remaining)
    gains_max = maximum(gains, remaining)
    if other > other_max or capital > gains_max:
        raise BundleCreationError(
            'Carried-forward losses exceed the shared trading, non-trading and capital deduction limits'
        )
    # Check the lower bound too. Extra capital relief must fit the gains,
    # the non-trading stream *and* the overall allowance after other claims.
    required = min(possible, gains_max, other_max - pounds(230), overall - (claimed - capital))
    if capital < required:
        raise BundleCreationError(
            f'CT600 box 215 omits £{required - capital:,} of usable carried capital losses'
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
        if name == 'same_year_capital_losses':
            continue
        if type(amount) is not int or amount < 0:
            raise BundleCreationError(f'loss_relief.{name} must be a non-negative whole-pound amount')
    if 'gain_only_period' not in details and 'annual_allowance_used' in details:
        raise BundleCreationError('annual_allowance_used requires loss_relief.gain_only_period')
    if details.get('uk_dividends', 0) > pounds(205):
        raise BundleCreationError('loss_relief.uk_dividends cannot exceed box 205')
    if details.get('management_expenses', 0) > pounds(245):
        raise BundleCreationError('Carried management expenses cannot exceed box 245')

    investment = pounds(225)
    # s269ZF(4)(d) excludes ALL I-E profit for the streamed limit. Only
    # s269ZFB's overall calculation uses the policyholder share alone.
    non_trading = pounds(235) - pounds(165) + investment + pounds(230)
    if (main.get(4) == 5 and 'i_e_profit' not in details
            and (pounds(225, include_pence=True) or pounds(230, include_pence=True))):
        raise BundleCreationError('Specify loss_relief.i_e_profit for insurance boxes 225 or 230')
    if 'i_e_profit' in details:
        if main.get(4) != 5:
            raise BundleCreationError('i_e_profit requires insurance company type 5')
        ie = details['i_e_profit']
        if not pounds(315) - ordinary <= ie <= non_trading - pounds(220):
            raise BundleCreationError('i_e_profit must cover the policyholder share and fit non-trading income')
        non_trading -= ie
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
