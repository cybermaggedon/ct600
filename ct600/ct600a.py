"""CT600A: loans to participators and relief under sections 455 and 458."""

import re
import warnings
from calendar import monthrange
from datetime import date, datetime, timezone
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from time import strptime

from .exceptions import BundleCreationError

_PENNY = Decimal('0.01')
_MAX_POUNDS = 99999999999
_NAME = re.compile(r'''[A-Za-z0-9 ,.()/&'"!%*_+:@<>?=;\-]{2,56}''')


def _date(value, box):
    if type(value) is date:
        return value
    try:
        return date(*strptime(str(value), '%Y-%m-%d')[:3])
    except ValueError:
        raise BundleCreationError(f'{box}: expected a date (YYYY-MM-DD)') from None


def _nine_months_after(end):
    # A period ending on the last day of a month keeps its month-end cutoff.
    years, month = divmod(end.month - 1 + 9, 12)
    year = end.year + years
    month += 1
    last = monthrange(year, month)[1]
    day = last if end.day == monthrange(end.year, end.month)[1] else min(end.day, last)
    return date(year, month, day)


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
    low, high = (_at_rate(pounds, rate) for rate in rates)
    if low == high:
        _check(page, box, low)
        return low
    # The form has no loan origination dates, so the rate split cannot be inferred.
    label = f'CT600A box A{box}'
    if page.get(box) is None:
        raise BundleCreationError(f'{label} is required because the loan rate changed during the period')
    amount = _money(page[box], label)
    if not low <= amount <= high:
        raise BundleCreationError(f'{label} must be between {low:.2f} and {high:.2f}')
    return amount


def _rows(page, box):
    rows = page.get(box)
    if rows is None:
        return
    if not isinstance(rows, list) or len(rows) > 999:
        raise BundleCreationError(f'CT600A box A{box}: expected a list of up to 999 loans')
    fields = {'name', 'amount'} if box == 10 else {'name', 'repaid', 'released', 'date'}
    for index, row in enumerate(rows, 1):
        label = f'CT600A box A{box} row {index}'
        if not isinstance(row, dict) or not row.keys() <= fields:
            raise BundleCreationError(f'{label}: expected fields {", ".join(sorted(fields))}')
        name = row.get('name')
        if not isinstance(name, str) or not _NAME.fullmatch(name.strip()):
            raise BundleCreationError(f'{label}: name must contain 2 to 56 HMRC-permitted characters')
        yield label, name.strip(), row


def _relief(page, box, end, cutoff, today, rates, balances):
    """Build either A25–A45 (early) or A50–A70 (later relief due now)."""
    loans = []
    repaid = released = 0
    for label, name, row in _rows(page, box):
        paid = _pounds(row.get('repaid'), label + ' repaid')
        written = _pounds(row.get('released'), label + ' released')
        if not paid and not written:
            raise BundleCreationError(f'{label}: enter an amount repaid or released')
        if paid + written > balances.get(name, 0):
            raise BundleCreationError(f'{label}: relief exceeds the outstanding A10 loans for {name}')
        balances[name] -= paid + written
        when = _date(row.get('date'), label)
        if when <= end or when > today:
            raise BundleCreationError(f'{label}: date must be after box 35 and not in the future')
        if (when <= cutoff) != (box == 25):
            raise BundleCreationError(f'{label}: use A25 through {cutoff} and A50 for later relief due now')
        loan = {'Name': name}
        if paid:
            loan['AmountRepaid'] = f'{paid}.00'
        if written:
            loan['AmountReleasedOrWrittenOff'] = f'{written}.00'
        loan['Date'] = when.isoformat()
        loans.append(loan)
        repaid += paid
        released += written

    total = repaid + released
    _check(page, box + 5, repaid)
    _check(page, box + 10, released)
    _check(page, box + 15, total)
    due = _tax(page, box + 20, total, rates)
    if not loans:
        return None, due
    section = {'Loan': loans}
    if repaid:
        section['TotalAmountRepaid'] = f'{repaid}.00'
    if released:
        section['TotalAmountReleasedOrWritten'] = f'{released}.00'
    section['TotalLoans'] = f'{total}.00'
    section['ReliefDue'] = f'{due:.2f}'
    return section, due


