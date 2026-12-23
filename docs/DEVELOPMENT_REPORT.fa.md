# گزارش نهایی توسعه WayTouch 2.4.0
## قابلیت اطمینان Overlay، اعتبارسنجی دستگاه واقعی و تکمیل تجربه BlueStacks

تاریخ: ۲۰۲۶-۱۲-۲۳ · نسخه مبنا: 2.3.0 · نسخه خروجی: **2.4.0** · پلتفرم هدف: CachyOS + GNOME Wayland + Waydroid (Android 17) + Free Fire

> **محدودیت اصلی محیط توسعه:** در این محیط هیچ دستگاه/ایمیج Waydroid و بازی Free Fire
> در دسترس نبود. بنابراین همهٔ مواردی که به دستگاه واقعی نیاز دارند (از جمله تأیید عبور
> لمس از زیر Overlay، اعداد تأخیر فیزیکی انتها‌به‌انتها، و تست گیم‌پلی Free Fire) صریحاً
> **Not Tested** اعلام شده‌اند. هیچ نتیجهٔ شبیه‌سازی‌شده به‌جای تست دستگاه ارائه نشده و
> هیچ اسکرین‌شاتی جعل نشده است.

---

## ۱. خلاصه اجرایی

1. **باگ‌های واقعی Overlay 2.3.0 پیدا و اصلاح شد** (بازتولید با بازبینی کد و تست قرارداد):
   - `view.alpha` به‌جای `WindowManager.LayoutParams.alpha` محدود می‌شد؛ Android برای
     untrusted-touch از آلفای پنجره استفاده می‌کند، پس سقف ۰٫۸ بی‌اثر بود.
   - نشانگر ماوس یک پنجرهٔ `TYPE_APPLICATION_OVERLAY` دوم با `alpha=0.8` بود؛
     `combined = 1 - Π(1-windowAlpha)` با پنجره کنترل (1.0) برابر 1.0 می‌شد و
     فیلتر Android 12+ لمس‌ها را مسدود می‌کرد.
   - Overlay هنگام بازشدن ویرایشگر تمام‌صفحه به‌درستی مخفی نمی‌شد (فراخوانی پیش از
     `overlayAttached = true`).
2. **معماری Overlay به یک پنجرهٔ واحد ادغام شد** (`ControlOverlayView` شامل کنترل‌ها +
   نشانگر؛ حذف `CursorOverlayView`). آلفای پنجره از
   `InputManager.getMaximumObscuringOpacityForTouch()` (API 31+، مقدار عمومی) خوانده
   می‌شود و `updateViewLayout` آلفا را روی LayoutParams به‌روزرسانی می‌کند.
3. **ابزار سنجش تأخیر انتها‌به‌انتها** اضافه شد: تفکیک مراحل
   `capture → mapping → queue → transport → total` با p50/p95/p99/max در `TOUCH_STATS`،
   سند روش‌شناسی `docs/LATENCY.md` و `scripts/latency-report.py`.
4. **گردش کار کالیبراسیون Free Fire** در ویرایشگر (`Calibrate`): همگام‌سازی اندازه/چرخش
   نمایشگر از اندروید با فرمان `DISPLAY`، Capture و Live Screen؛ پیش‌نمایش زنده با
   عقب‌نشینی تطبیقی در خطا.
5. **Build کامل سبز:** ۱۴۱ تست Rust، همهٔ تست‌های Python/QML/i18n/قرارداد، کامپایل
   Kotlin/DEX/APK و AppImage 2.4.0.

---

## ۲. Stage 1 — Audit نسخه 2.3.0 (خلاصه؛ جزئیات در `docs/AUDIT_2.4.md`)

| مورد | یافته | اقدام |
|---|---|---|
| TickScheduler | سالم (Monotonic، poll بعد از هر پیام، بدون Burst) | دست‌نخورده؛ تست‌های 2.3 حفظ شد |
| Overlay آلفا | `view.alpha` جای `LayoutParams.alpha` | اصلاح شد |
| پنجره نشانگر | پنجرهٔ دوم `TYPE_APPLICATION_OVERLAY` alpha 0.8 | در پنجرهٔ واحد ادغام شد |
| مخفی‌شدن هنگام بازشدن Editor | فراخوانی زودهنگام | پس از `overlayAttached=true` و در `hideEditor` اصلاح شد |
| Live capture | فاصلهٔ ثابت ۱٫۲s بدون Backoff | Backoff ۱٫۵× تا ۵s |
| Latency | فقط `evdev_ack` کل | تفکیک ۵ مرحله‌ای |
| Game detection | موجود؛ manual override تست نشده بود | تست و مستند شد |
| Free Fire | پروفایل موجود؛ کالیبراسیون درون‌ویرایشگر نبود | دکمه/دیالوگ Calibrate + Sync Display |
| Android Editor | فقط Tap + D-Pad | مستند شد (`docs/ANDROID_EDITOR_DIFF.md`) |

