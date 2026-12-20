"""The native renderer (R4, 1.4.0): a scene board drawn on the GPU, with ray tracing at the top preset.

``kicad-cli pcb render`` starts, loads the board and every 3D model, ray traces one picture and quits: about half a
second of every frame of a video goes to loading the same scene again. This renderer keeps a scene: every model is
uploaded to the GPU once (:func:`pcbtestkit.meshrender.scene_parts` gives each its key and where it is placed), so
the frames of a shot cost only drawing. It draws through OpenGL 3.3 (:mod:`pcbtestkit.glctx`, ctypes, no package)
in KiCad's own camera (:class:`pcbtestkit.meshrender.Camera`), so a picture is framed exactly as KiCad frames it.

Presets (``visuals.quality`` / ``video.quality``), each a step up:

- ``basic``: shaded with a key light, a fill light and sky light, 4 x multisampled;
- ``standard``: + shadows (a shadow map, filtered) and ambient occlusion (screen space), glossy metal and mask;
- ``best``: + twice the resolution, scaled down (16 samples a pixel), softer shadows;
- ``high``: ray traced: every pixel sampled ``spp`` times with a jitter (anti-aliased by the samples themselves),
  each sample tracing a soft shadow ray to the key light, an occlusion ray to the sky, one bounce of light off the
  surfaces it hits and a glossy reflection, through a two-level bounding volume hierarchy (each model's built once
  and kept, the scene's per frame);
- ``ultra``: ``high`` with four times the samples.

Colours: KiCad's board materials are sRGB, a STEP model's glTF colours linear light: both are worked in linear light
and the picture is tone-mapped to sRGB over KiCad's background. Standard library only.
"""
from __future__ import annotations

import ctypes
import json
import math
import os
import sys
import time
from array import array
from typing import Any, Dict, List, Optional, Sequence, Tuple

from . import glctx as G

PRESETS: Dict[str, Dict[str, Any]] = {
    "basic": {"ss": 1, "msaa": 4, "shadows": 0, "ao": False, "rt": False},
    "standard": {"ss": 1, "msaa": 4, "shadows": 1, "ao": True, "rt": False},
    "best": {"ss": 2, "msaa": 4, "shadows": 2, "ao": True, "rt": False},
    "high": {"rt": True, "spp": 32},
    "ultra": {"rt": True, "spp": 128},
}
QUALITIES = tuple(PRESETS)
ENGINE_REV = 3
BG_TOP, BG_BOTTOM = (204, 204, 229), (102, 102, 127)          # KiCad's default 3D background (sRGB)
SHADOW_PX = 4096
# KiCad's lights: four equal lights 61 degrees high over the board's corners (azimuths 45, 135, 225 and 315 degrees,
# fixed to the board; under it in a view from below), a top light, and a light from the camera. Each corner light
# casts its own shadow, so every part casts four, in an X, whichever side it is seen from. Ours the same: the "key"
# (the corner at 45 degrees, its shadow map the sharpest; traced in the ray traced presets) and three "tops" (the
# other corners, one shadow-map atlas), the sky for the top light, the head light ("fill") for the camera's.
CORNER_UP = 0.8746                # the sine of the corner lights' height (61 degrees, measured on KiCad's shadows)
CORNER_AZ = 45.0                  # the key light's azimuth (degrees, the board's frame): from the upper right
# The balance measured against KiCad's pictures (the sample board and a test block): the lit board's green, the
# corner lights' shares (each about 0.15 of the board's colour), white capacitor tops, the parts' own colours.
# KiCad adds its lights' colours as they are shown, so a shadow takes its light's share of the shown colour, not of
# the light: "shadow_gamma" applies the shadows the same way (2.2: in display space; 1.0: physically, in light).
LIGHTS = {"corner": (0.31, 0.31, 0.30), "sky": (0.45, 0.45, 0.47), "ground": (0.09, 0.09, 0.10), "fill": 0.37,
          "exposure": 0.88, "shadow_gamma": 2.2,
          "env_sky": (0.80, 0.82, 0.88), "env_ground": (0.28, 0.28, 0.29)}   # what metal and gloss reflect
if os.environ.get("PCBTESTKIT_GL_LIGHTS"):                     # tuning: a JSON of the above
    LIGHTS.update(json.loads(os.environ["PCBTESTKIT_GL_LIGHTS"]))
SAMPLER_UNITS = {"uTex": 0, "uPos": 0, "uNrm": 1, "uAlb": 2, "uShadow": 7, "uAOTex": 8, "uTri": 3, "uNode": 4,
                 "uInst": 5, "uMat": 6, "uMatG": 9, "uShadowT": 10}
MAX_GEOS = 400                                                  # models kept on the GPU (the least used go first)
GROUND_GAP = 0.06           # ray traced: the floor under the scene, as a share of its size, and its shadow's depth
GROUND_SHADOW = 0.34
TRACE_BAND_PX = 1 << 18     # ray traced: pixels of the first sample traced in one GPU job (bands of rows, _traced)
TRACE_JOB_S = 0.25          # a whole traced sample quicker than this: one GPU job a sample


# --------------------------------------------------------------------------------------------------------------- #
# shaders
# --------------------------------------------------------------------------------------------------------------- #
VS_MESH = """#version 330 core
layout(location=0) in vec3 aP; layout(location=1) in vec3 aN; layout(location=2) in vec4 aC; layout(location=3) in vec2 aM;
uniform mat4 uVP; uniform mat4 uModel; uniform mat3 uNrm;
out vec3 vP; out vec3 vN; out vec4 vC; out vec2 vM;
void main() { vec4 w = uModel * vec4(aP, 1.0); vP = w.xyz; vN = uNrm * aN; vC = aC; vM = aM; gl_Position = uVP * w; }
"""

VS_DEPTH = """#version 330 core
layout(location=0) in vec3 aP;
uniform mat4 uVP; uniform mat4 uModel;
void main() { gl_Position = uVP * (uModel * vec4(aP, 1.0)); }
"""

FS_EMPTY = """#version 330 core
out vec4 o; void main() { o = vec4(1.0); }
"""

VS_QUAD = """#version 330 core
out vec2 vUV;
void main() { vec2 p = vec2((gl_VertexID << 1) & 2, gl_VertexID & 2); vUV = p; gl_Position = vec4(p * 2.0 - 1.0, 0.0, 1.0); }
"""

LIGHT = """
const float PI = 3.14159265;
uniform vec3 uKey; uniform vec3 uKeyRGB; uniform vec3 uSky; uniform vec3 uGround; uniform float uFill; uniform float uUp;
uniform vec3 uTop[3]; uniform vec3 uTopRGB; uniform vec3 uEnvSky; uniform vec3 uEnvGround; uniform float uShadowG;
float lum(vec3 c) { return dot(c, vec3(0.2126, 0.7152, 0.0722)); }
// what metal reflects: a bright studio (its own, brighter than the sky light that fills the shadows; plastics'
// gloss keeps the dim sky, or they wash out)
vec3 env(vec3 d, float rough) {
    vec3 c = mix(uEnvGround, uEnvSky, clamp(d.z * uUp * 0.5 + 0.5, 0.0, 1.0));
    float sp = pow(max(dot(d, uKey), 0.0), mix(400.0, 6.0, rough)) * mix(6.0, 0.6, rough);
    return c + uKeyRGB * sp;
}
float ggx(float nh, float a) { float a2 = a * a; float d = nh * nh * (a2 - 1.0) + 1.0; return a2 / (PI * d * d); }
float smith(float nv, float nl, float a) { float k = a * 0.5; return nv / (nv * (1.0 - k) + k) * nl / (nl * (1.0 - k) + k); }
vec3 fresnel(float c, vec3 f0) { return f0 + (1.0 - f0) * pow(1.0 - c, 5.0); }
// one light from L: diffuse and its highlight (plastics and the mask: a soft sheen), times the cosine
vec3 direct(vec3 N, vec3 V, vec3 L, vec3 alb, float metal, float rough, float a, vec3 f0, float nv) {
    float nl = max(dot(N, L), 0.0);
    if (nl <= 0.0) return vec3(0.0);
    vec3 H = normalize(L + V); float nh = max(dot(N, H), 0.0); float vh = max(dot(V, H), 0.0);
    vec3 F = fresnel(vh, f0);
    vec3 spec = ggx(nh, a) * smith(nv, nl, a) * F / max(4.0 * nv * nl, 1e-3);
    vec3 kd = (1.0 - F) * (1.0 - metal);
    return (kd * alb + spec * PI * mix(0.6 * (1.0 - rough) * (1.0 - rough), 1.0, metal)) * nl;
}
// direct light from the four corner lights (each with its shadow: sh, shT) and the head light; ambient from the sky
// (ao) and its reflection. The shadows are taken off last, each its light's share of the colour, as KiCad does.
vec3 shade(vec3 N, vec3 V, vec3 alb, float metal, float rough, float sh, vec3 shT, float ao, vec3 ambSpec, bool traced) {
    rough = clamp(rough, 0.08, 1.0);
    float a = max(0.02, rough * rough);
    vec3 f0 = mix(vec3(0.04), alb, metal);
    float nv = max(dot(N, V), 1e-3);
    vec3 dk = direct(N, V, uKey, alb, metal, rough, a, f0, nv) * uKeyRGB;
    vec3 c = dk;
    float lost = lum(dk) * (1.0 - sh);
    for (int i = 0; i < 3; ++i) {
        vec3 dt = direct(N, V, uTop[i], alb, metal, rough, a, f0, nv) * uTopRGB;
        c += dt; lost += lum(dt) * (1.0 - shT[i]);
    }
    vec3 Fa = fresnel(nv, f0);
    vec3 amb = mix(uGround, uSky, clamp(N.z * uUp * 0.5 + 0.5, 0.0, 1.0));
    vec3 R = reflect(-V, N);
    vec3 sky = mix(uGround, uSky, clamp(R.z * uUp * 0.5 + 0.5, 0.0, 1.0));
    // the head light, the sky and its reflection: what ambient occlusion (ao) takes away, as the shadows (a traced
    // reflection is occluded by its own ray)
    vec3 open = alb * (1.0 - metal) * uFill * nv + (1.0 - Fa) * (1.0 - metal) * alb * amb;
    vec3 spec = Fa * (traced ? mix(sky * 0.35, ambSpec, metal) : mix(sky * 0.35, env(R, rough), metal));
    if (!traced) open += spec; else c += spec;
    c += open; lost += lum(open) * (1.0 - ao);
    return c * pow(clamp(1.0 - lost / max(lum(c), 1e-5), 0.0, 1.0), uShadowG);
}
"""

# the top lights' soft shadows: three tiles of one shadow map (the raster presets, and the traced ones too: soft
# secondary shadows, the same from a map as traced, for a few milliseconds a picture instead of a ray a sample)
SHADOW_TOP = """
uniform sampler2DShadow uShadowT; uniform mat4 uShadowTVP[3]; uniform float uSoftT; uniform float uSpinT; uniform int uTapsT;
const vec2 POISSON[16] = vec2[](vec2(-0.94, -0.40), vec2(0.95, -0.77), vec2(-0.09, -0.93), vec2(0.34, 0.29),
    vec2(-0.92, 0.46), vec2(-0.25, 0.99), vec2(0.70, 0.75), vec2(0.46, -0.24), vec2(-0.56, -0.71),
    vec2(0.02, 0.19), vec2(0.99, 0.05), vec2(-0.45, 0.10), vec2(0.20, -0.55), vec2(-0.70, 0.86),
    vec2(0.55, 0.97), vec2(-0.20, 0.55));
// a soft shadow from a shadow map: n taps over a disc ``soft`` mm wide on the surface's own plane, turned per pixel
// (and by ``spin``). Each tap's depth seen from the light is the surface's, so a surface tilted to the light never
// shadows itself, however soft the shadow. ``t0`` and ``sc``: the tile of an atlas the map is in.
float pcf(sampler2DShadow S, mat4 VP, vec3 P, vec3 N, float soft, int n, vec2 t0, float sc, float spin, float lift) {
    vec3 T = normalize(abs(N.z) < 0.9 ? cross(N, vec3(0.0, 0.0, 1.0)) : cross(N, vec3(1.0, 0.0, 0.0)));
    vec3 B = cross(N, T);
    float an = (fract(sin(dot(gl_FragCoord.xy, vec2(12.9898, 78.233))) * 43758.5453) + spin) * 6.2831853;
    float ca = cos(an); float sa = sin(an); float sum = 0.0; float m = 2.0 / 4096.0;
    n = max(1, min(16, n));
    for (int k = 0; k < 16; ++k) {
        if (k >= n) break;
        vec2 d = vec2(ca * POISSON[k].x - sa * POISSON[k].y, sa * POISSON[k].x + ca * POISSON[k].y) * soft;
        vec4 s = VP * vec4(P + N * lift + T * d.x + B * d.y, 1.0);
        vec3 q = s.xyz / s.w * 0.5 + 0.5;
        if (q.x < 0.0 || q.x > 1.0 || q.y < 0.0 || q.y > 1.0) { sum += 1.0; continue; }
        vec2 uv = clamp(q.xy * sc + t0, t0 + m, t0 + sc - m);
        sum += texture(S, vec3(uv, q.z - 0.0015));
    }
    return sum / float(n);
}
// the top light i's shadow: tile i of the atlas (2 x 2 tiles, the fourth unused)
float shadowTop(vec3 P, vec3 N, int i) {
    return pcf(uShadowT, uShadowTVP[i], P, N, uSoftT, uTapsT, vec2(float(i % 2), float(i / 2)) * 0.5, 0.5, uSpinT, 0.06);
}
"""

