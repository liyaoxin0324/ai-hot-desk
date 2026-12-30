# AI热点助手 · 安卓版（MVP）

与桌面版同一仓库，工程在 `android/` 目录。

## 技术路线与取舍

选定：**原生安卓壳（Java 单 Activity）+ WebView + JS 业务层**，零第三方依赖。

| 路线 | 结论 | 理由 |
|---|---|---|
| Flutter | 不选（本期） | 需装 Flutter SDK 重写 UI，无法复用桌面 HTML 报告/主题；CI 构建更重。以后要上架/双平台再评估 |
| Kotlin 原生 UI | 不选（本期） | 全部界面重写，工期最长；MVP 验证价值低 |
| Capacitor | 不选 | 本质也是 WebView，但多一层 npm 依赖与插件维护；原生桥 200 行 Java 就能解决 CORS 与安全存储 |
| **原生壳 + WebView** | **选定** | 复用桌面 HTML 日报/周报规范与 7 套主题色板；原生 `HttpURLConnection` 抓 RSS 绕 CORS；API Key 走 AndroidKeyStore 加密；APK 小、CI 快、零依赖维护成本最低 |

代价：列表滚动/动画不如原生流畅，桌面 Python 逻辑（LLM 打分、去重、FTS）以 JS 启发式评分替代；公众号微信读书扫码等桌面专属功能降级（见下）。

## 功能对照

已做：
- 热点列表：精选/热搜/视频/公众号/全部/收藏/稍后读/已读，每页 10 条加载更多，卡片/列表切换，封面，评分，点击详情、打开原文标已读并移出主页（收藏/稍后读豁免），一键已读，收藏/稍后读，热点加今日待办
- 搜索：全历史搜索 + 搜索历史记录（可清除）
- 数据采集：桌面 `sources.json` 124 个 RSS（默认抓前 36，可调）、60s 微博/知乎热榜、头条/抖音热榜、B站热门视频；本地存储
- 日报/周报 HTML：同桌面规范，周报紫粉 WEEKLY 版式区分，数据不足补近 7 天社会热点，链接可点，可分享文本
- 主题：浅色/深色/春绿/浅桃红/牛皮纸/雾蓝/薰衣草即时切换
- 待办日历：每日/本周/本月待办（优先级/逾期标红/勾选/删除），月历节日标注（2025–2027 农历与放假调休，数据与桌面 `planner_core.py` 同源生成），节日当天破框卡片弹窗（主体圆图溢出、主题融合背景、大字排版、明显红色关闭钮，图片为 Wikimedia Commons 自由授权并署名），节日卡片预览
- API Key 配置入口，AndroidKeyStore AES-GCM 加密存储
- 应用图标沿用桌面新 AH 图标（多尺寸）

降级 / 未做（明示）：
- 公众号：无微信读书扫码/书架同步；可粘贴文章链接存入公众号视图，完整采集用桌面版
- LLM 打分/摘要：MVP 用启发式评分；API Key 入口已留，接入 LLM 为下一步
- 桌面专属：系统托盘、全局快捷键、DPAPI、微信推送、ICS 导入导出、学习收藏、源管理/OPML、分享图/PDF、崩溃反馈包——手机版未做
- 后台定时采集/通知：未做，打开 App 手动采集

## 构建与真机测试

本地环境无 JDK/Android SDK，未本地构建；靠 GitHub Actions 验证：
`.github/workflows/build-android.yml`（push `android/**` 到 main 或手动触发）。
CI 用 JDK 17 + Gradle 8.7 `assembleDebug`，产物 artifact `AI-hot-desk-android-debug`（`app-debug.apk`）。

签名说明：debug 签名 APK 可直接安装到真机测试（需允许「安装未知应用」）；
正式发布需生成 release keystore 并配置签名，后续再做，不要把 keystore 提交进仓库。

Leo 真机测试步骤（push 后）：
1. GitHub 仓库 Actions → Build Android APK → 下载 artifact，解压得 `app-debug.apk`
2. 传到安卓手机安装（允许未知来源），打开自动采集
3. 测：列表滑动/加载更多、打开原文后条目移出、收藏/稍后读、搜索历史、日报周报链接跳转、主题切换、待办增删、月历点节日看破框卡、设置填 API Key 后重开是否保留
4. 截图反馈问题

本地有 Android Studio 时也可直接打开 `android/` 目录运行。
