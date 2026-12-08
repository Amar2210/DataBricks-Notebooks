# TPC-DS batch SQL performance on Databricks

This project builds two retail sales KPIs and measures how their SQL execution plans behave as data volume grows. We built and tested the SQL on `samples.tpcds_sf1` (approximately 1 GB), then ran the same workload on `samples.tpcds_sf1000` (approximately 1 TB). On SF1000, replacing the year-over-year self-join with a window cut the number of sales scans from two to one and removed a second pass over roughly 2.75 billion sales rows.

## Dataset and KPIs

The [data exploration notebook](./sf1_optimisation.ipynb) uses three tables from the Databricks TPC-DS samples.

| Table | Role |
| --- | --- |
| `store_sales` | Sales lines and amounts paid. The table is partitioned by `ss_sold_date_sk`. |
| `item` | Product category, joined on the item key. |
| `date_dim` | Calendar year and month, joined on the sold-date key. |

The output has **one row per product category and calendar month**.

1. **Monthly in-store sales** sums `ss_net_paid` for that category and month, before adjustments for returns.
2. **Year-over-year sales growth** compares that amount with the same category and calendar month one year earlier. The query returns the prior-year amount and calculates growth as `(current - prior) / prior`. A missing or zero prior-year amount produces `NULL` growth.

The inner join to `date_dim` includes sales with a matching date. The left join to `item` keeps the sales line and groups missing categories under `Unknown`.

## Run the workload

1. Open or import [`sf1_optimisation.ipynb`](./sf1_optimisation.ipynb) in a Databricks workspace with access to `samples.tpcds_sf1`.
2. Run the exploration cells to inspect the tables and check the item and date joins.
3. Run the last three SQL cells for the SF1 experiments, in order. They contain the self-join with an explicit date range, the full-history self-join baseline, and the window rewrite.
4. To reproduce SF1000, copy the full-history self-join and window queries and replace `samples.tpcds_sf1` with `samples.tpcds_sf1000` in all three table references. Run both on the same compute endpoint.
5. Open Query Profile for each run. Check the sales scan operators, partition filters, bytes read from remote storage, I/O cache usage, spill to disk, and wall-clock time. Use runs that executed the SQL.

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

| Metric | Self-join | Window | Change vs. self-join |
| --- | ---: | ---: | ---: |
| `store_sales` scans | 2 | 1 | −50.0% |
| Bytes read | 233.1 MB | 116.7 MB | −49.9% |
| Execution time | 1.141 s | 0.690 s | −39.5% |
| Wall-clock time | 1.506 s | 1.169 s | −22.4% |
| KPI rows returned | 671 | 671 | 0.0% |
| Spill to disk | 0 B | 0 B | — |

These are single-run observations from the same Databricks endpoint. Both statements executed SQL and served 100% of their read bytes from the I/O cache. The window processed 671 monthly rows in 15 ms. The profiles confirm that the rewrite removed the duplicate sales scan and reduced bytes read.

## Scale the same workload to SF1000

Scaling changed the input volume. The joins, grouping keys, and KPI formulas stayed the same. Each `store_sales` scan emitted **2,750,838 rows on SF1** and **2,750,380,056 rows on SF1000**, about 1,000 times as many. The aggregation reduced those sales lines to 671 category-month rows at both scales.

On SF1000, the self-join processed the sales rows twice to calculate those totals for its current-year and prior-year branches. The window plan performed the sales scan and aggregation once. The window itself worked on the 671 monthly rows.

### SF1000 benchmark results

| Metric | Self-join | Window | Change vs. self-join |
| --- | ---: | ---: | ---: |
| `store_sales` scans | 2 | 1 | −50.0% |
| Rows emitted by `store_sales` scans | 5.501 billion | 2.750 billion | −50.0% |
| Files read across all scans | 3,649 | 1,825 | −50.0% |
| Bytes read by shuffle operators | 2.269 MB | 1.133 MB | −50.1% |
| Total bytes read | 47.77 GB | 16.18 GB | −66.1% |
| Bytes read from remote storage | 31.61 GB | 16.18 GB | −48.8% |
| Execution time | 65.401 s | 42.853 s | −34.5% |
| Wall-clock time | 69.135 s | 44.958 s | −35.0% |
| KPI rows returned | 671 | 671 | 0.0% |
| Spill to disk | 0 B | 0 B | — |

Percentage change is `100 × (window - self-join) / self-join`. A dash marks a zero baseline. Shuffle read bytes are the sum of the read counters on the `Shuffle` operators in each profile.

Both statements executed on the same Databricks endpoint. The self-join profile reported **49% I/O cache usage**. The window run reported **0%** and read its input from remote storage. The window run took **35.0% less wall-clock time** in this comparison. The timings are single-run observations under different cache conditions. The execution plans independently confirm that the rewrite removed one sales scan and halved the number of sales rows emitted by scans.

The I/O cache stores input data and the result cache stores the finished query output. A result-cache hit can return all 671 rows without scanning the tables, so benchmark timings use runs that executed the SQL.

### Result validation

The self-join and window profiles each returned 671 rows on both scales. Exact KPI-value equivalence between the two query versions is still unverified on Databricks. To verify it, compare the outputs in both directions with `EXCEPT ALL`. This checks both values and duplicate counts.

## References

- [Databricks TPC-DS sample datasets](https://docs.databricks.com/aws/en/sql/tpcds-eval)
- [Databricks Query Profile](https://docs.databricks.com/aws/en/sql/user/queries/query-profile)
- [Databricks SQL query caching](https://docs.databricks.com/aws/en/sql/user/queries/query-caching)
- [Databricks SQL window frames](https://docs.databricks.com/aws/en/sql/language-manual/sql-ref-syntax-window-functions-frame)