FS_FORWARD = """#version 330 core
in vec3 vP; in vec3 vN; in vec4 vC; in vec2 vM;
uniform vec3 uEye; uniform vec3 uViewDir; uniform int uPersp;
uniform int uShadows; uniform sampler2DShadow uShadow; uniform mat4 uShadowVP; uniform float uShadowTexel; uniform float uSoft;
uniform int uAO; uniform sampler2D uAOTex; uniform vec2 uScreen;
out vec4 o;
""" + LIGHT + SHADOW_TOP + """
float shadowAt(vec3 P, vec3 N) {
    if (uShadows == 0) return 1.0;
    return pcf(uShadow, uShadowVP, P, N, uSoft, uShadows == 2 ? 16 : 8, vec2(0.0), 1.0, 0.0, 0.04);
}
void main() {
    vec3 N = normalize(vN);
    vec3 V = uPersp == 1 ? normalize(uEye - vP) : -uViewDir;
    if (dot(N, V) < 0.0) N = -N;
    float ao = uAO == 1 ? texture(uAOTex, gl_FragCoord.xy / uScreen).r : 1.0;
    vec3 shT = uShadows == 0 ? vec3(1.0) : vec3(shadowTop(vP, N, 0), shadowTop(vP, N, 1), shadowTop(vP, N, 2));
    vec3 c = shade(N, V, vC.rgb, vM.x, vM.y, shadowAt(vP, N), shT, ao, vec3(0.0), false);
    o = vec4(c * vC.a, vC.a);                                                 // premultiplied
}
"""

FS_GBUF = """#version 330 core
in vec3 vP; in vec3 vN; in vec4 vC; in vec2 vM;
uniform vec3 uEye; uniform vec3 uViewDir; uniform int uPersp; uniform mat4 uView;
layout(location=0) out vec4 oP; layout(location=1) out vec4 oN; layout(location=2) out vec4 oA; layout(location=3) out vec4 oM;
void main() {
    vec3 N = normalize(vN);
    vec3 V = uPersp == 1 ? normalize(uEye - vP) : -uViewDir;
    if (dot(N, V) < 0.0) N = -N;
    oP = vec4(vP, 1.0); oN = vec4(N, vC.a); oA = vec4(vC.rgb, vC.a); oM = vec4(vM, 0.0, vC.a);
}
"""

FS_SSAO = """#version 330 core
in vec2 vUV; uniform sampler2D uPos; uniform sampler2D uNrm; uniform mat4 uVP; uniform float uRadius;
out vec4 o;
float hash(vec2 p) { return fract(sin(dot(p, vec2(12.9898, 78.233))) * 43758.5453); }
void main() {
    vec4 P = texture(uPos, vUV);
    if (P.w < 0.5) { o = vec4(1.0); return; }
    vec3 N = texture(uNrm, vUV).xyz;
    vec3 T = normalize(abs(N.z) < 0.9 ? cross(N, vec3(0, 0, 1)) : cross(N, vec3(1, 0, 0))); vec3 B = cross(N, T);
    float occ = 0.0; float ang = hash(gl_FragCoord.xy) * 6.2831853;
    for (int i = 0; i < 16; ++i) {
        float fi = float(i) + 0.5; float r = sqrt(fi / 16.0); float th = ang + fi * 2.39996;
        vec3 h = vec3(cos(th) * r, sin(th) * r, sqrt(max(0.0, 1.0 - r * r)));
        float sc = mix(0.15, 1.0, hash(gl_FragCoord.xy + fi));
        vec3 S = P.xyz + (T * h.x + B * h.y + N * h.z) * uRadius * sc;
        vec4 c = uVP * vec4(S, 1.0); vec2 uv = c.xy / c.w * 0.5 + 0.5;
        vec4 Q = texture(uPos, uv);
        if (Q.w < 0.5) continue;
        vec4 cq = uVP * vec4(Q.xyz, 1.0);
        float dq = cq.z / cq.w; float ds = c.z / c.w;
        float range = smoothstep(0.0, 1.0, uRadius / max(1e-4, length(Q.xyz - P.xyz)));
        occ += (dq < ds - 1e-5 ? 1.0 : 0.0) * range;
    }
    o = vec4(vec3(1.0 - occ / 16.0 * 0.85), 1.0);
}
"""

FS_BLUR = """#version 330 core
in vec2 vUV; uniform sampler2D uTex; uniform vec2 uTexel; out vec4 o;
void main() { float s = 0.0; for (int y = -2; y <= 2; ++y) for (int x = -2; x <= 2; ++x) s += texture(uTex, vUV + vec2(x, y) * uTexel).r; o = vec4(vec3(s / 25.0), 1.0); }
"""

FS_FINAL = """#version 330 core
in vec2 vUV; uniform sampler2D uTex; uniform int uSS; uniform vec2 uSrc; uniform float uScale;
uniform vec3 uBgTop; uniform vec3 uBgBottom; uniform float uExposure; uniform vec2 uOut; out vec4 o;
vec3 tone(vec3 c) {                                       // linear to 0.8 (colours as they are), a soft shoulder above
    c *= uExposure; vec3 k = 0.8 + 0.2 * (1.0 - exp(-(c - 0.8) / 0.2)); c = mix(c, k, step(0.8, c));
    return pow(clamp(c, 0.0, 1.0), vec3(1.0 / 2.2)); }
void main() {
    // drawn upside down: the rows are read back top first, as a PNG stores them
    vec3 bg = mix(uBgBottom, uBgTop, 1.0 - vUV.y);
    vec3 acc = vec3(0.0);
    vec2 base = floor(vec2(gl_FragCoord.x, uOut.y - gl_FragCoord.y)) * float(uSS);
    for (int y = 0; y < uSS; ++y) for (int x = 0; x < uSS; ++x) {
        vec4 s = texture(uTex, (base + vec2(x, y) + 0.5) / uSrc) * uScale;
        float a = clamp(s.a, 0.0, 1.0);
        vec3 col = a > 1e-4 ? tone(s.rgb / a) : vec3(0.0);
        acc += mix(bg, col, a);
    }
    o = vec4(acc / float(uSS * uSS), 1.0);
}
"""

# ray tracing: triangles (3 texels: v0 + material, edge 1, edge 2), nodes (2 texels: min + a, max + b; b > 0 a leaf
# of b items from a, else children a and a + 1), instances (4 texels: the inverse 3 x 4 matrix, then the model's
# root node, its first triangle, its node count)
FS_TRACE = """#version 330 core
in vec2 vUV;
uniform sampler2D uPos; uniform sampler2D uNrm; uniform sampler2D uAlb; uniform sampler2D uMatG;
uniform samplerBuffer uTri; uniform samplerBuffer uNode; uniform samplerBuffer uInst; uniform samplerBuffer uMat;
uniform int uTopRoot; uniform int uFrame; uniform float uScene; uniform vec3 uEye; uniform vec3 uViewDir; uniform int uPersp;
uniform float uSun; uniform mat4 uInvVP; uniform float uGroundZ; uniform float uGroundK;
out vec4 o;
""" + LIGHT + SHADOW_TOP + """
uint seed; int dim;
uint hashu(uint x) { x ^= x >> 16; x *= 0x7feb352dU; x ^= x >> 15; x *= 0x846ca68bU; x ^= x >> 16; return x; }
// a low-discrepancy number for this sample and dimension, its offset random per pixel: the samples of a pixel
// cover each dimension evenly (much less noise than independent random numbers)
float rnd() {
    dim += 1;
    float a = fract(float(dim) * 0.7548776662 + float(dim * dim) * 0.5698402910);
    float off = float(hashu(seed + uint(dim) * 0x9E3779B9U)) / 4294967296.0;
    return fract(off + float(uFrame) * (0.5 + 0.5 * a + 0.0618));
}
vec3 onb(vec3 n, vec3 v) { vec3 t = normalize(abs(n.z) < 0.9 ? cross(n, vec3(0, 0, 1)) : cross(n, vec3(1, 0, 0))); return t * v.x + cross(n, t) * v.y + n * v.z; }
vec3 cosdir(vec3 n) { float r = sqrt(rnd()); float a = 6.2831853 * rnd(); return onb(n, vec3(r * cos(a), r * sin(a), sqrt(max(0.0, 1.0 - r * r)))); }
bool box(vec3 o, vec3 inv, vec3 lo, vec3 hi, float tmax) {
    vec3 t0 = (lo - o) * inv; vec3 t1 = (hi - o) * inv;
    vec3 a = min(t0, t1); vec3 b = max(t0, t1);
    float tn = max(max(a.x, a.y), max(a.z, 0.0)); float tf = min(min(b.x, b.y), min(b.z, tmax));
    return tn <= tf;
}
// the nearest hit (any = true: the first) of a ray in a model's own frame
bool model(vec3 ro, vec3 rd, int root, bool any, inout float tmax, inout int hit) {
    vec3 inv = 1.0 / rd; int stack[40]; int sp = 0; stack[sp++] = root; bool got = false;
    while (sp > 0) {
        int n = stack[--sp];
        vec4 a = texelFetch(uNode, 2 * n); vec4 b = texelFetch(uNode, 2 * n + 1);
        if (!box(ro, inv, a.xyz, b.xyz, tmax)) continue;
        int first = int(a.w); int cnt = int(b.w);
        if (cnt > 0) {
            for (int i = first; i < first + cnt; ++i) {
                vec3 v0 = texelFetch(uTri, 3 * i).xyz; vec3 e1 = texelFetch(uTri, 3 * i + 1).xyz; vec3 e2 = texelFetch(uTri, 3 * i + 2).xyz;
                vec3 p = cross(rd, e2); float det = dot(e1, p);
                if (abs(det) < 1e-12) continue;
                float id = 1.0 / det; vec3 s = ro - v0; float u = dot(s, p) * id;
                if (u < 0.0 || u > 1.0) continue;
                vec3 q = cross(s, e1); float v = dot(rd, q) * id;
                if (v < 0.0 || u + v > 1.0) continue;
                float t = dot(e2, q) * id;
                if (t > 1e-4 && t < tmax) { tmax = t; hit = i; got = true; if (any) return true; }
            }
        } else if (sp < 38) { stack[sp++] = first; stack[sp++] = first + 1; }
    }
    return got;
}
// the scene: the top level holds instances; each instance its model's tree, the ray taken into its frame
bool trace(vec3 ro, vec3 rd, bool any, inout float tmax, out int hit, out int inst) {
    hit = -1; inst = -1; vec3 inv = 1.0 / rd; int stack[24]; int sp = 0; stack[sp++] = uTopRoot; bool got = false;
    while (sp > 0) {
        int n = stack[--sp];
        vec4 a = texelFetch(uNode, 2 * n); vec4 b = texelFetch(uNode, 2 * n + 1);
        if (!box(ro, inv, a.xyz, b.xyz, tmax)) continue;
        int first = int(a.w); int cnt = int(b.w);
        if (cnt > 0) {
            for (int k = first; k < first + cnt; ++k) {
                vec4 r0 = texelFetch(uInst, 4 * k); vec4 r1 = texelFetch(uInst, 4 * k + 1); vec4 r2 = texelFetch(uInst, 4 * k + 2);
                vec4 info = texelFetch(uInst, 4 * k + 3);
                vec3 o2 = vec3(dot(r0.xyz, ro) + r0.w, dot(r1.xyz, ro) + r1.w, dot(r2.xyz, ro) + r2.w);
                vec3 d2 = vec3(dot(r0.xyz, rd), dot(r1.xyz, rd), dot(r2.xyz, rd));
                int h = -1;
                if (model(o2, d2, int(info.x), any, tmax, h)) { hit = h; inst = k; got = true; if (any) return true; }
            }
        } else if (sp < 22) { stack[sp++] = first; stack[sp++] = first + 1; }
    }
    return got;
}
void hitInfo(int i, int k, vec3 rd, out vec3 N, out vec3 alb, out float metal, out float rough) {
    vec4 v0 = texelFetch(uTri, 3 * i); vec3 e1 = texelFetch(uTri, 3 * i + 1).xyz; vec3 e2 = texelFetch(uTri, 3 * i + 2).xyz;
    vec3 n = cross(e1, e2);
    vec4 r0 = texelFetch(uInst, 4 * k); vec4 r1 = texelFetch(uInst, 4 * k + 1); vec4 r2 = texelFetch(uInst, 4 * k + 2);
    N = normalize(r0.xyz * n.x + r1.xyz * n.y + r2.xyz * n.z);
    if (dot(N, rd) > 0.0) N = -N;
    vec4 m0 = texelFetch(uMat, 2 * int(v0.w)); vec4 m1 = texelFetch(uMat, 2 * int(v0.w) + 1);
    alb = m0.rgb; metal = m1.x; rough = m1.y;
}
void main() {
    vec4 P4 = texture(uPos, vUV);
    if (P4.w < 0.5) {
        // the background: an unseen floor under the scene that only shows the shadow cast on it (as KiCad's ray
        // tracer draws it), the background's own colour darkened where the key light does not reach the floor
        o = vec4(0.0);
        if (uGroundK <= 0.0) return;
        vec2 nd = vUV * 2.0 - 1.0;
        vec4 a = uInvVP * vec4(nd, -1.0, 1.0); vec4 b = uInvVP * vec4(nd, 1.0, 1.0);
        vec3 p0 = a.xyz / a.w; vec3 rd = normalize(b.xyz / b.w - p0);
        if (rd.z * uUp > -1e-6) return;
        float t = (uGroundZ - p0.z) / rd.z;
        if (t <= 0.0) return;
        seed = hashu(uint(gl_FragCoord.x) * 1973U + uint(gl_FragCoord.y) * 9277U) | 1U; dim = 0;
        vec3 G = p0 + rd * t;
        vec3 Lg = normalize(uKey + onb(uKey, vec3(rnd() * 2.0 - 1.0, rnd() * 2.0 - 1.0, 0.0)) * uSun * 2.0);
        float tg = 1e9; int hg; int kg;
        if (trace(G, Lg, true, tg, hg, kg)) o = vec4(0.0, 0.0, 0.0, uGroundK);
        return;
    }
    vec4 N4 = texture(uNrm, vUV); vec4 A4 = texture(uAlb, vUV); vec4 M4 = texture(uMatG, vUV);
    vec3 P = P4.xyz; vec3 N = normalize(N4.xyz); vec3 alb = A4.rgb; float metal = M4.x; float rough = M4.y;
    seed = hashu(uint(gl_FragCoord.x) * 1973U + uint(gl_FragCoord.y) * 9277U) | 1U; dim = 0;
    vec3 V = uPersp == 1 ? normalize(uEye - P) : -uViewDir;
    float eps = max(1e-3, uScene * 2e-5);
    vec3 ro = P + N * eps;
    int hi; int ki;
    // a soft shadow: the key light as a disc of uSun radians
    vec3 Ld = normalize(uKey + onb(uKey, vec3(rnd() * 2.0 - 1.0, rnd() * 2.0 - 1.0, 0.0)) * uSun);
    float sh = 1.0;
    if (dot(N, Ld) > 0.0) { float tm = 1e9; if (trace(ro, Ld, true, tm, hi, ki)) sh = 0.0; } else sh = 0.0;
    // the top lights: their soft shadows from the maps, turned a little every sample
    vec3 shT = vec3(shadowTop(P, N, 0), shadowTop(P, N, 1), shadowTop(P, N, 2));
    // the sky, occluded, and one bounce of the key light off what it hits
    vec3 d = cosdir(N); float tm = uScene * 0.2; float ao = 1.0; vec3 bounce = vec3(0.0);
    if (trace(ro, d, false, tm, hi, ki)) {
        ao = 0.0; vec3 hn; vec3 ha; float hm; float hr; hitInfo(hi, ki, d, hn, ha, hm, hr);
        vec3 hp = ro + d * tm; float hl = max(dot(hn, uKey), 0.0);
        if (hl > 0.0) { float t2 = 1e9; if (trace(hp + hn * eps, uKey, true, t2, hi, ki)) hl = 0.0; }
        bounce = ha * (1.0 - hm) * (uKeyRGB * hl + mix(uGround, uSky, 0.5) * 0.3);
    }
    // a glossy reflection
    vec3 R = reflect(-V, N);
    R = normalize(mix(R, cosdir(N), rough * rough));
    vec3 ambSpec;
    float tr = 1e9;
    // traced reflections only where they are sharp: a rough surface's (plated tabs, pins, pads) would be a few random
    // rays a pixel, each the dark board or the bright studio (grain); it reflects the studio, as KiCad draws it
    bool glossy = rough < 0.35;
    if (glossy && dot(R, N) > 0.0 && trace(ro, R, false, tr, hi, ki)) {
        vec3 hn; vec3 ha; float hm; float hr; hitInfo(hi, ki, R, hn, ha, hm, hr);
        ambSpec = ha * (uKeyRGB * max(dot(hn, uKey), 0.0) * 0.8 + mix(uGround, uSky, clamp(hn.z * uUp * 0.5 + 0.5, 0.0, 1.0)) * 0.6);
    } else ambSpec = env(R, rough);
    vec3 c = shade(N, V, alb, metal, rough, sh, shT, ao, ambSpec, true);
    c += alb * (1.0 - metal) * bounce * 0.6;
    o = vec4(c, 1.0);
}
"""

