# Key Code Excerpts for Reviewer (Phase 14)

### Q-1: Edge Key Derivation, encrypt_payload, decrypt_payload & AAD Builder
**File:** `edge/sentra/crypto.py:29-121`
```python
  29: 
  30: 
  31: def derive_keys(master: bytes | str) -> tuple[bytes, bytes]:
  32:     """Derive ``(enc_key, cmd_key)`` from the 32-byte master key via HKDF-SHA256."""
  33:     master_bytes = _normalize_master(master)
  34:     enc_key = HKDF(
  35:         algorithm=hashes.SHA256(),
  36:         length=KEY_LEN,
  37:         salt=HKDF_SALT,
  38:         info=HKDF_INFO_ENC,
  39:     ).derive(master_bytes)
  40:     cmd_key = HKDF(
  41:         algorithm=hashes.SHA256(),
  42:         length=KEY_LEN,
  43:         salt=HKDF_SALT,
  44:         info=HKDF_INFO_CMD,
  45:     ).derive(master_bytes)
  46:     return enc_key, cmd_key
  47: 
  48: 
  49: def _build_aad(envelope: dict[str, Any]) -> bytes:
  50:     """Build the UTF-8 AAD string bound to envelope routing metadata."""
  51:     aad_str = (
  52:         f"{envelope['v']}|{envelope['event_id']}|"
  53:         f"{envelope['device_id']}|{envelope['created_at']}|{envelope['seq']}"
  54:     )
  55:     return aad_str.encode("utf-8")
  56: 
  57: 
  58: def _build_command_message(command: dict[str, Any]) -> bytes:
  59:     """Build the canonical UTF-8 message string for command HMAC signing."""
  60:     arg = command.get("arg")
  61:     arg_str = "" if arg is None else str(arg)
  62:     msg = f"{command['cmd']}|{arg_str}|{command['ts']}|{command['nonce']}"
  63:     return msg.encode("utf-8")
  64: 
  65: 
  66: def encrypt_payload(
  67:     enc_key: bytes,
  68:     payload: dict[str, Any],
  69:     *,
  70:     event_id: str,
  71:     device_id: str,
  72:     created_at: str,
  73:     seq: int,
  74:     v: int = 1,
  75:     iv: bytes | None = None,
  76: ) -> dict[str, Any]:
  77:     """Encrypt a payload dict into a SENTRA envelope using AES-256-GCM."""
  78:     nonce = os.urandom(IV_LEN) if iv is None else iv
  79:     if len(nonce) != IV_LEN:
  80:         raise ValueError(f"IV must be {IV_LEN} bytes, got {len(nonce)}")
  81: 
  82:     envelope_header: dict[str, Any] = {
  83:         "v": v,
  84:         "event_id": event_id,
  85:         "device_id": device_id,
  86:         "created_at": created_at,
  87:         "seq": seq,
  88:     }
  89:     aad = _build_aad(envelope_header)
  90:     plaintext = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
  91:     ct_and_tag = AESGCM(enc_key).encrypt(nonce, plaintext, aad)
  92: 
  93:     return {
  94:         **envelope_header,
  95:         "iv": base64.b64encode(nonce).decode("ascii"),
  96:         "ct": base64.b64encode(ct_and_tag).decode("ascii"),
  97:     }
  98: 
  99: 
 100: def decrypt_payload(enc_key: bytes, envelope: dict[str, Any]) -> dict[str, Any]:
 101:     """Decrypt and authenticate a SENTRA envelope, returning the parsed payload dict."""
 102:     iv = base64.b64decode(envelope["iv"], validate=True)
 103:     if len(iv) != IV_LEN:
 104:         raise ValueError(f"IV must be {IV_LEN} bytes, got {len(iv)}")
 105:     ct_and_tag = base64.b64decode(envelope["ct"], validate=True)
 106:     aad = _build_aad(envelope)
 107:     plaintext = AESGCM(enc_key).decrypt(iv, ct_and_tag, aad)
 108:     return json.loads(plaintext.decode("utf-8"))
 109: 
 110: 
 111: def sign_command(cmd_key: bytes, command: dict[str, Any]) -> str:
 112:     """Compute lowercase hex HMAC-SHA256 signature for an actuator command."""
 113:     message = _build_command_message(command)
 114:     return hmac.new(cmd_key, message, hashlib.sha256).hexdigest()
 115: 
 116: 
 117: def verify_command(cmd_key: bytes, command: dict[str, Any]) -> bool:
 118:     """Constant-time verification of a command's HMAC-SHA256 signature."""
 119:     provided = command.get("sig")
 120:     if not isinstance(provided, str):
 121:         return False
```

### Q-2: Edge Command Verification, Allowlist, Replay Cache, Rate Limit & Buzzer Clamp
**File:** `edge/sentra/transport.py:280-392`
```python
 280: 
 281:     def _execute_command(self, command: dict[str, Any]) -> None:
 282:         cmd = str(command["cmd"])
 283:         arg = command.get("arg")
 284: 
 285:         if cmd == "BUZZER_ON":
 286:             duration = BUZZER_DEFAULT_S if arg is None else max(0.0, min(BUZZER_MAX_S, float(arg)))
 287:             self.last_buzzer_duration_s = duration
 288:             if self.hardware is not None:
 289:                 self.hardware.set_buzzer(True)
 290:                 if self._buzzer_timer is not None:
 291:                     self._buzzer_timer.cancel()
 292:                 if duration > 0:
 293:                     self._buzzer_timer = threading.Timer(
 294:                         duration, lambda: self.hardware.set_buzzer(False) if self.hardware else None
 295:                     )
 296:                     self._buzzer_timer.daemon = True
 297:                     self._buzzer_timer.start()
 298:         elif cmd == "LED_ON":
 299:             if self.hardware is not None:
 300:                 self.hardware.set_led(True)
 301:         elif cmd == "LED_OFF":
 302:             if self.hardware is not None:
 303:                 self.hardware.set_led(False)
 304:         elif cmd == "VERIFY_CHAIN":
 305:             verdict = "MISSING rows"
 306:             tip_seq = 0
 307:             tip_hash = "0" * 64
 308:             if self.vault is not None:
 309:                 from verify_chain import verify as verify_vault_chain  # noqa: PLC0415
 310: 
 311:                 try:
 312:                     result = verify_vault_chain(
 313:                         self.vault.db_path,
 314:                         backend_url=self.backend_url,
 315:                         device_token=self.device_token,
 316:                     )
 317:                 except Exception:
 318:                     result = verify_vault_chain(
 319:                         self.vault.db_path,
 320:                         anchors=self.vault.get_anchors(),
 321:                     )
 322:                 verdict = result.verdict
 323:                 tip_seq = result.tip_seq
 324:                 tip_hash = result.tip_hash
 325: 
 326:             self._chain_check_seq += 1
 327:             created_at = _iso_now()
 328:             event_id = str(uuid.uuid4())
 329:             payload = {
 330:                 "category": "chain_check",
 331:                 "confidence": 1.0,
 332:                 "trigger_source": "door",
 333:                 "rule_detail": verdict,
 334:                 "detections": [],
 335:                 "masked": {"mode": "none", "persons": 0, "faces_found": 0},
 336:                 "snapshot_jpeg_b64": None,
 337:                 "snapshot_withheld": False,
 338:                 "clip": {"sha256": "0" * 64, "stored_bytes": 0, "seconds": 0.0, "raw_bytes_equiv": 0},
 339:                 "chain": {"seq": tip_seq, "row_hash": tip_hash},
 340:                 "timings_ms": {
 341:                     "freeze_to_infer": 0.0,
 342:                     "infer": 0.0,
 343:                     "mask": 0.0,
 344:                     "store": 0.0,
 345:                     "encrypt": 0.0,
 346:                     "send": 0.0,
 347:                     "processing_total": 0.0,
 348:                     "time_to_alert": 0.0,
 349:                 },
 350:             }
 351:             envelope = encrypt_payload(
 352:                 self.enc_key,
 353:                 payload,
 354:                 event_id=event_id,
 355:                 device_id=self.device_id,
 356:                 created_at=created_at,
 357:                 seq=self._chain_check_seq,
 358:             )
 359:             self.enqueue_envelope(envelope)
 360: 
 361:     def handle_command(self, command: dict[str, Any]) -> dict[str, Any]:
 362:         """Validate and execute an inbound command, returning the exact ``ack`` payload."""
 363:         with self._cmd_lock:
 364:             # 1. bad_sig
 365:             if not verify_command(self.cmd_key, command):
 366:                 return self._reject(command, "bad_sig")
 367: 
 368:             # 2. stale
 369:             ts = command.get("ts")
 370:             if not isinstance(ts, (int, float)) or abs(self._time_ms() - int(ts)) > STALE_WINDOW_MS:
 371:                 return self._reject(command, "stale")
 372: 
 373:             # 3. replay
 374:             nonce = str(command.get("nonce", ""))
 375:             if not nonce or nonce in self._seen_nonces:
 376:                 return self._reject(command, "replay")
 377:             self._record_nonce(nonce)
 378: 
 379:             # 4. not_allowed
 380:             cmd = str(command.get("cmd", ""))
 381:             if cmd not in ALLOWED_COMMANDS:
 382:                 return self._reject(command, "not_allowed")
 383: 
 384:             # 5. rate_limited
 385:             now_mono = self._mono()
 386:             if (
 387:                 self._last_accepted_mono is not None
 388:                 and (now_mono - self._last_accepted_mono) < MIN_COMMAND_INTERVAL_S
 389:             ):
 390:                 return self._reject(command, "rate_limited")
 391: 
 392:             self._last_accepted_mono = now_mono
```

