# SENTRA Hardware Wiring Guide

Locked BCM pin mapping matching `edge/sentra/hw/gpio.py`.

## 1. BCM Pin Table

| Component | Signal | Raspberry Pi Pin (BCM) | Voltage / Notes |
|-----------|--------|------------------------|-----------------|
| PIR Motion Sensor (HC-SR501) | `OUT` | `GPIO17` | 3.3 V logic digital input |
| RCWL-0516 Microwave Radar | `OUT` | `GPIO27` | 3.3 V logic input; add decoupling caps on VCC/GND |
| MC-38 Magnetic Reed Switch | `SWITCH` | `GPIO22` | Connect between `GPIO22` and `GND`; internal `pull_up=True` (closed = LOW, open = HIGH) |
| HC-SR04 Ultrasonic Sensor | `TRIG` | `GPIO23` | 3.3 V output trigger pulse |
| HC-SR04 Ultrasonic Sensor | `ECHO` | `GPIO24` | **5 V output — MUST use 1 kΩ / 2 kΩ voltage divider** |
| Active Buzzer | `IN` / `+` | `GPIO18` | Use NPN transistor/MOSFET driver if buzzer exceeds GPIO current limit |
| Status / Deterrent LED | `ANODE` | `GPIO25` | Series 220–330 Ω current-limiting resistor to GND |

## 2. HC-SR04 `ECHO` Voltage Divider (5 V → 3.3 V)

Raspberry Pi GPIO pins are **not 5 V tolerant**. Divide the HC-SR04 `ECHO` output before connecting to `GPIO24`:

```text
HC-SR04 ECHO (5V) ──[ 1 kΩ ]──┬──> Raspberry Pi GPIO24 (~3.33V)
                              │
                           [ 2 kΩ ]
                              │
                             GND
```

\[
V_{\text{out}} = 5\,\text{V} \times \frac{2\,\text{k}\Omega}{1\,\text{k}\Omega + 2\,\text{k}\Omega} \approx 3.33\,\text{V}
\]

## 3. RCWL-0516 Power Decoupling Notes

- Place a **100 µF electrolytic capacitor** in parallel with a **0.1 µF ceramic capacitor** directly across the RCWL-0516 `VIN` and `GND` pins to suppress Wi-Fi / buck-converter supply ripple that causes false microwave triggers.
- Route RCWL-0516 signal wire away from switching power rails and high-current buzzer leads.
- Because RCWL-0516 detects motion through thin doors/walls, SENTRA pairs it with PIR coincidence (`3.0 s` window) and bottom-centre zone polygon gating.

## 4. Hardware Prototype Photo

> _Placeholder — add wired Raspberry Pi entryway rig photo at `docs/figs/hardware_setup.jpg` when bench assembly is complete._
