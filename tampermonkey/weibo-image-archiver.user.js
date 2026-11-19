// ==UserScript==
// @name         微博图片归档助手
// @namespace    wallpaper-project.weibo-archiver
// @version      0.9.1
// @description  按月高速打包、任务计时与预计完成时间、后台运行检测及保存历史。
// @match        https://weibo.com/*
// @match        https://www.weibo.com/*
// @match        https://m.weibo.cn/*
// @run-at       document-idle
// @grant        GM_getValue
// @grant        GM_setValue
// @grant        GM_registerMenuCommand
// @grant        GM_download
// @grant        GM_xmlhttpRequest
// @connect      sinaimg.cn
// @connect      *.sinaimg.cn
// ==/UserScript==

(() => {
    'use strict';

    const HOST_ID = 'weibo-image-archiver-host';
    const SETTINGS_KEY = 'archive-settings-v1';
    const DOWNLOAD_PREFIX = 'archive-download-v1:';
    const HISTORY_PREFIX = 'archive-history-v1:';
    const ZIP_BYTE_LIMIT = 1024 * 1024 * 1024; // 单包图片预算 1 GiB，超出时自动分包。
    if (document.getElementById(HOST_ID)) return;

    const year = new Date().getFullYear();
    const defaults = {
        uid: '', startDate: `${year}-01-01`, endDate: `${year}-12-31`,
        onlyOriginal: true, maxPages: 20, stopOnOldPages: true, skipCompleted: true, filenamePrefix: '',
    };
    const stored = GM_getValue(SETTINGS_KEY, {});
    const settings = { ...defaults };
    // 仅接受已知字段，避免旧设置或损坏数据影响界面。
    if (stored && typeof stored === 'object') {
        for (const key of ['uid', 'startDate', 'endDate', 'filenamePrefix']) {
            if (typeof stored[key] === 'string') settings[key] = stored[key];
        }
        if (typeof stored.onlyOriginal === 'boolean') settings.onlyOriginal = stored.onlyOriginal;
        if (typeof stored.stopOnOldPages === 'boolean') settings.stopOnOldPages = stored.stopOnOldPages;
        if (typeof stored.skipCompleted === 'boolean') settings.skipCompleted = stored.skipCompleted;
        if (Number.isInteger(stored.maxPages) && stored.maxPages >= 1 && stored.maxPages <= 200) settings.maxPages = stored.maxPages;
    }

    function uidFromUrl(value) {
        try {
            const url = new URL(value);
            if (!['weibo.com', 'www.weibo.com', 'm.weibo.cn'].includes(url.hostname)) return '';
            // 不把详情页中的微博 ID 当成账号 UID。
            const pattern = url.hostname === 'm.weibo.cn'
                ? /^\/(?:u|profile)\/(\d+)\/?$/
                : /^\/(?:u\/)?(\d+)\/?$/;
            return url.pathname.match(pattern)?.[1] || '';
        } catch {
            return '';
        }
    }

    function parseUid(value) {
        const text = value.trim();
        return /^\d+$/.test(text) ? text : uidFromUrl(text);
    }

    const host = document.createElement('div');
    host.id = HOST_ID;
    // 使用 Shadow DOM 隔离样式，避免与微博页面相互覆盖。
    host.style.cssText = 'all:initial;position:fixed;right:16px;bottom:20px;z-index:2147483647;max-width:calc(100vw - 32px);';
    const shadow = host.attachShadow({ mode: 'open' });
    shadow.innerHTML = `
        <style>
            :host { color-scheme: light; --ink: #22342f; --muted: #687c74; --accent: #23654e; --line: #dfe8e1; }
            * { box-sizing: border-box; }
            [hidden] { display: none !important; }
            .panel { width: min(390px, calc(100vw - 32px)); max-height: calc(100dvh - 40px);
                overflow: auto; overscroll-behavior: contain; padding: 0 20px 16px;
                background: #f8faf7; color: var(--ink); border: 1px solid #ffffff;
                border-radius: 22px; box-shadow: 0 16px 60px #142d2330, 0 2px 8px #142d2314;
                font: 13px/1.6 'Microsoft YaHei', system-ui, sans-serif;
                animation: arrive .24s ease-out; scrollbar-width: thin; scrollbar-color: #bbcbbf transparent; }
            header { display: flex; align-items: center; justify-content: space-between; gap: 10px;
                position: sticky; top: 0; z-index: 2; background: #f8faf7; padding: 20px 0 12px; }
            .brand { display: flex; align-items: center; gap: 10px; }
            .mark { display: grid; place-items: center; width: 36px; height: 36px; border-radius: 12px;
                background: var(--accent); color: #fff; font-size: 19px; }
            h2 { margin: 0; font-size: 17px; letter-spacing: .03em; font-weight: 700; }
            h3 { margin: 0; font-size: 14px; }
            .subtitle, .hint { color: var(--muted); font-size: 11px; }
            .subtitle { margin: 1px 0 0; }
            p { margin: 8px 0; }
            .steps { display: flex; gap: 8px; margin: 2px 0 14px; color: #708279; font-size: 11px; }
            .step { flex: 1; border-top: 2px solid #dce7dd; padding-top: 6px; transition: color .2s, border-color .2s; }
            .step.active { color: var(--accent); border-color: var(--accent); font-weight: 700; }
            .card { background: white; border: 1px solid var(--line); padding: 14px; border-radius: 14px; margin-bottom: 10px; }
            label { display: block; margin-top: 10px; font-size: 12px; }
            .card > label:first-child { margin-top: 0; }
            input[type="text"], input[type="date"], input[type="number"], select {
                width: 100%; min-width: 0; margin-top: 5px; padding: 9px 10px; border: 1px solid var(--line);
                border-radius: 9px; font: inherit; background: #fcfdfb; color: var(--ink);
                transition: border-color .18s, box-shadow .18s; }
            input:hover, select:hover { border-color: #9db7a7; }
            input[type="checkbox"] { accent-color: var(--accent); width: 15px; height: 15px; margin: 0; flex-shrink: 0; }
            .dates { display: grid; grid-template-columns: minmax(0,1fr) minmax(0,1fr); gap: 10px; }
            .check { display: flex; align-items: center; gap: 8px; }
            button { padding: 9px 12px; min-height: 36px; border: 1px solid var(--line); border-radius: 9px;
                background: #fff; color: var(--ink); cursor: pointer; font: inherit;
                transition: background .16s, transform .16s, box-shadow .16s; }
            button:hover:not(:disabled) { background: #edf4ed; transform: translateY(-1px); }
            button:active:not(:disabled) { transform: translateY(0) scale(.98); }
            button:disabled { opacity: .48; cursor: default; }
            button:focus-visible, input:focus-visible, select:focus-visible, summary:focus-visible, a:focus-visible {
                outline: 2px solid #458d6b; outline-offset: 3px; }
            .actions { display: flex; gap: 8px; margin-top: 12px; flex-wrap: wrap; }
            .actions > button { flex: 1; }
            .primary, .launcher { background: var(--accent); color: #fff; border-color: var(--accent); }
            .primary:hover:not(:disabled), .launcher:hover { background: #194e3c; box-shadow: 0 4px 12px #23654e20; }
            .wide { width: 100%; }
            .quiet { background: transparent; font-size: 11px; padding: 5px 9px; min-height: 28px; }
            .launcher { display: flex; align-items: center; gap: 8px; border-radius: 30px; padding: 11px 17px;
                box-shadow: 0 6px 24px #142d2330; font: 13px system-ui, sans-serif; animation: arrive .2s ease-out; }
            details { border-top: 1px solid var(--line); padding-top: 9px; margin-top: 12px; }
            summary { cursor: pointer; color: var(--muted); font-size: 12px; list-style: none; display: flex; align-items: center; justify-content: space-between; }
            summary::-webkit-details-marker { display: none; }
            summary::after { content: '＋'; font-size: 16px; }
            details[open] > summary::after { content: '−'; }
            details[open] > :not(summary) { animation: arrive .2s ease-out; }
            .settings-block { border-top: 0; margin: 0; padding: 0; }
            .settings-block > summary { margin-bottom: 10px; }
            #range-label { font-size: 10px; max-width: 235px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
            .status { padding: 10px 12px; background: #edf3ec; color: #3d5b4c; border-radius: 10px;
                white-space: pre-wrap; overflow-wrap: anywhere; font-size: 12px; }
            .status.error { background: #fff0ed; color: #ab3d2c; border-left: 3px solid #d8765d; }
            .task-area { margin: 12px 0; }
            .task-head { display: flex; justify-content: space-between; align-items: center; gap: 8px; margin-bottom: 7px; }
            #task-label { font-size: 11px; font-weight: 700; color: var(--accent); }
            #transfer-speed { font-size: 10px; color: var(--muted); font-variant-numeric: tabular-nums; }
            .timing { display: grid; grid-template-columns: repeat(3,minmax(0,1fr)); gap: 7px; margin: 9px 0; }
            .timing div { padding: 7px; background: #eff4ed; border-radius: 8px; }
            #runtime-health { font-size: 11px; color: #3d5b4c; background: #edf3ec; padding: 8px 10px; border-radius: 8px; }
            #runtime-health.warning { color: #99551c; background: #fff1df; }
            .timing span { display: block; color: var(--muted); font-size: 10px; }
            .timing strong { display: block; font-size: 11px; font-variant-numeric: tabular-nums; overflow-wrap: anywhere; }
            #runtime-health { color: #487057; font-size: 10px; margin: 6px 0 9px; }
            #runtime-health.warning { color: #986327; }
            #stop { color: #a94231; border-color: #e5c7bf; }
            .progress { height: 4px; border-radius: 5px; overflow: hidden; background: #dce8dd; margin-bottom: 9px; }
            #progress-fill { height: 100%; width: 0; background: #3e8364; border-radius: inherit; transition: width .3s ease; }
            .progress.busy #progress-fill { width: 35% !important; animation: travel 1.3s ease-in-out infinite; }
            .stats { display: grid; grid-template-columns: repeat(3,1fr); gap: 8px; margin: 12px 0; }
            .stat { padding: 9px; background: #f2f6f0; border-radius: 10px; }
            .stat strong { display: block; font-size: 22px; font-variant-numeric: tabular-nums; line-height: 1.3; }
            .stat span { font-size: 10px; color: var(--muted); }
            #batch-summary, #media-summary { white-space: pre-line; }
            #media-list { max-height: 340px; overflow: auto; scrollbar-width: thin; }
            .media-row { padding: 11px 0; border-bottom: 1px solid var(--line); overflow-wrap: anywhere; }
            .media-row p { margin: 4px 0; white-space: pre-line; font-size: 11px; color: var(--muted); }
            .media-row select { font-size: 11px; margin-bottom: 8px; }
            .media-row button { font-size: 11px; padding: 5px 8px; }
            #report { max-height: 380px; overflow: auto; margin-top: 10px; background: #fff; border: 1px solid var(--line); }
            #history-list { max-height: 300px; overflow: auto; margin-top: 8px; }
            #report-details { margin-bottom: 12px; }
            .footer { display: flex; justify-content: space-between; color: #7d8c83; font-size: 10px; margin-top: 12px; }
            a { color: var(--accent); text-underline-offset: 3px; }
            @keyframes arrive { from { opacity: 0; transform: translateY(7px); } to { opacity: 1; transform: translateY(0); } }
            @keyframes travel { 0% { transform: translateX(-100%); } 100% { transform: translateX(390%); } }
            @media (max-width: 420px) { .panel { padding: 0 14px 12px; } input[type="date"] { font-size: 11px; padding: 9px 5px; } }
            @media (prefers-reduced-motion: reduce) { *, *::before, *::after { animation: none !important; transition: none !important; } }
        </style>
        <button class="launcher" hidden aria-label="打开微博归档面板">▧ 微博归档 <span id="launcher-state"></span></button>
        <section class="panel" aria-label="微博图片归档设置">
            <header><div class="brand"><span class="mark" aria-hidden="true">▧</span><div><h2>微博归档</h2><p class="subtitle">把喜欢的瞬间，好好收藏。</p></div></div><button id="collapse" class="quiet" aria-label="收起面板">收起 ↘</button></header>
            <nav class="steps" aria-label="归档流程"><span id="step-settings" class="step active">01 设置</span><span id="step-scan" class="step">02 扫描</span><span id="step-download" class="step">03 下载</span></nav>
            <details id="settings-details" class="settings-block" open><summary>归档范围 <span id="range-label">账号与日期</span></summary>
            <form class="card">
                <label>账号 UID 或主页链接
                    <input id="uid" type="text" placeholder="数字 UID 或 https://weibo.com/u/…" autocomplete="off" required>
                </label>
                <div class="dates">
                    <label>开始日期<input id="start" type="date" required></label>
                    <label>结束日期<input id="end" type="date" required></label>
                </div>
                <label class="check"><input id="original" type="checkbox">仅归档原创微博</label>
                <details id="advanced"><summary>高级设置与工具</summary>
                    <label class="check"><input id="old-stop" type="checkbox">连续 3 页早于起始日期时停止</label>
                    <label>最多扫描页数（1—200）<input id="pages" type="number" min="1" max="200" step="1" required></label>
                    <label>文件命名前缀（留空使用微博名）<input id="filename-prefix" type="text" maxlength="40" placeholder="例如：赵今麦angel"></label>
                    <div class="actions"><button id="detect" type="button">重新识别</button><button id="save" type="submit">保存设置</button><button id="probe" type="button">首页探测</button></div>
                    <p class="hint">页间等待 2.5—3 秒；请仅在一个标签页执行。</p>
                </details>
                <div class="actions"><button id="scan" class="primary" type="button">开始扫描</button></div>
            </form></details>
            <div class="task-area"><div class="task-head"><span id="task-label">准备就绪</span><span id="transfer-speed" hidden></span><button id="stop" class="quiet" type="button" disabled hidden>停止任务</button></div>
                <div id="progress-track" class="progress" hidden role="progressbar" aria-label="任务进度"><div id="progress-fill"></div></div>
                <div id="task-timing" class="timing" hidden>
                    <div><span>已用时间</span><strong id="task-elapsed">00:00:00</strong></div>
                    <div><span id="remaining-label">预计剩余</span><strong id="task-remaining">计算中</strong></div>
                    <div><span id="finish-label">预计完成（北京时间）</span><strong id="task-finish">计算中</strong></div>
                </div>
                <p id="runtime-health" role="status" aria-live="polite" hidden></p>
                <div class="status" role="status" aria-live="polite"></div>
            </div>
            <section id="media-panel" class="card" hidden>
                <h3>准备收藏</h3>
                <div class="stats"><div class="stat"><strong id="stat-posts">0</strong><span>含图微博</span></div><div class="stat"><strong id="stat-images">0</strong><span>可下载图片</span></div><div class="stat"><strong id="stat-pending">0</strong><span>本轮待下载</span></div></div>
                <label class="check"><input id="skip-completed" type="checkbox">跳过历史已保存（含 ZIP）</label>
                <p id="batch-summary" class="hint"></p>
                <button id="download-all" class="primary wide" type="button">批量下载</button>
                <button id="download-dates" class="wide" style="margin-top:8px" type="button">按月份打包 ZIP</button>
                <p class="hint">每月一个 ZIP，过大时自动分包；年月文件夹内直接放图片。</p>
                <details id="single-details"><summary>单帖核对与重新下载</summary>
                <label>选择已扫描的含图微博<select id="post-select"></select></label>
                <p id="media-summary" class="hint"></p>
                <button id="download-post" type="button">下载本帖全部图片</button>
                <p class="hint">文件丢失可单张重下。资源为大图候选，保存位置由浏览器决定。</p>
                <div id="media-list"></div>
                </details>
            </section>
            <details id="report-details" hidden><summary>查看全部命中与逐页记录</summary><div id="report" class="status" hidden></div></details>
            <details id="history-details"><summary>保存历史</summary><button id="history-refresh" class="wide" type="button">查看当前账号历史</button><p class="hint">记录保存在本机脚本中，包含图片及 ZIP；不会检查磁盘文件是否仍存在。</p><div id="history-list" class="status"></div></details>
            <div class="footer"><span>本地保存 · 刷新后需重新扫描</span><span>v0.9.1</span></div>
        </section>`;
    document.body.append(host);

    const $ = (selector) => shadow.querySelector(selector);
    const uidInput = $('#uid');
    const startInput = $('#start');
    const endInput = $('#end');
    let activeRequest = null;
    let activeMode = '';
    let mediaPosts = [];
    let selectedMedia = null;
    const historyCache = new Map();
    let transfer = null, transferSequence = 0;
    let taskWatch = null;
    uidInput.value = settings.uid;
    startInput.value = settings.startDate;
    endInput.value = settings.endDate;
    $('#original').checked = settings.onlyOriginal;
    $('#pages').value = String(settings.maxPages);
    $('#old-stop').checked = settings.stopOnOldPages;
    $('#skip-completed').checked = settings.skipCompleted;
    $('#filename-prefix').value = settings.filenamePrefix;

    function duration(milliseconds) {
        const seconds = Math.max(0, Math.floor(milliseconds / 1000));
        return [Math.floor(seconds / 3600), Math.floor(seconds / 60) % 60, seconds % 60]
            .map((part) => String(part).padStart(2, '0')).join(':');
    }

    function beijingTime(timestamp) {
        return new Intl.DateTimeFormat('zh-CN', { timeZone: 'Asia/Shanghai', month: '2-digit', day: '2-digit',
            hour: '2-digit', minute: '2-digit', second: '2-digit', hourCycle: 'h23' }).format(new Date(timestamp));
    }

    function taskActivity() {
        if (taskWatch && !taskWatch.finishedAt) taskWatch.lastProgressAt = Date.now();
    }

    function taskPhase(phase) {
        if (!taskWatch || taskWatch.finishedAt) return;
        taskWatch.phase = phase;
        taskActivity();
        updateTaskWatch();
    }

    function taskWork(completed, total, basis = 'images') {
        if (!taskWatch || taskWatch.finishedAt) return;
        if (completed > taskWatch.completed) taskActivity();
        taskWatch.completed = completed;
        taskWatch.total = total;
        taskWatch.basis = basis;
        updateTaskWatch();
    }

    function updateTaskWatch() {
        if (!taskWatch) return;
        const watch = taskWatch, now = watch.finishedAt || Date.now();
        if (!watch.finishedAt) {
            const gap = Math.max(0, now - watch.lastTickAt);
            if (gap >= 6000) {
                watch.gapAt = now;
                watch.longestGap = Math.max(watch.longestGap, gap);
            }
            watch.lastTickAt = now;
        }
        const elapsed = Math.max(watch.lastElapsed, now - watch.startedAt);
        watch.lastElapsed = elapsed;
        $('#task-elapsed').textContent = duration(elapsed);
        const hidden = document.visibilityState === 'hidden';
        const delayed = !watch.finishedAt && watch.gapAt != null && now - watch.gapAt < 15000;
        const stale = !watch.finishedAt && now - watch.lastProgressAt >= (watch.phase === 'saving' ? 90000 : 45000);
        let health = '前台运行 · 未发现明显计时延迟';
        if (watch.finishedAt) health = `任务已结束${watch.longestGap ? ` · 本轮检测到计时中断 ${duration(watch.longestGap)}` : ''}`;
        else if (watch.frozen) health = '页面收到冻结通知，任务可能暂停；切回此标签页后检查。';
        else if (delayed) health = `${hidden ? '后台' : '恢复运行'} · 检测到计时中断 ${duration(watch.longestGap)}，可能受到节流、休眠或主线程阻塞。`;
        else if (stale) health = `连续 ${duration(now - watch.lastProgressAt)} 无新进展，可能正在等待网络/保存或后台节流；请切回检查。`;
        else if (hidden) health = '页面在后台 · 暂未发现异常，浏览器仍可能限制运行。';
        $('#runtime-health').hidden = false;
        if ($('#runtime-health').textContent !== health) $('#runtime-health').textContent = health;
        $('#runtime-health').classList.toggle('warning', Boolean(watch.frozen || delayed || stale));
        $('#remaining-label').textContent = watch.basis === 'pages' ? '剩余（按页数上限）' : '预计剩余';
        $('#finish-label').textContent = watch.finishedAt ? '结束时间（北京时间）' : '预计完成（北京时间）';
        if (watch.finishedAt) {
            $('#task-remaining').textContent = '任务已结束';
            $('#task-finish').textContent = beijingTime(watch.finishedAt);
        } else if (watch.frozen || delayed || stale) {
            $('#task-remaining').textContent = '运行待确认';
            $('#task-finish').textContent = '暂不估计';
        } else if (watch.phase === 'saving') {
            $('#task-remaining').textContent = '正在本地保存';
            $('#task-finish').textContent = '等待保存完成';
        } else if (watch.completed > 0 && watch.total > watch.completed && elapsed >= 2000) {
            const remaining = Math.max(1000, Math.ceil(elapsed / watch.completed * (watch.total - watch.completed) / 1000) * 1000);
            $('#task-remaining').textContent = `约 ${duration(remaining)}`;
            $('#task-finish').textContent = `约 ${beijingTime(now + remaining)}`;
        } else {
            $('#task-remaining').textContent = watch.completed && watch.completed >= watch.total ? '正在收尾' : '采样中';
            $('#task-finish').textContent = watch.basis === 'pages' ? '扫描可能提前结束' : '数据不足，暂不估计';
        }
    }

    function startTaskWatch(mode) {
        const now = Date.now();
        taskWatch = { mode, startedAt: now, lastTickAt: now, lastProgressAt: now, lastElapsed: 0,
            phase: mode === 'scan' || mode === 'probe' ? 'scanning' : 'reading', basis: 'images',
            completed: 0, total: 0, gapAt: null, longestGap: 0, frozen: false, finishedAt: null };
        taskWatch.timer = window.setInterval(updateTaskWatch, 1500);
        $('#task-timing').hidden = false;
        updateTaskWatch();
    }

    function finishTaskWatch() {
        if (!taskWatch || taskWatch.finishedAt) return;
        updateTaskWatch();
        taskWatch.finishedAt = Date.now();
        taskWatch.frozen = false;
        window.clearInterval(taskWatch.timer);
        updateTaskWatch();
    }

    document.addEventListener('visibilitychange', updateTaskWatch);
    document.addEventListener('freeze', () => {
        if (taskWatch && !taskWatch.finishedAt) { taskWatch.frozen = true; updateTaskWatch(); }
    });
    document.addEventListener('resume', () => {
        if (taskWatch && !taskWatch.finishedAt) { taskWatch.frozen = false; updateTaskWatch(); }
    });

    function formatBytes(bytes) {
        return bytes >= 1048576 ? `${(bytes / 1048576).toFixed(2)} MB` : `${(bytes / 1024).toFixed(1)} KB`;
    }

    function updateTransfer() {
        if (!transfer) return;
        const now = Date.now(), elapsed = Math.max(1, now - transfer.sampleAt);
        if (elapsed >= 400) {
            transfer.speed = (transfer.total - transfer.sampleBytes) * 1000 / elapsed;
            transfer.sampleAt = now;
            transfer.sampleBytes = transfer.total;
        }
        $('#transfer-speed').textContent = `${formatBytes(transfer.speed)}/s · ${formatBytes(transfer.total)}`;
    }

    function receiveBytes(id, loaded) {
        if (!transfer || !Number.isFinite(loaded) || loaded < 0) return;
        const previous = transfer.requests.get(id) || 0;
        if (loaded > previous) taskActivity();
        transfer.total += Math.max(0, loaded - previous);
        if (loaded > previous) taskActivity();
        transfer.requests.set(id, Math.max(previous, loaded));
        updateTransfer();
    }

    function startTransfer() {
        const now = Date.now();
        transfer = { total: 0, speed: 0, sampleAt: now, sampleBytes: 0, startedAt: now, requests: new Map() };
        transfer.timer = window.setInterval(updateTransfer, 500);
        $('#transfer-speed').hidden = false;
        updateTransfer();
    }

    function finishTransfer() {
        if (!transfer) return;
        window.clearInterval(transfer.timer);
        const average = transfer.total * 1000 / Math.max(1, Date.now() - transfer.startedAt);
        $('#transfer-speed').textContent = `平均 ${formatBytes(average)}/s · ${formatBytes(transfer.total)}`;
        transfer = null;
    }

    function status(message, error = false) {
        $('.status').textContent = message;
        $('.status').classList.toggle('error', error);
        $('#task-label').textContent = error ? '需要留意' : activeMode === 'scan' ? '正在扫描' :
            activeMode === 'download' ? '正在下载' : activeMode === 'probe' ? '正在探测' :
            /^扫描结束/.test(message) ? '扫描完成' : /^下载结束|^没有待下载/.test(message) ? '下载完成' :
            /^下载已停止/.test(message) ? '任务已停止' : '准备就绪';
    }

    function progress(completed, total) {
        if (taskWatch?.mode === 'download' && total) taskWork(completed, total);
        if (activeMode === 'download') taskWork(completed, total);
        const track = $('#progress-track');
        track.hidden = false;
        track.classList.toggle('busy', !total);
        track.setAttribute('aria-valuemin', '0');
        track.setAttribute('aria-valuemax', String(total || 100));
        if (total) {
            track.setAttribute('aria-valuenow', String(completed));
            track.setAttribute('aria-valuetext', `${completed} / ${total}`);
            $('#progress-fill').style.width = `${Math.round(completed / total * 100)}%`;
        } else {
            track.removeAttribute('aria-valuenow');
            track.setAttribute('aria-valuetext', '正在读取数据，数量尚未确定');
        }
    }

    function collectMobilePosts(cards) {
        const posts = [];
        for (const card of cards) {
            if (!card || typeof card !== 'object') continue;
            if (card.mblog && typeof card.mblog === 'object') posts.push(card.mblog);
            for (const key of ['card_group', 'cards']) {
                if (Array.isArray(card[key])) posts.push(...collectMobilePosts(card[key]));
            }
        }
        return posts;
    }

    function imageCounts(post) {
        const pics = Array.isArray(post.pics) ? post.pics :
            Object.entries(post.pics || {}).filter(([key]) => /^\d+$/.test(key)).map(([, pic]) => pic);
        const hasResource = (pic) => pic && typeof pic === 'object' &&
            ['large', 'largest', 'original', 'original_url', 'bmiddle', 'url', 'thumbnail'].some((key) => {
                const value = typeof pic[key] === 'string' ? pic[key] : pic[key]?.url;
                return typeof value === 'string' && /^https?:\/\//i.test(value);
            });
        const ids = Array.isArray(post.pic_ids) ? post.pic_ids : [];
        const infos = post.pic_infos && typeof post.pic_infos === 'object' ? post.pic_infos : {};
        // 合并同一图片的不同表示；只有图片 ID 不等于已经取得资源链接。
        const availableIds = new Set();
        for (const [id, pic] of Object.entries(infos)) {
            if (hasResource(pic)) availableIds.add(String(pic.pid || pic.pic_id || id));
        }
        pics.forEach((pic, index) => {
            if (hasResource(pic)) availableIds.add(String(pic.pid || pic.pic_id || ids[index] || `position-${index}`));
        });
        const declared = Number(post.pic_num);
        const expected = Math.max(Number.isSafeInteger(declared) && declared >= 0 ? declared : 0,
            ids.length, Object.keys(infos).length, pics.length, availableIds.size);
        return { expected, available: availableIds.size, missing: Math.max(0, expected - availableIds.size) };
    }

    function ownPostsFrom(posts, uid) {
        const unique = new Map();
        for (const post of posts) {
            if (post && (post.idstr || post.id != null) && String(post.user?.idstr || post.user?.id || '') === uid) {
                unique.set(String(post.idstr || post.id), post);
            }
        }
        if (posts.length && !unique.size) {
            throw new Error('返回了微博，但没有匹配目标 UID 的记录。请核对账号；接口结构也可能已变化。');
        }
        return [...unique.values()];
    }

    function renderReport(posts, uid, source) {
        const ownPosts = ownPostsFrom(posts, uid);
        let expected = 0, available = 0, missing = 0, withImages = 0;
        const preview = [];
        for (const post of ownPosts) {
            const counts = imageCounts(post);
            expected += counts.expected;
            available += counts.available;
            missing += counts.missing;
            if (counts.expected) withImages += 1;
            if (preview.length < 3) {
                const doc = new DOMParser().parseFromString(String(post.text_raw || post.text || ''), 'text/html');
                const text = (doc.body.textContent || '').replace(/\s+/g, ' ').trim().slice(0, 100);
                preview.push(`${preview.length + 1}. ${post.created_at || '日期未知'}${post.retweeted_status ? ' · 转发' : ''}\n` +
                    `微博 ID：${post.idstr || post.id}\n图片：${counts.available}/${counts.expected}\n${text || '（无正文）'}`);
            }
        }
        $('#report').textContent = [
            `目标 UID：${uid}`, `来源：${source} · 第 1 页`,
            `账号名称：${ownPosts[0]?.user?.screen_name || '未取得'}`,
            `目标账号微博：${ownPosts.length} 条（其中含图 ${withImages} 条）`,
            `声明/列表图片：${expected} 张`, `已取得资源链接：${available} 张`,
            `待补资源：${missing} 张`,
            '本次包含首页所有日期及转发；不代表账号全部历史内容。',
            '资源链接尚未下载验证，不代表已取得原图。',
            ...(preview.length ? ['\n前 3 条预览：', preview.join('\n\n')] : ['本页为空，尚不能据此判断账号没有历史微博。']),
        ].join('\n');
        $('#report').hidden = false;
        $('#report-details').hidden = false;
        $('#report-details').open = true;
    }

    function setBusy(mode) {
        const previous = activeMode;
        activeMode = mode;
        if (mode && !previous) startTaskWatch(mode);
        if (!mode && previous) finishTaskWatch();
        if (mode && !previous) startTaskWatch(mode);
        if (!mode && previous) finishTaskWatch();
        if (mode === 'download' && previous !== 'download') startTransfer();
        if (!mode && previous === 'download') finishTransfer();
        if (mode === 'scan' || mode === 'probe') $('#transfer-speed').hidden = true;
        $('.panel').setAttribute('aria-busy', String(Boolean(mode)));
        $('#stop').hidden = !['scan', 'download'].includes(mode);
        $('#launcher-state').textContent = mode ? `· ${mode === 'scan' ? '扫描中' : mode === 'download' ? '下载中' : '探测中'}` : '';
        $('#step-settings').classList.toggle('active', !mode && !mediaPosts.length);
        $('#step-scan').classList.toggle('active', mode === 'scan' || mode === 'probe');
        $('#step-download').classList.toggle('active', mode === 'download' || (!mode && Boolean(mediaPosts.length)));
        if (mode === 'scan' || mode === 'probe') progress(0, 0);
        if (!mode && previous !== 'download') $('#progress-track').hidden = true;
        for (const selector of ['#uid', '#start', '#end', '#original', '#old-stop', '#pages', '#filename-prefix', '#detect', '#save', '#probe', '#scan']) {
            $(selector).disabled = Boolean(mode);
        }
        $('#stop').disabled = !['scan', 'download'].includes(mode);
        $('#post-select').disabled = Boolean(mode);
        $('#skip-completed').disabled = Boolean(mode);
        $('#download-all').disabled = Boolean(mode) || !mediaPosts.some((item) => item.images.some((image) => image.url));
        $('#download-dates').disabled = Boolean(mode) || !mediaPosts.some((item) => item.images.some((image) => image.url));
        $('#download-post').disabled = Boolean(mode) || !selectedMedia?.images.some((image) => image.url);
        for (const button of shadow.querySelectorAll('.download-image')) button.disabled = Boolean(mode);
    }

    function trustedImageUrl(value) {
        const raw = typeof value === 'string' ? value : value?.url;
        if (typeof raw !== 'string') return '';
        try {
            const url = new URL(raw.startsWith('//') ? `https:${raw}` : raw);
            if (!['https:', 'http:'].includes(url.protocol) || url.username || url.password ||
                (url.port && url.port !== '443') ||
                !(url.hostname === 'sinaimg.cn' || url.hostname.endsWith('.sinaimg.cn'))) return '';
            url.protocol = 'https:';
            return url.href;
        } catch { return ''; }
    }

    function imageCandidates(pic) {
        const candidates = [];
        const add = (url, grade) => {
            if (url && !candidates.some((candidate) => candidate.url === url)) candidates.push({ url, grade });
        };
        const fields = ['largest', 'large', 'original', 'original_url', 'url', 'bmiddle', 'thumbnail'];
        const urls = fields.map((field) => ({ url: trustedImageUrl(pic[field]), field })).filter((item) => item.url);
        // 只替换已知图片尺寸路径，不凭图片 ID 猜造地址，也不自动降级下载缩略图。
        for (const { url } of urls) {
            const candidate = new URL(url);
            if (/^\/(?:large|original|bmiddle|thumbnail|small|square|thumb\d+|mw\d+|orj\d+)\//.test(candidate.pathname)) {
                candidate.pathname = candidate.pathname.replace(/^\/[^/]+\//, '/large/');
                add(candidate.href, '查看大图候选（/large/，待核验）');
            }
        }
        for (const { url, field } of urls) {
            // 仅有缩略图的记录仍可查看，但不作为本步默认下载资源。
            if (['largest', 'large', 'original', 'original_url'].includes(field) || /^\/(large|original)\//.test(new URL(url).pathname)) {
                add(url, `接口 ${field} 资源（待核验）`);
            }
        }
        return candidates;
    }

    function extractMedia(post) {
        const ids = Array.isArray(post.pic_ids) ? post.pic_ids.map(String) : [];
        const infos = post.pic_infos && typeof post.pic_infos === 'object' ? post.pic_infos : {};
        const pics = Array.isArray(post.pics) ? post.pics : Object.entries(post.pics || {})
            .filter(([key]) => /^\d+$/.test(key)).sort(([a], [b]) => Number(a) - Number(b)).map(([, pic]) => pic);
        const records = new Map(ids.map((id) => [id, {}]));
        for (const [id, pic] of Object.entries(infos)) {
            if (pic && typeof pic === 'object') records.set(id, { ...pic });
        }
        pics.forEach((pic, index) => {
            if (!pic || typeof pic !== 'object') return;
            const id = String(pic.pid || pic.pic_id || ids[index] || `position-${index + 1}`);
            records.set(id, { ...pic, ...records.get(id) });
        });
        return [...records].map(([id, pic], index) => {
            const candidates = imageCandidates(pic);
            return { id, position: index + 1, candidates, url: candidates[0]?.url || '',
                grade: candidates[0]?.grade || '无可信大图候选', status: '尚未下载' };
        });
    }

    function makeLink(url, text) {
        const link = document.createElement('a');
        link.href = url;
        link.textContent = text;
        link.target = '_blank';
        link.rel = 'noopener noreferrer';
        return link;
    }

    function recordKey(item, image) {
        return DOWNLOAD_PREFIX + [item.uid, item.post.idstr || item.post.id, image.id, image.position]
            .map((part) => encodeURIComponent(String(part))).join(':');
    }

    function completedRecord(item, image) {
        const record = GM_getValue(recordKey(item, image), null);
        const valid = (value) => value && typeof value === 'object' && value.url === image.url &&
            typeof value.name === 'string' && Number.isSafeInteger(value.size) && value.size > 0;
        if (valid(record)) return record;
        const saved = accountHistory(item.uid).posts[`post-${item.post.idstr || item.post.id}`]?.images?.[historyImageKey(image)];
        return valid(saved) ? saved : null;
    }

    function historyImageKey(image) {
        return `image-${encodeURIComponent(image.id)}-${image.position}`;
    }

    function accountHistory(uid) {
        if (!historyCache.has(uid)) {
            const stored = GM_getValue(HISTORY_PREFIX + uid, null);
            historyCache.set(uid, stored && typeof stored === 'object' && stored.posts &&
                typeof stored.posts === 'object' && !Array.isArray(stored.posts) ? stored : { version: 1, posts: {} });
        }
        return historyCache.get(uid);
    }

    function rememberRecords(records) {
        if (!records.length) return;
        const uid = records[0].item.uid;
        const current = accountHistory(uid);
        const next = { version: 1, posts: { ...current.posts } };
        for (const { item, image, record } of records) {
            const id = String(item.post.idstr || item.post.id), key = `post-${id}`;
            const previous = next.posts[key] || {};
            next.posts[key] = { ...previous, postId: id, uid, nickname: safeFilePart(item.nickname, uid), date: item.day,
                expected: Math.max(previous.expected || 0, item.counts.expected), updatedAt: record.savedAt,
                images: { ...previous.images, [historyImageKey(image)]: record } };
        }
        // 写入成功后再替换缓存，避免存储失败时误显示已持久化。
        GM_setValue(HISTORY_PREFIX + uid, next);
        historyCache.set(uid, next);
    }

    function savedSummary(item) {
        const images = item.images || extractMedia(item.post);
        const count = images.filter((image) => completedRecord(item, image)).length;
        return !item.counts.expected ? '无图片' : count >= item.counts.expected ? `已保存 ${count}/${item.counts.expected}` :
            count ? `部分保存 ${count}/${item.counts.expected}` : '未保存';
    }

    function renderHistory() {
        const uid = parseUid(uidInput.value);
        if (!uid) { $('#history-list').textContent = '请先填写有效账号 UID。'; return; }
        const posts = Object.values(accountHistory(uid).posts).sort((a, b) => String(b.date).localeCompare(String(a.date)));
        const nodes = [document.createTextNode(`UID ${uid} · ${posts.length} 条保存历史\n`)];
        for (const post of posts) {
            const images = Object.values(post.images || {}), count = images.length;
            const archives = [...new Set(images.map((image) => image.archive).filter(Boolean))];
            nodes.push(document.createTextNode(`\n${post.date} · ${post.nickname || uid}\n${count >= post.expected ? '已保存' : '部分保存'} ${count}/${post.expected} 张 · ${post.updatedAt || ''}\n`));
            if (/^\d+$/.test(post.postId)) nodes.push(makeLink(`https://m.weibo.cn/detail/${post.postId}`, `微博 ${post.postId}`));
            if (archives.length) nodes.push(document.createTextNode(`\nZIP：${archives.join('、')}`));
            nodes.push(document.createTextNode('\n'));
        }
        if (!posts.length) nodes.push(document.createTextNode('暂无新版历史。旧版单张成功记录会在重新扫描时识别；旧版 ZIP 未记录的历史无法自动补回。'));
        $('#history-list').replaceChildren(...nodes);
    }

    function refreshPostOptions() {
        const selected = $('#post-select').value || '0';
        $('#post-select').replaceChildren();
        for (const [index, item] of mediaPosts.entries()) {
            const option = document.createElement('option');
            option.value = String(index);
            option.textContent = `${item.day} · ${item.post.idstr || item.post.id} · ${savedSummary(item)}`;
            $('#post-select').append(option);
        }
        $('#post-select').value = selected;
    }

    function allDownloads() {
        return mediaPosts.flatMap((item) => item.images.filter((image) => image.url).map((image) => ({ item, image })));
    }

    function updateBatchSummary() {
        const queue = allDownloads();
        const completed = queue.filter(({ item, image }) => completedRecord(item, image)).length;
        const declared = mediaPosts.reduce((sum, item) => sum + item.counts.expected, 0);
        const savedPosts = mediaPosts.filter((item) => item.images.filter((image) => completedRecord(item, image)).length >= item.counts.expected).length;
        const skip = $('#skip-completed').checked;
        $('#batch-summary').textContent = `历史已保存 ${savedPosts} 条微博 / ${completed} 张图片 · 缺少候选 ${Math.max(0, declared - queue.length)} 张`;
        $('#stat-posts').textContent = String(mediaPosts.length);
        $('#stat-images').textContent = String(queue.length);
        $('#stat-pending').textContent = String(skip ? queue.length - completed : queue.length);
        $('#download-all').textContent = skip && queue.length && completed === queue.length ? '已全部下载 · 可单张重下' : `批量下载${queue.length ? ` · ${skip ? queue.length - completed : queue.length} 张` : ''}`;
        $('#step-download').classList.toggle('active', Boolean(mediaPosts.length) && (!activeMode || activeMode === 'download'));
        $('#step-settings').classList.toggle('active', !activeMode && !mediaPosts.length);
    }

    function showMedia() {
        const index = Number($('#post-select').value);
        selectedMedia = mediaPosts[index] || null;
        $('#media-list').replaceChildren();
        if (!selectedMedia) { $('#download-post').disabled = true; return; }
        const item = selectedMedia;
        updateBatchSummary();
        const ready = item.images.filter((image) => image.url).length;
        const postId = String(item.post.idstr || item.post.id);
        $('#media-summary').textContent = `微博 ${postId} · 列表 ${item.images.length} 张 / 声明 ${item.counts.expected} 张 · 可下载候选 ${ready} 张。`;
        if (/^\d+$/.test(postId)) $('#media-list').append(makeLink(`https://m.weibo.cn/detail/${postId}`, '打开原帖核对'));
        for (const image of item.images) {
            const row = document.createElement('div');
            row.className = 'media-row';
            const info = document.createElement('p');
            const record = completedRecord(item, image);
            info.textContent = `第 ${image.position} 张 · 图片 ID：${image.id}\n${record && image.status === '尚未下载' ? '当前候选有历史成功记录' : image.status}` +
                (record ? `\n有成功记录：${record.name}（未检查磁盘文件）` : '');
            row.append(info);
            if (image.candidates.length) {
                const select = document.createElement('select');
                for (const candidate of image.candidates) {
                    const option = document.createElement('option');
                    option.value = candidate.url;
                    option.textContent = candidate.grade;
                    select.append(option);
                }
                select.value = image.url;
                select.disabled = Boolean(activeMode);
                const link = makeLink(image.url, '打开候选大图');
                select.addEventListener('change', () => {
                    image.url = select.value;
                    image.grade = image.candidates.find((candidate) => candidate.url === select.value).grade;
                    image.status = '候选已切换，尚未下载';
                    showMedia();
                });
                const button = document.createElement('button');
                button.className = 'download-image';
                button.textContent = record ? '下载此图（重新下载）' : '下载此图';
                button.disabled = Boolean(activeMode);
                button.addEventListener('click', () => downloadImages(item, [image], true));
                row.append(select, link, document.createTextNode(' '), button);
            } else {
                row.append(document.createTextNode('未取得可信大图候选，暂不能下载；后续详情补图处理。'));
            }
            $('#media-list').append(row);
        }
        $('#download-post').disabled = Boolean(activeMode) || !ready;
    }

    function populateMedia(state) {
        mediaPosts = state.matches.filter((item) => item.counts.expected).map((item) => ({
            ...item, uid: state.uid, nickname: state.nickname, images: extractMedia(item.post),
        }));
        refreshPostOptions();
        $('#post-select').value = '0';
        // 将旧版已有单张成功记录补入按微博组织的历史，旧记录仍然保留。
        const legacy = allDownloads().filter(({ item, image }) => !accountHistory(item.uid).posts[`post-${item.post.idstr || item.post.id}`]?.images?.[historyImageKey(image)])
            .map(({ item, image }) => ({ item, image, record: completedRecord(item, image) })).filter((entry) => entry.record);
        try { rememberRecords(legacy); } catch { /* 原始单张记录仍可用于识别，后续下载写入失败会明确提示。 */ }
        $('#media-panel').hidden = !mediaPosts.length;
        updateBatchSummary();
        $('#download-all').disabled = !allDownloads().length;
        $('#download-dates').disabled = !allDownloads().length;
        showMedia();
        renderHistory();
    }

    function imageType(buffer) {
        const bytes = new Uint8Array(buffer);
        const starts = (...values) => values.every((value, index) => bytes[index] === value);
        const ascii = (start, end) => String.fromCharCode(...bytes.slice(start, end));
        if (starts(255, 216, 255)) return { extension: 'jpg', mime: 'image/jpeg' };
        if (starts(137, 80, 78, 71, 13, 10, 26, 10)) return { extension: 'png', mime: 'image/png' };
        if (['GIF87a', 'GIF89a'].includes(ascii(0, 6))) return { extension: 'gif', mime: 'image/gif' };
        if (ascii(0, 4) === 'RIFF' && ascii(8, 12) === 'WEBP') return { extension: 'webp', mime: 'image/webp' };
        if (ascii(4, 8) === 'ftyp') {
            if (['avif', 'avis'].includes(ascii(8, 12))) return { extension: 'avif', mime: 'image/avif' };
            if (['heic', 'heix', 'hevc', 'hevx'].includes(ascii(8, 12))) return { extension: 'heic', mime: 'image/heic' };
        }
        return null;
    }

    function fetchImage(url, signal) {
        const transferId = ++transferSequence;
        return new Promise((resolve, reject) => {
            let handle;
            let settled = false;
            const finish = (error, value) => {
                if (settled) return;
                settled = true;
                signal.removeEventListener('abort', cancel);
                error ? reject(error) : resolve(value);
            };
            const cancel = () => {
                finish(new DOMException('图片请求取消', 'AbortError'));
                try { handle?.abort(); } catch { /* 请求可能已经结束。 */ }
            };
            if (signal.aborted) { cancel(); return; }
            signal.addEventListener('abort', cancel, { once: true });
            try {
                // 图片 CDN 不携带登录 Cookie；显式提供微博来源以兼容防盗链。
                handle = GM_xmlhttpRequest({ method: 'GET', url, anonymous: true,
                    headers: { Referer: 'https://weibo.com/', Accept: 'image/*,*/*;q=0.8' },
                    responseType: 'arraybuffer', timeout: 60000,
                    onprogress: (event) => {
                        if (settled) return;
                        receiveBytes(transferId, event.loaded);
                        if (event.loaded > 60 * 1024 * 1024 || event.total > 60 * 1024 * 1024) {
                            finish(new Error('图片读取失败：资源超过 60 MB 限制。'));
                            try { handle?.abort(); } catch { /* 保留尺寸限制错误。 */ }
                        }
                    },
                    onload: (response) => {
                        if (settled) return;
                        if (response.status < 200 || response.status >= 300) {
                            finish(new Error(`图片读取失败：CDN 返回 HTTP ${response.status}。请打开候选大图核对，或切换接口候选。`));
                            return;
                        }
                        if (response.finalUrl && !trustedImageUrl(response.finalUrl)) {
                            finish(new Error('图片读取失败：资源重定向到了非新浪图片地址，可能是验证页面。'));
                            return;
                        }
                        const buffer = response.response;
                        if (!buffer || typeof buffer.byteLength !== 'number' || !buffer.byteLength || buffer.byteLength > 60 * 1024 * 1024) {
                            finish(new Error('图片读取失败：响应为空、不是二进制数据或超过 60 MB。'));
                            return;
                        }
                        const type = imageType(buffer);
                        if (!type) {
                            const contentType = String(response.responseHeaders || '').match(/^content-type:\s*([^\r\n]+)/im)?.[1] || '未知';
                            finish(new Error(`图片校验失败：响应不是支持的图片，Content-Type=${contentType.slice(0, 100)}。可能返回了 HTML/验证页面，未保存文件。`));
                            return;
                        }
                        receiveBytes(transferId, buffer.byteLength);
                        finish(null, { blob: new Blob([buffer], { type: type.mime }), buffer, type, size: buffer.byteLength });
                    },
                    onerror: (response) => finish(new Error(`图片读取失败：网络错误（HTTP ${response?.status || 0}）。请检查 CDN 站点授权和网络。`)),
                    ontimeout: () => finish(new Error('图片读取超过 60 秒，已停止。')),
                    onabort: () => finish(new Error('图片请求已中止。')),
                });
            } catch (error) { finish(new Error(`图片读取失败：${error.message}`)); }
        });
    }

    function safeFilePart(value, fallback = '微博归档') {
        let text = String(value || '').trim();
        if (/%[0-9a-f]{2}/i.test(text)) {
            try { text = decodeURIComponent(text); } catch { /* 不完整编码保留原文本。 */ }
        }
        if (/&(?:#\d+|#x[0-9a-f]+|[a-z]+);/i.test(text)) {
            text = new DOMParser().parseFromString(text, 'text/html').body.textContent || '';
        }
        text = text.normalize('NFC').replace(/[<>:"/\\|?*\x00-\x1f\x7f\u200b-\u200f\u202a-\u202e\u2066-\u2069]/g, '_')
            .replace(/\s+/g, ' ').replace(/[. ]+$/g, '').trim();
        return Array.from(text).slice(0, 40).join('') || String(fallback);
    }

    function namingPrefix(item) {
        return safeFilePart($('#filename-prefix').value.trim() || item.nickname, item.uid);
    }

    function imageFileName(item, image, extension) {
        const nickname = namingPrefix(item);
        return `${nickname}_${item.day}_${item.post.idstr || item.post.id}_${String(image.position).padStart(2, '0')}.${extension}`;
    }

    async function downloadOne(item, image, signal) {
        const url = trustedImageUrl(image.url);
        if (!url) throw new Error('图片地址不在允许的新浪图片域名内。');
        const file = await fetchImage(url, signal);
        if (signal.aborted) throw new DOMException('下载取消', 'AbortError');
        image.byteSize = file.size;
        image.fileType = file.type.extension;
        // 保存校验后的原始字节，不重编码；扩展名按文件头确定。
        image.fileName = imageFileName(item, image, file.type.extension);
        await saveBlob(file.blob, image.fileName, signal);
        taskPhase('reading');
    }

    function saveBlob(blob, name, signal) {
        taskPhase('saving');
        return new Promise((resolve, reject) => {
            let handle;
            let settled = false;
            const finish = (error) => {
                if (settled) return;
                settled = true;
                signal.removeEventListener('abort', cancel);
                error ? reject(error) : resolve();
            };
            const cancel = () => {
                finish(new DOMException('下载取消', 'AbortError'));
                try { handle?.abort(); } catch { /* 已结束的下载无需再次中止。 */ }
            };
            if (signal.aborted) { cancel(); return; }
            signal.addEventListener('abort', cancel, { once: true });
            try {
                // 带名称的 File 与 name 双重指定，避免部分下载模式沿用 Blob UUID 随机文件名。
                const namedFile = new File([blob], name, { type: blob.type, lastModified: Date.now() });
                handle = GM_download({ url: namedFile, name, saveAs: false, conflictAction: 'uniquify', timeout: 60000,
                    onload: () => finish(),
                    onerror: (error) => {
                        let details = '';
                        try { details = error?.details ? JSON.stringify(error.details).slice(0, 400) : ''; } catch { /* 某些浏览器对象不能序列化。 */ }
                        finish(new Error(`内容已准备，但本地保存失败：${String(error?.error || '未知错误')}` +
                            `${details ? `；详情：${details}` : ''}。请使用支持 Blob 下载的新版 Tampermonkey（5.4.6226+），并检查下载权限/模式。`));
                    },
                    ontimeout: () => finish(new Error('下载超过 60 秒，已停止。')),
                });
            } catch (error) { finish(new Error(`本地保存失败：${error.message}。请更新 Tampermonkey 并检查下载权限。`)); }
        });
    }

    // 图片已压缩，ZIP 采用 STORE 原样封装；无需远程加载打包库。
    const crcTable = Uint32Array.from({ length: 256 }, (_, value) => {
        let crc = value;
        for (let bit = 0; bit < 8; bit += 1) crc = crc & 1 ? 0xedb88320 ^ (crc >>> 1) : crc >>> 1;
        return crc >>> 0;
    });

    async function zipEntry(name, blob, signal, buffer = null, day = '') {
        const bytes = new Uint8Array(buffer || await blob.arrayBuffer());
        let crc = 0xffffffff;
        for (let offset = 0; offset < bytes.length; offset += 1048576) {
            if (signal.aborted) throw new DOMException('打包取消', 'AbortError');
            const end = Math.min(offset + 1048576, bytes.length);
            for (let index = offset; index < end; index += 1) crc = crcTable[(crc ^ bytes[index]) & 255] ^ (crc >>> 8);
            // 大图计算校验码时让出主线程，使停止和界面动画仍可响应。
            if (end < bytes.length) await new Promise((resolve) => window.setTimeout(resolve, 0));
        }
        if (signal.aborted) throw new DOMException('打包取消', 'AbortError');
        return { name: new TextEncoder().encode(name), blob, crc: (crc ^ 0xffffffff) >>> 0, day };
    }

    function storedZip(entries, day) {
        const parts = [], directory = [];
        let offset = 0;
        for (const entry of entries) {
            const [year, month, date] = (entry.day || day).split('-').map(Number);
            const dosDate = (Math.min(2107, Math.max(1980, year)) - 1980) << 9 | month << 5 | date;
            // Unicode Path extra 同时写入本地头和中央目录，兼容忽略 UTF-8 标记的解压器。
            let nameCrc = 0xffffffff;
            for (const byte of entry.name) nameCrc = crcTable[(nameCrc ^ byte) & 255] ^ (nameCrc >>> 8);
            const extra = new Uint8Array(9 + entry.name.length), e = new DataView(extra.buffer);
            e.setUint16(0, 0x7075, true); e.setUint16(2, 5 + entry.name.length, true);
            extra[4] = 1; e.setUint32(5, (nameCrc ^ 0xffffffff) >>> 0, true); extra.set(entry.name, 9);
            const header = new Uint8Array(30), view = new DataView(header.buffer);
            view.setUint32(0, 0x04034b50, true);
            view.setUint16(4, 20, true);
            view.setUint16(6, 0x0800, true); // ZIP 文件名使用 UTF-8。
            view.setUint16(12, dosDate, true);
            view.setUint32(14, entry.crc, true);
            view.setUint32(18, entry.blob.size, true);
            view.setUint32(22, entry.blob.size, true);
            view.setUint16(26, entry.name.length, true);
            view.setUint16(28, extra.length, true);
            const central = new Uint8Array(46), c = new DataView(central.buffer);
            c.setUint32(0, 0x02014b50, true);
            c.setUint16(4, 20, true); c.setUint16(6, 20, true); c.setUint16(8, 0x0800, true);
            c.setUint16(14, dosDate, true); c.setUint32(16, entry.crc, true);
            c.setUint32(20, entry.blob.size, true); c.setUint32(24, entry.blob.size, true);
            c.setUint16(28, entry.name.length, true); c.setUint32(42, offset, true);
            c.setUint16(30, extra.length, true);
            parts.push(header, entry.name, extra, entry.blob);
            directory.push(central, entry.name, extra);
            offset += header.length + entry.name.length + extra.length + entry.blob.size;
        }
        const centralSize = directory.reduce((sum, part) => sum + part.length, 0);
        const end = new Uint8Array(22), view = new DataView(end.buffer);
        view.setUint32(0, 0x06054b50, true);
        view.setUint16(8, entries.length, true); view.setUint16(10, entries.length, true);
        view.setUint32(12, centralSize, true); view.setUint32(16, offset, true);
        return new Blob([...parts, ...directory, end], { type: 'application/zip' });
    }

    async function fetchImageBatch(items, signal) {
        const controller = new AbortController();
        const cancel = () => controller.abort();
        signal.addEventListener('abort', cancel, { once: true });
        if (signal.aborted) cancel();
        let firstError;
        try {
            const results = await Promise.allSettled(items.map(async ({ item, image }) => {
                try {
                    const url = trustedImageUrl(image.url);
                    if (!url) throw new Error('存在不可信图片地址，已停止打包。');
                    const file = await fetchImage(url, controller.signal);
                    return { item, image, file, url };
                } catch (error) {
                    if (!firstError) firstError = error;
                    controller.abort();
                    throw error;
                }
            }));
            if (signal.aborted) throw new DOMException('打包取消', 'AbortError');
            if (firstError) throw firstError;
            return results.map((result) => result.value);
        } finally {
            signal.removeEventListener('abort', cancel);
        }
    }

    async function downloadMonthPackages() {
        if (activeRequest) return;
        const all = allDownloads();
        const queue = $('#skip-completed').checked ? all.filter(({ item, image }) => !completedRecord(item, image)) : all;
        const skipped = all.length - queue.length;
        if (!queue.length) { status(`没有待打包图片，已按历史跳过 ${skipped} 张。取消跳过可生成完整月份包。`); return; }
        const groups = new Map();
        for (const entry of queue) {
            const month = entry.item.day.slice(0, 7);
            if (!groups.has(month)) groups.set(month, []);
            groups.get(month).push(entry);
        }
        const controller = new AbortController();
        activeRequest = controller;
        setBusy('download');
        progress(0, queue.length);
        let read = 0, savedImages = 0, savedPackages = 0;
        const savedNames = [];
        let currentMonth = '';
        try {
            for (const [month, items] of [...groups].sort(([a], [b]) => b.localeCompare(a))) {
                currentMonth = month;
                const dates = items.map(({ item }) => item.day).sort();
                const startDate = dates[0], endDate = dates[dates.length - 1];
                let entries = [], manifest = [], records = [];
                let bytes = 0, part = 1;
                const saveMonth = async (split = false) => {
                    if (!entries.length) return;
                    if (controller.signal.aborted) throw new DOMException('打包取消', 'AbortError');
                    const metadata = { uid: items[0].item.uid, nickname: items[0].item.nickname,
                        month, startDate, endDate, part, skippedSavedImages: skipped,
                        mode: $('#skip-completed').checked ? '仅未保存图片' : '本次扫描全部候选',
                        scope: '仅含本次扫描中取得可信候选的图片；不代表当月全部微博或图片。',
                        expectedInScannedPosts: mediaPosts.filter((item) => item.day.startsWith(month)).reduce((sum, item) => sum + item.counts.expected, 0),
                        availableInScannedPosts: all.filter(({ item }) => item.day.startsWith(month)).length, images: manifest };
                    const json = new Blob([JSON.stringify(metadata, null, 2)], { type: 'application/json' });
                    const metadataEntry = await zipEntry(`${month}/归档清单.json`, json, controller.signal);
                    const blob = storedZip([...entries, metadataEntry], startDate);
                    const safeName = namingPrefix(items[0].item);
                    const name = `${safeName}_${items[0].item.uid}_${month}${skipped ? '_新增' : ''}${split || part > 1 ? `_第${String(part).padStart(2, '0')}包` : ''}.zip`;
                    status(`正在保存 ${month} 月份包 · ${entries.length} 张图片…`);
                    await saveBlob(blob, name, controller.signal);
                    taskPhase('packing');
                    savedImages += entries.length;
                    savedPackages += 1;
                    savedNames.push(name);
                    // 每个实际保存成功的包独立记录历史，超限分包也可以继续下载剩余图片。
                    const savedAt = new Date().toISOString();
                    try {
                        rememberRecords(records.map((entry) => ({ ...entry, record: { ...entry.record, savedAt, archive: name, method: 'zip' } })));
                    } catch { throw new Error('ZIP 已保存，但保存历史写入失败，已停止；下次可能重复打包本包。'); }
                    entries = []; manifest = []; records = []; bytes = 0; part += 1;
                };
                for (let offset = 0; offset < items.length; offset += 3) {
                    taskPhase('reading');
                    status(`按月打包 · ${month} · 最多 3 路读取\n已加入 ${read}/${queue.length} 张 · 已保存 ${savedPackages} 包 · 历史跳过 ${skipped} 张`);
                    const batch = await fetchImageBatch(items.slice(offset, offset + 3), controller.signal);
                    taskPhase('packing');
                    for (const { item, image, file, url } of batch) {
                        // 正常月份不拆包；仅在图片预算或 ZIP 条目上限到达时保存当前包。
                        if (entries.length && (bytes + file.size > ZIP_BYTE_LIMIT || entries.length >= 65534)) await saveMonth(true);
                        const name = `${month}/${imageFileName(item, image, file.type.extension)}`;
                        entries.push(await zipEntry(name, file.blob, controller.signal, file.buffer, item.day));
                        file.buffer = null;
                        manifest.push({ postId: String(item.post.idstr || item.post.id), date: item.day, imageId: image.id,
                            position: image.position, path: name, sourceUrl: url, size: file.size, type: file.type.extension });
                        records.push({ item, image, record: { url, name, size: file.size, type: file.type.extension } });
                        bytes += file.size;
                        read += 1;
                        progress(read, queue.length);
                    }
                }
                await saveMonth();
            }
            status(`下载结束：已保存 ${savedPackages} 个月份 ZIP，共 ${savedImages} 张图片；历史跳过 ${skipped} 张。\n已写入保存历史，下次扫描可识别。`);
        } catch (error) {
            status(`按月打包已停止：已保存 ${savedPackages} 包 / ${savedImages} 张；当前月份 ${currentMonth || '未开始'}。\n` +
                (controller.signal.aborted ? '任务已取消，当前未保存月份包不保留。' : error.message) +
                (savedNames.length ? `\n已保存：${savedNames.join('、')}` : ''), true);
        } finally {
            activeRequest = null;
            setBusy('');
            showMedia();
            refreshPostOptions();
            renderHistory();
        }
    }

    async function downloadImages(item, images, force = false) {
        return downloadQueue(images.map((image) => ({ item, image })), force);
    }

    async function downloadQueue(queue, force = false) {
        if (activeRequest || !queue.length) return;
        let pending;
        try {
            pending = force || !$('#skip-completed').checked ? queue :
                queue.filter(({ item, image }) => !completedRecord(item, image));
        } catch (error) {
            status(`读取成功记录失败，尚未开始下载：${error.message}`, true);
            return;
        }
        const skipped = queue.length - pending.length;
        if (!pending.length) {
            status(`没有待下载图片：按成功记录跳过 ${skipped} 张。需要重下时点击单张下载，或取消跳过选项。`);
            updateBatchSummary();
            return;
        }
        const controller = new AbortController();
        activeRequest = controller;
        setBusy('download');
        progress(0, pending.length);
        let completed = 0;
        let current;
        try {
            for (const { item, image } of pending) {
                current = image;
                image.status = '正在下载…';
                showMedia();
                status(`正在下载微博 ${item.post.idstr || item.post.id} 第 ${image.position} 张（${completed + 1}/${pending.length}；跳过成功记录 ${skipped} 张）…`);
                await downloadOne(item, image, controller.signal);
                image.status = `下载管理器报告完成（文件头 ${image.fileType}，${image.byteSize} 字节；画质待核对）`;
                completed += 1;
                progress(completed, pending.length);
                // 只在保存成功回调后持久化，失败或取消的图片不标记完成。
                try {
                    GM_setValue(recordKey(item, image), { url: image.url, name: image.fileName,
                        size: image.byteSize, type: image.fileType, savedAt: new Date().toISOString() });
                    rememberRecords([{ item, image, record: { url: image.url, name: image.fileName,
                        size: image.byteSize, type: image.fileType, method: 'image', savedAt: new Date().toISOString() } }]);
                } catch {
                    throw new Error('文件已报告保存成功，但成功记录写入失败，已停止；下次可能重复下载该文件。');
                }
                if (completed < pending.length) {
                    taskPhase('waiting');
                    await waitBetweenPages(controller.signal);
                    taskPhase('reading');
                }
            }
            status(`下载结束：${completed}/${pending.length} 张；跳过成功记录 ${skipped} 张。请在浏览器下载记录中确认文件。`);
        } catch (error) {
            if (current && current.status === '正在下载…') current.status = controller.signal.aborted ? '已取消（请检查下载记录）' : `失败：${error.message}`;
            status(`下载已停止，已报告完成 ${completed}/${pending.length} 张；跳过成功记录 ${skipped} 张。` +
                (controller.signal.aborted ? '任务已取消，已完成文件保留。' : error.message), true);
        } finally {
            activeRequest = null;
            setBusy('');
            showMedia();
            refreshPostOptions();
            renderHistory();
        }
    }

    async function requestPage(uid, page, parent) {
        const mobile = location.hostname === 'm.weibo.cn';
        const url = new URL(mobile ? '/api/container/getIndex' : '/ajax/statuses/mymblog', location.origin);
        url.search = new URLSearchParams(mobile
            ? { type: 'uid', value: uid, containerid: `107603${uid}`, page: String(page) }
            : { uid, page: String(page), feature: '0' }).toString();
        const controller = new AbortController();
        const cancel = () => controller.abort();
        if (parent.signal.aborted) cancel();
        parent.signal.addEventListener('abort', cancel, { once: true });
        let timedOut = false;
        const timeout = window.setTimeout(() => { timedOut = true; controller.abort(); }, 25000);
        try {
            // 使用当前站点同源请求，浏览器携带登录态，无需读取或复制 Cookie。
            const response = await fetch(url.href, {
                credentials: 'same-origin', signal: controller.signal,
                headers: { Accept: 'application/json', 'X-Requested-With': 'XMLHttpRequest' },
            });
            if ([401, 403, 429].includes(response.status)) {
                throw new Error(`访问受限（HTTP ${response.status}）。请检查登录状态或稍后再试，不会自动重试。`);
            }
            if (!response.ok) throw new Error(`请求失败（HTTP ${response.status}）。`);
            const text = await response.text();
            let body;
            try { body = JSON.parse(text); } catch {
                throw new Error('接口没有返回 JSON，可能跳到了登录或验证页面。请先确认微博可正常浏览。');
            }
            if (!body || typeof body !== 'object') throw new Error('接口返回结构异常。');
            if (Number(body.ok) !== 1) {
                const message = String(body.msg || body.message || '未提供原因').slice(0, 180);
                throw new Error(`接口未成功（ok=${String(body.ok)}）：${message}。不会自动重试。`);
            }
            const data = mobile ? body.data?.cards : body.data?.list;
            if (!Array.isArray(data)) throw new Error('没有找到预期的微博列表，接口结构可能已变化。');
            if (controller.signal.aborted) throw new DOMException('请求取消', 'AbortError');
            return mobile ? collectMobilePosts(data) : data;
        } catch (error) {
            if (timedOut) throw new Error('请求超过 25 秒，已取消。请稍后手动重试。');
            throw error;
        } finally {
            window.clearTimeout(timeout);
            parent.signal.removeEventListener('abort', cancel);
        }
    }

    async function probe() {
        if (activeRequest) return;
        const uid = parseUid(uidInput.value);
        if (!uid) {
            status('请先填写正确的数字 UID 或数字主页链接。', true);
            return;
        }
        const controller = new AbortController();
        activeRequest = controller;
        setBusy('probe');
        $('#media-panel').hidden = true;
        $('#report-details').hidden = true;
        $('#probe').textContent = '正在探测…';
        $('#report').hidden = true;
        status(`正在读取 UID ${uid} 的首页数据…`);
        try {
            const posts = await requestPage(uid, 1, controller);
            if (controller.signal.aborted) return;
            renderReport(posts, uid, location.hostname === 'm.weibo.cn' ? '移动版接口' : '桌面版接口');
            status('首页探测完成。请核对下面的账号、数量和预览。');
        } catch (error) {
            status(controller.signal.aborted ? '页面已切换，本次探测已取消，请重新识别目标账号。' :
                `探测失败：${error instanceof TypeError ? '网络请求失败，请检查网络和站点访问权限。' : error.message}`, true);
        } finally {
            activeRequest = null;
            setBusy('');
            $('#probe').textContent = '探测首页数据';
        }
    }

    function beijingDay(timestamp) {
        return new Date(timestamp + 8 * 3600000).toISOString().slice(0, 10);
    }

    function postDay(value) {
        const text = String(value || '').trim();
        // 使用北京时间比较完整日期，避免结束日期当天晚间被排除。
        if (/^\d{4}-\d{2}-\d{2}$/.test(text)) {
            const time = Date.parse(`${text}T00:00:00Z`);
            return Number.isFinite(time) && new Date(time).toISOString().slice(0, 10) === text ? text : '';
        }
        if (text === '刚刚' || /^\d+分钟前$/.test(text)) {
            return beijingDay(Date.now() - Number(text.match(/^\d+/)?.[0] || 0) * 60000);
        }
        const relative = text.match(/^(今天|昨天)\s+(\d{1,2}):(\d{2})$/);
        if (relative && Number(relative[2]) < 24 && Number(relative[3]) < 60) {
            return beijingDay(Date.now() - (relative[1] === '昨天' ? 86400000 : 0));
        }
        // 不猜测缺少年份的日期；无法解析时单独计入报告。
        if (!/\b\d{4}\b/.test(text)) return '';
        const normalized = text.replace(/^(\d{4}-\d{2}-\d{2}) (\d{2}:\d{2}(?::\d{2})?)$/, '$1T$2+08:00');
        const explicitZone = /(?:Z|[+-]\d{2}:?\d{2})$/i.test(normalized) || /[+-]\d{4}\s+\d{4}$/.test(normalized);
        const time = explicitZone ? Date.parse(normalized) : NaN;
        return Number.isFinite(time) ? beijingDay(time) : '';
    }

    function waitBetweenPages(signal) {
        return new Promise((resolve, reject) => {
            const cancel = () => {
                window.clearTimeout(timer);
                reject(new DOMException('扫描取消', 'AbortError'));
            };
            const timer = window.setTimeout(() => {
                signal.removeEventListener('abort', cancel);
                resolve();
            }, 2500 + Math.random() * 500);
            if (signal.aborted) cancel();
            else signal.addEventListener('abort', cancel, { once: true });
        });
    }

    function linkedReport(text) {
        // 只将固定微博详情网址变成链接，正文始终以文本插入。
        const nodes = [];
        let offset = 0;
        for (const match of text.matchAll(/https:\/\/m\.weibo\.cn\/detail\/\d+/g)) {
            nodes.push(document.createTextNode(text.slice(offset, match.index)));
            const link = document.createElement('a');
            link.href = match[0];
            link.textContent = match[0];
            link.target = '_blank';
            link.rel = 'noopener noreferrer';
            nodes.push(link);
            offset = match.index + match[0].length;
        }
        nodes.push(document.createTextNode(text.slice(offset)));
        $('#report').replaceChildren(...nodes);
    }

    function renderScan(state, reason) {
        const matches = state.matches;
        const total = matches.reduce((sum, item) => ({
            expected: sum.expected + item.counts.expected,
            available: sum.available + item.counts.available,
            missing: sum.missing + item.counts.missing,
        }), { expected: 0, available: 0, missing: 0 });
        const dates = matches.map((item) => item.day).sort();
        const missingPosts = matches.filter((item) => item.counts.missing);
        const text = [
            `扫描目标 UID：${state.uid}`, `账号名称：${state.nickname || '未取得'}`,
            `筛选日期：${state.start} 至 ${state.end}（北京时间，包含首尾日）`,
            `仅原创：${state.onlyOriginal ? '是' : '否'}`,
            `连续旧页提前停止：${state.stopOnOldPages ? '开启' : '关闭'}`,
            `已读取：${state.pages} 页 / 上限 ${state.maxPages} 页`,
            `已遇到目标账号微博：${state.seen.size} 条（跨页去重）`,
            `日期无法解析：${state.invalidDates} 条（未纳入筛选）`,
            `符合条件：${matches.length} 条（含图 ${matches.filter((item) => item.counts.expected).length} 条）`,
            `声明/列表图片：${total.expected} 张`, `已取得资源链接：${total.available} 张`,
            `待补资源：${total.missing} 张（${missingPosts.length} 条微博）`,
            `命中日期范围：${dates.length ? `${dates[0]} 至 ${dates[dates.length - 1]}` : '暂无'}`,
            `停止/进度：${reason}`,
            '只统计已读取的数据，不能保证平台历史完整；未下载或验证原图。',
            '\n逐页扫描记录（排除原因按日期、转发顺序互斥统计）：',
            ...state.pageLog.map((entry) => `第 ${entry.page} 页：${entry.total} 条 · 日期 ${entry.range}\n` +
                (entry.note || `新增 ${entry.fresh} · 重复 ${entry.duplicates} · 命中 ${entry.matched}\n` +
                `早于起始 ${entry.earlier} · 晚于结束 ${entry.later} · 排除转发 ${entry.reposts} · 日期异常 ${entry.invalid}`)),
            ...(matches.length ? [`\n全部命中（${matches.length} 条，按扫描顺序）：`, ...matches.map((item, index) => {
                const doc = new DOMParser().parseFromString(String(item.post.text_raw || item.post.text || ''), 'text/html');
                const summary = (doc.body.textContent || '').replace(/\s+/g, ' ').trim().slice(0, 160);
                const id = String(item.post.idstr || item.post.id);
                return `${index + 1}. ${item.day} · 图片 ${item.counts.available}/${item.counts.expected} · 来自第 ${item.page} 页` +
                    `\n保存历史：${savedSummary({ ...item, uid: state.uid })}` +
                    `\n微博 ID：${id}\n${summary || '（无正文）'}\n` +
                    (/^\d+$/.test(id) ? `https://m.weibo.cn/detail/${id}` : '详情链接不可用');
            })] : []),
            ...(missingPosts.length ? ['\n全部待补资源：', ...missingPosts.map((item) =>
                `微博 ${item.post.idstr || item.post.id}：缺 ${item.counts.missing} 张`)] : []),
        ].join('\n');
        linkedReport(text);
        $('#report').hidden = false;
        $('#report-details').hidden = false;
    }

    async function scan() {
        if (activeRequest) return;
        const uid = parseUid(uidInput.value);
        const start = postDay(startInput.value), end = postDay(endInput.value);
        const maxPages = Number($('#pages').value);
        if (!uid || !start || !end || start > end || !Number.isInteger(maxPages) || maxPages < 1 || maxPages > 200) {
            status('请填写有效 UID、起止日期和 1—200 的整数页数，开始日期不能晚于结束日期。', true);
            return;
        }
        const controller = new AbortController();
        activeRequest = controller;
        setBusy('scan');
        $('#media-panel').hidden = true;
        $('#report-details').hidden = true;
        $('#report-details').open = false;
        const state = { uid, start, end, maxPages, onlyOriginal: $('#original').checked,
            stopOnOldPages: $('#old-stop').checked,
            pages: 0, seen: new Set(), matches: [], invalidDates: 0, nickname: '', pageLog: [] };
        taskWork(0, maxPages, 'pages');
        const signatures = new Set();
        let oldStreak = 0;
        let reason = '达到页数上限，可能尚未覆盖所选日期；可调大上限重新扫描。';
        let failed = false;
        try {
            for (let page = 1; page <= maxPages; page += 1) {
                status(`正在扫描 UID ${uid}：读取第 ${page} 页…`);
                const posts = ownPostsFrom(await requestPage(uid, page, controller), uid);
                if (controller.signal.aborted) throw new DOMException('扫描取消', 'AbortError');
                state.pages += 1;
                taskWork(state.pages, maxPages, 'pages');
                const days = posts.map((post) => postDay(post.created_at));
                const knownDays = days.filter(Boolean).sort();
                const entry = { page, total: posts.length, fresh: 0, duplicates: 0, matched: 0,
                    earlier: 0, later: 0, reposts: 0, invalid: 0,
                    range: knownDays.length ? `${knownDays[0]} 至 ${knownDays[knownDays.length - 1]}` : '无有效日期' };
                state.pageLog.push(entry);
                if (!posts.length) { entry.note = '空页'; reason = '接口返回空页，停止扫描（不代表历史内容完整）。'; break; }
                const signature = posts.map((post) => String(post.idstr || post.id)).sort().join(',');
                if (signatures.has(signature)) { entry.note = '整页重复，未重复计数'; reason = '接口返回重复页面，已停止，避免无限翻页。'; break; }
                signatures.add(signature);
                state.nickname = posts[0].user?.screen_name || state.nickname;
                for (let index = 0; index < posts.length; index += 1) {
                    const post = posts[index];
                    const id = String(post.idstr || post.id);
                    if (state.seen.has(id)) { entry.duplicates += 1; continue; }
                    state.seen.add(id);
                    entry.fresh += 1;
                    const day = days[index];
                    if (!day) { state.invalidDates += 1; entry.invalid += 1; continue; }
                    if (day < start) { entry.earlier += 1; continue; }
                    if (day > end) { entry.later += 1; continue; }
                    if (state.onlyOriginal && post.retweeted_status) { entry.reposts += 1; continue; }
                    entry.matched += 1;
                    state.matches.push({ post, day, counts: imageCounts(post), page });
                }
                // 连续旧页只作为停止启发式，不宣称账号历史已完整覆盖。
                oldStreak = days.length && days.every((day) => day && day < start) ? oldStreak + 1 : 0;
                if (state.stopOnOldPages && oldStreak >= 3) { reason = '连续 3 页日期均早于起始日期，提前停止（历史完整性未保证）。'; break; }
                renderScan(state, page < maxPages ? '页间限速等待中，可点击停止。' : reason);
                if (page < maxPages) await waitBetweenPages(controller.signal);
            }
        } catch (error) {
            if (controller.signal.aborted) {
                reason = controller.signal.reason === 'navigation' ? '页面已切换，扫描取消；保留本次已读取的统计。' : '用户已停止扫描；保留本次已读取的统计。';
            } else {
                failed = true;
                reason = `扫描失败：${error instanceof TypeError ? '网络请求失败。' : error.message}`;
            }
        } finally {
            renderScan(state, reason);
            activeRequest = null;
            setBusy('');
            populateMedia(state);
            $('#range-label').textContent = `${state.start} — ${state.end}`;
            if (state.matches.length) $('#settings-details').open = false;
            status(failed ? reason : `扫描结束 · ${state.pages} 页 · ${state.matches.length} 条命中\n${reason}`, failed);
        }
    }

    function detect(manual = false) {
        const uid = uidFromUrl(location.href);
        if (uid) {
            uidInput.value = uid;
            status(`已识别 UID ${uid}，选择日期后即可开始扫描。`);
        } else {
            status('当前网址无法直接识别账号。请进入数字 UID 主页，或手动填写目标账号 UID。' +
                (manual ? '' : '\n输入框可能保留上次设置，请确认目标账号。'));
        }
    }

    function setVisible(visible) {
        $('.panel').hidden = !visible;
        $('.launcher').hidden = visible;
    }
    $('#collapse').addEventListener('click', () => setVisible(false));
    $('.launcher').addEventListener('click', () => setVisible(true));
    GM_registerMenuCommand('显示归档面板', () => setVisible(true));
    $('#detect').addEventListener('click', () => detect(true));
    $('#probe').addEventListener('click', probe);
    $('#scan').addEventListener('click', scan);
    $('#post-select').addEventListener('change', showMedia);
    $('#skip-completed').addEventListener('change', updateBatchSummary);
    $('#download-all').addEventListener('click', () => downloadQueue(allDownloads()));
    $('#download-dates').addEventListener('click', downloadMonthPackages);
    $('#history-refresh').addEventListener('click', () => {
        const uid = parseUid(uidInput.value);
        if (uid) historyCache.delete(uid);
        renderHistory();
    });
    $('#download-post').addEventListener('click', () => {
        if (selectedMedia) return downloadImages(selectedMedia, selectedMedia.images.filter((image) => image.url));
    });
    $('#stop').addEventListener('click', () => {
        if (['scan', 'download'].includes(activeMode)) activeRequest?.abort('user');
    });

    $('form').addEventListener('submit', (event) => {
        event.preventDefault();
        if (activeRequest) return;
        const uid = parseUid(uidInput.value);
        if (!uid) {
            status('账号格式无效。请输入数字 UID，或带数字 UID 的微博主页链接。', true);
            return;
        }
        if (!startInput.value || !endInput.value || startInput.value > endInput.value) {
            status('日期无效：请填写起止日期，且开始日期不能晚于结束日期。', true);
            return;
        }
        const maxPages = Number($('#pages').value);
        if (!Number.isInteger(maxPages) || maxPages < 1 || maxPages > 200) {
            status('最多扫描页数必须是 1—200 的整数。', true);
            return;
        }
        try {
            GM_setValue(SETTINGS_KEY, {
                uid, startDate: startInput.value, endDate: endInput.value,
                onlyOriginal: $('#original').checked, maxPages,
                stopOnOldPages: $('#old-stop').checked,
                skipCompleted: $('#skip-completed').checked,
                filenamePrefix: $('#filename-prefix').value,
            });
            uidInput.value = uid;
            status(`设置已保存\n目标 UID：${uid}\n日期：${startInput.value} 至 ${endInput.value}\n可点击“探测首页数据”验证读取。`);
        } catch {
            status('保存失败，请检查 Tampermonkey 是否正常启用后重试。', true);
        }
    });

    detect();
    // 微博采用单页导航，切换主页时不会重新加载整个脚本。
    let lastUrl = location.href;
    window.setInterval(() => {
        if (location.href === lastUrl) return;
        lastUrl = location.href;
        if (activeRequest) activeRequest.abort('navigation');
        if (activeMode !== 'scan') $('#report').hidden = true;
        detect();
    }, 1000);
})();
