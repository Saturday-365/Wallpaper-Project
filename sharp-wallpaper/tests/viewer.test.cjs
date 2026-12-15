// 仅模拟缓冲区生命周期，实际着色器需另用 WebGL 2 验证。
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