def _main_tax(main, payable):
    """Include A80 once. Never silently overwrite a conflicting self-assessment."""
    def amount(box):
        value = main.get(box)
        return _money(value, f'CT600 box {box}') if value is not None else Decimal(0)

    net = amount(475) if main.get(475) is not None else amount(440) - amount(470)
    charge = net + payable + amount(500) + amount(501) + amount(502) + amount(505)
    balance = charge - amount(515)
    assessed = max(balance, 0)
    totals = {480: payable, 510: charge, 525: assessed, 528: assessed + amount(526) + amount(527)}
    for box, value in totals.items():
        _check(main, box, value, 'CT600 box ')
    outstanding = assessed - amount(545) - amount(560) - amount(565) - amount(595)
    for box, value in ((520, -balance), (600, outstanding), (605, -outstanding)):
        if main.get(box) is not None:
            if value < 0:
                raise BundleCreationError(f'CT600 box {box} must be blank')
            _check(main, box, value, 'CT600 box ')
    return {box: f'{value:.2f}' for box, value in totals.items()}


def prepare_ct600a(form_values, *, today=None):
    """Return the ordered LoansByCloseCompanies fields and linked CT600 tax boxes."""
    main = form_values['ct600']
    page = form_values.get('ct600a')
    if page is not None and not isinstance(page, dict):
        raise BundleCreationError('ct600a must be a mapping of CT600A box numbers')
    if not page or all(value is None for value in page.values()):
        if main.get(95) or main.get(480) is not None or main.get(485):
            raise BundleCreationError('CT600 boxes 95, 480 and 485 require a completed ct600a section')
        return {}, {}
    if main.get(95) is not None and main[95] is not True:
        raise BundleCreationError('CT600 box 95 must be true when supplying CT600A')
    for box in page:
        if box not in range(5, 81, 5):
            raise BundleCreationError(f'Unknown CT600A box {box}')
    if not isinstance(page.get(5), bool):
        raise BundleCreationError('CT600A box A5 must be true or false')
    start = _date(main.get(30), 'CT600 box 30')
    end = _date(main.get(35), 'CT600 box 35')
    if end < start:
        raise BundleCreationError('CT600 box 35 must not precede box 30')
    result = {'BeforeEndPeriod': 'yes' if page[5] else 'no'}
    balances = {}
    loans = []
    for label, name, row in _rows(page, 10):
        amount = _pounds(row.get('amount'), label + ' amount')
        if not amount:
            raise BundleCreationError(f'{label}: loan amount must be positive')
        balances[name] = balances.get(name, 0) + amount
        loans.append({'Name': name, 'AmountOfLoan': f'{amount}.00'})
    total = sum(balances.values())
    _check(page, 15, total)
    if today is None:
        today = datetime.now(timezone.utc).date()
    rates = _loan_rates(page, total, start, end, today)
    charge = _tax(page, 20, total, rates)
    if loans:
        result['LoansInformation'] = {
            'Loan': loans, 'TotalLoans': f'{total}.00', 'TaxChargeable': f'{charge:.2f}'
        }

    cutoff = _nine_months_after(end)
    early, relief = _relief(page, 25, end, cutoff, today, rates, balances)
    late, later_relief = _relief(page, 50, end, cutoff, today, rates, balances)
    if early:
        result['ReliefEarlierThan'] = early
    if late:
        result['LoanLaterReliefNow'] = late
    if main.get(485) is not None and main[485] is not bool(late):
        raise BundleCreationError('CT600 box 485 must be ticked only when CT600A box A70 is completed')

    # A75 includes earlier periods and is measured BEFORE post-period repayments.
    outstanding = total if page.get(75) is None else _pounds(page[75], 'CT600A box A75')
    if not total <= outstanding <= _MAX_POUNDS:
        raise BundleCreationError('CT600A box A75 must cover A15 and be at most 11 digits')
    if outstanding:
        result['TotalLoansOutstanding'] = f'{outstanding}.00'
    if max(relief, later_relief) > charge:
        raise BundleCreationError('CT600A boxes A45 and A70 cannot individually exceed A20')
    # Separate half-penny rounding of the two reliefs can exceed A20 by a penny.
    if relief + later_relief > charge + _PENNY:
        raise BundleCreationError('CT600A combined relief in A45 and A70 exceeds A20')
    payable = max(charge - relief - later_relief, Decimal(0))
    _check(page, 80, payable)
    result['TaxPayable'] = f'{payable:.2f}'
    return result, _main_tax(main, payable)
