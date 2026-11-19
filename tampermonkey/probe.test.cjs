// 使用模拟接口验证探测流程；真实登录状态和接口可用性由浏览器确认。
const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const source = fs.readFileSync(path.join(__dirname, 'weibo-image-archiver.user.js'), 'utf8');

function boot(body, { mobile = false, status = 200, raw, fetchImpl, fastWait = true, downloadImpl, imageImpl,
    storage = new Map(), storageWriteImpl, clock, zipByteLimit } = {}) {
    const elements = new Map();
    function node() {
        return {
            value: '', hidden: false, checked: false, disabled: false, children: [],
            get textContent() { return this.children.map((child) => child.textContent).join(''); },
            set textContent(text) { this.children = [{ textContent: String(text) }]; },
            replaceChildren(...children) { this.children = children; },
            append(...children) { this.children.push(...children); },
            style: {}, events: {}, classList: { toggle() {} },
            attributes: {},
            setAttribute(key, value) { this.attributes[key] = String(value); },
            removeAttribute(key) { delete this.attributes[key]; },
            addEventListener(name, handler) { this.events[name] = handler; },
        };
    }
    const element = (key) => {
        if (!elements.has(key)) elements.set(key, node());
        return elements.get(key);
    };
    const location = new URL(mobile ? 'https://m.weibo.cn/u/12345' : 'https://weibo.com/u/12345');
    const calls = [];
    const downloads = [];
    const imageRequests = [];
    const waits = [];
    let navigation;
    let speedTick;
    let watchTick;
    const documentEvents = new Map();
    const mockDocument = { visibilityState: 'visible', getElementById: () => null,
        createElement: () => Object.assign(node(), { attachShadow: () => ({ querySelector: element,
            querySelectorAll: () => [] }) }),
        createTextNode: (text) => ({ textContent: text }), body: { append() {} },
        addEventListener: (name, fn) => documentEvents.set(name, fn) };
    // 用小字节预算验证拆包边界，避免为测试分配超过 1 GiB 的真实图片。
    const testSource = Number.isSafeInteger(zipByteLimit) && zipByteLimit > 0
        ? source.replace('const ZIP_BYTE_LIMIT = 1024 * 1024 * 1024;', `const ZIP_BYTE_LIMIT = ${zipByteLimit};`) : source;
    vm.runInNewContext(testSource, {
        document: mockDocument,
        location, URL, URLSearchParams, AbortController, DOMException, Blob, File, TextEncoder,
        Date: clock ? class extends Date { static now() { return clock.now; } } : Date,
        GM_getValue: (key, fallback) => storage.has(key) ? structuredClone(storage.get(key)) : fallback,
        GM_setValue: (key, value) => {
            if (storageWriteImpl) storageWriteImpl(key, value);
            storage.set(key, structuredClone(value));
        }, GM_registerMenuCommand() {},
        GM_download: (options) => {
            downloads.push(options);
            if (downloadImpl) return downloadImpl(options);
            queueMicrotask(options.onload);
            return { abort() {} };
        },
        GM_xmlhttpRequest: (options) => {
            imageRequests.push(options);
            if (imageImpl) return imageImpl(options);
            const bytes = options.url.endsWith('.png') ? [137, 80, 78, 71, 13, 10, 26, 10, 0] : [255, 216, 255, 0];
            queueMicrotask(() => options.onload({ status: 200, finalUrl: options.url,
                response: new Uint8Array(bytes).buffer, responseHeaders: 'Content-Type: image/jpeg' }));
            return { abort() {} };
        },
        window: { setTimeout: (fn, ms) => { waits.push(ms); return setTimeout(fn, fastWait && ms >= 2500 && ms <= 3000 ? 0 : ms); },
            clearTimeout, setInterval: (fn, ms) => {
                if (ms === 1000) navigation = fn;
                else if (ms === 500) speedTick = fn;
                else if (ms === 1500) watchTick = fn;
                return ms;
            }, clearInterval: (ms) => { if (ms === 500) speedTick = undefined; if (ms === 1500) watchTick = undefined; } },
        DOMParser: class { parseFromString(text) { return { body: { textContent: text } }; } },
        fetch: async (url, options) => {
            calls.push({ url, options });
            return fetchImpl ? fetchImpl(url, options) : {
                status, ok: status >= 200 && status < 300,
                text: async () => raw ?? JSON.stringify(body),
            };
        },
    });
    return { element, calls, downloads, imageRequests, location, navigate: () => navigation(), probe: () => element('#probe').events.click(),
        scan: () => element('#scan').events.click(), stop: () => element('#stop').events.click(),
        downloadPost: () => element('#download-post').events.click(),
        downloadAll: () => element('#download-all').events.click(),
        downloadDates: () => element('#download-dates').events.click(), storage,
        tickSpeed: () => speedTick?.(), waits,
        tickWatch: () => watchTick?.(),
        visibility: (value) => { mockDocument.visibilityState = value; documentEvents.get('visibilitychange')?.(); },
        documentEvent: (name) => documentEvents.get(name)?.(),
        viewHistory: () => element('#history-refresh').events.click() };
}

const post = {
    idstr: '9876543210987654', user: { idstr: '12345', screen_name: '测试账号' },
    created_at: 'Wed Nov 18 12:00:00 +0800 2026', text_raw: '测试图片微博', pic_num: 3,
    pic_ids: ['a', 'b', 'c'],
    pics: [{ pid: 'a', large: { url: 'https://wx1.sinaimg.cn/large/a.jpg' } }],
    pic_infos: { a: { largest: { url: 'https://wx1.sinaimg.cn/large/a.jpg' } },
        b: { largest: { url: 'https://wx1.sinaimg.cn/large/b.jpg' } } },
};

test('桌面版仅请求一页，并按图片 ID 合并资源及提示缺图', async () => {
    const app = boot({ ok: 1, data: { list: [post, post] } });
    await app.probe();
    assert.equal(app.calls.length, 1);
    assert.equal(new URL(app.calls[0].url).pathname, '/ajax/statuses/mymblog');
    assert.equal(new URL(app.calls[0].url).searchParams.get('uid'), '12345');
    assert.equal(app.calls[0].options.credentials, 'same-origin');
    const report = app.element('#report').textContent;
    assert.match(report, /目标账号微博：1 条/, app.element('.status').textContent);
    assert.match(report, /已取得资源链接：2 张/);
    assert.match(report, /待补资源：1 张/);
    assert.match(report, /9876543210987654/);
    assert.equal(app.element('#probe').disabled, false);
});

