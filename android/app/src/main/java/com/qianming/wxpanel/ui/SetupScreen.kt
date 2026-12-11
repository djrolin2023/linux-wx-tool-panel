package com.qianming.wxpanel.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.FilterChip
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.qianming.wxpanel.UiState
import com.qianming.wxpanel.data.ServerAddress

/**
 * 首次启动 / 更换服务器：配置面板地址（域名或 IP，可选端口与 http/https）。
 */
@Composable
fun SetupScreen(
    state: UiState,
    onSave: (String, Boolean) -> Unit
) {
    var input by rememberSaveable { mutableStateOf(ServerAddress.hostOnly(state.serverUrl)) }
    var https by rememberSaveable { mutableStateOf(if (state.serverUrl.isBlank()) true else ServerAddress.isHttps(state.serverUrl)) }

    Column(
        modifier = Modifier
            .fillMaxSize()
            .verticalScroll(rememberScrollState())
            .padding(horizontal = 24.dp, vertical = 40.dp),
        horizontalAlignment = Alignment.CenterHorizontally
    ) {
        Box(
            Modifier
                .size(72.dp)
                .clip(CircleShape)
                .background(MaterialTheme.colorScheme.primary),
            contentAlignment = Alignment.Center
        ) {
            Text("微", color = MaterialTheme.colorScheme.onPrimary, fontSize = 34.sp, fontWeight = FontWeight.Bold)
        }

        VSpace(20)
        Text("微信运维面板", fontSize = 22.sp, fontWeight = FontWeight.Bold)
        VSpace(6)
        Text(
            "首次使用，请先填写面板服务器地址",
            fontSize = 13.sp,
            color = MaterialTheme.colorScheme.onSurfaceVariant,
            textAlign = TextAlign.Center
        )

        VSpace(28)

        Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
            FilterChip(selected = https, onClick = { https = true }, label = { Text("HTTPS") })
            FilterChip(selected = !https, onClick = { https = false }, label = { Text("HTTP") })
        }

        VSpace(12)

        OutlinedTextField(
            value = input,
            onValueChange = { input = it },
            modifier = Modifier.fillMaxWidth(),
            label = { Text("服务器地址") },
            placeholder = { Text("wx.wl.gd.cn 或 192.168.1.10:8090") },
            singleLine = true,
            isError = state.setupError != null,
            keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Uri, imeAction = ImeAction.Done),
            keyboardActions = KeyboardActions(onDone = { onSave(input, https) }),
            supportingText = {
                Text("支持域名、IP（IPv6 需带方括号）与自定义端口，无需输入 http:// 前缀")
            }
        )

        if (state.setupError != null) {
            VSpace(8)
            Text(state.setupError, color = MaterialTheme.colorScheme.error, fontSize = 12.sp)
        }
        if (state.setupInfo != null) {
            VSpace(8)
            Text(state.setupInfo, color = MaterialTheme.colorScheme.primary, fontSize = 12.sp)
        }

        VSpace(20)

        Button(
            onClick = { onSave(input, https) },
            enabled = !state.setupBusy && input.isNotBlank(),
            modifier = Modifier
                .fillMaxWidth()
                .height(48.dp)
        ) {
            if (state.setupBusy) {
                CircularProgressIndicator(
                    modifier = Modifier.size(18.dp),
                    strokeWidth = 2.dp,
                    color = MaterialTheme.colorScheme.onPrimary
                )
                VSpace(10)
                Text("正在测试连接…")
            } else {
                Text("测试连接并保存")
            }
        }

        VSpace(28)

        Column(
            Modifier
                .fillMaxWidth()
                .widthIn(max = 520.dp)
                .clip(RoundedCornerShape(12.dp))
                .background(MaterialTheme.colorScheme.surfaceVariant)
                .padding(14.dp)
        ) {
            Text("配置说明", fontSize = 13.sp, fontWeight = FontWeight.SemiBold)
            VSpace(6)
            Text(
                "• 公网访问：填已解析并启用 HTTPS 的域名，例如 wx.wl.gd.cn\n" +
                    "• 内网访问：填服务器内网 IP 与端口，例如 192.168.1.10:8090，并选择 HTTP\n" +
                    "• 面板 API 默认只监听 127.0.0.1，需经 Caddy 反代或端口转发才能从手机访问\n" +
                    "• 自签证书需在系统「安装证书」中信任后才能正常连接",
                fontSize = 12.sp,
                lineHeight = 19.sp,
                color = MaterialTheme.colorScheme.onSurfaceVariant
            )
        }
    }
}

@Composable
fun BootScreen() {
    Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
        Column(horizontalAlignment = Alignment.CenterHorizontally) {
            CircularProgressIndicator()
            VSpace(14)
            Text("正在读取本地配置…", fontSize = 13.sp, color = MaterialTheme.colorScheme.onSurfaceVariant)
        }
    }
}
