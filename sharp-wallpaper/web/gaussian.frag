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
void main() {
    float radius2 = dot(delta,delta);
    if (radius2 > 9.) discard;
    float alpha = tint.a * exp(-0.5*radius2);
    if (depthPass) {
        // 按原有远近顺序混合逆深度和覆盖率，保留半透明发丝的贡献。
        result = vec4(depthMotion.x, 1., 0., alpha);
        return;
    }
    vec3 paint = tint.rgb;
    if (detail > 0. && all(greaterThanEqual(photoUV, vec2(0.))) && all(lessThanEqual(photoUV, vec2(1.)))) {
        // 照片从左上角开始，离屏深度纹理则从左下角开始。
        vec2 ref = textureLod(referenceDepth, vec2(photoUV.x, 1. - photoUV.y), 0.).rg;
        float gap = abs(depthMotion.x - ref.r / max(ref.g, .001)) * depthMotion.y;
        // 原视角中被挡住的背景不能取用前景颜色。按重投影误差平滑退出。
        float visible = (1. - smoothstep(.55, 2., gap)) * smoothstep(.01, .15, ref.g);
        vec2 ratio = vec2(textureSize(photo, 0)) / (sampleStep * 768.);
        vec3 source = textureLod(photo, photoUV, log2(max(ratio.x, ratio.y))).rgb;
        vec3 diff = abs(paint - source);
        float error = max(diff.r, max(diff.g, diff.b));
        // 侧移时降低遮挡交界处的纹理权重。
        float confidence = 1. - motionWeight * smoothstep(.08, .34, error);
        paint = mix(paint, source, visible * confidence * detail);
    }
    result = vec4(paint, alpha);
}