test('移动版解析嵌套卡片并排除其他账号', async () => {
    const app = boot({ ok: 1, data: { cards: [{ card_group: [{ mblog: post },
        { mblog: { ...post, idstr: 'other', user: { id: '999' } } }] }] } }, { mobile: true });
    await app.probe();
    assert.equal(new URL(app.calls[0].url).pathname, '/api/container/getIndex');
    assert.match(app.element('#report').textContent, /目标账号微博：1 条/, app.element('.status').textContent);
});

test('登录 HTML、限流、业务错误和结构变化分别报错且不重试', async () => {
    for (const [body, options, expected] of [
        [null, { raw: '<html>login</html>' }, /没有返回 JSON/],
        [null, { status: 429 }, /访问受限（HTTP 429）/],
        [{ ok: 0, msg: '请登录' }, {}, /请登录/],
        [{ ok: 1, data: {} }, {}, /接口结构可能已变化/],
        [{ ok: 1, data: { list: [{ ...post, user: { id: '999' } }] } }, {}, /没有匹配目标 UID/],
    ]) {
        const app = boot(body, options);
        await app.probe();
        assert.match(app.element('.status').textContent, expected);
        assert.equal(app.calls.length, 1);
        assert.equal(app.element('#report').hidden, true);
        assert.equal(app.element('#probe').disabled, false);
    }
});

test('空页报告为空，不推断账号无历史微博', async () => {
    const app = boot({ ok: 1, data: { list: [] } });
    await app.probe();
    assert.match(app.element('#report').textContent, /本页为空/);
});

test('无效 UID 不发请求', async () => {
    const app = boot({});
    app.element('#uid').value = 'https://weibo.com/12345/SomePost';
    await app.probe();
    assert.equal(app.calls.length, 0);
    assert.match(app.element('.status').textContent, /正确的数字 UID/);
});

test('重复点击不会并发请求，导航后取消旧请求', async () => {
    const app = boot(null, { fetchImpl: (url, options) => new Promise((resolve, reject) => {
        options.signal.addEventListener('abort', () => reject(new DOMException('取消', 'AbortError')));
    }) });
    const pending = app.probe();
    await app.probe();
    assert.equal(app.calls.length, 1);
    app.location.href = 'https://weibo.com/u/67890';
    app.navigate();
    await pending;
    assert.equal(app.element('#uid').value, '67890');
    assert.match(app.element('.status').textContent, /探测已取消/);
    assert.equal(app.element('#probe').disabled, false);
});

function scanApp(pages, options = {}) {
    const app = boot(null, { fetchImpl: async (url) => ({
        ok: true, status: 200,
        text: async () => JSON.stringify({ ok: 1, data: {
            list: pages[Number(new URL(url).searchParams.get('page')) - 1] || [],
        } }),
    }), ...options });
    app.element('#start').value = '2026-11-13';
    app.element('#end').value = '2026-11-13';
    app.element('#pages').value = '10';
    return app;
}

const dated = (id, date, extra = {}) => ({ ...post, idstr: String(id), created_at: date, ...extra });

test('扫描按北京时间包含首尾日，筛掉转发并跨页去重', async () => {
    const first = dated('1', '2026-11-12T16:00:00Z');
    const last = dated('2', '2026-11-13T15:59:59Z');
    const app = scanApp([
        [first, last, dated('3', '2026-11-13T16:00:00Z'), dated('4', post.created_at)],
        [first, dated('5', 'Fri Nov 13 17:21:24 +0800 2026', { retweeted_status: {} }),
            dated('6', '日期未知')],
        [],
    ]);
    await app.scan();
    const report = app.element('#report').textContent;
    assert.match(report, /符合条件：2 条/);
    assert.match(report, /已遇到目标账号微博：6 条/);
    assert.match(report, /日期无法解析：1 条/);
    assert.match(report, /已取得资源链接：4 张/);
    assert.match(report, /接口返回空页/);
    assert.deepEqual(app.calls.map((call) => new URL(call.url).searchParams.get('page')), ['1', '2', '3']);
    assert.equal(app.element('#scan').disabled, false);
    assert.equal(app.element('#settings-details').open, false);
    assert.equal(app.element('#report-details').open, false);
    assert.equal(app.element('#report-details').hidden, false);
    assert.equal(app.element('#stop').hidden, true);
    assert.equal(app.element('#stat-images').textContent, '4');
});

test('扫描可以包含转发，并在指定页数上限停止', async () => {
    const app = scanApp([[dated('1', '2026-11-13', { retweeted_status: {} })]]);
    app.element('#original').checked = false;
    app.element('#pages').value = '1';
    await app.scan();
    assert.equal(app.calls.length, 1);
    assert.match(app.element('#report').textContent, /符合条件：1 条/);
    assert.match(app.element('#report').textContent, /达到页数上限/);
});

test('重复页和连续三页旧日期分别停止', async () => {
    const one = dated('1', '2026-11-13');
    const repeated = scanApp([[one], [one]]);
    await repeated.scan();
    assert.equal(repeated.calls.length, 2);
    assert.match(repeated.element('#report').textContent, /返回重复页面/);
    const old = scanApp([[dated('1', '2026-11-12')], [dated('2', '2026-11-11')], [dated('3', '2026-11-10')]]);
    await old.scan();
    assert.equal(old.calls.length, 3);
    assert.match(old.element('#report').textContent, /连续 3 页日期均早于/);
});

test('后续页受限时保留先前统计，不自动重试', async () => {
    let page = 0;
    const app = scanApp([], { fetchImpl: async () => {
        page += 1;
        return { ok: page === 1, status: page === 1 ? 200 : 403,
            text: async () => JSON.stringify({ ok: 1, data: { list: [dated('1', '2026-11-13')] } }) };
    } });
    await app.scan();
    assert.equal(app.calls.length, 2);
    assert.match(app.element('#report').textContent, /符合条件：1 条/);
    assert.match(app.element('#report').textContent, /HTTP 403/);
});