### Q-3: SensorFusion State Machine Core
**File:** `edge/sentra/fusion.py:119-200`
```python
 119:     def update(
 120:         self,
 121:         *,
 122:         pir: bool,
 123:         radar: bool,
 124:         door_open: bool,
 125:         distance_cm: float | None = None,
 126:     ) -> TriggerEvent | None:
 127:         """Process one sensor snapshot and return a ``TriggerEvent`` if triggered."""
 128:         now = float(self._clock())
 129: 
 130:         pir_rise = pir and not self._prev_pir
 131:         radar_rise = radar and not self._prev_radar
 132:         door_rise = door_open and not self._prev_door_open
 133: 
 134:         self._prev_pir = pir
 135:         self._prev_radar = radar
 136:         self._prev_door_open = door_open
 137: 
 138:         # Record & debounce rising edges (always log raw PIR/radar edges for KPI analysis).
 139:         if pir_rise and self._debounced(self._last_pir_edge_ts, now):
 140:             self._last_pir_edge_ts = now
 141:             self._pending_pir_ts = now
 142:             self._append_edge_log("pir", now)
 143: 
 144:         if radar_rise and self._debounced(self._last_radar_edge_ts, now):
 145:             self._last_radar_edge_ts = now
 146:             self._pending_radar_ts = now
 147:             self._append_edge_log("radar", now)
 148: 
 149:         door_triggered = False
 150:         if door_rise and self._debounced(self._last_door_edge_ts, now):
 151:             self._last_door_edge_ts = now
 152:             door_triggered = True
 153: 
 154:         # Always collect startup ultrasonic baseline readings even during cooldown.
 155:         baseline_ready = False
 156:         if distance_cm is not None:
 157:             baseline_ready = self._update_ultrasonic_baseline(distance_cm)
 158: 
 159:         if self._in_cooldown(now):
 160:             # Drop stale pending edges accumulated during cooldown.
 161:             self._pending_pir_ts = None
 162:             self._pending_radar_ts = None
 163:             self._drop_since = None
 164:             return None
 165: 
 166:         # Trigger B: door reed switch opens (instant, bypasses fusion).
 167:         if door_triggered:
 168:             return self._emit("door", now, {"door_open": True})
 169: 
 170:         # Trigger A: PIR + radar rising within coincidence window.
 171:         if self._pending_pir_ts is not None and self._pending_radar_ts is not None:
 172:             delta_s = abs(self._pending_pir_ts - self._pending_radar_ts)
 173:             if delta_s <= self.coincidence_s:
 174:                 return self._emit("pir+radar", now, {"coincidence_delta_s": delta_s})
 175:             # Expire whichever edge fell outside the window.
 176:             if self._pending_pir_ts < self._pending_radar_ts:
 177:                 self._pending_pir_ts = None
 178:             else:
 179:                 self._pending_radar_ts = None
 180: 
 181:         # Trigger C: ultrasonic distance drops >= drop_cm and persists >= persist_s.
 182:         if distance_cm is not None and baseline_ready and self.baseline_cm is not None:
 183:             drop = self.baseline_cm - float(distance_cm)
 184:             if drop >= self.drop_cm:
 185:                 if self._drop_since is None:
 186:                     self._drop_since = now
 187:                 elif (now - self._drop_since) >= self.persist_s:
 188:                     return self._emit(
 189:                         "ultrasonic",
 190:                         now,
 191:                         {
 192:                             "baseline_cm": self.baseline_cm,
 193:                             "distance_cm": float(distance_cm),
 194:                             "drop_cm": drop,
 195:                             "persisted_s": now - self._drop_since,
 196:                         },
 197:                     )
 198:             else:
 199:                 self._drop_since = None
 200: 
```

