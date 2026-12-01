package com.waytouch.editor

import android.content.Context
import android.app.Notification
import android.app.NotificationChannel
import android.app.AlertDialog
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Intent
import android.content.ComponentCallbacks2
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import android.graphics.PixelFormat
import android.graphics.DashPathEffect
import android.graphics.RadialGradient
import android.graphics.Point
import android.graphics.RectF
import android.graphics.Typeface
import android.os.Build
import android.os.Handler
import android.os.SystemClock
import android.os.Looper
import android.os.IBinder
import android.provider.Settings
import android.util.Log
import android.view.Gravity
import android.view.HapticFeedbackConstants
import android.view.MotionEvent
import android.view.ScaleGestureDetector
import android.view.View
import android.view.WindowManager
import android.widget.Toast
import android.widget.ArrayAdapter
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.Spinner
import android.widget.TextView
import org.json.JSONArray
import org.json.JSONObject
import java.io.BufferedInputStream
import java.io.ByteArrayOutputStream
import java.io.InputStream
import java.net.InetSocketAddress
import java.net.Socket
import java.util.concurrent.ArrayBlockingQueue
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.CountDownLatch
import java.util.concurrent.RejectedExecutionException
import java.util.concurrent.Semaphore
import java.util.concurrent.ThreadPoolExecutor
import java.util.concurrent.atomic.AtomicBoolean
import java.util.concurrent.atomic.AtomicReference
import java.util.concurrent.TimeUnit
import java.security.MessageDigest
import kotlin.math.abs
import kotlin.math.max
import kotlin.math.min
import kotlin.math.round
import kotlin.math.sqrt

