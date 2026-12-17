// 模拟播放器属性和纹理生命周期，实际着色器需另用 WebGL 2 验证。
const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const source = fs.readFileSync(path.join(__dirname, '../web/viewer.js'), 'utf8');
const context = vm.createContext({window: {}, document: {querySelector: () => ({})}});
vm.runInContext(source, context);

function fixture(available, complete) {
    const stats = {created: 0, freed: 0, presented: 0, bound: null};
    const gl = {
        getExtension: () => available,
        getParameter: () => 8192,
        createFramebuffer() { stats.created++; return {}; },
        createRenderbuffer: () => ({}),
        bindFramebuffer(_, target) { stats.bound = target; },
        bindRenderbuffer() {}, renderbufferStorage() {}, framebufferRenderbuffer() {},
        NO_ERROR: 0, getError: () => 0, FRAMEBUFFER_COMPLETE: true,
        checkFramebufferStatus: () => complete,
        blitFramebuffer() { stats.presented++; },
        deleteFramebuffer() { stats.freed++; },
        deleteRenderbuffer() {},
    };
    const target = context.createBlendTarget(gl);
    function draw(width = 1920, enabled = true) {
        target.begin(width, 1080, enabled);
        target.present();
        assert.equal(stats.bound, null);
    }
    return {draw, stats};
}

test('复用半精度缓冲，尺寸变化时重建，关闭抑制时释放', () => {
    const {draw, stats} = fixture(true, true);
    draw(); draw(); draw(2560); draw(2560, false);
    assert.deepEqual(stats, {created: 2, freed: 2, presented: 3, bound: null});
});

test('扩展缺失、显存分配失败或超过像素预算时直接绘制', () => {
    for (const [available, complete, width, attempts] of [
        [false, true, 1920, 0], [true, false, 1920, 1], [true, true, 8192, 0],
    ]) {
        const {draw, stats} = fixture(available, complete);
        draw(width); draw(width);
        assert.deepEqual(stats, {created: attempts, freed: attempts, presented: 0, bound: null});
    }
});

function depthFixture(available = true, complete = true) {
    const stats = {draws: [], freed: 0, unit: 0, bound: null, texture: null};
    const gl = {
        TEXTURE0: 0, TEXTURE1: 1, NO_ERROR: 0, FRAMEBUFFER_COMPLETE: true,
        getExtension: () => available, getParameter: () => 4096,
        createFramebuffer: () => ({}), createTexture: () => ({}),
        activeTexture(unit) { stats.unit = unit; },
        bindTexture(_, texture) { assert.equal(stats.unit, 1); stats.texture = texture; },
        bindFramebuffer(_, target) { stats.bound = target; },
        RGBA16F: 0x881A,
        texStorage2D(_, levels, format) {
            assert.equal(levels, 1);
            assert.equal(format, gl.RGBA16F);
        },
        texParameteri() {}, framebufferTexture2D() {},
        getError: () => 0, checkFramebufferStatus: () => complete,
        deleteFramebuffer() { stats.freed++; },
        deleteTexture() { stats.texture = null; stats.freed++; },
    };
    const depth = context.createReferenceDepth(gl, {width: 4320, height: 7680}, 1920*1080);
    function prepare(value) {
        const ok = depth.prepare(value, (w, h) => {
            assert.ok(stats.bound);
            assert.equal(stats.texture, null);
            stats.draws.push([w, h]);
        });
        assert.equal(stats.bound, null);
        assert.equal(stats.unit, 0);
        assert.equal(!!stats.texture, ok);
        return ok;
    }
    return {depth, stats, prepare};
}

test('以原片比例生成深度图，复用至颗粒抑制改变或纹理释放', () => {
    const {depth, stats, prepare} = depthFixture();
    for (const n of [.6, .6, 0, 0]) assert.ok(prepare(n));
    assert.deepEqual(stats.draws, [[1080, 1920], [1080, 1920]]);
    depth.release();
    depth.release();
    assert.equal(stats.freed, 2);
    assert.ok(prepare(0));
    assert.equal(stats.draws.length, 3);
});

test('深度缓冲不可用时停止重试，恢复默认纹理单元和画布', () => {
    for (const available of [false, true]) {
        const {depth, stats, prepare} = depthFixture(available, false);
        assert.equal(prepare(.6), false);
        assert.equal(prepare(0), false);
        assert.equal(depth.available(), false);
        assert.equal(stats.draws.length, 0);
        assert.equal(stats.freed, available ? 2 : 0);
    }
});

