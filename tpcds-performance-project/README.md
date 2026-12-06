# TPC-DS batch SQL performance on Databricks

This project builds two retail sales KPIs and measures how their SQL execution plans behave as data volume grows. The first milestone uses `samples.tpcds_sf1` to validate the results and read the Query Profile. The next milestone will run the same workload on `samples.tpcds_sf1000` and measure the impact of query rewrites.

## Dataset and KPIs

The [data exploration notebook](./01_data_exploration.ipynb) uses three tables from the Databricks TPC-DS samples.

| Table | Role |
| --- | --- |
| `store_sales` | Sales lines and amounts paid. The table is partitioned by `ss_sold_date_sk`. |
| `item` | Product category, joined on the item key. |
| `date_dim` | Calendar year and month, joined on the sold-date key. |

The output has **one row per product category and calendar month**.

1. **Monthly in-store sales** sums `ss_net_paid` for that category and month, before adjustments for returns.
2. **Year-over-year sales growth** compares that amount with the same category and calendar month one year earlier. The query returns the prior-year amount and calculates growth as `(current - prior) / prior`. A missing or zero prior-year amount produces `NULL` growth.

The inner join to `date_dim` includes sales with a matching date. The left join to `item` keeps the sales line and groups missing categories under `Unknown`.

## Run the SF1 baseline

1. Open or import [`01_data_exploration.ipynb`](./01_data_exploration.ipynb) in a Databricks workspace with access to `samples.tpcds_sf1).
2. Run the exploration cells to inspect the tables and check the item and date joins.
3. Run the final cell for the full-history baseline. The preceding cell adds the explicit date range for comparison.
4. Open Query Profile for each run. On each `store_sales` scan, check **Partition Filters**, **Files read**, and **Files pruned**.

## SF1 experiment · Explicit date predicate

The experiment added a `BETWEEN 2450816 AND 2452642` predicate on `ss_sold_date_sk`. The range covered the observed dates in SF1, from January 2, 1998 through January 2, 2003. The filtered and full-history queries both returned **671 rows**, with zero differences in the two-way result comparison.

| Metric | Full-history baseline | Explicit date range |
| --- | ---: | ---: |
| `store_sales` scan operators | 2 | 2 |
| Sales files read per scan | 1,823 | 1,823 |
| Sales files pruned per scan | 1 | 1 |
| Query bytes read | 233.1 MB | 233.1 MB |
| Observed wall-clock time | 1.713 s | 1.924 s, 2.250 s |

All runs in the table read their input from the I/O cache and executed the SQL. These timings are individual observations. The scan counts show that the explicit range skipped **zero additional sales files**.

The baseline profile already shows `ss_sold_date_sk IS NOT NULL` under **Partition Filters** on both sales scans. Spark inferred this filter from the inner equality join to `date_dim` and skipped the null-date file before reading it. The explicit date range also reduced the rows emitted by each `date_dim` scan from 73,049 to 1,827. Both versions read the same sales files and the same total bytes.

## Next benchmark · Remove the repeated sales scan

The YoY self-join references the monthly aggregation twice. The SF1 profile shows a `store_sales` scan on each branch, even though the final output has only 671 rows.

The next experiment is to aggregate once and use a window to find the same category and month exactly 12 calendar months earlier. Verify that the results match the self-join on SF1, then compare both versions on SF1000 under comparable compute and cache conditions. Record scan count, bytes read, shuffle bytes, spill, and execution time. **SF1000 measurements are pending.**

## References

- [Databricks TPC-DS sample datasets](https://docs.databricks.com/aws/en/sql/tpcds-eval)
- [Databricks Query Profile](https://docs.databricks.com/aws/en/sql/user/queries/query-profile)
- [Databricks SQL window frames](https://docs.databricks.com/aws/en/sql/language-manual/sql-ref-syntax-window-functions-frame)
