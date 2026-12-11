package com.waytouch.editor

import android.content.Context
import android.graphics.Point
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
import android.graphics.RectF
import android.graphics.Typeface
import android.os.Build
import android.os.Bundle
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
import android.view.accessibility.AccessibilityNodeInfo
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

internal interface LayoutEditorCallbacks {
    fun finishEditor(save: Boolean, layoutJson: String)
    fun testEditorInGame()
    fun populateDisplaySize(target: Point)
}

private const val TAG = "WayTouchLayoutEditor"

internal class LayoutEditorView(private val hostContext: Context, private val callbacks: LayoutEditorCallbacks, private val layout: EditorLayout) : View(hostContext) {
    init {
        isClickable = true
        isFocusable = true
        importantForAccessibility = View.IMPORTANT_FOR_ACCESSIBILITY_YES
        contentDescription = context.getString(R.string.editor_content_description)
        layoutDirection = View.LAYOUT_DIRECTION_RTL
        systemUiVisibility = SYSTEM_UI_FLAG_LAYOUT_FULLSCREEN or
            SYSTEM_UI_FLAG_LAYOUT_HIDE_NAVIGATION or
            SYSTEM_UI_FLAG_LAYOUT_STABLE
    }

    private val density = resources.displayMetrics.density
    private val paint = Paint(Paint.ANTI_ALIAS_FLAG)
    private val snapGuidePathEffect = DashPathEffect(
        floatArrayOf(dp(6f), dp(5f)), 0f
    )
    private val selectionRingPathEffect = DashPathEffect(
        floatArrayOf(dp(5f), dp(4f)), 0f
    )
    private var preview = RectF()
    private var basePreview = RectF()
    private var mapViewport = RectF()
    private var zoom = 1f
    private var panX = 0f
    private var panY = 0f
    private var panning = false
    private var lastPanX = 0f
    private var lastPanY = 0f
    private var twoFingerFocusX = 0f
    private var twoFingerFocusY = 0f
    private var twoFingerPanning = false
    private val scaleDetector = ScaleGestureDetector(
        hostContext,
        object : ScaleGestureDetector.SimpleOnScaleGestureListener() {
            override fun onScale(detector: ScaleGestureDetector): Boolean {
                val next = (zoom * detector.scaleFactor).coerceIn(1f, 5f)
                if (next != zoom) {
                    zoom = next
                    if (zoom <= 1f) {
                        panX = 0f
                        panY = 0f
                    }
                    rebuildPreview()
                    selectedName = context.getString(R.string.status_zoom, String.format(java.util.Locale.US, "%.2f", zoom))
                    invalidate()
                }
                return true
            }
        }
    )
    private var zoomInRect = RectF()
    private var zoomOutRect = RectF()
    private var zoomResetRect = RectF()
    private var saveRect = RectF()
    private var cancelRect = RectF()
    private var undoRect = RectF()
    private var redoRect = RectF()
    private var testRect = RectF()
    private var renameRect = RectF()
    private var selectionPanelRect = RectF()
    private var selectionBindingRect = RectF()
    private var selectionRenameRect = RectF()
    private var selectionRemoveRect = RectF()
    private var nudgeStepRect = RectF()
    private val nudgeSteps = floatArrayOf(0.001f, 0.005f, 0.01f, 0.05f)
    private val nudgeStepLabels = arrayOf(
        context.getString(R.string.nudge_step_0_1),
        context.getString(R.string.nudge_step_0_5),
        context.getString(R.string.nudge_step_1),
        context.getString(R.string.nudge_step_5)
    )
    private var nudgeStepIndex = 0
    private val originalLayoutJson = layout.toJson()
    private val undoHistory = mutableListOf<String>()
    private val redoHistory = mutableListOf<String>()
    private var addKeyRect = RectF()
    private var addMouseRect = RectF()
    private var editRect = RectF()
    private var removeRect = RectF()
    private var moveRect = RectF()
    private var gridRect = RectF()
    private var nudgeUpRect = RectF()
    private var nudgeDownRect = RectF()
    private var nudgeLeftRect = RectF()
    private var nudgeRightRect = RectF()
    private var gridEnabled = true
    private var pickerCloseRect = RectF()
    private val pickerRects = mutableListOf<RectF>()
    private var pickerOptions = emptyList<TriggerOption>()
    private var pickerPage = 0
    private val pickerPageSize: Int get() = if (width < dp(520f)) 15 else 20
    private var pickerPreviousRect = RectF()
    private var pickerNextRect = RectF()
    private var pickerSearchRect = RectF()
    private var pickerAllOptions = emptyList<TriggerOption>()
    private var movementKeysRect = RectF()
    private var triggerPickerOpen = false
    // Set by the editor service while a save request is in flight: the layout
    // snapshot has already been taken, so any further mutation would be lost
    // when the overlay closes, and a drag during serialization used to risk
    // ConcurrentModificationException. Touches are consumed but ignored.
    var inputFrozen: Boolean = false
        set(value) {
            field = value
            if (value) {
                dragging = false
                panning = false
            }
        }
    private var selected = Int.MIN_VALUE
    private var selectedName = "WASD"
    private var dragging = false
    private var dragHapticSent = false
    private var wasSnapped = false
    private var snapGuideX: Float? = null
    private var snapGuideY: Float? = null
    private val displaySizeCache = Point()
    private val viewLocationOnScreen = IntArray(2)
    private var lastCoordinateSpaceLog: String? = null
    private var cachedDisplayWidth = 0
    private var cachedDisplayHeight = 0

    private val keyOptions = buildList {
        addAll(listOf(
        TriggerOption("A", "key", 30), TriggerOption("B", "key", 48),
        TriggerOption("C", "key", 46), TriggerOption("D", "key", 32),
        TriggerOption("E", "key", 18), TriggerOption("F", "key", 33),
        TriggerOption("G", "key", 34), TriggerOption("H", "key", 35),
        TriggerOption("I", "key", 23), TriggerOption("J", "key", 36),
        TriggerOption("K", "key", 37), TriggerOption("L", "key", 38),
        TriggerOption("M", "key", 50), TriggerOption("N", "key", 49),
        TriggerOption("O", "key", 24), TriggerOption("P", "key", 25),
        TriggerOption("Q", "key", 16), TriggerOption("R", "key", 19),
        TriggerOption("S", "key", 31), TriggerOption("T", "key", 20),
        TriggerOption("U", "key", 22), TriggerOption("V", "key", 47),
        TriggerOption("W", "key", 17), TriggerOption("X", "key", 45),
        TriggerOption("Y", "key", 21), TriggerOption("Z", "key", 44),
        TriggerOption("0", "key", 11), TriggerOption("1", "key", 2),
        TriggerOption("2", "key", 3), TriggerOption("3", "key", 4),
        TriggerOption("4", "key", 5), TriggerOption("5", "key", 6),
        TriggerOption("6", "key", 7), TriggerOption("7", "key", 8),
        TriggerOption("8", "key", 9), TriggerOption("9", "key", 10),
        TriggerOption("F4", "key", 62),
        TriggerOption("F5", "key", 63), TriggerOption("F6", "key", 64),
        TriggerOption("F7", "key", 65), TriggerOption("F8", "key", 66),
        TriggerOption("F9", "key", 67), TriggerOption("F10", "key", 68),
        TriggerOption("F11", "key", 87), TriggerOption("F12", "key", 88),
        TriggerOption("SPACE", "key", 57), TriggerOption("ENTER", "key", 28),
        TriggerOption("BACKSPACE", "key", 14), TriggerOption("TAB", "key", 15),
        TriggerOption("ESC", "key", 1), TriggerOption("SHIFT", "key", 42),
        TriggerOption("CTRL", "key", 29), TriggerOption("ALT", "key", 56),
        TriggerOption("CAPS", "key", 58), TriggerOption("HOME", "key", 102),
        TriggerOption("END", "key", 107), TriggerOption("PGUP", "key", 104),
        TriggerOption("PGDN", "key", 109), TriggerOption("INS", "key", 110),
            TriggerOption("DEL", "key", 111)
        ))
        val knownCodes = map { it.code }.toSet()
    // Keep common keys human-readable, but expose every other Linux EV_KEY
    // code too so the number of configurable actions is not tied to this list.
        for (code in 1..767) {
            if (code !in knownCodes && code !in 272..287) {
                add(TriggerOption("KEY_$code", "key", code))
            }
        }
    }
    private val mouseOptions = (272..287).map { code ->
        val label = when (code) {
            272 -> "LMB"
            273 -> "RMB"
            274 -> "MMB"
            275 -> "SIDE"
            276 -> "EXTRA"
            else -> "BTN_${code - 271}"
        }
        TriggerOption(label, "mouse", code)
    }

    private fun dp(value: Float) = value * density

    private fun pushUndo() {
        val snapshot = layout.toJson()
        if (undoHistory.lastOrNull() == snapshot) return
        undoHistory.add(snapshot)
        if (undoHistory.size > 50) undoHistory.removeAt(0)
        redoHistory.clear()
    }

