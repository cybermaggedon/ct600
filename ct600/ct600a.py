"""CT600A: loans to participators and relief under sections 455 and 458."""

import re
import warnings
from calendar import monthrange
from datetime import date, datetime, timedelta, timezone
from decimal import (
    ROUND_HALF_EVEN,
    ROUND_HALF_UP,
    Context,
    Decimal,
    InvalidOperation,
    localcontext,
)
from math import ceil
from time import strptime

from .exceptions import BundleCreationError
from .file_operations import normalize_form_values
from .losses import check_losses

_PENNY = Decimal('0.01')
_CALCULATOR_CONTEXT = Context(prec=34, rounding=ROUND_HALF_EVEN)  # Scala BigDecimal (DECIMAL128)
_MAX_POUNDS = 99999999999
FY_PROFITS = {330: (335, 350, 365), 380: (385, 400, 415)}
_NAME = re.compile(r'''[A-Za-z0-9 ,.()/&'"!%*_+:@<>?=;\-]{2,56}''')

# CT600A is the only supplementary page we can populate. A page flag
# alone never constitutes a claim. These amounts also require that page.
_UNSUPPORTED_PAGES = {
    96: ('P', (540, 541, 663, 665, 885, 886)),
    100: ('B', (490,)),
    105: ('C', (310, 312, 856, 857, 858)),
    110: ('D', ()),
    115: ('E', ()),
    120: ('F', (200,)),
    125: ('G', ()),
    130: ('H', ()),
    135: ('I', (320, 505, 585, 590)),
    140: ('J', (65,)),
    141: ('K', (527,)),
    142: ('L', (530, 875, 880)),
    143: ('M', ()),
    144: ('N', (497,)),
}


# HMRC CT600 V3 v1.994: an overlapping return may contain qualifying
# expenditure. Opening dates therefore test box 35, closing dates box 30.
_ALLOWANCES_FROM = (
    (date(2016, 11, 23), (713, 714, 737, 738)),
    (date(2018, 10, 29), (711, 736, 771)),
    (date(2021, 4, 1), (691, 692, 693, 694, 726, 727, 741, 742, 743, 744, 751, 752, 772, 773)),
)
_ALLOWANCES_UNTIL = (
    (date(2017, 4, 1), (715, 720, 740, 745)),
    (date(2020, 4, 1), (765,)),
    # New super-deduction claims ended; disposals can still give rise
    # to balancing charges in 692 and 742.
    (date(2023, 4, 1), (691, 741, 772)),
    (date(2024, 4, 1), (721, 722, 746, 747)),
    (date(2025, 4, 1), (714, 723, 724, 727, 738, 748, 749, 752)),
    (date(2026, 4, 1), (713, 726, 737, 751)),
)


def _check_allowances(main, start, end):
    for since, boxes in _ALLOWANCES_FROM:
        if end < since:
            for box in boxes:
                if main.get(box) is not None:
                    raise BundleCreationError(f'CT600 box {box} requires a period ending on or after {since}')
    for until, boxes in _ALLOWANCES_UNTIL:
        if start >= until:
            for box in boxes:
                if main.get(box) is not None:
                    raise BundleCreationError(f'CT600 box {box} requires a period starting before {until}')
    for first, second, required in ((691, 741, 772), (693, 743, 773)):
        if (main.get(first) is not None or main.get(second) is not None) and main.get(required) is None:
            raise BundleCreationError(f'CT600 boxes {first} and {second} require box {required}')


def _check_supplements(form_values, main):
    for flag, (letter, boxes) in _UNSUPPORTED_PAGES.items():
        if main.get(flag):
            fields = ', '.join(map(str, (flag, *boxes)))
            raise BundleCreationError(f'CT600{letter} is not supported (boxes {fields})')
        for box in boxes:
            if main.get(box) is not None and not (box == 65 and main[box] is False):
                raise BundleCreationError(f'CT600{letter} is not supported (box {box} requires box {flag})')
    for box in (5, 6, 7, 8, 325, 586):
        if main.get(box) is not None and not (box <= 8 and main[box] is False):
            raise BundleCreationError(f'CT600 box {box} is unavailable: leave Northern Ireland fields blank')
    if main.get(618) and (main.get(616) or main.get(617)):
        raise BundleCreationError('CT600 box 618 conflicts with boxes 616 and 617')
    for name, values in form_values.items():
        if name not in ('ct600', 'ct600a', 'loss_relief') and values:
            raise BundleCreationError(f'Unsupported return section: {str(name).upper()}')


