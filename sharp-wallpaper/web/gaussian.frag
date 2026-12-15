in vec2 delta;
flat in vec4 tint;
out vec4 result;
in vec2 photoUV;
flat in float motionWeight;
uniform sampler2D photo;
uniform float detail;
uniform vec2 sampleStep;
void main() {
    float radius2 = dot(delta,delta);
    if (radius2 > 9.) discard;
    vec3 paint = tint.rgb;
    if (detail > 0. && all(greaterThanEqual(photoUV, vec2(0.))) && all(lessThanEqual(photoUV, vec2(1.)))) {
        vec2 ratio = vec2(textureSize(photo, 0)) / (sampleStep * 768.);
        vec3 source = textureLod(photo, photoUV, log2(max(ratio.x, ratio.y))).rgb;
        vec3 diff = abs(paint - source);
        float error = max(diff.r, max(diff.g, diff.b));
        // 侧移时降低遮挡交界处的纹理权重。
        float confidence = 1. - motionWeight * smoothstep(.08, .34, error);
        paint = mix(paint, source, confidence * detail);
    }
    result = vec4(paint, tint.a*exp(-0.5*radius2));
}
