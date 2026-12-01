package com.waytouch.editor

import org.json.JSONArray
import org.json.JSONObject
import java.io.ByteArrayOutputStream
import java.io.EOFException
import java.io.InputStream
import java.net.Socket
import java.security.MessageDigest

internal object WayTouchDesign {
const val PANEL = 0xFF131B29.toInt()
const val PANEL_ALT = 0xFF16202F.toInt()
const val STROKE = 0xFF24344A.toInt()
const val TEXT = 0xFFE8F0F8.toInt()
const val TEXT_MUTED = 0xFF93A8BD.toInt()
const val ACCENT = 0xFF3DD6C3.toInt()
const val ACCENT_DARK = 0xFF1FA48D.toInt()
const val DANGER = 0xFFE25C5C.toInt()
const val AMBER = 0xFFE8B34B.toInt()
}


internal fun readEditorBoundedLine(input: InputStream, maxBytes: Int): String? {
val bytes = ByteArrayOutputStream(minOf(maxBytes, 256))
var consumed = 0
while (true) {
    val value = input.read()
    if (value < 0) {
        if (consumed == 0) return null
        throw java.io.EOFException("connection closed before line terminator")
    }
    if (value == 10) return bytes.toString(Charsets.UTF_8.name())
    consumed += 1
    if (consumed > maxBytes) throw IllegalArgumentException("cursor request too large")
    if (value != 13) bytes.write(value)
}
}

internal fun authenticateCursorClient(socket: Socket, token: String): Boolean {
val input = socket.getInputStream()
val supplied = readEditorBoundedLine(input, 80) ?: return false
val candidate = if (supplied.startsWith("AUTH ")) supplied.removePrefix("AUTH ") else ""
val valid = supplied.startsWith("AUTH ") && MessageDigest.isEqual(
    candidate.toByteArray(Charsets.US_ASCII),
    token.toByteArray(Charsets.US_ASCII)
)
val output = socket.getOutputStream()
    output.write((if (valid) "OK AUTH\n" else "ERR AUTH\n").toByteArray(Charsets.US_ASCII))
output.flush()
return valid
}

internal data class EditorButton(
var name: String,
var x: Float,
var y: Float,
var source: String,
var code: Int
)

internal data class TriggerOption(val label: String, val source: String, val code: Int)
internal data class LoadedLayout(val revision: Long, val layout: EditorLayout)

internal data class EditorLayout(
var centerX: Float = 0.16f,
var centerY: Float = 0.78f,
var radius: Float = 0.07f,
var upKey: Int = 17,
var leftKey: Int = 30,
var downKey: Int = 31,
var rightKey: Int = 32,
val buttons: MutableList<EditorButton> = mutableListOf(
    EditorButton("jump", 0.83f, 0.81f, "key", 57),
    EditorButton("reload", 0.91f, 0.68f, "mouse", 272)
)
) {
fun toJson(): String {
    val buttonArray = JSONArray()
    buttons.forEach { item ->
        buttonArray.put(
            JSONObject()
                .put("name", item.name)
                .put("position", JSONArray().put(item.x.toDouble()).put(item.y.toDouble()))
                .put("source", item.source)
                .put("code", item.code)
        )
    }
    val keys = JSONObject()
        .put("up", upKey).put("left", leftKey).put("down", downKey).put("right", rightKey)
    val movement = JSONObject()
        .put("center", JSONArray().put(centerX.toDouble()).put(centerY.toDouble()))
        .put("radius", radius.toDouble())
        .put("keys", keys)
    return JSONObject().put("movement", movement).put("buttons", buttonArray).toString()
}

companion object {
    fun fromJson(raw: String): EditorLayout {
        val root = JSONObject(raw)
        val movement = root.getJSONObject("movement")
        val center = movement.getJSONArray("center")
        val keys = movement.optJSONObject("keys")
        val result = EditorLayout(
            centerX = center.getDouble(0).toFloat(),
            centerY = center.getDouble(1).toFloat(),
            radius = movement.getDouble("radius").toFloat(),
            upKey = keys?.optInt("up", 17) ?: 17,
            leftKey = keys?.optInt("left", 30) ?: 30,
            downKey = keys?.optInt("down", 31) ?: 31,
            rightKey = keys?.optInt("right", 32) ?: 32,
            buttons = mutableListOf()
        )
        val array = root.getJSONArray("buttons")
        for (i in 0 until array.length()) {
            val item = array.getJSONObject(i)
            val position = item.getJSONArray("position")
            val name = item.getString("name")
            val defaultSource = if (name.equals("reload", ignoreCase = true)) "mouse" else "key"
            val defaultCode = if (defaultSource == "mouse") 272 else 57
            result.buttons += EditorButton(
                name,
                position.getDouble(0).toFloat(),
                position.getDouble(1).toFloat(),
                item.optString("source", defaultSource),
                item.optInt("code", defaultCode)
            )
        }
        return result
    }
}
}