def _date(value, box):
    if type(value) is date:
        return value
    try:
        parsed = date(*strptime(str(value), '%Y-%m-%d')[:3])
    except ValueError:
        raise BundleCreationError(f'{box}: expected a date (YYYY-MM-DD)') from None
    if parsed.isoformat() != value:
        raise BundleCreationError(f'{box}: expected a date (YYYY-MM-DD)')
    return parsed


def _nine_months_after(end):
    # A period ending on the last day of a month keeps its month-end cutoff.
    years, month = divmod(end.month - 1 + 9, 12)
    year = end.year + years
    month += 1
    last = monthrange(year, month)[1]
    day = last if end.day == monthrange(end.year, end.month)[1] else min(end.day, last)
    return date(year, month, day)


def _within_year(start, end):
    """An accounting period cannot include the first anniversary of its start."""
    return start <= end and (end.year, end.month, end.day) < (start.year + 1, start.month, start.day)


def _rate(day):
    # The charge and both reliefs use the original advance's rate, not the
    # rate on the date it was repaid.
    if day >= date(2026, 4, 6):
        return Decimal('0.3575')
    if day >= date(2022, 4, 6):
        return Decimal('0.3375')
    if day >= date(2016, 4, 6):
        return Decimal('0.325')
    return Decimal('0.25')


def _money(value, box):
    try:
        amount = Decimal(str(value))
    except InvalidOperation:
        raise BundleCreationError(f'{box}: expected a monetary amount') from None
    if (not amount.is_finite() or not 0 <= amount < _MAX_POUNDS + 1
            or amount != amount.quantize(_PENNY)):
        raise BundleCreationError(f'{box}: expected a non-negative amount in pounds and pence')
    return amount


def _pounds(value, box):
    if value is None:
        return 0
    amount = _money(value, box)
    whole = int(amount)
    if amount != whole:
        raise BundleCreationError(f'{box}: enter whole pounds')
    return whole


def _check(values, box, expected, prefix='CT600A box A'):
    label = f'{prefix}{box}'
    if values.get(box) is not None and _money(values[box], label) != expected:
        raise BundleCreationError(f'{label} must equal {expected:.2f}')


def _at_rate(pounds, rate):
    return (pounds * rate).quantize(_PENNY, rounding=ROUND_HALF_UP)


def _loan_rates(page, total, start, end, today):
    # HMRC's online service still validates at 33.75% until 6 April 2027.
    # Never substitute that rate unless the filer supplied exactly that A20.
    if total and date(2026, 4, 6) <= end <= today < date(2027, 4, 6):
        old = _rate(date(2026, 4, 5))
        if page.get(20) is not None and _money(page[20], 'CT600A box A20') == _at_rate(total, old):
            warnings.warn(
                'CT600A uses 33.75%. For advances from 6 April 2026, amend the '
                'return after 6 April 2027 to reflect 35.75%.', stacklevel=3
            )
            return old, old
    return _rate(start), _rate(end)


def _tax(page, box, pounds, rates):
    """Return tax and the inclusive range of possible higher-rate principal in pence."""
    low, high = (_at_rate(pounds, rate) for rate in rates)
    if low == high:
        _check(page, box, low)
        return low, (0, 0)
    # The form has no loan origination dates, so the rate split cannot be inferred.
    label = f'CT600A box A{box}'
    if page.get(box) is None:
        raise BundleCreationError(f'{label} is required because the loan rate changed during the period')
    amount = _money(page[box], label)
    if not low <= amount <= high:
        raise BundleCreationError(f'{label} must be between {low:.2f} and {high:.2f}')

    # The reported account balance is whole pounds, but the advances making
    # it up can include pence. At half-up rounding a tax of T pence represents
    # any exact tax in [T - 0.5, T + 0.5). Keep every possible allocation.
    base, higher = rates
    spread = higher - base
    extra = (amount - pounds * base) * 100
    minimum = max(0, ceil((extra - Decimal('0.5')) / spread))
    maximum = min(pounds * 100, ceil((extra + Decimal('0.5')) / spread) - 1)
    return amount, (minimum, maximum)


