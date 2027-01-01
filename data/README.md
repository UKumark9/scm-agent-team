# Data

## Get it
```powershell
powershell -ExecutionPolicy Bypass -File scripts\fetch_data.ps1
```
Downloads a pinned version, checks its SHA-256, converts, validates, and installs
five CSVs to `data/train/`. No Kaggle account was needed when this was written.
The CSVs are not committed.

## Source and licence
[Brazilian E-Commerce Public Dataset by Olist](https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce),
version 2, owner Olist, **CC BY-NC-SA 4.0**: attribution, non-commercial, share-alike.
About 100k anonymised orders, September 2016 to October 2018.

Changes made here: two columns renamed (`order_delivered_customer_date` to
`order_delivered_timestamp`, `freight_value` to `shipping_charges`), categories
translated to English, and some columns and tables not carried over.

## Why not the previous dataset
The code was built on a Kaggle repackaging
([bytadit/ecommerce-order-dataset](https://www.kaggle.com/datasets/bytadit/ecommerce-order-dataset)).
Measured on its `train` split:

| Check | Repackaged | Olist |
|---|---|---|
| Product rows / unique products | 89,316 / 27,451 | 32,951 / 32,951 |
| Rows after joining items to products | 2,529,486 (from 89,316) | 112,650 (no fan-out) |
| Product rows labelled "toys" | 75% | 4% |
| Item prices vs payments | 30.4M vs 24.0M | 13.6M + 2.3M freight vs 16.0M |
| Items per order | exactly 1 for every order | 1.14 |

Its `test` split has no delivery dates, so it cannot support delay analysis.
There is currently no `data/test`; use a time-based split when one is needed.

## Reference KPIs
Computed from the installed files, outside the app. Currency is BRL.

| KPI | Value |
|---|---|
| Orders with a delivery date | 96,476 (6 of these are not in status `delivered`) |
| Late, by calendar day | 6,535 (6.77% of those; 6.57% of all orders) |
| Late, by timestamp | 7,827 (8.11%) |
| Average days late, when late by calendar day | 10.62 |
| Worst state | AL, 21.41% of 397 |
| Total payments | R$ 16,008,872.12 |
| Unique customers / repeat customers | 96,096 / 2,997 (3.12%) |
| Top category by items | bed_bath_table, 11,115 |

Estimated dates are stored at midnight, so a timestamp comparison wrongly counts
same-day deliveries as late. Use calendar days.
`customer_id` is unique per order; use `customer_unique_id` to count people.

## Known limitations
- September and October 2018 hold 20 orders in total; exclude them from trends.
- 610 products have no category.
- Two years of history is thin for yearly seasonality.

## Documents
`sample_docs/` holds three **synthetic** policy documents for the agents. They are invented
for the demo and describe no real company.