    private fun restoreLayoutSnapshot(snapshot: String, label: String) {
        val restored = EditorLayout.fromJson(snapshot)
        layout.centerX = restored.centerX
        layout.centerY = restored.centerY
        layout.radius = restored.radius
        layout.upKey = restored.upKey
        layout.leftKey = restored.leftKey
        layout.downKey = restored.downKey
        layout.rightKey = restored.rightKey
        layout.buttons.clear()
        layout.buttons.addAll(restored.buttons)
        selected = Int.MIN_VALUE
        selectedName = label
        snapGuideX = null
        snapGuideY = null
        invalidate()
    }

    private fun undoLastChange() {
        if (undoHistory.isEmpty()) {
            Toast.makeText(hostContext.applicationContext, context.getString(R.string.toast_nothing_to_undo), Toast.LENGTH_SHORT).show()
            return
        }
        redoHistory.add(layout.toJson())
        val snapshot = undoHistory.removeAt(undoHistory.lastIndex)
        restoreLayoutSnapshot(snapshot, context.getString(R.string.toolbar_undo))
    }

    private fun redoLastChange() {
        if (redoHistory.isEmpty()) {
            Toast.makeText(hostContext.applicationContext, context.getString(R.string.toast_nothing_to_redo), Toast.LENGTH_SHORT).show()
            return
        }
        undoHistory.add(layout.toJson())
        if (undoHistory.size > 50) undoHistory.removeAt(0)
        val snapshot = redoHistory.removeAt(redoHistory.lastIndex)
        restoreLayoutSnapshot(snapshot, context.getString(R.string.toolbar_redo))
    }

    private fun confirmCancel() {
        if (layout.toJson() == originalLayoutJson) {
            callbacks.finishEditor(false, layout.toJson())
            return
        }
        val dialog = AlertDialog.Builder(hostContext)
            .setTitle(context.getString(R.string.dialog_unsaved_title))
            .setMessage(context.getString(R.string.dialog_unsaved_message))
            .setNegativeButton(context.getString(R.string.dialog_unsaved_keep_editing), null)
            .setPositiveButton(context.getString(R.string.dialog_unsaved_discard)) { _, _ ->
                callbacks.finishEditor(false, layout.toJson())
            }
            .create()
        dialog.setCanceledOnTouchOutside(true)
        dialog.window?.setType(WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY)
        dialog.show()
    }

    private fun renameSelectedControl() {
        if (selected !in layout.buttons.indices) {
            Toast.makeText(hostContext.applicationContext, context.getString(R.string.toast_select_button_first), Toast.LENGTH_SHORT).show()
            return
        }
        val button = layout.buttons[selected]
        val editor = android.widget.EditText(hostContext).apply {
            setSingleLine(true)
            setText(button.name)
            selectAll()
            hint = context.getString(R.string.control_name)
        }
        AlertDialog.Builder(hostContext)
            .setTitle(context.getString(R.string.control_name))
            .setView(editor)
            .setNegativeButton(context.getString(R.string.dialog_dismiss), null)
            .setPositiveButton(context.getString(R.string.dialog_apply)) { _, _ ->
                val name = editor.text.toString().trim()
                val duplicate = layout.buttons.any { it !== button && it.name.equals(name, ignoreCase = true) }
                if (name.isBlank() || name.codePointCount(0, name.length) > 40 || duplicate) {
                    Toast.makeText(
                        hostContext.applicationContext,
                        context.getString(R.string.toast_invalid_name),
                        Toast.LENGTH_LONG
                    ).show()
                } else if (name != button.name) {
                    pushUndo()
                    button.name = name
                    selectedName = name
                    invalidate()
                }
            }
            .create()
            .also {
                it.window?.setType(WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY)
                it.show()
            }
    }

    override fun onSizeChanged(w: Int, h: Int, oldw: Int, oldh: Int) {
        super.onSizeChanged(w, h, oldw, oldh)
        @Suppress("DEPRECATION")
        callbacks.populateDisplaySize(displaySizeCache)
        cachedDisplayWidth = displaySizeCache.x.takeIf { it > 0 }
            ?: resources.displayMetrics.widthPixels
        cachedDisplayHeight = displaySizeCache.y.takeIf { it > 0 }
            ?: resources.displayMetrics.heightPixels
        clampPan()
        Log.i(
            TAG,
            "Fullscreen editor size=" + w + "x" + h +
                " physical=" + cachedDisplayWidth + "x" + cachedDisplayHeight +
                " density=" + density
        )
    }

