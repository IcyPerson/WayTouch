package com.waytouch.editor

import android.app.Activity
import android.content.Intent
import android.content.ClipData
import android.content.ClipboardManager
import android.graphics.Color
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.provider.Settings
import android.view.Gravity
import android.view.View
import android.widget.Button
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import android.widget.Toast
import java.io.ByteArrayOutputStream
import java.io.InputStream
import java.net.InetSocketAddress
import java.net.Socket
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

class MainActivity : Activity() {
    private lateinit var permissionButton: Button
    private lateinit var notificationSettingsButton: Button
    private lateinit var diagnosticsButton: Button
    private lateinit var startButton: Button
    private lateinit var permissionSummary: TextView
    private lateinit var notificationSummary: TextView
    private lateinit var permissionDot: View
    private lateinit var notificationDot: View
    private lateinit var connectionHeadline: TextView
    private lateinit var connectionDetail: TextView
    private lateinit var version: TextView
    private lateinit var touchRow: StatusRow
    private lateinit var layoutRow: StatusRow
    private lateinit var cursorRow: StatusRow
    private lateinit var mouseRow: StatusRow

    private val mainHandler = Handler(Looper.getMainLooper())
    @Volatile private var statusGeneration = 0
    @Volatile private var lastSessionPresent = false
    @Volatile private var lastLayoutReady = false
    @Volatile private var lastCursorReady = false
    @Volatile private var lastMouseReady = false
    @Volatile private var lastProbeAt: Long? = null
    private var appVersionName = "Unknown"