---

## ۳. Stage 2 — اصلاح معماری Overlay (جزئیات در `docs/OVERLAY_2.4.md`)

### ۳.۱ مدل آلفا (تک‌پنجره‌ای)

```text
maxAlpha     = InputManager.getMaximumObscuringOpacityForTouch()   // API 31+؛ fallback 0.8
controlAlpha = show ? clamp(overlay_opacity, 0, 1) : 0
desired      = max(controlAlpha, cursorActive ? 1.0 : 0.0)
windowAlpha  = clamp(desired, 0.01, maxAlpha)          // LayoutParams.alpha
controlElementAlpha = controlsActive ? min(1, controlAlpha / windowAlpha) : 0
```

- چون برای UID فقط **یک** پنجرهٔ `TYPE_APPLICATION_OVERLAY` وجود دارد،
  `combined obscuring opacity = windowAlpha ≤ maxAlpha` (فرمول اندروید:
  `1 - Π(1-windowAlpha_i)`).
- شفافیت درخواستی کنترل‌ها با `controlElementAlpha` در رسم جبران می‌شود تا ظاهر
  کنترل‌ها همان مقدار اسلایدر بماند (و در سقف پلتفرم محدود شود). نشانگر با وزن کامل
  رسم می‌شود و سقف آن همان آلفای پنجره است.
- تغییر شفافیت → `WindowManager.updateViewLayout(view, params)` پس از
  `params.alpha = windowAlpha` (هرگز فقط `view.alpha`).
- `FLAG_NOT_TOUCHABLE | FLAG_NOT_FOCUSABLE | FLAG_NOT_TOUCH_MODAL |
  FLAG_LAYOUT_IN_SCREEN | FLAG_LAYOUT_NO_LIMITS | FLAG_FULLSCREEN` حفظ شد؛
  `PixelFormat.TRANSLUCENT`؛ `fitInsetsTypes=0` (API 30+) و Cutout SHORT_EDGES (API 28+).

### ۳.۲ چرخهٔ عمر (`refreshPassiveOverlayState`)
- Attach فقط با مجوز `Settings.canDrawOverlays`، نبود ویرایشگر تمام‌صفحه و وجود Overlay
  کنترل یا نشانگر؛ Detach با `show=false`، بازشدن ویرایشگر، لغو مجوز (بازبینی هر ۱s در
  Poll حتی وقتی سرور اندروید آفلاین است)، `onDestroy`، `onTrimMemory` و پایان Fade نشانگر.
- Rotation/Resolution با مختصات نرمال‌شده و ویو تمام‌صفحه؛ Cursor با پیکسل‌های نمایشگر از
  ماژول Rust. Service restart با Payload ذخیره‌شده (`OVERLAY_GET`) و `SHOW` بعدی.
- هزینهٔ رسم: فقط Invalidation مستطیل کثیفِ نشانگر هنگام حرکت؛ کنترل‌ها فقط با تغییر
  Payload/Presentation/اندازه. `mouse.rs` تغییر نکرد و تخصیص جدیدی در مسیر ماوس اضافه نشد.

### ۳.۳ ماتریس تست Overlay ۱۴ موردی (وضعیت)