test('页间等待可以立即停止，探测和扫描互斥', async () => {
    const app = scanApp([[dated('1', '2026-11-13')]], { fastWait: false });
    const pending = app.scan();
    await new Promise((resolve) => setImmediate(resolve));
    assert.match(app.element('#report').textContent, /页间限速等待中/);
    await app.probe();
    app.stop();
    await pending;
    assert.equal(app.calls.length, 1);
    assert.match(app.element('#report').textContent, /用户已停止/);
    assert.match(app.element('#report').textContent, /符合条件：1 条/);
});

test('无效日期和非法页数不发请求', async () => {
    for (const [key, value] of [['#start', '2026-02-30'], ['#start', '2026-11-14'], ['#pages', '0'], ['#pages', '1.5']]) {
        const app = scanApp([]);
        app.element(key).value = value;
        await app.scan();
        assert.equal(app.calls.length, 0);
        assert.match(app.element('.status').textContent, /有效 UID、起止日期/);
    }
});

test('展示超过五条的全部命中、摘要、来源页及安全详情链接', async () => {
    const app = scanApp([Array.from({ length: 13 }, (_, index) =>
        dated(String(100 + index), '2026-11-13', { text_raw: `第${index + 1}条核对正文` }))]);
    app.element('#pages').value = '1';
    await app.scan();
    const report = app.element('#report');
    assert.match(report.textContent, /全部命中（13 条/);
    assert.match(report.textContent, /13\. 2026-11-13/);
    assert.match(report.textContent, /第13条核对正文/);
    assert.match(report.textContent, /来自第 1 页/);
    assert.match(report.textContent, /第 1 页：13 条/);
    assert.match(report.textContent, /新增 13 · 重复 0 · 命中 13/);
    const links = report.children.filter((child) => child.href);
    assert.equal(links.length, 13);
    assert.equal(links[12].href, 'https://m.weibo.cn/detail/112');
    assert.equal(links[12].rel, 'noopener noreferrer');
});

test('逐页记录列出互斥的排除原因和跨页重复', async () => {
    const same = dated('1', '2026-11-13');
    const app = scanApp([[same, dated('2', '2026-11-12'), dated('3', '2026-11-14'),
        dated('4', '2026-11-13', { retweeted_status: {} }), dated('5', '未知')],
    [same, dated('6', '2026-11-13')]]);
    app.element('#pages').value = '2';
    await app.scan();
    const text = app.element('#report').textContent;
    assert.match(text, /早于起始 1 · 晚于结束 1 · 排除转发 1 · 日期异常 1/);
    assert.match(text, /新增 1 · 重复 1 · 命中 1/);
});

test('关闭旧页提前停止后，继续扫描并发现后续乱序命中', async () => {
    const app = scanApp([[dated('1', '2026-11-12')], [dated('2', '2026-11-11')],
        [dated('3', '2026-11-10')], [dated('4', '2026-11-13')]]);
    app.element('#old-stop').checked = false;
    app.element('#pages').value = '4';
    await app.scan();
    assert.equal(app.calls.length, 4);
    assert.match(app.element('#report').textContent, /连续旧页提前停止：关闭/);
    assert.match(app.element('#report').textContent, /符合条件：1 条/);
    assert.match(app.element('#report').textContent, /来自第 4 页/);
});

test('扫描结束才显示下载区，不自动下载；本帖下载遵循 pic_ids 顺序', async () => {
    const app = scanApp([[dated('123', '2026-11-13', {
        pic_ids: ['b', 'a'], pic_num: 2, pics: [],
        pic_infos: { a: { largest: { url: 'https://wx1.sinaimg.cn/orj360/a.jpg' } },
            b: { largest: { url: 'https://wx1.sinaimg.cn/orj360/b.png' } } },
    })]]);
    app.element('#pages').value = '1';
    await app.scan();
    assert.equal(app.downloads.length, 0);
    assert.equal(app.element('#media-panel').hidden, false);
    assert.match(app.element('#media-summary').textContent, /可下载候选 2 张/);
    await app.downloadPost();
    assert.deepEqual(app.imageRequests.map((item) => item.url),
        ['https://wx1.sinaimg.cn/large/b.png', 'https://wx1.sinaimg.cn/large/a.jpg']);
    assert.equal(app.downloads[0].name, '测试账号_2026-11-13_123_01.png');
    assert.equal(app.downloads[0].url.type, 'image/png');
    assert.deepEqual([...new Uint8Array(await app.downloads[0].url.arrayBuffer())], [137, 80, 78, 71, 13, 10, 26, 10, 0]);
    assert.equal(app.imageRequests[0].anonymous, true);
    assert.equal(app.imageRequests[0].headers.Referer, 'https://weibo.com/');
    assert.match(app.element('.status').textContent, /2\/2 张/);
});

test('拒绝非新浪域名和伪装域名，缺图位置保留且不下载', async () => {
    const app = scanApp([[dated('123', '2026-11-13', {
        pic_num: 3, pic_ids: ['a', 'b', 'c'], pics: [],
        pic_infos: { a: { large: { url: 'https://sinaimg.cn.evil.test/large/a.jpg' } },
            b: { large: { url: 'javascript:alert(1)' } } },
    })]]);
    app.element('#pages').value = '1';
    await app.scan();
    assert.match(app.element('#media-summary').textContent, /列表 3 张/);
    assert.match(app.element('#media-summary').textContent, /可下载候选 0 张/);
    assert.equal(app.element('#download-post').disabled, true);
    await app.downloadPost();
    assert.equal(app.downloads.length, 0);
});

test('单张下载可切换为接口候选，且不会下载其他图片', async () => {
    const app = scanApp([[dated('123', '2026-11-13', { pics: [], pic_infos: {
        a: { largest: { url: 'https://wx1.sinaimg.cn/orj360/a.jpg' } },
        b: { largest: { url: 'https://wx1.sinaimg.cn/orj360/b.jpg' } },
    } })]]);
    app.element('#pages').value = '1';
    await app.scan();
    let row = app.element('#media-list').children.find((child) => child.className === 'media-row');
    const select = row.children.find((child) => child.events?.change);
    select.value = 'https://wx1.sinaimg.cn/orj360/a.jpg';
    select.events.change();
    row = app.element('#media-list').children.find((child) => child.className === 'media-row');
    await row.children.find((child) => child.className === 'download-image').events.click();
    assert.equal(app.downloads.length, 1);
    assert.equal(app.imageRequests[0].url, 'https://wx1.sinaimg.cn/orj360/a.jpg');
    assert.match(app.element('#media-list').textContent, /下载管理器报告完成/);
});