def _rows(page, box):
    rows = page.get(box)
    if rows is None:
        return
    if not isinstance(rows, list) or (box == 10 and len(rows) > 999):
        raise BundleCreationError(f'CT600A box A{box}: expected a list of up to 999 loans')
    fields = {'name', 'amount'} if box == 10 else {'name', 'repaid', 'released', 'date'}
    fields.add('account_id')
    if box == 50:
        fields.add('period_end')
    for index, row in enumerate(rows, 1):
        label = f'CT600A box A{box} row {index}'
        if not isinstance(row, dict) or not row.keys() <= fields:
            raise BundleCreationError(f'{label}: expected fields {", ".join(sorted(fields))}')
        name = row.get('name')
        if not isinstance(name, str) or not _NAME.fullmatch(name.strip()):
            raise BundleCreationError(f'{label}: name must contain 2 to 56 HMRC-permitted characters')
        account_id = row.get('account_id')
        if account_id is not None:
            if type(account_id) not in (int, str) or not str(account_id).strip():
                raise BundleCreationError(f'{label}: account_id must be a non-empty string or integer')
            account_id = str(account_id).strip()
        yield label, name.strip(), account_id, row


def _relief(page, box, end, cutoff, today, rates, balances):
    """Build either A25–A45 (early) or A50–A70 (later relief due now)."""
    payments = {}
    releases = []
    for label, name, account_id, row in _rows(page, box):
        paid = _money(row['repaid'], label + ' repaid') if row.get('repaid') is not None else 0
        written = _pounds(row.get('released'), label + ' released')
        if not paid and not written:
            raise BundleCreationError(f'{label}: enter an amount repaid or released')
        when = _date(row.get('date'), label)
        if when <= end or when > today:
            raise BundleCreationError(f'{label}: date must be after box 35 and not in the future')
        if (when <= cutoff) != (box == 25):
            raise BundleCreationError(f'{label}: use A25 through {cutoff} and A50 for later relief due now')
        if box == 50:
            period_end = _date(row.get('period_end'), label + ' period_end')
            if not _within_year(when, period_end):
                raise BundleCreationError(f'{label}: period_end must close a period containing the repayment')
            # CTA 2010 s458(5): the second nine-month clock starts at the
            # end of the repayment period, not the date of the payment.
            due_on = _nine_months_after(period_end) + timedelta(days=1)
            if today < due_on:
                raise BundleCreationError(f'{label}: relief is not available until {due_on}')
        # CTA 2010 s458(3) runs from the financial year of the payment,
        # release or write-off, irrespective of the company's year end.
        deadline = date(when.year + (4 if when.month <= 3 else 5), 3, 31)
        if today > deadline:
            raise BundleCreationError(f'{label}: the relief claim deadline was {deadline}')

        # A25 and A50 share the same exact account balance. Only the amounts
        # reported in the XML are truncated, never the ledger debits.
        accounts = balances.get(name)
        if not accounts or account_id not in accounts:
            raise BundleCreationError(f'{label}: name and account_id must match an A10 account')
        if paid + written > accounts[account_id]:
            raise BundleCreationError(f'{label}: relief exceeds the outstanding A10 balance for {name}')
        accounts[account_id] -= paid + written

        # HMRC wants one repayment total and the latest date per account.
        if paid:
            key = name, account_id
            previous, latest = payments.get(key, (0, when))
            payments[key] = previous + paid, max(latest, when)
        if written:
            releases.append((name, written, when))

    if len(payments) + len(releases) > 999:
        raise BundleCreationError(f'CT600A box A{box}: at most 999 reportable rows')
    loans = []

    def add(name, field, amount, when):
        loans.append({'Name': name, field: f'{amount}.00', 'Date': when.isoformat()})

    repaid = released = 0
    for (name, _), (paid, latest) in payments.items():
        # Only discard pence once, after adding the eligible payments.
        whole = int(paid)
        if not whole:
            raise BundleCreationError(f'CT600A box A{box}: repayments for {name} total less than £1')
        add(name, 'AmountRepaid', whole, latest)
        repaid += whole
    for name, written, when in releases:
        add(name, 'AmountReleasedOrWrittenOff', written, when)
        released += written

    total = repaid + released
    _check(page, box + 5, repaid)
    _check(page, box + 10, released)
    _check(page, box + 15, total)
    due, high_range = _tax(page, box + 20, total, rates)
    if not loans:
        return None, total, due, high_range
    section = {'Loan': loans}
    if repaid:
        section['TotalAmountRepaid'] = f'{repaid}.00'
    if released:
        section['TotalAmountReleasedOrWritten'] = f'{released}.00'
    section['TotalLoans'] = f'{total}.00'
    section['ReliefDue'] = f'{due:.2f}'
    return section, total, due, high_range


