package com.qianming.wxpanel.ui

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.qianming.wxpanel.BuildConfig
import com.qianming.wxpanel.UiState

/** 外链模块：由面板 Web 端提供的功能页，APP 内直接唤起系统浏览器打开 */
private data class MoreLink(val title: String, val desc: String, val path: String)

private fun moreLinks(): List<MoreLink> = buildList {
    if (BuildConfig.FEATURE_MEMOTRACE) {
        add(MoreLink("留痕", "聊天记录分析、年度报告与词云", "/memotrace/"))
    }
    if (BuildConfig.FEATURE_OPENCLAW) {
        add(MoreLink("小龙虾 AI", "AI 智能体对话", "/chat"))
    }
    if (BuildConfig.FEATURE_BACKUP) {
        add(MoreLink("备份管理", "配置与聊天记录备份恢复", "/backup"))
    }
    if (BuildConfig.FEATURE_LEGAL) {
        add(MoreLink("维权助手", "劳动纠纷自测与文书生成", "/legal"))
    }
    if (BuildConfig.FEATURE_MEMOS) {
        add(MoreLink("Memos 笔记", "笔记记录与检索", "/memos"))
    }
}

@Composable
fun MoreScreen(state: UiState) {
    val context = LocalContext.current
    val links = moreLinks()

    LazyColumn(
        modifier = Modifier.fillMaxSize(),
        contentPadding = PaddingValues(14.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp)
    ) {
        item {
            SectionCard("更多功能", "以下页面由服务端 Web 面板提供，点击后在浏览器中打开") {
                Text(
                    "当前安装包按打包时的勾选裁剪，未勾选的模块不会出现在列表中。",
                    fontSize = 12.sp
                )
            }
        }
        links.forEach { link ->
            item {
                SectionCard(link.title, link.desc) {
                    OutlinedButton(
                        onClick = {
                            context.openExternal(state.serverUrl.trimEnd('/') + link.path)
                        },
                        modifier = Modifier.fillMaxWidth()
                    ) { Text("打开") }
                }
            }
        }
    }
}