FS_ADD = """#version 330 core
in vec2 vUV; uniform sampler2D uTex; out vec4 o; void main() { o = texture(uTex, vUV); }
"""


# --------------------------------------------------------------------------------------------------------------- #
# geometry
# --------------------------------------------------------------------------------------------------------------- #
def _lin(c: float) -> float:
    return c * c * (0.5 + 0.5 * c) if c < 1.0 else c        # close to sRGB -> linear without pow per channel


def thin(m: Any) -> bool:
    """A see-through board layer (KiCad's solder mask): drawn over the copper and laminate under it as a tint, it
    casts no shadow of its own."""
    return _board_layer(m) and float(m.alpha) < 0.88


def _board_layer(m: Any) -> bool:
    """A material of KiCad's board export (sRGB with glTF factors): not a part's model, not the toolkit's own."""
    return not getattr(m, "linear", False) and getattr(m, "metal", None) is not None


def material(m: Any) -> Tuple[Tuple[float, float, float], float, float, float]:
    """(linear colour, alpha, metallic, roughness) of a :class:`pcbtestkit.meshrender.Mesh`: its glTF factors, else
    (a STEP or VRML model's colour alone) light low-saturation greys and golds are metal, the rest satin plastic."""
    r, g, b = (float(x) for x in m.rgb)
    if not getattr(m, "linear", False):
        r, g, b = r ** 2.2, g ** 2.2, b ** 2.2
    metal, rough = getattr(m, "metal", None), getattr(m, "rough", None)
    a = max(0.0, min(1.0, float(m.alpha)))
    if _board_layer(m) and a < 0.98:
        # KiCad's mask (0.83) and silkscreen (0.9): its ray tracer shows the mask a deep, near-opaque green with the
        # copper under it just visible; the same here
        a = 1.0 if a >= 0.88 else 1.0 - (1.0 - a) * 0.75
    if metal is None:
        mx, mn = max(r, g, b), min(r, g, b)
        sat = (mx - mn) / (mx + 1e-6)
        if 0.28 < mx < 0.8 and sat < 0.22:                  # tin, nickel, steel: the leads, tabs and pins
                                                            # (brighter: a white plastic)
            metal, rough = 1.0, 0.55                         # plated, matte: it shows the studio, not a mirror
        elif r > 0.3 and 0.65 * r < g < 0.95 * r and b < 0.4 * g:    # gold (an orange is a plastic)
            metal, rough = 1.0, 0.4
        else:
            metal, rough = 0.0, 0.5
    if metal > 0.5:                                         # KiCad's gold (0.7, 0.61, 0) is a pure yellow: real gold
        y = 0.2126 * r + 0.7152 * g + 0.0722 * b             # reflects some blue
        r, g, b = (r + (y - r) * 0.25, g + (y - g) * 0.25, b + (y - b) * 0.25)
    return (r, g, b), a, float(metal), float(rough if rough is not None else 0.5)


class Geo:
    """One model on the GPU: its vertex array (opaque triangles first, then see-through ones), its bounds, and for
    ray tracing its triangles (object frame) with a material each."""
    __slots__ = ("vao", "vbo", "n_op", "n_th", "n_tr", "lo", "hi", "tris", "mats", "tmat", "bvh", "used")

    def __init__(self):
        self.vao = self.vbo = 0
        self.n_op = self.n_th = self.n_tr = 0
        self.lo, self.hi = (0.0, 0.0, 0.0), (0.0, 0.0, 0.0)
        self.tris: Optional[array] = None
        self.mats: List[Tuple[float, ...]] = []
        self.tmat: Optional[array] = None
        self.bvh: Optional[Tuple[array, array, array]] = None
        self.used = 0.0