    override fun onDraw(canvas: Canvas) {
        // Keep the game visible beneath the editor while catching touches for positioning.
        canvas.drawColor(Color.argb(132, 4, 9, 16))
        val headerPanel = RectF(dp(12f), dp(10f), width - dp(12f), dp(70f))

        // Toolbar switches from a single row to a compact two-row grid on
        // narrow displays. Every action remains visible on portrait phones.
        val toolbarInset = dp(12f)
        val toolbarGap = dp(5f)
        val toolbarButtonHeight = dp(42f)
        val toolbarTop = dp(80f)
        val toolbarAvailableWidth = (width - toolbarInset * 2).coerceAtLeast(dp(180f))
        val preferredCellWidth = dp(50f)
        val toolbarColumns = min(
            11,
            (((toolbarAvailableWidth + toolbarGap) / (preferredCellWidth + toolbarGap))
                .toInt()).coerceAtLeast(4)
        )
        val toolbarCellWidth =
            (toolbarAvailableWidth - toolbarGap * (toolbarColumns - 1)) / toolbarColumns
        fun toolbarRect(index: Int): RectF {
            val row = index / toolbarColumns
            val column = index % toolbarColumns
            val right = width.toFloat() - toolbarInset - column * (toolbarCellWidth + toolbarGap)
            val top = toolbarTop + row * (toolbarButtonHeight + toolbarGap)
            return RectF(right - toolbarCellWidth, top, right, top + toolbarButtonHeight)
        }
        addKeyRect = toolbarRect(0)
        addMouseRect = toolbarRect(1)
        editRect = toolbarRect(2)
        removeRect = toolbarRect(3)
        moveRect = toolbarRect(4)
        gridRect = toolbarRect(5)
        zoomInRect = toolbarRect(6)
        zoomOutRect = toolbarRect(7)
        zoomResetRect = toolbarRect(8)
        renameRect = toolbarRect(9)
        movementKeysRect = toolbarRect(10)
        val selectionVisible = selected != Int.MIN_VALUE && !triggerPickerOpen
        val displayWidth = cachedDisplayWidth.takeIf { it > 0 }
            ?: resources.displayMetrics.widthPixels
        val displayHeight = cachedDisplayHeight.takeIf { it > 0 }
            ?: resources.displayMetrics.heightPixels

        // Layout coordinates are injected from physical display origin (0, 0).
        // Convert that display rectangle into this overlay View's local space;
        // do not fit it into the smaller area left between the editor toolbars.
        getLocationOnScreen(viewLocationOnScreen)
        val screenLeft = -viewLocationOnScreen[0].toFloat()
        val screenTop = -viewLocationOnScreen[1].toFloat()
        val screenRight = screenLeft + (displayWidth - 1).coerceAtLeast(1).toFloat()
        val screenBottom = screenTop + (displayHeight - 1).coerceAtLeast(1).toFloat()
        mapViewport = RectF(screenLeft, screenTop, screenRight, screenBottom)
        basePreview = RectF(mapViewport)
        val coordinateSpaceLog =
            "Layout coordinate space view=${width}x${height} " +
                "origin=${viewLocationOnScreen[0]},${viewLocationOnScreen[1]} " +
                "display=${displayWidth}x${displayHeight} bounds=${mapViewport.toShortString()}"
        if (coordinateSpaceLog != lastCoordinateSpaceLog) {
            lastCoordinateSpaceLog = coordinateSpaceLog
            Log.i(TAG, coordinateSpaceLog)
        }
        rebuildPreview()
        canvas.save()
        canvas.clipRect(mapViewport)

        paint.color = Color.argb(22, 14, 29, 43)
        canvas.drawRect(preview, paint)
        paint.style = Paint.Style.STROKE
        paint.strokeWidth = dp(1f)
        paint.color = Color.argb(110, 69, 100, 125)
        canvas.drawRect(preview, paint)
        if (gridEnabled) {
            paint.style = Paint.Style.STROKE
            paint.strokeWidth = dp(0.7f)
            paint.color = Color.argb(30, 120, 170, 205)
            for (i in 1..9) {
                val gx = preview.left + preview.width() * i / 10f
                val gy = preview.top + preview.height() * i / 10f
                canvas.drawLine(gx, preview.top, gx, preview.bottom, paint)
                canvas.drawLine(preview.left, gy, preview.right, gy, paint)
            }
        }
        paint.style = Paint.Style.FILL

        canvas.restore()

        // Draw editor chrome above the full-screen controls so edge controls
        // stay readable while every marker remains positioned on its real target.
        paint.style = Paint.Style.FILL
        paint.color = WayTouchDesign.PANEL
        canvas.drawRoundRect(headerPanel, dp(18f), dp(18f), paint)
        paint.style = Paint.Style.STROKE
        paint.strokeWidth = dp(1f)
        paint.color = WayTouchDesign.STROKE
        canvas.drawRoundRect(headerPanel, dp(18f), dp(18f), paint)
        paint.style = Paint.Style.FILL
        paint.color = WayTouchDesign.TEXT
        paint.typeface = Typeface.create("sans-serif-medium", Typeface.NORMAL)
        paint.textSize = dp(18f)
        canvas.drawText(context.getString(R.string.editor_header_title), dp(28f), dp(37f), paint)
        paint.color = WayTouchDesign.TEXT_MUTED
        paint.typeface = Typeface.DEFAULT
        paint.textSize = dp(11f)
        canvas.drawText(
            context.getString(R.string.editor_header_summary, displayWidth, displayHeight, selectedName),
            dp(28f), dp(57f), paint
        )

        drawToolbarButton(canvas, addKeyRect, "add_key", context.getString(R.string.toolbar_add_key), Color.rgb(37, 117, 156))
        drawToolbarButton(canvas, addMouseRect, "add_mouse", context.getString(R.string.toolbar_add_mouse), Color.rgb(36, 126, 108))
        drawToolbarButton(canvas, editRect, "bind", context.getString(R.string.toolbar_edit_binding), Color.rgb(87, 101, 142))
        drawToolbarButton(canvas, removeRect, "remove", context.getString(R.string.toolbar_remove), Color.rgb(143, 72, 76))
        drawToolbarButton(canvas, moveRect, "move", movementPresetLabel(), Color.rgb(91, 94, 112))
        drawToolbarButton(
            canvas, gridRect, "grid",
            if (gridEnabled) context.getString(R.string.toolbar_grid_on) else context.getString(R.string.toolbar_grid_off),
            if (gridEnabled) Color.rgb(25, 126, 105) else Color.rgb(65, 82, 103)
        )
        drawToolbarButton(canvas, zoomInRect, "zoom_in", "+", Color.rgb(43, 105, 133))
        drawToolbarButton(canvas, zoomOutRect, "zoom_out", "−", Color.rgb(43, 105, 133))
        drawToolbarButton(canvas, zoomResetRect, "zoom_reset", context.getString(R.string.zoom_reset), Color.rgb(79, 91, 109))
        drawToolbarButton(canvas, renameRect, "rename", context.getString(R.string.toolbar_rename), Color.rgb(104, 83, 132))
        drawToolbarButton(canvas, movementKeysRect, "presets", context.getString(R.string.toolbar_presets), Color.rgb(77, 105, 121))

        val footerTop = height - dp(66f)
        paint.color = WayTouchDesign.PANEL
        val footerPanel = RectF(dp(12f), footerTop, width - dp(12f), height - dp(10f))
        canvas.drawRoundRect(footerPanel, dp(16f), dp(16f), paint)
        paint.style = Paint.Style.STROKE
        paint.strokeWidth = dp(1f)
        paint.color = WayTouchDesign.STROKE
        canvas.drawRoundRect(footerPanel, dp(16f), dp(16f), paint)
        paint.style = Paint.Style.FILL

        val footerButtonTop = footerTop + dp(5f)
        val footerButtonBottom = height - dp(16f)
        val footerGap = dp(5f)
        val footerWidth = (width - dp(40f) - footerGap * 4) / 5f
        var footerRight = width - dp(20f)
        fun footerButton(): RectF {
            val rect = RectF(
                footerRight - footerWidth, footerButtonTop,
                footerRight, footerButtonBottom
            )
            footerRight -= footerWidth + footerGap
            return rect
        }
        saveRect = footerButton()
        cancelRect = footerButton()
        redoRect = footerButton()
        undoRect = footerButton()
        testRect = footerButton()

        drawToolbarButton(canvas, saveRect, "save", context.getString(R.string.toolbar_save), WayTouchDesign.ACCENT_DARK)
        drawToolbarButton(canvas, cancelRect, "cancel", context.getString(R.string.toolbar_cancel), Color.rgb(46, 66, 84))
        drawToolbarButton(
            canvas, redoRect, "redo", context.getString(R.string.toolbar_redo),
            if (redoHistory.isEmpty()) Color.rgb(48, 58, 70) else Color.rgb(65, 94, 123)
        )
        drawToolbarButton(
            canvas, undoRect, "undo", context.getString(R.string.toolbar_undo),
            if (undoHistory.isEmpty()) Color.rgb(48, 58, 70) else Color.rgb(65, 94, 123)
        )
        drawToolbarButton(canvas, testRect, "test", context.getString(R.string.toolbar_test_game), Color.rgb(37, 117, 156))

        // Contextual property sheet: binding, name, delete, precision and nudges
        // are visible only while a marker is selected.
        if (selectionVisible) {
            val panelLeft = dp(14f)
            val panelRight = width - dp(14f)
            val panelTop = footerTop - dp(112f)
            val panelBottom = footerTop - dp(6f)
            selectionPanelRect = RectF(panelLeft, panelTop, panelRight, panelBottom)
            paint.color = WayTouchDesign.PANEL_ALT
            canvas.drawRoundRect(selectionPanelRect, dp(16f), dp(16f), paint)
            paint.style = Paint.Style.STROKE
            paint.strokeWidth = dp(1f)
            paint.color = WayTouchDesign.STROKE
            canvas.drawRoundRect(selectionPanelRect, dp(16f), dp(16f), paint)
            paint.style = Paint.Style.FILL

            // Two compact rows: identity/actions above, precision nudges below.
            val actionTop = panelTop + dp(8f)
            val actionBottom = panelTop + dp(42f)
            val actionWidth = dp(46f)
            val actionGap = dp(5f)
            selectionRemoveRect = RectF(
                panelRight - dp(9f) - actionWidth, actionTop,
                panelRight - dp(9f), actionBottom
            )
            selectionRenameRect = RectF(
                selectionRemoveRect.left - actionGap - actionWidth, actionTop,
                selectionRemoveRect.left - actionGap, actionBottom
            )
            selectionBindingRect = RectF(
                selectionRenameRect.left - actionGap - actionWidth, actionTop,
                selectionRenameRect.left - actionGap, actionBottom
            )
            val actionEnabled = selected in layout.buttons.indices
            drawToolbarButton(
                canvas, selectionBindingRect, "bind", context.getString(R.string.toolbar_edit_binding),
                if (actionEnabled) Color.rgb(36, 126, 108) else Color.rgb(48, 58, 70)
            )
            drawToolbarButton(
                canvas, selectionRenameRect, "rename", context.getString(R.string.toolbar_rename),
                if (actionEnabled) Color.rgb(87, 101, 142) else Color.rgb(48, 58, 70)
            )
            drawToolbarButton(
                canvas, selectionRemoveRect, "remove", context.getString(R.string.toolbar_remove),
                if (actionEnabled) Color.rgb(143, 72, 76) else Color.rgb(48, 58, 70)
            )

            val summary = when (selected) {
                -1 -> context.getString(R.string.summary_joystick_center)
                -2 -> context.getString(R.string.summary_joystick_radius)
                in layout.buttons.indices -> layout.buttons[selected].name
                else -> selectedName
            }
            paint.color = WayTouchDesign.TEXT
            paint.textSize = dp(12f)
            paint.typeface = Typeface.create("sans-serif-medium", Typeface.NORMAL)
            val summaryLeft = panelLeft + dp(10f)
            val summaryRight = selectionBindingRect.left - dp(10f)
            if (summaryRight > summaryLeft) {
                val available = summaryRight - summaryLeft
                val fitted = android.text.TextUtils.ellipsize(
                    summary, android.text.TextPaint(paint), available,
                    android.text.TextUtils.TruncateAt.END
                ).toString()
                canvas.drawText(fitted, summaryLeft, panelTop + dp(30f), paint)
            }

            val nudgeTop = panelTop + dp(56f)
            val nudgeBottom = panelTop + dp(98f)
            val nudgeSize = dp(38f)
            val nudgeGap = dp(5f)
            var nudgeLeft = panelLeft + dp(9f)
            fun nudgeRect(buttonWidth: Float): RectF {
                val rect = RectF(nudgeLeft, nudgeTop, nudgeLeft + buttonWidth, nudgeBottom)
                nudgeLeft += buttonWidth + nudgeGap
                return rect
            }
            nudgeLeftRect = nudgeRect(nudgeSize)
            nudgeRightRect = nudgeRect(nudgeSize)
            nudgeUpRect = nudgeRect(nudgeSize)
            nudgeDownRect = nudgeRect(nudgeSize)
            nudgeStepRect = nudgeRect(dp(62f))
            drawToolbarButton(canvas, nudgeLeftRect, "nudge_left", "←", Color.rgb(49, 69, 87))
            drawToolbarButton(canvas, nudgeRightRect, "nudge_right", "→", Color.rgb(49, 69, 87))
            drawToolbarButton(canvas, nudgeUpRect, "nudge_up", "↑", Color.rgb(49, 69, 87))
            drawToolbarButton(canvas, nudgeDownRect, "nudge_down", "↓", Color.rgb(49, 69, 87))
            drawToolbarButton(
                canvas, nudgeStepRect, "nudge_step", nudgeStepLabels[nudgeStepIndex],
                Color.rgb(34, 113, 111)
            )
        } else {
            selectionPanelRect = RectF()
            selectionBindingRect = RectF()
            selectionRenameRect = RectF()
            selectionRemoveRect = RectF()
            nudgeStepRect = RectF()
            nudgeLeftRect = RectF()
            nudgeRightRect = RectF()
            nudgeUpRect = RectF()
            nudgeDownRect = RectF()
        }

        // Markers are the foremost layer: footer/toolbars must not hide the
        // real in-game target, especially controls positioned near screen edges.
        canvas.save()
        canvas.clipRect(mapViewport)
        paint.style = Paint.Style.STROKE
        paint.strokeWidth = dp(1.4f)
        paint.pathEffect = snapGuidePathEffect
        paint.color = WayTouchDesign.AMBER
        snapGuideX?.let { guide ->
            val gx = preview.left + guide * preview.width()
            canvas.drawLine(gx, preview.top, gx, preview.bottom, paint)
        }
        snapGuideY?.let { guide ->
            val gy = preview.top + guide * preview.height()
            canvas.drawLine(preview.left, gy, preview.right, gy, paint)
        }
        paint.pathEffect = null
        paint.style = Paint.Style.FILL

        val mx = preview.left + layout.centerX * preview.width()
        val my = preview.top + layout.centerY * preview.height()
        val moveRadius = max(dp(28f), layout.radius * min(preview.width(), preview.height()))
        paint.color = Color.argb(42, 83, 190, 224)
        canvas.drawCircle(mx, my, moveRadius, paint)
        paint.style = Paint.Style.STROKE
        paint.strokeWidth = dp(2f)
        paint.color = if (selected == -1 || selected == -2) Color.WHITE else Color.rgb(86, 203, 230)
        canvas.drawCircle(mx, my, moveRadius, paint)
        paint.style = Paint.Style.FILL
        drawMarker(canvas, mx, my, dp(25f), "WASD", Color.rgb(48, 161, 205), selected == -1)
        drawMarker(
            canvas, mx + moveRadius, my, dp(10f), "R",
            Color.rgb(218, 171, 88), selected == -2
        )

        layout.buttons.forEachIndexed { index, item ->
            val bx = preview.left + item.x * preview.width()
            val by = preview.top + item.y * preview.height()
            drawMarker(
                canvas, bx, by, dp(27f), triggerLabel(item.source, item.code),
                Color.rgb(50, 175, 130), selected == index
            )
        }

        if (selected in layout.buttons.indices) {
            val item = layout.buttons[selected]
            val coordinateText = String.format(
                java.util.Locale.US, "x %.3f  ·  y %.3f", item.x, item.y
            )
            paint.textSize = dp(10f)
            paint.typeface = Typeface.create("sans-serif-medium", Typeface.NORMAL)
            val chipWidth = paint.measureText(coordinateText) + dp(18f)
            val chipHeight = dp(25f)
            val markerX = preview.left + item.x * preview.width()
            val markerY = preview.top + item.y * preview.height()
            val minChipLeft = preview.left + dp(4f)
            val maxChipLeft = (preview.right - chipWidth - dp(4f)).coerceAtLeast(minChipLeft)
            val minChipTop = preview.top + dp(4f)
            val maxChipTop = (preview.bottom - chipHeight - dp(4f)).coerceAtLeast(minChipTop)
            val chipLeft = (markerX - chipWidth / 2f).coerceIn(minChipLeft, maxChipLeft)
            val chipTop = (markerY + dp(37f)).coerceIn(minChipTop, maxChipTop)
            val chip = RectF(chipLeft, chipTop, chipLeft + chipWidth, chipTop + chipHeight)
            paint.color = WayTouchDesign.ACCENT
            canvas.drawRoundRect(chip, dp(7f), dp(7f), paint)
            paint.color = 0xFF06201E.toInt()
            canvas.drawText(
                coordinateText, chip.left + dp(9f), chip.centerY() + dp(3.5f), paint
            )
        }
        canvas.restore()

        if (triggerPickerOpen) drawTriggerPicker(canvas)
    }

