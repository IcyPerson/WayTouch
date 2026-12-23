package com.waytouch.editor

import android.content.Context
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.DashPathEffect
import android.graphics.Paint
import android.graphics.Path
import android.graphics.RadialGradient
import android.graphics.RectF
import android.graphics.Typeface
import android.os.SystemClock
import android.view.View
import org.json.JSONObject
import kotlin.math.abs
import kotlin.math.exp
import kotlin.math.max
import kotlin.math.min

/**
 * Single passive, non-touchable overlay surface for the controls overlay AND
 * the custom Android cursor.
 *
 * 2.4.0 merges the two former TYPE_APPLICATION_OVERLAY windows (controls and
 * cursor) into one full-screen window. Android's untrusted-touch filter
 * combines the opacity of every overlapping overlay window owned by the UID:
 * `1 - product(1 - windowAlpha)`. With one window the combined obscuring
 * opacity equals that window's `LayoutParams.alpha`, which the service keeps
 * at or below InputManager.getMaximumObscuringOpacityForTouch(). Per-element
 * opacity (controls vs cursor) is then applied while drawing, never by
 * stacking windows.
 *
 * The view is purely presentational: the window is FLAG_NOT_TOUCHABLE and
 * FLAG_NOT_FOCUSABLE, it never consumes input events, and the Rust input
 * engine never waits on it. Control coordinates are normalised so resolution
 * and rotation changes keep every control at the same relative position.
 */
internal class ControlOverlayView(context: Context) : View(context) {
    private data class Control(
        val id: String,
        val type: String,
        val label: String,
        val x: Float,
        val y: Float,
        val w: Float,
        val h: Float,
        val key: String,
        val activation: String,
        val visible: Boolean,
        val enabled: Boolean,
        val radius: Float
    )

    private var controls: List<Control> = emptyList()
    private var overlayEnabled = true
    private var controlsShown = true
    /** 0..1 multiplier applied to control drawing (window alpha is applied on top). */
    private var controlElementAlpha = 1f
    private var payloadRevision = -1L