test('下载失败停止队列，不尝试更低画质或其他图片', async () => {
    const app = scanApp([[dated('123', '2026-11-13')]], {
        downloadImpl: (options) => { queueMicrotask(() => options.onerror({ error: 'not_enabled' })); },
    });
    app.element('#pages').value = '1';
    await app.scan();
    await app.downloadPost();
    assert.equal(app.downloads.length, 1);
    assert.match(app.element('.status').textContent, /not_enabled/);
    assert.equal(app.element('#scan').disabled, false);
});

test('停止下载调用中止接口，迟到的完成回调不会标记成功', async () => {
    let aborted = false;
    const app = scanApp([[dated('123', '2026-11-13')]], {
        downloadImpl: () => ({ abort: () => { aborted = true; } }),
    });
    app.element('#pages').value = '1';
    await app.scan();
    const pending = app.downloadPost();
    await new Promise((resolve) => setImmediate(resolve));
    app.stop();
    await pending;
    app.downloads[0].onload();
    assert.equal(aborted, true);
    assert.equal(app.downloads.length, 1);
    assert.match(app.element('.status').textContent, /0\/2 张/);
    assert.doesNotMatch(app.element('#media-list').textContent, /下载管理器报告完成/);
});

test('HTML、CDN 拒绝和验证页重定向均不保存，并显示具体原因', async () => {
    for (const [response, expected] of [
        [{ status: 200, response: new TextEncoder().encode('<html>验证</html>').buffer,
            responseHeaders: 'Content-Type: text/html' }, /图片校验失败.*text\/html/],
        [{ status: 403 }, /CDN 返回 HTTP 403/],
        [{ status: 200, finalUrl: 'https://weibo.com/login' }, /重定向到了非新浪图片地址/],
    ]) {
        const app = scanApp([[dated('123', '2026-11-13')]], {
            imageImpl: (options) => { queueMicrotask(() => options.onload(response)); },
        });
        app.element('#pages').value = '1';
        await app.scan();
        await app.downloadPost();
        assert.equal(app.imageRequests.length, 1);
        assert.equal(app.downloads.length, 0);
        assert.match(app.element('.status').textContent, expected);
    }
});

test('扩展名按实际文件头确定，不使用链接后缀', async () => {
    const app = scanApp([[dated('123', '2026-11-13')]], {
        imageImpl: (options) => { queueMicrotask(() => options.onload({ status: 200,
            response: new Uint8Array([137, 80, 78, 71, 13, 10, 26, 10, 0]).buffer })); },
    });
    app.element('#pages').value = '1';
    await app.scan();
    await app.downloadPost();
    assert.ok(app.downloads.every((item) => item.name.endsWith('.png')));
    assert.ok(app.downloads.every((item) => item.url.type === 'image/png'));
});

test('图片读取中可中止，之后到达的图片响应不触发保存', async () => {
    let aborted = false;
    const app = scanApp([[dated('123', '2026-11-13')]], {
        imageImpl: () => ({ abort: () => { aborted = true; } }),
    });
    app.element('#pages').value = '1';
    await app.scan();
    const pending = app.downloadPost();
    app.stop();
    await pending;
    app.imageRequests[0].onload({ status: 200, response: new Uint8Array([255, 216, 255]).buffer });
    assert.equal(aborted, true);
    assert.equal(app.downloads.length, 0);
});

test('本地保存失败保留管理器返回的诊断详情', async () => {
    const app = scanApp([[dated('123', '2026-11-13')]], {
        downloadImpl: (options) => { queueMicrotask(() => options.onerror({ error: 'not_succeeded',
            details: { reason: 'USER_CANCELED' } })); },
    });
    app.element('#pages').value = '1';
    await app.scan();
    await app.downloadPost();
    assert.match(app.element('.status').textContent, /本地保存失败.*not_succeeded.*USER_CANCELED/);
});

test('跨帖批量按顺序执行，重新扫描及刷新后跳过成功记录', async () => {
    const storage = new Map();
    const pages = [[dated('111', '2026-11-13'), dated('222', '2026-11-13')]];
    const first = scanApp(pages, { storage });
    first.element('#pages').value = '1';
    await first.scan();
    await first.downloadAll();
    assert.equal(first.downloads.length, 4);
    assert.match(first.downloads[0].name, /_111_01/);
    assert.match(first.downloads[2].name, /_222_01/);
    assert.equal(storage.size, 5);
    await first.downloadAll();
    assert.equal(first.downloads.length, 4);
    assert.match(first.element('.status').textContent, /跳过 4 张/);
    const refreshed = scanApp(pages, { storage });
    refreshed.element('#pages').value = '1';
    await refreshed.scan();
    assert.equal(refreshed.element('#stat-pending').textContent, '0');
    await refreshed.downloadAll();
    assert.equal(refreshed.downloads.length, 0);
});

test('批量停止后保留成功记录，刷新重扫只下载剩余部分', async () => {
    const storage = new Map();
    const pages = [[dated('111', '2026-11-13'), dated('222', '2026-11-13')]];
    const first = scanApp(pages, { storage, fastWait: false });
    first.element('#pages').value = '1';
    await first.scan();
    const pending = first.downloadAll();
    await new Promise((resolve) => setImmediate(resolve));
    first.stop();
    await pending;
    assert.equal(first.downloads.length, 1);
    assert.equal(storage.size, 2);
    assert.equal(first.element('#progress-track').attributes['aria-valuenow'], '1');
    assert.equal(first.element('#progress-track').attributes['aria-valuemax'], '4');
    assert.equal(first.element('#progress-fill').style.width, '25%');
    assert.equal(first.element('#stop').hidden, true);
    const resumed = scanApp(pages, { storage });
    resumed.element('#pages').value = '1';
    await resumed.scan();
    await resumed.downloadAll();
    assert.equal(resumed.downloads.length, 3);
    assert.match(resumed.element('.status').textContent, /跳过成功记录 1 张/);
    assert.equal(storage.size, 5);
    assert.equal(resumed.element('#progress-fill').style.width, '100%');
    assert.equal(resumed.element('#stat-pending').textContent, '0');
});