    private fun rebuildPreview() {
        if (basePreview.isEmpty) return
        val centerX = basePreview.centerX() + panX
        val centerY = basePreview.centerY() + panY
        val halfWidth = basePreview.width() * zoom / 2f
        val halfHeight = basePreview.height() * zoom / 2f
        preview = RectF(centerX - halfWidth, centerY - halfHeight,
            centerX + halfWidth, centerY + halfHeight)
        clampPan()
        val clampedCenterX = basePreview.centerX() + panX
        val clampedCenterY = basePreview.centerY() + panY
        preview.set(clampedCenterX - halfWidth, clampedCenterY - halfHeight,
            clampedCenterX + halfWidth, clampedCenterY + halfHeight)
    }

    private fun clampPan() {
        if (basePreview.isEmpty || mapViewport.isEmpty) return
        val halfOverflowX = max(0f, (basePreview.width() * zoom - mapViewport.width()) / 2f)
        val halfOverflowY = max(0f, (basePreview.height() * zoom - mapViewport.height()) / 2f)
        panX = panX.coerceIn(-halfOverflowX, halfOverflowX)
        panY = panY.coerceIn(-halfOverflowY, halfOverflowY)
    }

    private fun changeZoom(factor: Float) {
        val next = (zoom * factor).coerceIn(1f, 5f)
        if (next == zoom) return
        zoom = next
        if (zoom <= 1f) {
            panX = 0f
            panY = 0f
        }
        rebuildPreview()
        selectedName = context.getString(R.string.status_zoom, String.format(java.util.Locale.US, "%.2f", zoom))
        invalidate()
    }

    private fun resetZoom() {
        zoom = 1f
        panX = 0f
        panY = 0f
        rebuildPreview()
        selectedName = context.getString(R.string.status_zoom_reset)
        invalidate()
    }

    private fun toolbarIcon(action: String): String? = when (action) {
        "add_key" -> "⌨"
        "add_mouse" -> "◉"
        "bind" -> "↔"
        "remove" -> "×"
        "grid" -> "▦"
        "zoom_reset" -> "⌖"
        "rename" -> "✎"
        "presets" -> "▣"
        "save" -> "✓"
        "cancel" -> "×"
        "redo" -> "↪"
        "undo" -> "↶"
        "test" -> "▶"
        else -> null
    }

    private fun drawToolbarButton(canvas: Canvas, rect: RectF, action: String, label: String, color: Int) {
        paint.color = color
        canvas.drawRoundRect(rect, dp(9f), dp(9f), paint)
        val icon = toolbarIcon(action)
        if (icon == null || rect.height() < dp(34f)) {
            drawCentered(canvas, label, rect, Color.WHITE)
            return
        }
        paint.color = Color.WHITE
        paint.typeface = Typeface.create("sans-serif", Typeface.NORMAL)
        paint.textSize = dp(15f)
        canvas.drawText(
            icon,
            rect.centerX() - paint.measureText(icon) / 2f,
            rect.top + dp(17f),
            paint
        )
        paint.textSize = dp(8.5f)
        paint.typeface = Typeface.create("sans-serif-medium", Typeface.NORMAL)
        val caption = if (action == "test") context.getString(R.string.toolbar_test_game_short) else label
        val fitted = android.text.TextUtils.ellipsize(
            caption, android.text.TextPaint(paint), rect.width() - dp(4f),
            android.text.TextUtils.TruncateAt.END
        ).toString()
        canvas.drawText(
            fitted,
            rect.centerX() - paint.measureText(fitted) / 2f,
            rect.bottom - dp(3f),
            paint
        )
    }

