# Overcurrent Relay TCC Coordinator

A Python desktop application for time–current characteristic (TCC) analysis and automatic Time Multiplier Setting (TMS) coordination of overcurrent relays in radial feeders. It replaces manual graphical matching with numerical calculations and interactive log–log plots.

## Features

- IEC Standard, Very, Extremely and Long-time Inverse curves.
- Manufacturer-specific curve import using CSV data.
- Automatic TMS tuning within specified bounds, with fixed or variable grading margins.
- Relay configuration, random feeder generation, coordination checks and project saving.

## Installation and usage

Requires Python 3.10+ with Tkinter (included with most Windows Python installations).

```bash
python -m pip install -r requirements.txt
python tcc_coordinator.py
```

Add relays in source-to-load order, or select **Generate random feeder**. Enter positive zone-end fault currents above the relevant pickup currents. Select **Check coordination**, then **Auto-tune TMS** to update upstream settings, curves and grading results.

## Method

For IEC inverse-time curves, `PSM = fault current / primary pickup current` and `t = TMS × A / (PSM^p − 1)`. Tuning proceeds from the load toward the source, retaining the last relay's TMS and selecting upstream TMS values to meet the required coordination margin within their limits.

For manufacturer curves, fill `manufacturer_curve_template.csv` with verified `PSM,time_s` points at TMS = 1. At least two unique PSM values greater than 1 are required. Confirm that linear TMS scaling applies to the exact relay model.

## Two-relay verification

Two application tests use a fixed coordination delay (CDT) of **0.400 s**. R1 is the upstream backup relay; R2 is the downstream reference relay. All CT secondary ratings are 5 A, and the TMS bounds are 0.05–1.00.

| Input | SI R1 | SI R2 | VI R1 | VI R2 |
|---|---:|---:|---:|---:|
| CT primary (A) | 600 | 400 | 800 | 500 |
| Secondary pickup (A) | 5 | 5 | 4.5 | 4 |
| Zone-end fault (A) | 6000 | 4000 | 8500 | 5000 |
| Initial TMS | 0.100 | 0.100 | 0.160 | 0.120 |

| Curve | Evaluation current (A) | R1 TMS before → after | R2 TMS (unchanged) | Gap before → after (s) | Final status |
|---|---:|---|---:|---|---|
| Standard Inverse (SI) | 4000 | 0.100000 → **0.192545** | 0.100000 | 0.065 → **0.400** | PASS |
| Very Inverse (VI) | 5000 | 0.160000 → **0.238161** | 0.120000 | 0.222 → **0.400** | PASS |

The before-tuning gaps are calculated from the initial settings because the before screenshots do not display coordination results. The final TMS values, gaps and PASS results are taken directly from the supplied application screenshots. In both cases the upstream TMS increases while the downstream setting remains fixed, achieving the requested grading margin at the evaluated current.

### Case 1 — IEC Standard Inverse

**Before tuning:** Both relays initially use TMS = 0.100.

![Standard Inverse before tuning](screenshots/standard-before.png)

**After tuning:** R1 TMS increases to 0.192545; the displayed operating times are 0.697 s and 0.297 s.

![Standard Inverse after tuning](screenshots/standard-after.png)

### Case 2 — IEC Very Inverse

**Before tuning:** R1 and R2 initially use TMS = 0.160 and 0.120, respectively.

![Very Inverse before tuning](screenshots/very-inverse-before.png)

**After tuning:** R1 TMS increases to 0.238161; the displayed operating times are 0.541 s and 0.141 s.

![Very Inverse after tuning](screenshots/very-inverse-after.png)

## Academic credits

**Prepared by:** Ali Abdul-Hussein Mohammed

**Supervised by:** Dr. Hatim G. Abood and Dr. Ali Abdul Razzaq Altahir

University of Kerbala — Power Systems Protection & Automation.

## Limitations

This educational tool checks adjacent relay pairs at the specified downstream zone-end fault currents, not across every possible fault condition. It does not include proprietary manufacturer curves. Verify actual settings against manufacturer documentation, device setting increments, breaker clearing times, CT performance and a complete protection study before field use.