### Q-4: Rule Engine (All 3 Rules & Priority)
**File:** `edge/sentra/vision/rules.py:91-180`
```python
  91: 
  92: def evaluate_rules(
  93:     frame_detections: Sequence[Mapping[str, Any]],
  94:     trigger_source: str,
  95:     current_time: str | dt_time | datetime,
  96:     config: Mapping[str, Any] | None = None,
  97: ) -> RuleMatch | None:
  98:     """Evaluate SENTRA classification rules against sampled session detections.
  99: 
 100:     Priority order when multiple rules match:
 101:         ``package_delivery`` > ``doorstep_loitering`` > ``night_presence``.
 102: 
 103:     Returns ``None`` if no rule matches (caller discards the session).
 104:     """
 105:     cfg = config or {}
 106:     night_start = _cfg_get(cfg, "night_start", "22:00")
 107:     night_end = _cfg_get(cfg, "night_end", "05:00")
 108:     loiter_s = float(_cfg_get(cfg, "loiter_s", 20.0))
 109:     ultrasonic_drop = bool(_cfg_get(cfg, "ultrasonic_drop", False))
 110:     zones = _cfg_get(cfg, "zones", [])
 111:     default_frame_size = tuple(_cfg_get(cfg, "frame_size", (640, 480)))
 112: 
 113:     max_person_conf = 0.0
 114:     any_person = False
 115: 
 116:     # Consecutive-frame tracking for night_presence.
 117:     consec_person = 0
 118:     consec_confs: list[float] = []
 119:     best_night_conf: float | None = None
 120: 
 121:     # Continuous in-zone duration tracking for doorstep_loitering.
 122:     zone_start_ts: float | None = None
 123:     zone_confs: list[float] = []
 124:     best_loiter_s = 0.0
 125:     best_loiter_conf = 0.0
 126: 
 127:     for frame in frame_detections:
 128:         ts = float(frame["ts"])
 129:         persons = _person_detections(frame)
 130: 
 131:         if persons:
 132:             any_person = True
 133:             frame_max_conf = max(float(p.get("conf", 0.0)) for p in persons)
 134:             max_person_conf = max(max_person_conf, frame_max_conf)
 135:             consec_person += 1
 136:             consec_confs.append(frame_max_conf)
 137:             if consec_person >= 2:
 138:                 pair_avg = sum(consec_confs[-2:]) / 2.0
 139:                 if best_night_conf is None or pair_avg > best_night_conf:
 140:                     best_night_conf = pair_avg
 141:         else:
 142:             consec_person = 0
 143:             consec_confs = []
 144: 
 145:         zone_conf = _best_in_zone_conf(frame, zones, default_frame_size)
 146:         if zone_conf is not None:
 147:             if zone_start_ts is None:
 148:                 zone_start_ts = ts
 149:                 zone_confs = [zone_conf]
 150:             else:
 151:                 zone_confs.append(zone_conf)
 152:             duration = ts - zone_start_ts
 153:             if duration >= loiter_s and duration >= best_loiter_s:
 154:                 best_loiter_s = duration
 155:                 best_loiter_conf = sum(zone_confs) / len(zone_confs)
 156:         else:
 157:             zone_start_ts = None
 158:             zone_confs = []
 159: 
 160:     matched: list[tuple[str, float, str]] = []
 161: 
 162:     # Rule 1 (highest priority): package_delivery.
 163:     if any_person and (trigger_source == "ultrasonic" or ultrasonic_drop):
 164:         conf = min(0.99, round(0.55 * max_person_conf + 0.45, 4))
 165:         matched.append(("package_delivery", conf, f"package_delivery (trigger={trigger_source})"))
 166: 
 167:     # Rule 2: doorstep_loitering.
 168:     if best_loiter_s >= loiter_s:
 169:         conf = round(best_loiter_conf, 4)
 170:         matched.append(("doorstep_loitering", conf, f"doorstep_loitering ({best_loiter_s:.1f}s in zone)"))
 171: 
 172:     # Rule 3: night_presence.
 173:     if is_night_time(current_time, night_start, night_end) and best_night_conf is not None:
 174:         conf = round(best_night_conf, 4)
 175:         matched.append(("night_presence", conf, "night_presence (>=2 consecutive frames)"))
 176: 
 177:     if not matched:
 178:         return None
 179: 
 180:     top_category, top_conf, _ = matched[0]
```

### Q-5: Privacy Masking & Low-Confidence Withhold Logic
**File:** `edge/sentra/privacy.py:149-256`
```python
 149:         "max_width": int(priv.get("max_width", DEFAULT_MAX_WIDTH)),
 150:         "jpeg_quality": int(priv.get("jpeg_quality", DEFAULT_JPEG_QUALITY)),
 151:         "yunet_model_path": str(priv.get("yunet_model_path", DEFAULT_YUNET_PATH)),
 152:         "static_masks": list(priv.get("static_masks") or []),
 153:     }
 154: 
 155: 
 156: def mask_snapshot(
 157:     frame: np.ndarray,
 158:     person_boxes: Sequence[Sequence[float] | Mapping[str, Any]],
 159:     static_masks: Sequence[Sequence[Point] | Mapping[str, Any]] | None = None,
 160:     mode: str = DEFAULT_MODE,
 161:     *,
 162:     face_detector: YuNetFaceDetector | Any | None = None,
 163: ) -> tuple[np.ndarray, int]:
 164:     """Return ``(masked_frame, faces_found)`` without mutating the input frame.
 165: 
 166:     Modes:
 167:     - ``"person_box"`` (default): pixelate + blur each full person bounding box.
 168:     - ``"face_plus_head"``: blur detected faces; if no face is found in a person
 169:       box, blur the top 30% of that box as a guaranteed fail-safe.
 170:     - ``"face_only"``: blur detected faces inside each person box.
 171:     """
 172:     if mode not in {"person_box", "face_plus_head", "face_only"}:
 173:         raise ValueError(f"Unsupported masking mode: {mode!r}")
 174: 
 175:     out = frame.copy()
 176:     h, w = out.shape[:2]
 177:     detector = face_detector if face_detector is not None else YuNetFaceDetector()
 178:     faces_found = 0
 179: 
 180:     for item in person_boxes:
 181:         clipped = _clip_box(_extract_bbox(item), w, h)
 182:         if clipped is None:
 183:             continue
 184:         x1, y1, x2, y2 = clipped
 185:         crop = frame[y1:y2, x1:x2]
 186:         face_boxes = detector.detect_faces(crop)
 187:         faces_found += len(face_boxes)
 188: 
 189:         if mode == "person_box":
 190:             out[y1:y2, x1:x2] = _blur_and_pixelate(out[y1:y2, x1:x2], pixel_blocks=8)
 191:         elif mode == "face_plus_head":
 192:             if face_boxes:
 193:                 for fx1, fy1, fx2, fy2 in face_boxes:
 194:                     roi = out[y1 + fy1 : y1 + fy2, x1 + fx1 : x1 + fx2]
 195:                     out[y1 + fy1 : y1 + fy2, x1 + fx1 : x1 + fx2] = _blur_and_pixelate(
 196:                         roi, pixel_blocks=6
 197:                     )
 198:             else:
 199:                 # Fail-safe: always obscure top 30% (head region) of person box.
 200:                 head_y2 = y1 + max(1, int(round((y2 - y1) * 0.30)))
 201:                 out[y1:head_y2, x1:x2] = _blur_and_pixelate(
 202:                     out[y1:head_y2, x1:x2], pixel_blocks=6
 203:                 )
 204:         else:  # face_only
 205:             for fx1, fy1, fx2, fy2 in face_boxes:
 206:                 roi = out[y1 + fy1 : y1 + fy2, x1 + fx1 : x1 + fx2]
 207:                 out[y1 + fy1 : y1 + fy2, x1 + fx1 : x1 + fx2] = _blur_and_pixelate(
 208:                     roi, pixel_blocks=6
 209:                 )
 210: 
 211:     if static_masks:
 212:         _apply_static_masks(out, static_masks)
 213: 
 214:     return out, faces_found
 215: 
 216: 
 217: def _resize_max_width(image: np.ndarray, max_width: int = DEFAULT_MAX_WIDTH) -> np.ndarray:
 218:     h, w = image.shape[:2]
 219:     if w <= max_width or w <= 0:
 220:         return image
 221:     scale = float(max_width) / float(w)
 222:     new_h = max(1, int(round(h * scale)))
 223:     return cv2.resize(image, (int(max_width), new_h), interpolation=cv2.INTER_AREA)
 224: 
 225: 
 226: def has_low_confidence_person(frame_detections: Sequence[Mapping[str, Any]]) -> bool:
 227:     """Return True if any person detection falls in the ambiguous ``[0.25, 0.50)`` band."""
 228:     for record in frame_detections:
 229:         for det in record.get("detections") or []:
 230:             if det.get("cls") == "person":
 231:                 conf = float(det.get("conf", 0.0))
 232:                 if LOW_CONF_MIN <= conf < LOW_CONF_MAX:
 233:                     return True
 234:     return False
 235: 
 236: 
 237: def build_masked_snapshot(
 238:     frames: Sequence[tuple[float, bytes]],
 239:     frame_detections: Sequence[Mapping[str, Any]],
 240:     *,
 241:     static_masks: Sequence[Sequence[Point] | Mapping[str, Any]] | None = None,
 242:     mode: str = DEFAULT_MODE,
 243:     category: str = "",
 244:     ultrasonic_ts: float | None = None,
 245:     max_width: int = DEFAULT_MAX_WIDTH,
 246:     jpeg_quality: int = DEFAULT_JPEG_QUALITY,
 247:     face_detector: YuNetFaceDetector | Any | None = None,
 248: ) -> tuple[bytes | None, dict[str, Any]]:
 249:     """Select, mask, resize (<=480px), and JPEG-encode a privacy-safe snapshot.
 250: 
 251:     Returns ``(jpeg_bytes | None, masked_meta)`` where ``masked_meta`` has keys
 252:     ``mode``, ``persons``, ``faces_found``, and ``snapshot_withheld``.
 253:     """
 254:     if has_low_confidence_person(frame_detections):
 255:         total_persons = max(
 256:             (
```

