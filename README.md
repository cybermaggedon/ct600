
# `ct600`

## Introduction

A utility for managing UK Corporation Tax submission.

## Caveat

This probably won't do what you want, unless you are prepared to do a fair
amount of work and data validation.  It works for me, and my workflow
running a small business.

I am registered as an HMRC developer and requested credentials for live
submission.  To use this code you need to go through the same process.

## Overview

This code is intended to be used with the following workflow:
- Previously, you will have created company accounts, and corporation tax
  computations filing in iXBRL format.
- The first step is to use `ct600` to create what I am calling a
  "form values" file.  This is a text file with 1 line for each CT600 box
  that you would fill in.  This process is partly automated, it takes
  as input the Computations iXBRL and fills in some basic CT600 fields.
  For my small business with no loss to record, this step produces
  a form values file which is mostly ready to use.
- The second step is to modify the form values file to match what you
  want to submit.  You need a text editor to do this.
  You definitely need to add boxes 975, 980 and 985
  (name, date, status) because these aren't filled in for you.
- The final step is to submit the accounts, computations and CT600 data
  in the forms values files.

### Input: iXBRL files

See [Company Tax Returns](https://www.gov.uk/company-tax-returns) and
[Corporation Tax online: support for software developers](https://www.gov.uk/government/collections/corporation-tax-online-support-for-software-developers)

This is based on my understand of HMRC's requirements, this is not advice you
should use in isolation.  Go and read the documentation above.

The accounts file needs to match what HMRC expect.  `ct600` does not parse
this file in any way, so it just needs to match what HMRC expect, which is
basically you submit what you would be submitted to Companies House
at annual filing.

The tax computations file needs to include computations data as well as
detailed profit and loss (DPL).

I use [`ixbrl-reporter-jsonnet`](https://github.com/cybermaggedon/ixbrl-reporter-jsonnet) to create iXBRL files from GnuCash.

### Creating a form values file

The command is of the form:

```
ct600 --computations ct.html --output-form-values > form-values.yaml
```

You can skip this step and create the form values file manually if you want,
but doing it this way provides a way to validate that the computations file
matches what is in the form values file.

The output will contain a field for every single box in the CT600 form,
most of which will be blank.  You can delete the blank lines if you want.

### Modifying the form values file

You will probably need to have access to the published CT600 form, and
guidance for completing it.  We're not actually going to be filling in the
form here, just making sure the form values file contains a value for
all the boxes you want to fill in.

See [CT600](https://www.gov.uk/government/publications/corporation-tax-company-tax-return-ct600-2015-version-3)

### CT600A — loans to participators

For a close company, put `ct600a:` alongside `ct600:` in the same form values
file. Use the numbers after the A on [HMRC's CT600A supplementary page](https://www.gov.uk/guidance/supplementary-pages-ct600a-2015-version-3-close-company-loans-and-arrangements-to-confer-benefits-on-participators).
Leave the section blank or omit it if it doesn't apply.

For example, a £2,000 loan outstanding on 31 March 2026 and repaid in two
instalments, with no repayments before the year end:

```yaml
ct600a:
  5: false
  10:
    - {name: Sarah McAcre, amount: 2000}
  25:
    - {name: Sarah McAcre, repaid: 750, date: 2026-05-01}
    - {name: Sarah McAcre, repaid: 1250, date: 2026-12-01}
  75: 2000
```

* A5 is required, including when the answer is `false`. A10 lists the loans
  made in this period still outstanding at its end. A75 is the balance at
  that date **before** subsequent repayments. It defaults to the sum of
  exact A10 balances with pence dropped **after** adding them. A15 instead
  sums the whole-pound amounts reported for each account. Enter A75 in
  whole pounds if earlier periods' loans are also outstanding.
* Give each A10 account for the same name a distinct `account_id` (for
  example `director` and `expenses`). Repeat the same `name` and
  `account_id` in A25 and A50. The identifier is optional for a unique
  name and is not sent to HMRC.
* Use A25 for repayments within nine months of period end. For each later
  repayment, release or write-off in A50, also supply `period_end`, the end
  of the accounting period **in which it happened**. Under [CTA 2010
  s458](https://www.legislation.gov.uk/ukpga/2010/4/section/458), relief is
  available only after nine months from that date. For example, a repayment
  on 30 November 2026 with `period_end: 2026-12-31` qualifies from 1 October
  2027. This extra date is checked locally, not sent to HMRC.
  For both A25 and A50, claim by 31 March four years after the end of
  the UK financial year of repayment, release or write-off. For example,
  the deadline for a November 2021 repayment was 31 March 2026.
* **Enter one row per actual payment, release or write-off.** Do not enter
  a combined amount with only the last date: it hides earlier deadlines.
  Enter A10 `amount` and each `repaid` amount including any pence.
  The generator checks dates and the exact balance remaining across
  both tables. Only then are the amounts converted to whole pounds for
  HMRC. Each table reports the total repaid and last payment date for
  each account. Enter `released` in whole pounds, one row per event.
* Totals and tax are calculated. For a period spanning a change in the
  section 455 rate, supply A20 and any applicable A45 and A70 in pounds
  and pence, using the rates when the loans were made. The repayments in
  A25 and A50 together cannot exceed the advances at either rate. The
  calculation uses 35.75% for new advances from 6 April 2026 and warns
  when the online service cannot accept that rate. Until 6 April 2027,
  [HMRC's online service](https://www.gov.uk/guidance/changes-and-issues-affecting-the-corporation-tax-online-service#loans-to-participators)
  still checks 33.75%. To file early at that rate, enter A20 calculated at
  exactly 33.75% of A15. The same rate will apply to relief. If the new
  rate applies, you must amend the return after 6 April 2027.
* Box 315 must agree with profits before donations in box 300 less
  qualifying donations in 305. The generator fills missing subtotals
  from their income and deduction entries, and rejects conflicting
  figures. Box 295 is the sum of the itemised deductions, not an extra
  deduction. Enter the single net loan relationship result: profit in
  170 or deficit in 795, not both. Apply the same netting rule for
  intangible assets: 195 for a gain, 830 for a current loss. A loss
  brought forward can still go in 265. Box 225 can use only [qualifying
  trade-related interest and dividends](https://www.gov.uk/hmrc-internal-manuals/company-taxation-manual/ctm04250)
  from 170 and 180, not property income or gains. Identify any qualifying
  UK dividends included in 205 separately (see below). Box 230 can use
  the non-trading profits remaining after 225. Box 260 can use some or
  all of this period's deficit in 795. Use 263 for earlier deficits.
  A trading loss in 275 cannot exceed the loss in 780 unless 280 is
  ticked for a carry-back from a later period.
* A positive box 315 requires a financial-year breakdown. Enter
  percentage rates such as `19`, not `0.19`.
  Leave unused rows blank or zero. When a period crosses
  1 April, split box 315 by actual days, including both endpoints.
  Round the first year's share to the nearest pound (half up) and put
  the remainder in the second year. Each year's rate rows must add up
  to that share. Enter a year, zero profit and an applicable rate in
  any row for a required zero share, or to report associated companies
  with no profits. Leave box 535 blank, even if the amount is zero.
* For the small profits rate from April 2023 or marginal relief, tick 329
  if eligible and give the number of associated companies in 326 (including
  zero). Only use 327 and 328 instead if the period crosses 1 April 2023
  and the two counts differ. [A change in counts alone does not split the
  limits](https://www.gov.uk/hmrc-internal-manuals/company-taxation-manual/ctm03956).
* [Quarterly instalment payers](https://www.gov.uk/guidance/the-company-tax-return-guide#indicators-and-information)
  tick 630 or 631, not both. Use 326, not the split counts, for periods
  ending from 1 April 2023. For earlier periods use 625, including the
  company itself.
* [Marginal relief](https://www.gov.uk/hmrc-internal-manuals/company-taxation-manual/ctm03905)
  reduces tax calculated at the 25% main rate, not the 19% small profits
  rate. With 329 ticked, the generator checks each financial year's
  eligibility using taxable profits plus exempt distributions (620).
  One share may qualify for 19% and another for marginal relief. Enter
  the full relief due in box 435: round each year's relief to the nearest
  penny before adding them, as in [HMRC's calculator](https://github.com/hmrc/marginal-relief-calculator-frontend/blob/de14666fac619c3c977f9a77efadc19b36195cf6/app/models/calculator/CalculatorResult.scala).
  Leave it blank if no relief is due.
  The annual £50,000 and £250,000 limits are reduced for associated
  companies and short periods. Without financial-year rows, gross tax
  is zero. For insurance companies (type 5), report the policyholders'
  share separately at 20%. It remains taxable but is [excluded from both
  profit measures for relief](https://www.legislation.gov.uk/ukpga/2012/14/section/102).
  Split the ordinary profits by days as well as the total in 315. The
  balance in each year is the policyholders' share.
* Leave Northern Ireland fields blank. The generator uses [HMRC's live
  v1.994 allowance rules](https://www.gov.uk/government/publications/corporation-tax-technical-specifications-ct600-rim-artefacts).
  It checks the period end (35) against each allowance's opening date
  and the period start (30) against its closing date. Leave unavailable
  fields blank rather than entering zero.
  The [super-deduction](https://www.gov.uk/guidance/check-if-you-can-claim-super-deduction-or-special-rate-first-year-allowances)
  in 691, 741 and 772 applies only to expenditure incurred before
  1 April 2023. Later balancing charges still go in 692 and 742.
* The XML includes the supplementary page, sets CT600 box 95, copies A80 to
  480 (including zero), and ticks 485 only for A70. Both ordinary CT600
  and CT600A returns reconcile the tax charge in 510 with 525 (less
  Income Tax deducted, minimum zero) and 528 (plus 526). Review Income
  Tax refunds, payable credits and repayment requests after changing a
  loan. CT600A is the only supported supplementary page. Leave all
  other supplementary indicators and dependent claims blank, including
  R&D credits requiring CT600L and creative credits requiring CT600P
  (including 886). Unsupported entries stop generation rather than
  being dropped. Box 980 is for local records only.
* Quoted and unquoted decimal box keys, including `+515`, mean the same
  thing. Duplicate keys are rejected in both YAML and JSON.

### Carried-forward losses

For profits from 1 April 2017, [the standard restriction](https://www.gov.uk/hmrc-internal-manuals/company-taxation-manual/ctm05010)
allows up to £5 million per 12 months, plus half of the qualifying
profits above that allowance. The allowance is shared across claims,
reduced for short periods and shared between group members. Brought-
forward capital losses are included from 1 April 2020.
For an insurer using 225 or 230, give `i_e_profit` in `loss_relief:`
even if it is zero. Enter both the policyholders' and shareholders'
shares combined. The [non-trading limit](https://www.legislation.gov.uk/ukpga/2010/4/section/269ZF)
excludes the full amount. The [overall limit](https://www.legislation.gov.uk/ukpga/2010/4/section/269ZFB)
excludes only the policyholders' share. Part 9A dividends do not inflate
profits, but a trading deduction can still use its allocated allowance.

If applicable, supply the following alongside `ct600:` in whole pounds:

```yaml
loss_relief:
  deductions_allowance: 1000000  # company total including any statutory increases
  management_expenses: 20000     # brought-forward part of 245
  uk_dividends: 500              # qualifying trade-related dividends within 205
  trading_loss_carry_back: 3000  # later-period amount within 275 (280 ticked)
  capital_allowance_carry_back: 1000  # later-period amount within 290
  loan_deficit_carry_back: 2000  # already deducted from 170 (172 ticked)
```

These are local cross-checks; they are not extra CT600 boxes. Without
an allocation the check uses the standalone statutory ceiling. When
60 or 635 indicates group membership, enter the actual allowance (zero
if none) when claiming carried-forward relief. Enter the carried-forward
part of box 245, or zero if it is all current expenditure, when the
combined amounts could exceed the allowance. The generator checks whether
the claims fit within a shared allowance, not whether a group's
allocation statement or your underlying losses are correct. Include the
[allowance and its allocation](https://www.gov.uk/hmrc-internal-manuals/company-taxation-manual/ctm05230)
in the tax computations.

Only the [carried-back parts](https://www.gov.uk/hmrc-internal-manuals/company-taxation-manual/ctm05060)
of 275, 290 and net loan income are added back for the loss restriction.
Box 280 alone does not identify an amount. Only a blank or exactly zero
box 780 implies the whole of a ticked claim is from a later period.
Otherwise specify the split when the restriction applies. For 172, give
the amount deducted, not the net amount in 170. For 290, omit the
carry-back if all allowances arose this period. These entries do not
change the amounts sent to HMRC.

#### Capital losses

When boxes 210 and 825 are both positive, specify
`usable_current_capital_losses` in `loss_relief:`. This is the part of
825 eligible for offset against these gains, including zero if none.
For example, a [connected-person loss](https://www.legislation.gov.uk/ukpga/1992/12/section/18)
normally needs a gain on another disposal to the same connected person.
Keep the entire loss in 825. Establish eligibility and any election
in the computations; the return does not identify the buyers.

Enter the opening pool in `unused_capital_losses`. If part is restricted,
give `usable_carried_capital_losses` as the portion available for these
disposals. This information is independent of any insolvency or gain-only
claim. Box 215 must use eligible current, same-year and then earlier
losses in that order, up to the applicable limits. Do not omit a known
deductible balance. If restricted current losses leave part of box 215
to be explained by earlier losses, the opening pool is required.

For a period spanning **1 April 2020**, report the parts of 210 and the
usable amount of 825 arising through 31 March by disposal date in
`capital_gains_before_april_2020`
and `capital_losses_before_april_2020`. Enter zero where all the amounts
arose later. When using earlier years' capital losses, the generator
offsets in-year losses across both parts before applying the restriction
to [post-commencement gains](https://www.legislation.gov.uk/ukpga/2020/14/schedule/4/paragraph/44).

#### Same-year offsets

[Same-year losses](https://www.legislation.gov.uk/ukpga/1992/12/section/2A)
do **not** require the special allowance below. Include the amount used
in 215. Replace the previous undated total with one row per source period:

```yaml
loss_relief:
  same_year_capital_losses:
    - {start: 2025-04-02, end: 2025-04-02, amount: 8200}
    - {start: 2025-06-06, end: 2025-06-06, amount: 17600}
```

All periods must be separate, completed disposal-only periods of the
same company in one April–March financial year. Give only net eligible
losses not used elsewhere. Confirm that the company was outside the
Corporation Tax charge in the intervening gaps. A group member's income
does not prevent this offset. Other taxable income in the return period,
including interest of less than £1, rules it out.

#### Gain-only deductions allowance

For a [gain-only period under s269ZYA](https://www.legislation.gov.uk/ukpga/2010/4/section/269ZYA),
use the following `loss_relief:` entries instead of the ordinary time
apportionment. For example, a £3m disposal gain with £6.5m of unused
losses and no previous claims permits a £3m allowance:

```yaml
loss_relief:
  gain_only_period: claim
  annual_allowance_used: 0
  unused_capital_losses: 6500000
  deductions_allowance: 3000000
```

Use `claim` only when the company and its group had no other source of
chargeable income throughout the financial year. The accounting period
must fall wholly in that year. Make the claim after 31 March and within
two years of the period end. Before year end, `provisional` requires the
[s269ZYB declaration](https://www.legislation.gov.uk/ukpga/2010/4/section/269ZYB)
and a subsequent claim. Use `alternative` for a non-claim period in a
year with another claim. Report earlier use of the annual £5m pool by
the company and its group in statutory order. Eligibility is checked
before rounding income to whole pounds. Record the actual claim or
declaration in the computations; the YAML alone does not make it.

For [qualifying lease credits](https://www.gov.uk/hmrc-internal-manuals/company-taxation-manual/ctm05280),
set `qualifying_lease_credits` to the eligible amount included in profits.
For example, £20m of such credits within £22m of specified profits raises
a £5m allowance to £25m. For an [insolvent winding up](https://www.legislation.gov.uk/ukpga/2010/4/section/269ZWA),
give `insolvent_liquidation_gains` net of current losses and excluded
transfers, and `unused_capital_losses` from earlier periods. The increase
is the smaller amount. Establish eligibility and show the allowance
before and after each increase in the computations.

Check the return locally with `--output-ct` before submitting. CT600A does
not require a separate PDF attachment.

Run `python -m pytest -q tests/unit/test_ct600a.py -k hmrc_scala` to replay
the 1,452 calculator comparisons without installing Scala. The fixture
records the source revision and each year's rate and relief; `fy1_profit`
is the whole-pound CT600 allocation, not the calculator's unrounded profit.

To run the offline return contract tests against an [HMRC CT600 V3 RIM
archive](https://www.gov.uk/government/publications/corporation-tax-technical-specifications-ct600-rim-artefacts),
download the ZIP and run:

```sh
CT600_RIM_ZIP=/path/to/HMRC-CT-2014-v1-994.zip python -m pytest tests/contract/test_ct600_returns.py
```

Without the ZIP these tests use the bundled XSD only. The ZIP also runs
HMRC's business rules against the generated GovTalk message. Neither mode
contacts HMRC.

## Configuration

Configuration is a JSON file passed via `--config`.  Three config files are
provided for different scenarios:

| File | Purpose | `gateway-test` | `class` | `url` |
|---|---|---|---|---|
| `config-test.json` | Local testing | `"1"` | `HMRC-CT-CT600-TIL` | `http://localhost:8081/` |
| `config-til.json` | Test-In-Live (real HMRC, test data) | `"0"` | `HMRC-CT-CT600-TIL` | HMRC production |
| `config-prod.json` | Production (real submission) | `"0"` | `HMRC-CT-CT600` | HMRC production |

All three contain placeholder credentials — replace `username`, `password`
and `vendor-id` with your own before use.

> **Warning:** `config-prod.json` submits real tax returns. Do not use it
> unless you intend to file.

You can also create your own `config.json` — it is gitignored and will not
be committed.

### Safe defaults

If a config file omits these fields, the defaults are safe:

| Field | Default |
|---|---|
| `url` | `http://localhost:8081/` |
| `class` | `HMRC-CT-CT600-TIL` |
| `gateway-test` | `"1"` |

Running with an incomplete config will never accidentally hit production HMRC.

### Config file fields

```json
{
    "company-type": 6,
    "declaration-name": "Sarah McAcre",
    "declaration-status": "Director",
    "username": "govidgoeshere",
    "password": "passwordgoeshere",
    "gateway-test": "1",
    "class": "HMRC-CT-CT600-TIL",
    "vendor-id": "1234",
    "url": "http://localhost:8081/",
    "title": "Ms",
    "first-name": "Sarah",
    "second-name": "McAcre",
    "email": "sarah@example.org",
    "phone": "447900123456"
}
```

## Submission

There are three ways to test and submit, in order of risk.

### 1. Local test service (recommended first step)

This is optional and slightly involved to set up, but it is the recommended
way to get a feel for how the whole submission process works without touching
HMRC at all.

The package includes a basic corptax emulator with schema validation.
Install the package, then run:

```
corptax-test-service
```

In a separate terminal, submit to it using `config-test.json`:

```
ct600 \
    --config config-test.json \
    --accounts accts.html \
    --computations ct.html \
    --form-values form-values.yaml \
    --submit
```

Expected output:
```
IRmark is hOgMwO+75eJbBax/OhPZy/NszxE=
Correlation ID is 1E242
Endpoint is http://localhost:8082/
Poll...
Poll...
Poll...
Poll...
Submitted successfully.
Delete request...
Completed.
```

### 2. Test-In-Live (real HMRC, test data)

Test-In-Live submits to the real HMRC endpoint using the `HMRC-CT-CT600-TIL`
message class.  HMRC accepts and validates the submission but does not
process it as a real tax return.  If the submission is successful, you
also get an email confirming this.  I think this is sent to the email
address associated with the HMRC account.

You need real Government Gateway credentials (`username` and `password`)
for this — these are the same credentials you use to log in to HMRC online
services.

> **Warning:** Government Gateway credentials are stored in clear text in
> the config file.  Do not commit them to version control.  Use your own
> `config.json` (which is gitignored) or be careful with `config-til.json`.

The required config settings are:

| Field | Value |
|---|---|
| `gateway-test` | `"0"` |
| `class` | `HMRC-CT-CT600-TIL` |
| `url` | `https://transaction-engine.tax.service.gov.uk/submission` |

These are already set in `config-til.json`.

```
ct600 \
    --config config-til.json \
    --accounts accts.html \
    --computations ct.html \
    --form-values form-values.yaml \
    --submit
```

### 3. Production

> **Warning:** This submits a real Corporation Tax return to HMRC.
> Make sure your data is correct before submitting.

You need real Government Gateway credentials, as with Test-In-Live.
The same warning about storing credentials in clear text applies.

The required config settings are:

| Field | Value |
|---|---|
| `gateway-test` | `"0"` |
| `class` | `HMRC-CT-CT600` |
| `url` | `https://transaction-engine.tax.service.gov.uk/submission` |

These are already set in `config-prod.json`.

```
ct600 \
    --config config-prod.json \
    --accounts accts.html \
    --computations ct.html \
    --form-values form-values.yaml \
    --submit
```

The output is verbose.  You'll know if the submission was successful.

If there are errors, the output is not parsed particularly well, but there
will be clues about what the errors are.

If the submission works, you can use this repo to take the form values
file and overlay the data on a CT600 PDF file as a record of what you
submitted:

https://github.com/cybermaggedon/ct600-fill

## Installing

```
pip3 install .
```

## Credentials

For Test-In-Live and production filing, the `username` and `password` in
your config file are just your Government Gateway credentials — the same
ones you use to log in to HMRC online services.  You do not need to
register as a developer to use Test-In-Live or to file live returns.

The `vendor-id` is a developer credential.  I am registered as an HMRC
developer and have been issued a vendor ID.  HMRC does not permit these
credentials to be shared publicly.

HMRC also provides separate test systems intended for developers.  You
should only use these if you have been given access through the developer
hub:

https://developer.service.hmrc.gov.uk/api-documentation/docs/using-the-hub

## Usage

```
usage: ct600 [-h] [--config CONFIG] [--accounts ACCOUNTS]
             [--computations COMPUTATIONS] [--form-values FORM_VALUES]
             [--attachment ATTACHMENT] [--output-ct] [--output-values]
             [--output-form-values] [--submit] [--data-request]

Submission to HMRC Corporation Tax API

options:
  -h, --help            show this help message and exit
  --config CONFIG, -c CONFIG
                        Configuration file (default: config.json)
  --accounts ACCOUNTS, -a ACCOUNTS
                        Company accounts iXBRL file
  --computations COMPUTATIONS, --comps COMPUTATIONS, -t COMPUTATIONS
                        Corporation tax computations iXBRL file
  --form-values FORM_VALUES, --ct600 FORM_VALUES, -f FORM_VALUES
                        CT600 form values YAML file
  --attachment ATTACHMENT, -m ATTACHMENT
                        Corporation tax computations iXBRL file
  --output-ct, -p       Just output CT message, no submission
  --output-values       Just output some data values (debug)
  --output-form-values  Output CT600 form values from computations
  --submit              Submit the CT message
  --data-request        Perform a data request for outstanding items
```

The configuration file is a JSON file, should look something like this:

```
{
    "company-type": 6,
    "declaration-name": "Sarah McAcre",
    "declaration-status": "Director",
    "username": "CTUser100",
    "password": "password",
    "gateway-test": false,
    "tax-reference": "1234123412",
    "vendor-id": "1234",
    "title": "Ms",
    "first-name": "Sarah",
    "second-name": "McAcre",
    "email": "sarah@example.org",
    "phone": "447900123456"
}
```

The `url` field is optional and defaults to the HMRC production endpoint:
`https://transaction-engine.tax.service.gov.uk/submission`

For testing with the local test service, override with:
```
"url": "http://localhost:8081/"
```


# Licences, Compliance, etc.

## Warranty

This code comes with no warranty whatsoever.  See the [LICENSE](LICENCE) file
for details.  Further, I am not an accountant.  It is possible that this code
could be useful to you in meeting regulatory reporting requirements for your
business.  It is also possible that the software could report misleading
information which could land you in a lot of trouble if used for regulatory
purposes.  Really, you should check with a qualified accountant.

## Licence

Copyright (C) 2020-2026, Cyberapocalypse Limited

This program is free software: you can redistribute it and/or modify
it under the terms of the GNU General Public License as published by
the Free Software Foundation, either version 3 of the License, or
(at your option) any later version.

This program is distributed in the hope that it will be useful,
but WITHOUT ANY WARRANTY; without even the implied warranty of
MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
GNU General Public License for more details.

You should have received a copy of the GNU General Public License
along with this program.  If not, see <https://www.gnu.org/licenses/>.

## Support

You're welcome to come discuss on Discord

https://discord.gg/3cAvPASS6p
