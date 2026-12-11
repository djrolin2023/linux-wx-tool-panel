package com.qianming.wxpanel.ui

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalClipboardManager
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.qianming.wxpanel.BuildConfig
import com.qianming.wxpanel.UiState

@Composable
fun SettingsScreen(
    state: UiState,
    onChangeServer: () -> Unit,
    onLogout: () -> Unit
) {
    val context = LocalContext.current
    val clipboard = LocalClipboardManager.current
    val rdp = state.rdp

    LazyColumn(
        modifier = Modifier.fillMaxSize(),
        contentPadding = PaddingValues(14.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp)
    ) {
        item {
            SectionCard("服务器") {
                Text(state.serverUrl, fontSize = 14.sp, fontWeight = FontWeight.Medium)
                VSpace(10)
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    if (BuildConfig.FEATURE_WEBPANEL) {
                        OutlinedButton(
                            onClick = { context.openExternal(state.serverUrl) },
                            contentPadding = PaddingValues(horizontal = 12.dp, vertical = 4.dp)
                        ) { Text("打开 Web 面板", fontSize = 12.sp) }
                    }
                    OutlinedButton(
                        onClick = onChangeServer,
                        contentPadding = PaddingValues(horizontal = 12.dp, vertical = 4.dp)
                    ) { Text("更换服务器", fontSize = 12.sp) }
                }
            }
        }

        if (BuildConfig.FEATURE_NOVNC || BuildConfig.FEATURE_RDP) {
            item {
                SectionCard("远程桌面", "noVNC 走 Caddy 反代，RDP 需手机端远程桌面 APP") {
                    if (BuildConfig.FEATURE_NOVNC) {
                        OutlinedButton(
                            onClick = { context.openExternal(state.serverUrl.trimEnd('/') + "/vnc.html") },
                            modifier = Modifier.fillMaxWidth()
                        ) { Text("浏览器打开 noVNC") }
                        if (BuildConfig.FEATURE_RDP) VSpace(10)
                    }

                    if (BuildConfig.FEATURE_RDP) {
                        if (rdp == null) {
                            Text(
                                "RDP 信息暂不可用",
                                fontSize = 12.sp,
                                color = MaterialTheme.colorScheme.onSurfaceVariant
                            )
                        } else {
                            InfoRow("连接地址", rdp.address)
                            InfoRow("登录用户", rdp.user.ifBlank { "-" })
                            InfoRow("IPv6", rdp.ipv6.ifBlank { "未分配" })
                            InfoRow("密码", if (rdp.passwordSet) "已在面板配置" else "未配置")
                            VSpace(8)
                            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                                OutlinedButton(
                                    onClick = {
                                        clipboard.setText(AnnotatedString(rdp.address))
                                        context.toast("已复制：" + rdp.address)
                                    },
                                    contentPadding = PaddingValues(horizontal = 12.dp, vertical = 4.dp)
                                ) { Text("复制地址", fontSize = 12.sp) }
                                OutlinedButton(
                                    onClick = { context.openRdpClient() },
                                    contentPadding = PaddingValues(horizontal = 12.dp, vertical = 4.dp)
                                ) { Text("打开远程桌面 APP", fontSize = 12.sp) }
                            }
                            VSpace(6)
                            Text(
                                "在远程桌面 APP 中新建连接，主机填上面的地址、用户名填登录用户即可；" +
                                    "Linux 桌面协议为 xrdp，音频与剪贴板功能有限。",
                                fontSize = 11.sp,
                                color = MaterialTheme.colorScheme.onSurfaceVariant,
                                lineHeight = 17.sp
                            )
                        }
                    }
                }
            }
        }

        item {
            SectionCard("账号") {
                Button(
                    onClick = onLogout,
                    modifier = Modifier.fillMaxWidth(),
                    colors = ButtonDefaults.buttonColors(
                        containerColor = MaterialTheme.colorScheme.errorContainer,
                        contentColor = MaterialTheme.colorScheme.onErrorContainer
                    )
                ) { Text("退出登录") }
                VSpace(4)
                Text(
                    "退出只清除本机会话，不影响服务器端登录状态。",
                    fontSize = 11.sp,
                    color = MaterialTheme.colorScheme.onSurfaceVariant
                )
            }
        }

        item {
            SectionCard("关于") {
                InfoRow("客户端版本", "1.0.0")
                InfoRow("服务端", "乾明 Linux 微信运维管理面板")
                InfoRow("接口", "面板 /api（会话 Cookie + CSRF 双提交）")
                VSpace(4)
                Text(
                    "本 APP 仅作为面板的原生快捷入口，所有运维能力均由服务端提供。",
                    fontSize = 11.sp,
                    color = MaterialTheme.colorScheme.onSurfaceVariant
                )
            }
        }
    }
}
