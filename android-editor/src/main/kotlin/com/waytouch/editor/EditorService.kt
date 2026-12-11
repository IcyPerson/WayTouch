package com.waytouch.editor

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

private val CURSOR_FIELD_SEPARATOR = Regex("\\s+")
private val CURSOR_STYLES = setOf("crosshair", "pointer", "dot")

class EditorService : Service(), LayoutEditorCallbacks {
    private var layoutRevision: Long = 0L
    private var windowManager: WindowManager? = null
    private var editorView: LayoutEditorView? = null
    private var overlayAttached = false
    @Volatile private var saveInProgress = false
    @Volatile private var loadingLayout = false
    @Volatile private var editorRequestGeneration = 0L
    @Volatile private var testingGame = false
    private var testRestoreRunnable: Runnable? = null
    private var notificationManager: NotificationManager? = null
    private var cursorView: CursorOverlayView? = null
    private var cursorWindowParams: WindowManager.LayoutParams? = null
    @Volatile private var cursorServerRunning = false
    @Volatile private var cursorServerStarting = false
    @Volatile private var cursorServerSocket: java.net.ServerSocket? = null
    @Volatile private var cursorClientSocket: java.net.Socket? = null
    @Volatile private var cursorExecutor: ThreadPoolExecutor? = null
    private val cursorClientActive = AtomicBoolean(false)
    private val cursorConnectionSlots = Semaphore(4)
    private val cursorClients = ConcurrentHashMap.newKeySet<Socket>()
    @Volatile private var serviceDestroyed = false
    @Volatile private var ipcToken: String? = null