test('单张重下忽略成功记录，取消跳过选项也可重新批量下载', async () => {
    const app = scanApp([[dated('111', '2026-11-13')]]);
    app.element('#pages').value = '1';
    await app.scan();
    await app.downloadAll();
    const row = app.element('#media-list').children.find((child) => child.className === 'media-row');
    await row.children.find((child) => child.className === 'download-image').events.click();
    assert.equal(app.downloads.length, 3);
    app.element('#skip-completed').checked = false;
    await app.downloadAll();
    assert.equal(app.downloads.length, 5);
});

test('失败或取消不生成成功记录，写入记录失败会停止后续下载', async () => {
    const fail = scanApp([[dated('111', '2026-11-13')]], {
        downloadImpl: (options) => queueMicrotask(() => options.onerror({ error: 'not_succeeded' })),
    });
    fail.element('#pages').value = '1';
    await fail.scan();
    await fail.downloadAll();
    assert.equal(fail.storage.size, 0);
    const storageFail = scanApp([[dated('111', '2026-11-13')]], {
        storageWriteImpl: () => { throw new Error('磁盘已满'); },
    });
    storageFail.element('#pages').value = '1';
    await storageFail.scan();
    await storageFail.downloadAll();
    assert.equal(storageFail.downloads.length, 1);
    assert.equal(storageFail.storage.size, 0);
    assert.match(storageFail.element('.status').textContent, /成功记录写入失败/);
});

test('切换候选地址后不复用其他候选的成功记录', async () => {
    const app = scanApp([[dated('111', '2026-11-13', { pics: [], pic_ids: ['a'], pic_num: 1,
        pic_infos: { a: { largest: { url: 'https://wx1.sinaimg.cn/orj360/a.jpg' } } } })]]);
    app.element('#pages').value = '1';
    await app.scan();
    await app.downloadAll();
    const row = app.element('#media-list').children.find((child) => child.className === 'media-row');
    const select = row.children.find((child) => child.events?.change);
    select.value = 'https://wx1.sinaimg.cn/orj360/a.jpg';
    select.events.change();
    await app.downloadAll();
    assert.equal(app.downloads.length, 2);
    assert.equal(app.imageRequests[1].url, select.value);
});

function zipFiles(buffer) {
    // 通过中央目录读取 ZIP，再由系统 tar 独立解包验证。
    const eocd = buffer.length - 22;
    assert.equal(buffer.readUInt32LE(eocd), 0x06054b50);
    const count = buffer.readUInt16LE(eocd + 10);
    let offset = buffer.readUInt32LE(eocd + 16);
    const files = new Map();
    for (let index = 0; index < count; index += 1) {
        assert.equal(buffer.readUInt32LE(offset), 0x02014b50);
        assert.equal(buffer.readUInt16LE(offset + 10), 0);
        assert.equal(buffer.readUInt16LE(offset + 8), 0x0800);
        const size = buffer.readUInt32LE(offset + 24);
        const nameLength = buffer.readUInt16LE(offset + 28);
        const name = buffer.subarray(offset + 46, offset + 46 + nameLength).toString('utf8');
        const local = buffer.readUInt32LE(offset + 42);
        assert.equal(buffer.readUInt32LE(local), 0x04034b50);
        const data = local + 30 + buffer.readUInt16LE(local + 26) + buffer.readUInt16LE(local + 28);
        files.set(name, buffer.subarray(data, data + size));
        offset += 46 + nameLength + buffer.readUInt16LE(offset + 30) + buffer.readUInt16LE(offset + 32);
    }
    assert.equal(offset, eocd);
    return files;
}

test('同月不同日微博合并、不同月份分包，中文清单可由系统 tar 解包', async () => {
    const app = scanApp([[dated('111', '2026-11-13'), dated('222', '2026-11-12'), dated('333', '2026-10-30')]]);
    app.element('#start').value = '2026-10-01';
    app.element('#pages').value = '1';
    await app.scan();
    await app.downloadDates();
    assert.equal(app.downloads.length, 2);
    assert.equal(app.downloads[0].name, '测试账号_12345_2026-11.zip');
    assert.equal(app.downloads[1].name, '测试账号_12345_2026-10.zip');
    assert.equal(app.downloads[0].url.name, app.downloads[0].name);
    assert.equal(app.downloads[0].url.type, 'application/zip');
    const buffer = Buffer.from(await app.downloads[0].url.arrayBuffer());
    const files = zipFiles(buffer);
    assert.equal(files.size, 5);
    assert.ok([...files.keys()].every((name) => name.startsWith('2026-11/') && name.split('/').length === 2));
    const manifest = JSON.parse(files.get('2026-11/归档清单.json').toString('utf8'));
    assert.equal(manifest.images.length, 4);
    assert.equal(manifest.expectedInScannedPosts, 6);
    assert.equal(manifest.availableInScannedPosts, 4);
    assert.equal(manifest.month, '2026-11');
    assert.deepEqual([...files.get(manifest.images[0].path)], [255,216,255,0]);
    const output = path.join(__dirname, '..', 'output', 'playwright');
    fs.mkdirSync(output, { recursive: true });
    const archive = path.join(output, 'date-package-test.zip');
    fs.writeFileSync(archive, buffer);
    const { spawnSync } = require('node:child_process');
    const unpacked = spawnSync('tar', ['-xOf', archive, manifest.images[0].path]);
    assert.equal(unpacked.status, 0, unpacked.stderr?.toString());
    assert.deepEqual([...unpacked.stdout], [255,216,255,0]);
    assert.equal(Object.keys(app.storage.get('archive-history-v1:12345').posts).length, 3);
});

test('ZIP 跳过单张历史，成功打包的图片可在普通批量中跳过', async () => {
    const app = scanApp([[dated('111', '2026-11-13')]]);
    app.element('#pages').value = '1';
    await app.scan();
    const row = app.element('#media-list').children.find((child) => child.className === 'media-row');
    await row.children.find((child) => child.className === 'download-image').events.click();
    assert.equal(app.storage.size, 2);
    await app.downloadDates();
    assert.equal(app.downloads.length, 2);
    const files = zipFiles(Buffer.from(await app.downloads[1].url.arrayBuffer()));
    assert.equal(JSON.parse(files.get('2026-11/归档清单.json').toString()).images.length, 1);
    assert.equal(app.storage.size, 2);
    await app.downloadAll();
    assert.equal(app.downloads.length, 2);
});