| # | سناریو | Contract/Unit | Device |
|---|---|---|---|
| 1 | فقط Overlay کنترل | ✅ ماتریس سیاست | Not Tested |
| 2 | فقط Overlay نشانگر | ✅ ماتریس سیاست | Not Tested |
| 3 | کنترل + نشانگر هم‌زمان | ✅ جبران Element Alpha | Not Tested |
| 4 | پنجره‌های هم‌پوشان هم‌UID | ✅ قرارداد تک‌پنجره‌ای | Not Tested |
| 5 | حداقل شفافیت ۰٫۰۵ | ✅ | Not Tested |
| 6 | حداکثر شفافیت مجاز | ✅ سقف پلتفرم | Not Tested |
| 7 | تغییر Resolution | ساختار نرمال‌شده | Not Tested |
| 8 | Rotation | ساختار نرمال‌شده + Cursor | Not Tested |
| 9 | باز/بسته‌شدن Editor | ✅ هوک‌ها + تست قرارداد | Not Tested |
| 10 | Hide/Show Overlay | ✅ | Not Tested |
| 11 | Start/Stop Controller | انتشار show از دسکتاپ | Not Tested |
| 12 | Service restart | Payload ذخیره‌شده + Poll | Not Tested |
| 13 | لغو مجوز Overlay | بازبینی ۱s | Not Tested |
| 14 | Low-memory recovery | `onTrimMemory` + reattach | Not Tested |

اعتبارسنجی دستگاه با `scripts/validate-waydroid.sh` انجام می‌شود: بررسی
`dumpsys window` برای Flagها و مقدار `alpha=`، نبود پنجرهٔ قدیمی Cursor، جست‌وجوی
`Untrusted touch due to occlusion` در Logcat هنگام Tap/Swipe عبوری، و حفظ Foreground بازی.
**در این محیط اجرا نشده است (Not Tested).**

---

## ۴. Stage 3 — اعتبارسنجی Waydroid واقعی

- گردش کار تکرارپذیر: `scripts/validate-waydroid.sh [--game com.dts.freefireth]` با
  خروجی در `validation-2.4.0-<timestamp>/` (محیط، start-server، مجوز AppOps، پنجره‌ها،
  Logcat، و چک‌لیست دستی ۱۹ موردی).
- **نتیجه در این محیط: Not Tested** (نه Waydroid، نه ADB device و نه Free Fire موجود نبود).
- هیچ ادعای Device Tested برای Overlay، Passthrough یا Free Fire ثبت نشده است.

---

## ۵. Stage 4 — تأخیر انتها‌به‌انتها (روش‌شناسی در `docs/LATENCY.md`)

### ۵.۱ مراحل و Owning Clock
| مرحله | بازه | Clock |
|---|---|---|
| capture | Timestamp رویداد evdev → ورود Handler | CLOCK_REALTIME (میزبان) |
| mapping | Handler → Enqueue | CLOCK_REALTIME (میزبان) |
| queue | Enqueue → شروع نوشتن Worker | CLOCK_REALTIME (میزبان) |
| transport | نوشتن WTCH → دریافت ACK | CLOCK_REALTIME (میزبان) |
| total | evdev → ACK | CLOCK_REALTIME (میزبان) |

- ACK پس از `InputManager.injectInputEvent` نوشته می‌شود (DOWN/UP با
  `WAIT_FOR_RESULT`، MOVE با `ASYNC`)؛ یعنی تأیید ورود به Pipeline ورودی اندروید، نه
  رندر بازی/نمایش. اختلاف ساعت اندروید (uptimeMillis) در محاسبات تفریق نمی‌شود؛ تنها
  بازهٔ cross-device همان `transport` است که با ساعت میزبان اندازه‌گیری می‌شود.
- خروجی: هر ۵ ثانیه یک خط `TOUCH_STATS` با p50/p95/p99/max هر مرحله + شمارنده‌های
  drop/coalesce؛ `scripts/latency-report.py` گزارش JSON/متنی می‌سازد؛ UI خلاصهٔ مراحل
  را در `latencySummary` نشان می‌دهد.

### ۵.۲ اعداد اندازه‌گیری‌شده در Sandbox (نه تأخیر فیزیکی!)
- **`waytouch-host bench 10000`** (Release، ساعت منطقی ۱ms، سقف تیک ۱۶ms): همان نتایج
  2.3.0 — Deadline Miss = ۰؛ p50=۸ms، p95≤۱۴ms، p99≤۱۴ms (خطای زمان‌بندی نسبت به
  Deadline)؛ Swipe/Zoom/Macro خطای ۴–۱۲ms؛ Disconnect Recovery=۰ms؛ Max Pointers=۴؛
  Throughput ≈ ۴–۱۲M frames/s.
- **تأخیر فیزیکی evdev→MotionEvent / رندر بازی: Not Tested** (نیازمند دستگاه).
  سناریوهای ۹گانهٔ بخش ۴ سند `docs/LATENCY.md` (idle/normal/keyboard flood/mouse flood/
  simultaneous/repeated tap/multi-touch/overlay on/overlay off) در اسکریپت اعتبارسنجی
  آماده‌اند اما اجرا نشده‌اند.

