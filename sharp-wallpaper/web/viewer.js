'use strict';


const canvas = document.querySelector('canvas');
const original = document.querySelector('img');
const statusText = document.querySelector('output');
let strength = 0.5;
let smoothing = 0.6;
let detail = 0.8;
let framing = 0.5;
let refresh = () => {};
let updateTexture = () => {};
let sceneStatus = statusText.textContent;
let still = false;
let light = true;
let fps = 30;
let paused = false;

// 使用渲染时间戳限帧，保留不足一帧的余量，兼容 60、144、165 Hz 和引擎自带的限帧。
function frameClock() {
    let last = -Infinity, due = -Infinity;
    return (now, rate) => {
        if (!Number.isFinite(now)) return .35;
        if (now + .25 < due) return 0;
        const interval = 1000 / rate;
        const dt = Math.min(50, now - last);
        due = Math.max(due + interval, now + interval * .5);
        if (now - last > 2 * interval) due = now + interval;
        last = now;
        return 1 - Math.pow(.65, dt * .06);
    };
}

function showSceneError(message) {
    sceneStatus = message;
    if (!still) {
        statusText.hidden = false;
        statusText.textContent = message;
    }
}

function setDisplayMode(staticPhoto) {
    still = staticPhoto;
    canvas.hidden = still;
    original.hidden = !still;
    if (still && !original.getAttribute('src')) original.src = 'original.png';
    statusText.textContent = still ? '正在载入原图…' : sceneStatus;
    statusText.hidden = still ? original.naturalWidth > 0 : !sceneStatus;
}

original.onload = () => { if (still) statusText.hidden = true; };
original.onerror = () => {
    original.removeAttribute('src');
    if (still) statusText.textContent = '静态原图缺失或损坏，请切回视差动画或重新导出。';
};
window.wallpaperPropertyListener = {
    setPaused(value) {
        paused = !!value;
        refresh();
    },
    applyUserProperties(properties) {
        const renderer = properties.renderer?.value;
        const nextLight = renderer === 'light' ? true : renderer === 'layers' ? false : light;
        const rate = Number(properties.fps?.value);
        const nextFps = [15,24,30,60].includes(rate) ? rate : fps;
        const nextStill = properties.displaymode ? properties.displaymode.value === 'static' : still;
        const slider = (key, current) => {
            const value = Number(properties[key]?.value);
            return Number.isFinite(value) ? Math.max(0, Math.min(1, value/100)) : current;
        };
        const nextStrength = slider('parallax', strength);
        const nextSmoothing = slider('smoothing', smoothing);
        const nextDetail = slider('detail', detail);
        const nextFraming = slider('framing', framing);
        if (nextLight === light && nextFps === fps && nextStill === still && nextStrength === strength &&
            nextSmoothing === smoothing && nextDetail === detail && nextFraming === framing) return;
        if (nextFraming !== framing) {
            framing = nextFraming;
            original.style.objectPosition = `${framing*100}% ${framing*100}%`;
        }
        light = nextLight;
        fps = nextFps;
        strength = nextStrength;
        smoothing = nextSmoothing;
        detail = nextDetail;
        if (nextStill !== still) setDisplayMode(nextStill);
        updateTexture();
        refresh();
    }
};

// 只平移铺满屏幕后被裁掉的部分，保留视差动画的 4% 防露边余量。
function framingOffset(w, h, camera, position) {
    const cover = Math.max(w/camera.width, h/camera.height);
    return [(cover*camera.width-w)*(.5-position), (cover*camera.height-h)*(.5-position)];
}

function makeProgram(gl) {
    const program = gl.createProgram();
    for (const [type, source] of [[gl.VERTEX_SHADER, vertexSource], [gl.FRAGMENT_SHADER, fragmentSource]]) {
        const shader = gl.createShader(type);
        gl.shaderSource(shader, source);
        gl.compileShader(shader);
        if (!gl.getShaderParameter(shader, gl.COMPILE_STATUS)) throw Error(gl.getShaderInfoLog(shader));
        gl.attachShader(program, shader);
        gl.deleteShader(shader);
    }
    gl.linkProgram(program);
    if (!gl.getProgramParameter(program, gl.LINK_STATUS)) throw Error(gl.getProgramInfoLog(program));
    gl.useProgram(program);
    return program;
}

