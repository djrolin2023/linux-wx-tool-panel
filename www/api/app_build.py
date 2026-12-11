# -*- coding: utf-8 -*-
"""APP 打包：勾选安卓端功能模块，调用本机 Gradle 构建 APK。

设计要点：
- 功能裁剪通过 Gradle 属性 -PappFeatures=a,b,c 传入，生成 BuildConfig.FEATURE_XXX，
  Android 端按开关渲染，仓库源码默认全开，不在打包时改动源码。
- 构建在后台线程执行，日志落盘 /wechat/logs/app_build.log，前端轮询状态。
- 同一时刻只允许一个构建任务；产物复制到 /wechat/files 供 /api/app_download 下载。
"""
import json
import os
import re
import shutil
import subprocess
import threading
import time
from datetime import datetime

ANDROID_DIR = '/wechat/android'
FILES_DIR = '/wechat/files'
LOG_DIR = '/wechat/logs'
CONFIG_PATH = '/wechat/config/app_build.json'
LOG_PATH = os.path.join(LOG_DIR, 'app_build.log')

JDK_HOME = '/wechat/.toolchain/jdk-17.0.21.1+2'
SDK_DIR = '/wechat/.toolchain/sdk'
GRADLE_BIN = '/wechat/.toolchain/gradle-8.7/bin/gradle'
APK_OUTPUT = os.path.join(ANDROID_DIR, 'app/build/outputs/apk/debug/app-debug.apk')

# 安卓端可勾选的内容模块（id 与 build.gradle.kts 的 FEATURE_XXX 对应）
MODULES = [
    {'id': 'dashboard', 'name': '仪表盘', 'desc': 'CPU / 内存 / 磁盘实时监控',
     'required': True},
    {'id': 'services', 'name': '服务管理', 'desc': '服务启停、重启与运行状态',
     'required': False},
    {'id': 'novnc', 'name': '远程桌面（noVNC）', 'desc': '一键打开浏览器远程桌面',
     'required': False},
    {'id': 'rdp', 'name': 'RDP 连接信息', 'desc': '桌面地址 / 账号 / 打开远程桌面 APP',
     'required': False},
    {'id': 'webpanel', 'name': 'Web 面板入口', 'desc': '在设置页打开完整 Web 面板',
     'required': False},
    {'id': 'memotrace', 'name': '留痕', 'desc': '聊天记录分析页外链',
     'required': False},
    {'id': 'openclaw', 'name': '小龙虾 AI', 'desc': 'AI 对话页外链',
     'required': False},
    {'id': 'backup', 'name': '备份管理', 'desc': '备份页外链',
     'required': False},
    {'id': 'legal', 'name': '维权助手', 'desc': '劳动纠纷自测页外链',
     'required': False},
    {'id': 'memos', 'name': 'Memos 笔记', 'desc': '笔记页外链',
     'required': False},
]
ALL_IDS = [m['id'] for m in MODULES]
REQUIRED_IDS = [m['id'] for m in MODULES if m['required']]
DEFAULT_FEATURES = list(ALL_IDS)

# 构建中只在前端展示的日志行数
LOG_TAIL_LINES = 200

_lock = threading.Lock()
_proc = None
_state = {
    'running': False,
    'success': None,
    'msg': '',
    'features': [],
    'started_at': 0,
    'finished_at': 0,
    'apk_name': '',
    'apk_size': 0,
}


# ── 配置 ──
def _normalize(features):
    """过滤未知模块并强制补回必选模块，保持 MODULES 顺序。"""
    if isinstance(features, str):
        features = [x.strip() for x in features.split(',') if x.strip()]
    picked = set(features or [])
    picked &= set(ALL_IDS)
    picked |= set(REQUIRED_IDS)
    return [i for i in ALL_IDS if i in picked]


def load_config():
    features = DEFAULT_FEATURES
    if os.path.exists(CONFIG_PATH):
        try:
            with open(CONFIG_PATH, 'r', encoding='utf-8') as f:
                data = json.load(f)
            features = data.get('features') or DEFAULT_FEATURES
        except Exception:
            import traceback
            traceback.print_exc()
    return _normalize(features)


def save_config(features):
    normalized = _normalize(features)
    os.makedirs(os.path.dirname(CONFIG_PATH), exist_ok=True)
    tmp = CONFIG_PATH + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump({'features': normalized, 'updated': datetime.now().strftime('%Y-%m-%d %H:%M:%S')},
                  f, ensure_ascii=False, indent=2)
    os.replace(tmp, CONFIG_PATH)
    return normalized


# ── 环境检查 ──
def toolchain_ready():
    missing = []
    if not os.path.isfile(GRADLE_BIN):
        missing.append('Gradle ' + GRADLE_BIN)
    if not os.path.isdir(JDK_HOME):
        missing.append('JDK ' + JDK_HOME)
    if not os.path.isdir(SDK_DIR):
        missing.append('Android SDK ' + SDK_DIR)
    if not os.path.isfile(os.path.join(SDK_DIR, 'platforms', 'android-34', 'android.jar')):
        missing.append('Android Platform 34')
    if not os.path.isdir(ANDROID_DIR):
        missing.append('安卓工程 ' + ANDROID_DIR)
    return (not missing), missing


def _android_version():
    try:
        with open(os.path.join(ANDROID_DIR, 'app/build.gradle.kts'), 'r', encoding='utf-8') as f:
            m = re.search(r'versionName\s*=\s*"([^"]+)"', f.read())
            if m:
                return m.group(1)
    except Exception:
        import traceback
        traceback.print_exc()
    return '1.0.0'


