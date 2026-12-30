package dev.olympuslabs.tokenusage

import android.content.Context
import android.graphics.Canvas
import android.graphics.DashPathEffect
import android.graphics.Paint
import android.graphics.Path
import android.util.AttributeSet
import android.util.TypedValue
import android.view.View
import java.time.ZoneId

class HistoryGraph(context: Context, attributes: AttributeSet) : View(context, attributes) {
    private var lines = emptyList<List<Point>>()
    private var fiveHourLines = emptyList<List<Point>>()
    private var forecast = emptyList<Point>()
    private var days = emptyList<Day>()
    private val grid = stroke(R.color.track, 1f)
    private val even = stroke(R.color.text_secondary, 1.5f).apply {
        pathEffect = DashPathEffect(floatArrayOf(dp(4f), dp(4f)), 0f)
    }
    private val used = stroke(R.color.text, 2.5f)
    private val fiveHourUsed = stroke(R.color.text, 1f)
    private val expected = stroke(R.color.text, 2.5f).apply {
        pathEffect = DashPathEffect(floatArrayOf(dp(0.1f), dp(6f)), 0f)
    }
    private val area = Paint(Paint.ANTI_ALIAS_FLAG)
    private val dot = Paint(Paint.ANTI_ALIAS_FLAG)
    private val path = Path()
    private val label = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = context.getColor(R.color.text_secondary)
        textSize = TypedValue.applyDimension(TypedValue.COMPLEX_UNIT_SP, 11f, resources.displayMetrics)
    }

    fun show(history: History, windowMinutes: Int, color: Int, now: Long, forecast: List<Point>) {
        lines = lines(history, windowMinutes)
        fiveHourLines = fiveHourLines(history, windowMinutes, now)
        days = days(history.start, windowMinutes, ZoneId.systemDefault())
        this.forecast = forecast
        used.color = color
        expected.color = color
        area.color = color
        area.alpha = 40
        dot.color = color
        invalidate()
    }

    override fun onDraw(canvas: Canvas) {
        val left = label.measureText("100%") + dp(8f)
        val width = width - left - dp(6f)
        val top = label.textSize / 2 + dp(2f)
        val height = height - top - label.textSize - dp(8f)
        val bottom = top + height
        fun x(share: Float) = left + share * width
        fun y(share: Float) = bottom - share * height

        label.textAlign = Paint.Align.RIGHT
        for (percent in listOf(0, 50, 100)) {
            val y = y(percent / 100f)
            canvas.drawLine(left, y, left + width, y, grid)
            canvas.drawText("$percent%", left - dp(8f), y + label.textSize / 3, label)
        }
        label.textAlign = Paint.Align.CENTER
        for (day in days) {
            if (day.midnight in 0f..1f) canvas.drawLine(x(day.midnight), top, x(day.midnight), bottom, grid)
            if (day.noon in 0f..1f) canvas.drawText(day.name, x(day.noon), this.height - dp(2f), label)
        }
        canvas.drawLine(x(0f), y(0f), x(1f), y(1f), even)
        fun draw(line: List<Point>, paint: Paint) {
            path.rewind()
            path.moveTo(x(line.first().x), y(line.first().y))
            line.forEach { path.lineTo(x(it.x), y(it.y)) }
            canvas.drawPath(path, paint)
        }
        canvas.save()
        canvas.clipRect(left, 0f, left + width, this.height.toFloat())
        fiveHourLines.forEach { draw(it, fiveHourUsed) }
        canvas.clipRect(left, top, left + width, bottom)
        if (forecast.isNotEmpty()) draw(forecast, expected)
        canvas.restore()
        for (line in lines) {
            draw(line, used)
            path.lineTo(x(line.last().x), bottom)
            path.lineTo(x(line.first().x), bottom)
            canvas.drawPath(path, area)
        }
        lines.lastOrNull()?.last()?.let { canvas.drawCircle(x(it.x), y(it.y), dp(4f), dot) }
    }

    private fun stroke(colorResource: Int, width: Float) = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.STROKE
        strokeWidth = dp(width)
        strokeCap = Paint.Cap.ROUND
        strokeJoin = Paint.Join.ROUND
        color = context.getColor(colorResource)
    }

    private fun dp(value: Float) = value * resources.displayMetrics.density
}
