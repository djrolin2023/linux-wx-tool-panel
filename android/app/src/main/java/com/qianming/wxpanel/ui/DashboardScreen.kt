package com.qianming.wxpanel.ui

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.qianming.wxpanel.BuildConfig
import com.qianming.wxpanel.UiState

private val statusOrder = listOf("api", "vnc", "novnc", "rdp", "heart", "caddy", "ddns", "memotrace", "wechat_proc")

@Composable
fun DashboardScreen(state: UiState) {
    val context = LocalContext.current
    val metrics = state.metrics

    LazyColumn(
        modifier = Modifier.fillMaxSize(),
        contentPadding = androidx.compose.foundation.layout.PaddingValues(14.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp)
    ) {
        item {
            SectionCard("系统资源", "数据来自面板 /api/monitor") {
                if (metrics == null) {
                    Text("暂无数据，下拉刷新或点击右上角刷新", fontSize = 12.sp, color = MaterialTheme.colorScheme.onSurfaceVariant)
                } else {
                    MetricBar("CPU", metrics.cpu, "负载：" + metrics.load.ifBlank { "-" })
                    MetricBar("内存", metrics.mem, "${metrics.memUsed} / ${metrics.memTotal}")
                    MetricBar("磁盘", metrics.disk, "${metrics.diskUsed} / ${metrics.diskTotal}")
                }
            }
        }

        if (metrics != null) {
            item {
                SectionCard("运行概况") {
                    InfoRow("运行时长", metrics.uptime.ifBlank { "-" })
                    InfoRow("进程数", metrics.processCount.toString())
                    InfoRow(
                        "网络流量",
                        if (metrics.net == null) "-"
                        else "入 ${formatBytes(metrics.net.bytesIn)} / 出 ${formatBytes(metrics.net.bytesOut)}"
                    )
                }
            }
        }

        item {
            SectionCard("服务状态", "面板 /api/status") {
                if (state.statuses.isEmpty()) {
                    Text("暂无数据", fontSize = 12.sp, color = MaterialTheme.colorScheme.onSurfaceVariant)
                } else {
                    val keys = statusOrder.filter { state.statuses.containsKey(it) } +
                        state.statuses.keys.filter { it !in statusOrder }
                    keys.forEach { key ->
                        val item = state.statuses[key] ?: return@forEach
                        Row(
                            Modifier
                                .fillMaxWidth()
                                .padding(vertical = 6.dp),
                            verticalAlignment = Alignment.CenterVertically
                        ) {
                            StatusDot(item.running)
                            Column(
                                Modifier
                                    .weight(1f)
                                    .padding(start = 10.dp)
                            ) {
                                Text(item.name.ifBlank { key }, fontSize = 13.sp, fontWeight = FontWeight.Medium)
                                if (item.detail.isNotBlank()) {
                                    Text(
                                        item.detail,
                                        fontSize = 11.sp,
                                        color = MaterialTheme.colorScheme.onSurfaceVariant
                                    )
                                }
                            }
                            Text(
                                if (item.running) "运行中" else "已停止",
                                fontSize = 12.sp,
                                color = if (item.running) MaterialTheme.colorScheme.primary
                                else MaterialTheme.colorScheme.error
                            )
                        }
                    }
                }
            }
        }

        if (BuildConfig.FEATURE_WEBPANEL || BuildConfig.FEATURE_NOVNC) {
            item {
                SectionCard("快捷入口") {
                    Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                        if (BuildConfig.FEATURE_WEBPANEL) {
                            OutlinedButton(
                                onClick = { context.openExternal(state.serverUrl) },
                                modifier = Modifier.fillMaxWidth()
                            ) { Text("打开 Web 面板") }
                        }
                        if (BuildConfig.FEATURE_NOVNC) {
                            OutlinedButton(
                                onClick = { context.openExternal(state.serverUrl.trimEnd('/') + "/vnc.html") },
                                modifier = Modifier.fillMaxWidth()
                            ) { Text("打开 noVNC 远程桌面") }
                        }
                    }
                }
            }
        }
    }
}

fun formatBytes(bytes: Long): String {
    if (bytes <= 0) return "0 B"
    val units = arrayOf("B", "KB", "MB", "GB", "TB")
    var value = bytes.toDouble()
    var index = 0
    while (value >= 1024 && index < units.lastIndex) {
        value /= 1024
        index++
    }
    return if (index == 0) "${value.toLong()} ${units[index]}" else "%.1f %s".format(value, units[index])
}