test('月份包读取失败时不保存不完整包，已完成月份包和历史保留', async () => {
    let request = 0;
    const app = scanApp([[dated('111', '2026-11-13'), dated('222', '2026-10-12')]], {
        imageImpl: (options) => {
            request += 1;
            queueMicrotask(() => options.onload(request > 2 ? { status: 403 } :
                { status: 200, response: new Uint8Array([255,216,255,0]).buffer }));
        },
    });
    app.element('#start').value = '2026-10-01';
    app.element('#pages').value = '1';
    await app.scan();
    await app.downloadDates();
    assert.equal(app.downloads.length, 1);
    assert.match(app.element('.status').textContent, /已保存 1 包 \/ 2 张/);
    assert.match(app.element('.status').textContent, /HTTP 403/);
    assert.equal(app.storage.size, 1);
    assert.equal(Object.keys(app.storage.get('archive-history-v1:12345').posts).length, 1);
});

test('打包可以取消，读取中的迟到响应不会保存 ZIP', async () => {
    const app = scanApp([[dated('111', '2026-11-13')]], { imageImpl: () => ({ abort() {} }) });
    app.element('#pages').value = '1';
    await app.scan();
    const pending = app.downloadDates();
    app.stop();
    await pending;
    app.imageRequests[0].onload({ status: 200, response: new Uint8Array([255,216,255,0]).buffer });
    assert.equal(app.downloads.length, 0);
    assert.match(app.element('.status').textContent, /当前未保存月份包不保留/);
    assert.equal(app.element('#download-dates').disabled, false);
});

test('单月份一千多张小图仍只生成一个包，图片直接放年月文件夹', async () => {
    const ids = Array.from({ length: 1001 }, (_, index) => String(index));
    const app = scanApp([[dated('111', '2026-11-13', { pic_ids: ids, pics: [], pic_num: ids.length,
        pic_infos: Object.fromEntries(ids.map((id) => [id, { large: { url: `https://wx1.sinaimg.cn/large/${id}.jpg` } }])) })]]);
    app.element('#pages').value = '1';
    await app.scan();
    await app.downloadDates();
    assert.equal(app.downloads.length, 1);
    assert.equal(app.downloads[0].name, '测试账号_12345_2026-11.zip');
    const first = zipFiles(Buffer.from(await app.downloads[0].url.arrayBuffer()));
    assert.equal(JSON.parse(first.get('2026-11/归档清单.json').toString()).images.length, 1001);
    assert.ok([...first.keys()].every((name) => name.split('/').length === 2 && name.startsWith('2026-11/')));
});

test('月份打包最多三路并发，保留图片顺序且不再逐张等待 2.5 秒', async () => {
    let active = 0, maximum = 0;
    const ids = ['a', 'b', 'c', 'd', 'e', 'f', 'g'];
    const app = scanApp([[dated('111', '2026-11-13', { pic_num: 7, pic_ids: ids, pics: [],
        pic_infos: Object.fromEntries(ids.map((id) => [id, { large: { url: `https://wx1.sinaimg.cn/large/${id}.jpg` } }])) })]], {
        imageImpl: (options) => {
            active += 1;
            maximum = Math.max(maximum, active);
            const timer = setImmediate(() => {
                active -= 1;
                options.onload({ status: 200, response: new Uint8Array([255,216,255,0]).buffer });
            });
            return { abort: () => { clearImmediate(timer); active -= 1; } };
        },
    });
    app.element('#pages').value = '1';
    await app.scan();
    await app.downloadDates();
    assert.equal(maximum, 3);
    assert.equal(app.imageRequests.length, 7);
    assert.ok(!app.waits.some((ms) => ms >= 2500 && ms <= 3000));
    const files = zipFiles(Buffer.from(await app.downloads[0].url.arrayBuffer()));
    const manifest = JSON.parse(files.get('2026-11/归档清单.json').toString());
    assert.deepEqual(manifest.images.map((image) => image.imageId), ids);
});

test('实时速度按收到的增量字节采样，不重复累计同一进度事件', async () => {
    const clock = { now: 100000 };
    const pendingRequests = [];
    const app = scanApp([[dated('111', '2026-11-13')]], {
        clock, imageImpl: (options) => { pendingRequests.push(options); return { abort() {} }; },
    });
    app.element('#pages').value = '1';
    await app.scan();
    const pending = app.downloadDates();
    assert.equal(pendingRequests.length, 2);
    for (const options of pendingRequests) options.onprogress({ loaded: 512, total: 1024 });
    clock.now += 1000;
    app.tickSpeed();
    assert.match(app.element('#transfer-speed').textContent, /1.0 KB\/s · 1.0 KB/);
    for (const options of pendingRequests) options.onprogress({ loaded: 512, total: 1024 });
    clock.now += 1000;
    app.tickSpeed();
    assert.match(app.element('#transfer-speed').textContent, /0.0 KB\/s · 1.0 KB/);
    const data = new Uint8Array(1024);
    data.set([255,216,255]);
    for (const options of pendingRequests) options.onload({ status: 200, response: data.buffer });
    await pending;
    assert.match(app.element('#transfer-speed').textContent, /平均 .* · 2.0 KB/);
});

test('图片与 ZIP 使用同名 File，解码中文前缀且去掉非法路径字符', async () => {
    const app = scanApp([[dated('111', '2026-11-13')]]);
    app.element('#pages').value = '1';
    app.element('#filename-prefix').value = '%E8%B5%B5%E4%BB%8A%E9%BA%A6angel/收藏';
    await app.scan();
    await app.downloadAll();
    assert.equal(app.downloads[0].name, '赵今麦angel_收藏_2026-11-13_111_01.jpg');
    assert.ok(app.downloads[0].url instanceof File);
    assert.equal(app.downloads[0].url.name, app.downloads[0].name);
    app.element('#skip-completed').checked = false;
    await app.downloadDates();
    const archive = app.downloads[2];
    assert.match(archive.name, /^赵今麦angel_收藏_12345_2026-11\.zip$/);
    assert.equal(archive.url.name, archive.name);
    const buffer = Buffer.from(await archive.url.arrayBuffer());
    const extraStart = 30 + buffer.readUInt16LE(26);
    assert.equal(buffer.readUInt16LE(extraStart), 0x7075);
    const extraName = buffer.subarray(extraStart + 9, extraStart + 9 + buffer.readUInt16LE(26)).toString('utf8');
    assert.match(extraName, /赵今麦angel_收藏_2026-11-13_111_01.jpg$/);
});