test('异步纹理只上传一次，切回静态后不接受过期结果', () => {
    const images = [];
    let uploads = 0, releases = 0, frames = 0;
    context.Image = class {
        constructor() {
            this.width = 4096;
            this.height = 2304;
            images.push(this);
        }
    };
    const gl = {
        getParameter: () => 4096,
        createTexture: () => ({}),
        bindTexture() {}, texParameteri() {}, generateMipmap() {},
        texImage2D() { uploads++; }, deleteTexture() { releases++; },
        getError: () => 0, NO_ERROR: 0,
    };
    const sampler = context.createPhotoSampler(gl, 'test', () => frames++);
    sampler.setEnabled(false);
    assert.equal(images.length, 0);
    sampler.setEnabled(true);
    const late = images[0].onload;
    sampler.setEnabled(false);
    sampler.setEnabled(true);
    late();
    assert.equal(uploads, 0);
    images[1].onload();
    sampler.setEnabled(true);
    assert.equal(sampler.ready(), true);
    // 缩小使用两个方向中较大的比例，放大仍使用第 0 层。
    assert.equal(sampler.lod(1024, 576), 2);
    assert.equal(sampler.lod(2048, 576), 2);
    assert.equal(sampler.lod(1024, 1152), 2);
    assert.equal(sampler.lod(8192, 4608), 0);
    assert.equal(sampler.lod(3072, 1728), Math.log2(4/3));
    sampler.setEnabled(false);
    assert.equal(sampler.ready(), false);
    assert.equal(sampler.lod(1024, 576), 0);
    assert.deepEqual([images.length, uploads, frames, releases], [2, 1, 1, 1]);
});

test('一次属性变更只刷新一次，过滤重复值、无效值和越界值', () => {
    const env = vm.createContext({window: {}, document: {querySelector: () => ({})}, frames: 0});
    vm.runInContext(source + '\nrefresh = () => frames++;', env);
    const apply = env.window.wallpaperPropertyListener.applyUserProperties;
    apply({parallax: {value: 0}, smoothing: {value: 40}, detail: {value: 120}});
    apply({parallax: {value: 0}, detail: {value: 100}});
    apply({parallax: {value: 'abc'}, smoothing: {value: 40}});
    assert.equal(env.frames, 1);
    assert.equal(vm.runInContext('strength === 0 && smoothing === .4 && detail === 1', env), true);
});

test('显示区域只移动铺满后超出的宽或高，不使用防露边余量', () => {
    const camera = {width: 1600, height: 900};
    const offset = (w, h, position) => Array.from(context.framingOffset(w, h, camera, position), n => n || 0);
    assert.deepEqual(offset(720, 540, 0), [120, 0]);
    assert.deepEqual(offset(720, 540, 1), [-120, 0]);
    assert.deepEqual(offset(1280, 540, .25), [0, 45]);
    assert.deepEqual(offset(1280, 540, 1), [0, -90]);
    assert.deepEqual(offset(720, 540, .5), [0, 0]);
    assert.deepEqual(offset(960, 540, 1), [0, 0]);
});

test('静态和视差共用取景位置，单独调整位置不改变视差强度', () => {
    const env = vm.createContext({window: {}, document: {querySelector: () => ({style: {}, getAttribute: () => true})}});
    vm.runInContext(source, env);
    const apply = env.window.wallpaperPropertyListener.applyUserProperties;
    const state = () => vm.runInContext('JSON.stringify([still, framing, original.style.objectPosition, strength])', env);
    apply({framing: {value: 25}, displaymode: {value: 'static'}});
    assert.equal(state(), '[true,0.25,"25% 25%",0.5]');
    apply({framing: {value: 120}});
    apply({displaymode: {value: 'parallax'}});
    assert.equal(state(), '[false,1,"100% 100%",0.5]');
    apply({framing: {value: -20}});
    assert.equal(state(), '[false,0,"0% 0%",0.5]');
});

test('持续移动时按时间限帧，不随显示器刷新率增加绘制量', () => {
    for (const hz of [60, 120, 144, 165, 240]) {
        for (const rate of [15, 24, 30, 60]) {
            const tick = context.frameClock();
            let draws = 0;
            for (let i = 0; i < hz*5; i++) if (tick(i*1000/hz, rate)) draws++;
            assert.ok(Math.abs(draws - rate*5) <= 1, [hz, rate, draws].join('/'));
            assert.ok(tick(6000, rate) > 0);
            assert.equal(tick(6001, rate), 0);
        }
    }
});

test('播放方式与帧率独立设置，未知值保持原状', () => {
    const env = vm.createContext({window: {}, document: {querySelector: () => ({})}});
    vm.runInContext(source, env);
    const listener = env.window.wallpaperPropertyListener;
    assert.ok(vm.runInContext('light && fps === 30', env));
    listener.applyUserProperties({fps:{value:'15'}, renderer:{value:'layers'}});
    listener.applyUserProperties({fps:{value:-1}, renderer:{value:'other'}});
    assert.ok(vm.runInContext('!light && fps === 15', env));
    listener.setPaused(true);
    assert.ok(vm.runInContext('paused', env));
});