    override fun onCreate() {
        super.onCreate()
        ipcToken = getSharedPreferences(IPC_PREFS, MODE_PRIVATE).getString(IPC_TOKEN_KEY, null)
        windowManager = getSystemService(WINDOW_SERVICE) as WindowManager
        notificationManager = getSystemService(NotificationManager::class.java)
        startCursorServer()
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            notificationManager?.createNotificationChannel(NotificationChannel(
                CHANNEL_ID, getString(R.string.notification_channel_name), NotificationManager.IMPORTANCE_LOW
            ).apply {
                description = getString(R.string.notification_channel_description)
                setShowBadge(false)
            })
        }
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        intent?.getStringExtra(EXTRA_IPC_TOKEN)?.let { supplied ->
            if (supplied.length == 64 && supplied.all { it in '0'..'9' || it.lowercaseChar() in 'a'..'f' }) {
                ipcToken = supplied.lowercase()
                // The in-memory token is already authoritative for this process.
                // apply() persists it asynchronously without blocking the service main thread.
                getSharedPreferences(IPC_PREFS, MODE_PRIVATE).edit()
                    .putString(IPC_TOKEN_KEY, ipcToken).apply()
                Log.i(TAG, "WayTouch IPC session token accepted")
            } else {
                Log.w(TAG, "Ignoring malformed WayTouch IPC session token")
            }
        }
        startForeground(NOTIFICATION_ID, buildNotification())
        when (intent?.action) {
            ACTION_OPEN -> showEditor()
            ACTION_CLOSE -> hideEditor()
            ACTION_STOP -> {
                hideEditor(updateNotification = false)
                stopForeground(STOP_FOREGROUND_REMOVE)
                stopSelf()
            }
        }
        return START_STICKY
    }

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onTrimMemory(level: Int) {
        super.onTrimMemory(level)
        Log.w(TAG, "Android memory trim callback level=$level")
        if (level == ComponentCallbacks2.TRIM_MEMORY_RUNNING_LOW ||
            level == ComponentCallbacks2.TRIM_MEMORY_RUNNING_CRITICAL
        ) {
            // The custom cursor is transient. Drop its graphics window first;
            // the next cursor SHOW recreates it without restarting the service.
            mainHandler.post {
                if (!serviceDestroyed) removeCursorImmediately()
            }
        }
    }

    override fun onLowMemory() {
        super.onLowMemory()
        Log.e(TAG, "Android low-memory callback received; releasing cursor surface")
        mainHandler.post {
            if (!serviceDestroyed) removeCursorImmediately()
        }
    }

    override fun onDestroy() {
        serviceDestroyed = true
        cursorServerRunning = false
        pendingCursorShow.set(null)
        try { cursorClientSocket?.close() } catch (_: Exception) {}
        cursorClientSocket = null
        cursorClients.forEach { client -> try { client.close() } catch (_: Exception) {} }
        cursorClients.clear()
        cursorExecutor?.shutdownNow()
        cursorExecutor = null
        hideEditor(updateNotification = false)
        try { cursorServerSocket?.close() } catch (_: Exception) {}
        cursorServerSocket = null
        removeCursorImmediately()
        super.onDestroy()
    }

    private fun startCursorServer() {
        if (cursorServerRunning || cursorServerStarting || serviceDestroyed) return
        cursorServerStarting = true
        Thread({
            var executor: ThreadPoolExecutor? = null
            try {
                java.net.ServerSocket(
                    CURSOR_PORT, 4, java.net.InetAddress.getByName("127.0.0.1")
                ).use { server ->
                    cursorServerSocket = server
                    cursorServerRunning = true
                    cursorServerStarting = false
                    val workerPool = ThreadPoolExecutor(
                        4, 4, 0L, TimeUnit.MILLISECONDS,
                        ArrayBlockingQueue(4),
                        { task -> Thread(task, "waytouch-cursor-client").apply { isDaemon = true } },
                        ThreadPoolExecutor.AbortPolicy()
                    )
                    executor = workerPool
                    cursorExecutor = workerPool
                    Log.i(TAG, "Custom cursor control channel ready on 127.0.0.1:$CURSOR_PORT")
                    while (cursorServerRunning && !serviceDestroyed) {
                        val client = try {
                            server.accept()
                        } catch (closed: Exception) {
                            if (cursorServerRunning && !serviceDestroyed) {
                                Log.w(TAG, "Cursor accept failed", closed)
                            }
                            break
                        }
                        client.tcpNoDelay = true
                        if (!cursorConnectionSlots.tryAcquire()) {
                            client.close()
                            continue
                        }
                        cursorClients.add(client)
                        try {
                            workerPool.execute { serveCursorClient(client) }
                        } catch (_: RejectedExecutionException) {
                            cursorClients.remove(client)
                            cursorConnectionSlots.release()
                            try { client.close() } catch (_: Exception) {}
                        }
                    }
                }
            } catch (failure: Exception) {
                if (cursorServerRunning && !serviceDestroyed) {
                    Log.e(TAG, "Custom cursor server failed", failure)
                }
            } finally {
                cursorServerRunning = false
                cursorServerStarting = false
                cursorServerSocket = null
                cursorClientSocket = null
                cursorClients.forEach { client -> try { client.close() } catch (_: Exception) {} }
                cursorClients.clear()
                executor?.shutdownNow()
                cursorExecutor = null
                if (!serviceDestroyed) {
                    mainHandler.postDelayed({
                        if (!serviceDestroyed && !cursorServerRunning) startCursorServer()
                    }, 1000)
                }
            }
        }, "waytouch-cursor-control").apply {
            isDaemon = true
            start()
        }
    }

    private fun enqueueCursorShow(line: String): Boolean {
        pendingCursorShow.set(line)
        if (cursorShowDrainScheduled.compareAndSet(false, true)) {
            if (!mainHandler.post { drainCursorShows() }) {
                cursorShowDrainScheduled.set(false)
                return false
            }
        }
        return true
    }

    private fun drainCursorShows() {
        while (!serviceDestroyed && cursorServerRunning) {
            val line = pendingCursorShow.getAndSet(null) ?: break
            try {
                if (!handleCursorCommand(line)) {
                    Log.w(TAG, "Coalesced cursor position was rejected")
                }
            } catch (failure: Exception) {
                Log.e(TAG, "Coalesced cursor position failed", failure)
            }
        }
        cursorShowDrainScheduled.set(false)
        // Close the race where a SHOW arrived after the final getAndSet(null)
        // but before the scheduled flag was cleared.
        if (pendingCursorShow.get() != null &&
            cursorShowDrainScheduled.compareAndSet(false, true)
        ) {
            if (!mainHandler.post { drainCursorShows() }) {
                cursorShowDrainScheduled.set(false)
            }
        }
    }

    private fun serveCursorClient(client: Socket) {
        var authenticated = false
        var ownsCursor = false
        try {
            client.use { socket ->
                // Authenticate first, but do not reserve the exclusive cursor stream
                // until the first command proves this is a controller, not a PING probe.
                socket.soTimeout = 750
                val token = ipcToken
                if (token == null || !authenticateCursorClient(socket, token)) {
                    Log.w(TAG, "Rejected unauthenticated cursor client")
                    return
                }
                authenticated = true
                val input = BufferedInputStream(socket.getInputStream(), 8 * 1024)
                val output = socket.getOutputStream()
                var line = readEditorBoundedLine(input, 256) ?: return

                // MainActivity and diagnostics use short-lived authenticated PING
                // requests. They must remain available while the real cursor owner
                // holds the persistent stream.
                if (line == "PING") {
                    output.write("PONG\n".toByteArray(Charsets.US_ASCII))
                    output.flush()
                    return
                }

                if (!cursorClientActive.compareAndSet(false, true)) {
                    Log.w(TAG, "Rejected extra authenticated cursor controller")
                    return
                }
                ownsCursor = true
                cursorClientSocket = socket
                socket.soTimeout = 0

                while (cursorServerRunning && !serviceDestroyed) {
                    if (line == "PING") {
                        output.write("PONG\n".toByteArray(Charsets.US_ASCII))
                        output.flush()
                    } else if (line.startsWith("SHOW ")) {
                        if (!enqueueCursorShow(line)) {
                            throw IllegalStateException("main looper rejected cursor position")
                        }
                        output.write("OK CURSOR\n".toByteArray(Charsets.US_ASCII))
                        output.flush()
                    } else {
                        val applied = CountDownLatch(1)
                        var commandFailure: Exception? = null
                        var commandSucceeded = false
                        val posted = mainHandler.post {
                            try {
                                if (serviceDestroyed || !cursorServerRunning) {
                                    throw IllegalStateException("cursor service is stopping")
                                }
                                commandSucceeded = handleCursorCommand(line)
                                if (!commandSucceeded) {
                                    throw IllegalStateException("cursor overlay command returned false")
                                }
                            } catch (failure: Exception) {
                                commandFailure = failure
                                Log.e(TAG, "Cursor command application failed", failure)
                            } finally {
                                applied.countDown()
                            }
                        }
                        if (!posted) {
                            throw IllegalStateException("main looper rejected cursor command")
                        }
                        if (!applied.await(100, TimeUnit.MILLISECONDS)) {
                            throw java.net.SocketTimeoutException(
                                "cursor visibility transition exceeded 100 ms"
                            )
                        }
                        commandFailure?.let { throw it }
                        if (!commandSucceeded) {
                            throw IllegalStateException("cursor command was not applied")
                        }
                        output.write("OK CURSOR\n".toByteArray(Charsets.US_ASCII))
                        output.flush()
                    }

                    line = readEditorBoundedLine(input, 256) ?: break
                }
            }
        } catch (failure: Exception) {
            if (!serviceDestroyed && cursorServerRunning) {
                Log.e(
                    TAG,
                    "Cursor client closed type=" + failure.javaClass.name +
                        " message=" + failure.message,
                    failure
                )
            }
        } finally {
            if (cursorClientSocket === client) cursorClientSocket = null
            if (ownsCursor) {
                cursorClientActive.set(false)
                if (authenticated && !serviceDestroyed && cursorServerRunning) {
                    mainHandler.post { if (!serviceDestroyed) removeCursor() }
                }
            }
            cursorClients.remove(client)
            cursorConnectionSlots.release()
        }
    }

    private val mainHandler = Handler(Looper.getMainLooper())
    private val pendingCursorShow = AtomicReference<String?>(null)
    private val cursorShowDrainScheduled = AtomicBoolean(false)

    private fun handleCursorCommand(line: String): Boolean {
        return when {
            line == "HIDE" || line == "OFF" -> {
                removeCursor()
                true
            }
            line.startsWith("SHOW ") -> {
                val parts = line.trim().split(CURSOR_FIELD_SEPARATOR)
                if (parts.size != 6) return false
                val x = parts[1].toFloatOrNull()?.takeIf { it.isFinite() }?.coerceIn(0f, 1f)
                    ?: return false
                val y = parts[2].toFloatOrNull()?.takeIf { it.isFinite() }?.coerceIn(0f, 1f)
                    ?: return false
                val style = parts[3]
                if (style !in CURSOR_STYLES) return false
                val size = parts[4].toFloatOrNull()?.takeIf { it.isFinite() }?.coerceIn(12f, 64f)
                    ?: return false
                val color = try {
                    Color.parseColor(parts[5])
                } catch (_: Exception) {
                    return false
                }
                showCursor(x, y, style, size, color)
            }
            else -> false
        }
    }

    /**
     * Small non-touchable cursor window. A full-screen overlay is unnecessary
     * for a cursor and can interfere with game touch delivery / overlay checks.
     * Only this bounded rectangle is placed above the foreground application.
     */
    @Suppress("DEPRECATION")
    private fun showCursor(x: Float, y: Float, style: String, size: Float, color: Int): Boolean {
        val wm = windowManager ?: return false
        val view = cursorView ?: CursorOverlayView(this) { finishedView ->
            detachCursorAfterFade(finishedView)
        }.also { cursorView = it }
        val displaySize = android.graphics.Point().also { wm.defaultDisplay.getRealSize(it) }
        val density = resources.displayMetrics.density
        // The pointer style extends farther than the crosshair; reserve enough
        // local canvas space for every supported cursor size plus its halo.
        val sidePx = (max(64f, size * 2f + 16f) * density + 0.5f)
            .toInt()
            .coerceAtLeast(48)
        val windowX = (x.coerceIn(0f, 1f) * (displaySize.x - 1).coerceAtLeast(1) - sidePx / 2f).toInt()
        val windowY = (y.coerceIn(0f, 1f) * (displaySize.y - 1).coerceAtLeast(1) - sidePx / 2f).toInt()

        if (!view.isAttachedToWindow) {
            val params = WindowManager.LayoutParams(
                sidePx,
                sidePx,
                WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY,
                WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE or
                    WindowManager.LayoutParams.FLAG_NOT_TOUCHABLE or
                    WindowManager.LayoutParams.FLAG_LAYOUT_IN_SCREEN or
                    WindowManager.LayoutParams.FLAG_LAYOUT_NO_LIMITS,
                PixelFormat.TRANSLUCENT
            ).apply {
                gravity = Gravity.TOP or Gravity.START
                this.x = windowX
                this.y = windowY
                alpha = 0.8f
                if (Build.VERSION.SDK_INT >= 28) {
                    layoutInDisplayCutoutMode =
                        WindowManager.LayoutParams.LAYOUT_IN_DISPLAY_CUTOUT_MODE_SHORT_EDGES
                }
                title = getString(R.string.cursor_window_title)
            }

            try {
                wm.addView(view, params)
                cursorWindowParams = params
            } catch (failure: Exception) {
                Log.e(TAG, "Cursor overlay attach failed", failure)
                if (cursorView === view) cursorView = null
                cursorWindowParams = null
                return false
            }
        } else {
            val params = cursorWindowParams ?: return false
            val layoutChanged = params.x != windowX || params.y != windowY ||
                params.width != sidePx || params.height != sidePx
            if (layoutChanged) {
                params.x = windowX
                params.y = windowY
                params.width = sidePx
                params.height = sidePx
                try {
                    wm.updateViewLayout(view, params)
                } catch (failure: Exception) {
                    Log.e(TAG, "Cursor overlay position update failed", failure)
                    removeCursorImmediately()
                    return false
                }
            }
        }

        // The view is only cursor-sized, so its local drawing target is always
        // the center; only the small WindowManager window follows screen x/y.
        view.setTarget(0.5f, 0.5f, style, size, color)
        return true
    }

    /** Fade out, then detach. A new SHOW during the fade cancels the removal. */
    private fun removeCursor() {
        cursorView?.hide()
    }

    /** WindowManager ownership stays in the Service, never in the drawing View. */
    private fun detachCursorAfterFade(view: CursorOverlayView) {
        if (cursorView !== view) return
        try {
            if (view.isAttachedToWindow) windowManager?.removeView(view)
        } catch (failure: Exception) {
            Log.w(TAG, "Cursor overlay fade detach failed", failure)
        } finally {
            if (cursorView === view) {
                cursorView = null
                cursorWindowParams = null
            }
        }
    }

    /** Service shutdown is different from a protocol HIDE: detach synchronously. */
    private fun removeCursorImmediately() {
        val view = cursorView
        cursorView = null
        cursorWindowParams = null
        if (view == null) return
        view.detachImmediately()
        try {
            if (view.isAttachedToWindow) windowManager?.removeViewImmediate(view)
        } catch (failure: Exception) {
            Log.w(TAG, "Cursor overlay immediate detach failed", failure)
        }
    }


    private fun servicePending(action: String, request: Int): PendingIntent {
        val intent = Intent(this, EditorService::class.java).setAction(action)
        val flags = PendingIntent.FLAG_UPDATE_CURRENT or
            (if (Build.VERSION.SDK_INT >= 23) PendingIntent.FLAG_IMMUTABLE else 0)
        return PendingIntent.getService(this, request, intent, flags)
    }

    private fun buildNotification(): Notification {
        val flags = PendingIntent.FLAG_UPDATE_CURRENT or
            (if (Build.VERSION.SDK_INT >= 23) PendingIntent.FLAG_IMMUTABLE else 0)
        val content = PendingIntent.getActivity(
            this, 10, Intent(this, MainActivity::class.java), flags
        )
        val builder = if (Build.VERSION.SDK_INT >= 26) {
            Notification.Builder(this, CHANNEL_ID)
        } else {
            @Suppress("DEPRECATION")
            Notification.Builder(this)
        }
        return builder
            .setSmallIcon(R.drawable.ic_waytouch_notification)
            .setContentTitle(getString(R.string.notification_title))
            .setContentText(if (overlayAttached) getString(R.string.notification_editor_open) else getString(R.string.notification_editor_closed))
            .setContentIntent(content)
            .setOngoing(true)
            .setCategory(Notification.CATEGORY_SERVICE)
            .addAction(Notification.Action.Builder(
                android.R.drawable.ic_menu_edit, getString(R.string.notification_action_open), servicePending(ACTION_OPEN, 1)
            ).build())
            .addAction(Notification.Action.Builder(
                android.R.drawable.ic_menu_close_clear_cancel, getString(R.string.notification_action_close), servicePending(ACTION_CLOSE, 2)
            ).build())
            .addAction(Notification.Action.Builder(
                android.R.drawable.ic_menu_close_clear_cancel, getString(R.string.notification_action_stop), servicePending(ACTION_STOP, 3)
            ).build())
            .build()
    }

    private fun refreshNotification() {
        // Re-post via startForeground so Android refreshes the active service
        // notification's content after OPEN/CLOSE state transitions.
        startForeground(NOTIFICATION_ID, buildNotification())
        Log.i(TAG, "Notification refreshed editorOpen=" + overlayAttached)
    }

    private fun showEditor() {
        Log.i(
            TAG,
            "Open requested; attached=" + overlayAttached +
                " viewAttached=" + (editorView?.isAttachedToWindow == true)
        )
        if (!Settings.canDrawOverlays(this)) {
            Toast.makeText(applicationContext, getString(R.string.toast_overlay_permission_missing), Toast.LENGTH_LONG).show()
            startActivity(Intent(this, MainActivity::class.java).addFlags(
                Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_SINGLE_TOP
            ))
            return
        }
        if (overlayAttached && editorView?.isAttachedToWindow == true) return
        if (loadingLayout) {
            Log.i(TAG, "Layout GET already running; duplicate OPEN ignored")
            return
        }

        // Socket work must not run on Android's main thread. Keep the service/UI
        // responsive while the revisioned GET is performed on a worker.
        loadingLayout = true
        val requestGeneration = ++editorRequestGeneration
        Thread({
            val loaded = fetchLayout()
            Handler(Looper.getMainLooper()).post {
                if (requestGeneration != editorRequestGeneration) {
                    Log.i(TAG, "Discarding stale layout GET result")
                    return@post
                }
                loadingLayout = false
                if (loaded == null) {
                    Toast.makeText(
                        applicationContext,
                        getString(R.string.toast_layout_unavailable),
                        Toast.LENGTH_LONG
                    ).show()
                    refreshNotification()
                    return@post
                }
                attachEditor(loaded)
            }
        }, "waytouch-layout-fetch").start()
    }

    private fun createEditorLayoutParams(): WindowManager.LayoutParams =
        WindowManager.LayoutParams(
            WindowManager.LayoutParams.MATCH_PARENT,
            WindowManager.LayoutParams.MATCH_PARENT,
            WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY,
            WindowManager.LayoutParams.FLAG_LAYOUT_IN_SCREEN or
                WindowManager.LayoutParams.FLAG_LAYOUT_NO_LIMITS or
                WindowManager.LayoutParams.FLAG_FULLSCREEN or
                WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE,
            PixelFormat.TRANSLUCENT
        ).apply {
            gravity = Gravity.TOP or Gravity.START
            x = 0
            y = 0
            if (Build.VERSION.SDK_INT >= 28) {
                layoutInDisplayCutoutMode =
                    WindowManager.LayoutParams.LAYOUT_IN_DISPLAY_CUTOUT_MODE_SHORT_EDGES
            }
            title = getString(R.string.editor_window_title)
        }

    private fun attachEditor(loaded: LoadedLayout) {
        // Recover if Android detached the overlay while switching secure system surfaces.
        if (overlayAttached) {
            editorView = null
            overlayAttached = false
        }
        layoutRevision = loaded.revision
        val view = LayoutEditorView(this, this, loaded.layout)

        val params = createEditorLayoutParams()

        try {
            windowManager?.addView(view, params)
            editorView = view
            overlayAttached = true
            Log.i(TAG, "Overlay window attached: " + view.width + "x" + view.height)
            refreshNotification()
        } catch (failure: Exception) {
            Log.e(TAG, "Overlay attach failed", failure)
            Toast.makeText(applicationContext, getString(R.string.toast_editor_show_failed, failure.message), Toast.LENGTH_LONG).show()
            refreshNotification()
        }
    }

    override fun testEditorInGame() {
        val view = editorView ?: return
        if (testingGame || !view.isAttachedToWindow) return
        val wm = windowManager ?: return
        try {
            wm.removeView(view)
        } catch (failure: Exception) {
            Log.e(TAG, "Could not temporarily hide editor for game test", failure)
            Toast.makeText(applicationContext, getString(R.string.toast_editor_hide_failed), Toast.LENGTH_LONG).show()
            return
        }

        overlayAttached = false
        testingGame = true
        Toast.makeText(
            applicationContext,
            getString(R.string.toast_game_test_started),
            Toast.LENGTH_LONG
        ).show()

        val restore = Runnable {
            testRestoreRunnable = null
            if (serviceDestroyed || !testingGame || editorView !== view) return@Runnable
            testingGame = false
            try {
                wm.addView(view, createEditorLayoutParams())
                overlayAttached = true
                refreshNotification()
                Toast.makeText(applicationContext, getString(R.string.toast_editor_reopened), Toast.LENGTH_SHORT).show()
            } catch (failure: Exception) {
                overlayAttached = false
                editorView = null
                Log.e(TAG, "Could not restore editor after game test", failure)
                Toast.makeText(
                    applicationContext,
                    getString(R.string.toast_editor_restore_failed, failure.message),
                    Toast.LENGTH_LONG
                ).show()
                refreshNotification()
            }
        }
        testRestoreRunnable = restore
        mainHandler.postDelayed(restore, 5_000L)
    }

    override fun populateDisplaySize(target: Point) {
        @Suppress("DEPRECATION")
        windowManager?.defaultDisplay?.getRealSize(target)
    }

    private fun hideEditor(updateNotification: Boolean = true) {
        // Invalidate any outstanding background GET so a delayed result cannot
        // reopen the overlay after the user closed it from the notification.
        editorRequestGeneration += 1L
        loadingLayout = false
        testRestoreRunnable?.let(mainHandler::removeCallbacks)
        testRestoreRunnable = null
        testingGame = false
        val view = editorView
        if (view != null && overlayAttached) {
            try {
                windowManager?.removeView(view)
            } catch (_: Exception) {
            }
        }
        Log.i(TAG, "Overlay closed")
        editorView = null
        overlayAttached = false
        if (updateNotification) refreshNotification()
    }

    private fun fetchLayout(): LoadedLayout? {
        return try {
            Socket().use { socket ->
                socket.connect(InetSocketAddress("127.0.0.1", CONFIG_PORT), 900)
                socket.soTimeout = 900
                val writer = socket.getOutputStream().bufferedWriter(Charsets.UTF_8)
                val input = BufferedInputStream(socket.getInputStream(), 16 * 1024)
                val token = ipcToken ?: return null
                writer.write("AUTH " + token + "\n")
                writer.flush()
                if (readEditorBoundedLine(input, 80) != "OK AUTH") return null
                writer.write("GET\n")
                writer.flush()
                val line = readEditorBoundedLine(input, 1024 * 1024) ?: return null
                if (line == "NONE" || line.startsWith("ERR")) return null
                val envelope = JSONObject(line)
                val revision = envelope.getLong("revision")
                require(revision >= 0L) { "invalid layout revision" }
                LoadedLayout(revision, EditorLayout.fromJson(envelope.getJSONObject("layout").toString()))
            }
        } catch (failure: Exception) {
            Log.e(TAG, "Layout GET failed", failure)
            null
        }
    }

    private fun saveLayout(layoutJson: String): Long? {
        return try {
            Socket().use { socket ->
                socket.connect(InetSocketAddress("127.0.0.1", CONFIG_PORT), 1200)
                socket.soTimeout = 1200
                val writer = socket.getOutputStream().bufferedWriter(Charsets.UTF_8)
                val input = BufferedInputStream(socket.getInputStream(), 16 * 1024)
                val token = ipcToken ?: return null
                writer.write("AUTH " + token + "\n")
                writer.flush()
                if (readEditorBoundedLine(input, 80) != "OK AUTH") return null
                writer.write("SET " + layoutRevision + " " + layoutJson + "\n")
                writer.flush()
                val reply = readEditorBoundedLine(input, 1024 * 1024).orEmpty()
                Log.i(TAG, "Layout SET reply=" + reply)
                if (reply.startsWith("OK ")) reply.removePrefix("OK ").toLongOrNull() else null
            }
        } catch (failure: Exception) {
            Log.e(TAG, "Layout SET failed", failure)
            null
        }
    }

    override fun finishEditor(save: Boolean, layoutJson: String) {
        if (!save) {
            hideEditor()
            return
        }
        if (saveInProgress) return
        saveInProgress = true
        // The snapshot is taken on the UI thread, so the worker cannot observe
        // a half-dragged layout. Block further overlay input while the SET
        // request runs: edits during the save window would mutate `layout`
        // after the snapshot and be silently discarded when the editor closes.
        editorView?.inputFrozen = true
        Thread({
            val savedRevision = saveLayout(layoutJson)
            Handler(Looper.getMainLooper()).post {
                saveInProgress = false
                editorView?.inputFrozen = false
                if (savedRevision == null) {
                    Toast.makeText(
                        applicationContext,
                        getString(R.string.toast_layout_save_conflict),
                        Toast.LENGTH_LONG
                    ).show()
                    return@post
                }
                layoutRevision = savedRevision
                Toast.makeText(applicationContext, getString(R.string.toast_layout_saved), Toast.LENGTH_SHORT).show()
                hideEditor()
            }
        }, "waytouch-layout-save").start()
    }


    companion object {
        const val ACTION_START = "com.waytouch.editor.START"
        const val ACTION_OPEN = "com.waytouch.editor.OPEN"
        const val ACTION_CLOSE = "com.waytouch.editor.CLOSE"
        const val ACTION_STOP = "com.waytouch.editor.STOP"
        const val EXTRA_IPC_TOKEN = "com.waytouch.editor.IPC_TOKEN"
        private const val IPC_PREFS = "waytouch_ipc"
        private const val IPC_TOKEN_KEY = "session_token"
        private const val CHANNEL_ID = "waytouch_editor_controls"
        private const val NOTIFICATION_ID = 27184
        private const val CONFIG_PORT = 27184
        private const val CURSOR_PORT = 27185
        private const val TAG = "WayTouchEditor"
    }
}
