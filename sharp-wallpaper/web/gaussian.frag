in vec2 delta;
flat in vec4 tint;
out vec4 result;
in vec2 photoUV;
flat in float motionWeight;
flat in vec2 depthMotion;
uniform sampler2D photo;
uniform highp sampler2D referenceDepth;
uniform bool depthPass;
uniform float detail;
uniform float photoLod;

float textureConfidence(vec2 uv, float colorError, out float stability) {
    // 逆深度及其平方按相同覆盖率混合，双线性取样同时考虑相邻像素。
    vec3 ref = textureLod(referenceDepth, vec2(uv.x, 1. - uv.y), 0.).rgb;
    vec2 moments = ref.rb / max(ref.g, .001);
    float mean = moments.x;
    float gap = abs(depthMotion.x - mean) * depthMotion.y;
    float visible = (1. - smoothstep(0., 2., gap)) * smoothstep(.01, .15, ref.g);
    if (visible <= 0.) {
        stability = 0.;
        return 0.;
    }
    float spread = sqrt(max(0., moments.y - mean * mean));
    // 抑制半精度取整产生的微小波动。只有前后景在屏幕上分离时才减弱纹理。
    float relativeSpread = spread / max(mean, .001);
    float rejection = 0.;
    float mixedDepth = 0.;
    if (relativeSpread > .045) {
        float offset = spread * depthMotion.y;
        mixedDepth = smoothstep(.06, .22, relativeSpread);
        float separation = smoothstep(0., 4., offset);
        // 明暗反差大的混合轮廓容易把前景颜色带到背景。按像素分离距离平滑收回纹理。
        float offset2 = offset * offset;
        float spill = smoothstep(.035, .18, colorError) * smoothstep(.045, .15, relativeSpread);
        float halo = spill * (offset2 / (offset2 + 1.9));
        rejection = max(.85 * mixedDepth * separation, halo);
    }
    // 深度稳定且对齐时，保留原片中高斯颜色没有记录的细节。
    float risk = max(mixedDepth, smoothstep(0., 1., gap));
    stability = 1. - risk;
    float colorPenalty = motionWeight * smoothstep(.08, .34, colorError) * mix(.5, 1., risk);
    return visible * (1. - rejection) * (1. - colorPenalty);
}

vec3 blendPhoto(vec3 paint) {
    vec3 source = textureLod(photo, photoUV, photoLod).rgb;
    vec3 diff = abs(paint - source);
    float stability;
    float confidence = textureConfidence(photoUV, max(diff.r, max(diff.g, diff.b)), stability);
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

void main() {
    float radius2 = dot(delta,delta);
    if (radius2 > 9.) discard;
    float alpha = tint.a * exp(-0.5*radius2);
    if (depthPass) {
        // 限制极近点的逆深度，避免平方超过半精度浮点的范围。
        float z = min(depthMotion.x, 255.);
        result = vec4(z, 1., z*z, alpha);
        return;
    }
    vec3 paint = tint.rgb;
    if (detail > 0. && all(greaterThanEqual(photoUV, vec2(0.))) && all(lessThanEqual(photoUV, vec2(1.)))) {
        paint = blendPhoto(paint);
    }
    result = vec4(paint, alpha);
}