def _corner_normals(v, f, fl: int, crease: float) -> Tuple[List[Optional[Tuple[float, float, float]]], List[Any]]:
    """Each face's unit normal (None: no area) and each corner's normal (None: its face's own). A corner takes the
    faces around its vertex that turn from its own face by less than twice the crease angle, each by its angle at the
    vertex (so a flat face counts the same however it is cut into triangles). The crease is half way between two
    faces: a cylinder of 8 sides, 45 degrees from face to face, is round; a box's edge or a step, 90 degrees, is sharp,
    and a cylinder's cap never leans its side."""
    sqrt, atan2, pi = math.sqrt, math.atan2, math.pi
    edge = 2.0 * crease * crease - 1.0                  # cos(2 acos(crease))
    nv = len(v) // 3
    un: List[Optional[Tuple[float, float, float]]] = []
    ang = [0.0] * fl
    inc: List[List[int]] = [[] for _ in range(nv)]
    for q in range(0, fl, 3):
        i, j, k = f[q], f[q + 1], f[q + 2]
        i3, j3, k3 = 3 * i, 3 * j, 3 * k
        ax, ay, az = v[i3], v[i3 + 1], v[i3 + 2]
        ux, uy, uz = v[j3] - ax, v[j3 + 1] - ay, v[j3 + 2] - az
        wx, wy, wz = v[k3] - ax, v[k3 + 1] - ay, v[k3 + 2] - az
        nx, ny, nz = uy * wz - uz * wy, uz * wx - ux * wz, ux * wy - uy * wx
        ln = sqrt(nx * nx + ny * ny + nz * nz)
        if ln < 1e-20:
            un.append(None)
            continue
        un.append((nx / ln, ny / ln, nz / ln))
        # the angles at the three corners: atan2(|u x w|, u . w), |u x w| being the same for all three
        ai = atan2(ln, ux * wx + uy * wy + uz * wz)
        aj = atan2(ln, (ux - wx) * ux + (uy - wy) * uy + (uz - wz) * uz)
        ang[q], ang[q + 1], ang[q + 2] = ai, aj, pi - ai - aj
        inc[i].append(q)
        inc[j].append(q + 1)
        inc[k].append(q + 2)
    cn: List[Any] = [None] * fl
    for cs in inc:
        if len(cs) < 2:
            continue
        # the faces around the vertex by direction (a flat face cut into triangles is one direction)
        groups: List[List[Any]] = []
        for q in cs:
            n = un[q // 3]
            for g in groups:
                if g[0] * n[0] + g[1] * n[1] + g[2] * n[2] > 0.99999:
                    g[3] += ang[q]
                    g[4].append(q)
                    break
            else:
                groups.append([n[0], n[1], n[2], ang[q], [q]])
        if len(groups) < 2:
            continue
        for g in groups:
            gx, gy, gz = g[0], g[1], g[2]
            sx = sy = sz = 0.0
            near = 0
            for h in groups:
                if gx * h[0] + gy * h[1] + gz * h[2] > edge:
                    sx += h[0] * h[3]
                    sy += h[1] * h[3]
                    sz += h[2] * h[3]
                    near += 1
            if near < 2:
                continue
            sl = sqrt(sx * sx + sy * sy + sz * sz)
            if sl > 1e-30:
                nn = (sx / sl, sy / sl, sz / sl)
                for q in g[4]:
                    cn[q] = nn
    return un, cn


def pack(meshes: Sequence[Any], crease: float = 0.9
         ) -> Tuple[array, int, int, int, array, array, List[Tuple[float, ...]]]:
    """(interleaved vertices: position, normal, linear rgba, metallic, roughness; opaque vertex count, thin layer
    vertex count, see-through vertex count, opaque triangles for ray tracing (9 floats each), their material index, the materials). Normals
    are smooth across a mesh's shared vertices unless a face turns from its vertex's smoothed normal by more than
    acos(``crease``) (about 25 degrees): a cylinder is round, a box keeps its edges. A vertex's smoothed normal weighs
    each face by its angle at the vertex, so it does not depend on how a flat face is cut into triangles (a merged
    face of a few long triangles shades as the same face cut into many small ones)."""
    op, th, tr = array("f"), array("f"), array("f")
    rt, rtm = array("f"), array("i")
    mats: List[Tuple[float, ...]] = []
    sqrt = math.sqrt
    atan2 = math.atan2
    # KiCad's board: the laminate's faces under the mask are only ever seen through it: they take the mask's colour,
    # so the mask can let the copper under it show (the traces, as KiCad shows them) without the laminate's khaki
    # greying it; the laminate's edge is a darker brown, as in KiCad's pictures
    mask_rgb = next((material(m)[0] for m in meshes if thin(m)), None)
    for m in meshes:
        v, f = m.v, m.f
        if len(f) < 3:
            continue
        (r, g, b), a, metal, rough = material(m)
        laminate = (mask_rgb is not None and _board_layer(m) and a >= 0.98 and metal == 0.0 and rough >= 0.75 and
                    max(m.rgb) < 0.95)
        under = (r, g, b)
        if laminate:
            under = mask_rgb
            r, g, b = r * 0.45, g * 0.38, b * 0.3
        nv = len(v) // 3
        fl = len(f) - len(f) % 3
        un, cn = _corner_normals(v, f, fl, crease)
        out = op if a >= 0.98 else th if thin(m) else tr
        trace = a >= 0.98
        if trace:
            mi = len(mats)
            mats.append((r, g, b, a, metal, rough))
            if laminate:
                mats.append(under + (a, metal, rough))
        buf: List[float] = []
        ext = buf.extend
        for t, q in enumerate(range(0, fl, 3)):
            n = un[t]
            if n is None:
                continue
            nx, ny, nz = n
            top = laminate and abs(nz) > 0.9
            cr, cg, cb = under if top else (r, g, b)
            for c in range(3):
                p3 = 3 * f[q + c]
                cx, cy, cz = cn[q + c] or n
                ext((v[p3], v[p3 + 1], v[p3 + 2], cx, cy, cz, cr, cg, cb, a, metal, rough))
            if trace:
                i, j, k = f[q], f[q + 1], f[q + 2]
                rt.extend((v[3 * i], v[3 * i + 1], v[3 * i + 2], v[3 * j], v[3 * j + 1], v[3 * j + 2],
                           v[3 * k], v[3 * k + 1], v[3 * k + 2]))
                rtm.append(mi + 1 if top else mi)
        out.extend(buf)
    n_op, n_th, n_tr = len(op) // 12, len(th) // 12, len(tr) // 12
    op.extend(th)
    op.extend(tr)
    return op, n_op, n_th, n_tr, rt, rtm, mats


# The servers of one pool draw neighbouring frames of the same shots, so the same models: each model is packed once,
# by whichever server meets it first, and the others read it from the pool's folder (PCBTESTKIT_GL_SHARE). The keys
# name the meshes' content (a KiCad export's cache file, a VRML file's hash).
PACK_REV = 2
_PACK_HEAD = "<4sI7I"


def _pack_file(key: str) -> Optional[str]:
    d = os.environ.get("PCBTESTKIT_GL_SHARE")
    if not d or not os.path.isdir(d):
        return None
    import hashlib
    return os.path.join(d, hashlib.sha1(("%d|%s" % (PACK_REV, key)).encode("utf-8", "replace")).hexdigest() + ".pack")


def share_pack(key: str, packed: Tuple[Any, ...]) -> None:
    import struct
    path = _pack_file(key)
    if not path or os.path.exists(path):
        return
    data, n_op, n_th, n_tr, rt, rtm, mats = packed
    flat = array("f", [x for m in mats for x in m])
    head = struct.pack(_PACK_HEAD, b"PTKG", PACK_REV, n_op, n_th, n_tr, len(data), len(rt), len(rtm), len(mats))
    tmp = "%s.%d.tmp" % (path, os.getpid())
    try:
        with open(tmp, "wb") as fh:
            fh.write(head)
            for a in (flat, data, rt, rtm):
                fh.write(a.tobytes())
        os.replace(tmp, path)
    except OSError:
        try:
            os.remove(tmp)
        except OSError:
            pass


def shared_pack(key: str) -> Optional[Tuple[Any, ...]]:
    import struct
    path = _pack_file(key)
    if not path:
        return None
    try:
        with open(path, "rb") as fh:
            raw = fh.read()
        magic, rev, n_op, n_th, n_tr, nd, nrt, nrtm, nm = struct.unpack_from(_PACK_HEAD, raw)
        if magic != b"PTKG" or rev != PACK_REV:
            return None
        o = struct.calcsize(_PACK_HEAD)
        out = []
        for code, n in (("f", nm * 6), ("f", nd), ("f", nrt), ("i", nrtm)):
            a = array(code)
            a.frombytes(raw[o:o + n * a.itemsize])
            if len(a) != n:
                return None
            out.append(a)
            o += n * a.itemsize
    except (OSError, struct.error, ValueError):
        return None
    flat, data, rt, rtm = out
    mats = [tuple(flat[i:i + 6]) for i in range(0, len(flat), 6)]
    return data, n_op, n_th, n_tr, rt, rtm, mats


def build_bvh(lo: Sequence[float], hi: Sequence[float], n: int, leaf: int = 4
              ) -> Tuple[List[Tuple[float, ...]], List[int]]:
    """A bounding volume hierarchy over ``n`` boxes (``lo``, ``hi``: 3 floats each): (nodes (min x, y, z, max x, y,
    z, a, b): b > 0 a leaf of the items order[a:a + b], else children a and a + 1), order). Split at the median of the
    longest axis of the centres."""
    cx = [(lo[3 * i] + hi[3 * i]) * 0.5 for i in range(n)]
    cy = [(lo[3 * i + 1] + hi[3 * i + 1]) * 0.5 for i in range(n)]
    cz = [(lo[3 * i + 2] + hi[3 * i + 2]) * 0.5 for i in range(n)]
    lx, ly, lz = lo[0::3], lo[1::3], lo[2::3]
    hx, hy, hz = hi[0::3], hi[1::3], hi[2::3]
    nodes: List[Optional[Tuple[float, ...]]] = [None]
    order: List[int] = []
    todo = [(0, list(range(n)))]
    while todo:
        ni, ids = todo.pop()
        b = (min(map(lx.__getitem__, ids)), min(map(ly.__getitem__, ids)), min(map(lz.__getitem__, ids)),
             max(map(hx.__getitem__, ids)), max(map(hy.__getitem__, ids)), max(map(hz.__getitem__, ids)))
        if len(ids) <= leaf:
            nodes[ni] = b + (float(len(order)), float(len(ids)))
            order.extend(ids)
            continue
        ex = [max(map(c.__getitem__, ids)) - min(map(c.__getitem__, ids)) for c in (cx, cy, cz)]
        axis = (cx, cy, cz)[ex.index(max(ex))]
        ids.sort(key=axis.__getitem__)
        half = len(ids) // 2
        left = len(nodes)
        nodes += [None, None]
        nodes[ni] = b + (float(left), 0.0)
        todo.append((left + 1, ids[half:]))
        todo.append((left, ids[:half]))
    return [x for x in nodes if x is not None], order          # (every slot is filled)


# --------------------------------------------------------------------------------------------------------------- #
# matrices (row-major lists of 16; sent transposed)
# --------------------------------------------------------------------------------------------------------------- #
def _mat(a: Sequence[float]) -> Any:
    return (ctypes.c_float * 16)(*[a[c * 4 + r] for r in range(4) for c in range(4)])


def _inv4(a: Sequence[float]) -> List[float]:
    """The inverse of a 4 x 4 matrix (rows), Gauss-Jordan with partial pivoting."""
    m = [list(a[r * 4:r * 4 + 4]) + [1.0 if c == r else 0.0 for c in range(4)] for r in range(4)]
    for c in range(4):
        p = max(range(c, 4), key=lambda r: abs(m[r][c]))
        if abs(m[p][c]) < 1e-30:
            raise ValueError("a matrix that cannot be inverted")
        m[c], m[p] = m[p], m[c]
        k = m[c][c]
        m[c] = [x / k for x in m[c]]
        for r in range(4):
            if r != c and m[r][c] != 0.0:
                f = m[r][c]
                m[r] = [x - f * y for x, y in zip(m[r], m[c])]
    return [m[r][4 + c] for r in range(4) for c in range(4)]


def _mul(a: Sequence[float], b: Sequence[float]) -> List[float]:
    return [sum(a[r * 4 + k] * b[k * 4 + c] for k in range(4)) for r in range(4) for c in range(4)]


def _affine4(a: Optional[Sequence[float]]) -> List[float]:
    if a is None:
        return [1.0, 0, 0, 0, 0, 1.0, 0, 0, 0, 0, 1.0, 0, 0, 0, 0, 1.0]
    return list(a[:12]) + [0.0, 0.0, 0.0, 1.0]


def _inv3x4(a: Sequence[float]) -> List[float]:
    """The inverse of an affine 3 x 4 matrix (rows), as a 3 x 4."""
    m00, m01, m02, tx, m10, m11, m12, ty, m20, m21, m22, tz = a[:12]
    det = m00 * (m11 * m22 - m12 * m21) - m01 * (m10 * m22 - m12 * m20) + m02 * (m10 * m21 - m11 * m20)
    if abs(det) < 1e-30:
        det = 1e-30
    i = 1.0 / det
    r = [(m11 * m22 - m12 * m21) * i, (m02 * m21 - m01 * m22) * i, (m01 * m12 - m02 * m11) * i,
         (m12 * m20 - m10 * m22) * i, (m00 * m22 - m02 * m20) * i, (m02 * m10 - m00 * m12) * i,
         (m10 * m21 - m11 * m20) * i, (m01 * m20 - m00 * m21) * i, (m00 * m11 - m01 * m10) * i]
    return [r[0], r[1], r[2], -(r[0] * tx + r[1] * ty + r[2] * tz),
            r[3], r[4], r[5], -(r[3] * tx + r[4] * ty + r[5] * tz),
            r[6], r[7], r[8], -(r[6] * tx + r[7] * ty + r[8] * tz)]


def _normal3(a: Optional[Sequence[float]]) -> Any:
    """The normal matrix (inverse transpose of the 3 x 3 part), column-major for glUniformMatrix3fv."""
    if a is None:
        return None
    iv = _inv3x4(a)
    # transpose of the inverse: row r of N = column r of inv
    n = [iv[0], iv[4], iv[8], iv[1], iv[5], iv[9], iv[2], iv[6], iv[10]]
    return (ctypes.c_float * 9)(*[n[c * 3 + r] for r in range(3) for c in range(3)])


class View:
    """KiCad's camera (:class:`pcbtestkit.meshrender.Camera`) as GL matrices over a scene's depth range."""

    def __init__(self, cam: Any, lo: Sequence[float], hi: Sequence[float], jitter: Tuple[float, float] = (0.0, 0.0),
                 px: Tuple[int, int] = (0, 0)):
        r = cam.r
        lx, ly, lz = cam.look
        sx, sy = cam.shift
        self.view = [r[0], r[1], r[2], -(r[0] * lx + r[1] * ly + r[2] * lz) + sx,
                     r[3], r[4], r[5], -(r[3] * lx + r[4] * ly + r[5] * lz) + sy,
                     r[6], r[7], r[8], -(r[6] * lx + r[7] * ly + r[8] * lz),
                     0.0, 0.0, 0.0, 1.0]
        zs = []
        for x in (lo[0], hi[0]):
            for y in (lo[1], hi[1]):
                for z in (lo[2], hi[2]):
                    zs.append(r[6] * (x - lx) + r[7] * (y - ly) + r[8] * (z - lz))
        amin, amax = min(zs), max(zs)
        pad = 0.02 * (amax - amin) + 0.5
        amin, amax = amin - pad, amax + pad
        w, h = cam.w, cam.h
        jx = 2.0 * jitter[0] / max(1, px[0] or w)
        jy = 2.0 * jitter[1] / max(1, px[1] or h)
        if cam.persp:
            dn = max(0.05, cam.dist - amax)
            df = max(dn + 1.0, cam.dist - amin)
            al, be = (df + dn) / (df - dn), -2.0 * df * dn / (df - dn)
            fx, fy = cam.f * 2.0 / w, cam.f * 2.0 / h
            self.proj = [fx, 0.0, -jx, jx * cam.dist,
                         0.0, fy, -jy, jy * cam.dist,
                         0.0, 0.0, -al, al * cam.dist + be,
                         0.0, 0.0, -1.0, cam.dist]
        else:
            kx, ky = cam.k * 2.0 / w, cam.k * 2.0 / h
            A = -2.0 / (amax - amin)
            B = 1.0 + 2.0 * amin / (amax - amin)
            self.proj = [kx, 0.0, 0.0, jx, 0.0, ky, 0.0, jy, 0.0, 0.0, A, B, 0.0, 0.0, 0.0, 1.0]
        self.vp = _mul(self.proj, self.view)
        # the camera in the world: the eye (perspective) or the direction it looks (orthographic)
        rt = [r[0], r[3], r[6], r[1], r[4], r[7], r[2], r[5], r[8]]

        def world(a):
            return (rt[0] * a[0] + rt[1] * a[1] + rt[2] * a[2] + lx, rt[3] * a[0] + rt[4] * a[1] + rt[5] * a[2] + ly,
                    rt[6] * a[0] + rt[7] * a[1] + rt[8] * a[2] + lz)
        self.eye = world((-sx, -sy, cam.dist))
        d = (-rt[2], -rt[5], -rt[8])
        self.dir = d
        self.persp = bool(cam.persp)


# --------------------------------------------------------------------------------------------------------------- #
# the engine
# --------------------------------------------------------------------------------------------------------------- #
class Engine:
    """A GPU, its programs and the models uploaded so far. Use from one thread (:class:`Server` serialises)."""

    def __init__(self, log: Optional[List[str]] = None):
        self.gl = G.create()
        self.log = log if log is not None else []
        self.geos: Dict[str, Geo] = {}
        self.stats: Dict[str, float] = {}
        gl = self.gl
        self.p_mesh = self._program(VS_MESH, FS_FORWARD)
        self.p_gbuf = self._program(VS_MESH, FS_GBUF, outs=("oP", "oN", "oA", "oM"))
        self.p_depth = self._program(VS_DEPTH, FS_EMPTY)
        self.p_ssao = self._program(VS_QUAD, FS_SSAO)
        self.p_blur = self._program(VS_QUAD, FS_BLUR)
        self.p_final = self._program(VS_QUAD, FS_FINAL)
        self.p_trace = None                                    # compiled the first time it is needed
        self.p_add = self._program(VS_QUAD, FS_ADD)
        ids = (ctypes.c_uint * 1)()
        gl.glGenVertexArrays(1, ids)
        self.quad_vao = ids[0]
        self.targets: Dict[Tuple[Any, ...], Any] = {}
        self.textures: List[int] = []
        self.up = 1.0
        self.cam_r = (1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0)  # the camera's axes (world)

    # -- GL helpers ------------------------------------------------------------------------------------------- #
    def _shader(self, kind: int, src: str) -> int:
        gl = self.gl
        sh = gl.glCreateShader(kind)
        b = src.encode("ascii")
        arr = (ctypes.c_char_p * 1)(b)
        ln = (ctypes.c_int * 1)(len(b))
        gl.glShaderSource(sh, 1, arr, ln)
        gl.glCompileShader(sh)
        ok = ctypes.c_int()
        gl.glGetShaderiv(sh, G.GL_COMPILE_STATUS, ctypes.byref(ok))
        if not ok.value:
            buf = ctypes.create_string_buffer(8192)
            gl.glGetShaderInfoLog(sh, 8192, None, buf)
            raise G.GLUnavailable("a shader does not compile here: %s" % buf.value.decode("latin-1")[:600])
        return sh

    def _program(self, vs: str, fs: str, outs: Sequence[str] = ("o",)) -> Dict[str, Any]:
        gl = self.gl
        p = gl.glCreateProgram()
        a, b = self._shader(G.GL_VERTEX_SHADER, vs), self._shader(G.GL_FRAGMENT_SHADER, fs)
        gl.glAttachShader(p, a)
        gl.glAttachShader(p, b)
        for i, n in enumerate(outs):
            gl.glBindFragDataLocation(p, i, n.encode("ascii"))
        gl.glLinkProgram(p)
        ok = ctypes.c_int()
        gl.glGetProgramiv(p, G.GL_LINK_STATUS, ctypes.byref(ok))
        if not ok.value:
            buf = ctypes.create_string_buffer(8192)
            gl.glGetProgramInfoLog(p, 8192, None, buf)
            raise G.GLUnavailable("a shader program does not link here: %s" % buf.value.decode("latin-1")[:600])
        gl.glDeleteShader(a)
        gl.glDeleteShader(b)
        prog = {"id": p, "loc": {}}
        # every sampler its own unit from the start: two of different types on one unit (the default 0) make a
        # draw fail on some drivers even when neither is read
        gl.glUseProgram(p)
        for name, unit in SAMPLER_UNITS.items():
            loc = self._u(prog, name)
            if loc >= 0:
                gl.glUniform1i(loc, unit)
        gl.glUseProgram(0)
        return prog

    def _u(self, prog: Dict[str, Any], name: str) -> int:
        loc = prog["loc"].get(name)
        if loc is None:
            loc = prog["loc"][name] = self.gl.glGetUniformLocation(prog["id"], name.encode("ascii"))
        return loc

    def _tex(self, w: int, h: int, fmt: int, ext: int, typ: int, filt: int = G.GL_LINEAR, data=None) -> int:
        gl = self.gl
        ids = (ctypes.c_uint * 1)()
        gl.glGenTextures(1, ids)
        gl.glBindTexture(G.GL_TEXTURE_2D, ids[0])
        gl.glTexImage2D(G.GL_TEXTURE_2D, 0, fmt, w, h, 0, ext, typ, data)
        for p, v in ((G.GL_TEXTURE_MIN_FILTER, filt), (G.GL_TEXTURE_MAG_FILTER, filt),
                     (G.GL_TEXTURE_WRAP_S, G.GL_CLAMP_TO_EDGE), (G.GL_TEXTURE_WRAP_T, G.GL_CLAMP_TO_EDGE)):
            gl.glTexParameteri(G.GL_TEXTURE_2D, p, v)
        return ids[0]

    def _fbo(self, colors: Sequence[int], depth: Optional[int] = None, depth_tex: Optional[int] = None) -> int:
        gl = self.gl
        ids = (ctypes.c_uint * 1)()
        gl.glGenFramebuffers(1, ids)
        gl.glBindFramebuffer(G.GL_FRAMEBUFFER, ids[0])
        for i, t in enumerate(colors):
            gl.glFramebufferTexture2D(G.GL_FRAMEBUFFER, G.GL_COLOR_ATTACHMENT0 + i, G.GL_TEXTURE_2D, t, 0)
        if depth:
            gl.glFramebufferRenderbuffer(G.GL_FRAMEBUFFER, G.GL_DEPTH_ATTACHMENT, G.GL_RENDERBUFFER, depth)
        if depth_tex:
            gl.glFramebufferTexture2D(G.GL_FRAMEBUFFER, G.GL_DEPTH_ATTACHMENT, G.GL_TEXTURE_2D, depth_tex, 0)
        bufs = (ctypes.c_uint * max(1, len(colors)))(*[G.GL_COLOR_ATTACHMENT0 + i for i in range(len(colors))])
        gl.glDrawBuffers(len(colors), bufs)
        st = gl.glCheckFramebufferStatus(G.GL_FRAMEBUFFER)
        if st != G.GL_FRAMEBUFFER_COMPLETE:
            raise G.GLUnavailable("an offscreen target is not complete here (0x%x)" % st)
        return ids[0]

    def _rb(self, fmt: int, w: int, h: int, samples: int = 0) -> int:
        gl = self.gl
        ids = (ctypes.c_uint * 1)()
        gl.glGenRenderbuffers(1, ids)
        gl.glBindRenderbuffer(G.GL_RENDERBUFFER, ids[0])
        if samples > 1:
            gl.glRenderbufferStorageMultisample(G.GL_RENDERBUFFER, samples, fmt, w, h)
        else:
            gl.glRenderbufferStorage(G.GL_RENDERBUFFER, fmt, w, h)
        return ids[0]

    def _target(self, kind: str, w: int, h: int, samples: int = 0) -> Dict[str, Any]:
        """Offscreen targets, kept for the next picture of the same size."""
        key = (kind, w, h, samples)
        t = self.targets.get(key)
        if t is not None:
            return t
        gl = self.gl
        if kind == "ms":                                     # the multisampled colour + depth
            c = self._rb(G.GL_RGBA16F, w, h, samples)
            d = self._rb(G.GL_DEPTH_COMPONENT24, w, h, samples)
            ids = (ctypes.c_uint * 1)()
            gl.glGenFramebuffers(1, ids)
            gl.glBindFramebuffer(G.GL_FRAMEBUFFER, ids[0])
            gl.glFramebufferRenderbuffer(G.GL_FRAMEBUFFER, G.GL_COLOR_ATTACHMENT0, G.GL_RENDERBUFFER, c)
            gl.glFramebufferRenderbuffer(G.GL_FRAMEBUFFER, G.GL_DEPTH_ATTACHMENT, G.GL_RENDERBUFFER, d)
            st = gl.glCheckFramebufferStatus(G.GL_FRAMEBUFFER)
            if st != G.GL_FRAMEBUFFER_COMPLETE:
                raise G.GLUnavailable("no multisampled target here (0x%x)" % st)
            t = {"fbo": ids[0]}
        elif kind == "color":                                # a float colour texture
            tex = self._tex(w, h, G.GL_RGBA16F, G.GL_RGBA, G.GL_FLOAT)
            t = {"fbo": self._fbo([tex]), "tex": tex}
        elif kind == "accum":                                # 32-bit float: many samples added
            tex = self._tex(w, h, G.GL_RGBA32F, G.GL_RGBA, G.GL_FLOAT, G.GL_NEAREST)
            t = {"fbo": self._fbo([tex]), "tex": tex}
        elif kind == "out":
            tex = self._tex(w, h, G.GL_RGBA8, G.GL_RGBA, G.GL_UNSIGNED_BYTE, G.GL_NEAREST)
            t = {"fbo": self._fbo([tex]), "tex": tex}
        elif kind == "gbuf":                                 # position, normal + metal, albedo + roughness
            p = self._tex(w, h, G.GL_RGBA32F, G.GL_RGBA, G.GL_FLOAT, G.GL_NEAREST)
            n = self._tex(w, h, G.GL_RGBA16F, G.GL_RGBA, G.GL_FLOAT, G.GL_NEAREST)
            a = self._tex(w, h, G.GL_RGBA16F, G.GL_RGBA, G.GL_FLOAT, G.GL_NEAREST)
            d = self._rb(G.GL_DEPTH_COMPONENT24, w, h)
            m = self._tex(w, h, G.GL_RGBA16F, G.GL_RGBA, G.GL_FLOAT, G.GL_NEAREST)
            t = {"fbo": self._fbo([p, n, a, m], depth=d), "pos": p, "nrm": n, "alb": a, "mat": m, "depth": d}
            # the same depth with one colour target: the see-through surfaces drawn over a traced sample
            col = self._tex(w, h, G.GL_RGBA16F, G.GL_RGBA, G.GL_FLOAT, G.GL_NEAREST)
            t["sample_fbo"], t["sample"] = self._fbo([col], depth=d), col
        elif kind in ("shadow", "shadow_tops"):
            ids = (ctypes.c_uint * 1)()
            gl.glGenTextures(1, ids)
            gl.glBindTexture(G.GL_TEXTURE_2D, ids[0])
            gl.glTexImage2D(G.GL_TEXTURE_2D, 0, G.GL_DEPTH_COMPONENT24, w, h, 0, G.GL_DEPTH_COMPONENT, G.GL_FLOAT, None)
            for p, v in ((G.GL_TEXTURE_MIN_FILTER, G.GL_LINEAR), (G.GL_TEXTURE_MAG_FILTER, G.GL_LINEAR),
                         (G.GL_TEXTURE_WRAP_S, G.GL_CLAMP_TO_EDGE), (G.GL_TEXTURE_WRAP_T, G.GL_CLAMP_TO_EDGE),
                         (G.GL_TEXTURE_COMPARE_MODE, G.GL_COMPARE_REF_TO_TEXTURE), (G.GL_TEXTURE_COMPARE_FUNC, G.GL_LEQUAL)):
                gl.glTexParameteri(G.GL_TEXTURE_2D, p, v)
            t = {"fbo": self._fbo([], depth_tex=ids[0]), "tex": ids[0]}
        elif kind == "ao":
            a = self._tex(w, h, G.GL_RGBA16F, G.GL_RGBA, G.GL_FLOAT)
            b = self._tex(w, h, G.GL_RGBA16F, G.GL_RGBA, G.GL_FLOAT)
            t = {"fbo": self._fbo([a]), "tex": a, "fbo2": self._fbo([b]), "tex2": b}
        else:
            raise ValueError(kind)
        if len(self.targets) > 24:                           # many sizes: start again (GL objects leak little)
            self.targets.clear()
        self.targets[key] = t
        return t

    # -- models ----------------------------------------------------------------------------------------------- #
    def geometry(self, key: str, meshes: Sequence[Any]) -> Geo:
        g = self.geos.get(key)
        if g is not None:
            g.used = time.time()
            return g
        t0 = time.time()
        packed = shared_pack(key)
        if packed is None:
            packed = pack(meshes)
            share_pack(key, packed)
        else:
            self.stats["shared"] = self.stats.get("shared", 0) + 1
        data, n_op, n_th, n_tr, rt, rtm, mats = packed
        g = Geo()
        g.n_op, g.n_th, g.n_tr = n_op, n_th, n_tr
        if len(data):
            xs, ys, zs = data[0::12], data[1::12], data[2::12]
            g.lo, g.hi = (min(xs), min(ys), min(zs)), (max(xs), max(ys), max(zs))
        g.tris, g.tmat, g.mats = rt, rtm, mats
        gl = self.gl
        ids = (ctypes.c_uint * 1)()
        gl.glGenVertexArrays(1, ids)
        g.vao = ids[0]
        gl.glBindVertexArray(g.vao)
        gl.glGenBuffers(1, ids)
        g.vbo = ids[0]
        gl.glBindBuffer(G.GL_ARRAY_BUFFER, g.vbo)
        if len(data):
            buf = (ctypes.c_char * (len(data) * 4)).from_buffer(data)
            gl.glBufferData(G.GL_ARRAY_BUFFER, len(data) * 4, buf, G.GL_STATIC_DRAW)
        for loc, n, off in ((0, 3, 0), (1, 3, 12), (2, 4, 24), (3, 2, 40)):
            gl.glEnableVertexAttribArray(loc)
            gl.glVertexAttribPointer(loc, n, G.GL_FLOAT, 0, 48, ctypes.c_void_p(off))
        gl.glBindVertexArray(0)
        g.used = time.time()
        self.geos[key] = g
        self.stats["upload_s"] = self.stats.get("upload_s", 0.0) + time.time() - t0
        self.stats["new_s"] = self.stats.get("new_s", 0.0) + time.time() - t0
        self.stats["new"] = self.stats.get("new", 0) + 1
        if len(self.geos) > MAX_GEOS:
            for k, old in sorted(self.geos.items(), key=lambda kv: kv[1].used)[:len(self.geos) - MAX_GEOS]:
                self._free(old)
                del self.geos[k]
        return g

    def _free(self, g: Geo) -> None:
        gl = self.gl
        ids = (ctypes.c_uint * 1)(g.vbo)
        gl.glDeleteBuffers(1, ids)
        ids[0] = g.vao
        gl.glDeleteVertexArrays(1, ids)

    def _bvh(self, g: Geo) -> Tuple[List[Tuple[float, ...]], List[int]]:
        if g.bvh is None:
            t0 = time.time()
            tr = g.tris
            n = len(tr) // 9
            lo, hi = array("f"), array("f")
            for i in range(n):
                a = tr[9 * i:9 * i + 9]
                lo.extend((min(a[0], a[3], a[6]), min(a[1], a[4], a[7]), min(a[2], a[5], a[8])))
                hi.extend((max(a[0], a[3], a[6]), max(a[1], a[4], a[7]), max(a[2], a[5], a[8])))
            g.bvh = build_bvh(lo, hi, n) if n else ([], [])
            self.stats["bvh_s"] = self.stats.get("bvh_s", 0.0) + time.time() - t0
        return g.bvh

    # -- a picture -------------------------------------------------------------------------------------------- #
    def render(self, parts: Sequence[Tuple[str, Sequence[Any], Optional[Sequence[float]]]], cam: Any,
               quality: str = "standard") -> bytes:
        """The picture (RGB rows, top first, cam.w x cam.h) of a scene's parts in KiCad's camera ``cam``."""
        pre = PRESETS.get(quality) or PRESETS["standard"]
        t0 = time.time()
        self.stats["new_s"], self.stats["new"], self.stats["shared"] = 0.0, 0, 0   # models new to this server
        inst = []
        lo, hi = [1e30] * 3, [-1e30] * 3
        for key, meshes, a in parts:
            g = self.geometry(key, meshes)
            if g.n_op + g.n_th + g.n_tr == 0:
                continue
            m4 = _affine4(a)
            inst.append((g, m4, a))
            for x in (g.lo[0], g.hi[0]):
                for y in (g.lo[1], g.hi[1]):
                    for z in (g.lo[2], g.hi[2]):
                        p = (m4[0] * x + m4[1] * y + m4[2] * z + m4[3], m4[4] * x + m4[5] * y + m4[6] * z + m4[7],
                             m4[8] * x + m4[9] * y + m4[10] * z + m4[11])
                        for c in range(3):
                            lo[c], hi[c] = min(lo[c], p[c]), max(hi[c], p[c])
        if not inst:
            lo, hi = [0.0] * 3, [1.0] * 3
        self.stats["scene_s"] = time.time() - t0
        w, h = int(cam.w), int(cam.h)
        self.up = -1.0 if cam.r[8] < 0 else 1.0               # the camera looks up at the board: a bottom view
        self.cam_r = tuple(cam.r[:9])
        if pre.get("rt"):
            img = self._traced(inst, cam, lo, hi, w, h, int(pre["spp"]))
        else:
            img = self._raster(inst, cam, lo, hi, w, h, pre)
        self.stats["frame_s"] = time.time() - t0
        return img

    def _draw(self, prog, inst, vp, which: str, view: Optional[View] = None) -> None:
        """Every instance's opaque (``which`` "op") or see-through ("tr", far to near) triangles."""
        gl = self.gl
        loc_m, loc_n = self._u(prog, "uModel"), self._u(prog, "uNrm")
        ident3 = (ctypes.c_float * 9)(1, 0, 0, 0, 1, 0, 0, 0, 1)
        items = inst
        if which in ("tr", "thtr") and view is not None:
            def depth(it):
                g, m4, _a = it
                c = [(g.lo[i] + g.hi[i]) / 2.0 for i in range(3)]
                p = (m4[0] * c[0] + m4[1] * c[1] + m4[2] * c[2] + m4[3], m4[4] * c[0] + m4[5] * c[1] + m4[6] * c[2] + m4[7],
                     m4[8] * c[0] + m4[9] * c[1] + m4[10] * c[2] + m4[11])
                v = view.view
                return v[8] * p[0] + v[9] * p[1] + v[10] * p[2]
            items = sorted(inst, key=depth)
        for g, m4, a in items:
            first, n = {"op": (0, g.n_op), "th": (g.n_op, g.n_th), "tr": (g.n_op + g.n_th, g.n_tr),
                        "thtr": (g.n_op, g.n_th + g.n_tr)}[which]
            if n == 0:
                continue
            gl.glUniformMatrix4fv(loc_m, 1, 0, _mat(m4))
            if loc_n >= 0:
                nm = _normal3(a)
                gl.glUniformMatrix3fv(loc_n, 1, 0, nm if nm is not None else ident3)
            gl.glBindVertexArray(g.vao)
            gl.glDrawArrays(G.GL_TRIANGLES, first, n)

    def _corner(self, n: int) -> Tuple[float, float, float]:
        """Toward corner light ``n`` (0 to 3): CORNER_UP high, at CORNER_AZ + n x 90 degrees, fixed to the board as
        KiCad's lights are; above it, below it in a view from the bottom."""
        a = math.radians(CORNER_AZ + 90.0 * n)
        r = math.sqrt(1.0 - CORNER_UP * CORNER_UP)
        return math.cos(a) * r, math.sin(a) * r, CORNER_UP * self.up

    def _key(self) -> Tuple[float, float, float]:
        """Toward the key light: the corner light at the upper right (shadows fall to the lower left in a top view)."""
        return self._corner(0)

    def _tops(self) -> List[Tuple[float, float, float]]:
        """Toward the three other corner lights (90, 180 and 270 degrees round from the key)."""
        return [self._corner(n) for n in (1, 2, 3)]

    def _lights(self, prog) -> None:
        gl = self.gl
        k = self._key()
        gl.glUniform3f(self._u(prog, "uKey"), *k)
        tops = self._tops()
        gl.glUniform3fv(self._u(prog, "uTop"), 3, (ctypes.c_float * 9)(*[v for t in tops for v in t]))
        gl.glUniform3f(self._u(prog, "uTopRGB"), *LIGHTS["corner"])
        gl.glUniform1f(self._u(prog, "uUp"), self.up)
        L = LIGHTS
        gl.glUniform3f(self._u(prog, "uKeyRGB"), *L["corner"])
        gl.glUniform1f(self._u(prog, "uShadowG"), float(L.get("shadow_gamma", 2.2)))
        gl.glUniform3f(self._u(prog, "uSky"), *L["sky"])
        gl.glUniform3f(self._u(prog, "uGround"), *L["ground"])
        gl.glUniform3f(self._u(prog, "uEnvSky"), *L["env_sky"])
        gl.glUniform3f(self._u(prog, "uEnvGround"), *L["env_ground"])
        gl.glUniform1f(self._u(prog, "uFill"), L["fill"])

    def _camera_uniforms(self, prog, view: View) -> None:
        gl = self.gl
        gl.glUniformMatrix4fv(self._u(prog, "uVP"), 1, 0, _mat(view.vp))
        gl.glUniform3f(self._u(prog, "uEye"), *view.eye)
        gl.glUniform3f(self._u(prog, "uViewDir"), *view.dir)
        gl.glUniform1i(self._u(prog, "uPersp"), 1 if view.persp else 0)

    def _shadow_map(self, inst, lo, hi, toward: Optional[Sequence[float]] = None,
                    tile: Optional[int] = None) -> Tuple[int, List[float], float]:
        """The depth seen from a light (the key's, or ``toward``): the whole map, or tile ``tile`` of the top lights'
        atlas (2 x 2 tiles). Returns (texture, the light's view-projection, the map's width in mm)."""
        gl = self.gl
        z = list(toward if toward is not None else self._key())     # the light looks along -z
        up = (0.0, 0.0, 1.0) if abs(z[2]) < 0.9 else (0.0, 1.0, 0.0)
        x = [up[1] * z[2] - up[2] * z[1], up[2] * z[0] - up[0] * z[2], up[0] * z[1] - up[1] * z[0]]
        xl = math.sqrt(sum(c * c for c in x))
        x = [c / xl for c in x]
        y = [z[1] * x[2] - z[2] * x[1], z[2] * x[0] - z[0] * x[2], z[0] * x[1] - z[1] * x[0]]
        pts = [(a, b, c) for a in (lo[0], hi[0]) for b in (lo[1], hi[1]) for c in (lo[2], hi[2])]
        px = [sum(p[i] * x[i] for i in range(3)) for p in pts]
        py = [sum(p[i] * y[i] for i in range(3)) for p in pts]
        pz = [sum(p[i] * z[i] for i in range(3)) for p in pts]
        x0, x1, y0, y1, z0, z1 = min(px), max(px), min(py), max(py), min(pz) - 1.0, max(pz) + 1.0
        view = [x[0], x[1], x[2], 0.0, y[0], y[1], y[2], 0.0, z[0], z[1], z[2], 0.0, 0.0, 0.0, 0.0, 1.0]
        proj = [2.0 / (x1 - x0), 0.0, 0.0, -(x1 + x0) / (x1 - x0), 0.0, 2.0 / (y1 - y0), 0.0, -(y1 + y0) / (y1 - y0),
                0.0, 0.0, -2.0 / (z1 - z0), (z1 + z0) / (z1 - z0), 0.0, 0.0, 0.0, 1.0]
        vp = _mul(proj, view)
        t = self._target("shadow" if tile is None else "shadow_tops", SHADOW_PX, SHADOW_PX)
        gl.glBindFramebuffer(G.GL_FRAMEBUFFER, t["fbo"])
        if tile is None:
            gl.glViewport(0, 0, SHADOW_PX, SHADOW_PX)
            gl.glClear(G.GL_DEPTH_BUFFER_BIT)
        else:
            half = SHADOW_PX // 2
            if tile == 0:
                gl.glViewport(0, 0, SHADOW_PX, SHADOW_PX)
                gl.glClear(G.GL_DEPTH_BUFFER_BIT)
            gl.glViewport((tile % 2) * half, (tile // 2) * half, half, half)
        gl.glEnable(G.GL_DEPTH_TEST)
        gl.glEnable(G.GL_POLYGON_OFFSET_FILL)
        gl.glPolygonOffset(1.5, 2.0)
        gl.glUseProgram(self.p_depth["id"])
        gl.glUniformMatrix4fv(self._u(self.p_depth, "uVP"), 1, 0, _mat(vp))
        self._draw(self.p_depth, inst, vp, "op")
        gl.glDisable(G.GL_POLYGON_OFFSET_FILL)
        return t["tex"], vp, max(x1 - x0, y1 - y0)

    def _top_shadows(self, prog, tops: Sequence[Tuple[int, List[float], float]], soft_mm: float, spin: float,
                     taps: int = 8) -> None:
        """The top lights' shadow maps (one atlas) for ``prog``: their penumbra ``soft_mm`` (as the key's), ``taps``
        a pixel (a traced picture: few, turned every sample, its samples averaging them)."""
        gl = self.gl
        self._bind(10, tops[0][0], prog, "uShadowT")
        gl.glUniformMatrix4fv(self._u(prog, "uShadowTVP"), 3, 0,
                              (ctypes.c_float * 48)(*[v for t in tops for v in _mat(t[1])]))
        gl.glUniform1f(self._u(prog, "uSoftT"), soft_mm)
        gl.glUniform1f(self._u(prog, "uSpinT"), spin)
        gl.glUniform1i(self._u(prog, "uTapsT"), taps)

    def _gbuffer(self, inst, view: View, W: int, H: int) -> Dict[str, Any]:
        gl = self.gl
        gb = self._target("gbuf", W, H)
        gl.glBindFramebuffer(G.GL_FRAMEBUFFER, gb["fbo"])
        gl.glViewport(0, 0, W, H)
        gl.glClearColor(0.0, 0.0, 0.0, 0.0)
        gl.glClear(G.GL_COLOR_BUFFER_BIT | G.GL_DEPTH_BUFFER_BIT)
        gl.glEnable(G.GL_DEPTH_TEST)
        gl.glDepthFunc(G.GL_LEQUAL)
        gl.glDisable(G.GL_BLEND)
        gl.glUseProgram(self.p_gbuf["id"])
        self._camera_uniforms(self.p_gbuf, view)
        self._draw(self.p_gbuf, inst, view.vp, "op")
        if any(g.n_th for g, _m, _a in inst):
            # thin layers (the mask) tint the colour of what lies under them; its position and normal stay
            # (normal, colour and material blended by the layer's alpha; the position stays)
            gl.glColorMaski(0, 0, 0, 0, 0)
            gl.glEnable(G.GL_BLEND)
            gl.glBlendFuncSeparate(G.GL_SRC_ALPHA, G.GL_ONE_MINUS_SRC_ALPHA, G.GL_ZERO, G.GL_ONE)
            gl.glDepthMask(0)
            self._draw(self.p_gbuf, inst, view.vp, "th")
            gl.glDepthMask(1)
            gl.glDisable(G.GL_BLEND)
            gl.glColorMaski(0, 1, 1, 1, 1)
        return gb

    def _quad(self) -> None:
        gl = self.gl
        gl.glBindVertexArray(self.quad_vao)
        gl.glDrawArrays(G.GL_TRIANGLES, 0, 3)

    def _bind(self, unit: int, tex: int, prog, name: str, target: int = G.GL_TEXTURE_2D) -> None:
        gl = self.gl
        gl.glActiveTexture(G.GL_TEXTURE0 + unit)
        gl.glBindTexture(target, tex)
        gl.glUniform1i(self._u(prog, name), unit)

    def _raster(self, inst, cam, lo, hi, w: int, h: int, pre: Dict[str, Any]) -> bytes:
        gl = self.gl
        ss = int(pre.get("ss", 1))
        W, H = w * ss, h * ss
        view = View(cam, lo, hi)
        scene = max(hi[i] - lo[i] for i in range(3))
        shadow = None
        tops: List[Tuple[int, List[float], float]] = []
        if pre.get("shadows"):
            shadow = self._shadow_map(inst, lo, hi)
            tops = [self._shadow_map(inst, lo, hi, d, n) for n, d in enumerate(self._tops())]
        ao_tex = None
        if pre.get("ao"):
            gb = self._gbuffer(inst, view, W, H)
            ao = self._target("ao", W, H)
            gl.glDisable(G.GL_DEPTH_TEST)
            gl.glBindFramebuffer(G.GL_FRAMEBUFFER, ao["fbo"])
            gl.glViewport(0, 0, W, H)
            gl.glUseProgram(self.p_ssao["id"])
            self._bind(0, gb["pos"], self.p_ssao, "uPos")
            self._bind(1, gb["nrm"], self.p_ssao, "uNrm")
            gl.glUniformMatrix4fv(self._u(self.p_ssao, "uVP"), 1, 0, _mat(view.vp))
            gl.glUniform1f(self._u(self.p_ssao, "uRadius"), max(0.4, scene * 0.025))
            self._quad()
            gl.glBindFramebuffer(G.GL_FRAMEBUFFER, ao["fbo2"])
            gl.glUseProgram(self.p_blur["id"])
            self._bind(0, ao["tex"], self.p_blur, "uTex")
            gl.glUniform2f(self._u(self.p_blur, "uTexel"), 1.0 / W, 1.0 / H)
            self._quad()
            ao_tex = ao["tex2"]
        samples = max(1, min(int(pre.get("msaa", 4)), self.gl.max_samples))
        ms = self._target("ms", W, H, samples)
        gl.glBindFramebuffer(G.GL_FRAMEBUFFER, ms["fbo"])
        gl.glViewport(0, 0, W, H)
        gl.glClearColor(0.0, 0.0, 0.0, 0.0)
        gl.glClear(G.GL_COLOR_BUFFER_BIT | G.GL_DEPTH_BUFFER_BIT)
        gl.glEnable(G.GL_DEPTH_TEST)
        gl.glDepthFunc(G.GL_LEQUAL)
        gl.glEnable(G.GL_MULTISAMPLE)
        p = self.p_mesh
        gl.glUseProgram(p["id"])
        self._camera_uniforms(p, view)
        self._lights(p)
        gl.glUniform2f(self._u(p, "uScreen"), float(W), float(H))
        if shadow:
            self._bind(7, shadow[0], p, "uShadow")
            gl.glUniformMatrix4fv(self._u(p, "uShadowVP"), 1, 0, _mat(shadow[1]))
            gl.glUniform1f(self._u(p, "uShadowTexel"), 1.0 / SHADOW_PX)
            soft_mm = 0.3 if pre.get("shadows") == 1 else 0.45           # the penumbra's half width (KiCad's: crisp)
            gl.glUniform1f(self._u(p, "uSoft"), soft_mm)
            self._top_shadows(p, tops, soft_mm, 0.0)
        gl.glUniform1i(self._u(p, "uShadows"), int(pre.get("shadows") or 0))
        if ao_tex:
            self._bind(8, ao_tex, p, "uAOTex")
        gl.glUniform1i(self._u(p, "uAO"), 1 if ao_tex else 0)
        gl.glDisable(G.GL_BLEND)
        self._draw(p, inst, view.vp, "op")
        gl.glEnable(G.GL_BLEND)
        gl.glBlendFunc(G.GL_ONE, G.GL_ONE_MINUS_SRC_ALPHA)          # premultiplied
        gl.glDepthMask(0)
        self._draw(p, inst, view.vp, "thtr", view)
        gl.glDepthMask(1)
        gl.glDisable(G.GL_BLEND)
        res = self._target("color", W, H)
        gl.glBindFramebuffer(G.GL_READ_FRAMEBUFFER, ms["fbo"])
        gl.glBindFramebuffer(G.GL_DRAW_FRAMEBUFFER, res["fbo"])
        gl.glBlitFramebuffer(0, 0, W, H, 0, 0, W, H, G.GL_COLOR_BUFFER_BIT, G.GL_NEAREST)
        return self._finish(res["tex"], W, H, w, h, ss, 1.0)

    def _finish(self, tex: int, W: int, H: int, w: int, h: int, ss: int, scale: float) -> bytes:
        gl = self.gl
        out = self._target("out", w, h)
        gl.glBindFramebuffer(G.GL_FRAMEBUFFER, out["fbo"])
        gl.glViewport(0, 0, w, h)
        gl.glDisable(G.GL_DEPTH_TEST)
        gl.glDisable(G.GL_BLEND)
        p = self.p_final
        gl.glUseProgram(p["id"])
        self._bind(0, tex, p, "uTex")
        gl.glUniform1i(self._u(p, "uSS"), ss)
        gl.glUniform2f(self._u(p, "uSrc"), float(W), float(H))
        gl.glUniform1f(self._u(p, "uScale"), scale)
        gl.glUniform1f(self._u(p, "uExposure"), LIGHTS["exposure"])
        gl.glUniform3f(self._u(p, "uBgTop"), *(c / 255.0 for c in BG_TOP))
        gl.glUniform3f(self._u(p, "uBgBottom"), *(c / 255.0 for c in BG_BOTTOM))
        gl.glUniform2f(self._u(p, "uOut"), float(w), float(h))
        self._quad()
        buf = (ctypes.c_ubyte * (w * h * 3))()
        gl.glPixelStorei(G.GL_PACK_ALIGNMENT, 1)
        gl.glReadPixels(0, 0, w, h, G.GL_RGB, G.GL_UNSIGNED_BYTE, buf)
        return bytes(buf)

    # -- ray tracing ------------------------------------------------------------------------------------------ #
    def _scene_buffers(self, inst) -> Tuple[int, List[Any]]:
        """Upload every model's triangles and tree (once per model) and this frame's instances and top tree."""
        gl = self.gl
        if not hasattr(self, "_rt"):
            self._rt = {"keys": {}, "tri": array("f"), "node": array("f"), "mat": array("f"), "dirty": True,
                        "bufs": {}}
        rt = self._rt
        items = []
        for g, m4, a in inst:
            if not g.tris or not len(g.tris):
                continue
            ent = rt["keys"].get(id(g))
            if ent is None or ent[0] is not g:
                nodes, order = self._bvh(g)
                tri0, node0, mat0 = len(rt["tri"]) // 12, len(rt["node"]) // 8, len(rt["mat"]) // 8
                tr, tm = g.tris, g.tmat
                for i in order:                                  # triangles in tree order: v0 + material, e1, e2
                    a9 = tr[9 * i:9 * i + 9]
                    rt["tri"].extend((a9[0], a9[1], a9[2], float(tm[i] + mat0), a9[3] - a9[0], a9[4] - a9[1],
                                      a9[5] - a9[2], 0.0, a9[6] - a9[0], a9[7] - a9[1], a9[8] - a9[2], 0.0))
                for nd in nodes:
                    leaf = nd[7] > 0
                    rt["node"].extend((nd[0], nd[1], nd[2], nd[6] + (tri0 if leaf else node0), nd[3], nd[4], nd[5],
                                       nd[7]))
                for r, gg, b, al, me, ro in g.mats:
                    rt["mat"].extend((r, gg, b, al, me, ro, 0.0, 0.0))
                ent = (g, node0)
                rt["keys"][id(g)] = ent
                rt["dirty"] = True
            items.append((g, m4, ent[1]))
        if len(rt["tri"]) > 64e6:                                # too much kept: start again next frame
            del self._rt
        # this frame: the instances (inverse matrices) and the top-level tree over their world boxes
        n = len(items)
        lo, hi, inv = array("f"), array("f"), array("f")
        for g, m4, root in items:
            pts = [(m4[0] * x + m4[1] * y + m4[2] * z + m4[3], m4[4] * x + m4[5] * y + m4[6] * z + m4[7],
                    m4[8] * x + m4[9] * y + m4[10] * z + m4[11])
                   for x in (g.lo[0], g.hi[0]) for y in (g.lo[1], g.hi[1]) for z in (g.lo[2], g.hi[2])]
            lo.extend((min(p[0] for p in pts), min(p[1] for p in pts), min(p[2] for p in pts)))
            hi.extend((max(p[0] for p in pts), max(p[1] for p in pts), max(p[2] for p in pts)))
        top, order = build_bvh(lo, hi, n, leaf=2) if n else ([(0.0,) * 6 + (0.0, 0.0)], [])
        for i in order:
            g, m4, root = items[i]
            iv = _inv3x4(m4)
            inv.extend(iv[0:4] + iv[4:8] + iv[8:12] + [float(root), 0.0, 0.0, 0.0])
        rt_nodes = rt["node"]
        top0 = len(rt_nodes) // 8
        topa = array("f")
        for nd in top:
            leaf = nd[7] > 0
            topa.extend((nd[0], nd[1], nd[2], nd[6] + (0 if leaf else top0), nd[3], nd[4], nd[5], nd[7]))
        nodes_all = array("f", rt_nodes)
        nodes_all.extend(topa)
        bufs = []
        for name, data in (("tri", rt["tri"]), ("node", nodes_all), ("inst", inv), ("mat", rt["mat"])):
            if name in ("tri", "mat") and not rt["dirty"] and name in rt["bufs"]:
                bufs.append(rt["bufs"][name][1])
                continue
            b, t = rt["bufs"].get(name, (0, 0))
            ids = (ctypes.c_uint * 1)()
            if not b:
                gl.glGenBuffers(1, ids)
                b = ids[0]
                gl.glGenTextures(1, ids)
                t = ids[0]
                rt["bufs"][name] = (b, t)
            if not len(data):
                data = array("f", [0.0] * 8)
            gl.glBindBuffer(G.GL_TEXTURE_BUFFER_B, b)
            gl.glBufferData(G.GL_TEXTURE_BUFFER_B, len(data) * 4, (ctypes.c_char * (len(data) * 4)).from_buffer(data),
                            G.GL_DYNAMIC_DRAW)
            gl.glBindTexture(G.GL_TEXTURE_BUFFER, t)
            gl.glTexBuffer(G.GL_TEXTURE_BUFFER, G.GL_RGBA32F, b)
            bufs.append(t)
        rt["dirty"] = False
        return top0, bufs

    def _traced(self, inst, cam, lo, hi, w: int, h: int, spp: int) -> bytes:
        gl = self.gl
        if self.p_trace is None:
            self.p_trace = self._program(VS_QUAD, FS_TRACE)
        t0 = time.time()
        top, (t_tri, t_node, t_inst, t_mat) = self._scene_buffers([x for x in inst if x[0].n_op])
        self.stats["rt_upload_s"] = time.time() - t0
        scene = max(1.0, max(hi[i] - lo[i] for i in range(3)))
        tops = [self._shadow_map(inst, lo, hi, d, n) for n, d in enumerate(self._tops())]
        acc = self._target("accum", w, h)
        gl.glBindFramebuffer(G.GL_FRAMEBUFFER, acc["fbo"])
        gl.glViewport(0, 0, w, h)
        gl.glClearColor(0.0, 0.0, 0.0, 0.0)
        gl.glClear(G.GL_COLOR_BUFFER_BIT)
        sun = math.radians(2.5)
        # the floor the scene casts its shadow on: a little below it (above it, seen from below)
        ground = lo[2] - GROUND_GAP * scene if self.up > 0 else hi[2] + GROUND_GAP * scene
        for s in range(spp):
            # a sample: the scene rasterised with a sub-pixel jitter, its pixels traced, see-through surfaces over
            jx, jy = _halton(s + 1, 2) - 0.5, _halton(s + 1, 3) - 0.5
            view = View(cam, lo, hi, (jx, jy), (w, h))
            gb = self._gbuffer(inst, view, w, h)
            gl.glBindFramebuffer(G.GL_FRAMEBUFFER, gb["sample_fbo"])
            gl.glDisable(G.GL_DEPTH_TEST)
            gl.glClearColor(0.0, 0.0, 0.0, 0.0)
            gl.glClear(G.GL_COLOR_BUFFER_BIT)
            p = self.p_trace
            gl.glUseProgram(p["id"])
            self._bind(0, gb["pos"], p, "uPos")
            self._bind(1, gb["nrm"], p, "uNrm")
            self._bind(2, gb["alb"], p, "uAlb")
            self._bind(9, gb["mat"], p, "uMatG")
            self._bind(3, t_tri, p, "uTri", G.GL_TEXTURE_BUFFER)
            self._bind(4, t_node, p, "uNode", G.GL_TEXTURE_BUFFER)
            self._bind(5, t_inst, p, "uInst", G.GL_TEXTURE_BUFFER)
            self._bind(6, t_mat, p, "uMat", G.GL_TEXTURE_BUFFER)
            gl.glUniform1i(self._u(p, "uTopRoot"), top)
            gl.glUniform1i(self._u(p, "uFrame"), s)
            gl.glUniform1f(self._u(p, "uScene"), scene)
            gl.glUniform1f(self._u(p, "uSun"), sun)
            gl.glUniform3f(self._u(p, "uEye"), *view.eye)
            gl.glUniform3f(self._u(p, "uViewDir"), *view.dir)
            gl.glUniform1i(self._u(p, "uPersp"), 1 if view.persp else 0)
            gl.glUniformMatrix4fv(self._u(p, "uInvVP"), 1, 0, _mat(_inv4(view.vp)))
            gl.glUniform1f(self._u(p, "uGroundZ"), ground)
            gl.glUniform1f(self._u(p, "uGroundK"), GROUND_SHADOW)
            self._lights(p)
            self._top_shadows(p, tops, 0.45, s * 0.618034, 2)
            # no single GPU job may run long: Windows resets a driver whose job takes over 2 seconds (TDR), and a
            # slow integrated GPU with a large picture comes near it. The first sample is traced in bands of rows,
            # each sent on its own, and timed; the others in one go where that was quick, else in bands of ~0.1 s
            if s == 0:
                gl.glFinish()
                t1 = time.time()
                rows = max(16, TRACE_BAND_PX // max(1, w))
            if rows >= h:
                self._quad()
            else:
                gl.glEnable(G.GL_SCISSOR_TEST)
                for y0 in range(0, h, rows):
                    gl.glScissor(0, y0, w, min(rows, h - y0))
                    self._quad()
                    gl.glFlush()
                gl.glDisable(G.GL_SCISSOR_TEST)
            if s == 0:
                gl.glFinish()
                took = time.time() - t1
                self.stats["trace_pass_s"] = took
                rows = h if took < TRACE_JOB_S else max(16, int(h * 0.1 / took))
            if any(g.n_tr for g, _m, _a in inst):              # see-through parts, lit, over the traced sample
                gl.glEnable(G.GL_DEPTH_TEST)
                gl.glDepthMask(0)
                gl.glEnable(G.GL_BLEND)
                gl.glBlendFunc(G.GL_ONE, G.GL_ONE_MINUS_SRC_ALPHA)
                q = self.p_mesh
                gl.glUseProgram(q["id"])
                self._camera_uniforms(q, view)
                self._lights(q)
                gl.glUniform1i(self._u(q, "uShadows"), 0)
                gl.glUniform1i(self._u(q, "uAO"), 0)
                self._draw(q, inst, view.vp, "tr", view)
                gl.glDepthMask(1)
                gl.glDisable(G.GL_BLEND)
                gl.glDisable(G.GL_DEPTH_TEST)
            gl.glBindFramebuffer(G.GL_FRAMEBUFFER, acc["fbo"])
            gl.glEnable(G.GL_BLEND)
            gl.glBlendFunc(G.GL_ONE, G.GL_ONE)
            gl.glUseProgram(self.p_add["id"])
            self._bind(0, gb["sample"], self.p_add, "uTex")
            self._quad()
            gl.glDisable(G.GL_BLEND)
            if s % 8 == 7:
                gl.glFlush()
        return self._finish(acc["tex"], w, h, w, h, 1, 1.0 / spp)

    def close(self) -> None:
        self.gl.close()


def _halton(i: int, b: int) -> float:
    f, r = 1.0, 0.0
    while i > 0:
        f /= b
        r += f * (i % b)
        i //= b
    return r


# --------------------------------------------------------------------------------------------------------------- #
# pictures of scene boards
# --------------------------------------------------------------------------------------------------------------- #
def write_png(path: str, rgb: bytes, w: int, h: int) -> None:
    """An 8-bit RGB PNG, quickly: rows unfiltered, deflate level 1 (a rendered picture's flat colours and gradients
    pack as small this way as with the Up filter at level 6, in a tenth of the time: 11 ms for 1280 x 720)."""
    import struct
    import zlib
    st = w * 3
    raw = b"".join(b"\x00" + rgb[y * st:(y + 1) * st] for y in range(h))

    def chunk(t: bytes, body: bytes) -> bytes:
        return struct.pack(">I", len(body)) + t + body + struct.pack(">I", zlib.crc32(t + body) & 0xFFFFFFFF)
    data = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) +
            chunk(b"IDAT", zlib.compress(raw, 1)) + chunk(b"IEND", b""))
    tmp = path + ".tmp"
    with open(tmp, "wb") as fh:
        fh.write(data)
    os.replace(tmp, path)


def picture(engine: Engine, board: str, png: str, w: int, h: int, side: str = "top", rotate: Optional[str] = None,
            zoom: float = 1.0, perspective: bool = False, pan: Optional[str] = None, pivot: Optional[str] = None,
            quality: str = "standard", kicad: bool = True, log: Optional[List[str]] = None) -> Dict[str, Any]:
    """Draw the scene board ``board`` into ``png`` the way ``kicad-cli pcb render`` would frame it."""
    from . import meshrender as MR
    t0 = time.time()
    info: List[str] = []
    parts, box, t = MR.scene_parts(board, info, kicad=kicad)
    t1 = time.time()
    cam = MR.Camera(w, h, box, t, side, rotate, zoom, perspective, pan, pivot)
    img = engine.render(parts, cam, quality)
    t2 = time.time()
    write_png(png, img, w, h)
    if log is not None:
        log.extend(info)
    return {"ok": True, "load_s": round(t1 - t0, 3), "draw_s": round(t2 - t1, 3), "png_s": round(time.time() - t2, 3),
            "stats": {k: round(v, 3) for k, v in engine.stats.items()}}


# --------------------------------------------------------------------------------------------------------------- #
# the server: the engine in a process of its own (a driver that fails takes only that process down)
# --------------------------------------------------------------------------------------------------------------- #
class Server:
    """A child process holding an :class:`Engine`: ``picture`` sends it a scene board and a camera, one JSON line
    each way. Thread-safe (one request at a time). :class:`ServerError` when the process cannot start, fails or is
    gone: the caller draws with the pure-Python renderer instead."""

    def __init__(self, python: Optional[str] = None, timeout: float = 30.0, log: Optional[List[str]] = None,
                 share: Optional[str] = None):
        import subprocess
        import threading
        from .launch import child_env, module_cmd
        if python is None:
            from .video import find_python
            python = find_python()
        self.log = log if log is not None else []
        self.lock = threading.Lock()
        kw: Dict[str, Any] = {}
        if os.name == "nt":
            kw["creationflags"] = 0x08000000                    # CREATE_NO_WINDOW
        err = _driver_log()
        env = child_env()
        if share:                                               # the pool's packed models (see share_pack)
            env["PCBTESTKIT_GL_SHARE"] = share
        try:
            self.proc = subprocess.Popen(module_cmd(python, "glrender", ["--serve"]), stdin=subprocess.PIPE,
                                         stdout=subprocess.PIPE, stderr=err or subprocess.DEVNULL, env=env,
                                         **kw)
        finally:
            if err:
                err.close()
        hello = self._read(timeout)
        if not hello.get("ok"):
            self.close()
            raise ServerError(str(hello.get("error") or "the GPU renderer did not start"))
        self.info: Dict[str, Any] = hello.get("info") or {}

    def _read(self, timeout: float) -> Dict[str, Any]:
        import threading
        box: List[bytes] = []
        t = threading.Thread(target=lambda: box.append(self.proc.stdout.readline()), daemon=True)
        t.start()
        t.join(timeout)
        if not box or not box[0]:
            self.close()
            raise ServerError("the GPU renderer stopped answering" if t.is_alive() else "the GPU renderer stopped")
        try:
            return json.loads(box[0].decode("utf-8"))
        except ValueError:
            raise ServerError("the GPU renderer said something unexpected: %r" % box[0][:200])

    def picture(self, timeout: float = 600.0, **req: Any) -> Dict[str, Any]:
        with self.lock:
            if self.proc is None or self.proc.poll() is not None:
                raise ServerError("the GPU renderer is not running")
            try:
                self.proc.stdin.write((json.dumps(req) + "\n").encode("utf-8"))
                self.proc.stdin.flush()
            except OSError as e:
                self.close()
                raise ServerError("the GPU renderer is gone (%s)" % e)
            ans = self._read(timeout)
        self.log.extend(ans.get("log") or [])
        return ans

    def close(self) -> None:
        p, self.proc = getattr(self, "proc", None), None
        if p is None:
            return
        try:
            p.stdin.close()
            p.wait(5)
            p.stdout.close()
        except Exception:  # noqa: BLE001 - it is going anyway
            try:
                p.kill()
            except OSError:
                pass


class ServerError(RuntimeError):
    pass


def log_path() -> str:
    """What the GPU renderer's processes and their driver say (``~/.pcbtestkit/gpu-renderer.log``): the place to
    look when the GPU renderer does not start."""
    from .settings import home
    return os.path.join(home(), "gpu-renderer.log")


def _driver_log() -> Any:
    try:
        p = log_path()
        os.makedirs(os.path.dirname(p), exist_ok=True)
        if os.path.exists(p) and os.path.getsize(p) > 1000000:
            os.remove(p)
        fh = open(p, "ab")
        fh.write(("--- %s: a GPU renderer starts\n" % time.strftime("%Y-%m-%d %H:%M:%S")).encode("ascii"))
        fh.flush()
        return fh
    except OSError:
        return None


def serve(inp: Any = None, out: Any = None) -> int:
    """The server's loop: one JSON request a line on stdin (:func:`picture`'s arguments), one answer a line."""
    # pythonw (Windows) may give no sys.stdin / stdout / stderr objects: the pipes' descriptors are used as they are
    if inp is None:
        inp = sys.stdin.buffer if sys.stdin is not None else os.fdopen(0, "rb")
    if sys.stderr is None:
        try:
            sys.stderr = open(2, "w", encoding="utf-8", errors="replace", closefd=False)
        except OSError:
            sys.stderr = open(os.devnull, "w")
    if out is None:
        # the answers get stdout to themselves: what a driver prints goes to stderr
        if sys.stdout is not None:
            sys.stdout.flush()
        out = os.fdopen(os.dup(1), "wb")
        os.dup2(2, 1)

    def say(d: Dict[str, Any]) -> None:
        out.write((json.dumps(d) + "\n").encode("utf-8"))
        out.flush()
    try:
        engine = Engine()
    except Exception as e:  # noqa: BLE001 - told to the parent, which draws without the GPU
        sys.stderr.write("no GPU renderer: %r\n" % e)
        say({"ok": False, "error": str(e) or repr(e)})
        return 1
    sys.stderr.write("GPU renderer: %s\n" % json.dumps(engine.gl.info))
    sys.stderr.flush()
    say({"ok": True, "info": dict(engine.gl.info, software=bool(getattr(engine.gl, "software", False)))})
    for line in inp:
        if not line.strip():
            continue
        try:
            req = json.loads(line.decode("utf-8"))
            log: List[str] = []
            ans = picture(engine, req.pop("board"), req.pop("png"), int(req.pop("w")), int(req.pop("h")), log=log,
                          **req)
            ans["log"] = log
        except Exception as e:  # noqa: BLE001 - one picture that fails is told; the server goes on
            ans = {"ok": False, "error": "%s: %s" % (type(e).__name__, e)}
        say(ans)
    engine.close()
    return 0


_AVAILABLE: Optional[Dict[str, Any]] = None


def software_ok() -> bool:
    """A software OpenGL (Mesa's llvmpipe, say) is slower than the processor renderer, so it is not used, unless
    PCBTESTKIT_GPU_SOFTWARE=1 (the tests and CI on machines without a GPU: the same code, the same calls)."""
    return os.environ.get("PCBTESTKIT_GPU_SOFTWARE", "") not in ("", "0")


def available() -> bool:
    """Does the GPU engine draw on this computer (a hardware OpenGL 3.3)? Probed once per process."""
    global _AVAILABLE
    if os.environ.get("PCBTESTKIT_NO_GPU"):
        return False
    if _AVAILABLE is None:
        _AVAILABLE = probe()
    return bool(_AVAILABLE.get("ok") and (software_ok() or not _AVAILABLE.get("software")))


def probe() -> Dict[str, Any]:
    """Can this computer draw with the GPU renderer? ``{"ok", "renderer", "version", "software"}`` or the reason."""
    try:
        s = Server(timeout=60.0)
    except (ServerError, OSError) as e:
        return {"ok": False, "error": str(e)}
    info = dict(s.info)
    s.close()
    return {"ok": True, "renderer": info.get("renderer"), "version": info.get("version"),
            "software": bool(info.get("software"))}


if __name__ == "__main__":
    if "--serve" in sys.argv[1:]:
        sys.exit(serve())
    print(json.dumps(probe(), indent=1))
