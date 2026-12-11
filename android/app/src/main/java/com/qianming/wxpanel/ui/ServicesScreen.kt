package com.qianming.wxpanel.ui

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.qianming.wxpanel.UiState
import com.qianming.wxpanel.data.RuntimeService

@Composable
fun ServicesScreen(state: UiState, onAction: (RuntimeService, String, String) -> Unit) {
    var pendingStop by remember { mutableStateOf<RuntimeService?>(null) }

    LazyColumn(
        modifier = Modifier.fillMaxSize(),
        contentPadding = PaddingValues(14.dp),
        verticalArrangement = Arrangement.spacedBy(10.dp)
    ) {
        if (state.services.isEmpty()) {
            item {
                Text(
                    "暂无服务数据，请点击右上角刷新",
                    fontSize = 13.sp,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                    modifier = Modifier.padding(8.dp)
                )
            }
        }
        items(state.services, key = { it.id }) { service ->
            ServiceCard(
                service = service,
                busy = state.busyService == service.id,
                onStart = { onAction(service, "start", "启动") },
                onStop = { pendingStop = service },
                onRestart = { onAction(service, "restart", "重启") },
                onDeploy = { onAction(service, "deploy", "部署") }
            )
        }
    }

    pendingStop?.let { service ->
        AlertDialog(
            onDismissRequest = { pendingStop = null },
            title = { Text("停止服务") },
            text = { Text("确定停止「${service.name}」吗？停止后相关功能将不可用。") },
            confirmButton = {
                TextButton(onClick = {
                    pendingStop = null
                    onAction(service, "stop", "停止")
                }) { Text("停止", color = MaterialTheme.colorScheme.error) }
            },
            dismissButton = {
                TextButton(onClick = { pendingStop = null }) { Text("取消") }
            }
        )
    }
}

@Composable
private fun ServiceCard(
    service: RuntimeService,
    busy: Boolean,
    onStart: () -> Unit,
    onStop: () -> Unit,
    onRestart: () -> Unit,
    onDeploy: () -> Unit
) {
    SectionCard(service.name, service.desc) {
        Row(
            Modifier.fillMaxWidth(),
            verticalAlignment = Alignment.CenterVertically
        ) {
            Column(Modifier.weight(1f)) {
                Text(
                    service.port.ifBlank { "—" },
                    fontSize = 12.sp,
                    color = MaterialTheme.colorScheme.onSurfaceVariant
                )
                if (!service.deployed) {
                    Text(
                        "尚未部署（unit 文件不存在）",
                        fontSize = 11.sp,
                        color = MaterialTheme.colorScheme.error
                    )
                } else if (service.enabled.isNotBlank()) {
                    Text(
                        "开机自启：" + if (service.enabled == "enabled") "已启用" else service.enabled,
                        fontSize = 11.sp,
                        color = MaterialTheme.colorScheme.onSurfaceVariant
                    )
                }
            }
            if (busy) {
                CircularProgressIndicator(modifier = Modifier.size(18.dp), strokeWidth = 2.dp)
            } else {
                StateChip(service.running, service.stateText)
            }
        }

        VSpace(10)

        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            if (service.running) {
                OutlinedButton(onClick = onRestart, enabled = !busy, contentPadding = PaddingValues(horizontal = 12.dp, vertical = 4.dp)) {
                    Text("重启", fontSize = 12.sp)
                }
                OutlinedButton(onClick = onStop, enabled = !busy, contentPadding = PaddingValues(horizontal = 12.dp, vertical = 4.dp)) {
                    Text("停止", fontSize = 12.sp, color = MaterialTheme.colorScheme.error)
                }
            } else {
                Button(onClick = onStart, enabled = !busy, contentPadding = PaddingValues(horizontal = 12.dp, vertical = 4.dp)) {
                    Text("启动", fontSize = 12.sp)
                }
            }
            if (!service.deployed) {
                OutlinedButton(onClick = onDeploy, enabled = !busy, contentPadding = PaddingValues(horizontal = 12.dp, vertical = 4.dp)) {
                    Text("部署", fontSize = 12.sp, fontWeight = FontWeight.Medium)
                }
            }
        }
    }
}
