import { readFile, writeFile, rename, copyFile, mkdir, mkdtemp, rm } from 'node:fs/promises';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

// 读取 SHARP 导出的标量 PLY；步长按文件头计算，避开未对齐的二进制起点。
function readScene(bytes) {
    const header = bytes.subarray(0, 65536).toString('latin1');
    const end = /^end_header\r?\n/m.exec(header);
    if (!end || !/^ply\r?\nformat binary_little_endian 1\.0\r?\n/.test(header))
        throw new Error('需要 SHARP 导出的二进制小端 PLY。');
    const sizes = { float: 4, int: 4, uint: 4, uchar: 1 };
    const elements = new Map();
    let element;
    for (const line of header.slice(0, end.index).trim().split(/\r?\n/)) {
        const [key, name, value] = line.split(/\s+/);
        if (key === 'element') {
            element = { count: Number(value), stride: 0, fields: new Map() };
            elements.set(name, element);
        } else if (key === 'property') {
            if (!element || !Object.hasOwn(sizes, name)) throw new Error('不支持的 PLY 属性类型。');
            element.fields.set(value, { offset: element.stride, type: name });
            element.stride += sizes[name];
        }
    }
    let offset = end.index + end[0].length;
    for (const item of elements.values()) {
        item.start = offset;
        offset += item.count * item.stride;
        if (!Number.isSafeInteger(item.count) || item.count < 0 || offset > bytes.length)
            throw new Error('PLY 数据不完整。');
    }
    function values(name) {
        const item = elements.get(name);
        const field = item?.fields.get(name);
        if (!field) return [];
        const readers = { float: 'readFloatLE', uint: 'readUInt32LE', int: 'readInt32LE', uchar: 'readUInt8' };
        return Array.from({ length: item.count }, (_, i) =>
            bytes[readers[field.type]](item.start + i * item.stride + field.offset));
    }
    const v = elements.get('vertex');
    const fields = 'x y z f_dc_0 f_dc_1 f_dc_2 opacity scale_0 scale_1 scale_2 rot_0 rot_1 rot_2 rot_3'.split(' ');
    const offsets = fields.map(name => {
        const field = v?.fields.get(name);
        if (field?.type !== 'float') throw new Error('缺少高斯属性 ' + name);
        return field.offset;
    });
    const intrinsic = values('intrinsic');
    const [width, height] = intrinsic.length === 4 ? intrinsic.slice(2) : values('image_size');
    const [fx, fy, cx, cy] = intrinsic.length === 4
        ? [intrinsic[0], intrinsic[1], width / 2, height / 2]
        : [intrinsic[0], intrinsic[4], intrinsic[2], intrinsic[5]];
    if (![fx, fy, width, height].every(n => Number.isFinite(n) && n > 0) || ![cx, cy].every(Number.isFinite))
        throw new Error('缺少有效的 SHARP 相机内参。');
    const data = Buffer.allocUnsafe(v.count * 40);
    const depth = new Float32Array(v.count);
    let count = 0;
    for (let i = 0; i < v.count; i++) {
        const base = v.start + i * v.stride;
        const [x,y,z,red,green,blue,opacity,s0,s1,s2,qw,qx,qy,qz] = offsets.map(k => bytes.readFloatLE(base + k));
        const alpha = 1 / (1 + Math.exp(-opacity));
        if (!(z > 0 && alpha >= 1 / 255)) continue;
        // 提前计算对称协方差，只给 GPU 上传六个独立分量。
        const norm = Math.hypot(qw,qx,qy,qz);
        const w = qw/norm, a = qx/norm, b = qy/norm, c = qz/norm;
        const rowX = [1-2*(b*b+c*c), 2*(a*b-w*c), 2*(a*c+w*b)];
        const rowY = [2*(a*b+w*c), 1-2*(a*a+c*c), 2*(b*c-w*a)];
        const rowZ = [2*(a*c-w*b), 2*(b*c+w*a), 1-2*(a*a+b*b)];
        const varX = Math.exp(2*s0), varY = Math.exp(2*s1), varZ = Math.exp(2*s2);
        function covariance(a, b) {
            return a[0]*b[0]*varX + a[1]*b[1]*varY + a[2]*b[2]*varZ;
        }
        const packed = [x,y,z, covariance(rowX,rowX), covariance(rowX,rowY),
            covariance(rowX,rowZ), covariance(rowY,rowY), covariance(rowY,rowZ), covariance(rowZ,rowZ)];
        if (!packed.every(Number.isFinite)) continue;
        const start = count * 40;
        packed.forEach((n,j) => data.writeFloatLE(n, start + j*4));
        [red,green,blue].forEach((n,j) => {
            data[start+36+j] = Math.round(255 * Math.max(0, Math.min(1, 0.5 + 0.2820947918*n)));
        });
        data[start+39] = Math.round(alpha*255);
        depth[count++] = z;
    }
    if (!count) throw new Error('场景没有可见的高斯。');
    // 相机只做横向和纵向平移，深度顺序始终相同。
    const order = Uint32Array.from({ length: count }, (_,i) => i).sort((a,b) => depth[b]-depth[a]);
    const sorted = Buffer.allocUnsafe(40*count);
    order.forEach((src,i) => data.copy(sorted, i*40, src*40, src*40+40));
    return { camera: { width, height, fx, fy, cx, cy, nearDepth: depth[order[Math.floor(count*0.9)]] }, sorted };
}

