package com.waytouch.editor

import android.content.res.ColorStateList
import android.graphics.Color
import android.graphics.Typeface
import android.graphics.drawable.GradientDrawable
import android.graphics.drawable.RippleDrawable
import android.view.Gravity
import android.view.View
import android.widget.Button
import android.widget.TextView
import android.content.Context

/** Shared, dependency-free visual primitives for the Android editor. */
internal object EditorUi {
    const val BACKGROUND = 0xFF080D16.toInt()
    const val SURFACE = 0xFF111A28.toInt()
    const val SURFACE_RAISED = 0xFF172335.toInt()
    const val SURFACE_SOFT = 0xFF1C2A3D.toInt()
    const val BORDER = 0xFF29394E.toInt()
    const val TEXT = 0xFFF0F5FB.toInt()
    const val MUTED = 0xFF9BAEC2.toInt()
    const val SUBTLE = 0xFF71869D.toInt()
    const val ACCENT = 0xFF43D6C2.toInt()
    const val ACCENT_DARK = 0xFF177F78.toInt()
    const val BLUE = 0xFF5BA9E8.toInt()
    const val WARNING = 0xFFF0B65A.toInt()
    const val DANGER = 0xFFEF747B.toInt()
    const val SUCCESS = 0xFF62D6A4.toInt()

    enum class ButtonStyle { PRIMARY, SECONDARY, TERTIARY, DANGER }

    fun dp(context: Context, value: Float): Int =
        (value * context.resources.displayMetrics.density + 0.5f).toInt()

    fun shape(
        context: Context,
        fill: Int,
        radius: Float = 16f,
        stroke: Int = BORDER
    ): GradientDrawable = GradientDrawable().apply {
        setColor(fill)
        cornerRadius = dp(context, radius).toFloat()
        if (stroke != Color.TRANSPARENT) setStroke(dp(context, 1f), stroke)
    }

    fun gradient(context: Context, top: Int, bottom: Int, radius: Float = 22f): GradientDrawable =
        GradientDrawable(
            GradientDrawable.Orientation.TL_BR,
            intArrayOf(top, bottom)
        ).apply {
            cornerRadius = dp(context, radius).toFloat()
            setStroke(dp(context, 1f), 0xFF30445B.toInt())
        }

    fun text(
        context: Context,
        value: CharSequence,
        sizeSp: Float,
        color: Int = TEXT,
        medium: Boolean = false
    ): TextView = TextView(context).apply {
        text = value
        textSize = sizeSp
        setTextColor(color)
        typeface = Typeface.create(
            if (medium) "sans-serif-medium" else "sans-serif",
            Typeface.NORMAL
        )
        includeFontPadding = true
    }

    fun label(
        context: Context,
        value: CharSequence,
        color: Int = MUTED
    ): TextView = text(context, value, 11f, color, true).apply {
        letterSpacing = 0.08f
    }

    fun pill(context: Context, value: CharSequence, color: Int): TextView =
        text(context, value, 11f, color, true).apply {
            gravity = Gravity.CENTER
            setPadding(dp(context, 10f), dp(context, 6f), dp(context, 10f), dp(context, 6f))
            background = shape(context, withAlpha(color, 28), 30f, withAlpha(color, 92))
            contentDescription = value
        }

    fun button(
        context: Context,
        value: CharSequence,
        style: ButtonStyle = ButtonStyle.SECONDARY,
        onClick: () -> Unit
    ): Button {
        val fill = when (style) {
            ButtonStyle.PRIMARY -> ACCENT_DARK
            ButtonStyle.SECONDARY -> SURFACE_SOFT
            ButtonStyle.TERTIARY -> SURFACE
            ButtonStyle.DANGER -> 0xFF512B38.toInt()
        }
        val foreground = when (style) {
            ButtonStyle.PRIMARY -> Color.WHITE
            ButtonStyle.DANGER -> 0xFFFFDCE0.toInt()
            else -> TEXT
        }
        val outline = when (style) {
            ButtonStyle.PRIMARY -> 0xFF36B7A7.toInt()
            ButtonStyle.DANGER -> 0xFF8A4653.toInt()
            else -> BORDER
        }
        val content = shape(context, fill, 14f, outline)
        val mask = shape(context, Color.WHITE, 14f, Color.TRANSPARENT)
        return Button(context).apply {
            text = value
            textSize = 14f
            isAllCaps = false
            setTextColor(foreground)
            typeface = Typeface.create("sans-serif-medium", Typeface.NORMAL)
            minHeight = dp(context, 48f)
            minimumHeight = dp(context, 48f)
            setPadding(dp(context, 16f), dp(context, 10f), dp(context, 16f), dp(context, 10f))
            background = RippleDrawable(
                ColorStateList.valueOf(0x44FFFFFF),
                content,
                mask
            )
            stateListAnimator = null
            elevation = dp(context, 1f).toFloat()
            contentDescription = value
            setOnClickListener { onClick() }
        }
    }

    fun withAlpha(color: Int, alpha: Int): Int =
        (color and 0x00FFFFFF) or (alpha.coerceIn(0, 255) shl 24)

    fun divider(context: Context): View = View(context).apply {
        setBackgroundColor(0xFF253449.toInt())
    }
}
