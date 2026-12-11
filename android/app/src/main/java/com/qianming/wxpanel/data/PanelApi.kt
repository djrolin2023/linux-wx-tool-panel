package com.qianming.wxpanel.data

import com.google.gson.JsonObject
import com.google.gson.JsonParser
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import java.net.URLEncoder
import java.util.concurrent.TimeUnit

/**
 * 业务异常：code 与后端约定保持一致
 * - need_login  未登录/会话过期（401 且 need_login=true）
 * - auth        密码或验证码错误（401）
 * - csrf_failed 双提交令牌校验失败（403）
 * - rate_limited 触发限流（429）
 * - network     网络不可达
 */
class ApiException(val code: String, override val message: String) : Exception(message)

/**
 * 面板 HTTP 客户端：
 * 手动维护 Cookie（wxpanel_auth / csrf_token），写请求自动带上 X-CSRF-Token 头，
 * 满足后端 double-submit CSRF 校验。
 */
class PanelApi(private val store: SessionStore) {

    @Volatile
    var baseUrl: String = ""
        private set

    private val cookies = LinkedHashMap<String, String>()

    private val client = OkHttpClient.Builder()
        .connectTimeout(8, TimeUnit.SECONDS)
        .readTimeout(30, TimeUnit.SECONDS)
        .writeTimeout(30, TimeUnit.SECONDS)
        .followRedirects(false)
        .build()

    private val formType = "application/x-www-form-urlencoded; charset=utf-8".toMediaType()

    /** 绑定服务器地址并载入本地保存的会话 Cookie */
    suspend fun load(url: String) {
        baseUrl = url.trimEnd('/')
        cookies.clear()
        val saved = store.cookie()
        if (saved.isNotEmpty()) parseCookieString(saved)
    }

    fun hasSession(): Boolean = !cookies["wxpanel_auth"].isNullOrEmpty()

    fun clearSession() {
        cookies.clear()
        baseUrl = ""
    }

    private fun parseCookieString(raw: String) {
        raw.split(";").forEach { part ->
            val kv = part.trim()
            val i = kv.indexOf('=')
            if (i > 0) cookies[kv.substring(0, i)] = kv.substring(i + 1)
        }
    }

    private fun cookieString(): String =
        cookies.entries.joinToString("; ") { "${it.key}=${it.value}" }

    private fun applySetCookie(raw: String) {
        val kv = raw.substringBefore(";").trim()
        val i = kv.indexOf('=')
        if (i <= 0) return
        val name = kv.substring(0, i)
        val value = kv.substring(i + 1)
        if (value.isEmpty() && name == "wxpanel_auth") cookies.remove(name) else cookies[name] = value
    }

    private suspend fun persistCookies() {
        store.saveCookie(cookieString())
    }

    private fun buildRequest(path: String, form: Map<String, String>?): Request {
        val builder = Request.Builder()
            .url(baseUrl + path)
            .header("Accept", "application/json")
            .header("User-Agent", "WxPanel-Android/1.0")
        val ck = cookieString()
        if (ck.isNotEmpty()) builder.header("Cookie", ck)
        if (form == null) {
            builder.get()
        } else {
            val body = form.entries.joinToString("&") { (k, v) ->
                "${URLEncoder.encode(k, "UTF-8")}=${URLEncoder.encode(v, "UTF-8")}"
            }.toRequestBody(formType)
            cookies["csrf_token"]?.let { builder.header("X-CSRF-Token", it) }
            builder.post(body)
        }
        return builder.build()
    }

    suspend fun getJson(path: String): JsonObject = execute(path, null)

    suspend fun postForm(path: String, form: Map<String, String>): JsonObject = execute(path, form)

    /** 退出登录：/logout 会返回 302 + 清除 Cookie，这里忽略跳转与响应体 */
    suspend fun logout() = withContext(Dispatchers.IO) {
        if (baseUrl.isNotEmpty()) {
            runCatching { client.newCall(buildRequest("/logout", null)).execute().close() }
        }
        Unit
    }

    private suspend fun execute(path: String, form: Map<String, String>?): JsonObject =
        withContext(Dispatchers.IO) {
            if (baseUrl.isEmpty()) throw ApiException("no_server", "尚未配置服务器地址")
            val response = try {
                client.newCall(buildRequest(path, form)).execute()
            } catch (e: Exception) {
                throw ApiException("network", "无法连接服务器：${e.message ?: "网络异常"}")
            }
            response.use { resp ->
                val text = resp.body?.string().orEmpty()
                resp.headers("Set-Cookie").forEach { applySetCookie(it) }
                persistCookies()

                val json = runCatching { JsonParser.parseString(text).asJsonObject }.getOrNull()
                val message = json?.let { j ->
                    when {
                        j.has("error") && !j.get("error").isJsonNull -> j.get("error").asString
                        j.has("msg") && !j.get("msg").isJsonNull -> j.get("msg").asString
                        else -> null
                    }
                }

                when (resp.code) {
                    401 -> {
                        val needLogin = json?.get("need_login")?.asBoolean == true
                        cookies.remove("wxpanel_auth")
                        throw ApiException(if (needLogin) "need_login" else "auth", message ?: "登录状态无效")
                    }
                    403 -> throw ApiException("csrf_failed", message ?: "CSRF 校验失败，请重新登录")
                    429 -> throw ApiException("rate_limited", message ?: "请求过于频繁，请稍后再试")
                }
                if (resp.code in 301..308) {
                    throw ApiException("redirect", "服务器要求跳转（HTTP ${resp.code}），请尝试把地址改为 https://")
                }
                if (json == null) {
                    throw ApiException("bad_response", "服务器返回内容无法解析（HTTP ${resp.code}）")
                }
                if (!resp.isSuccessful) {
                    throw ApiException("http_${resp.code}", message ?: "请求失败（HTTP ${resp.code}）")
                }
                json
            }
        }
}
