layout(location=0) in vec3 center;
layout(location=1) in vec3 covA;
layout(location=2) in vec3 covB;
layout(location=3) in vec4 color;
layout(location=4) in vec2 corner;
uniform vec2 viewport, focal, principal, eye, frameOffset;
uniform float nearDepth;
uniform vec2 sampleStep;
uniform float smoothing;
uniform float detail;
uniform bool lightweight;
out vec2 delta;
out vec2 photoUV;
flat out float motionWeight;
flat out vec2 depthMotion;
flat out vec4 tint;
flat out float occluder;
void main() {
    // 轻量模式只绘制覆盖画布的四个顶点。取景和原片缩放与三维模式一致。
    if (lightweight) {
        vec2 pos = corner / 3.;
        gl_Position = vec4(pos * vec2(1., -1.), 0., 1.);
        photoUV = (pos * viewport * .5 - frameOffset) / (sampleStep * 768.) + .5;
        return;
    }
    vec3 p = center - vec3(eye, 0.);
    vec2 projected = principal + focal * p.xy / p.z;
    // 附加背景薄片用负的 Z 方差记录前景逆深度，负的 X 方差标记离群点。
    occluder = max(0., -covB.z);
    mat3 covariance = mat3(vec3(abs(covA.x), covA.yz), vec3(covA.y, covB.xy),
                           vec3(covA.z, covB.y, max(0., covB.z)));
    // 用透视投影的雅可比矩阵求屏幕上的椭圆。
    vec3 jx = vec3(1., 0., -p.x/p.z) * focal.x/p.z;
    vec3 jy = vec3(0., 1., -p.y/p.z) * focal.y/p.z;
    float a = dot(jx, covariance*jx) + 0.3;
    float b = dot(jy, covariance*jx);
    float c = dot(jy, covariance*jy) + 0.3;
    float opacityScale = 1.;
    if (smoothing > 0.) {
        // 用相邻采样点的屏幕间距衡量椭圆大小。只扩展小点，保留大椭圆的轮廓。
        float area = sqrt(max(0., (a-.3)*(c-.3)-b*b));
        float relativeArea = area / max(sampleStep.x*sampleStep.y, .0001);
        float weight = 1. - smoothstep(.05, .15, relativeArea);
        vec2 sigma = min(sampleStep, vec2(6.)) * (.5*smoothing*weight);
        // 按扩展前后的面积比补偿不透明度，减少重叠导致的亮度变化。
        float det = max(a*c-b*b, .0001);
        vec2 variance = sigma*sigma;
        float growth = a*variance.y + c*variance.x + variance.x*variance.y;
        opacityScale = sqrt(det / (det + growth));
        a += variance.x;
        c += variance.y;
    }
    // Cholesky 分解把单位圆映射成椭圆，无需特征向量。
    float l00 = sqrt(max(a, 0.3));
    float l10 = b / l00;
    float l11 = sqrt(max(c-l10*l10, 0.01));
    delta = corner;
    vec2 pixel = projected + vec2(l00*delta.x, l10*delta.x+l11*delta.y);

    // 按点的深度反投影到原图，前后景分别移动。
    vec2 move = focal * eye / p.z;
    // 归一化逆深度与单位逆深度对应的像素位移。
    depthMotion = vec2(nearDepth / p.z, length(focal * eye) / nearDepth);
    vec2 fullSize = sampleStep * 768.;
    // 只放缓轮廓抑制和补层的起步，不改相机位置。避免在高分屏中心几像素内切换前后层。
    float travel = length(eye) / nearDepth;
    float start = min(1., 520. / max(focal.x, focal.y));
    depthMotion.y *= mix(start, 1., smoothstep(0., .006, travel));
    photoUV = (pixel + move - viewport*.5) / fullSize + .5;
    // 从正中缓慢起步，避免纹理在很短的移动距离内骤变。
    motionWeight = smoothstep(0., .01, length(move / fullSize));
    // 取景偏移只作用于最终位置，照片纹理和深度采样仍跟随原场景。
    gl_Position = vec4((2.*(pixel+frameOffset)/viewport-1.) * vec2(1.,-1.), 0., 1.);
    tint = color;
    tint.a *= opacityScale;
    if (covA.x < 0.) tint.a *= 1. - .92 * motionWeight * smoothstep(0., .65, detail);
}