### Q-6: Vault Append, Hash Chain & Retention Cleanup
**File:** `edge/sentra/vault.py:168-293`
```python
 168:                 CREATE TABLE IF NOT EXISTS anchor_queue (
 169:                     seq INTEGER PRIMARY KEY,
 170:                     row_hash TEXT,
 171:                     sent INTEGER DEFAULT 0,
 172:                     attempts INTEGER DEFAULT 0
 173:                 );
 174:                 """
 175:             )
 176: 
 177:     def append_event(
 178:         self,
 179:         *,
 180:         event_id: str,
 181:         device_id: str,
 182:         created_at: str,
 183:         category: str,
 184:         plaintext_clip_path: str | Path,
 185:         secure_delete_source: bool = True,
 186:     ) -> VaultEntry:
 187:         """Encrypt the raw clip, securely delete the temp file, append row + anchor atomically."""
 188:         enc_clip_path = self.clips_dir / f"{event_id}.mp4.enc"
 189:         clip_sha256, clip_bytes = encrypt_clip_file(
 190:             plaintext_clip_path,
 191:             enc_clip_path,
 192:             self._vault_key,
 193:             secure_delete_source=secure_delete_source,
 194:         )
 195: 
 196:         conn = self._connect()
 197:         try:
 198:             conn.execute("BEGIN IMMEDIATE")
 199:             row = conn.execute(
 200:                 "SELECT seq, row_hash FROM events_log ORDER BY seq DESC LIMIT 1"
 201:             ).fetchone()
 202:             if row is None:
 203:                 seq = 1
 204:                 prev_hash = GENESIS_PREV
 205:             else:
 206:                 seq = int(row["seq"]) + 1
 207:                 prev_hash = str(row["row_hash"])
 208: 
 209:             record = {
 210:                 "seq": seq,
 211:                 "event_id": event_id,
 212:                 "device_id": device_id,
 213:                 "created_at": created_at,
 214:                 "category": category,
 215:                 "clip_sha256": clip_sha256,
 216:                 "clip_bytes": clip_bytes,
 217:             }
 218:             row_hash = compute_row_hash(prev_hash, record)
 219: 
 220:             conn.execute(
 221:                 """
 222:                 INSERT INTO events_log (
 223:                     seq, event_id, device_id, created_at, category,
 224:                     clip_path, clip_sha256, clip_bytes, prev_hash, row_hash
 225:                 ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
 226:                 """,
 227:                 (
 228:                     seq,
 229:                     event_id,
 230:                     device_id,
 231:                     created_at,
 232:                     category,
 233:                     str(enc_clip_path),
 234:                     clip_sha256,
 235:                     clip_bytes,
 236:                     prev_hash,
 237:                     row_hash,
 238:                 ),
 239:             )
 240:             conn.execute(
 241:                 """
 242:                 INSERT INTO anchor_queue (seq, row_hash, sent, attempts)
 243:                 VALUES (?, ?, 0, 0)
 244:                 """,
 245:                 (seq, row_hash),
 246:             )
 247:             conn.commit()
 248:         except Exception:
 249:             conn.rollback()
 250:             raise
 251:         finally:
 252:             conn.close()
 253: 
 254:         return VaultEntry(
 255:             seq=seq,
 256:             event_id=event_id,
 257:             device_id=device_id,
 258:             created_at=created_at,
 259:             category=category,
 260:             clip_path=enc_clip_path,
 261:             clip_sha256=clip_sha256,
 262:             clip_bytes=clip_bytes,
 263:             prev_hash=prev_hash,
 264:             row_hash=row_hash,
 265:         )
 266: 
 267:     def get_anchors(self) -> dict[int, str]:
 268:         """Return ``{seq: row_hash}`` for all queued anchors."""
 269:         with self._connect() as conn:
 270:             rows = conn.execute("SELECT seq, row_hash FROM anchor_queue ORDER BY seq ASC").fetchall()
 271:         return {int(r["seq"]): str(r["row_hash"]) for r in rows}
 272: 
 273:     def pending_anchors(self, limit: int = 50) -> list[dict[str, Any]]:
 274:         """Return unsent anchor entries ready to POST to ``/api/anchors``."""
 275:         with self._connect() as conn:
 276:             rows = conn.execute(
 277:                 "SELECT seq, row_hash, attempts FROM anchor_queue WHERE sent = 0 ORDER BY seq ASC LIMIT ?",
 278:                 (int(limit),),
 279:             ).fetchall()
 280:         return [
 281:             {"seq": int(r["seq"]), "row_hash": str(r["row_hash"]), "attempts": int(r["attempts"])}
 282:             for r in rows
 283:         ]
 284: 
 285:     def mark_anchor_sent(self, seq: int) -> None:
 286:         with self._connect() as conn:
 287:             conn.execute(
 288:                 "UPDATE anchor_queue SET sent = 1, attempts = attempts + 1 WHERE seq = ?",
 289:                 (int(seq),),
 290:             )
 291: 
 292:     def record_anchor_attempt(self, seq: int) -> None:
 293:         with self._connect() as conn:
```

### Q-6b: verify_chain.verify()
**File:** `edge/tools/verify_chain.py:52-138`
```python
  52:     items = data.get("anchors", data) if isinstance(data, dict) else data
  53:     return _normalize_anchors(items)
  54: 
  55: 
  56: def verify(
  57:     db_path: str | Path,
  58:     anchors: Mapping[int | str, str] | Sequence[Mapping[str, Any]] | None = None,
  59:     backend_url: str | None = None,
  60:     device_token: str | None = None,
  61: ) -> VerifyResult:
  62:     """Verify the entire ``events_log`` hash chain, clip hashes, and external anchors.
  63: 
  64:     Returns a ``VerifyResult`` whose ``verdict`` is one of:
  65:     - ``OK``
  66:     - ``BROKEN at seq N``
  67:     - ``MISSING rows``
  68:     - ``ANCHOR MISMATCH at seq N``
  69:     """
  70:     path = Path(db_path)
  71:     if not path.exists():
  72:         return VerifyResult(False, "MISSING rows", 0, 0, GENESIS_PREV)
  73: 
  74:     anchor_map = _normalize_anchors(anchors)
  75:     if not anchor_map and backend_url:
  76:         anchor_map = _fetch_backend_anchors(backend_url, device_token)
  77: 
  78:     conn = sqlite3.connect(str(path))
  79:     conn.row_factory = sqlite3.Row
  80:     try:
  81:         rows = conn.execute(
  82:             """
  83:             SELECT seq, event_id, device_id, created_at, category,
  84:                    clip_path, clip_sha256, clip_bytes, prev_hash, row_hash
  85:             FROM events_log
  86:             ORDER BY seq ASC
  87:             """
  88:         ).fetchall()
  89:     finally:
  90:         conn.close()
  91: 
  92:     max_local_seq = int(rows[-1]["seq"]) if rows else 0
  93:     if anchor_map and max(anchor_map.keys()) > max_local_seq:
  94:         tip_hash = str(rows[-1]["row_hash"]) if rows else GENESIS_PREV
  95:         return VerifyResult(False, "MISSING rows", len(rows), max_local_seq, tip_hash)
  96: 
  97:     expected_prev = GENESIS_PREV
  98:     expected_seq = 1
  99:     local_hashes: dict[int, str] = {}
 100: 
 101:     for row in rows:
 102:         seq = int(row["seq"])
 103:         if seq != expected_seq:
 104:             return VerifyResult(False, f"BROKEN at seq {expected_seq}", len(local_hashes), max_local_seq, expected_prev)
 105: 
 106:         if str(row["prev_hash"]) != expected_prev:
 107:             return VerifyResult(False, f"BROKEN at seq {seq}", len(local_hashes), max_local_seq, expected_prev)
 108: 
 109:         clip_path = Path(str(row["clip_path"]))
 110:         if not clip_path.exists():
 111:             return VerifyResult(False, f"BROKEN at seq {seq}", len(local_hashes), max_local_seq, expected_prev)
 112: 
 113:         actual_sha256, actual_bytes = sha256_file(clip_path)
 114:         if actual_sha256 != str(row["clip_sha256"]) or actual_bytes != int(row["clip_bytes"]):
 115:             return VerifyResult(False, f"BROKEN at seq {seq}", len(local_hashes), max_local_seq, expected_prev)
 116: 
 117:         record = {
 118:             "seq": seq,
 119:             "event_id": str(row["event_id"]),
 120:             "device_id": str(row["device_id"]),
 121:             "created_at": str(row["created_at"]),
 122:             "category": str(row["category"]),
 123:             "clip_sha256": str(row["clip_sha256"]),
 124:             "clip_bytes": int(row["clip_bytes"]),
 125:         }
 126:         recomputed = compute_row_hash(expected_prev, record)
 127:         if recomputed != str(row["row_hash"]):
 128:             return VerifyResult(False, f"BROKEN at seq {seq}", len(local_hashes), max_local_seq, expected_prev)
 129: 
 130:         local_hashes[seq] = recomputed
 131:         expected_prev = recomputed
 132:         expected_seq += 1
 133: 
 134:     # Compare against external anchors (catches full chain recomputation).
 135:     for a_seq in sorted(anchor_map.keys()):
 136:         if a_seq not in local_hashes:
 137:             return VerifyResult(False, "MISSING rows", len(local_hashes), max_local_seq, expected_prev)
 138:         if local_hashes[a_seq] != anchor_map[a_seq]:
```

