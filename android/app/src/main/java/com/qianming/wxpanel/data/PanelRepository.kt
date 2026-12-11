package com.qianming.wxpanel.data

import com.google.gson.Gson
import com.google.gson.reflect.TypeToken

/** 服务器地址拼装：支持 域名 / IPv4 / [IPv6] / 带端口，自动补协议头 */
object ServerAddress {

    private val allowed = Regex("^[A-Za-z0-9._\\-\\[\\]:]+$")

    fun build(raw: String, useHttps: Boolean): String? {
        var host = raw.trim()
        if (host.isEmpty()) return null
        host = host.substringAfter("://", host).trimEnd('/')
        if (host.isEmpty() || !allowed.matches(host)) return null
        return (if (useHttps) "https://" else "http://") + host
    }

    fun isHttps(url: String): Boolean = url.startsWith("https://", ignoreCase = true)

    fun hostOnly(url: String): String = url.substringAfter("://", url).trimEnd('/')
}

class PanelRepository(private val api: PanelApi, private val store: SessionStore) {

    private val gson = Gson()

    suspend fun savedServer(): String = store.serverUrl()

    suspend fun bindServer(url: String) {
        api.load(url)
    }

    fun hasSession(): Boolean = api.hasSession()

    /** 首次配置：连通性探测（/api/public_status 无需登录） */
    suspend fun testConnection(url: String): String {
        api.load(url)
        val json = api.getJson("/api/public_status")
        val running = json.entrySet().count { entry ->
            val v = entry.value
            v.isJsonObject && v.asJsonObject.get("running")?.asBoolean == true
        }
        return "连接成功，检测到 $running 个服务在线"
    }

    suspend fun saveServer(url: String) = store.saveServer(url)

    suspend fun login(password: String, remember: Boolean): LoginResponse {
        val json = api.postForm(
            "/login",
            mapOf(
                "password" to password,
                "phase" to "1",
                "remember" to if (remember) "1" else "0"
            )
        )
        return gson.fromJson(json, LoginResponse::class.java) ?: LoginResponse(error = "登录响应异常")
    }

    suspend fun verifyTotp(token: String, code: String, remember: Boolean): LoginResponse {
        val json = api.postForm(
            "/login",
            mapOf(
                "phase" to "2",
                "phase1_token" to token,
                "totp_code" to code,
                "remember" to if (remember) "1" else "0"
            )
        )
        return gson.fromJson(json, LoginResponse::class.java) ?: LoginResponse(error = "验证响应异常")
    }

    suspend fun logout() {
        api.logout()
        api.clearSession()
        store.clearSession()
    }

    suspend fun monitor(): Metrics =
        gson.fromJson(api.getJson("/api/monitor"), Metrics::class.java) ?: Metrics()

    suspend fun status(): Map<String, ServiceState> {
        val type = object : TypeToken<Map<String, ServiceState>>() {}.type
        return gson.fromJson<Map<String, ServiceState>>(api.getJson("/api/status"), type) ?: emptyMap()
    }

    suspend fun runtime(): List<RuntimeService> {
        val json = api.getJson("/api/runtime")
        return gson.fromJson(json, RuntimeResponse::class.java)?.services ?: emptyList()
    }

    suspend fun runtimeAction(id: String, action: String): ActionResponse {
        val json = api.postForm("/api/runtime", mapOf("id" to id, "action" to action))
        return gson.fromJson(json, ActionResponse::class.java) ?: ActionResponse()
    }

    suspend fun rdpInfo(): RdpInfo =
        gson.fromJson(api.getJson("/api/rdp_info"), RdpInfo::class.java) ?: RdpInfo()
}