def _return_period(main, today):
    """Validate the return header even when there are no financial-year rows."""
    company = main.get(4)
    if type(company) is not int or not 0 <= company <= 11:
        raise BundleCreationError('CT600 box 4 must be a company type from 0 to 11')
    start = _date(main.get(30), 'CT600 box 30')
    end = _date(main.get(35), 'CT600 box 35')
    if not _within_year(start, end):
        raise BundleCreationError('CT600 boxes 30 and 35 must describe a period of at most 12 months')
    if start < date(2015, 4, 1) or start >= today:
        raise BundleCreationError('CT600 box 30 must be on or after 1 April 2015 and before today')
    if end > today and company != 3:
        raise BundleCreationError('CT600 box 35 cannot be in the future except for company type 3')
    return start, end


def _associated_companies(main, start, end):
    """Check CT600 boxes 326–329 and the historical quarterly-payer count."""
    for box in (329, 630, 631):
        if main.get(box) is not None and not isinstance(main[box], bool):
            raise BundleCreationError(f'CT600 box {box} must be true or false')
    if main.get(630) and main.get(631):
        raise BundleCreationError('CT600 boxes 630 and 631 cannot both be ticked')
    quarterly = main.get(630) or main.get(631)
    for box in (326, 327, 328):
        count = main.get(box)
        if count is not None and (type(count) is not int or count < 0):
            raise BundleCreationError(f'CT600 box {box} must be a non-negative integer')
    period = main.get(326) is not None
    first = main.get(327) is not None
    second = main.get(328) is not None
    if period and (first or second):
        raise BundleCreationError('CT600 box 326 cannot be combined with boxes 327 or 328')
    if first != second:
        raise BundleCreationError('CT600 boxes 327 and 328 must be supplied together')

    change = date(2023, 4, 1)
    if end < change:
        if period or first or main.get(329):
            raise BundleCreationError('CT600 boxes 326–329 require a period ending on or after 1 April 2023')
        if quarterly:
            count = main.get(625)
            if type(count) is not int or not 1 <= count <= 9999999999:
                raise BundleCreationError('Quarterly payers must include the company in CT600 box 625')
        elif main.get(625) is not None:
            raise BundleCreationError('CT600 box 625 is only for quarterly instalment payers')
        return False

    if main.get(625) is not None:
        raise BundleCreationError('CT600 box 625 must be blank for periods ending from 1 April 2023')
    if quarterly and not period:
        raise BundleCreationError('Quarterly instalment payers must use CT600 box 326, not 327 and 328')
    # The limits changed on 1 April 2023. A change of count alone does not
    # justify separate figures where the limits stayed the same (CTM03956).
    if first and (start >= change or main[327] == main[328]):
        raise BundleCreationError(
            'CT600 boxes 327 and 328 require different counts across a change in limits '
            'on 1 April 2023; otherwise use box 326'
        )
    if main.get(329):
        if not (period or first):
            raise BundleCreationError('CT600 box 329 requires box 326 or both boxes 327 and 328')
        if main.get(4) not in (0, 4, 5, 6, 7, 8):
            raise BundleCreationError('CT600 box 329 is not available for this company type')
    return period or first


