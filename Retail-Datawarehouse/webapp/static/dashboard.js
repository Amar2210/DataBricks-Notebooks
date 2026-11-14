"use strict";

(() => {
  const byId = (id) => document.getElementById(id);
  const retry = byId("retry");
  const apply = byId("apply");
  const startDate = byId("start-date");
  const endDate = byId("end-date");
  const results = byId("results");
  const fields = ["revenue", "orders", "aov", "unique-customers"];
  const messages = {
    not_configured: "Backend warehouse configuration is incomplete. Configure the backend, then retry.",
    busy: "A KPI request is still running. Wait, then try again deliberately.",
    deadline_exceeded: "The KPI request exceeded its overall deadline. Remote work may still be running.",
    provider_unavailable: "The warehouse is currently unavailable. Try again deliberately when it is available.",
    provider_failure: "The warehouse could not complete the KPI request. Check backend access before retrying.",
    invalid_result: "The warehouse returned an unsupported KPI result. No partial metrics are shown.",
    forbidden_request: "This request is not allowed at this local origin. Open the configured dashboard address.",
  };
  let intent = 0;
  let noHistory = false;
  const integer = new Intl.NumberFormat("en-US", { maximumFractionDigits: 0 });
  const moneyPattern = /^-?(?:0|[1-9][0-9]*)\.[0-9]{2}$/;
  const datePattern = /^[0-9]{4}-[0-9]{2}-[0-9]{2}$/;
  const moneyText = (value) => value.replace(/\B(?=(\d{3})+\.)/g, ",");

  function feedback(state, title, detail) {
    byId("feedback").dataset.state = state;
    byId("state-icon").textContent = { loading: "…", ok: "✓", empty: "—", error: "!" }[state];
    byId("status-title").textContent = title;
    byId("status-detail").textContent = detail;
  }

  function clear(clearDates = true) {
    fields.forEach((name) => { byId(name).textContent = "—"; });
    if (clearDates) {
      startDate.value = "";
      endDate.value = "";
    }
  }

  function setBusy(busy) {
    results.setAttribute("aria-busy", String(busy));
    retry.disabled = busy;
    [startDate, endDate, apply].forEach((control) => { control.disabled = busy || noHistory; });
  }

  function validResult(data, mode) {
    const range = data?.effective_range;
    const metrics = data?.metrics;
    return data?.mode === mode && range && metrics
      && typeof range.start_date === "string" && datePattern.test(range.start_date)
      && typeof range.end_date === "string" && datePattern.test(range.end_date)
      && typeof metrics.revenue === "string" && moneyPattern.test(metrics.revenue)
      && (metrics.aov === null || (typeof metrics.aov === "string" && moneyPattern.test(metrics.aov)))
      && Number.isSafeInteger(metrics.orders) && metrics.orders >= 0
      && Number.isSafeInteger(metrics.unique_customers) && metrics.unique_customers >= 0;
  }

  async function load(parameters = {}) {
    const current = ++intent;
    const fullHistory = !parameters.start_date;
    const mode = fullHistory ? "full_history" : "custom";
    noHistory = false;
    clear(fullHistory);
    setBusy(true);
    byId("effective-range").textContent = fullHistory ? "Discovering full history…" : "Loading selected period…";
    feedback("loading", fullHistory ? "Loading full history" : "Loading selected period",
      fullHistory ? "Discovering available dates and retrieving all four metrics."
        : "Retrieving all four metrics for the selected inclusive dates.");
    retry.textContent = "Loading…";
    try {
      const response = await fetch("/api/kpis", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify(parameters), cache: "no-store", credentials: "same-origin",
      });
      const payload = await response.json();
      if (current !== intent) return;
      if (!response.ok || payload?.status === "error") {
        throw new Error(messages[payload?.error?.code] || "The KPI request could not be completed. Try again deliberately.");
      }
      if (fullHistory && payload?.status === "empty_history" && payload.data?.mode === "full_history"
          && payload.data.effective_range === null && payload.data.metrics === null) {
        noHistory = true;
        byId("effective-range").textContent = "No purchase-date history";
        feedback("empty", "No history available", "The warehouse has no purchase dates yet. No range or KPI values have been invented.");
        retry.textContent = "Retry full history";
      } else if (payload?.status === "ok" && validResult(payload.data, mode)) {
        const { effective_range: range, metrics } = payload.data;
        // Calendar strings stay strings; never convert through browser timezones.
        startDate.value = range.start_date;
        endDate.value = range.end_date;
        byId("effective-range").textContent = `${range.start_date} — ${range.end_date} · ${fullHistory ? "Full history" : "Custom period"}`;
        byId("revenue").textContent = moneyText(metrics.revenue);
        byId("orders").textContent = integer.format(metrics.orders);
        byId("aov").textContent = metrics.aov === null ? "N/A" : moneyText(metrics.aov);
        byId("unique-customers").textContent = integer.format(metrics.unique_customers);
        feedback("ok", metrics.orders === 0 ? "No orders in this period"
          : (fullHistory ? "Full history loaded" : "Selected period loaded"),
          metrics.orders === 0 ? "Revenue and counts are zero; average order value is not applicable."
            : "All four metrics use the same inclusive purchase-date range. Monetary values have no assumed currency unit.");
        retry.textContent = "Refresh full history";
      } else {
        throw new Error(messages.invalid_result);
      }
    } catch (error) {
      if (current !== intent) return;
      clear();
      byId("effective-range").textContent = "No current result";
      // Only our own fixed messages are eligible for display, never raw fetch,
      // provider or response strings (including exceptions containing markup).
      const safe = Object.values(messages).includes(error.message)
        || error.message === "The KPI request could not be completed. Try again deliberately.";
      feedback("error", "KPIs unavailable", safe ? error.message : "Could not reach the local KPI API. Check the server, then retry.");
      retry.textContent = "Retry full history";
    } finally {
      if (current === intent) {
        setBusy(false);
      }
    }
  }

  apply.addEventListener("click", () => {
    if (apply.disabled) return;
    if (!startDate.validity.valid || !endDate.validity.valid
        || !datePattern.test(startDate.value) || !datePattern.test(endDate.value)
        || startDate.value > endDate.value) {
      clear(false);
      byId("effective-range").textContent = "No current result";
      feedback("error", "Check reporting period",
        "Enter both valid dates with the start date on or before the end date. Both dates are inclusive.");
      return;
    }
    load({ start_date: startDate.value, end_date: endDate.value });
  });
  retry.addEventListener("click", () => load());
  load();
})();
