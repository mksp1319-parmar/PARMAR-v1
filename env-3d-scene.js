/**
 * env-3d-scene.js
 * PARMAR — Round 8 WebGL Cinematic Command Hall & Intelligence Orb Renderer
 *
 * Targets visual parity with approved reference 248273.png:
 * - Deep symmetrical architectural Command Hall with perspective ribs, trusses, flank towers & light strips
 * - Large Earth globe behind the central metallic PARMAR trefoil emblem with city lights & Fresnel rim
 * - High-contrast chrome/titanium & warm champagne trefoil knot centerpiece
 * - Multi-tiered illuminated concentric holographic platform + vertical energy cylinder
 * - Dark obsidian reflective floor with planar emblem/pedestal reflections & ambient occlusion
 * - Upper-right WebGL Intelligence Orb with continental relief & tilted orbital rings
 */
(function () {
  "use strict";

  const reducedMotion = Boolean(
    window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches
  );

  const VERTEX_SHADER_SRC = `
    attribute vec2 a_pos;
    varying vec2 v_uv;
    void main() {
      v_uv = a_pos * 0.5 + 0.5;
      gl_Position = vec4(a_pos, 0.0, 1.0);
    }
  `;

  const MAIN_HALL_FRAG_SRC = `
    precision highp float;

    varying vec2 v_uv;
    uniform vec2 u_resolution;
    uniform float u_time;
    uniform float u_mode_accent;

    #define PI 3.14159265359

    mat2 rot2(float a) {
      float c = cos(a), s = sin(a);
      return mat2(c, -s, s, c);
    }

    float hash21(vec2 p) {
      p = fract(p * vec2(123.34, 456.21));
      p += dot(p, p + 45.32);
      return fract(p.x * p.y);
    }

    float noise2(vec2 p) {
      vec2 i = floor(p);
      vec2 f = fract(p);
      f = f * f * (3.0 - 2.0 * f);
      float a = hash21(i);
      float b = hash21(i + vec2(1.0, 0.0));
      float c = hash21(i + vec2(0.0, 1.0));
      float d = hash21(i + vec2(1.0, 1.0));
      return mix(mix(a, b, f.x), mix(c, d, f.x), f.y);
    }

    float fbm(vec2 p) {
      float v = 0.0;
      float amp = 0.5;
      for (int i = 0; i < 5; i++) {
        v += amp * noise2(p);
        p = p * 2.04 + vec2(17.1, 31.7);
        amp *= 0.5;
      }
      return v;
    }

    // Refined metallic PARMAR trefoil knot SDF (tighter proportion, thicker sculpted bands)
    float sdTrefoil(vec3 p) {
      p.xz *= rot2(sin(u_time * 0.28) * 0.18);
      p.yz *= rot2(0.14);
      float minD = 1e5;
      vec3 prev = vec3(0.0, 1.0, 0.0) * 0.34;
      for (int i = 0; i <= 48; i++) {
        float t = float(i) * (2.0 * PI / 48.0);
        vec3 cur = vec3(
          sin(t) + 2.0 * sin(2.0 * t),
          cos(t) - 2.0 * cos(2.0 * t),
          -sin(3.0 * t)
        ) * 0.31;
        if (i > 0) {
          vec3 pa = p - prev;
          vec3 ba = cur - prev;
          float h = clamp(dot(pa, ba) / dot(ba, ba), 0.0, 1.0);
          float d = length(pa - ba * h) - 0.135;
          minD = min(minD, d);
        }
        prev = cur;
      }
      return minD;
    }

    float sdCylinder(vec3 p, float r, float h) {
      vec2 d = abs(vec2(length(p.xz), p.y)) - vec2(r, h);
      return min(max(d.x, d.y), 0.0) + length(max(d, 0.0));
    }

    // Multi-tiered circular holographic platform matching 248273.png
    float sdPedestal(vec3 p) {
      vec3 q = p - vec3(0.0, -1.24, 0.0);
      float basePlinth = sdCylinder(q - vec3(0.0, -0.05, 0.0), 2.15, 0.045);
      float tier1 = sdCylinder(q - vec3(0.0, 0.02, 0.0), 1.80, 0.050);
      float tier2 = sdCylinder(q - vec3(0.0, 0.10, 0.0), 1.42, 0.042);
      float tier3 = sdCylinder(q - vec3(0.0, 0.17, 0.0), 1.08, 0.032);
      return min(basePlinth, min(tier1, min(tier2, tier3)));
    }

    // Symmetrical Command Hall architecture: angled cathedral ribs, ceiling trusses & flank towers
    float sdCommandHall(vec3 p) {
      float wallX = 4.55 - abs(p.x);
      float ceilY = 3.45 - p.y - 0.16 * abs(p.x);
      float hall = min(wallX, ceilY);

      // Repeating heavy structural ribs along Z
      float zCell = mod(p.z + 1.4, 2.8) - 1.4;
      float ribSide = max(abs(p.x) - 4.02, abs(zCell) - 0.24);
      float ribTop = max(p.y - 2.95, abs(zCell) - 0.24);
      float ribs = min(ribSide, ribTop);

      // Stepped architectural flank towers
      float zTower = mod(p.z + 0.75, 1.5) - 0.75;
      float towerOuter = max(abs(abs(p.x) - 3.55) - 0.44, max(p.y - 0.25, abs(zTower) - 0.34));
      float towerInner = max(abs(abs(p.x) - 2.95) - 0.26, max(p.y - (-0.42), abs(zTower + 0.35) - 0.24));

      return min(hall, min(ribs, min(towerOuter, towerInner)));
    }

    vec2 mapScene(vec3 p) {
      float dKnot = sdTrefoil(p - vec3(0.0, 0.12, 0.0));
      float dPed = sdPedestal(p);
      float dHall = sdCommandHall(p);

      vec2 res = vec2(dKnot, 1.0);
      if (dPed < res.x) res = vec2(dPed, 2.0);
      if (dHall < res.x) res = vec2(dHall, 3.0);
      return res;
    }

    vec3 calcNormal(vec3 p) {
      vec2 e = vec2(0.0022, 0.0);
      return normalize(vec3(
        mapScene(p + e.xyy).x - mapScene(p - e.xyy).x,
        mapScene(p + e.yxy).x - mapScene(p - e.yxy).x,
        mapScene(p + e.yyx).x - mapScene(p - e.yyx).x
      ));
    }

    // Large Earth globe behind the metallic PARMAR emblem
    vec3 renderEarthBackdrop(vec3 ro, vec3 rd) {
      vec3 earthCenter = vec3(0.0, -0.04, 2.25);
      float earthRadius = 2.22;

      vec3 oc = ro - earthCenter;
      float b = dot(oc, rd);
      float c = dot(oc, oc) - earthRadius * earthRadius;
      float h = b * b - c;
      if (h < 0.0) return vec3(0.0);

      float t = -b - sqrt(h);
      if (t < 0.0) return vec3(0.0);

      vec3 hit = ro + rd * t;
      vec3 n = normalize(hit - earthCenter);

      float lon = atan(n.x, -n.z) + u_time * 0.045;
      float lat = asin(clamp(n.y, -1.0, 1.0));
      vec2 uv = vec2(lon, lat * 1.48);

      float landNoise = fbm(uv * 2.4 + vec2(1.5, -0.5));
      float landMask = smoothstep(0.46, 0.56, landNoise);
      float detailRelief = fbm(uv * 9.5);

      float cloudNoise = fbm(uv * 3.5 - vec2(u_time * 0.018, 0.0));
      float cloudMask = smoothstep(0.52, 0.76, cloudNoise) * 0.45;

      vec3 sunDir = normalize(vec3(-0.52, 0.65, -0.55));
      float diff = max(dot(n, sunDir), 0.0);
      float viewDot = max(dot(n, -rd), 0.0);
      float fresnel = pow(1.0 - viewDot, 3.0);

      vec3 oceanCol = vec3(0.02, 0.032, 0.036);
      vec3 landCol = mix(vec3(0.09, 0.12, 0.11), vec3(0.26, 0.32, 0.29), detailRelief) * (0.34 + 0.88 * diff);
      vec3 surface = mix(oceanCol, landCol, landMask);

      // Warm amber city-light clusters across illuminated/twilight continents
      float citySeed = hash21(floor(uv * 46.0));
      float cityMask = landMask * smoothstep(0.81, 0.95, citySeed) * (1.0 - diff * 0.48);
      surface += vec3(0.95, 0.68, 0.36) * cityMask * 1.15;

      surface = mix(surface, vec3(0.48, 0.58, 0.55), cloudMask * (0.35 + 0.65 * diff));
      vec3 atmoRim = vec3(0.36, 0.76, 0.56) * fresnel * 0.68;

      float bottomFade = smoothstep(-1.42, -0.30, hit.y);
      return (surface + atmoRim) * bottomFade;
    }

    vec3 shadeHit(vec3 p, vec3 n, vec3 rd, float matId) {
      vec3 keyDir = normalize(vec3(-0.46, 0.80, -0.38));
      vec3 rimDir = normalize(vec3(0.66, 0.34, 0.67));
      vec3 halfKey = normalize(keyDir - rd);
      vec3 halfRim = normalize(rimDir - rd);

      float diffKey = max(dot(n, keyDir), 0.0);
      float diffRim = max(dot(n, rimDir), 0.0);
      float fresnel = pow(1.0 - max(dot(n, -rd), 0.0), 2.8);

      if (matId < 1.5) {
        // High-contrast Chrome / Titanium & Warm Champagne PARMAR Trefoil Emblem
        float specKey = pow(max(dot(n, halfKey), 0.0), 64.0);
        float specRim = pow(max(dot(n, halfRim), 0.0), 32.0);
        // Synthetic environment reflection band for crisp metallic chrome sheen
        vec3 refl = reflect(rd, n);
        float horizonBand = smoothstep(0.18, 0.0, abs(refl.y + 0.12));
        float grain = 0.93 + 0.07 * noise2(p.xy * 40.0);

        vec3 darkChrome = vec3(0.08, 0.10, 0.11) * grain;
        vec3 silverSpec = vec3(0.92, 0.95, 0.94) * (diffKey * 0.72 + specKey * 1.45 + horizonBand * 0.35);
        vec3 champagneAccent = vec3(0.90, 0.68, 0.44) * (diffRim * 0.48 + specRim * 1.05);
        vec3 mintRim = vec3(0.34, 0.66, 0.52) * fresnel * 0.42;
        return darkChrome + silverSpec + champagneAccent + mintRim;
      }

      if (matId < 2.5) {
        // Illuminated Concentric Holographic Platform
        float r = length(p.xz);
        float ring0 = smoothstep(0.04, 0.0, abs(r - 2.12));
        float ring1 = smoothstep(0.032, 0.0, abs(r - 1.77));
        float ring2 = smoothstep(0.028, 0.0, abs(r - 1.39));
        float ring3 = smoothstep(0.024, 0.0, abs(r - 1.05));
        float pulse = 0.84 + 0.16 * sin(u_time * 2.2 - r * 5.2);
        vec3 darkMetal = vec3(0.045, 0.065, 0.072) + vec3(0.19, 0.23, 0.22) * diffKey;
        vec3 holoGlow = vec3(0.42, 0.88, 0.68) * (ring0 * 0.45 + ring1 * 0.72 + ring2 * 0.92 + ring3 * 1.25) * pulse;
        return darkMetal + holoGlow + vec3(0.28, 0.62, 0.48) * fresnel * 0.42;
      }

      // Command Hall Architecture (pillars, flank towers, ceiling trusses)
      float depthFog = exp(-max(p.z + 2.4, 0.0) * 0.082);
      float zCell = abs(mod(p.z + 1.4, 2.8) - 1.4);
      float stripMask = smoothstep(0.045, 0.01, zCell) * smoothstep(0.15, 0.55, abs(p.x) - 3.75);
      // Tower window micro-lights
      float winGrid = step(0.72, fract(p.y * 9.0)) * step(0.65, fract(p.z * 5.0)) * step(2.65, abs(p.x)) * step(p.y, 0.25);
      vec3 archBase = vec3(0.032, 0.044, 0.043) + vec3(0.095, 0.125, 0.115) * diffKey;
      vec3 greenStrip = vec3(0.32, 0.74, 0.52) * stripMask * (0.55 + 0.15 * u_mode_accent);
      vec3 towerLights = vec3(0.30, 0.66, 0.48) * winGrid * 0.22;
      return (archBase + greenStrip + towerLights) * depthFog;
    }

    void main() {
      vec2 uv = (gl_FragCoord.xy - 0.5 * u_resolution.xy) / u_resolution.y;

      vec3 ro = vec3(0.0, -0.14, -4.12);
      vec3 rd = normalize(vec3(uv.x, uv.y - 0.02, 1.28));

      vec3 col = mix(vec3(0.014, 0.020, 0.020), vec3(0.048, 0.082, 0.070), smoothstep(0.68, 0.0, length(uv)));

      vec3 earthCol = renderEarthBackdrop(ro, rd);
      col += earthCol;

      float t = 0.0;
      float hitMat = 0.0;
      for (int i = 0; i < 76; i++) {
        vec3 p = ro + rd * t;
        vec2 h = mapScene(p);
        if (h.x < 0.0024) {
          hitMat = h.y;
          break;
        }
        t += h.x;
        if (t > 16.0) break;
      }

      if (hitMat > 0.5) {
        vec3 p = ro + rd * t;
        vec3 n = calcNormal(p);
        col = shadeHit(p, n, rd, hitMat);
      }

      // Dark Obsidian Reflective Floor Plane (y = -1.32)
      float floorY = -1.32;
      if (rd.y < -0.001) {
        float tFloor = (floorY - ro.y) / rd.y;
        if (tFloor > 0.0 && tFloor < 18.0 && (hitMat < 0.5 || tFloor < t)) {
          vec3 fp = ro + rd * tFloor;
          vec2 grid = abs(fract(fp.xz * 0.62) - 0.5);
          float seam = smoothstep(0.472, 0.495, max(grid.x, grid.y));

          float rCenter = length(fp.xz);
          float ao = smoothstep(0.68, 2.65, rCenter);

          // Planar reflection of the holographic platform & metallic emblem
          vec3 reflDir = reflect(rd, vec3(0.0, 1.0, 0.0));
          vec3 reflCol = vec3(0.0);
          float tr = 0.05;
          float reflMat = 0.0;
          for (int j = 0; j < 40; j++) {
            vec3 rp = fp + reflDir * tr;
            vec2 rh = mapScene(rp);
            if (rh.x < 0.0055) {
              reflMat = rh.y;
              break;
            }
            tr += rh.x;
            if (tr > 8.5) break;
          }
          if (reflMat > 0.5 && reflMat < 2.5) {
            vec3 rp = fp + reflDir * tr;
            vec3 rn = calcNormal(rp);
            reflCol = shadeHit(rp, rn, reflDir, reflMat) * 0.42;
          }

          float holoFloorGlow = exp(-rCenter * 0.68) * 0.22;
          float floorFog = exp(-tFloor * 0.092);

          vec3 obsidianFloor = vec3(0.016, 0.022, 0.024) * (0.32 + 0.68 * ao);
          obsidianFloor += vec3(0.06, 0.088, 0.080) * seam * 0.52;
          obsidianFloor += vec3(0.36, 0.80, 0.60) * holoFloorGlow;
          col = (obsidianFloor + reflCol) * floorFog;
        }
      }

      // Holographic projection cylinder rising from platform around the emblem
      float beamDist = length(vec2(uv.x, 0.0));
      if (uv.y > -0.26 && uv.y < 0.16 && beamDist < 0.25) {
        float edgeRing = smoothstep(0.012, 0.0, abs(beamDist - 0.245));
        float beamAlpha = ((1.0 - beamDist / 0.25) * 0.14 + edgeRing * 0.22)
          * smoothstep(-0.26, -0.10, uv.y)
          * smoothstep(0.16, -0.06, uv.y);
        col += vec3(0.36, 0.82, 0.62) * beamAlpha;
      }

      col = col / (1.0 + col * 0.32);
      col = pow(max(col, 0.0), vec3(0.92));

      gl_FragColor = vec4(col, 1.0);
    }
  `;

  const MINI_ORB_FRAG_SRC = `
    precision highp float;

    varying vec2 v_uv;
    uniform float u_time;

    float hash21(vec2 p) {
      p = fract(p * vec2(127.1, 311.7));
      p += dot(p, p + 34.23);
      return fract(p.x * p.y);
    }

    float noise2(vec2 p) {
      vec2 i = floor(p);
      vec2 f = fract(p);
      f = f * f * (3.0 - 2.0 * f);
      return mix(
        mix(hash21(i), hash21(i + vec2(1.0, 0.0)), f.x),
        mix(hash21(i + vec2(0.0, 1.0)), hash21(i + vec2(1.0, 1.0)), f.x),
        f.y
      );
    }

    float fbm(vec2 p) {
      float v = 0.0;
      float a = 0.5;
      for (int i = 0; i < 4; i++) {
        v += a * noise2(p);
        p *= 2.05;
        a *= 0.5;
      }
      return v;
    }

    mat2 rot2(float a) {
      float c = cos(a), s = sin(a);
      return mat2(c, -s, s, c);
    }

    void main() {
      vec2 uv = (v_uv - 0.5) * 2.0;
      float r = length(uv);
      float sphereR = 0.62;

      vec3 col = vec3(0.0);
      float alpha = 0.0;

      vec2 rUv = rot2(0.42) * uv;
      float ringDist = abs(length(vec2(rUv.x * 0.72, rUv.y * 2.55)) - 0.66);
      float ringMask = smoothstep(0.025, 0.004, ringDist);

      if (rUv.y > 0.0 && ringMask > 0.0) {
        col += vec3(0.55, 0.75, 0.66) * ringMask * 0.45;
        alpha = max(alpha, ringMask * 0.55);
      }

      if (r <= sphereR) {
        float z = sqrt(max(0.0, sphereR * sphereR - r * r));
        vec3 n = normalize(vec3(uv.x, uv.y, z));

        float lon = atan(n.x, n.z) + u_time * 0.28;
        float lat = asin(clamp(n.y, -1.0, 1.0));
        vec2 sUv = vec2(lon, lat * 1.4);

        float land = smoothstep(0.46, 0.55, fbm(sUv * 2.5 + vec2(0.8, 0.3)));
        float detail = fbm(sUv * 10.0);

        float latGrid = smoothstep(0.94, 0.99, abs(sin(lat * 8.0)));
        float lonGrid = smoothstep(0.95, 0.995, abs(sin(lon * 8.0)));
        float grid = max(latGrid, lonGrid) * 0.25;

        vec3 lightDir = normalize(vec3(-0.5, 0.6, 0.62));
        float diff = max(dot(n, lightDir), 0.0);
        float fresnel = pow(1.0 - n.z, 2.6);

        vec3 ocean = vec3(0.05, 0.07, 0.075);
        vec3 continent = mix(vec3(0.24, 0.28, 0.27), vec3(0.78, 0.85, 0.82), detail) * (0.35 + 0.78 * diff);
        vec3 sphereCol = mix(ocean, continent, land) + vec3(0.32, 0.70, 0.51) * (grid + fresnel * 0.55);

        col = sphereCol;
        alpha = 1.0;
      } else {
        float aura = exp(-(r - sphereR) * 5.5) * 0.28;
        col += vec3(0.32, 0.70, 0.51) * aura;
        alpha = max(alpha, aura);
      }

      if (rUv.y <= 0.0 && ringMask > 0.0) {
        col = mix(col, vec3(0.75, 0.94, 0.86), ringMask * 0.88);
        alpha = max(alpha, ringMask * 0.92);
      }

      float orbitA = u_time * 0.9;
      vec2 nodePos = rot2(-0.42) * vec2(cos(orbitA) * 0.91, sin(orbitA) * 0.26);
      float nodeD = length(uv - nodePos);
      if (nodeD < 0.045) {
        float nodeGlow = smoothstep(0.045, 0.008, nodeD);
        col = mix(col, vec3(0.32, 0.85, 0.58), nodeGlow);
        alpha = max(alpha, nodeGlow);
      }

      gl_FragColor = vec4(col, clamp(alpha, 0.0, 1.0));
    }
  `;

  function compileShader(gl, type, source) {
    const shader = gl.createShader(type);
    if (!shader) return null;
    gl.shaderSource(shader, source);
    gl.compileShader(shader);
    if (!gl.getShaderParameter(shader, gl.COMPILE_STATUS)) {
      console.warn("[PARMAR WebGL] Shader compile warning:", gl.getShaderInfoLog(shader));
      gl.deleteShader(shader);
      return null;
    }
    return shader;
  }

  function createProgram(gl, vsSrc, fsSrc) {
    const vs = compileShader(gl, gl.VERTEX_SHADER, vsSrc);
    const fs = compileShader(gl, gl.FRAGMENT_SHADER, fsSrc);
    if (!vs || !fs) return null;

    const prog = gl.createProgram();
    if (!prog) return null;
    gl.attachShader(prog, vs);
    gl.attachShader(prog, fs);
    gl.linkProgram(prog);
    if (!gl.getProgramParameter(prog, gl.LINK_STATUS)) {
      console.warn("[PARMAR WebGL] Program link warning:", gl.getProgramInfoLog(prog));
      gl.deleteProgram(prog);
      return null;
    }
    return prog;
  }

  function setupFullscreenQuad(gl, prog) {
    const buf = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, buf);
    gl.bufferData(
      gl.ARRAY_BUFFER,
      new Float32Array([-1, -1, 1, -1, -1, 1, -1, 1, 1, -1, 1, 1]),
      gl.STATIC_DRAW
    );
    const posLoc = gl.getAttribLocation(prog, "a_pos");
    gl.enableVertexAttribArray(posLoc);
    gl.vertexAttribPointer(posLoc, 2, gl.FLOAT, false, 0, 0);
  }

  function initMainWebGLHall() {
    const canvas = document.getElementById("parmar-env-canvas");
    if (!canvas) return false;

    const gl = canvas.getContext("webgl", {
      alpha: false,
      antialias: false,
      powerPreference: "high-performance",
    });

    if (!gl) {
      document.body.classList.add("bo-webgl-unavailable");
      return false;
    }

    const prog = createProgram(gl, VERTEX_SHADER_SRC, MAIN_HALL_FRAG_SRC);
    if (!prog) {
      document.body.classList.add("bo-webgl-unavailable");
      return false;
    }

    gl.useProgram(prog);
    setupFullscreenQuad(gl, prog);

    const uResLoc = gl.getUniformLocation(prog, "u_resolution");
    const uTimeLoc = gl.getUniformLocation(prog, "u_time");
    const uModeLoc = gl.getUniformLocation(prog, "u_mode_accent");

    function resize() {
      const dpr = Math.min(window.devicePixelRatio || 1, 1.25);
      const w = Math.max(1, Math.floor(window.innerWidth * dpr));
      const h = Math.max(1, Math.floor(window.innerHeight * dpr));
      if (canvas.width !== w || canvas.height !== h) {
        canvas.width = w;
        canvas.height = h;
      }
      gl.viewport(0, 0, w, h);
      gl.uniform2f(uResLoc, w, h);
    }

    window.addEventListener("resize", resize);
    resize();

    const startTime = performance.now();

    function frame(now) {
      const elapsed = reducedMotion ? 0.0 : (now - startTime) * 0.001;
      const mode = document.body.getAttribute("data-mode") || "presence";
      const modeAccent = mode === "mission" ? 1.0 : mode === "exploration" ? 0.5 : 0.0;

      gl.uniform1f(uTimeLoc, elapsed);
      gl.uniform1f(uModeLoc, modeAccent);
      gl.drawArrays(gl.TRIANGLES, 0, 6);

      if (!reducedMotion) {
        requestAnimationFrame(frame);
      }
    }

    requestAnimationFrame(frame);
    return true;
  }

  function initMiniWebGLOrb() {
    const canvas = document.getElementById("parmar-mini-orb-canvas");
    if (!canvas) return false;

    const gl = canvas.getContext("webgl", {
      alpha: true,
      premultipliedAlpha: false,
      antialias: true,
    });
    if (!gl) return false;

    const prog = createProgram(gl, VERTEX_SHADER_SRC, MINI_ORB_FRAG_SRC);
    if (!prog) return false;

    gl.useProgram(prog);
    setupFullscreenQuad(gl, prog);
    gl.viewport(0, 0, canvas.width, canvas.height);

    const uTimeLoc = gl.getUniformLocation(prog, "u_time");
    const startTime = performance.now();

    function frame(now) {
      const elapsed = reducedMotion ? 0.0 : (now - startTime) * 0.001;
      gl.clearColor(0, 0, 0, 0);
      gl.clear(gl.COLOR_BUFFER_BIT);
      gl.uniform1f(uTimeLoc, elapsed);
      gl.drawArrays(gl.TRIANGLES, 0, 6);

      if (!reducedMotion) {
        requestAnimationFrame(frame);
      }
    }

    requestAnimationFrame(frame);
    return true;
  }

  document.addEventListener("DOMContentLoaded", () => {
    const hallReady = initMainWebGLHall();
    const orbReady = initMiniWebGLOrb();
    window.__PARMAR_WEBGL_ENV__ = {
      hallWebGLActive: hallReady,
      miniOrbWebGLActive: orbReady,
    };
  });
})();