// 半精度缓冲只用于高斯叠加。分辨率过高或设备不支持时沿用默认画布。
function createBlendTarget(gl) {
    let supported = !!(gl.getExtension('EXT_color_buffer_float') || gl.getExtension('EXT_color_buffer_half_float'));
    const limit = gl.getParameter(gl.MAX_RENDERBUFFER_SIZE);
    let buffer, target, width, height;
    function release() {
        if (target) gl.deleteFramebuffer(target);
        if (buffer) gl.deleteRenderbuffer(buffer);
        target = buffer = null;
    }
    function begin(w, h, enabled) {
        if (!supported || !enabled || w*h > 3840*2160 || Math.max(w,h) > limit) {
            release();
            return;
        }
        if (target && width === w && height === h) {
            gl.bindFramebuffer(gl.FRAMEBUFFER, target);
            return;
        }
        release();
        width = w;
        height = h;
        target = gl.createFramebuffer();
        buffer = gl.createRenderbuffer();
        if (target && buffer) {
            gl.bindFramebuffer(gl.FRAMEBUFFER, target);
            gl.bindRenderbuffer(gl.RENDERBUFFER, buffer);
            gl.renderbufferStorage(gl.RENDERBUFFER, gl.RGBA16F, w, h);
            gl.framebufferRenderbuffer(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.RENDERBUFFER, buffer);
            gl.bindRenderbuffer(gl.RENDERBUFFER, null);
            if (gl.getError() === gl.NO_ERROR &&
                gl.checkFramebufferStatus(gl.FRAMEBUFFER) === gl.FRAMEBUFFER_COMPLETE) return;
        }
        gl.bindFramebuffer(gl.FRAMEBUFFER, null);
        supported = false;
        release();
    }
    function present() {
        if (!target) return;
        gl.bindFramebuffer(gl.DRAW_FRAMEBUFFER, null);
        gl.blitFramebuffer(0,0,width,height, 0,0,width,height, gl.COLOR_BUFFER_BIT, gl.NEAREST);
        gl.bindFramebuffer(gl.FRAMEBUFFER, null);
    }
    return {begin, present, release};
}

// 用完整原片的视角生成逆深度图。窗口比例和鼠标位置不会改变这张图。
function createReferenceDepth(gl, camera, maxPixels) {
    const limit = Math.min(2048, gl.getParameter(gl.MAX_TEXTURE_SIZE));
    const ratio = Math.min(1, limit/Math.max(camera.width, camera.height),
        Math.sqrt(maxPixels/(camera.width*camera.height)));
    const w = Math.max(1, Math.floor(camera.width*ratio));
    const h = Math.max(1, Math.floor(camera.height*ratio));
    let target, texture, lastSmoothing;
    let supported = !!(gl.getExtension('EXT_color_buffer_float') || gl.getExtension('EXT_color_buffer_half_float'));
    function release() {
        if (target) gl.deleteFramebuffer(target);
        if (texture) gl.deleteTexture(texture);
        target = texture = lastSmoothing = null;
    }
    function prepare(smoothing, draw) {
        if (!supported) return false;
        if (texture && lastSmoothing === smoothing) return true;
        gl.activeTexture(gl.TEXTURE1);
        if (!texture) {
            texture = gl.createTexture();
            target = gl.createFramebuffer();
            if (texture && target) {
                gl.bindTexture(gl.TEXTURE_2D, texture);
                // 逆深度、覆盖率和逆深度平方共用一次预绘。
                gl.texStorage2D(gl.TEXTURE_2D, 1, gl.RGBA16F, w, h);
                gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR);
                gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
                gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
                gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
                gl.bindFramebuffer(gl.FRAMEBUFFER, target);
                gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.TEXTURE_2D, texture, 0);
            }
            supported = gl.getError() === gl.NO_ERROR && !!(texture && target) &&
                gl.checkFramebufferStatus(gl.FRAMEBUFFER) === gl.FRAMEBUFFER_COMPLETE;
        } else {
            gl.bindFramebuffer(gl.FRAMEBUFFER, target);
        }
        if (supported) {
            // 深度预绘时先解绑，不能同时采样当前绘制目标。
            gl.bindTexture(gl.TEXTURE_2D, null);
            draw(w, h);
            lastSmoothing = smoothing;
            gl.bindTexture(gl.TEXTURE_2D, texture);
        } else {
            release();
        }
        gl.bindFramebuffer(gl.FRAMEBUFFER, null);
        gl.activeTexture(gl.TEXTURE0);
        return supported;
    }
    return {prepare, release, available: () => supported};
}