def _profit_totals(main):
    """Use the whole pounds HMRC sees, including when a source has pence."""
    totals = {}

    def pounds(box):
        if box in totals:
            return totals[box]
        value = main.get(box)
        return 0 if value is None else int(_money(value, f'CT600 box {box}'))

    def subtotal(box, sources, deductions=()):
        if main.get(box) is None and not any(
            b in totals or main.get(b) is not None for b in sources + deductions
        ):
            return
        expected = sum(map(pounds, sources)) - sum(map(pounds, deductions))
        if expected < 0:
            raise BundleCreationError(f'CT600 deductions exceed the profits available for box {box}')
        if main.get(box) is not None and pounds(box) != expected:
            raise BundleCreationError(f'CT600 box {box} must equal {expected} in whole pounds')
        totals[box] = expected

    subtotal(165, (155,), (160,))
    # TCGA 1992 s2A: usable current losses have priority over earlier losses.
    current_losses = min(pounds(210), pounds(825))
    if pounds(215) < current_losses:
        raise BundleCreationError(
            f'CT600 box 215 must include £{current_losses:,} of current capital losses from box 825'
        )
    subtotal(220, (210,), (215,))

    # Both are single net results (CTA 2009 ss301 and 751). Check before
    # truncation so even a positive amount below £1 cannot have both signs.
    for gain, loss in ((170, 795), (195, 830)):
        if (main.get(gain) and main.get(loss) and _money(main[gain], f'CT600 box {gain}')
                and _money(main[loss], f'CT600 box {loss}')):
            raise BundleCreationError(f'CT600 boxes {gain} and {loss} cannot both report a positive amount')
    # Box 200 is excluded because CT600F is unsupported.
    non_trading = (170, 175, 180, 185, 190, 195, 205, 220)
    subtotal(235, (165, *non_trading), (225, 230))

    # Box 263 is carried forward. Only 260 draws on this period's deficit.
    if pounds(260) > pounds(795):
        raise BundleCreationError('CT600 box 260 cannot exceed the current-period deficit in box 795')

    for flag in (172, 280):
        if main.get(flag) is not None and not isinstance(main[flag], bool):
            raise BundleCreationError(f'CT600 box {flag} must be true or false')
    if main.get(172) and (main.get(170) is None or pounds(795)):
        raise BundleCreationError('CT600 box 172 requires a net profit in 170 and no deficit in 795')
    carry_back = main.get(280)
    trading_losses = pounds(275)
    if carry_back and not trading_losses:
        raise BundleCreationError('CT600 box 280 requires a positive trading loss in box 275')
    if not carry_back and trading_losses > pounds(780):
        raise BundleCreationError('CT600 box 275 cannot exceed box 780 without a carry-back in box 280')
    subtotal(295, (240, 245, 250, 255, 260, 263, 265, 275, 285, 290))
    subtotal(300, (235,), (295,))
    # 310 and 312 require CT600C and are rejected before this calculation.
    subtotal(315, (300,), (305,))
    totals.setdefault(315, 0)
    return totals, pounds


def _profit_limits(main, year, days, fy_days, profits):
    """Return small-profits eligibility and relief in pence for one FY.

    Preserve the order of HMRC's Scala MarginalRateComputation, including
    the intermediate DECIMAL128 ratios. Reassociating the formula can change
    which way a half-penny rounds.
    """
    associates = main.get(326)
    if associates is None:
        # Split counts can only straddle 1 April 2023; this is the later FY.
        associates = main[328]
    distributions = _pounds(main.get(620), 'CT600 box 620')
    augmented = profits + distributions
    year_length = max(days, (date(year + 1, 4, 1) - date(year, 4, 1)).days)
    companies = 1 + associates
    annualised = augmented * year_length * companies
    if annualised <= 50000 * days:
        return True, 0
    if annualised >= 250000 * days:
        return False, 0
    with localcontext(_CALCULATOR_CONTEXT):
        share = Decimal(fy_days) / days
        adjusted_profit = profits * share
        adjusted_augmented = adjusted_profit + distributions * share
        upper = 250000 * (Decimal(fy_days) / year_length) / companies
        relief = Decimal('0.015') * (upper - adjusted_augmented) * (adjusted_profit / adjusted_augmented)
        return False, int(relief.quantize(_PENNY, rounding=ROUND_HALF_UP) * 100)


def _corporation_rates(company, year, small):
    """The rate belongs to the FY share. Box 435 is a return-wide total."""
    if company == 1:
        return {20}  # Unit trusts and open-ended investment companies.
    if year < 2017:
        rates = {20}
    elif year < 2023 or small:
        rates = {19}
    else:
        rates = {25}
    if company == 5:
        rates.add(20)  # Insurance policyholders' share, not ordinary trading profits.
    return rates


