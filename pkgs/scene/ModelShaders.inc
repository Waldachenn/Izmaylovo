constexpr const char* modelVertex = R"GLSL(#version 330 core
layout(location=0) in vec3 position;
layout(location=1) in vec3 normal;
layout(location=2) in vec2 uv;
uniform mat4 camera, model;
uniform mat3 normalMatrix;
out vec3 worldPos, worldNormal;
out vec2 texcoord;
void main(){
    vec4 p=model*vec4(position,1);
    worldPos=p.xyz;
    worldNormal=normalMatrix*normal;
    texcoord=uv;
    gl_Position=camera*p;
}
)GLSL";

constexpr const char* shadowFragment = R"GLSL(#version 330 core
in vec2 texcoord;
uniform vec2 uvScale;
uniform sampler2D albedo;
uniform float opacity;
void main() {
    if(texture(albedo,texcoord*uvScale).a*opacity < .5) discard;
}
)GLSL";

constexpr const char* modelFragment = R"GLSL(#version 330 core
in vec3 worldPos, worldNormal;
in vec2 texcoord;
out vec4 color;
uniform vec2 uvScale;
uniform vec3 tint, eye, ambient, skyLight;
uniform float opacity, roughness, metallic;
uniform bool lit, translucent, hasShadow;
uniform sampler2D albedo;
uniform sampler2DShadow shadowMap;
uniform mat4 shadowCamera;
uniform int lightCount;
// Positive w is the range of a point source. Zero means directional.
uniform vec4 lights[8];
uniform vec3 energy[8];

float visibility(vec3 n,vec3 l) {
    vec3 uvz=(shadowCamera*vec4(worldPos,1.)).xyz*.5+.5;
    if(any(lessThan(uvz,vec3(0.))) || any(greaterThan(uvz,vec3(1.)))) return 1.;
    vec2 stepSize=1./vec2(textureSize(shadowMap,0));
    uvz.z-=stepSize.x*(.12+.4*(1.-abs(dot(n,l))));
    float v=0.;
    for(int y=-1;y<=1;y++) for(int x=-1;x<=1;x++)
        v+=texture(shadowMap,uvz+vec3(vec2(x,y)*stepSize,0.));
    return v/9.;
}
void main() {
    vec2 uv=texcoord*uvScale;
    if(any(lessThan(uvScale,vec2(1.)))) {
        vec2 inset=min(.005*uvScale,max(fwidth(uv),1./vec2(textureSize(albedo,0))));
        uv=clamp(uv,inset,uvScale-inset);
    }
    vec4 sampleColor=texture(albedo,uv);
    float alpha=opacity*(translucent ? sampleColor.a : 1.);
    if(alpha<.004) discard;
    // Diffuse maps are sampled in display space. Apply authored linear
    // tint and exposure in the same space as the light contribution.
    vec3 base=sampleColor.rgb*sqrt(max(tint,vec3(0.)));
    if(!lit) { color=vec4(base,alpha);return; }
    vec3 n=normalize(worldNormal);
    vec3 viewDir=normalize(eye-worldPos);
    vec3 irradiance=ambient+skyLight*(.5+.5*n.y);
    vec3 specular=vec3(0.);
    for(int i=0;i<lightCount;i++) {
        vec3 l=lights[i].xyz;
        float range=lights[i].w;
        float attenuation=1.;
        if(range>0.) {
            l-=worldPos;
            float d=length(l);
            attenuation=pow(max(0.,1.-d/range),2.);
            l/=max(.00001,d);
        }
        float incidence=dot(n,l);
        float diffuse=translucent ? .12+.36*abs(incidence) : max(incidence,0.);
        float shade=(i==0 && hasShadow) ? visibility(n,l) : 1.;
        vec3 intensity=energy[i]*attenuation*shade;
        irradiance+=diffuse*intensity;
        float shine=pow(max(0.,dot(n,normalize(l+viewDir))),mix(160.,6.,roughness));
        specular+=intensity*shine*diffuse*(1.-roughness)*mix(vec3(.08),base,metallic);
    }
    color=vec4(base*sqrt(max(irradiance,vec3(0.)))+specular,alpha);
}
)GLSL";