    // Control paints (reused; no allocation per frame).
    private val bonePaint = Paint(Paint.ANTI_ALIAS_FLAG).apply { style = Paint.Style.STROKE }
    private val fillPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply { style = Paint.Style.FILL }
    private val textPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        textAlign = Paint.Align.CENTER
        typeface = Typeface.create(Typeface.DEFAULT, Typeface.BOLD)
    }
    private val keyPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        textAlign = Paint.Align.CENTER
        typeface = Typeface.create(Typeface.MONOSPACE, Typeface.BOLD)
    }
    private val badgePaint = Paint(Paint.ANTI_ALIAS_FLAG).apply { style = Paint.Style.FILL }
    private val rect = RectF()
    private val dash = DashPathEffect(floatArrayOf(12f, 8f), 0f)

    // Cursor state (merged from the former CursorOverlayView).
    private val corePaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        strokeCap = Paint.Cap.ROUND
        strokeJoin = Paint.Join.ROUND
    }
    private val haloPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        strokeCap = Paint.Cap.ROUND
        strokeJoin = Paint.Join.ROUND
    }
    private val shadowPaint = Paint(Paint.ANTI_ALIAS_FLAG)
    private val arrowPath = Path()
    private var cursorStyle = "crosshair"
    private var cursorSizeDp = 28f
    private var cursorColor = Color.rgb(255, 49, 88)
    private var cursorTargetX = 0.5f
    private var cursorTargetY = 0.5f
    private var cursorX = -1f
    private var cursorY = -1f
    private var cursorAlphaFraction = 0f
    private var cursorVisible = false
    private var cursorLastFrameUptime = 0L
    private var cursorCachedRadius = -1f
    private var cursorShadowGradient: RadialGradient? = null
    private var cursorArrowScale = -1f
    private val density = resources.displayMetrics.density
    private var onCursorFadeComplete: (() -> Unit)? = null

    init {
        // Decorative only: keep it out of accessibility focus and touch dispatch.
        importantForAccessibility = View.IMPORTANT_FOR_ACCESSIBILITY_NO
        isFocusable = false
        isClickable = false
        setLayerType(View.LAYER_TYPE_SOFTWARE, null)
    }

    fun setOnCursorFadeComplete(callback: () -> Unit) {
        onCursorFadeComplete = callback
    }

    fun setPayload(payload: JSONObject) {
        val parsed = ArrayList<Control>()
        val array = payload.optJSONArray("controls")
        if (array != null) {
            for (index in 0 until array.length()) {
                val item = array.optJSONObject(index) ?: continue
                val id = item.optString("id", "")
                if (id.isEmpty()) continue
                val radius = if (item.has("radius")) item.optDouble("radius", 0.12).toFloat() else -1f
                parsed += Control(
                    id = id,
                    type = item.optString("type", "tap"),
                    label = item.optString("label", id),
                    x = item.optDouble("x", 0.5).toFloat(),
                    y = item.optDouble("y", 0.5).toFloat(),
                    w = item.optDouble("w", 0.07).toFloat(),
                    h = item.optDouble("h", 0.07).toFloat(),
                    key = item.optString("key", ""),
                    activation = item.optString("activation", "hold"),
                    visible = item.optBoolean("visible", true),
                    enabled = item.optBoolean("enabled", true),
                    radius = radius
                )
            }
        }
        overlayEnabled = payload.optBoolean("enabled", true)
        controls = parsed
        payloadRevision += 1
        invalidate()
    }

    /** Called by the service whenever window alpha / visibility changes. */
    fun setPresentation(showControls: Boolean, elementAlpha: Float) {
        val clamped = if (elementAlpha.isFinite()) elementAlpha.coerceIn(0f, 1f) else 1f
        if (controlsShown == showControls && abs(controlElementAlpha - clamped) < 0.001f) return
        controlsShown = showControls
        controlElementAlpha = clamped
        invalidate()
    }

    // ------------------------------------------------------------------
    // Cursor API (fed from the authenticated cursor channel)
    // ------------------------------------------------------------------

    fun setCursorTarget(nx: Float, ny: Float, nextStyle: String, nextSize: Float, nextColor: Int) {
        cursorTargetX = nx.coerceIn(0f, 1f)
        cursorTargetY = ny.coerceIn(0f, 1f)
        cursorStyle = nextStyle
        cursorSizeDp = nextSize
        cursorColor = nextColor
        cursorVisible = true
        // Fade-in does not need a new frame if the cursor is already settled.
        if (cursorAlphaFraction < 0.999f || cursorLastFrameUptime == 0L) {
            cursorLastFrameUptime = 0L
            postInvalidateOnAnimation()
        } else {
            invalidateCursorRegion()
        }
    }

    fun hideCursor() {
        if (!cursorVisible && cursorAlphaFraction <= 0.01f) return
        cursorVisible = false
        postInvalidateOnAnimation()
    }

    fun detachCursorImmediately() {
        cursorVisible = false
        cursorAlphaFraction = 0f
        cursorLastFrameUptime = 0L
        cursorX = -1f
        cursorY = -1f
        invalidate()
    }

    /** True while the cursor is visible or still fading out. */
    fun cursorNeedsWindow(): Boolean =
        cursorVisible || cursorAlphaFraction > 0.012f || cursorX >= 0f || cursorY >= 0f

    fun hasCursorTarget(): Boolean = cursorVisible || cursorX >= 0f

    private fun cursorRadius(): Float = cursorSizeDp * density * 0.5f

    private fun invalidateCursorRegion() {
        if (width <= 0 || height <= 0) {
            invalidate()
            return
        }
        val radius = cursorRadius() + density * 8f
        val centerX = if (cursorX < 0f) cursorTargetX * width else cursorX
        val centerY = if (cursorY < 0f) cursorTargetY * height else cursorY
        val left = (centerX - radius).toInt().coerceAtLeast(0)
        val top = (centerY - radius).toInt().coerceAtLeast(0)
        val right = (centerX + radius).toInt().coerceAtMost(width)
        val bottom = (centerY + radius).toInt().coerceAtMost(height)
        postInvalidateOnAnimation(left, top, right, bottom)
    }

    // ------------------------------------------------------------------
    // Drawing
    // ------------------------------------------------------------------

    override fun onDraw(canvas: Canvas) {
        super.onDraw(canvas)
        val width = width.toFloat()
        val height = height.toFloat()
        if (width <= 0f || height <= 0f) return
        if (controlsShown && controlElementAlpha > 0.001f) {
            drawControls(canvas, width, height)
        }
        drawCursor(canvas)
    }

    private fun drawControls(canvas: Canvas, width: Float, height: Float) {
        val unit = min(width, height)
        val textSize = max(11f, unit * 0.022f)
        val keySize = max(10f, unit * 0.018f)
        textPaint.textSize = textSize
        keyPaint.textSize = keySize
        val accent = if (overlayEnabled) WayTouchDesign.ACCENT else WayTouchDesign.AMBER
        val baseAlpha = (controlElementAlpha * 255f).toInt().coerceIn(0, 255)

        for (control in controls) {
            if (!control.visible) continue
            val cx = control.x * width
            val cy = control.y * height
            val alpha = if (control.enabled) baseAlpha else (baseAlpha * 0.45f).toInt()
            when (control.type) {
                "dpad" -> drawDpad(canvas, control, cx, cy, unit, alpha)
                "aim" -> drawAim(canvas, control, cx, cy, width, height, alpha)
                else -> drawButton(canvas, control, cx, cy, width, height, accent, alpha)
            }
        }
    }

    private fun drawButton(
        canvas: Canvas,
        control: Control,
        cx: Float,
        cy: Float,
        width: Float,
        height: Float,
        accent: Int,
        alpha: Int
    ) {
        if (alpha <= 0) return
        val halfW = max(control.w * width * 0.5f, 22f)
        val halfH = max(control.h * height * 0.5f, 22f)
        rect.set(cx - halfW, cy - halfH, cx + halfW, cy + halfH)
        val round = if (control.type == "tap" || control.type == "repeat_tap") min(halfW, halfH) else 12f
        fillPaint.color = Color.argb((alpha * 0.20f).toInt(), Color.red(accent), Color.green(accent), Color.blue(accent))
        canvas.drawRoundRect(rect, round, round, fillPaint)
        bonePaint.color = Color.argb((alpha * 0.9f).toInt(), Color.red(accent), Color.green(accent), Color.blue(accent))
        bonePaint.strokeWidth = max(2f, halfW * 0.06f)
        canvas.drawRoundRect(rect, round, round, bonePaint)

        val glyph = when (control.type) {
            "repeat_tap" -> "⟳ "
            "macro", "multi_action" -> "▶ "
            "swipe" -> "↗ "
            "zoom" -> "⇱ "
            else -> ""
        }
        val label = glyph + control.label
        textPaint.color = Color.argb(alpha, 245, 250, 255)
        val maxChars = max(4, (halfW * 2f / (textPaint.textSize * 0.55f)).toInt())
        val clipped = if (label.length > maxChars) label.take(maxChars - 1) + "…" else label
        canvas.drawText(clipped, cx, cy - halfH * 0.12f, textPaint)

        if (control.key.isNotEmpty()) {
            val badgeWidth = min(halfW * 1.8f, max(keyPaint.measureText(control.key) + 18f, 34f))
            val badgeHeight = keyPaint.textSize + 10f
            val top = cy + halfH * 0.18f
            rect.set(cx - badgeWidth * 0.5f, top, cx + badgeWidth * 0.5f, top + badgeHeight)
            badgePaint.color = Color.argb((alpha * 0.82f).toInt(), 16, 34, 52)
            canvas.drawRoundRect(rect, badgeHeight * 0.45f, badgeHeight * 0.45f, badgePaint)
            bonePaint.color = Color.argb((alpha * 0.85f).toInt(), Color.red(accent), Color.green(accent), Color.blue(accent))
            bonePaint.strokeWidth = max(1.5f, keyPaint.textSize * 0.09f)
            canvas.drawRoundRect(rect, badgeHeight * 0.45f, badgeHeight * 0.45f, bonePaint)
            keyPaint.color = Color.argb(alpha, 240, 250, 255)
            canvas.drawText(control.key, cx, top + badgeHeight * 0.72f, keyPaint)
        }
    }

    private fun drawDpad(
        canvas: Canvas,
        control: Control,
        cx: Float,
        cy: Float,
        unit: Float,
        alpha: Int
    ) {
        if (alpha <= 0) return
        val radius = max(24f, (if (control.radius > 0f) control.radius else 0.12f) * unit)
        fillPaint.color = Color.argb((alpha * 0.14f).toInt(), 157, 140, 255)
        canvas.drawCircle(cx, cy, radius, fillPaint)
        bonePaint.color = Color.argb((alpha * 0.9f).toInt(), 157, 140, 255)
        bonePaint.strokeWidth = max(2f, radius * 0.05f)
        canvas.drawCircle(cx, cy, radius, bonePaint)
        fillPaint.color = Color.argb((alpha * 0.55f).toInt(), 157, 140, 255)
        canvas.drawCircle(cx, cy, max(3f, radius * 0.08f), fillPaint)
        bonePaint.strokeWidth = max(1f, radius * 0.02f)
        canvas.drawLine(cx - radius * 0.72f, cy, cx + radius * 0.72f, cy, bonePaint)
        canvas.drawLine(cx, cy - radius * 0.72f, cx, cy + radius * 0.72f, bonePaint)

        val parts = control.key.split("/").map { it.trim() }.filter { it.isNotEmpty() }
        keyPaint.color = Color.argb(alpha, 240, 250, 255)
        if (parts.size == 4) {
            canvas.drawText(parts[0], cx, cy - radius * 0.62f, keyPaint)
            canvas.drawText(parts[1], cx - radius * 0.62f, cy + keyPaint.textSize * 0.35f, keyPaint)
            canvas.drawText(parts[2], cx, cy + radius * 0.62f + keyPaint.textSize * 0.35f, keyPaint)
            canvas.drawText(parts[3], cx + radius * 0.62f, cy + keyPaint.textSize * 0.35f, keyPaint)
        } else if (control.key.isNotEmpty()) {
            canvas.drawText(control.key, cx, cy + keyPaint.textSize * 0.35f, keyPaint)
        }
    }

    private fun drawAim(
        canvas: Canvas,
        control: Control,
        cx: Float,
        cy: Float,
        width: Float,
        height: Float,
        alpha: Int
    ) {
        if (alpha <= 0) return
        val halfW = max(control.w * width * 0.5f, 30f)
        val halfH = max(control.h * height * 0.5f, 30f)
        rect.set(cx - halfW, cy - halfH, cx + halfW, cy + halfH)
        fillPaint.color = Color.argb((alpha * 0.06f).toInt(), 232, 179, 75)
        canvas.drawRoundRect(rect, 10f, 10f, fillPaint)
        bonePaint.color = Color.argb((alpha * 0.8f).toInt(), 232, 179, 75)
        bonePaint.strokeWidth = max(1.5f, width * 0.0015f)
        bonePaint.pathEffect = dash
        canvas.drawRoundRect(rect, 10f, 10f, bonePaint)
        bonePaint.pathEffect = null
        val arm = min(halfW, halfH) * 0.18f
        canvas.drawLine(cx - arm, cy, cx + arm, cy, bonePaint)
        canvas.drawLine(cx, cy - arm, cx, cy + arm, bonePaint)
        textPaint.color = Color.argb(alpha, 240, 220, 170)
        val label = if (control.key.isNotEmpty()) control.label + " · " + control.key else control.label
        canvas.drawText(label, cx, cy - halfH + textPaint.textSize * 1.15f, textPaint)
    }

    private fun drawCursor(canvas: Canvas) {
        if (width <= 0 || height <= 0) return
        if (cursorX < 0f || cursorY < 0f) {
            if (!cursorVisible) {
                if (cursorAlphaFraction <= 0.012f) post { notifyCursorFadeComplete() }
                return
            }
            cursorX = cursorTargetX * width
            cursorY = cursorTargetY * height
        }

        val now = SystemClock.uptimeMillis()
        val deltaMs = if (cursorLastFrameUptime == 0L) {
            16f
        } else {
            (now - cursorLastFrameUptime).coerceIn(1L, 32L).toFloat()
        }
        cursorLastFrameUptime = now

        // Match the acknowledged Android pointer position exactly; animate
        // opacity only. Positional smoothing causes aim/click drift.
        val alphaFactor = (1.0 - exp(-deltaMs / 90f)).toFloat()
        val oldX = cursorX
        val oldY = cursorY
        cursorX = cursorTargetX * width
        cursorY = cursorTargetY * height
        val targetAlpha = if (cursorVisible) 1f else 0f
        cursorAlphaFraction += (targetAlpha - cursorAlphaFraction) * alphaFactor

        drawCursorShape(canvas)

        val positionSettled = abs(cursorX - oldX) < 0.3f && abs(cursorY - oldY) < 0.3f
        val alphaSettled = abs(targetAlpha - cursorAlphaFraction) < 0.012f
        if (!cursorVisible && cursorAlphaFraction <= 0.012f) {
            cursorAlphaFraction = 0f
            cursorLastFrameUptime = 0L
            cursorX = -1f
            cursorY = -1f
            post { notifyCursorFadeComplete() }
            return
        }
        if (cursorVisible && positionSettled && alphaSettled) {
            cursorAlphaFraction = 1f
            cursorLastFrameUptime = 0L
            return
        }
        val radius = cursorRadius() + density * 7f
        val left = (min(oldX, cursorX) - radius).toInt().coerceAtLeast(0)
        val top = (min(oldY, cursorY) - radius).toInt().coerceAtLeast(0)
        val right = (max(oldX, cursorX) + radius).toInt().coerceAtMost(width)
        val bottom = (max(oldY, cursorY) + radius).toInt().coerceAtMost(height)
        postInvalidateOnAnimation(left, top, right, bottom)
    }

    private fun notifyCursorFadeComplete() {
        if (!cursorVisible && cursorAlphaFraction <= 0.012f) {
            onCursorFadeComplete?.invoke()
        }
    }

    private fun drawCursorShape(canvas: Canvas) {
        if (cursorAlphaFraction <= 0.01f) return
        val radius = cursorRadius()
        val alpha = (cursorAlphaFraction * 255f).toInt().coerceIn(0, 255)
        if (cursorShadowGradient == null || cursorCachedRadius != radius) {
            cursorCachedRadius = radius
            cursorShadowGradient = RadialGradient(
                0f, 0f, radius * 1.35f,
                intArrayOf(0x44000000, 0x22000000, 0x00000000),
                floatArrayOf(0f, 0.58f, 1f),
                android.graphics.Shader.TileMode.CLAMP
            )
        }
        shadowPaint.shader = cursorShadowGradient
        shadowPaint.alpha = alpha
        canvas.save()
        canvas.translate(cursorX, cursorY + density * 1.5f)
        canvas.drawCircle(0f, 0f, radius * 1.25f, shadowPaint)
        canvas.restore()

        corePaint.color = cursorColor
        corePaint.alpha = alpha
        haloPaint.color = Color.WHITE
        haloPaint.alpha = (cursorAlphaFraction * 238f).toInt().coerceIn(0, 255)
        when (cursorStyle) {
            "pointer" -> drawPointer(canvas, radius)
            "dot" -> drawDot(canvas, radius)
            else -> drawCrosshair(canvas, radius)
        }
    }

    private fun drawCrosshair(canvas: Canvas, radius: Float) {
        val coreWidth = max(1.5f, density * 1.6f)
        drawCrosshairPass(canvas, radius, haloPaint, coreWidth + density * 2.2f)
        drawCrosshairPass(canvas, radius, corePaint, coreWidth)
        haloPaint.style = Paint.Style.FILL
        corePaint.style = Paint.Style.FILL
        canvas.drawCircle(cursorX, cursorY, density * 2.8f, haloPaint)
        canvas.drawCircle(cursorX, cursorY, density * 1.5f, corePaint)
    }

    private fun drawCrosshairPass(canvas: Canvas, radius: Float, paint: Paint, stroke: Float) {
        paint.style = Paint.Style.STROKE
        paint.strokeWidth = stroke
        val ring = radius * 0.57f
        val inner = radius * 0.30f
        val outer = radius * 0.98f
        canvas.drawCircle(cursorX, cursorY, ring, paint)
        canvas.drawLine(cursorX - outer, cursorY, cursorX - inner, cursorY, paint)
        canvas.drawLine(cursorX + inner, cursorY, cursorX + outer, cursorY, paint)
        canvas.drawLine(cursorX, cursorY - outer, cursorX, cursorY - inner, paint)
        canvas.drawLine(cursorX, cursorY + inner, cursorX, cursorY + outer, paint)
    }

    private fun drawPointer(canvas: Canvas, radius: Float) {
        val scale = radius / 16f
        if (cursorArrowScale != scale) {
            cursorArrowScale = scale
            arrowPath.reset()
            arrowPath.moveTo(0f, 0f)
            arrowPath.lineTo(0f, 24f * scale)
            arrowPath.lineTo(6f * scale, 18f * scale)
            arrowPath.lineTo(10f * scale, 27f * scale)
            arrowPath.lineTo(14f * scale, 25f * scale)
            arrowPath.lineTo(10f * scale, 16f * scale)
            arrowPath.lineTo(18f * scale, 16f * scale)
            arrowPath.close()
        }
        canvas.save()
        canvas.translate(cursorX, cursorY)
        haloPaint.style = Paint.Style.FILL_AND_STROKE
        haloPaint.strokeWidth = density * 2.2f
        corePaint.style = Paint.Style.FILL
        canvas.drawPath(arrowPath, haloPaint)
        canvas.drawPath(arrowPath, corePaint)
        canvas.restore()
    }

    private fun drawDot(canvas: Canvas, radius: Float) {
        haloPaint.style = Paint.Style.FILL
        corePaint.style = Paint.Style.FILL
        canvas.drawCircle(cursorX, cursorY, radius * 0.31f + density * 1.4f, haloPaint)
        canvas.drawCircle(cursorX, cursorY, radius * 0.31f, corePaint)
        haloPaint.style = Paint.Style.STROKE
        haloPaint.strokeWidth = density * 3.2f
        corePaint.style = Paint.Style.STROKE
        corePaint.strokeWidth = density * 1.5f
        canvas.drawCircle(cursorX, cursorY, radius * 0.76f, haloPaint)
        canvas.drawCircle(cursorX, cursorY, radius * 0.76f, corePaint)
    }
}