// 仅在需要时解码并上传原图纹理。异步回调必须属于当前这次加载。
function createPhotoSampler(gl, source, redraw) {
    let texture, pending, failed = false;
    let width, height;
    function setEnabled(enabled) {
        if (!enabled) {
            if (pending) pending.onload = pending.onerror = null;
            pending = null;
            if (texture) gl.deleteTexture(texture);
            texture = null;
            return;
        }
        if (!source || texture || pending || failed) return;
        const image = pending = new Image();
        image.onerror = () => { pending = null; failed = true; };
        image.onload = () => {
            if (pending !== image) return;
            pending = null;
            if (Math.max(image.width, image.height) > gl.getParameter(gl.MAX_TEXTURE_SIZE)) {
                failed = true;
                return;
            }
            texture = gl.createTexture();
            if (!texture) { failed = true; return; }
            gl.bindTexture(gl.TEXTURE_2D, texture);
            gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
            gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
            gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR_MIPMAP_LINEAR);
            gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, image);
            gl.generateMipmap(gl.TEXTURE_2D);
            if (gl.getError() !== gl.NO_ERROR) {
                failed = true;
                setEnabled(false);
                return;
            }
            width = image.width;
            height = image.height;
            redraw();
        };
        image.src = source;
    }
    // 按整张照片在画布上的投影尺寸选取缩略层，所有高斯共用同一层级。
    function lod(projectedWidth, projectedHeight) {
        return texture ? Math.log2(Math.max(1, width/projectedWidth, height/projectedHeight)) : 0;
    }
    return {setEnabled, lod, ready: () => !!texture};
}

