in vec2 delta;
flat in vec4 tint;
out vec4 result;
in vec2 photoUV;
flat in float motionWeight;
flat in vec2 depthMotion;
flat in float occluder;
uniform vec2 focal, eye, sampleStep;
uniform float nearDepth;
uniform sampler2D photo;
uniform highp sampler2D referenceDepth;
uniform bool depthPass;
uniform bool lightweight;
uniform float detail;
uniform float photoLod;
uniform float smoothing;

float textureConfidence(vec2 uv, float colorError, out float stability, inout float alpha) {
    // 逆深度及其平方按相同覆盖率混合，双线性取样同时考虑相邻像素。
    vec3 ref = textureLod(referenceDepth, vec2(uv.x, 1. - uv.y), 0.).rgb;
    vec2 moments = ref.rb / max(ref.g, .001);
    float mean = moments.x;
    // 逆深度越小越远。保留分离方向，识别原视角中被前景遮住的背景。
    float behind = (mean - depthMotion.x) * depthMotion.y;
    float gap = abs(behind);
    float visible = (1. - smoothstep(0., 2., gap)) * smoothstep(.01, .15, ref.g);
    float spread = sqrt(max(0., moments.y - mean * mean));
    float relativeSpread = spread / max(mean, .001);
    float mixedDepth = smoothstep(.06, .22, relativeSpread);
    float offset = spread * depthMotion.y;
    // 被拒绝的原图纹理下仍可能有悬浮点。仅在分层后减弱与原片冲突的半透明点。
    if (mixedDepth > 0. && offset > 0.) {
        float conflict = smoothstep(.04, .22, colorError);
        float weak = 1. - smoothstep(.50, .96, tint.a);
        // 保留实心前景、低覆盖区和遮挡后真正的背景，避免露底。
        float rear = smoothstep(.05, .40, (mean - depthMotion.x) / max(mean, .001));
        float support = smoothstep(.70, .97, ref.g) * (1. - .5 * rear);
        float strength = smoothstep(0., .65, detail) * smoothstep(0., .60, smoothing);
        alpha *= 1. - .94 * strength * support * mixedDepth * smoothstep(0., 1.6, offset) * conflict * weak;
    }
    if (visible <= 0.) {
        stability = 0.;
        return 0.;
    }
    // 抑制半精度取整产生的微小波动。只有前后景在屏幕上分离时才减弱纹理。
    float rejection = 0.;
    if (relativeSpread > .045) {
        float separation = smoothstep(0., 4., offset);
        // 只在混合轮廓处收回纹理。后层优先露出自身颜色，前层保留颜色一致的原片细节。
        float offset2 = offset * offset;
        float boundary = smoothstep(.045, .12, relativeSpread) * (offset2 / (offset2 + 1.5));
        float background = smoothstep(0., 1., behind);
        float mismatch = smoothstep(.025, .10, colorError);
        float occlusion = boundary * mix(.75, 1., max(background, mismatch));
        rejection = max(.85 * mixedDepth * separation, occlusion);
    }
    // 深度稳定且对齐时，保留原片中高斯颜色没有记录的细节。
    float risk = max(mixedDepth, smoothstep(0., 1., gap));
    stability = 1. - risk;
    float colorPenalty = motionWeight * smoothstep(.08, .34, colorError) * mix(.5, 1., risk);
    return visible * (1. - rejection) * (1. - colorPenalty);
}

vec3 blendPhoto(vec3 paint, inout float alpha) {
    vec3 source = textureLod(photo, photoUV, photoLod).rgb;
    vec3 diff = abs(paint - source);
    float stability;
    float confidence = textureConfidence(photoUV, max(diff.r, max(diff.g, diff.b)), stability, alpha);
    // 稳定度为零时亮度增益恒为 1，直接混合原色即可。
    if (stability <= 0.) return mix(paint, source, confidence * detail);

    // 利用已有的缩略层分离亮度细节，保留原片的色彩，不放大彩色噪点。
    vec3 coarse = textureLod(photo, photoUV, photoLod + 1.1).rgb;
    float high = dot(source - coarse, vec3(.299, .587, .114));
    vec3 base = source - high;
    // 压低微弱波动，只增强中等对比度的纹理，避开强边缘和前后景交界。
    float signal = smoothstep(.012, .05, abs(high));
    float boost = .55 * signal * (1. - smoothstep(.075, .18, abs(high)));
    float gain = mix(1., mix(.58, 1., signal) + boost, stability);
    vec3 enhanced = clamp(base + high * gain, 0., 1.);
    return mix(paint, enhanced, confidence * detail);
}

// 从固定的中心视角深度场反查照片。沿位移积分，避免深度断层处的采样在前后景之间跳动。
vec3 reproject() {
    vec2 shift = focal * eye / (nearDepth * sampleStep * 768.);
    shift = clamp(shift, vec2(-.015), vec2(.015));
    float depth = 0.;
    for (int i = 0; i < 9; ++i) {
        float t = (float(i) + .5) / 9.;
        vec2 uv = photoUV + (1.5 * t - .12) * shift;
        vec2 ref = textureLod(referenceDepth, vec2(uv.x, 1. - uv.y), 0.).rg;
        float z = clamp(ref.x / max(.001, ref.y), .05, 1.22);
        depth += mix(.65, z, smoothstep(.02, .5, ref.y));
    }
    return textureLod(photo, photoUV + shift * (depth / 9.), photoLod).rgb;
}

void main() {
    if (lightweight) {
        result = vec4(reproject(), 1.);
        return;
    }
    float radius2 = dot(delta,delta);
    if (radius2 > 9.) discard;
    float alpha = tint.a * exp(-0.5*radius2);
    if (occluder > 0.) {
        // 不参与原视角深度，也不重新采样前景的照片颜色。
        if (depthPass || detail <= 0. || depthMotion.y <= 0.) discard;
        float gap = occluder - depthMotion.x;
        vec2 shifted = photoUV + focal * eye * gap / (nearDepth * sampleStep * 768.);
        vec3 ref = textureLod(referenceDepth, vec2(shifted.x, 1.-shifted.y), 0.).rgb;
        float visibleDepth = ref.r / max(ref.g, .001);
        vec3 origin = textureLod(referenceDepth, vec2(photoUV.x, 1.-photoUV.y), 0.).rgb;
        float hidden = smoothstep(.12, .72, (origin.r/max(origin.g, .001) - depthMotion.x) / max(gap, .001));
        // 按前景移动后是否仍挡在该像素前方，限制补全层的显示范围。
        float exposed = 1. - smoothstep(.22, .8, (visibleDepth-depthMotion.x) / max(gap, .001));
        float separation = smoothstep(.0, 2.5, gap * depthMotion.y);
        result = vec4(tint.rgb, alpha * hidden * exposed * separation * smoothstep(0., .65, detail));
        return;
    }
    if (depthPass) {
        // 限制极近点的逆深度，避免平方超过半精度浮点的范围。
        float z = min(depthMotion.x, 255.);
        result = vec4(z, 1., z*z, alpha);
        return;
    }
    vec3 paint = tint.rgb;
    if (detail > 0. && all(greaterThanEqual(photoUV, vec2(0.))) && all(lessThanEqual(photoUV, vec2(1.)))) {
        paint = blendPhoto(paint, alpha);
    }
    result = vec4(paint, alpha);
}