---

## ۶. Stage 5/6/7 — UX، Live Capture، Android Editor

- **UX (P1)**: ساختار ۸ بخشی و Controls Editor حفظ و تکمیل شد: دیالوگ `Calibrate`،
  Tooltipها، Toast، ConfirmDialog، Focus/Disabled؛ دکمه‌های Sync display / Capture /
  Live screen. جزئیات تفاوت با BlueStacks در `docs/ARCHITECTURE.md` و بخش ۵ پرامپت.
- **Live Capture (P1)**: مقایسهٔ روش‌ها: `adb exec-out screencap -p` (پیاده‌سازی فعلی،
  بدون وابستگی اضافه) در برابر Framebuffer ADB (نیازمند root/دستگاه) و استریم‌های
  سنگین (مثل scrcpy) که برای این سخت‌افزار و الزام «بدون Pipeline سنگین» رد شد.
  بهبودها: QProcess ناهمگام، Drop فریم عقب‌مانده، Watchdog ۲٫۵s، Backoff نمایی ۱٫۵× تا
  ۵s در قطع ADB، بازگشت خودکار به ۱٫۲s پس از موفقیت، توقف کامل با بستن ویرایشگر.
- **Android Editor (P1)**: تفاوت‌ها و دلیل معماری در `docs/ANDROID_EDITOR_DIFF.md`؛
  کانال 27184 دست‌نخورده؛ کنترل‌های فقط-Schema2 در ویرایش از Android حفظ می‌شوند (تست
  Rust) و در Overlay نمایش داده می‌شوند؛ ویرایش کامل Schema 2 در اندروید پیاده نشد و
  به‌صراحت مستند است.

---

## ۷. Stage 8/9 — Free Fire، بهینه‌سازی، اندازه‌گیری منابع

### ۷.۱ Free Fire
- پروفایل `profiles/free-fire.json` با `game_package = com.dts.freefireth` و همهٔ
  کلیدهای جدول پرامپت (W/A/S/D، Space، R، C، Shift، F، 1/2، Mouse Left Fire،
  Mouse Right Aim، Mouse Movement Camera). جریان کالیبراسیون در
  `docs/FREEFIRE_CALIBRATION.md` و دیالوگ Calibrate.
- **تست گیم‌پلی واقعی Free Fire: Not Tested** (دستگاه موجود نبود).

### ۷.۲ منابع (اندازه‌گیری Sandbox؛ Qt جدا از Rust و Android)
| مؤلفه | اندازه‌گیری |
|---|---|
| Qt Application (پوسته، Offscreen، بیکار) | Max RSS ≈ **113.9 MB**، CPU بیکاری ≈ **0.15٪** |
| Qt Application (ویرایشگر باز) | Max RSS ≈ **126.4 MB**، CPU ≈ **0.37٪** |
| Rust Host (`bench 10000`) | Max RSS ≈ **10.9 MB**، CPU ≈ **0.007s** برای ۵۵٬۰۰۰+ فریم |
| AppImage Smoke (extract-and-run) | exit=0، wall≈1.12s، Max RSS ≈ **118.5 MB** |
| Android Service / Overlay GPU | **Not Tested** (نیازمند دستگاه؛ مصرف RAM وابسته به Waydroid جدا گزارش می‌شود و به WayTouch نسبت داده نمی‌شود) |
| Idle/Gameplay CPU روی دستگاه | **Not Tested** |

- SSD: نوشتن‌های پایدار محدود به ذخیرهٔ اتمیک پروفایل/چیدمان/تنظیمات رابط است؛ Crosshair
  Cursor و Overlay هیچ نوشتنی در مسیر ورودی ندارند.
- سایر تست‌های Performance: `bench` همان مقادیر 2.3.0 را حفظ کرده (بدون تغییر در
  TickScheduler؛ طبق بخش ۱۰ پرامپت بازنویسی نشد).

---

## ۸. امنیت و بازیابی (بازبینی‌شده)

- احراز هویت ۲۵۶ بیتی IPC، اتصالات Loopback احراز شده، مجوز 0600 توکن، Payload محدود
  ۱MiB، Revision صعودی و CAS برای Overlay/Layout، ذخیرهٔ اتمیک، Emergency Stop
  (`Ctrl+Alt+Esc`) — همه حفظ شدند.