test('月份 ZIP 成功后保存微博历史，刷新重扫识别完整保存并跳过', async () => {
    const storage = new Map();
    const pages = [[dated('111', '2026-11-13', { pic_num: 2, pic_ids: ['a', 'b'] })]];
    const first = scanApp(pages, { storage });
    first.element('#pages').value = '1';
    await first.scan();
    await first.downloadDates();
    const saved = storage.get('archive-history-v1:12345').posts['post-111'];
    assert.equal(Object.keys(saved.images).length, 2);
    assert.ok(Object.values(saved.images).every((image) => image.method === 'zip' && image.archive.endsWith('.zip')));
    const second = scanApp(pages, { storage });
    second.element('#pages').value = '1';
    await second.scan();
    assert.match(second.element('#report').textContent, /保存历史：已保存 2\/2/);
    assert.match(second.element('#post-select').textContent, /已保存 2\/2/);
    second.viewHistory();
    assert.match(second.element('#history-list').textContent, /已保存 2\/2/);
    assert.match(second.element('#history-list').textContent, /ZIP：/);
    await second.downloadDates();
    assert.equal(second.downloads.length, 0);
    assert.match(second.element('.status').textContent, /已按历史跳过 2 张/);
    second.element('#uid').value = '999';
    second.viewHistory();
    assert.match(second.element('#history-list').textContent, /UID 999 · 0 条/);
});

test('旧版单张成功记录可迁移为部分微博历史', async () => {
    const storage = new Map([['archive-download-v1:12345:111:a:1', {
        url: 'https://wx1.sinaimg.cn/large/a.jpg', name: '旧版已保存.jpg', size: 4, type: 'jpg',
        savedAt: '2026-11-18T12:00:00Z',
    }]]);
    const app = scanApp([[dated('111', '2026-11-13')]], { storage });
    app.element('#pages').value = '1';
    await app.scan();
    assert.match(app.element('#report').textContent, /保存历史：部分保存 1\/3/);
    app.viewHistory();
    assert.match(app.element('#history-list').textContent, /部分保存 1\/3/);
    assert.equal(Object.keys(storage.get('archive-history-v1:12345').posts['post-111'].images).length, 1);
});

test('ZIP 本地保存失败或取消不会写入保存历史', async () => {
    for (const cancel of [false, true]) {
        const app = scanApp([[dated('111', '2026-11-13')]], {
            downloadImpl: (options) => {
                if (!cancel) queueMicrotask(() => options.onerror({ error: 'not_succeeded' }));
                return { abort() {} };
            },
        });
        app.element('#pages').value = '1';
        await app.scan();
        const pending = app.downloadDates();
        if (cancel) {
            await new Promise((resolve) => setImmediate(resolve));
            app.stop();
        }
        await pending;
        assert.equal(app.storage.size, 0);
        assert.equal(app.element('#stat-pending').textContent, '2');
    }
});

test('并发批次一项失败会中止其余请求，未完成月份不保存历史', async () => {
    let aborted = 0;
    const requests = [];
    const ids = ['a', 'b', 'c', 'd'];
    const app = scanApp([[dated('111', '2026-11-13', { pic_num: 4, pics: [], pic_ids: ids,
        pic_infos: Object.fromEntries(ids.map((id) => [id, { large: { url: `https://wx1.sinaimg.cn/large/${id}.jpg` } }])) })]], {
        imageImpl: (options) => { requests.push(options); return { abort: () => { aborted += 1; } }; },
    });
    app.element('#pages').value = '1';
    await app.scan();
    const pending = app.downloadDates();
    assert.equal(requests.length, 3);
    requests[0].onerror({ status: 0 });
    await pending;
    assert.equal(aborted, 2);
    assert.equal(requests.length, 3);
    assert.equal(app.downloads.length, 0);
    assert.equal(app.storage.size, 0);
    assert.match(app.element('.status').textContent, /网络错误/);
    assert.equal(app.element('#download-dates').disabled, false);
});

test('下载显示已用、剩余及北京时间完成预测，结束后计时固定', async () => {
    const clock = { now: 100000 };
    const app = scanApp([[dated('111', '2026-11-13')]], {
        clock, imageImpl: () => ({ abort() {} }),
    });
    app.element('#pages').value = '1';
    await app.scan();
    const pending = app.downloadAll();
    assert.equal(app.element('#task-remaining').textContent, '采样中');
    for (let second = 0; second < 3; second += 1) { clock.now += 1000; app.tickWatch(); }
    app.imageRequests[0].onload({ status: 200, response: new Uint8Array([255,216,255,0]).buffer });
    await new Promise((resolve) => setTimeout(resolve, 10));
    assert.equal(app.element('#task-elapsed').textContent, '00:00:03');
    assert.equal(app.element('#task-remaining').textContent, '约 00:00:03');
    assert.match(app.element('#task-finish').textContent, /08:01:46/);
    assert.equal(app.imageRequests.length, 2);
    for (let second = 0; second < 3; second += 1) { clock.now += 1000; app.tickWatch(); }
    app.imageRequests[1].onload({ status: 200, response: new Uint8Array([255,216,255,0]).buffer });
    await pending;
    assert.equal(app.element('#task-elapsed').textContent, '00:00:06');
    assert.equal(app.element('#task-remaining').textContent, '任务已结束');
    assert.match(app.element('#task-finish').textContent, /08:01:46/);
    clock.now += 100000;
    app.tickWatch();
    app.visibility('hidden');
    assert.equal(app.element('#task-elapsed').textContent, '00:00:06');
    assert.match(app.element('#runtime-health').textContent, /任务已结束/);
});

test('页面在后台不直接判异常，明显心跳延迟后暂缓完成预测', async () => {
    const clock = { now: 100000 };
    const app = scanApp([[dated('111', '2026-11-13')]], { clock, imageImpl: () => ({ abort() {} }) });
    app.element('#pages').value = '1';
    await app.scan();
    const pending = app.downloadAll();
    app.visibility('hidden');
    assert.match(app.element('#runtime-health').textContent, /页面在后台 · 暂未发现异常/);
    clock.now += 1500;
    app.tickWatch();
    assert.equal(app.element('#task-remaining').textContent, '采样中');
    clock.now += 7000;
    app.tickWatch();
    assert.match(app.element('#runtime-health').textContent, /检测到计时中断 00:00:07/);
    assert.equal(app.element('#task-finish').textContent, '暂不估计');
    app.visibility('visible');
    assert.match(app.element('#runtime-health').textContent, /恢复运行/);
    app.stop();
    await pending;
    assert.match(app.element('#runtime-health').textContent, /本轮检测到计时中断/);
});