### Q-7: Outbox Sender, Anchor Shipper & Heartbeat
**File:** `edge/sentra/transport.py:183-259`
```python
 183:         self.last_buzzer_duration_s: float | None = None
 184:         self._chain_check_seq = 100000
 185: 
 186:         self._stop_event = threading.Event()
 187:         self._sender_thread: threading.Thread | None = None
 188:         self._heartbeat_thread: threading.Thread | None = None
 189:         self._sio: socketio.Client | None = None
 190:         self.rejected_commands: list[dict[str, Any]] = []
 191: 
 192:     def _headers(self) -> dict[str, str]:
 193:         return {
 194:             "X-Device-Token": self.device_token,
 195:             "Content-Type": "application/json",
 196:         }
 197: 
 198:     def enqueue_envelope(self, envelope: dict[str, Any]) -> bool:
 199:         return self.outbox.enqueue_envelope(envelope)
 200: 
 201:     def drain_outbox_once(self, *, now_ts: float | None = None, timeout: float = 5.0) -> tuple[int, int]:
 202:         """Attempt to send all ready pending envelopes. Returns ``(sent_count, failed_count)``."""
 203:         sent = 0
 204:         failed = 0
 205:         url = f"{self.backend_url}/api/events"
 206:         for item in self.outbox.pending(now_ts=now_ts):
 207:             event_id = item["event_id"]
 208:             try:
 209:                 resp = requests.post(url, json=item["envelope"], headers=self._headers(), timeout=timeout)
 210:                 if resp.status_code in (200, 201):
 211:                     self.outbox.mark_sent(event_id)
 212:                     sent += 1
 213:                 else:
 214:                     self.outbox.mark_retry(event_id, item["attempts"], now_ts=now_ts)
 215:                     failed += 1
 216:             except requests.RequestException:
 217:                 self.outbox.mark_retry(event_id, item["attempts"], now_ts=now_ts)
 218:                 failed += 1
 219:         return sent, failed
 220: 
 221:     def drain_anchors_once(self, *, timeout: float = 5.0) -> tuple[int, int]:
 222:         """Attempt to POST pending vault anchors to ``/api/anchors``."""
 223:         if self.vault is None:
 224:             return 0, 0
 225:         sent = 0
 226:         failed = 0
 227:         url = f"{self.backend_url}/api/anchors"
 228:         for entry in self.vault.pending_anchors():
 229:             seq = entry["seq"]
 230:             payload = {"device_id": self.device_id, "seq": seq, "row_hash": entry["row_hash"]}
 231:             try:
 232:                 resp = requests.post(url, json=payload, headers=self._headers(), timeout=timeout)
 233:                 if resp.status_code in (200, 201):
 234:                     self.vault.mark_anchor_sent(seq)
 235:                     sent += 1
 236:                 else:
 237:                     self.vault.record_anchor_attempt(seq)
 238:                     failed += 1
 239:             except requests.RequestException:
 240:                 self.vault.record_anchor_attempt(seq)
 241:                 failed += 1
 242:         return sent, failed
 243: 
 244:     def send_heartbeat(self, *, timeout: float = 5.0) -> bool:
 245:         """Send a single heartbeat payload to ``POST /api/heartbeat``."""
 246:         payload = {
 247:             "device_id": self.device_id,
 248:             "ts": self._time_ms(),
 249:             "uptime_s": round(max(0.0, self._mono() - self._start_mono), 2),
 250:             "queue_depth": self.outbox.queue_depth(),
 251:             "cpu_pct": float(psutil.cpu_percent(interval=None)),
 252:         }
 253:         try:
 254:             resp = requests.post(
 255:                 f"{self.backend_url}/api/heartbeat",
 256:                 json=payload,
 257:                 headers=self._headers(),
 258:                 timeout=timeout,
 259:             )
```

### Q-8a: Backend POST/GET /api/events
**File:** `backend/src/routes/events.js:1-53`
```javascript
   1: /**
   2:  * Encrypted event envelope relay routes.
   3:  * Never decrypts, inspects, or logs plaintext event payloads.
   4:  */
   5: 
   6: import { Router } from "express";
   7: import { requireDeviceToken, requireJwt } from "../auth.js";
   8: import { validateEnvelope } from "../validators.js";
   9: 
  10: export function createEventsRouter({ db, sockets, jwtSecret, deviceApiKey }) {
  11:   const router = Router();
  12: 
  13:   router.post("/", requireDeviceToken(deviceApiKey), (req, res) => {
  14:     const envelope = req.body;
  15:     if (!validateEnvelope(envelope)) {
  16:       return res.status(400).json({
  17:         error: "invalid_envelope",
  18:         details: validateEnvelope.errors,
  19:       });
  20:     }
  21: 
  22:     const sizeBytes = Buffer.byteLength(JSON.stringify(envelope), "utf8");
  23:     const result = db.insertEvent(envelope, sizeBytes);
  24: 
  25:     if (result.inserted) {
  26:       sockets.emitEventNew({
  27:         ...envelope,
  28:         size_bytes: result.size_bytes,
  29:         received_at: result.received_at,
  30:       });
  31:       return res.status(201).json({
  32:         event_id: envelope.event_id,
  33:         duplicate: false,
  34:         size_bytes: result.size_bytes,
  35:         received_at: result.received_at,
  36:       });
  37:     }
  38: 
  39:     return res.status(200).json({
  40:       event_id: envelope.event_id,
  41:       duplicate: true,
  42:     });
  43:   });
  44: 
  45:   router.get("/", requireJwt(jwtSecret), (req, res) => {
  46:     const limit = req.query.limit ? Number(req.query.limit) : 100;
  47:     const since = req.query.since ? String(req.query.since) : null;
  48:     const events = db.listEvents({ limit, since });
  49:     return res.status(200).json({ events });
  50:   });
  51: 
  52:   return router;
  53: }
```

