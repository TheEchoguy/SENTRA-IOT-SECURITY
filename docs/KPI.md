# SENTRA KPI Results

> Generated directly from `docs/kpi_results.json`. No invented numbers.

## Test Environment

| Field | Value |
|-------|-------|
| Mode | `simulated_laptop` |
| Platform | `Windows-11-10.0.26300-SP0` |
| CPU | `Intel64 Family 6 Model 170 Stepping 4, GenuineIntel` |
| Python | `3.12.10` |
| ONNX Input Size | `320x320` |

## KPI 1 — Edge Processing Latency (20 End-to-End Runs, ms)

> *Causality note:* Inside the encrypted payload itself, `timings_ms.encrypt` and `timings_ms.send` are recorded as `0.0` because those durations can only be measured after encryption and transmission complete; exact post-send wall-clock timings are emitted in structured stdout JSON logs.

| Stage | Mean | P50 | P95 | Max |
|-------|------|-----|-----|-----|
| `infer` | 19.417 | 16.655 | 38.606 | 44.277 |
| `mask` | 33.073 | 32.527 | 39.064 | 45.934 |
| `store` | 11.492 | 9.027 | 18.63 | 42.839 |
| `encrypt` | 0.231 | 0.222 | 0.272 | 0.282 |
| `send` | 14.082 | 9.231 | 34.835 | 36.153 |
| `processing_total` | 81.756 | 72.744 | 126.038 | 126.705 |
| `time_to_alert` | 81.756 | 72.744 | 126.038 | 126.705 |

## KPI 2 — Privacy Compliance

| Metric | Result |
|--------|--------|
| Independent face audit (`UltraFace-RFB-320 (ONNX Runtime)`) | `0/20` residual faces (compliant: `True`) |
| Low-confidence `[0.25, 0.50)` withholding | 10/10 (100.0%) |
| Relay DB / HTTP JPEG `FFD8FF` leaks | `0` |
| Relay DB / HTTP plaintext category leaks | `0` |

## KPI 3 — Rule Engine Precision & Recall (`dataset: scripted_synthetic`, 60 cases)

| Category | Precision | Recall | F1 | TP / FP / TN / FN |
|----------|-----------|--------|----|-------------------|
| `package_delivery` | 1.0000 | 1.0000 | 1.0000 | 10 / 0 / 10 / 0 |
| `night_presence` | 1.0000 | 1.0000 | 1.0000 | 10 / 0 / 10 / 0 |
| `doorstep_loitering` | 1.0000 | 1.0000 | 1.0000 | 10 / 0 / 10 / 0 |

## Bonus KPI 4 — Bandwidth Reduction

| Metric | Value |
|--------|-------|
| Mean encrypted envelope | 12.66 KB (12962.5 B) |
| Raw 20s 640×480 BGR clip equiv | 140.62 MB |
| Reduction vs raw 20s clip | **99.9912%** |
| 1080p 2 Mbps stream (20s, assumption) | 4.77 MB |
| Reduction vs 1080p stream (assumption) | **99.7407%** |

## Bonus KPI 5 — Idle Cost (15s Standby vs 15s Always-On 5 FPS)

| Mode | CPU Mean (%) | CPU Max (%) | RSS Mean (MB) | RSS Max (MB) |
|------|--------------|-------------|---------------|--------------|
| Standby ring buffer (8 FPS) | 2.92 | 7.8 | 97.79 | 97.85 |
| Always-on `PersonDetector` (5 FPS) | 1032.04 | 1084.4 | 126.42 | 126.46 |

## Bonus KPI 6 — False Alarm Suppression (100 Single-Sensor Noise Events)

- False triggers emitted: **10/100**
- Suppression rate: **90.0%**
- Fused `pir+radar` triggered: `True`

## Bonus KPI 7 — Tamper-Evidence Verification Time

| Tamper Mode | Verdict | Latency (ms) |
|-------------|---------|--------------|
| `edit-row` | `BROKEN at seq 2` | 1.98 |
| `delete-last-rows` | `MISSING rows` | 1.975 |
| `edit-clip` | `BROKEN at seq 1` | 1.244 |
| `recompute-chain` | `ANCHOR MISMATCH at seq 1` | 2.37 |

## Bonus KPI 8 — Crypto Overhead (100 Runs, ms)

| Operation | Mean | P50 | P95 | Max |
|-----------|------|-----|-----|-----|
| AES-256-GCM Encrypt | 0.031 | 0.029 | 0.045 | 0.081 |
| AES-256-GCM Decrypt | 0.027 | 0.024 | 0.042 | 0.123 |
| HMAC-SHA256 Sign | 0.007 | 0.005 | 0.009 | 0.055 |
| HMAC-SHA256 Verify | 0.005 | 0.005 | 0.007 | 0.021 |
