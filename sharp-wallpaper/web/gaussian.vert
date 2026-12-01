layout(location=0) in vec3 center;
layout(location=1) in vec3 covA;
layout(location=2) in vec3 covB;
layout(location=3) in vec4 color;
layout(location=4) in vec2 corner;
uniform vec2 viewport, focal, principal, eye;
out vec2 delta;
flat out vec4 tint;
void main() {
    vec3 p = center - vec3(eye, 0.);
    vec2 projected = principal + focal * p.xy / p.z;
    mat3 covariance = mat3(covA, vec3(covA.y, covB.xy), vec3(covA.z, covB.yz));
    // 用透视投影的雅可比矩阵求屏幕上的椭圆。
    vec3 jx = vec3(1., 0., -p.x/p.z) * focal.x/p.z;
    vec3 jy = vec3(0., 1., -p.y/p.z) * focal.y/p.z;
    float a = dot(jx, covariance*jx) + 0.3;
    float b = dot(jy, covariance*jx);
    float c = dot(jy, covariance*jy) + 0.3;
    // Cholesky 分解把单位圆映射成椭圆，无需特征向量。
    float l00 = sqrt(max(a, 0.3));
    float l10 = b / l00;
    float l11 = sqrt(max(c-l10*l10, 0.01));
    delta = corner;
    vec2 pixel = projected + vec2(l00*delta.x, l10*delta.x+l11*delta.y);
    gl_Position = vec4((2.*pixel/viewport-1.) * vec2(1.,-1.), 0., 1.);
    tint = color;
}
