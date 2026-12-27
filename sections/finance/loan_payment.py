from decimal import ROUND_HALF_UP, Decimal

from orinwon.pages import Figures, Number, Table, money

from . import section

CENT = Decimal("0.01")


@section.page(
    "Loan payment",
    "What a loan costs each month, and how the balance falls each year.",
    tags=["mortgage", "car", "interest"],
    amount=Number(label="Loan amount", start="250,000", smallest=1, largest=1e9, prefix="$"),
    rate=Number(label="Interest rate per year", start="6", largest=100, suffix="%"),
    years=Number(label="Length", start="30", smallest=1, largest=50, whole=True, suffix="years"),
)
def loan_payment(amount: Decimal, rate: Decimal, years: int):
    months = years * 12
    monthly_rate = rate / 100 / 12
    if monthly_rate:
        payment = amount * monthly_rate / (1 - (1 + monthly_rate) ** -months)
    else:
        payment = amount / months
    payment = payment.quantize(CENT, ROUND_HALF_UP)

    balance = amount.quantize(CENT, ROUND_HALF_UP)
    total_interest = Decimal(0)
    rows = []
    for year in range(1, years + 1):
        paid = interest_paid = Decimal(0)
        for month in range(12):
            interest = (balance * monthly_rate).quantize(CENT, ROUND_HALF_UP)
            # The last payment clears what rounding left over.
            last = year == years and month == 11
            due = balance + interest if last else min(payment, balance + interest)
            balance += interest - due
            paid += due
            interest_paid += interest
        total_interest += interest_paid
        rows.append([str(year), money(paid - interest_paid), money(interest_paid), money(balance)])

    return [
        Figures(
            {
                "Monthly payment": money(payment),
                "Total interest": money(total_interest),
                "Total paid": money(amount + total_interest),
            }
        ),
        Table("Year by year", ["Year", "Principal", "Interest", "Balance left"], rows),
    ]
