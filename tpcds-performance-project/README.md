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

1. Open or import [`01_data_exploration.ipynb`](./01_data_exploration.ipynb) in a Databricks workspace with access to `samples.tpcds_sf1`.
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

## SF1 experiment · Replace the YoY self-join with a window

The baseline defines `monthly_sales` once and references it on both sides of a self-join. In the executed plan, both branches scanned `store_sales`, joined the dimensions, and calculated the monthly totals. **A repeated scan is a reason to check whether the branches are doing the same expensive work.** Here, each scan emitted 2,750,838 sales lines for the same aggregation.

The rewrite aggregates monthly sales once. It then looks up the prior-year value within the monthly rows for each category. The month number in the window makes the lookup select exactly 12 calendar months earlier, even when the data has gaps.

```sql
MAX(monthly_sales_amount) OVER (
    PARTITION BY item_category
    ORDER BY YEAR(sales_month) * 12 + MONTH(sales_month)
    RANGE BETWEEN 12 PRECEDING AND 12 PRECEDING
) AS prior_year_sales_amount
```

| Metric | Self-join | Window | Observed change |
| --- | ---: | ---: | ---: |
| `store_sales` scans | 2 | 1 | One scan removed |
| Bytes read | 233.1 MB | 116.7 MB | 49.9% less |
| Execution time | 1.141 s | 0.690 s | 39.5% lower |
| Wall-clock time | 1.506 s | 1.169 s | 22.4% lower |
| KPI rows returned | 671 | 671 | Same count |
| Spill to disk | 0 B | 0 B | No spill |

These are single-run observations from the same Databricks endpoint. Both statements executed SQL and served 100% of their read bytes from the I/O cache. The window processed 671 monthly rows in 15 ms. The profiles confirm that the rewrite removed the duplicate sales scan and reduced bytes read.

## Next benchmark · SF1000

The SF1 profiles confirm that the two queries returned the same row count. Exact KPI value equivalence on Databricks is pending. Compare results in both directions with `EXCEPT ALL`, which also checks for duplicate-count differences.

Then compare the two versions on `samples.tpcds_sf1000` under comparable compute and cache conditions. Record scan count, bytes read, shuffle bytes, spill, execution time, and wall-clock time. SF1000 measurements are pending.

## References

- [Databricks TPC-DS sample datasets](https://docs.databricks.com/aws/en/sql/tpcds-eval)
- [Databricks Query Profile](https://docs.databricks.com/aws/en/sql/user/queries/query-profile)
- [Databricks SQL window frames](https://docs.databricks.com/aws/en/sql/language-manual/sql-ref-syntax-window-functions-frame)