def _first_share(amount, first_days, days):
    """HMRC 9198: round the first year's share half up, assign the remainder to FY2."""
    return (amount * first_days + days // 2) // days


def _financial_year_taxes(main, start, end, profits):
    """Check whole-pound FY shares before combining each year's rated rows."""
    associated = _associated_companies(main, start, end)
    if not main.get(330):
        if profits or associated or main.get(380) or main.get(435) or any(
            main.get(b) or main.get(b + 10) for rows in FY_PROFITS.values() for b in rows
        ):
            raise BundleCreationError('CT600 box 330 and a rated first-year row are required')
        return {}, 0, 0

    if main.get(435):
        if end >= date(2023, 4, 1) and not main.get(329):
            raise BundleCreationError('CT600 marginal relief in box 435 requires box 329')
        if end < date(2023, 4, 1):
            raise BundleCreationError('CT600 box 435 before April 2023 requires unsupported CT600I')
    first_year = start.year - (start.month < 4)
    boundary = date(first_year + 1, 3, 31)
    split = end > boundary
    days = (end - start).days + 1
    first_days = (min(end, boundary) - start).days + 1
    first_share = _first_share(profits, first_days, days)
    # FA 2012 s102(5) excludes the policyholders' share from both N and A.
    # It remains in box 315 and is taxed at its own rate. Read both years'
    # shares before testing the limits for either year.
    relief_profits = profits
    first_ordinary = first_share
    years = []
    for year, rows in FY_PROFITS.items():
        expected = first_share if year == 330 else profits - first_share
        applicable = year == 330 or split
        expected_year = first_year if year == 330 else first_year + 1
        count = first_days if year == 330 else days - first_days
        year_profit = 0
        details = []
        for box in rows:
            rate_box, tax_box = box + 5, box + 10
            raw_profit = main.get(box)
            rate = main.get(rate_box)
            required_zero = applicable and not expected and raw_profit == 0 and rate and main.get(year)
            if not raw_profit and not main.get(tax_box) and not required_zero:
                continue
            if not applicable:
                raise BundleCreationError('CT600 financial year two falls outside the return period')
            if str(main.get(year)) != str(expected_year):
                raise BundleCreationError(f'CT600 box {year} must be {expected_year} for the return period')
            if raw_profit is None:
                raise BundleCreationError(f'CT600 box {box} is required for box {tax_box}')
            profit = int(_money(raw_profit, f'CT600 box {box}'))
            percentage = _money(rate, f'CT600 box {rate_box}')
            if percentage == 30:
                raise BundleCreationError(
                    f'CT600 box {rate_box}: 30% for FY {expected_year} requires unsupported CT600I'
                )
            if main[4] == 5 and expected_year >= 2017 and percentage == 20:
                relief_profits -= profit
                if year == 330:
                    first_ordinary -= profit
            year_profit += profit
            details.append((box, profit, percentage))
        if year_profit != expected:
            raise BundleCreationError(
                f'CT600 box {year}: expected £{expected} of box 315 for {count}/{days} days, '
                f'got £{year_profit}'
            )
        if details:
            years.append((expected_year, count, details))
        elif (profits and split) or (year == 330 and associated):
            raise BundleCreationError(f'CT600 box {year} requires a rated row even for zero profit')
    if years and years[0][0] != first_year:
        raise BundleCreationError('CT600 financial year two requires financial year one')

    # From FY2017 the policyholder rate is distinguishable from the main
    # rate. Apportion ordinary profits independently, leaving any whole-
    # pound rounding residue in the policyholders' share of each FY.
    if split and first_year >= 2017 and main[4] == 5:
        expected = _first_share(relief_profits, first_days, days)
        if first_ordinary != expected:
            raise BundleCreationError(
                f'CT600 insurance: expected £{expected} of ordinary profits in FY {first_year} '
                f'for {first_days}/{days} days, got £{first_ordinary}'
            )

    taxes = {}
    relief_pence = 0
    for year, count, details in years:
        small = False
        if year >= 2023 and main.get(329):
            small, relief = _profit_limits(main, year, days, count, relief_profits)
            relief_pence += relief
        rates = _corporation_rates(main[4], year, small)
        for box, profit, percentage in details:
            rate_box, tax_box = box + 5, box + 10
            if percentage not in rates:
                allowed = ', '.join(f'{rate}%' for rate in sorted(rates))
                raise BundleCreationError(
                    f'CT600 box {rate_box}: {percentage}% is not applicable for FY {year} '
                    f'and company type {main[4]}; expected {allowed}'
                )
            tax = _at_rate(profit, percentage / 100)
            _check(main, tax_box, tax, 'CT600 box ')
            taxes[tax_box] = tax
    return taxes, relief_pence, relief_profits


def _main_tax(main, start, end, loss_relief, today, payable=None):
    profits, pounds = _profit_totals(main)
    totals, relief_pence, ordinary = _financial_year_taxes(main, start, end, profits[315])
    if loss_relief is not None or any(main.get(b) for b in (160, 215, 225, 230, 245, 250, 263, 265, 285)):
        check_losses(main, pounds, start, end, loss_relief, ordinary, today)

    def amount(box):
        if box in totals:
            return totals[box]
        value = main.get(box)
        return _money(value, f'CT600 box {box}') if value is not None else Decimal(0)

    def subtotal(box, components, deductions=()):
        if main.get(box) is None and not any(
            main.get(b) is not None or b in totals for b in components + deductions
        ):
            return
        value = sum(map(amount, components)) - sum(map(amount, deductions))
        if value < 0:
            raise BundleCreationError(f'CT600 box {box} cannot be negative')
        _check(main, box, value, 'CT600 box ')
        totals[box] = value

    # The sum of an empty schedule is zero. Never use an entered 430 as
    # the source of gross tax when there are no tax rows (HMRC 9214).
    subtotal(430, tuple(totals))
    # The income subtotals must not contribute to the sum of the FY taxes.
    totals.update(profits)
    gross = amount(430)
    relief = amount(435)
    if relief and relief >= gross:
        raise BundleCreationError('CT600 marginal relief in box 435 must be less than box 430')
    if relief * 100 != relief_pence:
        raise BundleCreationError(
            f'CT600 box 435 must equal the marginal relief due of £{relief_pence * _PENNY:.2f}'
        )
    totals[440] = gross - relief
    _check(main, 440, totals[440], 'CT600 box ')
    subtotal(470, (445, 450, 465))
    levies = (495, 496)
    if main.get(500) is not None or any(main.get(b) for b in levies):
        subtotal(500, levies)
    if any(main.get(b) is not None for b in (471, 472, 473, 474)):
        # CJRSreceived is mandatory whenever this XML group is present.
        totals[471] = amount(471)
        if totals[471] < amount(472) + amount(473):
            raise BundleCreationError('CT600 box 471 cannot be less than boxes 472 and 473 combined')
    subtotal(526, (471, 474), (472, 473))
    # All sources of 545 require unsupported CT600L or CT600P.
    subtotal(545, ())
    subtotal(560, (550, 555))

    net = totals[440] - amount(470)
    if net < 0:
        raise BundleCreationError('CT600 box 470 cannot exceed box 440')
    assessment = {}
    if payable is None:
        if main.get(475) is None and amount(440) > 0:
            raise BundleCreationError('CT600 box 475 is required when box 440 is positive')
        _check(main, 475, net, 'CT600 box ')
        subtotal(510, (475, 500, 501))
        charge = amount(510)
    else:
        charge = net + payable + amount(500) + amount(501)
        assessment.update({475: net, 480: payable, 510: charge})

    balance = charge - amount(515)
    assessed = max(balance, 0)
    assessment[525] = assessed
    if payable is not None or 526 in totals or main.get(528) is not None:
        assessment[528] = assessed + amount(526)
    if balance < 0:
        assessment[520] = -balance
    elif main.get(520) is not None:
        raise BundleCreationError('CT600 box 520 must be blank when 515 does not exceed 510')

    # Each credit offsets only the assessment left after the previous credit.
    # Derive the payable amounts from the new assessment, not stale user totals.
    if start > date(2020, 3, 31) and any(main.get(b) is not None for b in (565, 580, 895)):
        raise BundleCreationError('CT600 boxes 565, 580 and 895 require a period starting before April 2020')
    remaining = assessed
    for credit, surplus in ((545, 570), (560, 575), (565, 580)):
        remaining -= amount(credit)
        if remaining < 0 or main.get(surplus) is not None:
            assessment[surplus] = max(-remaining, 0)
        remaining = max(remaining, 0)

    for box, value in assessment.items():
        _check(main, box, value, 'CT600 box ')
    totals.update(assessment)
    if amount(555) > assessed:
        raise BundleCreationError('CT600 box 555 cannot exceed box 525')

    paid = amount(595)
    outstanding = remaining - paid - sum(totals.get(b, 0) for b in (570, 575, 580))
    for box, value in ((600, outstanding), (605, -outstanding)):
        if main.get(box) is not None:
            if value < 0:
                raise BundleCreationError(f'CT600 box {box} must be blank')
            _check(main, box, value, 'CT600 box ')

    # Repayment requests must match their source, and cannot be zero in XML.
    refunds = {865: paid - remaining, 870: -balance,
               890: totals.get(575, 0), 895: totals.get(580, 0)}
    for box, value in refunds.items():
        if main.get(box) is not None:
            if value <= 0:
                raise BundleCreationError(f'CT600 box {box} must be blank')
            _check(main, box, value, 'CT600 box ')
    if main.get(865) is not None:
        totals[605] = -outstanding
    return {box: f'{value:.2f}' for box, value in totals.items()}


def prepare_ct600a(form_values, *, today=None):
    """Return the ordered LoansByCloseCompanies fields and linked CT600 tax boxes."""
    form_values = normalize_form_values(form_values)
    main = form_values['ct600']
    if today is None:
        today = datetime.now(timezone.utc).date()
    start, end = _return_period(main, today)
    _check_supplements(form_values, main)
    _check_allowances(main, start, end)
    if main.get(502) is not None or main.get(987) is not None:
        raise BundleCreationError('CT600 boxes 502 and 987 (Electricity Generator Levy) are not supported')
    if main.get(535) is not None:
        raise BundleCreationError('CT600 box 535 must be blank (HMRC rule 9141)')
    page = form_values.get('ct600a')
    if page is not None and not isinstance(page, dict):
        raise BundleCreationError('ct600a must be a mapping of CT600A box numbers')
    if not page or all(value is None for value in page.values()):
        if main.get(95) or main.get(480) is not None or main.get(485):
            raise BundleCreationError('CT600 boxes 95, 480 and 485 require a completed ct600a section')
        return {}, _main_tax(main, start, end, form_values.get('loss_relief'), today)
    if main.get(95) is not None and main[95] is not True:
        raise BundleCreationError('CT600 box 95 must be true when supplying CT600A')
    for box in page:
        if box not in range(5, 81, 5):
            raise BundleCreationError(f'Unknown CT600A box {box}')
    if not isinstance(page.get(5), bool):
        raise BundleCreationError('CT600A box A5 must be true or false')
    result = {'BeforeEndPeriod': 'yes' if page[5] else 'no'}
    balances = {}
    loans = []
    total = 0
    exact_total = Decimal(0)
    for label, name, account_id, row in _rows(page, 10):
        amount = _money(row.get('amount'), label + ' amount')
        whole = int(amount)
        if not whole:
            raise BundleCreationError(f'{label}: loan amount must be positive and at least £1')
        accounts = balances.setdefault(name, {})
        if account_id in accounts or (accounts and (account_id is None or None in accounts)):
            raise BundleCreationError(f'{label}: each A10 account for {name} needs a distinct account_id')
        accounts[account_id] = amount
        exact_total += amount
        total += whole
        loans.append({'Name': name, 'AmountOfLoan': f'{whole}.00'})
    _check(page, 15, total)
    rates = _loan_rates(page, total, start, end, today)
    charge, advanced_high = _tax(page, 20, total, rates)
    if charge and rates[1] == Decimal('0.3575') and today < date(2027, 4, 6):
        warnings.warn(
            'HMRC cannot accept the statutory 35.75% CT600A rate before 6 April 2027 '
            '(errors 9466/9469). For an interim filing enter A20 at 33.75% and '
            'amend the return after the service update.', stacklevel=2
        )
    if loans:
        result['LoansInformation'] = {
            'Loan': loans, 'TotalLoans': f'{total}.00', 'TaxChargeable': f'{charge:.2f}'
        }

    cutoff = _nine_months_after(end)
    early, early_total, relief, early_high = _relief(page, 25, end, cutoff, today, rates, balances)
    late, late_total, later_relief, late_high = _relief(page, 50, end, cutoff, today, rates, balances)
    if rates[0] != rates[1]:
        # The intervals must permit an allocation where the higher-rate
        # principal left after both claims fits in the outstanding balance.
        least_claimed = early_high[0] + late_high[0]
        most_claimed = early_high[1] + late_high[1]
        unclaimed = 100 * (total - early_total - late_total)
        if least_claimed > advanced_high[1] or most_claimed + unclaimed < advanced_high[0]:
            raise BundleCreationError('CT600A A45 and A70 must use the same rate allocation as A20')
    if early:
        result['ReliefEarlierThan'] = early
    if late:
        result['LoanLaterReliefNow'] = late
    if main.get(485) is not None and main[485] is not bool(late):
        raise BundleCreationError('CT600 box 485 must be ticked only when CT600A box A70 is completed')

    # A15 sums the whole-pound rows. A75 rounds the aggregate only once,
    # including any earlier periods and before post-period repayments.
    current_loans = int(exact_total)
    outstanding = current_loans if page.get(75) is None else _pounds(page[75], 'CT600A box A75')
    if not current_loans <= outstanding <= _MAX_POUNDS:
        raise BundleCreationError('CT600A box A75 must cover the aggregate A10 balance and be at most 11 digits')
    if outstanding:
        result['TotalLoansOutstanding'] = f'{outstanding}.00'
    # Separate half-penny rounding of the two reliefs can exceed A20 by a penny.
    payable = max(charge - relief - later_relief, Decimal(0))
    _check(page, 80, payable)
    result['TaxPayable'] = f'{payable:.2f}'
    return result, _main_tax(main, start, end, form_values.get('loss_relief'), today, payable)