test('无心跳延迟但长时间无进展时提示等待，收到新字节后恢复', async () => {
    const clock = { now: 100000 };
    const app = scanApp([[dated('111', '2026-11-13')]], { clock, imageImpl: () => ({ abort() {} }) });
    app.element('#pages').value = '1';
    await app.scan();
    const pending = app.downloadAll();
    for (let tick = 0; tick < 30; tick += 1) { clock.now += 1500; app.tickWatch(); }
    assert.match(app.element('#runtime-health').textContent, /无新进展/);
    assert.equal(app.element('#task-finish').textContent, '暂不估计');
    app.imageRequests[0].onprogress({ loaded: 100, total: 1000 });
    app.tickWatch();
    assert.match(app.element('#runtime-health').textContent, /前台运行/);
    app.stop();
    await pending;
});

test('收到页面冻结及恢复通知时显示对应运行状态', async () => {
    const clock = { now: 100000 };
    const app = scanApp([[dated('111', '2026-11-13')]], { clock, imageImpl: () => ({ abort() {} }) });
    app.element('#pages').value = '1';
    await app.scan();
    const pending = app.downloadAll();
    app.documentEvent('freeze');
    assert.match(app.element('#runtime-health').textContent, /收到冻结通知/);
    clock.now += 20000;
    app.documentEvent('resume');
    assert.match(app.element('#runtime-health').textContent, /检测到计时中断 00:00:20/);
    app.stop();
    await pending;
});

test('图片全部读取后仍在保存 ZIP 时，不误报剩余零秒或已完成', async () => {
    const clock = { now: 100000 };
    const app = scanApp([[dated('111', '2026-11-13')]], {
        clock, downloadImpl: () => ({ abort() {} }),
    });
    app.element('#pages').value = '1';
    await app.scan();
    const pending = app.downloadDates();
    await new Promise((resolve) => setImmediate(resolve));
    assert.equal(app.downloads.length, 1);
    assert.equal(app.element('#progress-fill').style.width, '100%');
    assert.equal(app.element('#task-remaining').textContent, '正在本地保存');
    assert.equal(app.element('#task-finish').textContent, '等待保存完成');
    clock.now += 2000;
    app.tickWatch();
    app.downloads[0].onload();
    await pending;
    assert.equal(app.element('#task-elapsed').textContent, '00:00:02');
    assert.equal(app.element('#task-remaining').textContent, '任务已结束');
});

test('扫描时间预测注明按页数上限估计，并可提前停止', async () => {
    const clock = { now: 100000 };
    const responses = [];
    const app = scanApp([], { clock, fetchImpl: (url, options) => new Promise((resolve, reject) => {
        responses.push(resolve);
        options.signal.addEventListener('abort', () => reject(new DOMException('取消', 'AbortError')));
    }) });
    const pending = app.scan();
    assert.equal(app.element('#remaining-label').textContent, '剩余（按页数上限）');
    assert.equal(app.element('#task-finish').textContent, '扫描可能提前结束');
    for (let second = 0; second < 3; second += 1) { clock.now += 1000; app.tickWatch(); }
    responses[0]({ ok: true, status: 200, text: async () => JSON.stringify({ ok: 1,
        data: { list: [dated('111', '2026-11-13')] } }) });
    await new Promise((resolve) => setTimeout(resolve, 10));
    assert.equal(app.element('#task-remaining').textContent, '约 00:00:27');
    app.stop();
    await pending;
    assert.equal(app.element('#task-remaining').textContent, '任务已结束');
});

test('恰好达到单包字节预算时仍只保存一个月份包', async () => {
    const app = scanApp([[dated('111', '2026-11-13')]], { zipByteLimit: 8 });
    app.element('#pages').value = '1';
    await app.scan();
    await app.downloadDates();
    assert.equal(app.downloads.length, 1);
    assert.equal(app.downloads[0].name, '测试账号_12345_2026-11.zip');
});

test('超出大小预算才分包，各包保持年月单层目录且不丢失图片', async () => {
    const app = scanApp([[dated('111', '2026-11-13'), dated('222', '2026-11-12')]], { zipByteLimit: 8 });
    app.element('#start').value = '2026-11-01';
    app.element('#pages').value = '1';
    await app.scan();
    await app.downloadDates();
    assert.equal(app.downloads.length, 2);
    assert.equal(app.downloads[0].name, '测试账号_12345_2026-11_第01包.zip');
    assert.equal(app.downloads[1].name, '测试账号_12345_2026-11_第02包.zip');
    const paths = [];
    for (const [index, download] of app.downloads.entries()) {
        const files = zipFiles(Buffer.from(await download.url.arrayBuffer()));
        assert.ok([...files.keys()].every((name) => name.split('/').length === 2 && name.startsWith('2026-11/')));
        const manifest = JSON.parse(files.get('2026-11/归档清单.json').toString());
        assert.equal(manifest.part, index + 1);
        assert.equal(manifest.images.length, 2);
        paths.push(...manifest.images.map((image) => image.path));
    }
    assert.equal(new Set(paths).size, 4);
});

test('后续大小分包保存失败时只保留已经保存分包的历史', async () => {
    let saves = 0;
    const app = scanApp([[dated('111', '2026-11-13'), dated('222', '2026-11-12')]], {
        zipByteLimit: 8, downloadImpl: (options) => {
            saves += 1;
            queueMicrotask(() => saves === 1 ? options.onload() : options.onerror({ error: 'not_succeeded' }));
        },
    });
    app.element('#start').value = '2026-11-01';
    app.element('#pages').value = '1';
    await app.scan();
    await app.downloadDates();
    const history = app.storage.get('archive-history-v1:12345');
    assert.deepEqual(Object.keys(history.posts), ['post-111']);
    assert.equal(Object.keys(history.posts['post-111'].images).length, 2);
    assert.match(app.element('.status').textContent, /已保存 1 包 \/ 2 张/);
    assert.equal(app.element('#stat-pending').textContent, '2');
});
