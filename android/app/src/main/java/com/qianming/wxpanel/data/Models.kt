package com.qianming.wxpanel.data

import com.google.gson.annotations.SerializedName

/** 登录接口返回（/login POST，phase=1 密码阶段） */
data class LoginResponse(
    val success: Boolean = false,
    val error: String? = null,
    val msg: String? = null,
    @SerializedName("phase1_token") val phase1Token: String? = null,
    @SerializedName("mfa_triggered") val mfaTriggered: Boolean = false,
    @SerializedName("need_totp") val needTotp: Boolean = false,
    @SerializedName("need_sms_send") val needSmsSend: Boolean = false,
    @SerializedName("retry_after") val retryAfter: Int = 0,
    val factors: Factors? = null
)

data class Factors(
    val totp: Boolean = false,
    val webauthn: Boolean = false
)

/** /api/runtime 返回 */
data class RuntimeResponse(
    val success: Boolean = false,
    val services: List<RuntimeService> = emptyList()
)

data class RuntimeService(
    val id: String = "",
    val name: String = "",
    val desc: String = "",
    val port: String = "",
    val state: String = "",
    val enabled: String = "",
    val deployed: Boolean = false
) {
    val running: Boolean get() = state == "active"
    val stateText: String
        get() = when (state) {
            "active" -> "运行中"
            "activating" -> "启动中"
            "failed" -> "异常"
            "inactive" -> "已停止"
            "unknown" -> "未知"
            else -> state.ifBlank { "未知" }
        }
}

/** /api/runtime POST 返回 */
data class ActionResponse(
    val success: Boolean = false,
    val msg: String? = null,
    val error: String? = null
)

/** /api/status 单项 */
data class ServiceState(
    val running: Boolean = false,
    val name: String = "",
    val detail: String = ""
)

data class NetTraffic(
    @SerializedName("bytes_in") val bytesIn: Long = 0,
    @SerializedName("bytes_out") val bytesOut: Long = 0
)

/** /api/monitor 关键字段 */
data class Metrics(
    val cpu: Double = 0.0,
    val mem: Double = 0.0,
    val disk: Double = 0.0,
    @SerializedName("mem_total") val memTotal: String = "",
    @SerializedName("mem_used") val memUsed: String = "",
    @SerializedName("disk_total") val diskTotal: String = "",
    @SerializedName("disk_used") val diskUsed: String = "",
    val uptime: String = "",
    val load: String = "",
    @SerializedName("process_count") val processCount: Int = 0,
    @SerializedName("net_traffic") val net: NetTraffic? = null
)

/** /api/rdp_info */
data class RdpInfo(
    @SerializedName("rdp_port") val port: String = "3389",
    @SerializedName("rdp_user") val user: String = "",
    val domain: String = "",
    val ipv6: String = "",
    @SerializedName("rdp_password_set") val passwordSet: Boolean = false
) {
    val address: String
        get() = if (domain.isNotBlank()) "$domain:$port" else "服务器IP:$port"
}
