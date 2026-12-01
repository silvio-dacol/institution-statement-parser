# How to make a statement

Updated by: @silvio-dacol
Last update: February 2026

1. Log in to your Interactive Brokers account via https://www.interactivebrokers.com.
2. From the main page click on **Performance & Reports** -> **Statements**.

![Image](./pics/1.png)

3. Select Custom Date Range and set the desired dates.
4. Select **CSV** as the file format.

![Image](./pics/2.png)

Note: If you see changes in the statement format, please open an issue or a pull request to update this parser.

## Matapan-supported Activity Statement

Matapan accepts the UTF-8 CSV Activity Statement layout beginning with the
`Statement,Header,Field Name,Field Value` columns. The statement must include:

- **Account Information:** `Base Currency` and `Period`.
- **Open Positions:** detailed rows containing `Symbol`, `Quantity`, `Currency`,
  and `Value` (or `Market Value`). Summary-only rows do not represent holdings.
- **Cash Report:** each currency's `Currency` and `Ending Cash` values.
- **Net Asset Value:** when supplied, the current `Total` is retained only as
  reconciliation evidence. Matapan never adds it to cash and positions.

When creating a custom Activity Statement, include the Open Positions and Cash
Report sections and turn off “Hide Details for Positions, Trades and Client Fees
Sections?”. IBKR documents that option as controlling whether position details
appear in the statement. See its [CSV Flex Query setup](https://www.interactivebrokers.com/support/faq/content/58445893)
and [position detail guidance](https://www.interactivebrokers.com/support/faq/content/see-lot-details-activity-statement-29084448).

The supplied sample export has detailed position rows and current NAV, but no
per-currency `Ending Cash` amounts. It can be reviewed for holdings; a full
component reconciliation needs the Cash Report fields. The private sample file
itself is not stored here.