function loadSharpScene(camera, byteLength, chunks) {
    try {
        const gl = canvas.getContext('webgl2', { alpha: false, antialias: false, depth: false });
        if (!gl) throw Error('需要启用 WebGL 2 硬件加速。');
        const program = makeProgram(gl);
        gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer());
        gl.bufferData(gl.ARRAY_BUFFER, byteLength, gl.STATIC_DRAW);
        let offset = 0;
        for (const chunk of chunks) {
            const raw = atob(chunk);
            const bytes = new Uint8Array(raw.length);
            for (let i = 0; i < raw.length; i++) bytes[i] = raw.charCodeAt(i);
            gl.bufferSubData(gl.ARRAY_BUFFER, offset, bytes);
            offset += bytes.length;
        }
        if (offset !== byteLength || gl.getError() !== gl.NO_ERROR) throw Error('显存不足或场景数据不完整。');
        for (let i = 0; i < 4; i++) {
            const isColor = i === 3;
            gl.enableVertexAttribArray(i);
            gl.vertexAttribPointer(i, isColor ? 4 : 3, isColor ? gl.UNSIGNED_BYTE : gl.FLOAT, isColor, 40, i*12);
            gl.vertexAttribDivisor(i, 1);
        }
        gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer());
        gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-3,-3, 3,-3, -3,3, 3,3]), gl.STATIC_DRAW);
        gl.enableVertexAttribArray(4);
        gl.vertexAttribPointer(4, 2, gl.FLOAT, false, 0, 0);
        gl.enable(gl.BLEND);
        gl.blendFunc(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA);
        const uniforms = Object.fromEntries(['viewport','focal','principal','eye','sampleStep','smoothing','detail',
            'nearDepth','depthPass','referenceDepth','frameOffset','photoLod','lightweight'].map(
            key => [key, gl.getUniformLocation(program, key)]));
        gl.uniform1i(uniforms.referenceDepth, 1);
        gl.uniform1f(uniforms.nearDepth, camera.nearDepth);
        const maxPixels = Math.min(camera.width*camera.height, camera.maxPixels || 1920*1080);
        const maxViewport = gl.getParameter(gl.MAX_VIEWPORT_DIMS);
        const blendTarget = createBlendTarget(gl);
        const reference = createReferenceDepth(gl, camera, maxPixels);
        const sampler = createPhotoSampler(gl, window.sharpTexture, () => refresh());
        updateTexture = () => {
            const enabled = !still && (light || detail > 0) && reference.available();
            sampler.setEnabled(enabled);
            if (!enabled) reference.release();
        };
        let mouseX = 0, mouseY = 0, eyeX = 0, eyeY = 0, frame = 0;
        const clock = frameClock();
        function render(w, h, depthPass, weight, fast = false) {
            gl.uniform1i(uniforms.lightweight, fast ? 1 : 0);
            const scale = 1.04*Math.max(w/camera.width, h/camera.height);
            const sx = depthPass ? w/camera.width : scale;
            const sy = depthPass ? h/camera.height : scale;
            gl.viewport(0, 0, w, h);
            gl.clear(gl.COLOR_BUFFER_BIT);
            gl.uniform1i(uniforms.depthPass, depthPass ? 1 : 0);
            const [dx, dy] = depthPass ? [0, 0] : framingOffset(w, h, camera, framing);
            gl.uniform2f(uniforms.frameOffset, dx, dy);
            gl.uniform2f(uniforms.viewport, w, h);
            // SHARP 每层按 768 × 768 采样，深度预绘不加播放时的防露边放大。
            gl.uniform2f(uniforms.sampleStep, sx*camera.width/768, sy*camera.height/768);
            gl.uniform1f(uniforms.smoothing, smoothing);
            gl.uniform1f(uniforms.detail, weight);
            if (weight > 0 || fast) gl.uniform1f(uniforms.photoLod, sampler.lod(sx*camera.width, sy*camera.height));
            gl.uniform2f(uniforms.focal, sx*camera.fx, sy*camera.fy);
            gl.uniform2f(uniforms.principal, w/2+sx*(camera.cx-camera.width/2), h/2+sy*(camera.cy-camera.height/2));
            gl.uniform2f(uniforms.eye, depthPass ? 0 : eyeX*camera.nearDepth*0.026,
                depthPass ? 0 : eyeY*camera.nearDepth*0.018);
            if (fast) {
                gl.disable(gl.BLEND);
                gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
                gl.enable(gl.BLEND);
            } else {
                gl.drawArraysInstanced(gl.TRIANGLE_STRIP, 0, 4, byteLength/40);
            }
        }
        const drawDepth = (w, h) => render(w, h, true, 0);
        function draw(now) {
            frame = 0;
            if (still || paused || document.hidden) return;
            const step = clock(now, fps);
            if (!step) return refresh();
            // 控制像素总量，鼠标静止后停止绘制。
            const ratio = Math.min(devicePixelRatio || 1, Math.sqrt(maxPixels/(innerWidth*innerHeight)),
                maxViewport[0]/innerWidth, maxViewport[1]/innerHeight);
            const w = Math.max(1, Math.min(maxPixels, Math.floor(innerWidth*ratio)));
            const h = Math.max(1, Math.min(Math.floor(maxPixels/w), Math.floor(innerHeight*ratio)));
            if (canvas.width !== w || canvas.height !== h) { canvas.width = w; canvas.height = h; }
            const targetX = mouseX*strength, targetY = mouseY*strength;
            eyeX += (targetX-eyeX)*step;
            eyeY += (targetY-eyeY)*step;
            if (Math.abs(targetX-eyeX)+Math.abs(targetY-eyeY) <= 0.001) {
                eyeX = targetX;
                eyeY = targetY;
            }
            // 显卡无法分配深度图时回退到纯高斯，避免把遮挡物贴到背景。
            if (sampler.ready() && !reference.prepare(smoothing, drawDepth)) sampler.setEnabled(false);
            const fast = light && sampler.ready();
            blendTarget.begin(w, h, !fast && smoothing > 0);
            render(w, h, false, sampler.ready() ? detail : 0, fast);
            blendTarget.present();
            if (eyeX !== targetX || eyeY !== targetY) refresh();
        }
        refresh = () => {
            if (still) blendTarget.release();
            if ((still || paused || document.hidden) && frame) {
                cancelAnimationFrame(frame);
                frame = 0;
            }
            if (!still && !paused && !frame && !document.hidden) frame = requestAnimationFrame(draw);
        };
        function move(x, y) {
            if (x === mouseX && y === mouseY) return;
            mouseX = x;
            mouseY = y;
            if (strength && !still) refresh();
        }
        addEventListener('mousemove', e => move(
            Math.max(-1, Math.min(1, 2*e.clientX/Math.max(innerWidth, 1)-1)),
            Math.max(-1, Math.min(1, 2*e.clientY/Math.max(innerHeight, 1)-1))));
        document.documentElement.addEventListener('mouseleave', () => move(0, 0));
        addEventListener('resize', refresh);
        document.addEventListener('visibilitychange', refresh);
        canvas.addEventListener('webglcontextlost', e => {
            e.preventDefault();
            showSceneError('显卡上下文已中断，正在等待恢复…');
        });
        canvas.addEventListener('webglcontextrestored', () => location.reload());
        sceneStatus = '';
        if (!still) statusText.hidden = true;
        updateTexture();
        refresh();
    } catch (error) {
        showSceneError('场景加载失败：' + error.message);
    }
}