    private fun drawTriggerPicker(canvas: Canvas) {
        canvas.drawColor(Color.argb(205, 2, 6, 12))
        val modalWidth = min(dp(720f), width - dp(24f)).coerceAtLeast(dp(280f))
        val modalHeight = min(dp(480f), height - dp(112f)).coerceAtLeast(dp(280f))
        val modal = RectF(
            (width - modalWidth) / 2f,
            (height - modalHeight) / 2f,
            (width + modalWidth) / 2f,
            (height + modalHeight) / 2f
        )
        paint.color = Color.rgb(17, 29, 43)
        canvas.drawRoundRect(modal, dp(20f), dp(20f), paint)
        paint.color = Color.rgb(76, 105, 130)
        paint.style = Paint.Style.STROKE
        paint.strokeWidth = dp(1f)
        canvas.drawRoundRect(modal, dp(20f), dp(20f), paint)
        paint.style = Paint.Style.FILL
        paint.color = Color.WHITE
        paint.textSize = dp(18f)
        paint.typeface = Typeface.create("sans-serif-medium", Typeface.NORMAL)
        canvas.drawText(context.getString(R.string.picker_title), modal.left + dp(22f), modal.top + dp(34f), paint)

        pickerCloseRect = RectF(modal.right - dp(108f), modal.top + dp(12f),
            modal.right - dp(16f), modal.top + dp(48f))
        pickerSearchRect = RectF(modal.left + dp(18f), modal.top + dp(12f),
            modal.left + dp(128f), modal.top + dp(48f))
        drawToolbarButton(canvas, pickerCloseRect, "picker_close", context.getString(R.string.picker_close), Color.rgb(73, 83, 98))
        drawToolbarButton(canvas, pickerSearchRect, "picker_search", context.getString(R.string.picker_search), Color.rgb(44, 104, 118))

        val columns = if (modal.width() < dp(500f)) 3 else 4
        val gap = dp(8f)
        val innerLeft = modal.left + dp(20f)
        val innerTop = modal.top + dp(70f)
        val cellWidth = (modal.width() - dp(40f) - gap * (columns - 1)) / columns
        val cellHeight = dp(42f)
        val pageCount = ((pickerOptions.size + pickerPageSize - 1) / pickerPageSize).coerceAtLeast(1)
        pickerPage = pickerPage.coerceIn(0, pageCount - 1)
        val pageOptions = pickerOptions.drop(pickerPage * pickerPageSize).take(pickerPageSize)
        pickerRects.clear()
        pageOptions.forEachIndexed { index, option ->
            val column = index % columns
            val row = index / columns
            val left = innerLeft + column * (cellWidth + gap)
            val top = innerTop + row * (cellHeight + gap)
            val rect = RectF(left, top, left + cellWidth, top + cellHeight)
            pickerRects += rect
            val taken = layout.buttons.withIndex().any {
                it.index != selected && it.value.source == option.source && it.value.code == option.code
            }
            val chosen = selected in layout.buttons.indices
                && layout.buttons[selected].source == option.source
                && layout.buttons[selected].code == option.code
            paint.color = when {
                taken -> Color.rgb(48, 54, 63)
                chosen -> Color.rgb(30, 112, 112)
                option.source == "key" -> Color.rgb(38, 77, 108)
                else -> Color.rgb(37, 104, 87)
            }
            canvas.drawRoundRect(rect, dp(10f), dp(10f), paint)
            drawCentered(
                canvas,
                if (taken) context.getString(R.string.picker_option_used, option.label) else option.label,
                rect,
                if (taken) Color.rgb(125, 134, 145) else Color.WHITE
            )
        }
        val navTop = modal.bottom - dp(48f)
        pickerPreviousRect = RectF(modal.left + dp(20f), navTop, modal.left + dp(110f), modal.bottom - dp(10f))
        pickerNextRect = RectF(modal.right - dp(110f), navTop, modal.right - dp(20f), modal.bottom - dp(10f))
        drawToolbarButton(
            canvas, pickerPreviousRect, "page_previous", "‹",
            if (pickerPage > 0) Color.rgb(49, 88, 122) else Color.rgb(48, 54, 63)
        )
        drawToolbarButton(
            canvas, pickerNextRect, "page_next", "›",
            if (pickerPage < pageCount - 1) Color.rgb(49, 88, 122) else Color.rgb(48, 54, 63)
        )
        paint.color = Color.rgb(190, 208, 222)
        paint.textSize = dp(12f)
        val pageLabel = context.getString(R.string.picker_page_label, pickerPage + 1, pageCount, pickerOptions.size)
        canvas.drawText(pageLabel, modal.centerX() - paint.measureText(pageLabel) / 2f, navTop + dp(25f), paint)
    }

    private fun triggerLabel(source: String, code: Int): String {
        val options = if (source == "key") keyOptions else mouseOptions
        return options.firstOrNull { it.code == code }?.label ?: code.toString()
    }

    private fun reservedKey(code: Int): Boolean =
        code in setOf(1, 29, 56, 59, 60, 61, 97, 100) ||
            code == layout.upKey || code == layout.leftKey ||
            code == layout.downKey || code == layout.rightKey

    private fun triggerTaken(option: TriggerOption, exceptIndex: Int = Int.MIN_VALUE): Boolean {
        if (option.source == "key" && reservedKey(option.code)) return true
        return layout.buttons.withIndex().any {
            it.index != exceptIndex && it.value.source == option.source && it.value.code == option.code
        }
    }

    private fun movementPresetIndex(): Int = when {
        layout.upKey == 17 && layout.leftKey == 30 && layout.downKey == 31 && layout.rightKey == 32 -> 0
        layout.upKey == 103 && layout.leftKey == 105 && layout.downKey == 108 && layout.rightKey == 106 -> 1
        layout.upKey == 72 && layout.leftKey == 75 && layout.downKey == 80 && layout.rightKey == 77 -> 2
        else -> -1
    }

    private fun movementPresetLabel(): String = when (movementPresetIndex()) {
        0 -> context.getString(R.string.movement_preset_wasd)
        1 -> context.getString(R.string.movement_preset_arrows)
        2 -> context.getString(R.string.movement_preset_numpad)
        else -> context.getString(R.string.movement_preset_custom)
    }

    private fun showPresetPicker() {
        val choices = arrayOf(
            context.getString(R.string.preset_fps),
            context.getString(R.string.preset_moba),
            context.getString(R.string.preset_custom_movement)
        )
        AlertDialog.Builder(hostContext)
            .setTitle(context.getString(R.string.preset_picker_title))
            .setItems(choices) { _, which ->
                when (which) {
                    0 -> confirmApplyGamePreset("FPS")
                    1 -> confirmApplyGamePreset("MOBA")
                    2 -> editMovementKeys()
                }
            }
            .setNegativeButton(context.getString(R.string.picker_close), null)
            .create()
            .also {
                it.window?.setType(WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY)
                it.show()
            }
    }

    private fun confirmApplyGamePreset(preset: String) {
        val title = if (preset == "FPS") context.getString(R.string.preset_applied_fps) else context.getString(R.string.preset_applied_moba)
        AlertDialog.Builder(hostContext)
            .setTitle(title)
            .setMessage(context.getString(R.string.preset_apply_confirm))
            .setNegativeButton(context.getString(R.string.dialog_dismiss), null)
            .setPositiveButton(context.getString(R.string.preset_apply)) { _, _ -> applyGamePreset(preset) }
            .create()
            .also {
                it.window?.setType(WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY)
                it.show()
            }
    }

    private fun applyGamePreset(preset: String) {
        pushUndo()
        layout.centerX = 0.16f
        layout.centerY = 0.78f
        layout.radius = 0.07f
        layout.upKey = 17
        layout.leftKey = 30
        layout.downKey = 31
        layout.rightKey = 32
        layout.buttons.clear()

        val controls = if (preset == "FPS") {
            listOf(
                EditorButton("jump", 0.86f, 0.80f, "key", 57),
                EditorButton("reload", 0.84f, 0.58f, "key", 19),
                EditorButton("fire", 0.94f, 0.42f, "mouse", 272),
                EditorButton("aim", 0.80f, 0.42f, "mouse", 273),
                EditorButton("crouch", 0.73f, 0.80f, "key", 46),
                EditorButton("sprint", 0.16f, 0.63f, "key", 42),
                EditorButton("interact", 0.74f, 0.62f, "key", 33)
            )
        } else {
            listOf(
                EditorButton("attack", 0.91f, 0.80f, "mouse", 272),
                EditorButton("skill_q", 0.78f, 0.68f, "key", 16),
                EditorButton("skill_e", 0.86f, 0.55f, "key", 18),
                EditorButton("skill_r", 0.94f, 0.62f, "key", 19),
                EditorButton("skill_d", 0.72f, 0.45f, "key", 33),
                EditorButton("skill_f", 0.82f, 0.42f, "key", 34),
                EditorButton("recall", 0.91f, 0.42f, "key", 48),
                EditorButton("item_z", 0.68f, 0.80f, "key", 44),
                EditorButton("item_x", 0.76f, 0.88f, "key", 45)
            )
        }
        layout.buttons.addAll(controls)
        selected = Int.MIN_VALUE
        selectedName = if (preset == "FPS") context.getString(R.string.preset_applied_fps) else context.getString(R.string.preset_applied_moba)
        invalidate()
        Toast.makeText(
            hostContext.applicationContext,
            context.getString(R.string.toast_preset_applied, preset),
            Toast.LENGTH_LONG
        ).show()
    }

