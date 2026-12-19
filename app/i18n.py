"""PiNode Guard — the ko / en / ja / zh / es string table.

One table, five columns, so a missing translation is impossible by construction.
The server answers API errors in the request's language and the browser draws the
dashboard from the same table (/api/i18n), so both always agree.

Language of a request: ?lang=ko  >  png_lang cookie  >  Accept-Language  >  English.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

LANGS = ("ko", "en", "ja", "zh", "es")
INDEX = {code: i for i, code in enumerate(LANGS)}
DEFAULT_LANG = "en"
LABELS = {"ko": "KO", "en": "EN", "ja": "JA", "zh": "ZH", "es": "ES"}
COOKIE = "png_lang"
COOKIE_MAX_AGE = 60 * 60 * 24 * 365

# key: (ko, en, ja, zh, es)
S: Dict[str, tuple] = {
    # ---------- shell ----------
    "app.name": ("PiNode Guard", "PiNode Guard", "PiNode Guard", "PiNode Guard", "PiNode Guard"),
    "app.subtitle": (
        "Pi 노드 24시간 감시 — 포트 · 동기화 · 알림",
        "24/7 Pi node watchdog — ports, sync, alerts",
        "Piノードを24時間監視 — ポート・同期・アラート",
        "Pi 节点 24 小时监控 — 端口 · 同步 · 告警",
        "Vigilancia 24/7 de tu nodo Pi — puertos, sincronización, avisos",
    ),
    "nav.overview": ("상태", "Overview", "状態", "状态", "Estado"),
    "nav.ports": ("포트", "Ports", "ポート", "端口", "Puertos"),
    "nav.node": ("노드", "Node", "ノード", "节点", "Nodo"),
    "nav.uptime": ("가동률", "Uptime", "稼働率", "在线率", "Actividad"),
    "nav.alerts": ("알림", "Alerts", "通知", "通知", "Avisos"),
    "nav.events": ("기록", "Log", "記録", "记录", "Registro"),
    "nav.settings": ("설정", "Settings", "設定", "设置", "Ajustes"),
    "nav.lang": ("언어", "Language", "言語", "语言", "Idioma"),
    "nav.shop": ("ZeroFee Shop", "ZeroFee Shop", "ZeroFee Shop", "ZeroFee Shop", "ZeroFee Shop"),
    "action.check": ("지금 점검", "Check now", "今すぐ確認", "立即检查", "Comprobar ahora"),
    "action.checking": ("점검 중…", "Checking…", "確認中…", "检查中…", "Comprobando…"),
    "action.save": ("저장", "Save", "保存", "保存", "Guardar"),
    "action.saving": ("저장 중…", "Saving…", "保存中…", "保存中…", "Guardando…"),
    "action.cancel": ("취소", "Cancel", "キャンセル", "取消", "Cancelar"),
    "action.test": ("테스트 발송", "Send test", "テスト送信", "发送测试", "Enviar prueba"),
    "action.clear": ("삭제", "Clear", "削除", "清除", "Borrar"),
    "action.reset": ("기본값", "Defaults", "既定値", "恢复默认", "Valores por defecto"),
    "action.copy": ("복사", "Copy", "コピー", "复制", "Copiar"),

    # ---------- overall status ----------
    "status.healthy": ("정상", "Healthy", "正常", "正常", "Correcto"),
    "status.warning": ("주의", "Warning", "注意", "注意", "Atención"),
    "status.down": ("이상", "Down", "異常", "异常", "Caído"),
    "status.unknown": ("확인 중", "Checking", "確認中", "检查中", "Comprobando"),
    "status.last": ("마지막 점검", "Last check", "最終確認", "上次检查", "Última comprobación"),
    "status.next": ("다음 점검", "Next check", "次回確認", "下次检查", "Próxima comprobación"),
    "status.every": ("{n}초 마다", "every {n}s", "{n}秒ごと", "每 {n} 秒", "cada {n} s"),
    "status.publicIp": ("공인 IP", "Public IP", "公開IP", "公网 IP", "IP pública"),
    "status.ipAuto": ("자동 감지", "auto-detected", "自動検出", "自动检测", "detectada"),
    "status.ipOverride": ("직접 입력", "set manually", "手動設定", "手动设置", "manual"),
    "status.ipUnknown": ("확인 안 됨", "unknown", "不明", "未知", "desconocida"),
    "status.probe": ("점검 경로", "Checked via", "確認経路", "检查路径", "Vía de comprobación"),
    "status.probePublic": ("외부(공인 IP)", "external (public IP)", "外部(公開IP)", "外部(公网 IP)", "externa (IP pública)"),
    "status.probeLocal": ("내부(로컬)", "internal (local)", "内部(ローカル)", "内部(本地)", "interna (local)"),
    "status.probeNote": (
        "공유기가 NAT 루프백을 지원하지 않아 내부 경로로 확인했습니다. 외부 도달 여부는 공인 IP에서 따로 확인해야 합니다.",
        "Your router has no NAT loopback, so ports were checked from inside. External reachability needs a check from the public IP.",
        "ルーターがNATループバックに対応していないため内部から確認しました。外部到達性は公開IPから別途確認が必要です。",
        "路由器不支持 NAT 回环，因此从内部检查。外部可达性需从公网 IP 另行确认。",
        "Tu router no admite loopback NAT, así que se comprobó desde dentro. El acceso externo debe verificarse desde la IP pública.",
    ),
    "status.summaryHealthy": (
        "모든 점검이 통과했습니다", "Everything checks out", "すべてのチェックに合格しました",
        "所有检查均通过", "Todo correcto",
    ),
    "status.summaryWarning": (
        "일부 항목이 경고 상태입니다", "Some items need attention", "一部の項目に注意が必要です",
        "部分项目需要注意", "Algunos elementos requieren atención",
    ),
    "status.summaryDown": (
        "노드가 응답하지 않거나 필수 포트가 닫혔습니다",
        "The node is not answering or a required port is closed",
        "ノードが応答しないか、必須ポートが閉じています",
        "节点无响应或必需端口已关闭",
        "El nodo no responde o un puerto obligatorio está cerrado",
    ),
    "status.summaryEmpty": (
        "첫 점검을 기다리는 중입니다", "Waiting for the first check", "最初の確認を待っています",
        "等待首次检查", "Esperando la primera comprobación",
    ),
    "status.stopped": (
        "감시 스레드가 멈췄습니다 — 앱을 다시 시작하세요",
        "The monitor has stopped — restart the app",
        "監視スレッドが停止しました — アプリを再起動してください",
        "监控线程已停止 — 请重启应用",
        "El monitor se ha detenido — reinicia la aplicación",
    ),
    "status.never": ("아직 없음", "not yet", "まだなし", "暂无", "aún no"),
    "status.reasons": ("원인", "Causes", "原因", "原因", "Causas"),
    "status.node": ("노드", "Node", "ノード", "节点", "Nodo"),
    "status.uptime24": ("24시간 가동률", "24-hour uptime", "24時間稼働率", "24 小时在线率", "Actividad 24 h"),
    "status.uptime7": ("7일 가동률", "7-day uptime", "7日稼働率", "7 天在线率", "Actividad 7 días"),
    "status.since": ("감시 시작", "Watching since", "監視開始", "开始监控", "Vigilando desde"),
    "status.monitor": ("감시 상태", "Monitor", "監視状態", "监控状态", "Monitor"),
    "status.running": ("작동 중", "running", "稼働中", "运行中", "en marcha"),
    "status.openPorts": ("열린 포트", "Open ports", "開いているポート", "开放端口", "Puertos abiertos"),

    # ---------- ports ----------
    "ports.title": ("포트 {range}", "Ports {range}", "ポート {range}", "端口 {range}", "Puertos {range}"),
    "ports.subtitle": (
        "Pi 노드가 외부와 통신하는 TCP 포트",
        "The TCP ports your Pi node talks through",
        "Piノードが外部と通信するTCPポート",
        "Pi 节点对外通信的 TCP 端口",
        "Los puertos TCP por los que habla tu nodo Pi",
    ),
    "ports.open": ("열림", "open", "開", "开放", "abierto"),
    "ports.closed": ("닫힘", "closed", "閉", "关闭", "cerrado"),
    "ports.unknown": ("미확인", "unknown", "不明", "未知", "desconocido"),
    "ports.local": ("내부만", "local only", "内部のみ", "仅本地", "solo local"),
    "ports.required": ("필수", "required", "必須", "必需", "obligatorio"),
    "ports.count": ("{open} / {total} 열림", "{open} / {total} open", "{open} / {total} 開", "{open} / {total} 开放", "{open} / {total} abiertos"),
    "ports.requiredNote": (
        "★ 표시한 필수 포트가 닫히면 바로 알림을 보냅니다",
        "You are alerted the moment a ★ required port closes",
        "★ の必須ポートが閉じるとすぐ通知します",
        "★ 标记的必需端口一旦关闭就会立即通知",
        "Se avisa en cuanto se cierra un puerto ★ obligatorio",
    ),
    "ports.tip": (
        "포트가 닫혀 있다면 공유기 포트 포워딩과 Pi Node 실행 상태를 확인하세요",
        "If a port is closed, check your router's port forwarding and that Pi Node is running",
        "ポートが閉じている場合は、ルーターのポート転送とPi Nodeの稼働を確認してください",
        "若端口关闭，请检查路由器端口映射以及 Pi Node 是否在运行",
        "Si un puerto está cerrado, revisa el reenvío de puertos del router y que Pi Node esté en marcha",
    ),
    "ports.checkedVia": ("확인 경로", "Checked via", "確認経路", "检查路径", "Comprobado vía"),

    # ---------- node API ----------
    "node.title": ("노드 API · 동기화", "Node API & sync", "ノードAPI・同期", "节点 API · 同步", "API del nodo y sincronización"),
    "node.subtitle": (
        "Horizon / Stellar API 응답과 네트워크 블록 따라잡기",
        "Horizon / Stellar API answer and how far behind the chain you are",
        "Horizon / Stellar APIの応答とチェーンへの追従状況",
        "Horizon / Stellar API 响应与区块同步进度",
        "Respuesta de Horizon / Stellar API y cuánto va por detrás de la cadena",
    ),
    "node.url": ("주소", "Endpoint", "アドレス", "地址", "Dirección"),
    "node.reachable": ("응답", "answering", "応答あり", "有响应", "responde"),
    "node.unreachable": ("응답 없음", "no answer", "応答なし", "无响应", "sin respuesta"),
    "node.horizon": ("Horizon 버전", "Horizon version", "Horizonバージョン", "Horizon 版本", "Versión de Horizon"),
    "node.core": ("Core 버전", "Core version", "Coreバージョン", "Core 版本", "Versión de Core"),
    "node.local": ("내 원장", "My ledger", "自分の台帳", "本地账本", "Mi libro"),
    "node.network": ("네트워크 원장", "Network ledger", "ネットワーク台帳", "网络账本", "Libro de la red"),
    "node.lag": ("차이", "Behind", "差", "差距", "Retraso"),
    "node.lagValue": ("{n} 블록", "{n} ledgers", "{n} ブロック", "{n} 个账本", "{n} bloques"),
    "node.lagOk": ("네트워크와 같은 높이", "level with the network", "ネットワークと同じ高さ", "与网络同高", "al mismo nivel que la red"),
    "node.syncOk": ("동기화 정상", "in sync", "同期OK", "同步正常", "sincronizado"),
    "node.syncStalled": ("동기화 지연", "out of sync", "同期遅れ", "同步滞后", "desincronizado"),
    "node.maxLag": ("경고 기준", "Alert above", "警告しきい値", "告警阈值", "Aviso si supera"),
    "node.closedAt": ("마지막 블록", "Latest block", "最新ブロック", "最新区块", "Último bloque"),
    "node.help": (
        "Pi Node가 실행 중인지, 주소가 맞는지 확인하세요 (도커 설치라면 host.docker.internal:31401)",
        "Check that Pi Node is running and the address is right (with Docker use host.docker.internal:31401)",
        "Pi Nodeが稼働しているか、アドレスが正しいか確認してください（Dockerならhost.docker.internal:31401）",
        "请确认 Pi Node 正在运行且地址正确（Docker 环境用 host.docker.internal:31401）",
        "Comprueba que Pi Node está en marcha y la dirección es correcta (con Docker usa host.docker.internal:31401)",
    ),
    "node.noLedger": ("원장 번호를 읽지 못했습니다", "ledger height unavailable", "台帳番号を取得できません", "无法读取账本高度", "altura del libro no disponible"),
    "node.syncUnknown": ("동기화 확인 불가", "sync unknown", "同期を確認できません", "无法确认同步", "sincronización desconocida"),
    "node.syncUnknownHelp": (
        "공개 Horizon에 닿지 못해 비교하지 못했습니다. 인터넷 연결을 확인하세요.",
        "The public Horizon could not be reached, so sync was not compared. Check the internet connection.",
        "公開Horizonに接続できず比較できませんでした。インターネット接続を確認してください。",
        "无法连接公共 Horizon，未能对比。请检查网络连接。",
        "No se pudo alcanzar el Horizon público, así que no se comparó. Revisa la conexión a internet.",
    ),

    # ---------- resources ----------
    "res.title": ("시스템 리소스", "System resources", "システムリソース", "系统资源", "Recursos del sistema"),
    "res.subtitle": (
        "노드가 돌아가는 이 PC의 CPU · 메모리 · 디스크",
        "CPU, memory and disk of the machine running the node",
        "ノードが動くこのPCのCPU・メモリ・ディスク",
        "运行节点的这台电脑的 CPU · 内存 · 磁盘",
        "CPU, memoria y disco del equipo que ejecuta el nodo",
    ),
    "res.cpu": ("CPU", "CPU", "CPU", "CPU", "CPU"),
    "res.mem": ("메모리", "Memory", "メモリ", "内存", "Memoria"),
    "res.disk": ("디스크", "Disk", "ディスク", "磁盘", "Disco"),
    "res.load": ("부하", "Load", "負荷", "负载", "Carga"),
    "res.cores": ("{n} 코어", "{n} cores", "{n} コア", "{n} 核", "{n} núcleos"),
    "res.detail": ("{used} / {total}", "{used} / {total}", "{used} / {total}", "{used} / {total}", "{used} / {total}"),
    "res.alertAt": ("경고 {pct}%", "alert at {pct}%", "警告 {pct}%", "告警 {pct}%", "aviso al {pct}%"),

    # ---------- uptime ----------
    "up.title": ("가동률 타임라인", "Uptime timeline", "稼働率タイムライン", "在线率时间线", "Línea de actividad"),
    "up.subtitle": (
        "24시간 · 7일 동안의 정상/장애 비율",
        "Healthy vs. failed time over 24 hours and 7 days",
        "24時間・7日間の正常/障害の割合",
        "24 小时 · 7 天的正常与故障比例",
        "Tiempo correcto frente a fallos en 24 h y 7 días",
    ),
    "up.h24": ("24시간", "24 hours", "24時間", "24 小时", "24 horas"),
    "up.d7": ("7일", "7 days", "7日", "7 天", "7 días"),
    "up.pct": ("{pct}% 가동", "{pct}% uptime", "稼働 {pct}%", "在线 {pct}%", "{pct}% activo"),
    "up.samples": ("{n}회 측정", "{n} samples", "{n}回測定", "{n} 次采样", "{n} muestras"),
    "up.empty": (
        "아직 측정값이 없습니다 — 첫 점검을 기다리는 중입니다",
        "No samples yet — waiting for the first check",
        "まだ測定値がありません — 最初の確認を待っています",
        "暂无采样数据 — 正在等待首次检查",
        "Aún no hay muestras — esperando la primera comprobación",
    ),
    "up.legendOk": ("정상", "healthy", "正常", "正常", "correcto"),
    "up.legendWarn": ("일부 장애", "partial", "一部障害", "部分故障", "parcial"),
    "up.legendDown": ("장애", "failed", "障害", "故障", "fallo"),
    "up.legendNone": ("측정 없음", "no data", "測定なし", "无数据", "sin datos"),

    # ---------- alerts ----------
    "al.title": ("즉시 알림", "Instant alerts", "即時通知", "即时通知", "Avisos inmediatos"),
    "al.subtitle": (
        "장애와 복구를 텔레그램 · 디스코드 · 웹훅으로 바로 받습니다",
        "Failures and recoveries straight to Telegram, Discord or your own webhook",
        "障害と復旧をTelegram・Discord・Webhookへ即送信",
        "故障与恢复即时发送到 Telegram · Discord · Webhook",
        "Fallos y recuperaciones a Telegram, Discord o tu webhook",
    ),
    "al.telegram": ("텔레그램", "Telegram", "Telegram", "Telegram", "Telegram"),
    "al.discord": ("디스코드 웹훅", "Discord webhook", "Discord Webhook", "Discord Webhook", "Webhook de Discord"),
    "al.custom": ("커스텀 웹훅", "Custom webhook", "カスタムWebhook", "自定义 Webhook", "Webhook propio"),
    "al.configured": ("설정됨", "configured", "設定済み", "已设置", "configurado"),
    "al.notConfigured": ("설정 안 됨", "not set", "未設定", "未设置", "sin configurar"),
    "al.testOk": ("테스트 발송 성공", "Test delivered", "テスト送信成功", "测试发送成功", "Prueba entregada"),
    "al.testFail": ("테스트 발송 실패", "Test failed", "テスト送信失敗", "测试发送失败", "La prueba falló"),
    "al.repeat": ("같은 장애 재알림", "Repeat a lasting failure", "継続障害の再通知", "持续故障重复提醒", "Repetir un fallo persistente"),
    "al.repeatValue": ("{n}분 마다", "every {n} min", "{n}分ごと", "每 {n} 分钟", "cada {n} min"),
    "al.repeatOff": ("재알림 없음", "no repeat", "再通知なし", "不重复", "sin repetir"),
    "al.lastSent": ("최근 알림", "Last alert", "最近の通知", "最近通知", "Último aviso"),
    "al.never": ("아직 없음", "none yet", "まだなし", "暂无", "aún no"),
    "al.alertLang": ("알림 언어", "Alert language", "通知の言語", "通知语言", "Idioma del aviso"),
    "al.help": (
        "토큰과 웹훅 주소는 이 PC에만 저장되고 화면에는 가려서 표시됩니다",
        "Tokens and webhook URLs stay on this machine and are shown masked",
        "トークンとWebhook URLはこのPCにのみ保存され、画面では伏せて表示されます",
        "令牌与 Webhook 地址仅保存在本机，界面上以掩码显示",
        "Los tokens y las URL de webhook se guardan solo en este equipo y se muestran enmascarados",
    ),
    "al.channel": ("채널", "Channel", "チャンネル", "渠道", "Canal"),
    "al.result": ("결과", "Result", "結果", "结果", "Resultado"),
    "al.http": ("HTTP {code}", "HTTP {code}", "HTTP {code}", "HTTP {code}", "HTTP {code}"),
    "al.error": ("오류", "Error", "エラー", "错误", "Error"),
    "al.triggerDown": ("장애 발생 · 포트 닫힘 · 동기화 멈춤", "failure · port closed · sync stalled",
                       "障害・ポート閉塞・同期停止", "故障 · 端口关闭 · 同步停止", "fallo · puerto cerrado · sincronización detenida"),
    "al.triggerUp": ("복구", "recovery", "復旧", "恢复", "recuperación"),
    "al.triggerHigh": ("리소스 경고", "resource alert", "リソース警告", "资源告警", "aviso de recursos"),

    # ---------- events ----------
    "ev.title": ("최근 장애 · 복구 기록", "Recent failures and recoveries", "最近の障害・復旧", "最近的故障与恢复", "Fallos y recuperaciones recientes"),
    "ev.subtitle": (
        "상태가 바뀐 순간만 기록합니다",
        "Only the moments the state actually changed",
        "状態が変わった瞬間だけ記録します",
        "只记录状态发生变化的时刻",
        "Solo los momentos en que cambió el estado",
    ),
    "ev.empty": ("기록이 없습니다", "Nothing yet", "記録はありません", "暂无记录", "Sin registros"),
    "ev.portClosed": ("포트 {port} 닫힘", "port {port} closed", "ポート {port} 閉塞", "端口 {port} 关闭", "puerto {port} cerrado"),
    "ev.portOpened": ("포트 {port} 복구", "port {port} back open", "ポート {port} 復旧", "端口 {port} 恢复", "puerto {port} abierto de nuevo"),
    "ev.portLocal": ("포트 {port} 내부에서만 열림", "port {port} reachable only locally", "ポート {port} は内部のみ", "端口 {port} 仅本地可达", "puerto {port} solo accesible en local"),
    "ev.nodeDown": ("노드 API 응답 없음", "node API not answering", "ノードAPI応答なし", "节点 API 无响应", "la API del nodo no responde"),
    "ev.nodeUp": ("노드 API 복구", "node API answering again", "ノードAPI復旧", "节点 API 恢复", "la API del nodo responde otra vez"),
    "ev.syncStalled": ("동기화 지연 ({lag} 블록)", "sync stalled ({lag} behind)", "同期遅れ（{lag} ブロック）", "同步滞后（{lag} 个账本）", "sincronización retrasada ({lag} por detrás)"),
    "ev.syncRecovered": ("동기화 정상화", "back in sync", "同期が正常に戻りました", "同步恢复正常", "sincronización recuperada"),
    "ev.cpuHigh": ("CPU {pct}%", "CPU at {pct}%", "CPU {pct}%", "CPU {pct}%", "CPU al {pct}%"),
    "ev.memHigh": ("메모리 {pct}%", "memory at {pct}%", "メモリ {pct}%", "内存 {pct}%", "memoria al {pct}%"),
    "ev.diskHigh": ("디스크 {pct}%", "disk at {pct}%", "ディスク {pct}%", "磁盘 {pct}%", "disco al {pct}%"),
    "ev.resourceOk": ("리소스 사용률 정상화", "resource use back to normal", "リソース使用率が正常化", "资源使用率恢复正常", "uso de recursos normalizado"),
    "ev.started": ("감시 시작", "monitor started", "監視を開始", "开始监控", "monitor iniciado"),
    "ev.test": ("테스트 알림", "test alert", "テスト通知", "测试通知", "aviso de prueba"),
    "ev.sevInfo": ("정보", "info", "情報", "信息", "info"),
    "ev.sevWarn": ("경고", "warning", "警告", "警告", "aviso"),
    "ev.sevCritical": ("심각", "critical", "重大", "严重", "crítico"),
    "ev.time": ("시각", "When", "時刻", "时间", "Cuándo"),
    "ev.kind": ("내용", "What happened", "内容", "内容", "Qué pasó"),

    # ---------- settings ----------
    "set.title": ("설정", "Settings", "設定", "设置", "Ajustes"),
    "set.subtitle": (
        "저장하면 다음 점검부터 바로 적용됩니다",
        "Saved values apply from the next check",
        "保存すると次の確認から反映されます",
        "保存后从下次检查开始生效",
        "Los valores guardados se aplican desde la próxima comprobación",
    ),
    "set.nodeName": ("노드 이름", "Node name", "ノード名", "节点名称", "Nombre del nodo"),
    "set.nodeUrl": ("노드 API 주소", "Node API endpoint", "ノードAPIアドレス", "节点 API 地址", "Dirección de la API del nodo"),
    "set.portRange": ("감시 포트 범위", "Port range", "監視ポート範囲", "监控端口范围", "Rango de puertos"),
    "set.requiredPorts": ("필수 포트 (쉼표)", "Required ports (comma)", "必須ポート（カンマ区切り）", "必需端口（逗号分隔）", "Puertos obligatorios (coma)"),
    "set.requiredHelp": (
        "이 포트들이 닫히면 알림을 보냅니다. Pi Node 기본값은 31400,31401 입니다.",
        "These are the ports you get alerted about. Pi Node's defaults are 31400,31401.",
        "このポートが閉じると通知します。Pi Nodeの既定値は31400,31401です。",
        "这些端口关闭时会通知。Pi Node 默认为 31400、31401。",
        "Se avisa cuando estos puertos se cierran. Los valores por defecto de Pi Node son 31400 y 31401.",
    ),
    "set.interval": ("점검 주기", "Check interval", "確認間隔", "检查间隔", "Intervalo"),
    "set.intervalHelp": (
        "짧을수록 빨리 잡지만 그만큼 자주 확인합니다",
        "Shorter catches trouble sooner but checks more often",
        "短いほど早く気づきますが確認回数が増えます",
        "越短发现越快，但检查次数更多",
        "Más corto detecta antes, pero comprueba más a menudo",
    ),
    "set.network": ("네트워크", "Network", "ネットワーク", "网络", "Red"),
    "set.networkHelp": (
        "동기화 비교에 쓰는 공개 Horizon 네트워크입니다",
        "The public Horizon network used to measure sync",
        "同期の比較に使う公開Horizonネットワークです",
        "用于对比同步进度的公共 Horizon 网络",
        "La red Horizon pública con la que se mide la sincronización",
    ),
    "set.reference": ("참조 Horizon 주소 (선택)", "Reference Horizon (optional)", "参照Horizon（任意）", "参考 Horizon（可选）", "Horizon de referencia (opcional)"),
    "set.referenceHelp": (
        "비워 두면 공식 Pi Horizon을 기준으로 동기화를 비교합니다",
        "Leave blank to compare against the official Pi Horizon",
        "空欄なら公式Pi Horizonを基準に比較します",
        "留空则以官方 Pi Horizon 为基准对比",
        "Déjalo vacío para comparar con el Horizon oficial de Pi",
    ),
    "set.ipOverride": ("공인 IP 직접 입력", "Public IP override", "公開IPの手動指定", "手动指定公网 IP", "IP pública manual"),
    "set.ipOverrideHelp": (
        "비워 두면 자동으로 감지합니다. 포트 점검 대상 주소입니다.",
        "Leave blank to detect it automatically. Ports are checked at this address.",
        "空欄なら自動検出します。ポート確認の対象アドレスです。",
        "留空则自动检测。端口检查针对该地址。",
        "Déjalo vacío para detectarla. Los puertos se comprueban en esta dirección.",
    ),
    "set.syncMax": ("동기화 경고 기준 (블록)", "Sync alert threshold (ledgers)", "同期警告のしきい値（ブロック）", "同步告警阈值（账本）", "Umbral de sincronización (bloques)"),
    "set.thresholds": ("리소스 경고 기준 (%)", "Resource alert thresholds (%)", "リソース警告しきい値 (%)", "资源告警阈值 (%)", "Umbrales de recursos (%)"),
    "set.telegramToken": ("텔레그램 봇 토큰", "Telegram bot token", "Telegramボットトークン", "Telegram 机器人令牌", "Token del bot de Telegram"),
    "set.telegramChat": ("텔레그램 chat ID", "Telegram chat ID", "TelegramチャットID", "Telegram 会话 ID", "Chat ID de Telegram"),
    "set.discord": ("디스코드 웹훅 URL", "Discord webhook URL", "Discord Webhook URL", "Discord Webhook URL", "URL del webhook de Discord"),
    "set.custom": ("커스텀 웹훅 URL", "Custom webhook URL", "カスタムWebhook URL", "自定义 Webhook URL", "URL del webhook propio"),
    "set.repeat": ("재알림 간격 (분)", "Repeat interval (min)", "再通知の間隔（分）", "重复提醒间隔（分钟）", "Intervalo de repetición (min)"),
    "set.links": ("연결 링크", "Links", "リンク", "链接", "Enlaces"),
    "set.shop": ("ZeroFee Local Shop", "ZeroFee Local Shop", "ZeroFee Local Shop", "ZeroFee Local Shop", "ZeroFee Local Shop"),
    "set.tip": ("Tip Jar (Ko-fi)", "Tip jar (Ko-fi)", "Tip Jar (Ko-fi)", "Tip Jar (Ko-fi)", "Bote de propinas (Ko-fi)"),
    "set.banner": ("Banner (Fiverr)", "Banner (Fiverr)", "Banner (Fiverr)", "Banner (Fiverr)", "Banner (Fiverr)"),
    "set.saved": ("저장했습니다", "Saved", "保存しました", "已保存", "Guardado"),
    "set.secretClear": ("저장된 값 삭제", "Remove saved value", "保存した値を削除", "删除已保存的值", "Eliminar el valor guardado"),
    "set.saveFail": ("저장하지 못했습니다", "Could not save", "保存できませんでした", "保存失败", "No se pudo guardar"),
    "set.secretKeep": (
        "비워 두면 기존 값을 그대로 씁니다",
        "Leave blank to keep the current value",
        "空欄なら現在の値を使います",
        "留空则沿用当前值",
        "Déjalo vacío para mantener el valor actual",
    ),
    "set.invalidPorts": (
        "포트 범위를 확인하세요 (예: 31400-31409)",
        "Check the port range (for example 31400-31409)",
        "ポート範囲を確認してください（例: 31400-31409）",
        "请检查端口范围（例如 31400-31409）",
        "Revisa el rango de puertos (por ejemplo 31400-31409)",
    ),
    "set.invalidUrl": (
        "http:// 또는 https:// 로 시작하는 주소를 넣어 주세요",
        "Use an address starting with http:// or https://",
        "http:// または https:// で始まるアドレスを入力してください",
        "请填写以 http:// 或 https:// 开头的地址",
        "Usa una dirección que empiece por http:// o https://",
    ),
    "set.invalidNumber": (
        "숫자만 넣어 주세요",
        "Numbers only, please",
        "数字のみ入力してください",
        "请只填写数字",
        "Solo números, por favor",
    ),
    "set.tgHelp": (
        "@BotFather 로 봇을 만들고 토큰을, @userinfobot 으로 chat ID를 확인하세요",
        "Create a bot with @BotFather for the token, and read your chat ID from @userinfobot",
        "@BotFather でボットを作り、chat ID は @userinfobot で確認できます",
        "用 @BotFather 创建机器人获取令牌，用 @userinfobot 查询 chat ID",
        "Crea un bot con @BotFather para el token y mira tu chat ID con @userinfobot",
    ),

    # ---------- footer ----------
    "foot.tagline": (
        "노드가 멈추는 순간을 놓치지 않도록, 이 PC에서 24시간 지켜봅니다",
        "Watching your node around the clock, right here on this machine",
        "ノードが止まる瞬間を逃さないよう、このPCで24時間見守ります",
        "在这台电脑上 24 小时守候，不错过节点中断的瞬间",
        "Vigilando tu nodo sin descanso, aquí mismo en este equipo",
    ),
    "foot.shop": ("ZeroFee Local Shop — π로 파는 내 가게", "ZeroFee Local Shop — your own π storefront",
                  "ZeroFee Local Shop — πで売る自分の店", "ZeroFee Local Shop — 用 π 出售的自有商店",
                  "ZeroFee Local Shop — tu tienda que cobra en π"),
    "foot.tip": ("개발자에게 커피 한 잔", "Buy the maker a coffee", "開発者にコーヒーを一杯", "请开发者喝杯咖啡", "Invita un café al creador"),
    "foot.banner": ("AI 숏폼 · 홍보 영상 제작", "AI shorts & promo videos", "AIショート・プロモ動画制作", "AI 短视频 · 宣传片制作", "Vídeos cortos y promos con IA"),
    "foot.powered": ("PiNode Guard v{version} · Studio Lim AI", "PiNode Guard v{version} · Studio Lim AI",
                     "PiNode Guard v{version} · Studio Lim AI", "PiNode Guard v{version} · Studio Lim AI",
                     "PiNode Guard v{version} · Studio Lim AI"),
    "foot.privacy": (
        "측정값은 이 PC 밖으로 나가지 않습니다. 알림을 켠 경우에만 메시지를 보냅니다.",
        "Measurements never leave this machine. Messages go out only when you turn alerts on.",
        "測定値はこのPCの外に出ません。通知を有効にしたときだけ送信します。",
        "测量数据不会离开本机。仅在开启通知时才会发送消息。",
        "Las mediciones no salen de este equipo. Solo se envían mensajes si activas los avisos.",
    ),
    "foot.settings": ("설정에서 링크 변경", "Change links in Settings", "設定でリンク変更", "在设置中修改链接", "Cambiar enlaces en Ajustes"),
    "foot.installed": ("이 앱은 이 PC에서만 동작합니다", "This app runs only on this machine", "このアプリはこのPCだけで動きます", "此应用仅在本机运行", "Esta app solo funciona en este equipo"),

    # ---------- quick fix guide ----------
    "guide.title": (
        "원클릭 빠른 해결 가이드", "One-click quick fix guide", "ワンクリック クイック解決ガイド",
        "一键快速修复指南", "Guía rápida de solución en un clic",
    ),
    "guide.subtitle": (
        "아래 3단계를 순서대로 확인하면 대부분 해결됩니다",
        "Follow these 3 steps in order — they fix most cases",
        "次の3ステップを順に確認すれば、ほとんど解決します",
        "按顺序检查以下 3 步，大多数情况都能解决",
        "Sigue estos 3 pasos en orden: resuelven la mayoría de los casos",
    ),
    "guide.detected": (
        "감지된 문제", "Detected issue", "検出された問題", "检测到的问题", "Problema detectado",
    ),
    "guide.issuePorts": (
        "필수 포트 {ports} 가 닫혀 있습니다",
        "Required port(s) {ports} are closed",
        "必須ポート {ports} が閉じています",
        "必需端口 {ports} 已关闭",
        "El puerto o puertos obligatorios {ports} están cerrados",
    ),
    "guide.issueNode": (
        "노드 API({url})가 응답하지 않습니다",
        "The node API ({url}) is not answering",
        "ノードAPI（{url}）が応答しません",
        "节点 API（{url}）无响应",
        "La API del nodo ({url}) no responde",
    ),
    "guide.step1Title": (
        "① Pi Desktop · Docker 컨테이너 실행 확인",
        "① Check Pi Desktop / Docker containers are running",
        "① Pi Desktop・Dockerコンテナの起動を確認",
        "① 检查 Pi Desktop / Docker 容器是否在运行",
        "① Comprueba que Pi Desktop / los contenedores Docker estén en marcha",
    ),
    "guide.step1Body": (
        "Pi Desktop이 열려 있고 Pi Node(Pi Network / stellar-core 컨테이너)가 실행 중인지 확인하세요. "
        "Docker Desktop을 쓴다면 컨테이너 목록에서 멈춘 컨테이너를 시작하세요.",
        "Make sure Pi Desktop is open and the Pi Node containers (Pi Network / stellar-core) are "
        "running. On Docker Desktop, start any container that is stopped.",
        "Pi Desktop が開いていて、Pi Node（Pi Network / stellar-core コンテナ）が稼働しているか"
        "確認してください。Docker Desktop では停止中のコンテナを開始してください。",
        "确认 Pi Desktop 已打开，并且 Pi Node（Pi Network / stellar-core 容器）正在运行。"
        "使用 Docker Desktop 时，请启动已停止的容器。",
        "Comprueba que Pi Desktop esté abierto y que los contenedores de Pi Node (Pi Network / "
        "stellar-core) estén en marcha. En Docker Desktop, inicia cualquier contenedor detenido.",
    ),
    "guide.step2Title": (
        "② 공유기 TCP 31400-31409 포트포워딩 · Windows 방화벽 인바운드 허용",
        "② Router TCP 31400-31409 port forwarding · Windows firewall inbound rule",
        "② ルーターの TCP 31400-31409 ポート転送・Windows ファイアウォールの受信許可",
        "② 路由器 TCP 31400-31409 端口映射 · Windows 防火墙入站允许",
        "② Reenvío de puertos TCP 31400-31409 en el router · regla de entrada en el firewall de Windows",
    ),
    "guide.step2Body": (
        "공유기 설정에서 TCP 31400-31409를 이 PC의 내부 IP로 포트포워딩하고, Windows 보안 → "
        "방화벽 및 네트워크 보호 → 고급 설정 → 인바운드 규칙에서 TCP 31400-31409를 허용하세요.",
        "In your router, forward TCP 31400-31409 to this PC's local IP. Then in Windows Security → "
        "Firewall & network protection → Advanced settings → Inbound Rules, allow TCP 31400-31409.",
        "ルーターで TCP 31400-31409 をこのPCのローカルIPへポート転送し、Windows セキュリティ → "
        "ファイアウォールとネットワーク保護 → 詳細設定 → 受信の規則 で TCP 31400-31409 を許可してください。",
        "在路由器中把 TCP 31400-31409 映射到这台电脑的局域网 IP，然后在 Windows 安全中心 → "
        "防火墙和网络保护 → 高级设置 → 入站规则 中允许 TCP 31400-31409。",
        "En el router, redirige TCP 31400-31409 a la IP local de este equipo. Después, en Seguridad "
        "de Windows → Firewall y protección de red → Configuración avanzada → Reglas de entrada, "
        "permite TCP 31400-31409.",
    ),
    "guide.step3Title": (
        "③ SoloHost Docker 환경에서 NODE_API_URL 확인",
        "③ Check NODE_API_URL in the SoloHost Docker setup",
        "③ SoloHost の Docker 環境で NODE_API_URL を確認",
        "③ 在 SoloHost Docker 环境中确认 NODE_API_URL",
        "③ Comprueba NODE_API_URL en el entorno Docker de SoloHost",
    ),
    "guide.step3Body": (
        "SoloHost의 Docker 환경에서는 노드 API 주소가 http://host.docker.internal:31401 이어야 합니다. "
        "대시보드 설정 → 노드 API 주소에서 확인하고 저장하세요.",
        "In SoloHost's Docker environment the node API address must be "
        "http://host.docker.internal:31401. Check it in Settings → Node API endpoint and save.",
        "SoloHost の Docker 環境では、ノードAPIアドレスを http://host.docker.internal:31401 にする"
        "必要があります。設定 → ノードAPIアドレス で確認して保存してください。",
        "在 SoloHost 的 Docker 环境中，节点 API 地址必须是 http://host.docker.internal:31401。"
        "请在设置 → 节点 API 地址 中确认并保存。",
        "En el entorno Docker de SoloHost la dirección de la API del nodo debe ser "
        "http://host.docker.internal:31401. Compruébala en Ajustes → Dirección de la API del nodo y guarda.",
    ),
    "guide.copy": (
        "가이드 복사", "Copy guide", "ガイドをコピー", "复制指南", "Copiar guía",
    ),
    "guide.collapse": (
        "접기 / 펼치기", "Collapse / expand", "折りたたみ／展開", "折叠 / 展开", "Contraer / expandir",
    ),

    # ---------- errors / misc ----------
    "err.not_found": ("찾을 수 없습니다", "Not found", "見つかりません", "找不到", "No encontrado"),
    "err.server_error": ("서버 오류가 발생했습니다", "Server error", "サーバーエラーが発生しました", "服务器错误", "Error del servidor"),
    "err.bad_request": ("잘못된 요청입니다", "Bad request", "リクエストが正しくありません", "请求有误", "Solicitud incorrecta"),
    "err.bad_port_range": ("포트 범위가 올바르지 않습니다", "Invalid port range", "ポート範囲が正しくありません", "端口范围无效", "Rango de puertos no válido"),
    "err.bad_number": ("숫자가 올바르지 않습니다", "Invalid number", "数値が正しくありません", "数字无效", "Número no válido"),
    "err.no_channel": ("알림 채널이 설정되지 않았습니다", "No alert channel is configured", "通知チャンネルが未設定です", "尚未设置通知渠道", "No hay ningún canal de aviso configurado"),
    "misc.ok": ("정상", "OK", "OK", "正常", "OK"),
    "misc.fail": ("실패", "failed", "失敗", "失败", "falló"),
    "misc.loading": ("불러오는 중…", "Loading…", "読み込み中…", "加载中…", "Cargando…"),
    "misc.updated": ("방금", "just now", "たった今", "刚刚", "ahora mismo"),
    "misc.ago": ("{n}분 전", "{n} min ago", "{n}分前", "{n} 分钟前", "hace {n} min"),
    "misc.copied": ("복사했습니다", "Copied", "コピーしました", "已复制", "Copiado"),
    "misc.severity": ("심각도", "Severity", "重大度", "严重程度", "Gravedad"),
}


def t(lang: str, key: str, **variables: Any) -> str:
    """One string in one language; unknown keys fall back to English, then the key."""
    row = S.get(key)
    if row is None:
        return key
    idx = INDEX.get(lang, INDEX[DEFAULT_LANG])
    text = row[idx] if len(row) > idx else row[INDEX[DEFAULT_LANG]]
    if variables:
        try:
            return text.format(**variables)
        except (KeyError, IndexError, ValueError):
            return text
    return text


def has(key: str) -> bool:
    return key in S


_ACCEPT = re.compile(r"([a-zA-Z]{2,3})(?:[-_][a-zA-Z0-9]{2,8})?(?:;q=([0-9.]+))?")


def normalize(code: Optional[str]) -> Optional[str]:
    if not code:
        return None
    code = code.strip().lower().replace("_", "-")
    head = code.split("-")[0]
    if head in INDEX:
        return head
    if head == "jp":  # some browsers still send jp for Japanese
        return "ja"
    if head in ("zh", "cn", "tw", "hk"):
        return "zh"
    return None


def from_accept_language(header: Optional[str]) -> Optional[str]:
    """Highest-quality supported language in an Accept-Language header."""
    if not header:
        return None
    ranked: List[tuple] = []
    for pos, part in enumerate(header.split(",")):
        m = _ACCEPT.match(part.strip())
        if not m:
            continue
        code = normalize(m.group(1))
        if not code:
            continue
        try:
            q = float(m.group(2)) if m.group(2) else 1.0
        except ValueError:
            q = 1.0
        ranked.append((q, -pos, code))
    if not ranked:
        return None
    ranked.sort(reverse=True)
    return ranked[0][2]


def resolve(query_lang: Optional[str], cookie_lang: Optional[str],
            accept_language: Optional[str]) -> str:
    return (normalize(query_lang) or normalize(cookie_lang)
            or from_accept_language(accept_language) or DEFAULT_LANG)


def browser_payload() -> Dict[str, Any]:
    """The whole table, plus which languages and labels the switcher shows."""
    strings = {code: {} for code in LANGS}
    for key, row in S.items():
        for i, code in enumerate(LANGS):
            strings[code][key] = row[i]
    return {
        "langs": list(LANGS),
        "labels": LABELS,
        "default": DEFAULT_LANG,
        "strings": strings,
        "count": len(S),
    }