### Q-8b: Backend POST/GET /api/anchors
**File:** `backend/src/routes/anchors.js:1-52`
```javascript
   1: /**
   2:  * Tamper-evident hash-chain anchor routes.
   3:  */
   4: 
   5: import { Router } from "express";
   6: import { requireDeviceToken, requireJwtOrDeviceToken } from "../auth.js";
   7: 
   8: export function createAnchorsRouter({ db, sockets, jwtSecret, deviceApiKey }) {
   9:   const router = Router();
  10: 
  11:   router.post("/", requireDeviceToken(deviceApiKey), (req, res) => {
  12:     const { device_id, seq, row_hash, ts } = req.body || {};
  13:     if (
  14:       typeof device_id !== "string" ||
  15:       !device_id ||
  16:       !Number.isInteger(seq) ||
  17:       seq < 1 ||
  18:       typeof row_hash !== "string" ||
  19:       !/^[0-9a-f]{64}$/.test(row_hash)
  20:     ) {
  21:       return res.status(400).json({ error: "invalid_anchor" });
  22:     }
  23: 
  24:     const anchoredAt = ts ? new Date(Number(ts)).toISOString() : new Date().toISOString();
  25:     const result = db.recordAnchor({ device_id, seq, row_hash, anchored_at: anchoredAt });
  26: 
  27:     if (result.status === "inserted") {
  28:       return res.status(201).json({ status: "anchored", anchor: result.anchor });
  29:     }
  30:     if (result.status === "duplicate") {
  31:       return res.status(200).json({ status: "duplicate", anchor: result.anchor });
  32:     }
  33: 
  34:     // Different hash for the same (device_id, seq) -> critical tamper alert.
  35:     const alert = db.insertAlert({
  36:       ts: Date.now(),
  37:       type: "anchor_conflict",
  38:       detail: `Anchor conflict for ${device_id} seq ${seq}: expected ${result.existing.row_hash}, got ${row_hash}`,
  39:     });
  40:     sockets.emitAlertNew(alert);
  41:     return res.status(409).json({
  42:       error: "anchor_conflict",
  43:       expected_hash: result.existing.row_hash,
  44:       received_hash: row_hash,
  45:     });
  46:   });
  47: 
  48:   router.get("/", requireJwtOrDeviceToken({ jwtSecret, deviceApiKey }), (req, res) => {
  49:     const deviceId = req.query.device_id ? String(req.query.device_id) : null;
  50:     const anchors = db.listAnchors(deviceId);
  51:     return res.status(200).json({ anchors });
  52:   });
```

### Q-8c: Backend POST /api/commands
**File:** `backend/src/routes/commands.js:1-46`
```javascript
   1: /**
   2:  * Signed actuator command relay route (rate-limited).
   3:  * The relay validates schema only and never holds command-signing keys.
   4:  */
   5: 
   6: import { Router } from "express";
   7: import { rateLimit } from "express-rate-limit";
   8: import { requireJwt } from "../auth.js";
   9: import { validateCommand } from "../validators.js";
  10: 
  11: export function createCommandsRouter({ db, sockets, jwtSecret }) {
  12:   const router = Router();
  13: 
  14:   const limiter = rateLimit({
  15:     windowMs: 10_000,
  16:     max: 15,
  17:     standardHeaders: true,
  18:     legacyHeaders: false,
  19:     message: { error: "rate_limited" },
  20:   });
  21: 
  22:   router.post("/", requireJwt(jwtSecret), limiter, (req, res) => {
  23:     const { device_id, command } = req.body || {};
  24:     if (typeof device_id !== "string" || !device_id || !validateCommand(command)) {
  25:       return res.status(400).json({
  26:         error: "invalid_command",
  27:         details: validateCommand.errors,
  28:       });
  29:     }
  30: 
  31:     const relayed = sockets.relayCommandToDevice(device_id, command);
  32:     const status = relayed ? "relayed" : "device_offline";
  33:     db.logCommand({
  34:       ts: Date.now(),
  35:       device_id,
  36:       cmd: command.cmd,
  37:       status,
  38:     });
  39: 
  40:     if (!relayed) {
  41:       return res.status(503).json({ error: "device_offline", status });
  42:     }
  43:     return res.status(202).json({ ok: true, status, nonce: command.nonce });
  44:   });
  45: 
  46:   return router;
```

### Q-8d: Backend Auth Middleware
**File:** `backend/src/auth.js:1-79`
```javascript
   1: /**
   2:  * Authentication helpers for resident JWT sessions and edge device API tokens.
   3:  */
   4: 
   5: import jwt from "jsonwebtoken";
   6: import { timingSafeEqual } from "node:crypto";
   7: 
   8: function safeEqual(a, b) {
   9:   if (typeof a !== "string" || typeof b !== "string") return false;
  10:   const ba = Buffer.from(a, "utf8");
  11:   const bb = Buffer.from(b, "utf8");
  12:   if (ba.length !== bb.length) return false;
  13:   return timingSafeEqual(ba, bb);
  14: }
  15: 
  16: export function signJwt(payload, jwtSecret, expiresIn = "12h") {
  17:   return jwt.sign(payload, jwtSecret, { expiresIn });
  18: }
  19: 
  20: export function verifyJwtToken(token, jwtSecret) {
  21:   if (!token || typeof token !== "string") return null;
  22:   try {
  23:     return jwt.verify(token, jwtSecret);
  24:   } catch {
  25:     return null;
  26:   }
  27: }
  28: 
  29: export function extractBearer(req) {
  30:   const header = req.headers?.authorization || "";
  31:   if (header.startsWith("Bearer ")) {
  32:     return header.slice(7).trim();
  33:   }
  34:   return null;
  35: }
  36: 
  37: export function requireJwt(jwtSecret) {
  38:   return (req, res, next) => {
  39:     const token = extractBearer(req);
  40:     const decoded = verifyJwtToken(token, jwtSecret);
  41:     if (!decoded) {
  42:       return res.status(401).json({ error: "unauthorized" });
  43:     }
  44:     req.user = decoded;
  45:     return next();
  46:   };
  47: }
  48: 
  49: export function requireDeviceToken(deviceApiKey) {
  50:   return (req, res, next) => {
  51:     const token = req.headers?.["x-device-token"];
  52:     if (!safeEqual(token, deviceApiKey)) {
  53:       return res.status(401).json({ error: "invalid_device_token" });
  54:     }
  55:     return next();
  56:   };
  57: }
  58: 
  59: export function requireJwtOrDeviceToken({ jwtSecret, deviceApiKey }) {
  60:   return (req, res, next) => {
  61:     const devToken = req.headers?.["x-device-token"];
  62:     if (safeEqual(devToken, deviceApiKey)) {
  63:       req.authKind = "device";
  64:       return next();
  65:     }
  66:     const jwtToken = extractBearer(req);
  67:     const decoded = verifyJwtToken(jwtToken, jwtSecret);
  68:     if (decoded) {
  69:       req.user = decoded;
  70:       req.authKind = "jwt";
  71:       return next();
  72:     }
  73:     return res.status(401).json({ error: "unauthorized" });
  74:   };
  75: }
  76: 
  77: export function isValidDeviceToken(token, deviceApiKey) {
  78:   return safeEqual(token, deviceApiKey);
  79: }
```