    private fun editMovementKeys() {
        // Must match the server's reserved set: F1 capture, F2 camera Aim and
        // Ctrl/Alt/Esc emergency keys. F3 is available as a normal game binding.
        val reservedSystemKeys = setOf(1, 29, 56, 59, 60, 97, 100)
        val currentCodes = listOf(layout.upKey, layout.leftKey, layout.downKey, layout.rightKey)
        val actionCodes = layout.buttons.filter { it.source == "key" }.map { it.code }.toSet()
        val options = (
            keyOptions.filter { it.code !in reservedSystemKeys && it.code !in actionCodes } +
                currentCodes.map { code ->
                    keyOptions.firstOrNull { it.code == code } ?: TriggerOption("KEY_$code", "key", code)
                }
            ).distinctBy { it.code }
        val adapter = ArrayAdapter(
            hostContext,
            android.R.layout.simple_spinner_item,
            options.map { it.label }
        ).apply { setDropDownViewResource(android.R.layout.simple_spinner_dropdown_item) }
        val container = LinearLayout(hostContext).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(20f).toInt(), dp(8f).toInt(), dp(20f).toInt(), dp(8f).toInt())
        }
        val labels = listOf(
            context.getString(R.string.movement_key_up),
            context.getString(R.string.movement_key_left),
            context.getString(R.string.movement_key_down),
            context.getString(R.string.movement_key_right)
        )
        val spinners = currentCodes.mapIndexed { index, code ->
            val row = LinearLayout(hostContext).apply {
                orientation = LinearLayout.VERTICAL
                setPadding(0, dp(4f).toInt(), 0, dp(4f).toInt())
            }
            row.addView(TextView(hostContext).apply {
                text = labels[index]
                textSize = 13f
            })
            val spinner = Spinner(hostContext).apply {
                this.adapter = adapter
                setSelection(options.indexOfFirst { it.code == code }.coerceAtLeast(0))
            }
            row.addView(spinner)
            container.addView(row)
            spinner
        }
        AlertDialog.Builder(hostContext)
            .setTitle(context.getString(R.string.movement_keys_title))
            .setView(container)
            .setNegativeButton(context.getString(R.string.dialog_dismiss), null)
            .setPositiveButton(context.getString(R.string.dialog_apply)) { _, _ ->
                val codes = spinners.map { options[it.selectedItemPosition].code }
                val duplicate = codes.toSet().size != 4
                val conflict = layout.buttons.any { it.source == "key" && it.code in codes }
                if (duplicate || conflict) {
                    Toast.makeText(
                        hostContext.applicationContext,
                        context.getString(R.string.toast_movement_keys_invalid),
                        Toast.LENGTH_LONG
                    ).show()
                } else {
                    pushUndo()
                    layout.upKey = codes[0]
                    layout.leftKey = codes[1]
                    layout.downKey = codes[2]
                    layout.rightKey = codes[3]
                    selectedName = context.getString(R.string.movement_preset_custom)
                    invalidate()
                }
            }
            .create()
            .also {
                it.window?.setType(WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY)
                it.show()
            }
    }

    private fun cycleMovementPreset() {
        val presets = listOf(
            intArrayOf(17, 30, 31, 32),
            intArrayOf(103, 105, 108, 106),
            intArrayOf(72, 75, 80, 77)
        )
        val next = (movementPresetIndex() + 1) % presets.size
        val codes = presets[next]
        if (layout.buttons.any { it.source == "key" && it.code in codes }) {
            Toast.makeText(
                hostContext.applicationContext,
                context.getString(R.string.toast_movement_key_taken),
                Toast.LENGTH_LONG
            ).show()
            return
        }
        pushUndo()
        layout.upKey = codes[0]
        layout.leftKey = codes[1]
        layout.downKey = codes[2]
        layout.rightKey = codes[3]
        selectedName = movementPresetLabel()
        invalidate()
    }

    private fun addControl(source: String) {
        val options = if (source == "key") keyOptions else mouseOptions
        val option = options.firstOrNull { !triggerTaken(it) }
        if (option == null) {
            Toast.makeText(hostContext.applicationContext, context.getString(R.string.toast_no_free_trigger), Toast.LENGTH_LONG).show()
            return
        }
        var suffix = layout.buttons.size + 1
        while (layout.buttons.any { it.name == "action_$suffix" }) suffix++
        pushUndo()
        val index = layout.buttons.size
        val x = (0.66f + (index % 3) * 0.13f).coerceIn(0.08f, 0.94f)
        val y = (0.55f + (index / 3) * 0.14f).coerceIn(0.08f, 0.94f)
        layout.buttons += EditorButton("action_$suffix", x, y, option.source, option.code)
        selected = layout.buttons.lastIndex
        selectedName = layout.buttons[selected].name
        invalidate()
        Toast.makeText(
            hostContext.applicationContext,
            context.getString(R.string.toast_control_added, option.label),
            Toast.LENGTH_SHORT
        ).show()
    }

    private fun removeSelectedControl() {
        if (selected !in layout.buttons.indices) {
            Toast.makeText(hostContext.applicationContext, context.getString(R.string.toast_select_button_first), Toast.LENGTH_SHORT).show()
            return
        }
        pushUndo()
        val removed = layout.buttons.removeAt(selected)
        selected = Int.MIN_VALUE
        selectedName = "—"
        invalidate()
        Toast.makeText(hostContext.applicationContext, context.getString(R.string.toast_control_removed, removed.name), Toast.LENGTH_SHORT).show()
    }

    private fun openTriggerPicker() {
        if (selected !in layout.buttons.indices) {
            Toast.makeText(hostContext.applicationContext, context.getString(R.string.toast_select_marker_first), Toast.LENGTH_SHORT).show()
            return
        }
        pickerAllOptions = (keyOptions + mouseOptions).filter { !triggerTaken(it, selected) }
        pickerOptions = pickerAllOptions
        pickerPage = 0
        triggerPickerOpen = true
        invalidate()
    }

    private fun searchTriggerOptions() {
        val query = EditText(hostContext).apply {
            setSingleLine(true)
            hint = context.getString(R.string.search_hint)
            setPadding(dp(16f).toInt(), dp(8f).toInt(), dp(16f).toInt(), dp(8f).toInt())
        }
        AlertDialog.Builder(hostContext)
            .setTitle(context.getString(R.string.search_dialog_title))
            .setView(query)
            .setNegativeButton(context.getString(R.string.picker_close), null)
            .setNeutralButton(context.getString(R.string.search_clear)) { _, _ ->
                pickerOptions = pickerAllOptions
                pickerPage = 0
                invalidate()
            }
            .setPositiveButton(context.getString(R.string.picker_search)) { _, _ ->
                val term = query.text.toString().trim()
                pickerOptions = if (term.isEmpty()) {
                    pickerAllOptions
                } else {
                    pickerAllOptions.filter {
                        it.label.contains(term, ignoreCase = true) ||
                            it.code.toString() == term
                    }
                }
                pickerPage = 0
                invalidate()
            }
            .create()
            .also {
                it.window?.setType(WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY)
                it.show()
            }
    }

    private fun chooseTrigger(index: Int) {
        if (selected !in layout.buttons.indices || index !in pickerOptions.indices) return
        val option = pickerOptions[index]
        if (triggerTaken(option, selected)) {
            Toast.makeText(hostContext.applicationContext, context.getString(R.string.toast_trigger_taken), Toast.LENGTH_SHORT).show()
            return
        }
        val button = layout.buttons[selected]
        pushUndo()
        button.source = option.source
        button.code = option.code
        selectedName = button.name
        triggerPickerOpen = false
        invalidate()
        Toast.makeText(
            hostContext.applicationContext,
            context.getString(R.string.toast_binding_set, button.name, option.label),
            Toast.LENGTH_SHORT
        ).show()
    }

    private fun drawMarker(canvas: Canvas, x: Float, y: Float, radius: Float,
                           label: String, color: Int, active: Boolean) {
        if (active) {
            paint.style = Paint.Style.STROKE
            paint.strokeWidth = dp(1.8f)
            paint.pathEffect = selectionRingPathEffect
            paint.color = Color.WHITE
            canvas.drawCircle(x, y, radius + dp(8f), paint)
            paint.pathEffect = null
            paint.style = Paint.Style.FILL
        }
        paint.color = color
        canvas.drawCircle(x, y, radius, paint)
        paint.color = Color.WHITE
        paint.textSize = dp(9f)
        paint.typeface = Typeface.create("sans-serif-medium", Typeface.NORMAL)
        canvas.drawText(label, x - paint.measureText(label) / 2f, y + dp(3f), paint)
    }

    private fun drawCentered(canvas: Canvas, text: String, rect: RectF, color: Int) {
        paint.color = color
        paint.textSize = dp(13f)
        paint.typeface = Typeface.create("sans-serif-medium", Typeface.NORMAL)
        canvas.drawText(text, rect.centerX() - paint.measureText(text) / 2f,
            rect.centerY() + dp(5f), paint)
    }

    override fun onInitializeAccessibilityNodeInfo(info: AccessibilityNodeInfo) {
        super.onInitializeAccessibilityNodeInfo(info)
        info.className = "com.waytouch.editor.LayoutEditorView"
        info.contentDescription = if (selected == Int.MIN_VALUE) {
            context.getString(R.string.a11y_editor_hint)
        } else {
            context.getString(R.string.a11y_selected_control, selectedName)
        }
        info.isClickable = true
        info.addAction(AccessibilityNodeInfo.AccessibilityAction(ACTION_ADD_KEY, context.getString(R.string.a11y_add_key)))
        info.addAction(AccessibilityNodeInfo.AccessibilityAction(ACTION_ADD_MOUSE, context.getString(R.string.a11y_add_mouse)))
        info.addAction(AccessibilityNodeInfo.AccessibilityAction(ACTION_EDIT_BINDING, context.getString(R.string.a11y_edit_binding)))
        info.addAction(AccessibilityNodeInfo.AccessibilityAction(ACTION_RENAME, context.getString(R.string.a11y_rename)))
        info.addAction(AccessibilityNodeInfo.AccessibilityAction(ACTION_DELETE, context.getString(R.string.a11y_delete)))
        info.addAction(AccessibilityNodeInfo.AccessibilityAction(ACTION_SELECT_NEXT, context.getString(R.string.a11y_select_next)))
        info.addAction(AccessibilityNodeInfo.AccessibilityAction(ACTION_MOVE_LEFT, context.getString(R.string.a11y_move_left)))
        info.addAction(AccessibilityNodeInfo.AccessibilityAction(ACTION_MOVE_RIGHT, context.getString(R.string.a11y_move_right)))
        info.addAction(AccessibilityNodeInfo.AccessibilityAction(ACTION_MOVE_UP, context.getString(R.string.a11y_move_up)))
        info.addAction(AccessibilityNodeInfo.AccessibilityAction(ACTION_MOVE_DOWN, context.getString(R.string.a11y_move_down)))
        info.addAction(AccessibilityNodeInfo.AccessibilityAction(ACTION_UNDO, context.getString(R.string.toolbar_undo)))
        info.addAction(AccessibilityNodeInfo.AccessibilityAction(ACTION_REDO, context.getString(R.string.toolbar_redo)))
        info.addAction(AccessibilityNodeInfo.AccessibilityAction(ACTION_ZOOM_IN, context.getString(R.string.a11y_zoom_in)))
        info.addAction(AccessibilityNodeInfo.AccessibilityAction(ACTION_ZOOM_OUT, context.getString(R.string.a11y_zoom_out)))
        info.addAction(AccessibilityNodeInfo.AccessibilityAction(ACTION_SAVE, context.getString(R.string.a11y_save)))
        info.addAction(AccessibilityNodeInfo.AccessibilityAction(ACTION_CANCEL, context.getString(R.string.a11y_close)))
        info.addAction(AccessibilityNodeInfo.AccessibilityAction(ACTION_TEST, context.getString(R.string.a11y_test)))
    }

    override fun performAccessibilityAction(action: Int, arguments: Bundle?): Boolean {
        when (action) {
            ACTION_ADD_KEY -> addControl("key")
            ACTION_ADD_MOUSE -> addControl("mouse")
            ACTION_EDIT_BINDING -> {
                if (selected in layout.buttons.indices) openTriggerPicker() else return false
            }
            ACTION_RENAME -> {
                if (selected in layout.buttons.indices) renameSelectedControl() else return false
            }
            ACTION_DELETE -> {
                if (selected in layout.buttons.indices) removeSelectedControl() else return false
            }
            ACTION_SELECT_NEXT -> selectNextControlForAccessibility()
            ACTION_MOVE_LEFT -> nudgeSelected(-1, 0)
            ACTION_MOVE_RIGHT -> nudgeSelected(1, 0)
            ACTION_MOVE_UP -> nudgeSelected(0, -1)
            ACTION_MOVE_DOWN -> nudgeSelected(0, 1)
            ACTION_UNDO -> undoLastChange()
            ACTION_REDO -> redoLastChange()
            ACTION_ZOOM_IN -> changeZoom(1.25f)
            ACTION_ZOOM_OUT -> changeZoom(0.8f)
            ACTION_SAVE -> callbacks.finishEditor(true, layout.toJson())
            ACTION_CANCEL -> confirmCancel()
            ACTION_TEST -> callbacks.testEditorInGame()
            else -> return super.performAccessibilityAction(action, arguments)
        }
        sendAccessibilityEvent(android.view.accessibility.AccessibilityEvent.TYPE_VIEW_SELECTED)
        invalidate()
        return true
    }

    private fun selectNextControlForAccessibility() {
        selected = when {
            selected == Int.MIN_VALUE -> -1
            selected == -1 -> -2
            selected == -2 && layout.buttons.isNotEmpty() -> 0
            selected in layout.buttons.indices && selected + 1 < layout.buttons.size -> selected + 1
            else -> Int.MIN_VALUE
        }
        selectedName = when (selected) {
            -1 -> context.getString(R.string.summary_joystick_center)
            -2 -> context.getString(R.string.summary_joystick_radius)
            in layout.buttons.indices -> layout.buttons[selected].name
            else -> context.getString(R.string.summary_no_selection)
        }
    }

    override fun onTouchEvent(event: MotionEvent): Boolean {
        if (inputFrozen) {
            // A save is in flight and the snapshot is already taken; consume
            // the gesture so it cannot mutate the layout afterwards.
            dragging = false
            panning = false
            return true
        }
        scaleDetector.onTouchEvent(event)
        when (event.actionMasked) {
            MotionEvent.ACTION_DOWN -> {
                twoFingerPanning = false
                Log.i(TAG, "Touch down x=" + event.x + " y=" + event.y + " view=" + width + "x" + height)
                if (triggerPickerOpen) {
                    if (pickerSearchRect.contains(event.x, event.y)) {
                        searchTriggerOptions()
                        return true
                    }
                    if (pickerPreviousRect.contains(event.x, event.y)) {
                        pickerPage = (pickerPage - 1).coerceAtLeast(0)
                        invalidate()
                        return true
                    }
                    if (pickerNextRect.contains(event.x, event.y)) {
                        val pages = (pickerOptions.size + pickerPageSize - 1) / pickerPageSize
                        pickerPage = (pickerPage + 1).coerceAtMost((pages - 1).coerceAtLeast(0))
                        invalidate()
                        return true
                    }
                    if (pickerCloseRect.contains(event.x, event.y)) {
                        triggerPickerOpen = false
                        invalidate()
                        return true
                    }
                    val optionIndex = pickerRects.indexOfFirst { it.contains(event.x, event.y) }
                    if (optionIndex >= 0) chooseTrigger(pickerPage * pickerPageSize + optionIndex)
                    return true
                }
                val markerHit = findNearest(event.x, event.y, dp(34f))
                if (markerHit != Int.MIN_VALUE) {
                    selected = markerHit
                    performHapticFeedback(HapticFeedbackConstants.VIRTUAL_KEY)
                    dragHapticSent = false
                    wasSnapped = false
                    snapGuideX = null
                    snapGuideY = null
                    selectedName = when (selected) {
                        -1 -> context.getString(R.string.summary_joystick_center)
                        -2 -> context.getString(R.string.summary_joystick_radius)
                        in layout.buttons.indices -> (
                            layout.buttons[selected].name + " · " +
                                triggerLabel(layout.buttons[selected].source, layout.buttons[selected].code)
                            )
                        else -> "—"
                    }
                    panning = false
                    lastPanX = event.x
                    lastPanY = event.y
                    dragging = true
                    pushUndo()
                    invalidate()
                    return true
                }
                if (addKeyRect.contains(event.x, event.y)) {
                    addControl("key")
                    return true
                }
                if (addMouseRect.contains(event.x, event.y)) {
                    addControl("mouse")
                    return true
                }
                if (editRect.contains(event.x, event.y)) {
                    openTriggerPicker()
                    return true
                }
                if (removeRect.contains(event.x, event.y)) {
                    removeSelectedControl()
                    return true
                }
                if (renameRect.contains(event.x, event.y)) {
                    renameSelectedControl()
                    return true
                }
                if (undoRect.contains(event.x, event.y)) {
                    undoLastChange()
                    return true
                }
                if (redoRect.contains(event.x, event.y)) {
                    redoLastChange()
                    return true
                }
                if (testRect.contains(event.x, event.y)) {
                    callbacks.testEditorInGame()
                    return true
                }
                if (selectionBindingRect.contains(event.x, event.y) && selected in layout.buttons.indices) {
                    openTriggerPicker()
                    return true
                }
                if (selectionRenameRect.contains(event.x, event.y) && selected in layout.buttons.indices) {
                    renameSelectedControl()
                    return true
                }
                if (selectionRemoveRect.contains(event.x, event.y) && selected in layout.buttons.indices) {
                    removeSelectedControl()
                    return true
                }
                if (nudgeStepRect.contains(event.x, event.y)) {
                    nudgeStepIndex = (nudgeStepIndex + 1) % nudgeSteps.size
                    performHapticFeedback(HapticFeedbackConstants.CLOCK_TICK)
                    invalidate()
                    return true
                }
                if (moveRect.contains(event.x, event.y)) {
                    cycleMovementPreset()
                    return true
                }
                if (movementKeysRect.contains(event.x, event.y)) {
                    showPresetPicker()
                    return true
                }
                if (zoomInRect.contains(event.x, event.y)) {
                    changeZoom(1.25f)
                    return true
                }
                if (zoomOutRect.contains(event.x, event.y)) {
                    changeZoom(0.8f)
                    return true
                }
                if (zoomResetRect.contains(event.x, event.y)) {
                    resetZoom()
                    return true
                }
                if (gridRect.contains(event.x, event.y)) {
                    gridEnabled = !gridEnabled
                    Toast.makeText(
                        hostContext.applicationContext,
                        if (gridEnabled) context.getString(R.string.toast_grid_enabled) else context.getString(R.string.toast_grid_disabled),
                        Toast.LENGTH_SHORT
                    ).show()
                    invalidate()
                    return true
                }
                if (nudgeLeftRect.contains(event.x, event.y)) { nudgeSelected(-1, 0); return true }
                if (nudgeRightRect.contains(event.x, event.y)) { nudgeSelected(1, 0); return true }
                if (nudgeUpRect.contains(event.x, event.y)) { nudgeSelected(0, -1); return true }
                if (nudgeDownRect.contains(event.x, event.y)) { nudgeSelected(0, 1); return true }
                if (saveRect.contains(event.x, event.y)) {
                    Log.i(TAG, "Save control tapped")
                    callbacks.finishEditor(true, layout.toJson())
                    return true
                }
                if (cancelRect.contains(event.x, event.y)) {
                    confirmCancel()
                    return true
                }
                selected = findNearest(event.x, event.y)
                if (selected != Int.MIN_VALUE) {
                    performHapticFeedback(HapticFeedbackConstants.VIRTUAL_KEY)
                }
                dragHapticSent = false
                wasSnapped = false
                snapGuideX = null
                snapGuideY = null
                Log.i(TAG, "Selected marker=" + selected)
                selectedName = when (selected) {
                    -1 -> context.getString(R.string.summary_joystick_center)
                    -2 -> context.getString(R.string.summary_joystick_radius)
                    in layout.buttons.indices -> (
                        layout.buttons[selected].name + " · " +
                            triggerLabel(layout.buttons[selected].source, layout.buttons[selected].code)
                        )
                    else -> "—"
                }
                panning = selected == Int.MIN_VALUE && zoom > 1f && mapViewport.contains(event.x, event.y)
                lastPanX = event.x
                lastPanY = event.y
                dragging = selected != Int.MIN_VALUE
                if (dragging) pushUndo()
                if (panning) selectedName = context.getString(R.string.status_map_panning, String.format(java.util.Locale.US, "%.2f", zoom))
                // Do not jump the selected marker to the finger-down point.
                // Position only changes after an actual drag or a nudge.
                invalidate()
                return true
            }
            MotionEvent.ACTION_POINTER_DOWN -> {
                if (!triggerPickerOpen && event.pointerCount >= 2) {
                    twoFingerPanning = true
                    panning = false
                    dragging = false
                    twoFingerFocusX = (event.getX(0) + event.getX(1)) / 2f
                    twoFingerFocusY = (event.getY(0) + event.getY(1)) / 2f
                    return true
                }
            }
            MotionEvent.ACTION_MOVE -> {
                if (twoFingerPanning && event.pointerCount >= 2) {
                    val focusX = (event.getX(0) + event.getX(1)) / 2f
                    val focusY = (event.getY(0) + event.getY(1)) / 2f
                    if (zoom > 1f && mapViewport.contains(focusX, focusY)) {
                        panX += focusX - twoFingerFocusX
                        panY += focusY - twoFingerFocusY
                        rebuildPreview()
                    }
                    twoFingerFocusX = focusX
                    twoFingerFocusY = focusY
                    invalidate()
                    return true
                }
                if (panning) {
                    panX += event.x - lastPanX
                    panY += event.y - lastPanY
                    lastPanX = event.x
                    lastPanY = event.y
                    rebuildPreview()
                    invalidate()
                } else if (dragging) {
                    if (!dragHapticSent) {
                        performHapticFeedback(HapticFeedbackConstants.LONG_PRESS)
                        dragHapticSent = true
                    }
                    updatePosition(event.x, event.y)
                    invalidate()
                }
                return true
            }
            MotionEvent.ACTION_POINTER_UP -> {
                if (event.pointerCount <= 2) twoFingerPanning = false
                return true
            }
            MotionEvent.ACTION_UP, MotionEvent.ACTION_CANCEL -> {
                Log.i(TAG, "Touch end action=" + event.actionMasked + " marker=" + selected)
                dragging = false
                panning = false
                twoFingerPanning = false
                dragHapticSent = false
                wasSnapped = false
                snapGuideX = null
                snapGuideY = null
                invalidate()
                return true
            }
        }
        return true
    }

    private fun findNearest(x: Float, y: Float, hitRadius: Float = dp(68f)): Int {
        var best = Int.MIN_VALUE
        var bestDistance = hitRadius
        val points = mutableListOf<Pair<Int, Pair<Float, Float>>>()
        val centerX = preview.left + layout.centerX * preview.width()
        val centerY = preview.top + layout.centerY * preview.height()
        points += Pair(-1, Pair(centerX, centerY))
        val displayedRadius = max(dp(28f), layout.radius * min(preview.width(), preview.height()))
        points += Pair(-2, Pair(centerX + displayedRadius, centerY))
        layout.buttons.forEachIndexed { index, item ->
            points += Pair(index, Pair(
                preview.left + item.x * preview.width(),
                preview.top + item.y * preview.height()
            ))
        }
        for ((id, point) in points) {
            val dx = x - point.first
            val dy = y - point.second
            val distance = sqrt(dx * dx + dy * dy)
            if (distance < bestDistance) {
                best = id
                bestDistance = distance
            }
        }
        return best
    }

    private fun updatePosition(x: Float, y: Float) {
        if (!dragging || preview.width() <= 0f || preview.height() <= 0f) return
        var nx = ((x - preview.left) / preview.width()).coerceIn(0f, 1f)
        var ny = ((y - preview.top) / preview.height()).coerceIn(0f, 1f)
        if (gridEnabled) {
            nx = (round(nx / 0.005f) * 0.005f).coerceIn(0f, 1f)
            ny = (round(ny / 0.005f) * 0.005f).coerceIn(0f, 1f)
        }

        snapGuideX = null
        snapGuideY = null
        if (selected == -1 || selected in layout.buttons.indices) {
            val xAnchors = mutableListOf<Float>()
            val yAnchors = mutableListOf<Float>()
            if (selected != -1) {
                xAnchors += layout.centerX
                yAnchors += layout.centerY
            }
            layout.buttons.forEachIndexed { index, button ->
                if (index != selected) {
                    xAnchors += button.x
                    yAnchors += button.y
                }
            }
            snapGuideX = xAnchors.minByOrNull { abs(it - nx) }
                ?.takeIf { abs(it - nx) <= 0.008f }
            snapGuideY = yAnchors.minByOrNull { abs(it - ny) }
                ?.takeIf { abs(it - ny) <= 0.008f }
            snapGuideX?.let { nx = it }
            snapGuideY?.let { ny = it }
            val nowSnapped = snapGuideX != null || snapGuideY != null
            if (nowSnapped && !wasSnapped) {
                performHapticFeedback(HapticFeedbackConstants.CLOCK_TICK)
            }
            wasSnapped = nowSnapped
        } else {
            wasSnapped = false
        }

        when {
            selected == -1 -> {
                layout.centerX = nx
                layout.centerY = ny
                selectedName = context.getString(R.string.status_center_xy, String.format(java.util.Locale.US, "%.3f", nx), String.format(java.util.Locale.US, "%.3f", ny))
            }
            selected == -2 -> {
                val centerX = preview.left + layout.centerX * preview.width()
                val centerY = preview.top + layout.centerY * preview.height()
                val dx = x - centerX
                val dy = y - centerY
                val minDimension = min(preview.width(), preview.height()).coerceAtLeast(1f)
                layout.radius = (sqrt(dx * dx + dy * dy) / minDimension).coerceIn(0.01f, 0.5f)
                selectedName = context.getString(R.string.status_radius, String.format(java.util.Locale.US, "%.3f", layout.radius))
            }
            selected in layout.buttons.indices -> {
                layout.buttons[selected].x = nx
                layout.buttons[selected].y = ny
                val button = layout.buttons[selected]
                selectedName = context.getString(R.string.status_button_xy, button.name, String.format(java.util.Locale.US, "%.3f", nx), String.format(java.util.Locale.US, "%.3f", ny))
            }
        }
    }

    private fun nudgeSelected(dx: Int, dy: Int) {
        val step = nudgeSteps[nudgeStepIndex]
        if (selected !in layout.buttons.indices && selected != -1 && selected != -2) {
            Toast.makeText(hostContext.applicationContext, context.getString(R.string.toast_select_control_first), Toast.LENGTH_SHORT).show()
            return
        }
        pushUndo()
        when {
            selected == -1 -> {
                layout.centerX = (layout.centerX + dx * step).coerceIn(0f, 1f)
                layout.centerY = (layout.centerY + dy * step).coerceIn(0f, 1f)
                selectedName = context.getString(R.string.status_center_xy, String.format(java.util.Locale.US, "%.3f", layout.centerX), String.format(java.util.Locale.US, "%.3f", layout.centerY))
            }
            selected == -2 -> {
                val delta = when {
                    dx < 0 || dy < 0 -> -step
                    dx > 0 || dy > 0 -> step
                    else -> 0f
                }
                layout.radius = (layout.radius + delta).coerceIn(0.01f, 0.5f)
                selectedName = context.getString(R.string.status_radius, String.format(java.util.Locale.US, "%.3f", layout.radius))
            }
            selected in layout.buttons.indices -> {
                val button = layout.buttons[selected]
                button.x = (button.x + dx * step).coerceIn(0f, 1f)
                button.y = (button.y + dy * step).coerceIn(0f, 1f)
                selectedName = context.getString(R.string.status_button_xy, button.name, String.format(java.util.Locale.US, "%.3f", button.x), String.format(java.util.Locale.US, "%.3f", button.y))
            }
            else -> Toast.makeText(hostContext.applicationContext, context.getString(R.string.toast_select_control_first), Toast.LENGTH_SHORT).show()
        }
        invalidate()
    }
    private companion object {
        const val ACTION_ADD_KEY = 0x01021001
        const val ACTION_ADD_MOUSE = 0x01021002
        const val ACTION_EDIT_BINDING = 0x01021003
        const val ACTION_RENAME = 0x01021004
        const val ACTION_DELETE = 0x01021005
        const val ACTION_SELECT_NEXT = 0x01021006
        const val ACTION_MOVE_LEFT = 0x01021007
        const val ACTION_MOVE_RIGHT = 0x01021008
        const val ACTION_MOVE_UP = 0x01021009
        const val ACTION_MOVE_DOWN = 0x0102100A
        const val ACTION_UNDO = 0x0102100B
        const val ACTION_REDO = 0x0102100C
        const val ACTION_ZOOM_IN = 0x0102100D
        const val ACTION_ZOOM_OUT = 0x0102100E
        const val ACTION_SAVE = 0x0102100F
        const val ACTION_CANCEL = 0x01021010
        const val ACTION_TEST = 0x01021011
    }

}
