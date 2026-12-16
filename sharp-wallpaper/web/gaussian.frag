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
uniform vec2 sampleStep;

float textureConfidence(vec2 uv, float colorError) {
    // 逆深度及其平方按相同覆盖率混合，双线性取样同时考虑相邻像素。
    vec3 ref = textureLod(referenceDepth, vec2(uv.x, 1. - uv.y), 0.).rgb;
    vec2 moments = ref.rb / max(ref.g, .001);
    float mean = moments.x;
    float spread = sqrt(max(0., moments.y - mean * mean));
    float gap = abs(depthMotion.x - mean) * depthMotion.y;
    // 抑制半精度取整产生的微小波动。只有前后景在屏幕上分离时才减弱纹理。
    float mixedDepth = smoothstep(.06, .22, spread / max(mean, .001));
    float separation = smoothstep(0., 4., spread * depthMotion.y);
    float visible = (1. - smoothstep(0., 2., gap)) * smoothstep(.01, .15, ref.g);
    // 深度稳定且对齐时，保留原片中高斯颜色没有记录的细节。
    float risk = max(mixedDepth, smoothstep(0., 1., gap));
    float colorPenalty = motionWeight * smoothstep(.08, .34, colorError) * mix(.5, 1., risk);
    return visible * (1. - .85 * mixedDepth * separation) * (1. - colorPenalty);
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
        vec2 ratio = vec2(textureSize(photo, 0)) / (sampleStep * 768.);
        vec3 source = textureLod(photo, photoUV, log2(max(ratio.x, ratio.y))).rgb;
        vec3 diff = abs(paint - source);
        float error = max(diff.r, max(diff.g, diff.b));
        paint = mix(paint, source, textureConfidence(photoUV, error) * detail);
    }
    result = vec4(paint, alpha);
}