### Q-8e: Backend Offline Monitor
**File:** `backend/src/monitor.js:1-38`
```javascript
   1: /**
   2:  * Periodic offline monitor marking devices offline after missed heartbeats.
   3:  */
   4: 
   5: export function startOfflineMonitor({
   6:   db,
   7:   sockets,
   8:   intervalMs = 5000,
   9:   offlineTimeoutMs = 30000,
  10: }) {
  11:   function checkOnce(nowMs = Date.now()) {
  12:     const online = db.listOnlineDevices();
  13:     const marked = [];
  14:     for (const device of online) {
  15:       if (nowMs - Number(device.last_seen) > offlineTimeoutMs) {
  16:         db.markDeviceOffline(device.device_id);
  17:         const updated = { ...device, status: "offline" };
  18:         const alert = db.insertAlert({
  19:           ts: nowMs,
  20:           type: "offline",
  21:           detail: `Device ${device.device_id} missed heartbeat for >${Math.round(offlineTimeoutMs / 1000)}s`,
  22:         });
  23:         sockets.emitDeviceStatus(updated);
  24:         sockets.emitAlertNew(alert);
  25:         marked.push(updated);
  26:       }
  27:     }
  28:     return marked;
  29:   }
  30: 
  31:   const timer = setInterval(() => checkOnce(), intervalMs);
  32:   if (typeof timer.unref === "function") {
  33:     timer.unref();
  34:   }
  35: 
  36:   return {
  37:     checkOnce,
  38:     stop() {
```

### Q-9a: Dashboard importMaster, deriveKeys, decryptEnvelope, signCommand
**File:** `dashboard/src/lib/crypto.ts:65-135`
```typescript
  65: }
  66: 
  67: /**
  68:  * Import a 32-byte base64-encoded master key as a non-extractable HKDF base key.
  69:  */
  70: export async function importMaster(masterB64: string): Promise<CryptoKey> {
  71:   const raw = base64ToBytes(masterB64);
  72:   if (raw.byteLength !== 32) {
  73:     throw new Error(`Master key must be 32 bytes, got ${raw.byteLength}`);
  74:   }
  75:   return crypto.subtle.importKey("raw", toArrayBuffer(raw), "HKDF", false, ["deriveBits"]);
  76: }
  77: 
  78: /**
  79:  * Derive AES-256-GCM encryption key and HMAC-SHA256 command key via HKDF-SHA256.
  80:  */
  81: export async function deriveKeys(masterKey: CryptoKey): Promise<DerivedKeys> {
  82:   const encBits = await crypto.subtle.deriveBits(
  83:     { name: "HKDF", hash: "SHA-256", salt: HKDF_SALT, info: HKDF_INFO_ENC },
  84:     masterKey,
  85:     KEY_BITS
  86:   );
  87:   const cmdBits = await crypto.subtle.deriveBits(
  88:     { name: "HKDF", hash: "SHA-256", salt: HKDF_SALT, info: HKDF_INFO_CMD },
  89:     masterKey,
  90:     KEY_BITS
  91:   );
  92: 
  93:   const encBytes = new Uint8Array(encBits);
  94:   const cmdBytes = new Uint8Array(cmdBits);
  95: 
  96:   const encKey = await crypto.subtle.importKey("raw", encBits, { name: "AES-GCM" }, false, [
  97:     "encrypt",
  98:     "decrypt",
  99:   ]);
 100:   const cmdKey = await crypto.subtle.importKey(
 101:     "raw",
 102:     cmdBits,
 103:     { name: "HMAC", hash: "SHA-256" },
 104:     false,
 105:     ["sign", "verify"]
 106:   );
 107: 
 108:   return {
 109:     encKey,
 110:     cmdKey,
 111:     encKeyHex: bytesToHex(encBytes),
 112:     cmdKeyHex: bytesToHex(cmdBytes),
 113:   };
 114: }
 115: 
 116: /**
 117:  * Decrypt and authenticate a SENTRA envelope using AES-256-GCM.
 118:  */
 119: export async function decryptEnvelope<T = Record<string, unknown>>(
 120:   encKey: CryptoKey,
 121:   envelope: SentraEnvelope
 122: ): Promise<T> {
 123:   const iv = base64ToBytes(envelope.iv);
 124:   if (iv.byteLength !== IV_LEN) {
 125:     throw new Error(`IV must be ${IV_LEN} bytes, got ${iv.byteLength}`);
 126:   }
 127:   const ct = base64ToBytes(envelope.ct);
 128:   const plaintextBuf = await crypto.subtle.decrypt(
 129:     { name: "AES-GCM", iv: toArrayBuffer(iv), additionalData: buildAad(envelope) },
 130:     encKey,
 131:     toArrayBuffer(ct)
 132:   );
 133:   return JSON.parse(decoder.decode(plaintextBuf)) as T;
 134: }
 135: 
```

### Q-9b: Dashboard Decrypted Field Rendering (XSS check)
**File:** `dashboard/src/components/EventTimeline.tsx:45-118`
```tsx
  45:             const { raw, payload, decryptError } = item;
  46:             return (
  47:               <article
  48:                 key={raw.event_id}
  49:                 className={`grid gap-4 rounded-xl border border-slate-800 bg-slate-900 p-5 ${
  50:                   showServerView ? "lg:grid-cols-2" : "grid-cols-1"
  51:                 }`}
  52:               >
  53:                 {/* Resident decrypted view */}
  54:                 <div className="space-y-3">
  55:                   {payload ? (
  56:                     <>
  57:                       <div className="flex flex-wrap items-center justify-between gap-2">
  58:                         <div className="flex items-center gap-2">
  59:                           <span className="rounded-full bg-emerald-600 px-3 py-1 text-xs font-bold uppercase tracking-wide text-white">
  60:                             {payload.category}
  61:                           </span>
  62:                           <span className="text-sm font-semibold text-slate-200">
  63:                             {(payload.confidence * 100).toFixed(0)}%
  64:                           </span>
  65:                           <span className="rounded border border-slate-700 bg-slate-950 px-2 py-0.5 font-mono text-xs text-slate-300">
  66:                             {payload.trigger_source}
  67:                           </span>
  68:                         </div>
  69:                         <span className="text-xs text-slate-400">
  70:                           {new Date(raw.created_at).toLocaleString()}
  71:                         </span>
  72:                       </div>
  73: 
  74:                       <p className="text-sm text-slate-200">{payload.rule_detail}</p>
  75: 
  76:                       {payload.snapshot_withheld ? (
  77:                         <div className="rounded-lg border border-slate-700 bg-slate-950 px-4 py-6 text-center text-sm font-medium text-slate-300">
  78:                           Snapshot withheld (low confidence)
  79:                         </div>
  80:                       ) : payload.snapshot_jpeg_b64 ? (
  81:                         <img
  82:                           src={`data:image/jpeg;base64,${payload.snapshot_jpeg_b64}`}
  83:                           alt={`Privacy-masked snapshot for ${payload.category}`}
  84:                           className="max-h-72 w-auto rounded-lg border border-slate-800"
  85:                         />
  86:                       ) : (
  87:                         <div className="rounded-lg border border-slate-800 bg-slate-950 px-4 py-3 text-xs text-slate-400">
  88:                           No snapshot attached for this event.
  89:                         </div>
  90:                       )}
  91: 
  92:                       <div className="flex flex-wrap gap-4 font-mono text-xs text-slate-400">
  93:                         <span>seq #{raw.seq}</span>
  94:                         <span>mask: {payload.masked.mode}</span>
  95:                         <span>persons: {payload.masked.persons}</span>
  96:                         <span>proc: {payload.timings_ms.processing_total.toFixed(1)} ms</span>
  97:                         <span>alert: {payload.timings_ms.time_to_alert.toFixed(1)} ms</span>
  98:                       </div>
  99:                     </>
 100:                   ) : (
 101:                     <div className="rounded-lg border border-red-700 bg-red-950/50 p-4 text-sm text-red-200">
 102:                       <div className="font-bold">
 103:                         {hasKey
 104:                           ? "Cannot decrypt (wrong key or tampered)"
 105:                           : "Encrypted envelope — paste master key above to decrypt"}
 106:                       </div>
 107:                       {decryptError && <div className="mt-1 text-xs text-red-300">{decryptError}</div>}
 108:                     </div>
 109:                   )}
 110:                 </div>
 111: 
 112:                 {/* Blind-relay server record view */}
 113:                 {showServerView && (
 114:                   <div className="rounded-lg border border-slate-700 bg-slate-950 p-4 font-mono text-xs text-slate-300">
 115:                     <div className="mb-2 font-sans text-xs font-semibold uppercase tracking-wide text-emerald-400">
 116:                       What the Server Sees (Blind Relay SQLite Row)
 117:                     </div>
 118:                     <dl className="space-y-1.5 break-all">
```