    private data class StatusRow(
        val dot: View,
        val state: TextView,
        val detail: TextView
    )

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        @Suppress("DEPRECATION")
        run {
            window.statusBarColor = EditorUi.BACKGROUND
            window.navigationBarColor = EditorUi.BACKGROUND
            window.decorView.systemUiVisibility = 0
        }
        if (Build.VERSION.SDK_INT >= 29) {
            window.isNavigationBarContrastEnforced = false
            window.isStatusBarContrastEnforced = false
        }
        setContentView(buildDashboard())
    }

    private fun buildDashboard(): View {
        val scroll = ScrollView(this).apply {
            isFillViewport = true
            clipToPadding = false
            setBackgroundColor(EditorUi.BACKGROUND)
            setPadding(0, 0, 0, dp(18))
            overScrollMode = View.OVER_SCROLL_IF_CONTENT_SCROLLS
        }
        val page = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(20), dp(24), dp(20), dp(18))
            layoutDirection = View.LAYOUT_DIRECTION_LOCALE
        }
        scroll.addView(
            page,
            android.view.ViewGroup.LayoutParams(
                android.view.ViewGroup.LayoutParams.MATCH_PARENT,
                android.view.ViewGroup.LayoutParams.WRAP_CONTENT
            )
        )

        val brand = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
        }
        val mark = TextView(this).apply {
            text = "WT"
            textSize = 15f
            setTextColor(Color.WHITE)
            gravity = Gravity.CENTER
            typeface = android.graphics.Typeface.create("sans-serif-black", 0)
            background = EditorUi.gradient(this@MainActivity, 0xFF1F8C83.toInt(), 0xFF164D62.toInt(), 15f)
            elevation = dp(4).toFloat()
        }
        brand.addView(mark, LinearLayout.LayoutParams(dp(46), dp(46)))
        val brandText = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(12), 0, 0, 0)
        }
        brandText.addView(EditorUi.text(this, "WayTouch", 20f, EditorUi.TEXT, true))
        brandText.addView(EditorUi.label(this, getString(R.string.main_eyebrow), EditorUi.SUBTLE))
        brand.addView(brandText, LinearLayout.LayoutParams(0, -2, 1f))
        brand.addView(EditorUi.pill(this, getString(R.string.local_runtime), EditorUi.ACCENT))
        page.addView(brand)
        page.addView(space(22))

        val hero = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(20), dp(20), dp(20), dp(20))
            background = EditorUi.gradient(
                this@MainActivity,
                0xFF182B3D.toInt(),
                0xFF101A29.toInt(),
                22f
            )
            elevation = dp(3).toFloat()
        }
        hero.addView(EditorUi.label(this, getString(R.string.dashboard_overline), EditorUi.ACCENT))
        hero.addView(space(9))
        hero.addView(EditorUi.text(this, getString(R.string.dashboard_title), 25f, EditorUi.TEXT, true))
        hero.addView(space(7))
        hero.addView(EditorUi.text(
            this, getString(R.string.dashboard_description), 13f, EditorUi.MUTED
        ).apply { setLineSpacing(dp(2).toFloat(), 1f) })
        hero.addView(space(18))
        connectionHeadline = EditorUi.text(
            this, getString(R.string.status_checking), 14f, EditorUi.WARNING, true
        )
        hero.addView(connectionHeadline)
        connectionDetail = EditorUi.text(
            this, getString(R.string.status_probe_hint), 11f, EditorUi.SUBTLE
        )
        hero.addView(space(3))
        hero.addView(connectionDetail)
        page.addView(hero, cardParams())
        page.addView(space(20))

        page.addView(sectionHeading(
            getString(R.string.section_permissions),
            getString(R.string.section_permissions_detail)
        ))
        page.addView(space(9))
        val permissions = card()
        val permissionLine = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
        }
        permissionDot = statusDot(EditorUi.WARNING)
        permissionLine.addView(permissionDot, LinearLayout.LayoutParams(dp(9), dp(9)))
        val permissionText = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(11), 0, 0, 0)
        }
        permissionText.addView(EditorUi.text(this, getString(R.string.overlay_permission_title), 14f, EditorUi.TEXT, true))
        permissionSummary = EditorUi.text(this, getString(R.string.status_checking), 11f, EditorUi.MUTED)
        permissionText.addView(permissionSummary)
        permissionLine.addView(permissionText, LinearLayout.LayoutParams(0, -2, 1f))
        permissions.addView(permissionLine)
        permissions.addView(space(14))
        val notificationLine = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
        }
        notificationDot = statusDot(EditorUi.WARNING)
        notificationLine.addView(notificationDot, LinearLayout.LayoutParams(dp(9), dp(9)))
        val notificationText = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(11), 0, 0, 0)
        }
        notificationText.addView(EditorUi.text(this, getString(R.string.notification_permission_title), 14f, EditorUi.TEXT, true))
        notificationSummary = EditorUi.text(this, getString(R.string.status_checking), 11f, EditorUi.MUTED)
        notificationText.addView(notificationSummary)
        notificationLine.addView(notificationText, LinearLayout.LayoutParams(0, -2, 1f))
        permissions.addView(notificationLine)
        permissions.addView(space(16))
        permissionButton = EditorUi.button(
            this, getString(R.string.overlay_permission), EditorUi.ButtonStyle.SECONDARY
        ) { requestOverlayPermission() }
        permissions.addView(permissionButton, LinearLayout.LayoutParams(-1, -2))
        permissions.addView(space(8))
        notificationSettingsButton = EditorUi.button(
            this, getString(R.string.notification_settings), EditorUi.ButtonStyle.SECONDARY
        ) { requestNotificationSettings() }
        permissions.addView(notificationSettingsButton, LinearLayout.LayoutParams(-1, -2))
        page.addView(permissions, cardParams())
        page.addView(space(20))

        page.addView(sectionHeading(
            getString(R.string.section_connection),
            getString(R.string.section_connection_detail)
        ))
        page.addView(space(9))
        val connections = card()
        touchRow = addStatusRow(
            connections,
            getString(R.string.channel_touch_title),
            getString(R.string.channel_touch_detail)
        )
        connections.addView(dividerLine())
        layoutRow = addStatusRow(
            connections,
            getString(R.string.channel_layout_title),
            getString(R.string.channel_layout_detail)
        )
        connections.addView(dividerLine())
        cursorRow = addStatusRow(
            connections,
            getString(R.string.channel_cursor_title),
            getString(R.string.channel_cursor_detail)
        )
        connections.addView(dividerLine())
        mouseRow = addStatusRow(
            connections,
            getString(R.string.channel_mouse_title),
            getString(R.string.channel_mouse_detail)
        )
        page.addView(connections, cardParams())
        page.addView(space(20))

        page.addView(sectionHeading(
            getString(R.string.section_actions),
            getString(R.string.section_actions_detail)
        ))
        page.addView(space(9))
        startButton = EditorUi.button(
            this, getString(R.string.enable_controls), EditorUi.ButtonStyle.PRIMARY
        ) { startEditorService() }
        page.addView(startButton, LinearLayout.LayoutParams(-1, -2))
        page.addView(space(9))
        val refresh = EditorUi.button(
            this, getString(R.string.refresh_status), EditorUi.ButtonStyle.SECONDARY
        ) { refreshConnectionStatus() }
        page.addView(refresh, LinearLayout.LayoutParams(-1, -2))
        page.addView(space(8))
        diagnosticsButton = EditorUi.button(
            this, getString(R.string.copy_diagnostics), EditorUi.ButtonStyle.TERTIARY
        ) { copyDiagnostics() }
        page.addView(diagnosticsButton, LinearLayout.LayoutParams(-1, -2))
        page.addView(space(14))
        page.addView(EditorUi.text(
            this, getString(R.string.diagnostics_privacy_note), 10.5f, EditorUi.SUBTLE
        ).apply {
            gravity = Gravity.CENTER
            setPadding(dp(10), 0, dp(10), 0)
        })
        page.addView(space(12))
        page.addView(EditorUi.text(
            this, getString(R.string.notification_help), 12f, EditorUi.SUBTLE
        ).apply {
            gravity = Gravity.CENTER
            setPadding(dp(10), dp(4), dp(10), dp(4))
        })
        page.addView(space(16))

        val footer = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
        }
        version = EditorUi.text(this, "", 11f, EditorUi.SUBTLE)
        footer.addView(version, LinearLayout.LayoutParams(0, -2, 1f))
        footer.addView(EditorUi.label(this, getString(R.string.footer_security), EditorUi.SUBTLE))
        page.addView(footer)
        return scroll
    }

    private fun card(): LinearLayout = LinearLayout(this).apply {
        orientation = LinearLayout.VERTICAL
        setPadding(dp(16), dp(16), dp(16), dp(16))
        background = EditorUi.shape(this@MainActivity, EditorUi.SURFACE, 18f, EditorUi.BORDER)
        elevation = dp(2).toFloat()
    }

    private fun sectionHeading(title: String, subtitle: String): LinearLayout =
        LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            addView(EditorUi.text(this@MainActivity, title, 16f, EditorUi.TEXT, true))
            addView(EditorUi.text(this@MainActivity, subtitle, 11f, EditorUi.SUBTLE))
        }

    private fun addStatusRow(parent: LinearLayout, title: String, subtitle: String): StatusRow {
        val line = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(0, dp(10), 0, dp(10))
            importantForAccessibility = View.IMPORTANT_FOR_ACCESSIBILITY_YES
        }
        val dot = statusDot(EditorUi.WARNING)
        line.addView(dot, LinearLayout.LayoutParams(dp(9), dp(9)))
        val labels = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(11), 0, dp(8), 0)
        }
        labels.addView(EditorUi.text(this, title, 13f, EditorUi.TEXT, true))
        val detail = EditorUi.text(this, subtitle, 10.5f, EditorUi.SUBTLE)
        labels.addView(detail)
        line.addView(labels, LinearLayout.LayoutParams(0, -2, 1f))
        val state = EditorUi.text(this, getString(R.string.status_checking), 10.5f, EditorUi.WARNING, true).apply {
            gravity = Gravity.CENTER
        }
        line.addView(state, LinearLayout.LayoutParams(-2, -2))
        parent.addView(line, LinearLayout.LayoutParams(-1, -2))
        return StatusRow(dot, state, detail)
    }

    private fun setRowState(row: StatusRow, label: String, color: Int) {
        row.state.text = label
        row.state.setTextColor(color)
        row.dot.background = EditorUi.shape(this, color, 12f, color)
        row.dot.contentDescription = label
    }

    private fun statusDot(color: Int): View = View(this).apply {
        background = EditorUi.shape(this@MainActivity, color, 12f, color)
        importantForAccessibility = View.IMPORTANT_FOR_ACCESSIBILITY_NO
    }

    private fun dividerLine(): View = EditorUi.divider(this).apply {
        alpha = 0.75f
        layoutParams = LinearLayout.LayoutParams(-1, dp(1))
    }

    private fun space(height: Int): View = View(this).apply {
        layoutParams = LinearLayout.LayoutParams(-1, dp(height))
        importantForAccessibility = View.IMPORTANT_FOR_ACCESSIBILITY_NO
    }

    private fun cardParams(): LinearLayout.LayoutParams =
        LinearLayout.LayoutParams(-1, -2)

    private fun dp(value: Int): Int = EditorUi.dp(this, value.toFloat())

    override fun onResume() {
        super.onResume()
        updatePermissionStatus()
        refreshConnectionStatus()
    }

    private fun updatePermissionStatus() {
        val overlay = Settings.canDrawOverlays(this)
        val notifications = getSystemService(android.app.NotificationManager::class.java)
            .areNotificationsEnabled()
        permissionSummary.text = getString(
            if (overlay) R.string.overlay_granted else R.string.overlay_required
        )
        permissionSummary.setTextColor(if (overlay) EditorUi.SUCCESS else EditorUi.WARNING)
        permissionDot.background = EditorUi.shape(
            this, if (overlay) EditorUi.SUCCESS else EditorUi.WARNING, 12f,
            if (overlay) EditorUi.SUCCESS else EditorUi.WARNING
        )
        notificationSummary.text = getString(
            if (notifications) R.string.notifications_enabled else R.string.notifications_disabled
        )
        notificationSummary.setTextColor(if (notifications) EditorUi.SUCCESS else EditorUi.WARNING)
        notificationDot.background = EditorUi.shape(
            this, if (notifications) EditorUi.SUCCESS else EditorUi.WARNING, 12f,
            if (notifications) EditorUi.SUCCESS else EditorUi.WARNING
        )
        permissionButton.visibility = if (overlay) View.GONE else View.VISIBLE
        notificationSettingsButton.visibility = if (notifications) View.GONE else View.VISIBLE
        val canStart = overlay && notifications
        startButton.isEnabled = canStart
        startButton.alpha = if (canStart) 1f else 0.48f

        appVersionName = try {
            @Suppress("DEPRECATION")
            packageManager.getPackageInfo(packageName, 0).versionName ?: "Unknown"
        } catch (_: Exception) {
            "Unknown"
        }
        version.text = getString(R.string.status_version, appVersionName, Build.VERSION.SDK_INT)
    }

    private fun refreshConnectionStatus() {
        val generation = ++statusGeneration
        connectionHeadline.text = getString(R.string.status_checking)
        connectionHeadline.setTextColor(EditorUi.WARNING)
        connectionDetail.text = getString(R.string.status_probe_hint)
        setRowState(touchRow, getString(R.string.status_exclusive), EditorUi.WARNING)
        setRowState(layoutRow, getString(R.string.status_checking), EditorUi.WARNING)
        setRowState(cursorRow, getString(R.string.status_checking), EditorUi.WARNING)
        setRowState(mouseRow, getString(R.string.status_checking), EditorUi.WARNING)

        Thread({
            val token = getSharedPreferences("waytouch_ipc", MODE_PRIVATE)
                .getString("session_token", null)
            val layoutReady = token?.let {
                probeChannel(27184, it, "GET", "JSON")
            } ?: false
            val cursorReady = token?.let {
                probeChannel(27185, it, "PING", "PONG")
            } ?: false
            val mouseReady = token?.let {
                probeChannel(27186, it, "PING", "PONG")
            } ?: false

            mainHandler.post {
                if (isFinishing || generation != statusGeneration) return@post
                lastProbeAt = System.currentTimeMillis()
                lastSessionPresent = token != null
                lastLayoutReady = layoutReady
                lastCursorReady = cursorReady
                lastMouseReady = mouseReady
                if (token == null) {
                    connectionHeadline.text = getString(R.string.session_missing)
                    connectionHeadline.setTextColor(EditorUi.WARNING)
                    connectionDetail.text = getString(R.string.status_start_host_first)
                    setRowState(touchRow, getString(R.string.status_no_session), EditorUi.SUBTLE)
                    setRowState(layoutRow, getString(R.string.status_unavailable), EditorUi.DANGER)
                    setRowState(cursorRow, getString(R.string.status_unavailable), EditorUi.DANGER)
                    setRowState(mouseRow, getString(R.string.status_unavailable), EditorUi.DANGER)
                    return@post
                }

                val online = listOf(layoutReady, cursorReady, mouseReady).count { it }
                val allOnline = online == 3
                connectionHeadline.text = getString(
                    if (allOnline) R.string.status_all_services_online
                    else R.string.status_some_services_online,
                    online
                )
                connectionHeadline.setTextColor(if (allOnline) EditorUi.SUCCESS else EditorUi.WARNING)
                connectionDetail.text = getString(R.string.status_touch_not_probed)
                setRowState(touchRow, getString(R.string.status_exclusive), EditorUi.WARNING)
                setRowState(
                    layoutRow,
                    getString(if (layoutReady) R.string.status_online else R.string.status_unavailable),
                    if (layoutReady) EditorUi.SUCCESS else EditorUi.DANGER
                )
                setRowState(
                    cursorRow,
                    getString(if (cursorReady) R.string.status_online else R.string.status_unavailable),
                    if (cursorReady) EditorUi.SUCCESS else EditorUi.DANGER
                )
                setRowState(
                    mouseRow,
                    getString(if (mouseReady) R.string.status_online else R.string.status_unavailable),
                    if (mouseReady) EditorUi.SUCCESS else EditorUi.DANGER
                )
            }
        }, "waytouch-main-status").apply {
            isDaemon = true
            start()
        }
    }

    private fun probeChannel(
        port: Int,
        token: String,
        command: String,
        expected: String
    ): Boolean = try {
        Socket().use { socket ->
            socket.connect(InetSocketAddress("127.0.0.1", port), 450)
            socket.soTimeout = 650
            val input = socket.getInputStream()
            val output = socket.getOutputStream()
            output.write(("AUTH " + token + "\n").toByteArray(Charsets.US_ASCII))
            output.flush()
            if (readBoundedLine(input, 80) != "OK AUTH") return false
            output.write((command + "\n").toByteArray(Charsets.US_ASCII))
            output.flush()
            val reply = readBoundedLine(input, 1024 * 1024) ?: return false
            if (expected == "JSON") reply.startsWith("{") else reply == expected
        }
    } catch (_: Exception) {
        false
    }

    private fun readBoundedLine(input: InputStream, maxBytes: Int): String? {
        val bytes = ByteArrayOutputStream(minOf(maxBytes, 256))
        var consumed = 0
        while (true) {
            val value = input.read()
            if (value < 0) return if (consumed == 0) null else throw java.io.EOFException()
            if (value == 10) return bytes.toString(Charsets.UTF_8.name())
            consumed += 1
            if (consumed > maxBytes) throw IllegalArgumentException("status reply too large")
            if (value != 13) bytes.write(value)
        }
    }

    private fun requestNotificationSettings() {
        val intent = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            Intent(Settings.ACTION_APP_NOTIFICATION_SETTINGS)
                .putExtra(Settings.EXTRA_APP_PACKAGE, packageName)
        } else {
            Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS)
                .setData(Uri.parse("package:" + packageName))
        }
        try {
            startActivity(intent)
        } catch (_: Exception) {
            startActivity(
                Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS)
                    .setData(Uri.parse("package:" + packageName))
            )
        }
    }

    private fun requestOverlayPermission() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.M && !Settings.canDrawOverlays(this)) {
            val intent = Intent(
                Settings.ACTION_MANAGE_OVERLAY_PERMISSION,
                Uri.parse("package:" + packageName)
            )
            @Suppress("DEPRECATION")
            startActivityForResult(intent, REQUEST_OVERLAY)
        }
    }

    private fun buildDiagnosticReport(): String {
        val notifications = getSystemService(android.app.NotificationManager::class.java)
            .areNotificationsEnabled()
        val checkedAt = lastProbeAt?.let {
            SimpleDateFormat("yyyy-MM-dd HH:mm:ss z", Locale.US).format(Date(it))
        } ?: "not checked"
        val device = (Build.MANUFACTURER + " " + Build.MODEL)
            .replace("\n", " ")
            .replace("\r", " ")
            .trim()
        return listOf(
            "WayTouch diagnostic report",
            "app_version=" + appVersionName,
            "android_release=" + Build.VERSION.RELEASE,
            "android_sdk=" + Build.VERSION.SDK_INT,
            "device=" + device,
            "overlay_permission=" + Settings.canDrawOverlays(this),
            "notifications_enabled=" + notifications,
            "host_session_token=" + (if (lastSessionPresent) "cached" else "not cached"),
            "layout_channel=" + (if (lastLayoutReady) "online" else "offline or unverified"),
            "cursor_channel=" + (if (lastCursorReady) "online" else "offline or unverified"),
            "mouse_channel=" + (if (lastMouseReady) "online" else "offline or unverified"),
            "touch_channel=not probed (exclusive input stream)",
            "last_health_check=" + checkedAt,
            "ipc_token=omitted",
            "profile_data=omitted"
        ).joinToString("\n")
    }

    private fun copyDiagnostics() {
        val clipboard = getSystemService(CLIPBOARD_SERVICE) as ClipboardManager
        clipboard.setPrimaryClip(
            ClipData.newPlainText("WayTouch diagnostics", buildDiagnosticReport())
        )
        Toast.makeText(this, getString(R.string.diagnostics_copied), Toast.LENGTH_SHORT).show()
    }

    private fun startEditorService() {
        if (!Settings.canDrawOverlays(this)) {
            Toast.makeText(
                applicationContext,
                getString(R.string.permission_toast),
                Toast.LENGTH_LONG
            ).show()
            requestOverlayPermission()
            return
        }
        val notifications = getSystemService(android.app.NotificationManager::class.java)
            .areNotificationsEnabled()
        if (!notifications) {
            Toast.makeText(
                this, getString(R.string.notification_permission_required), Toast.LENGTH_LONG
            ).show()
            requestNotificationSettings()
            return
        }
        val intent = Intent(this, EditorService::class.java)
            .setAction(EditorService.ACTION_START)
        try {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                startForegroundService(intent)
            } else {
                startService(intent)
            }
            Toast.makeText(
                applicationContext,
                getString(R.string.service_enabled),
                Toast.LENGTH_SHORT
            ).show()
            mainHandler.postDelayed({ refreshConnectionStatus() }, 500)
        } catch (failure: Exception) {
            Toast.makeText(
                applicationContext,
                failure.message ?: getString(R.string.start_failed),
                Toast.LENGTH_LONG
            ).show()
        }
    }

    companion object {
        private const val REQUEST_OVERLAY = 51
    }
}