- بازبینی شد: لغو مجوز Overlay (بازبینی ۱s + `canDrawOverlays`)، خطای احراز هویت
  (رد اتصال)، Revision کهنه (`CONFLICT`)، مرگ سرویس (Reconnect خودکار Host)، ری‌استارت
  پروسه (Payload ماندگار)، قطع ADB (Backoff پیش‌نمایش، Overlay قبلی حفظ)، پروفایل خراب
  (خطای واضح، حالت قبلی حفظ)، وضعیت لمسی نامعتبر (CANCEL/Release در Rust)، پاک‌سازی
  اشاره‌گرها (تست Disconnect). هیچ توکن/IPC در گزارش‌های تشخیصی نمایش داده نمی‌شود.
- `shutdown()` جدید تمام Timerها/Processهای پس‌زمینه را در خروج آزاد می‌کند.

---

## ۹. دسته‌بندی صریح وضعیت (طبق بخش ۱۵ پرامپت)

### ✅ Implemented
- Overlay تک‌پنجره‌ای کنترل+نشانگر با `LayoutParams.alpha` مبتنی بر InputManager؛
  Coordinator چرخهٔ عمر؛ ادغام Cursor؛ حذف پنجرهٔ دوم.
- Instruments تأخیر مرحله‌ای Host + Parser دسکتاپ + `latency-report.py`.
- Calibration dialog + `syncDisplayFromAndroid` (`DISPLAY`)؛ Live preview با Backoff؛
  `shutdown()`؛ Game detection manual-override guard.
- Build/version 2.4.0، APK/DEX/Host/AppImage، مستندات و اسکریپت اعتبارسنجی دستگاه.

### ✅ Unit Tested
- ۱۴۱ تست Rust (از جمله `StageSamples` و تست‌های 2.3 Tick/flood/disconnect/migration).
- `scripts/test-overlay-contracts.py` (قراردادهای ساختاری Kotlin + ماتریس سیاست آلفا).
- `gui/test_runtime_services.py` (پروتکل OVERLAY، پس‌زمینه/Backoff پیش‌نمایش، تجزیهٔ
  dumpsys، انتخاب ایمن پروفایل، تجزیهٔ Stage، DISPLAY sync، manual override).
- `test_profile_model`, `test_qml`, `test_i18n` (627 پیام), `test_backend_conflict`,
  `test_controller_state`, `test_profile_shapes`, `test-android-bootstrap`.

### ✅ Integration Tested (مستقل از دستگاه)
- `scripts/build.sh` کامل (`exit=0`): Rust fmt/test/clippy/release، Kotlin server+DEX،
  APK editor، تست‌های Python/QML/i18n، بررسی اسکریپت‌ها، ساخت AppImage + Smoke.
- تست‌های Loopback پروتکل (OVERLAY/AUTH/DISPLAY و Client/Server WTCH موجود).
- تست‌های مهاجرت پروفایل و سازگاری Layout.

### ❌ Device Tested
- **هیچ‌کدام در این محیط** (دستگاه Waydroid/Free Fire موجود نبود). اسکریپت
  `scripts/validate-waydroid.sh` برای اجرای روی CachyOS/وایدروید آماده است.

### ⚠️ Not Tested (دستگاه‌محور)
- عبور لمس (Passthrough) و نبود `Untrusted touch due to occlusion` روی Android 17/Waydroid.
- ماتریس ۱۴ موردی Overlay روی دستگاه (Rotation/Resolution/Service restart/Permission revoke/...).
- تأخیر فیزیکی انتها‌به‌انتها و ۹ سناریوی بار روی دستگاه.
- تکمیل‌شدن Free Fire (گیم‌پلی، حساسیت دوربین، چندلمسی، Aim، Emergency Stop، Session طولانی).
- RAM/CPU/GPU واقعی روی Ryzen 5 5500U و Android Service.

### 📌 Known Limitations
- Overlay فقط با کامپایل/قرارداد تأیید شده؛ **APK کامپایل‌شده اثبات عبور لمس نیست**.
- ویرایشگر Android فقط Tap + D-Pad (سند `ANDROID_EDITOR_DIFF.md`).
- Free Look / MOBA D-Pad/Skill Pad / Tilt / Gamepad همچنان بدون موتور (عمداً اضافه نشدند).
- Screencap از طریق ADB؛ روش‌های Framebuffer/Waydroid-native بدون دستگاه ارزیابی نشدند.
- اسکرین‌شات برنامه/Overlay واقعی ارائه نمی‌شود چون تست دستگاه انجام نشده؛ هیچ تصویری جعل نشده است.