# ── 产物 ──
def latest_apk():
    import glob
    cands = glob.glob(os.path.join(FILES_DIR, 'wxpanel-*.apk'))
    if not cands:
        return None
    apk = max(cands, key=os.path.getmtime)
    return {
        'name': os.path.basename(apk),
        'size': os.path.getsize(apk),
        'mtime': int(os.path.getmtime(apk)),
    }


def _prune_apks(keep=5):
    import glob
    cands = sorted(glob.glob(os.path.join(FILES_DIR, 'wxpanel-*.apk')),
                   key=os.path.getmtime, reverse=True)
    for old in cands[keep:]:
        try:
            os.remove(old)
        except Exception:
            import traceback
            traceback.print_exc()


# ── 日志 ──
def log_tail(lines=LOG_TAIL_LINES):
    if not os.path.exists(LOG_PATH):
        return ''
    try:
        with open(LOG_PATH, 'r', encoding='utf-8', errors='ignore') as f:
            return ''.join(f.readlines()[-lines:])
    except Exception:
        return ''


def _append_log(line):
    try:
        with open(LOG_PATH, 'a', encoding='utf-8') as f:
            f.write(line)
    except Exception:
        import traceback
        traceback.print_exc()


# ── 状态 ──
def status():
    with _lock:
        s = dict(_state)
    if s['running'] and s['started_at']:
        s['elapsed'] = int(time.time() - s['started_at'])
    elif s['finished_at'] and s['started_at']:
        s['elapsed'] = int(s['finished_at'] - s['started_at'])
    else:
        s['elapsed'] = 0
    ready, missing = toolchain_ready()
    return {
        'status': s,
        'modules': MODULES,
        'features': load_config(),
        'apk': latest_apk(),
        'ready': ready,
        'missing': missing,
        'log': log_tail() if (s['running'] or s['success'] is not None) else '',
    }


# ── 构建 ──
def start_build(features=None):
    global _proc
    with _lock:
        if _state['running']:
            return False, '已有打包任务在进行中，请等待完成'
    ready, missing = toolchain_ready()
    if not ready:
        return False, '构建环境不完整：缺少 ' + '、'.join(missing)

    feats = save_config(features if features is not None else load_config())
    with _lock:
        _state.update({
            'running': True, 'success': None, 'msg': '正在启动构建…',
            'features': feats, 'started_at': time.time(), 'finished_at': 0,
            'apk_name': '', 'apk_size': 0,
        })
    threading.Thread(target=_run, args=(feats,), daemon=True).start()
    return True, '已开始打包，预计数分钟'


def _run(features):
    global _proc
    os.makedirs(LOG_DIR, exist_ok=True)
    started = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    _append_log('\n===== %s 开始打包 features=%s =====\n' % (started, ','.join(features)))

    env = os.environ.copy()
    env['JAVA_HOME'] = JDK_HOME
    env['ANDROID_HOME'] = SDK_DIR
    env['ANDROID_SDK_ROOT'] = SDK_DIR
    env['PATH'] = os.path.join(JDK_HOME, 'bin') + os.pathsep + env.get('PATH', '')

    cmd = [GRADLE_BIN, '--no-daemon', '--console=plain', ':app:assembleDebug',
           '-PappFeatures=' + ','.join(features)]

    ok = False
    msg = ''
    try:
        _proc = subprocess.Popen(cmd, cwd=ANDROID_DIR, env=env,
                                 stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                 text=True, errors='ignore', bufsize=1)
        with _lock:
            _state['msg'] = 'Gradle 构建中…'
        for line in _proc.stdout:
            _append_log(line)
        code = _proc.wait()
        if code == 0:
            ok = True
            msg = '打包成功'
        else:
            msg = '打包失败（Gradle 退出码 %d），请查看构建日志' % code
    except Exception as e:
        msg = '打包异常：%s' % e
        _append_log('ERROR: %s\n' % e)
    finally:
        _proc = None

    apk_name = ''
    apk_size = 0
    if ok:
        try:
            if not os.path.exists(APK_OUTPUT):
                raise IOError('未找到构建产物 app-debug.apk')
            ts = datetime.now().strftime('%Y%m%d-%H%M%S')
            apk_name = 'wxpanel-%s-%s.apk' % (_android_version(), ts)
            dest = os.path.join(FILES_DIR, apk_name)
            os.makedirs(FILES_DIR, exist_ok=True)
            shutil.copyfile(APK_OUTPUT, dest)
            apk_size = os.path.getsize(dest)
            _prune_apks()
            msg = '打包成功：%s（%.1f MB）' % (apk_name, apk_size / 1048576.0)
        except Exception as e:
            ok = False
            msg = '构建完成但复制安装包失败：%s' % e
            apk_name = ''
            apk_size = 0

    _append_log('===== %s 结束：%s =====\n' % (
        datetime.now().strftime('%Y-%m-%d %H:%M:%S'), msg))
    with _lock:
        _state.update({
            'running': False, 'success': ok, 'msg': msg,
            'finished_at': time.time(), 'apk_name': apk_name, 'apk_size': apk_size,
        })


def cancel_build():
    """终止当前 Gradle 进程（前端「终止」用）。"""
    global _proc
    with _lock:
        if not _state['running'] or _proc is None:
            return False, '当前没有正在进行的打包任务'
        try:
            _proc.terminate()
        except Exception as e:
            return False, '终止失败：%s' % e
    return True, '已发送终止信号'
