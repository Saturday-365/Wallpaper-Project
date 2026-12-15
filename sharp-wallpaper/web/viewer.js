'use strict';


const canvas = document.querySelector('canvas');
const original = document.querySelector('img');
const statusText = document.querySelector('output');
let strength = 0.5;
let smoothing = 0.6;
let detail = 0.8;
let refresh = () => {};
let sceneStatus = statusText.textContent;
let still = false;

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
    refresh();
}

original.onload = () => { if (still) statusText.hidden = true; };
original.onerror = () => {
    original.removeAttribute('src');
    if (still) statusText.textContent = '静态原图缺失或损坏，请切回视差动画或重新导出。';
};
window.wallpaperPropertyListener = {
    applyUserProperties(properties) {
        if (properties.displaymode) setDisplayMode(properties.displaymode.value === 'static');
        if (properties.parallax) {
            strength = Math.max(0, Math.min(1, Number(properties.parallax.value)/100));
            refresh();
        }
        if (properties.smoothing) {
            const value = Number(properties.smoothing.value);
            if (Number.isFinite(value)) smoothing = Math.max(0, Math.min(1, value/100));
            refresh();
        }
        if (properties.detail) {
            const value = Number(properties.detail.value);
            if (Number.isFinite(value)) detail = Math.max(0, Math.min(1, value/100));
            refresh();
        }
    }
};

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
        const uniforms = Object.fromEntries(['viewport','focal','principal','eye','sampleStep','smoothing','detail'].map(
            key => [key, gl.getUniformLocation(program, key)]));
        const maxPixels = Math.min(camera.width*camera.height, camera.maxPixels || 1920*1080);
        const maxViewport = gl.getParameter(gl.MAX_VIEWPORT_DIMS);
        const blendTarget = createBlendTarget(gl);
        let textured = false;
        if (window.sharpTexture) {
            const image = new Image();
            image.onload = () => {
                if (Math.max(image.width, image.height) > gl.getParameter(gl.MAX_TEXTURE_SIZE)) return;
                const texture = gl.createTexture();
                if (!texture) return;
                gl.bindTexture(gl.TEXTURE_2D, texture);
                gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
                gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
                gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR_MIPMAP_LINEAR);
                gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, image);
                gl.generateMipmap(gl.TEXTURE_2D);
                textured = gl.getError() === gl.NO_ERROR;
                if (!textured) gl.deleteTexture(texture);
                refresh();
            };
            image.src = window.sharpTexture;
        }
        let mouseX = 0, mouseY = 0, eyeX = 0, eyeY = 0, frame = 0;
        function draw() {
            frame = 0;
            if (still) return;
            // 控制像素总量，鼠标静止后停止绘制。
            const ratio = Math.min(devicePixelRatio || 1, Math.sqrt(maxPixels/(innerWidth*innerHeight)),
                maxViewport[0]/innerWidth, maxViewport[1]/innerHeight);
            const w = Math.max(1, Math.min(maxPixels, Math.floor(innerWidth*ratio)));
            const h = Math.max(1, Math.min(Math.floor(maxPixels/w), Math.floor(innerHeight*ratio)));
            if (canvas.width !== w || canvas.height !== h) { canvas.width = w; canvas.height = h; }
            const scale = 1.04*Math.max(w/camera.width, h/camera.height);
            const targetX = mouseX*strength, targetY = mouseY*strength;
            eyeX += (targetX-eyeX)*0.35;
            eyeY += (targetY-eyeY)*0.35;
            if (Math.abs(targetX-eyeX)+Math.abs(targetY-eyeY) <= 0.001) {
                eyeX = targetX;
                eyeY = targetY;
            }
            blendTarget.begin(w, h, smoothing > 0);
            gl.viewport(0, 0, w, h);
            gl.clear(gl.COLOR_BUFFER_BIT);
            gl.uniform2f(uniforms.viewport, w, h);
            // SHARP 将 1536 × 1536 输入按步长 2 采样。用完整投影尺寸，兼容居中裁切。
            gl.uniform2f(uniforms.sampleStep, scale*camera.width/768, scale*camera.height/768);
            gl.uniform1f(uniforms.smoothing, smoothing);
            gl.uniform1f(uniforms.detail, textured ? detail : 0);
            gl.uniform2f(uniforms.focal, scale*camera.fx, scale*camera.fy);
            gl.uniform2f(uniforms.principal, w/2+scale*(camera.cx-camera.width/2), h/2+scale*(camera.cy-camera.height/2));
            gl.uniform2f(uniforms.eye, eyeX*camera.nearDepth*0.026, eyeY*camera.nearDepth*0.018);
            gl.drawArraysInstanced(gl.TRIANGLE_STRIP, 0, 4, byteLength/40);
            blendTarget.present();
            if (eyeX !== targetX || eyeY !== targetY) refresh();
        }
        refresh = () => {
            if (still) blendTarget.release();
            if (still && frame) {
                cancelAnimationFrame(frame);
                frame = 0;
            }
            if (!still && !frame && !document.hidden) frame = requestAnimationFrame(draw);
        };
        addEventListener('mousemove', e => {
            mouseX = Math.max(-1, Math.min(1, 2*e.clientX/innerWidth-1));
            mouseY = Math.max(-1, Math.min(1, 2*e.clientY/innerHeight-1));
            refresh();
        });
        document.documentElement.addEventListener('mouseleave', () => { mouseX = mouseY = 0; refresh(); });
        addEventListener('resize', refresh);
        document.addEventListener('visibilitychange', refresh);
        canvas.addEventListener('webglcontextlost', e => {
            e.preventDefault();
            showSceneError('显卡上下文已中断，正在等待恢复…');
        });
        canvas.addEventListener('webglcontextrestored', () => location.reload());
        sceneStatus = '';
        if (!still) statusText.hidden = true;
        refresh();
    } catch (error) {
        showSceneError('场景加载失败：' + error.message);
    }
}