---

## ۱۰. چک‌لیست Definition of Done (بخش ۱۴)

| # | شرط | وضعیت |
|---|---|---|
| 1 | آلفای Overlay در سطح پنجره صحیح است | ✅ کد/قرارداد |
| 2 | Combined Obscuring Opacity ≤ حد مجاز Android | ✅ تک‌پنجره + InputManager + ماتریس؛ دستگاه Not Tested |
| 3 | تعامل Control/Cursor اعتبارسنجی شده | ⚠️ Contract ✅ / Device Not Tested |
| 4 | لمس واقعی به بازی برسد | ⚠️ Device Not Tested |
| 5 | نگاشت کیبورد/ماوس سالم | ✅ تست‌های Rust؛ Device Not Tested |
| 6 | اشاره‌گر گیر نکرده پس از Stop/Disconnect | ✅ تست Disconnect/Release |
| 7 | روش‌شناسی تأخیر مستند | ✅ `docs/LATENCY.md` (اندازه‌گیری فیزیکی Not Tested) |
| 8 | عدم Regression در Controls Editor | ✅ `test_qml`, `test_profile_model` |
| 9 | مهاجرت پروفایل ایمن | ✅ تست‌های Migration |
| 10 | همگام‌سازی Android/Desktop سازگار | ✅ Rust/Python tests؛ Device Not Tested |
| 11 | Free Fire روی دستگاه یا Not Tested صریح | ✅ صریحاً Not Tested |
| 12 | Build و تست‌های خودکار سبز | ✅ `scripts/build.sh exit=0` |

---

## ۱۱. خروجی‌ها (پوشهٔ `output/`)

| فایل | توضیح |
|---|---|
| `WayTouch-2.4.0-source.tar.gz` | کل سورس 2.4.0 (بدون `.git`, `target`, ابزارها) |
| `WayTouch-2.4.0.AppImage` | AppImage خودکفا + Smoke Test موفق |
| `waytouch-editor-2.4.0-debug.apk` | APK ویرایشگر (versionCode 7؛ شامل Overlay ادغام‌شده) |
| `waytouch-server-2.4.0-classes.dex` | DEX سرویس اندروید |
| `waytouch-host-2.4.0-x86_64` | باینری Release Host (با Instrumentation تأخیر) |
| `SHA256SUMS` | چک‌سام همهٔ خروجی‌ها |
| `DEVELOPMENT_REPORT.fa.md` | همین گزارش |
| `ARCHITECTURE.md`، `PROTOCOL.md`، `CHANGELOG.md` | مستندات معماری/پروتکل/تغییرات |
| `AUDIT_2.4.md`، `OVERLAY_2.4.md`، `LATENCY.md`، `ANDROID_EDITOR_DIFF.md`، `FREEFIRE_CALIBRATION.md` | مستندات تخصصی 2.4.0 |
| `waytouch-2.4.0.patch` | Diff کامل تغییرات نسبت به مخزن پایه |
| `scripts/validate-waydroid.sh` (داخل tar.gz) | گردش کار اعتبارسنجی دستگاه واقعی |

---

## ۱۲. نصب و اجرا (خلاصه؛ کامل در README)

```bash
# از سورس
make setup && make doctor && make build
bash scripts/setup-input-permissions.sh   # یک‌بار؛ خروج/ورود مجدد
waydroid status && waydroid adb connect
./scripts/install-android-editor.sh && ./scripts/start-server.sh && ./scripts/waytouch-gui

# یا AppImage
chmod +x WayTouch-2.4.0.AppImage && ./WayTouch-2.4.0.AppImage

# اعتبارسنجی روی دستگاه واقعی (روی CachyOS/Waydroid اجرا شود)
bash scripts/validate-waydroid.sh --game com.dts.freefireth
# پس از ثبت لاگ میزبان: python3 scripts/latency-report.py <host.log>
```
پروفایل‌ها در `~/.config/waytouch/profiles`؛ وضعیت در `~/.local/state/waytouch`.

**پایان گزارش — WayTouch 2.4.0**
