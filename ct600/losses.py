"""Limits on carried-forward losses in a CT600 (CTA 2010 Part 7ZA)."""

from datetime import date

from .exceptions import BundleCreationError

_REFORM = date(2017, 4, 1)
_CAPITAL_REFORM = date(2020, 4, 1)
_ANNUAL_ALLOWANCE = 5_000_000


def _period_allowance(start, end):
    # The allowance belongs to the company, not to each loss or financial year.
    if start.month == 2 and start.day == 29:
        anniversary = date(start.year + 1, 3, 1)
    else:
        anniversary = start.replace(year=start.year + 1)
    days = (end - max(start, _REFORM)).days + 1
    return _ANNUAL_ALLOWANCE * days // (anniversary - start).days


def _check_restriction(main, pounds, start, end, details, eligible, non_trading):
    """Check the overall ceiling and feasibility of a shared allowance allocation."""
    if end < _REFORM:
        return

    # In-year capital, property and intangible losses are used before earlier
    # losses. Box 850 reports *excess* expenses, not the in-year amount used.
    investment = pounds(225)
    trading = pounds(160) + investment
    capital = max(pounds(215) - pounds(825), 0)
    days = (end - start).days + 1
    capital_days = max(0, (end - max(start, _CAPITAL_REFORM)).days + 1)
    capital = capital * capital_days // days
    other = pounds(230) + capital
    general = (pounds(263) + pounds(285) + max(pounds(250) - pounds(805), 0)
               + max(pounds(265) - pounds(830), 0) + details.get('management_expenses', 0))
    claimed = trading + other + general
    limit = _period_allowance(start, end)
    allowance = details.get('deductions_allowance', limit)
    if allowance > limit:
        raise BundleCreationError(f'The deductions allowance cannot exceed £{limit:,} for this period')
    if 'management_expenses' not in details and pounds(245) and claimed + pounds(245) > allowance:
        raise BundleCreationError(
            'Specify the carried-forward part of box 245 in loss_relief.management_expenses '
            '(zero if all expenses arose this period)'
        )
    if not claimed:
        return
    if 'deductions_allowance' not in details and (main.get(60) or main.get(635)):
        raise BundleCreationError('Specify the group allocation in loss_relief.deductions_allowance')
    if claimed <= allowance:
        return

    # Section 269ZF: add back carried deductions and carry-backs, but not
    # in-year reliefs. Distributions within CTA 2009 Part 9A are excluded.
    dividends = pounds(180) + details.get('uk_dividends', 0)
    excluded = max(0, dividends - investment)
    carry_back = pounds(275) if main.get(280) else 0
    qualifying = max(0, pounds(315) + claimed + carry_back - excluded)
    # For an s46 claim the eligible investment income counts towards the
    # trading stream. The overall limit still counts each pound only once.
    trading_profit = pounds(155) + (eligible if investment else 0)
    other_profit = max(0, non_trading - investment + capital - excluded)
    gains = pounds(220) * capital_days // days + capital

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


def check_losses(main, pounds, start, end, details):
    """Validate available income and the claims made against it, in whole pounds."""
    if details is None:
        details = {}
    if not isinstance(details, dict):
        raise BundleCreationError('loss_relief must be a mapping')
    for name, amount in details.items():
        if name not in ('deductions_allowance', 'management_expenses', 'uk_dividends'):
            raise BundleCreationError(f'Unknown loss_relief field {name}')
        if type(amount) is not int or amount < 0:
            raise BundleCreationError(f'loss_relief.{name} must be a non-negative whole-pound amount')
    if details.get('uk_dividends', 0) > pounds(205):
        raise BundleCreationError('loss_relief.uk_dividends cannot exceed box 205')
    if details.get('management_expenses', 0) > pounds(245):
        raise BundleCreationError('Carried management expenses cannot exceed box 245')

    investment = pounds(225)
    # CTA 2010 s46 covers only trade-related interest and taxable dividends.
    # Box 205 contains miscellaneous income as well as taxable UK dividends.
    eligible = pounds(170) + pounds(180) + details.get('uk_dividends', 0)
    if investment > eligible:
        raise BundleCreationError(
            f'CT600 box 225 exceeds eligible non-trading interest and dividends of £{eligible}'
        )
    # Box 235 is already checked. Undo the offsets to recover the full
    # non-trading pool (including net gains), without counting 165 twice.
    non_trading = pounds(235) - pounds(165) + investment + pounds(230)
    if pounds(230) > non_trading - investment:
        raise BundleCreationError(
            f'CT600 box 230 exceeds the remaining non-trading profits of £{non_trading - investment}'
        )
    _check_restriction(main, pounds, start, end, details, eligible, non_trading)