async function build(input, output, quality = '1080p') {
    if (!input || !output) throw new Error('用法：node build.mjs <SHARP.ply> <壁纸输出目录>');
    const { camera, sorted } = readScene(await readFile(input));
    const pixelLimits = { '720p': 1280*720, '1080p': 1920*1080, '1440p': 2560*1440,
        '4k': 3840*2160, 'original': camera.width*camera.height };
    if (!Object.hasOwn(pixelLimits, quality)) throw new Error('未知的画布质量设置。');
    camera.maxPixels = Math.min(camera.width*camera.height, pixelLimits[quality]);
    const template = fileURLToPath(new URL('./web/', import.meta.url));
    await mkdir(output, { recursive: true });
    const staging = await mkdtemp(path.join(output, '.build-'));
    try {
        // 用本地脚本分块传输，双击 HTML 和引擎预览都无需服务器。
        const chunks = [];
        const chunkSize = 40 * 16384;
        for (let i = 0; i < sorted.length; i += chunkSize)
            chunks.push(sorted.subarray(i, i+chunkSize).toString('base64'));
        await writeFile(path.join(staging,'scene.js'),
            'loadSharpScene(' + JSON.stringify(camera) + ',' + sorted.length + ',[\n' +
            chunks.map(chunk => JSON.stringify(chunk)).join(',\n') + '\n]);\n');
        // 网页与 Qt 预览共用高斯投影着色器；成品仍是可直接打开的离线网页。
        const [vertex, fragment, viewer] = await Promise.all(
            ['gaussian.vert', 'gaussian.frag', 'viewer.js'].map(name => readFile(path.join(template, name), 'utf8')));
        const preamble = '#version 300 es\nprecision highp float;\n';
        await writeFile(path.join(staging, 'viewer.js'), "'use strict';\n" +
            'const vertexSource = ' + JSON.stringify(preamble + vertex) + ';\n' +
            'const fragmentSource = ' + JSON.stringify(preamble + fragment) + ';\n' + viewer);
        for (const name of ['index.html','project.json'])
            await copyFile(path.join(template,name), path.join(staging,name));
        for (const name of ['viewer.js','scene.js','index.html','project.json'])
            await rename(path.join(staging,name), path.join(output,name));
    } finally {
        await rm(staging, { recursive: true, force: true });
    }
    console.log(`已打包 ${sorted.length/40} 个高斯，原图 ${camera.width} × ${camera.height}，输出 ${path.resolve(output)}`);
}

build(...process.argv.slice(2)).catch(error => { console.error(error.message); process.exitCode = 1; });
