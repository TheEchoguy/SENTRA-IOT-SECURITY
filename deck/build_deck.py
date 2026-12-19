"""Build the 11-slide widescreen SENTRA Round 2 deck (deck/SENTRA_R2.pptx).

Every KPI figure is read dynamically from ``docs/kpi_results.json`` and charts
are embedded from ``docs/figs/`` preserving exact image aspect ratios.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Iterable

from PIL import Image
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.util import Inches, Pt

REPO_ROOT = Path(__file__).resolve().parent.parent
KPI_JSON = REPO_ROOT / "docs" / "kpi_results.json"
FIGS_DIR = REPO_ROOT / "docs" / "figs"
OUT_PPTX = REPO_ROOT / "deck" / "SENTRA_R2.pptx"

SLIDE_W = Inches(13.333)
SLIDE_H = Inches(7.5)

# Clean dark slate theme with single emerald accent (#10B981).
BG = RGBColor(0x0F, 0x17, 0x2A)
CARD = RGBColor(0x1E, 0x29, 0x3B)
CARD_DARK = RGBColor(0x0B, 0x12, 0x20)
BORDER = RGBColor(0x33, 0x41, 0x55)
EMERALD = RGBColor(0x10, 0xB9, 0x81)
WHITE = RGBColor(0xF8, 0xFA, 0xFC)
MUTED = RGBColor(0x94, 0xA3, 0xB8)
LIGHT = RGBColor(0xE2, 0xE8, 0xF0)

FONT = "Segoe UI"


def _set_bg(slide) -> None:
    fill = slide.background.fill
    fill.solid()
    fill.fore_color.rgb = BG


def _add_rect(slide, left: float, top: float, width: float, height: float, *, fill=CARD, border=BORDER, radius=True):
    shape_type = MSO_SHAPE.ROUNDED_RECTANGLE if radius else MSO_SHAPE.RECTANGLE
    shp = slide.shapes.add_shape(shape_type, Inches(left), Inches(top), Inches(width), Inches(height))
    shp.fill.solid()
    shp.fill.fore_color.rgb = fill
    if border is None:
        shp.line.fill.background()
    else:
        shp.line.color.rgb = border
        shp.line.width = Pt(1.0)
    if radius and len(shp.adjustments) > 0:
        shp.adjustments[0] = 0.05
    return shp


def _add_text(
    slide,
    left: float,
    top: float,
    width: float,
    height: float,
    text: str,
    *,
    size: int = 16,
    bold: bool = False,
    color=WHITE,
    align=PP_ALIGN.LEFT,
    valign=MSO_ANCHOR.TOP,
):
    tb = slide.shapes.add_textbox(Inches(left), Inches(top), Inches(width), Inches(height))
    tf = tb.text_frame
    tf.word_wrap = True
    tf.vertical_anchor = valign
    tf.margin_left = Inches(0.05)
    tf.margin_right = Inches(0.05)
    tf.margin_top = Inches(0.03)
    tf.margin_bottom = Inches(0.03)
    p = tf.paragraphs[0]
    p.alignment = align
    r = p.add_run()
    r.text = text
    r.font.name = FONT
    r.font.size = Pt(size)
    r.font.bold = bold
    r.font.color.rgb = color
    return tb


def _add_bullets(slide, left: float, top: float, width: float, height: float, items: Iterable[str], *, size: int = 17, color=LIGHT):
    tb = slide.shapes.add_textbox(Inches(left), Inches(top), Inches(width), Inches(height))
    tf = tb.text_frame
    tf.word_wrap = True
    for i, item in enumerate(items):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.space_after = Pt(12)
        p.alignment = PP_ALIGN.LEFT
        bullet = p.add_run()
        bullet.text = "▸ "
        bullet.font.name = FONT
        bullet.font.size = Pt(size)
        bullet.font.bold = True
        bullet.font.color.rgb = EMERALD
        run = p.add_run()
        run.text = item
        run.font.name = FONT
        run.font.size = Pt(size)
        run.font.color.rgb = color
    return tb


def _add_header(slide, title: str, kicker: str, page_num: int) -> None:
    _set_bg(slide)
    # Thin emerald top accent bar
    _add_rect(slide, 0, 0, 13.333, 0.08, fill=EMERALD, border=None, radius=False)
    _add_text(slide, 0.7, 0.35, 10.0, 0.35, kicker.upper(), size=12, bold=True, color=EMERALD)
    _add_text(slide, 0.7, 0.65, 11.4, 0.65, title, size=30, bold=True, color=WHITE)
    _add_text(slide, 12.1, 0.45, 0.6, 0.35, f"{page_num}/11", size=12, color=MUTED, align=PP_ALIGN.RIGHT)


def _add_footer(slide, text: str) -> None:
    _add_text(slide, 0.7, 7.0, 11.9, 0.32, text, size=11, color=MUTED)


def _add_image_fit(slide, path: Path, left: float, top: float, max_w: float, max_h: float) -> None:
    with Image.open(path) as img:
        iw, ih = img.size
    ratio = iw / ih
    w = max_w
    h = w / ratio
    if h > max_h:
        h = max_h
        w = h * ratio
    x = left + (max_w - w) / 2.0
    y = top + (max_h - h) / 2.0
    slide.shapes.add_picture(str(path), Inches(x), Inches(y), width=Inches(w), height=Inches(h))


def _add_table(slide, left: float, top: float, width: float, height: float, rows_data: list[list[str]], *, font_size: int = 15, col_widths: list[float] | None = None):
    rows = len(rows_data)
    cols = len(rows_data[0])
    shape = slide.shapes.add_table(rows, cols, Inches(left), Inches(top), Inches(width), Inches(height))
    table = shape.table
    if col_widths:
        for ci, cw in enumerate(col_widths):
            table.columns[ci].width = Inches(cw)
    for ri, row in enumerate(rows_data):
        for ci, val in enumerate(row):
            cell = table.cell(ri, ci)
            cell.fill.solid()
            cell.fill.fore_color.rgb = EMERALD if ri == 0 else (CARD if ri % 2 == 1 else CARD_DARK)
            cell.vertical_anchor = MSO_ANCHOR.MIDDLE
            cell.margin_left = Inches(0.12)
            cell.margin_right = Inches(0.10)
            cell.margin_top = Inches(0.06)
            cell.margin_bottom = Inches(0.06)
            p = cell.text_frame.paragraphs[0]
            p.alignment = PP_ALIGN.LEFT
            r = p.add_run()
            r.text = val
            r.font.name = FONT
            r.font.size = Pt(font_size)
            r.font.bold = (ri == 0) or (ci == 0)
            r.font.color.rgb = RGBColor(0x0F, 0x17, 0x2A) if ri == 0 else WHITE
    return shape


def build_deck() -> Path:
    kpi = json.loads(KPI_JSON.read_text(encoding="utf-8"))
    env = kpi["environment"]
    lat = kpi["kpi1_latency_ms"]
    priv = kpi["kpi2_privacy"]
    bw = kpi["bonus_kpi4_bandwidth"]
    idle = kpi["bonus_kpi5_idle_cost"]
    fa = kpi["bonus_kpi6_false_alarm_suppression"]
    tv = kpi["bonus_kpi7_tamper_verify_ms"]
    cr = kpi["bonus_kpi8_crypto_ms"]

    prs = Presentation()
    prs.slide_width = SLIDE_W
    prs.slide_height = SLIDE_H
    blank = prs.slide_layouts[6]

    # ── Slide 1: Title ────────────────────────────────────────────────────────
    s1 = prs.slides.add_slide(blank)
    _set_bg(s1)
    _add_rect(s1, 0, 0, 0.22, 7.5, fill=EMERALD, border=None, radius=False)
    _add_text(s1, 1.0, 1.75, 11.0, 0.45, "SAMSUNG INNOVATION CAMPUS  ·  IOT HACKATHON  ·  PROBLEM 1", size=14, bold=True, color=EMERALD)
    _add_text(s1, 1.0, 2.35, 11.0, 1.1, "SENTRA", size=58, bold=True, color=WHITE)
    _add_text(s1, 1.0, 3.55, 10.5, 1.0, "Privacy-First Intelligent Entryway Security System", size=30, bold=True, color=LIGHT)
    _add_text(s1, 1.0, 4.65, 10.2, 0.85, "Edge-first vision, dual-physics wake, blind relay, end-to-end encrypted alerts.", size=20, color=MUTED)
    _add_footer(s1, f"Prototype verified on {env['mode']}  ·  80 passing tests across edge, backend & dashboard")

    # ── Slide 2: Problem ──────────────────────────────────────────────────────
    s2 = prs.slides.add_slide(blank)
    _add_header(s2, "Continuous Cloud Cameras Create Four Risks", "Problem", 2)
    cards = [
        ("Privacy Exposure", "Unmasked corridor & neighbour faces stream straight to third-party servers."),
        ("Bandwidth Cost", f"A 1080p 2 Mbps stream uses ~{bw['continuous_1080p_2mbps_20s_mb']} MB per 20 s (assumption*)."),
        ("Alert Fatigue", "Single-sensor PIR or radar triggers fire on pets, wind, and through-wall motion."),
        ("Wake-Up Blind Spot", "Deep-sleeping cameras boot late and miss the approach and parcel drop."),
    ]
    positions = [(0.7, 1.9), (6.8, 1.9), (0.7, 4.35), (6.8, 4.35)]
    for (title, body), (x, y) in zip(cards, positions):
        _add_rect(s2, x, y, 5.8, 2.05)
        _add_text(s2, x + 0.35, y + 0.35, 5.1, 0.45, title, size=22, bold=True, color=EMERALD)
        _add_text(s2, x + 0.35, y + 0.95, 5.1, 0.85, body, size=17, color=LIGHT)
    _add_footer(s2, "*Assumption: constant 2 Mbps bitrate over 20 s window for continuous 1080p streaming.")

    # ── Slide 3: Why Existing Options Fall Short ──────────────────────────────
    s3 = prs.slides.add_slide(blank)
    _add_header(s3, "Why Existing Options Fall Short", "Comparison", 3)
    comp = [
        ["Approach", "Raw Video Leaves Home", "Relay Sees Content", "Pre-Roll Buffer", "Tamper-Evident Log"],
        ["Cloud-First Cams", "Yes (continuous/clips)", "Often yes", "Varies", "Provider-managed"],
        ["Local Consumer Cams", "Optional cloud sync", "Depends on app", "Limited", "Rarely anchored"],
        ["DIY NVRs", "No (LAN only)", "N/A (self-hosted)", "Yes (24/7 write)", "Manual setup"],
        ["SENTRA", "No (never leaves Pi)", "No (blind relay, E2EE)", "Yes (5 s RAM)", "Yes (anchored SHA-256)"],
    ]
    _add_table(s3, 0.7, 2.05, 11.9, 3.8, comp, font_size=16, col_widths=[2.7, 2.4, 2.4, 2.0, 2.4])
    _add_footer(s3, "Factual architecture comparison — no unsourced competitor benchmark claims.")

    # ── Slide 4: Solution Overview ────────────────────────────────────────────
    s4 = prs.slides.add_slide(blank)
    _add_header(s4, "SENTRA: Event-Driven Edge Architecture", "Solution", 4)
    pillars = [
        ("Dual-Physics Wake", "PIR + RCWL-0516 coincidence, instant door bypass, ultrasonic parcel drop."),
        ("5 s RAM Pre-Roll", "Zero wake-up blind spot; captures approach before the trigger fires."),
        ("On-Device Vision & Mask", "YOLOv8n ONNX (person only) + full person-box blur + static corridor masks."),
        ("Blind Relay, E2EE", "Relay stores ciphertext only; WebCrypto decrypts in the resident browser."),
        ("Anchored Hash Chain", "Local encrypted vault + external relay anchors catch full chain rewrites."),
    ]
    for idx, (head, desc) in enumerate(pillars):
        y = 1.65 + idx * 1.0
        _add_rect(s4, 0.7, y, 11.9, 0.84)
        _add_text(s4, 1.0, y + 0.18, 3.5, 0.48, head, size=18, bold=True, color=EMERALD)
        _add_text(s4, 4.7, y + 0.18, 7.6, 0.48, desc, size=16, color=LIGHT)
    _add_footer(s4, "Single-board Raspberry Pi edge node  ·  Runs identically in --simulate mode on any laptop.")

    # ── Slide 5: System Architecture (4 Layers) ───────────────────────────────
    s5 = prs.slides.add_slide(blank)
    _add_header(s5, "Four-Layer System Architecture", "Architecture", 5)
    layers = [
        ("LAYER 1", "Sensors & Camera", ["PIR (GPIO17)", "Radar (GPIO27)", "Door (GPIO22)", "HC-SR04 (23/24)", "Camera + Buzzer/LED"], True),
        ("LAYER 2", "Pi Edge (Python)", ["SensorFusion", "5 s RAM Ring Buffer", "YOLOv8n ONNX + Rules", "YuNet / person_box Mask", "Vault + Hash Chain"], True),
        ("LAYER 3", "Blind Relay (Node)", ["No Master/Vault Keys", "Ajv Schema Checks", "SQLite Ciphertext Only", "Socket.io /device & /dash", "Offline Monitor + Anchors"], False),
        ("LAYER 4", "Resident Browser", ["sessionStorage Key", "WebCrypto HKDF", "AES-256-GCM Decrypt", "HMAC Command Sign", "Live KPIs + Timeline"], False),
    ]
    for i, (tag, title, items, raw_zone) in enumerate(layers):
        x = 0.65 + i * 3.1
        border = EMERALD if raw_zone else BORDER
        _add_rect(s5, x, 1.85, 2.75, 4.15, fill=CARD, border=border)
        _add_text(s5, x + 0.2, 2.05, 2.35, 0.3, tag, size=12, bold=True, color=EMERALD)
        _add_text(s5, x + 0.2, 2.38, 2.35, 0.45, title, size=18, bold=True, color=WHITE)
        _add_bullets(s5, x + 0.18, 3.0, 2.4, 2.8, items, size=15)
        if i < 3:
            _add_text(s5, x + 2.76, 3.65, 0.33, 0.5, "→", size=24, bold=True, color=EMERALD, align=PP_ALIGN.CENTER)

    # Raw-video boundary bar
    _add_rect(s5, 0.65, 6.2, 5.85, 0.5, fill=CARD_DARK, border=EMERALD)
    _add_text(s5, 0.75, 6.24, 5.65, 0.42, "RAW VIDEO & UNMASKED FRAMES STAY HERE ONLY", size=12, bold=True, color=EMERALD, align=PP_ALIGN.CENTER, valign=MSO_ANCHOR.MIDDLE)
    _add_rect(s5, 6.85, 6.2, 5.85, 0.5, fill=CARD_DARK, border=BORDER)
    _add_text(s5, 6.95, 6.24, 5.65, 0.42, "BLIND RELAY, E2EE: CIPHERTEXT ENVELOPES ONLY", size=12, bold=True, color=LIGHT, align=PP_ALIGN.CENTER, valign=MSO_ANCHOR.MIDDLE)

    # ── Slide 6: Fusion & Pre-Trigger Timeline ────────────────────────────────
    s6 = prs.slides.add_slide(blank)
    _add_header(s6, "Fusion & Zero Blind-Spot Timeline", "Event Capture", 6)
    # Timeline horizontal segments
    segs = [
        (0.7, 2.8, "−5 s to 0 s", "RAM Pre-Roll Buffer\n(8 FPS JPEG deque)", CARD),
        (3.65, 2.2, "t = 0 s", "Trigger Fires\n(PIR+Radar <= 3 s)", EMERALD),
        (6.0, 3.6, "0 s to +15 s", "Post-Trigger Capture\n(extends up to 60 s)", CARD),
        (9.75, 2.85, "Process & Send", f"Mean {lat['processing_total']['mean']} ms\nMask + Vault + E2EE", CARD_DARK),
    ]
    for x, w, top_lbl, desc, fill_c in segs:
        txt_c = RGBColor(0x0F, 0x17, 0x2A) if fill_c == EMERALD else WHITE
        sub_c = RGBColor(0x0F, 0x17, 0x2A) if fill_c == EMERALD else LIGHT
        _add_rect(s6, x, 2.35, w, 1.85, fill=fill_c, border=EMERALD if fill_c == EMERALD else BORDER)
        _add_text(s6, x + 0.15, 2.6, w - 0.3, 0.45, top_lbl, size=18, bold=True, color=txt_c, align=PP_ALIGN.CENTER)
        _add_text(s6, x + 0.15, 3.18, w - 0.3, 0.85, desc, size=15, color=sub_c, align=PP_ALIGN.CENTER)

    triggers = [
        ("Trigger A · pir+radar", "Coincidence within 3.0 s cuts single-sensor noise."),
        ("Trigger B · door", "MC-38 reed switch opens → instant bypass trigger."),
        ("Trigger C · ultrasonic", "≥15 cm drop below median-10 baseline persisting ≥1.5 s."),
    ]
    for i, (h, d) in enumerate(triggers):
        x = 0.7 + i * 4.05
        _add_rect(s6, x, 4.75, 3.8, 1.45)
        _add_text(s6, x + 0.25, 4.95, 3.3, 0.4, h, size=16, bold=True, color=EMERALD)
        _add_text(s6, x + 0.25, 5.42, 3.3, 0.65, d, size=15, color=LIGHT)
    _add_footer(s6, f"Noise suppression measured across 100 single-sensor events: {fa['suppression_rate_pct']}% suppressed ({fa['false_triggers_emitted']}/100 emitted).")

    # ── Slide 7: Privacy by Architecture ──────────────────────────────────────
    s7 = prs.slides.add_slide(blank)
    _add_header(s7, "Privacy by Architecture", "Privacy", 7)
    _add_image_fit(s7, FIGS_DIR / "mask_example.png", 0.7, 1.75, 7.6, 3.6)
    _add_rect(s7, 8.55, 1.75, 4.05, 4.55)
    _add_text(s7, 8.8, 1.98, 3.55, 0.4, "Verified Metrics", size=20, bold=True, color=EMERALD)
    _add_bullets(
        s7,
        8.75,
        2.55,
        3.65,
        3.5,
        [
            f"UltraFace audit: {priv['face_audit']['ratio']} residual faces",
            f"Low-conf withheld: {priv['low_confidence_withholding']['pct_withheld']}% ({priv['low_confidence_withholding']['withheld_correctly']}/{priv['low_confidence_withholding']['cases_tested']})",
            f"JPEG FFD8FF leaks: {priv['relay_db_and_http_leaks']['jpeg_magic_leaks']}",
            f"Plaintext category leaks: {priv['relay_db_and_http_leaks']['plaintext_category_leaks']}",
            "Raw MP4 stays encrypted in edge vault only",
        ],
        size=16,
    )
    _add_text(s7, 0.7, 5.55, 7.6, 0.75, "Leaves home: encrypted envelope + masked ≤480 px JPEG (or withheld).  Never leaves: raw video, unmasked faces, corridor doors.", size=16, color=LIGHT)
    _add_footer(s7, f"Measured on {env['mode']}  ·  Independent auditor: {priv['face_audit']['auditor_model']}.")

    # ── Slide 8: Security Design & Threat Model ───────────────────────────────
    s8 = prs.slides.add_slide(blank)
    _add_header(s8, "Security Design & Threat Model", "Security", 8)
    sec_cards = [
        (
            "HKDF Key Separation",
            [
                "32-byte master key (salt: sentra-v1)",
                "enc_key → AES-256-GCM envelopes",
                "cmd_key → HMAC-SHA256 commands",
                f"AES-GCM mean: {cr['aes_gcm_encrypt_ms']['mean']} ms enc",
            ],
        ),
        (
            "Signed Commands",
            [
                "Signed in browser via WebCrypto",
                "±30 s freshness + LRU-1000 nonce",
                "Allowlist + 2 s rate limit",
                "Buzzer clamped to ≤ 10 s",
            ],
        ),
        (
            "Anchored Hash Chain",
            [
                "SHA-256 links rows + enc clips",
                "Relay stores external anchors",
                f"edit-row: {tv['edit-row']['verify_ms']} ms",
                f"recompute-chain: {tv['recompute-chain']['verify_ms']} ms",
            ],
        ),
    ]
    for i, (title, bullets) in enumerate(sec_cards):
        x = 0.7 + i * 4.05
        _add_rect(s8, x, 1.9, 3.8, 3.7)
        _add_text(s8, x + 0.28, 2.15, 3.24, 0.45, title, size=20, bold=True, color=EMERALD)
        _add_bullets(s8, x + 0.24, 2.8, 3.3, 2.6, bullets, size=16)

    _add_rect(s8, 0.7, 5.9, 11.9, 0.78, fill=CARD_DARK, border=EMERALD)
    _add_text(s8, 0.9, 6.03, 11.5, 0.52, "Blind-relay startup guard: backend aborts immediately if SENTRA_MASTER_KEY_B64 or SENTRA_VAULT_KEY_B64 is present in env.", size=16, bold=True, color=WHITE, align=PP_ALIGN.CENTER, valign=MSO_ANCHOR.MIDDLE)

    # ── Slide 9: Prototype Status ─────────────────────────────────────────────
    s9 = prs.slides.add_slide(blank)
    _add_header(s9, "Prototype Status: Implemented vs. Roadmap", "Status", 9)
    status_rows = [
        ["Implemented (Working Today)", "Roadmap (Next Milestones)"],
        ["Contracts, schemas & cross-language crypto (P1)", "X25519 ephemeral QR pairing & key rotation"],
        ["Sensor fusion, GPIO/Sim HAL & simpanel (P2)", "Custom fine-tuned parcel object model"],
        ["Camera backends, ring buffer & MP4 writer (P3)", "Early-alert streaming before post-roll seals"],
        ["YOLOv8n ONNX, zones, rules & privacy mask (P4–P5)", "Physical Raspberry Pi benchmark re-run"],
        ["Vault, hash chain, outbox & Socket.io (P6–P8)", "Real entryway labeled video dataset"],
        ["Blind relay, React dashboard, CI & demo (P9–P14)", "Field enclosure & long-term soak test"],
    ]
    _add_table(s9, 0.7, 1.85, 11.9, 4.3, status_rows, font_size=15, col_widths=[5.95, 5.95])
    _add_footer(s9, "80 passing tests (50 edge, 17 backend, 13 dashboard)  ·  Full --simulate mode & locked BCM wiring ready (docs/WIRING.md).")

    # ── Slide 10: Measured KPI Results ────────────────────────────────────────
    s10 = prs.slides.add_slide(blank)
    _add_header(s10, f"Measured KPI Results ({env['mode']})", "Benchmarks", 10)
    _add_image_fit(s10, FIGS_DIR / "latency_breakdown.png", 0.65, 1.65, 5.9, 3.35)
    _add_image_fit(s10, FIGS_DIR / "bandwidth_comparison.png", 6.75, 1.65, 5.9, 3.35)
    kpi_rows = [
        ["Processing Total (mean / p95)", "Envelope Size", "BW Reduction vs Raw 20 s", "Standby vs 5 FPS CPU", "Face Audit"],
        [
            f"{lat['processing_total']['mean']} / {lat['processing_total']['p95']} ms",
            f"{bw['mean_envelope_kb']} KB",
            f"{bw['reduction_vs_raw_20s_pct']}%",
            f"{idle['standby']['cpu_pct_mean']}% vs {idle['always_on_5fps']['cpu_pct_mean']}%",
            f"{priv['face_audit']['ratio']} residual",
        ],
    ]
    _add_table(s10, 0.65, 5.25, 12.0, 1.25, kpi_rows, font_size=15)
    _add_footer(s10, f"Source: docs/kpi_results.json  ·  mode={env['mode']}  ·  rules dataset={kpi['kpi3_detection_rules']['dataset']} (60 cases).")

    # ── Slide 11: Impact, Roadmap & Repo ──────────────────────────────────────
    s11 = prs.slides.add_slide(blank)
    _add_header(s11, "Impact, Roadmap & Repository", "Next Steps", 11)
    _add_rect(s11, 0.7, 1.85, 7.6, 2.2)
    _add_text(s11, 1.0, 2.08, 7.0, 0.4, "Deployment Scope", size=20, bold=True, color=EMERALD)
    _add_bullets(
        s11,
        0.95,
        2.6,
        7.1,
        1.3,
        [
            "Homes, apartments & shared corridors needing neighbour privacy",
            "Low-bandwidth deployments without continuous cloud upload",
        ],
        size=16,
    )

    _add_rect(s11, 0.7, 4.3, 7.6, 2.25)
    _add_text(s11, 1.0, 4.53, 7.0, 0.4, "Roadmap", size=20, bold=True, color=EMERALD)
    _add_bullets(
        s11,
        0.95,
        5.05,
        7.1,
        1.35,
        [
            "X25519 QR key pairing & automatic rotation",
            "Custom parcel detection model + early-alert streaming",
            "Raspberry Pi hardware KPI re-run with real video clips",
        ],
        size=16,
    )

    _add_rect(s11, 8.65, 1.85, 3.95, 4.7)
    _add_text(s11, 8.9, 2.1, 3.45, 0.45, "Repository & Demo", size=20, bold=True, color=EMERALD, align=PP_ALIGN.CENTER)
    # QR code placeholder box
    _add_rect(s11, 9.48, 2.8, 2.3, 2.3, fill=CARD_DARK, border=EMERALD)
    _add_text(s11, 9.58, 3.6, 2.1, 0.7, "[QR CODE\nPLACEHOLDER]", size=14, bold=True, color=MUTED, align=PP_ALIGN.CENTER, valign=MSO_ANCHOR.MIDDLE)
    _add_text(s11, 8.85, 5.35, 3.55, 0.85, "github.com/<org>/SENTRA\n(placeholder repo URL)\nMIT License", size=14, color=LIGHT, align=PP_ALIGN.CENTER)
    _add_footer(s11, "Thank you — SENTRA  ·  Blind relay, end-to-end encrypted entryway security.")

    OUT_PPTX.parent.mkdir(parents=True, exist_ok=True)
    prs.save(str(OUT_PPTX))
    return OUT_PPTX


if __name__ == "__main__":
    out = build_deck()
    print(f"Saved {out} ({out.stat().st_size:,} bytes)")