### Q-10: Edge FSM Pipeline Execution
**File:** `edge/sentra/fsm.py:118-275`
```python
 118: 
 119:     def process_trigger(
 120:         self,
 121:         trigger: TriggerEvent,
 122:         *,
 123:         ultrasonic_drop_override: bool = False,
 124:         session_override: Session | None = None,
 125:     ) -> dict[str, Any] | None:
 126:         """Execute one full triggered session through capture -> analyze -> mask -> vault -> send."""
 127:         event_id = str(uuid.uuid4())
 128:         trigger_mono = float(trigger.timestamp)
 129: 
 130:         # 1. CAPTURING
 131:         self._set_state(EdgeState.CAPTURING, event_id=event_id)
 132:         cap_t0 = time.perf_counter()
 133:         if session_override is not None:
 134:             session = session_override
 135:         else:
 136:             session = self.recorder.capture_session(
 137:                 trigger.source,
 138:                 trigger_mono,
 139:                 post_s=self.post_s,
 140:                 max_s=self.max_s,
 141:             )
 142:         freeze_mono = time.monotonic()
 143:         self.logger.log(
 144:             "capture_session",
 145:             duration_ms=(time.perf_counter() - cap_t0) * 1000.0,
 146:             event_id=event_id,
 147:             state=self.state.value,
 148:             extra={"trigger_source": trigger.source, "frames": len(session.frames)},
 149:         )
 150: 
 151:         # 2. ANALYZING
 152:         self._set_state(EdgeState.ANALYZING, event_id=event_id)
 153:         infer_start_mono = time.monotonic()
 154:         infer_t0 = time.perf_counter()
 155:         frame_detections = self.detector.detect_session(session.frames, infer_fps=self.infer_fps)
 156:         infer_ms = (time.perf_counter() - infer_t0) * 1000.0
 157:         self.logger.log(
 158:             "infer",
 159:             duration_ms=infer_ms,
 160:             event_id=event_id,
 161:             state=self.state.value,
 162:             extra={"sampled_frames": len(frame_detections)},
 163:         )
 164: 
 165:         eval_time = self.fake_time if self.fake_time is not None else datetime.now().time()
 166:         rule_cfg = {
 167:             "zones": self.zones,
 168:             "loiter_s": self.loiter_s,
 169:             "night_start": self.night_start,
 170:             "night_end": self.night_end,
 171:             "ultrasonic_drop": ultrasonic_drop_override or (trigger.source == "ultrasonic"),
 172:         }
 173:         rule_match = evaluate_rules(frame_detections, trigger.source, eval_time, rule_cfg)
 174:         if rule_match is None:
 175:             # Discard raw temp clip cleanly when no rule matches.
 176:             session.clip_path.unlink(missing_ok=True)
 177:             self.logger.log(
 178:                 "discard",
 179:                 event_id=event_id,
 180:                 state=self.state.value,
 181:                 extra={"reason": "no_rule_match"},
 182:             )
 183:             self._enter_cooldown(event_id=event_id)
 184:             return None
 185: 
 186:         # 3. PROCESSING (mask + vault)
 187:         self._set_state(EdgeState.PROCESSING, event_id=event_id)
 188:         mask_t0 = time.perf_counter()
 189:         snap_bytes, masked_meta = build_masked_snapshot(
 190:             session.frames,
 191:             frame_detections,
 192:             static_masks=self.static_masks,
 193:             mode=self.privacy_mode,
 194:             category=rule_match.category,
 195:             ultrasonic_ts=trigger_mono if rule_match.category == "package_delivery" else None,
 196:             max_width=self.max_width,
 197:             jpeg_quality=self.jpeg_quality,
 198:         )
 199:         mask_ms = (time.perf_counter() - mask_t0) * 1000.0
 200:         self.logger.log(
 201:             "mask",
 202:             duration_ms=mask_ms,
 203:             event_id=event_id,
 204:             state=self.state.value,
 205:             extra={
 206:                 "mode": masked_meta["mode"],
 207:                 "persons": masked_meta["persons"],
 208:                 "snapshot_withheld": masked_meta["snapshot_withheld"],
 209:             },
 210:         )
 211: 
 212:         created_at = _iso_utc_now()
 213:         store_t0 = time.perf_counter()
 214:         vault_entry = self.vault.append_event(
 215:             event_id=event_id,
 216:             device_id=self.device_id,
 217:             created_at=created_at,
 218:             category=rule_match.category,
 219:             plaintext_clip_path=session.clip_path,
 220:             secure_delete_source=True,
 221:         )
 222:         store_ms = (time.perf_counter() - store_t0) * 1000.0
 223:         self.logger.log(
 224:             "store",
 225:             duration_ms=store_ms,
 226:             event_id=event_id,
 227:             state=self.state.value,
 228:             extra={"seq": vault_entry.seq, "clip_bytes": vault_entry.clip_bytes},
 229:         )
 230: 
 231:         # 4. SENDING (encrypt + enqueue + attempt send)
 232:         self._set_state(EdgeState.SENDING, event_id=event_id)
 233:         enc_t0 = time.perf_counter()
 234:         flat_dets = [
 235:             det
 236:             for frame in frame_detections
 237:             for det in (frame.get("detections") or [])
 238:         ]
 239:         # Build payload first with placeholder timings, then compute final timings before encrypt.
 240:         payload: dict[str, Any] = {
 241:             "category": rule_match.category,
 242:             "confidence": rule_match.confidence,
 243:             "trigger_source": trigger.source,
 244:             "rule_detail": rule_match.rule_detail,
 245:             "detections": flat_dets[:50],
 246:             "masked": {
 247:                 "mode": masked_meta["mode"],
 248:                 "persons": masked_meta["persons"],
 249:                 "faces_found": masked_meta["faces_found"],
 250:             },
 251:             "snapshot_jpeg_b64": (
 252:                 base64.b64encode(snap_bytes).decode("ascii") if snap_bytes is not None else None
 253:             ),
 254:             "snapshot_withheld": bool(masked_meta["snapshot_withheld"]),
 255:             "clip": {
 256:                 "sha256": vault_entry.clip_sha256,
 257:                 "stored_bytes": vault_entry.clip_bytes,
 258:                 "seconds": round(float(session.duration_s), 3),
 259:                 "raw_bytes_equiv": int(session.raw_bytes_equiv),
 260:             },
 261:             "chain": {
 262:                 "seq": vault_entry.seq,
 263:                 "row_hash": vault_entry.row_hash,
 264:             },
 265:             "timings_ms": compute_timings_ms(
 266:                 trigger_mono=trigger_mono,
 267:                 freeze_mono=freeze_mono,
 268:                 infer_start_mono=infer_start_mono,
 269:                 infer_ms=infer_ms,
 270:                 mask_ms=mask_ms,
 271:                 store_ms=store_ms,
 272:                 encrypt_ms=0.0,
 273:                 send_ms=0.0,
 274:                 done_mono=time.monotonic(),
 275:             ),
```