internal class CursorOverlayView(context: Context) : View(context) {
    private val corePaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        strokeCap = Paint.Cap.ROUND
        strokeJoin = Paint.Join.ROUND
    }
    private val haloPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        strokeCap = Paint.Cap.ROUND
        strokeJoin = Paint.Join.ROUND
    }
    private val shadowPaint = Paint(Paint.ANTI_ALIAS_FLAG)
    private val arrowPath = android.graphics.Path()

    private var style = "crosshair"
    private var sizeDp = 28f
    private var color = Color.rgb(255, 49, 88)
    private var targetX = 0.5f
    private var targetY = 0.5f
    private var x = -1f
    private var y = -1f
    private var alphaFraction = 0f
    private var visible = false
    private var lastFrameUptime = 0L
    private var cachedRadius = -1f
    private var shadowGradient: RadialGradient? = null
    private var arrowScale = -1f

    private val density = resources.displayMetrics.density

    fun setTarget(nx: Float, ny: Float, nextStyle: String, nextSize: Float, nextColor: Int) {
        targetX = nx.coerceIn(0f, 1f)
        targetY = ny.coerceIn(0f, 1f)
        style = nextStyle
        sizeDp = nextSize
        color = nextColor
        visible = true
        postInvalidateOnAnimation()
    }

    fun hide() {
        if (!visible) return
        visible = false
        postInvalidateOnAnimation()
    }

    fun detachImmediately() {
        visible = false
        alphaFraction = 0f
        try {
            if (isAttachedToWindow) windowManager?.removeViewImmediate(this)
        } catch (failure: Exception) {
            Log.w(TAG, "Cursor overlay detach during service shutdown failed", failure)
        }
    }

    override fun onDetachedFromWindow() {
        super.onDetachedFromWindow()
        x = -1f
        y = -1f
        lastFrameUptime = 0L
    }

    override fun onDraw(canvas: Canvas) {
        super.onDraw(canvas)
        if (width <= 0 || height <= 0) return

        if (x < 0f || y < 0f) {
            if (!visible) {
                detachAfterFade()
                return
            }
            x = targetX * width
            y = targetY * height
        }

        val now = SystemClock.uptimeMillis()
        val deltaMs = if (lastFrameUptime == 0L) {
            16f
        } else {
            (now - lastFrameUptime).coerceIn(1L, 32L).toFloat()
        }
        lastFrameUptime = now

        // Match the acknowledged Android pointer position exactly; animate
        // opacity only. Positional smoothing causes aim/click drift.
        val alphaFactor = (1.0 - kotlin.math.exp(-deltaMs / 90f)).toFloat()
        val nextX = targetX * width
        val nextY = targetY * height
        val targetAlpha = if (visible) 1f else 0f

        val oldX = x
        val oldY = y
        x = nextX
        y = nextY
        alphaFraction += (targetAlpha - alphaFraction) * alphaFactor

        drawCursor(canvas)

        val positionSettled = abs(nextX - x) < 0.3f && abs(nextY - y) < 0.3f
        val alphaSettled = abs(targetAlpha - alphaFraction) < 0.012f

        if (!visible && alphaFraction <= 0.012f) {
            alphaFraction = 0f
            lastFrameUptime = 0L
            post { detachAfterFade() }
            return
        }

        if (visible && positionSettled && alphaSettled) {
            x = nextX
            y = nextY
            alphaFraction = 1f
            lastFrameUptime = 0L
            return
        }

        val radius = cursorRadius() + density * 7f
        val left = (minOf(x, oldX) - radius).toInt().coerceAtLeast(0)
        val top = (minOf(y, oldY) - radius).toInt().coerceAtLeast(0)
        val right = (maxOf(x, oldX) + radius).toInt().coerceAtMost(width)
        val bottom = (maxOf(y, oldY) + radius).toInt().coerceAtMost(height)
        postInvalidateOnAnimation(left, top, right, bottom)
    }

    private fun detachAfterFade() {
        if (visible || alphaFraction > 0.012f || !isAttachedToWindow) return
        try {
            windowManager?.removeView(this)
        } catch (failure: Exception) {
            Log.w(TAG, "Cursor overlay detach failed", failure)
        }
        if (cursorView === this) {
            cursorView = null
            cursorWindowParams = null
        }
    }

    private fun cursorRadius(): Float = sizeDp * density * 0.5f

    private fun drawCursor(canvas: Canvas) {
        if (alphaFraction <= 0.01f) return
        val radius = cursorRadius()
        val alpha = (alphaFraction * 255f).toInt().coerceIn(0, 255)

        if (shadowGradient == null || cachedRadius != radius) {
            cachedRadius = radius
            shadowGradient = RadialGradient(
                0f, 0f, radius * 1.35f,
                intArrayOf(0x44000000, 0x22000000, 0x00000000),
                floatArrayOf(0f, 0.58f, 1f),
                android.graphics.Shader.TileMode.CLAMP
            )
        }
        shadowPaint.shader = shadowGradient
        shadowPaint.alpha = alpha
        canvas.save()
        canvas.translate(x, y + density * 1.5f)
        canvas.drawCircle(0f, 0f, radius * 1.25f, shadowPaint)
        canvas.restore()

        corePaint.color = color
        corePaint.alpha = alpha
        haloPaint.color = Color.WHITE
        haloPaint.alpha = (alphaFraction * 238f).toInt().coerceIn(0, 255)

        when (style) {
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
        canvas.drawCircle(x, y, density * 2.8f, haloPaint)
        canvas.drawCircle(x, y, density * 1.5f, corePaint)
    }

    private fun drawCrosshairPass(canvas: Canvas, radius: Float, paint: Paint, stroke: Float) {
        paint.style = Paint.Style.STROKE
        paint.strokeWidth = stroke
        val ring = radius * 0.57f
        val inner = radius * 0.30f
        val outer = radius * 0.98f
        canvas.drawCircle(x, y, ring, paint)
        canvas.drawLine(x - outer, y, x - inner, y, paint)
        canvas.drawLine(x + inner, y, x + outer, y, paint)
        canvas.drawLine(x, y - outer, x, y - inner, paint)
        canvas.drawLine(x, y + inner, x, y + outer, paint)
    }

    private fun drawPointer(canvas: Canvas, radius: Float) {
        val scale = radius / 16f
        if (arrowScale != scale) {
            arrowScale = scale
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
        canvas.translate(x, y)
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
        canvas.drawCircle(x, y, radius * 0.31f + density * 1.4f, haloPaint)
        canvas.drawCircle(x, y, radius * 0.31f, corePaint)

        haloPaint.style = Paint.Style.STROKE
        haloPaint.strokeWidth = density * 3.2f
        corePaint.style = Paint.Style.STROKE
        corePaint.strokeWidth = density * 1.5f
        canvas.drawCircle(x, y, radius * 0.76f, haloPaint)
        canvas.drawCircle(x, y, radius * 0.76f, corePaint)
    }
}
