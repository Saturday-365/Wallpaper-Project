in vec2 delta;
flat in vec4 tint;
out vec4 result;
void main() {
    float radius2 = dot(delta,delta);
    if (radius2 > 9.) discard;
    result = vec4(tint.rgb, tint.a*exp(-0.5*radius2));
}
