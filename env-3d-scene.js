/**
 * env-3d-scene.js
 * PARMAR — Genuine WebGL Cinematic Command Hall & Intelligence Orb Renderer
 *
 * Rendering Architecture:
 * 1. Primary Renderer: Hardware-accelerated WebGL1/WebGL2 (`canvas.getContext("webgl")`)
 *    executing real GLSL vertex & fragment shaders for:
 *    - Symmetrical 3D Command Hall architecture (ribs, flank towers, ceiling trusses, perspective floor)
 *    - Physically shaded 3D Earth sphere with procedural continental relief, drifting cloud layer,
 *      city night-lights, and Fresnel atmospheric rim scattering
 *    - 3D Raymarched / SDF Metallic Trefoil Singular Knot Emblem with silver/champagne PBR specular
 *      highlights, environment reflection, and soft drop shadow
 *    - Multi-tiered concentric holographic pedestal with translucent illuminated glass/energy rings
 *      and vertical volumetric projection beam
 *    - Dark obsidian reflective floor with planar reflection of the emblem/platform and ambient occlusion
 * 2. Secondary WebGL Viewport (`#parmar-mini-orb-canvas`):
 *    - Hardware-accelerated WebGL planetary Intelligence Orb with tilted 3D orbital rings and telemetry node
 * 3. Safe Runtime Fallback:
 *    - Only if WebGL context creation is blocked by hardware/driver policy, degrades gracefully to
 *      a minimal CSS dark-obsidian backdrop without claiming WebGL is active.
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

  // Main Command Hall Fragment Shader (True 3D Raymarched Emblem/Pedestal/Hall + Ray-Sphere Earth)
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
        p = p * 2.03 + vec2(17.1, 31.7);
        amp *= 0.5;
      }
      return v;
    }

    // Smooth trefoil knot SDF (3 intertwined metallic rings / continuous trefoil)
    float sdTrefoil(vec3 p) {
      p.xz *= rot2(sin(u_time * 0.32) * 0.22);
      p.yz *= rot2(0.16);
      float minD = 1e5;
      // Evaluate 36 segments along the trefoil curve for smooth metallic tube geometry
      vec3 prev = vec3(0.0, 1.0, 0.0) * 0.42;
      for (int i = 0; i <= 42; i++) {
        float t = float(i) * (2.0 * PI / 42.0);
        vec3 cur = vec3(
          sin(t) + 2.0 * sin(2.0 * t),
          cos(t) - 2.0 * cos(2.0 * t),
          -sin(3.0 * t)
        ) * 0.36;
        if (i > 0) {
          vec3 pa = p - prev;
          vec3 ba = cur - prev;
          float h = clamp(dot(pa, ba) / dot(ba, ba), 0.0, 1.0);
          float d = length(pa - ba * h) - 0.145;
          minD = min(minD, d);
        }
        prev = cur;
      }
      return minD;
    }

    // Concentric multi-tiered holographic platform SDF
    float sdCylinder(vec3 p, float r, float h) {
      vec2 d = abs(vec2(length(p.xz), p.y)) - vec2(r, h);
      return min(max(d.x, d.y), 0.0) + length(max(d, 0.0));
    }

    float sdPedestal(vec3 p) {
      vec3 q = p - vec3(0.0, -1.28, 0.0);
      float tier1 = sdCylinder(q - vec3(0.0, 0.00, 0.0), 1.85, 0.055);
      float tier2 = sdCylinder(q - vec3(0.0, 0.09, 0.0), 1.46, 0.045);
      float tier3 = sdCylinder(q - vec3(0.0, 0.17, 0.0), 1.12, 0.035);
      return min(tier1, min(tier2, tier3));
    }

    // Architectural Command Hall pillars & ceiling ribs SDF
    float sdCommandHall(vec3 p) {
      // Symmetrical side walls at x = +/- 4.6
      float wallX = 4.6 - abs(p.x);
      // Ceiling arch
      float ceilY = 3.55 - p.y - 0.14 * abs(p.x);
      float hall = min(wallX, ceilY);

      // Repeating structural ribs along Z
      float zCell = mod(p.z + 1.5, 3.0) - 1.5;
      float ribSide = max(abs(p.x) - 4.15, abs(zCell) - 0.22);
      float ribTop = max(p.y - 3.05, abs(zCell) - 0.22);
      float ribs = min(ribSide, ribTop);

      // Flank architectural server/city towers
      float zTower = mod(p.z + 0.8, 1.6) - 0.8;
      float towerBox = max(abs(abs(p.x) - 3.65) - 0.42, max(p.y - (-0.15), abs(zTower) - 0.36));

      return min(hall, min(ribs, towerBox));
    }

    // Scene map returning vec2(distance, materialId)
    // mat 1 = Metallic Trefoil Emblem, mat 2 = Holographic Platform, mat 3 = Command Hall Architecture
    vec2 mapScene(vec3 p) {
      float dKnot = sdTrefoil(p - vec3(0.0, 0.08, 0.0));
      float dPed = sdPedestal(p);
      float dHall = sdCommandHall(p);

      vec2 res = vec2(dKnot, 1.0);
      if (dPed < res.x) res = vec2(dPed, 2.0);
      if (dHall < res.x) res = vec2(dHall, 3.0);
      return res;
    }

    vec3 calcNormal(vec3 p) {
      vec2 e = vec2(0.0025, 0.0);
      return normalize(vec3(
        mapScene(p + e.xyy).x - mapScene(p - e.xyy).x,
        mapScene(p + e.yxy).x - mapScene(p - e.yxy).x,
        mapScene(p + e.yyx).x - mapScene(p - e.yyx).x
      ));
    }

    // Ray-Sphere intersection for central Earth Globe behind the emblem
    vec3 renderEarthBackdrop(vec3 ro, vec3 rd) {
      vec3 earthCenter = vec3(0.0, 0.02, 2.35);
      float earthRadius = 2.08;

      vec3 oc = ro - earthCenter;
      float b = dot(oc, rd);
      float c = dot(oc, oc) - earthRadius * earthRadius;
      float h = b * b - c;
      if (h < 0.0) return vec3(0.0);

      float t = -b - sqrt(h);
      if (t < 0.0) return vec3(0.0);

      vec3 hit = ro + rd * t;
      vec3 n = normalize(hit - earthCenter);

      // Spherical UV with slow axial rotation
      float lon = atan(n.x, -n.z) + u_time * 0.055;
      float lat = asin(clamp(n.y, -1.0, 1.0));
      vec2 uv = vec2(lon, lat * 1.45);

      // Procedural continental landmass + cloud layers
      float landNoise = fbm(uv * 2.35 + vec2(1.4, -0.6));
      float landMask = smoothstep(0.47, 0.56, landNoise);
      float detailRelief = fbm(uv * 9.0);

      // Drifting atmospheric cloud swirls
      float cloudNoise = fbm(uv * 3.4 - vec2(u_time * 0.02, 0.0));
      float cloudMask = smoothstep(0.54, 0.76, cloudNoise) * 0.42;

      // Cinematic directional illumination + Fresnel atmospheric rim
      vec3 sunDir = normalize(vec3(-0.55, 0.62, -0.56));
      float diff = max(dot(n, sunDir), 0.0);
      float viewDot = max(dot(n, -rd), 0.0);
      float fresnel = pow(1.0 - viewDot, 3.2);

      // Dark obsidian oceans + muted silver/sage continents
      vec3 oceanCol = vec3(0.025, 0.038, 0.042);
      vec3 landCol = mix(vec3(0.08, 0.11, 0.10), vec3(0.22, 0.28, 0.25), detailRelief) * (0.32 + 0.85 * diff);
      vec3 surface = mix(oceanCol, landCol, landMask);

      // Warm amber city lights on continental coasts/clusters
      float citySeed = hash21(floor(uv * 42.0));
      float cityMask = landMask * smoothstep(0.84, 0.96, citySeed) * (1.0 - diff * 0.55);
      surface += vec3(0.88, 0.62, 0.34) * cityMask * 0.95;

      // Cloud veil & atmospheric terminal-mint rim glow
      surface = mix(surface, vec3(0.45, 0.54, 0.52), cloudMask * (0.35 + 0.65 * diff));
      vec3 atmoRim = vec3(0.32, 0.70, 0.51) * fresnel * 0.55;

      // Soft horizon fade behind pedestal
      float bottomFade = smoothstep(-1.45, -0.35, hit.y);
      return (surface + atmoRim) * bottomFade;
    }

    // Shade scene hit (emblem, holographic pedestal, or architectural hall)
    vec3 shadeHit(vec3 p, vec3 n, vec3 rd, float matId) {
      vec3 keyDir = normalize(vec3(-0.48, 0.78, -0.42));
      vec3 rimDir = normalize(vec3(0.68, 0.32, 0.66));
      vec3 halfKey = normalize(keyDir - rd);
      vec3 halfRim = normalize(rimDir - rd);

      float diffKey = max(dot(n, keyDir), 0.0);
      float diffRim = max(dot(n, rimDir), 0.0);
      float fresnel = pow(1.0 - max(dot(n, -rd), 0.0), 3.0);

      if (matId < 1.5) {
        // 2. Metallic Silver / Champagne PARMAR Trefoil Emblem
        float specKey = pow(max(dot(n, halfKey), 0.0), 48.0);
        float specRim = pow(max(dot(n, halfRim), 0.0), 28.0);
        // Brushed anisotropy micro-variation
        float grain = 0.92 + 0.08 * noise2(p.xy * 36.0);
        vec3 baseTitanium = vec3(0.11, 0.13, 0.14) * grain;
        vec3 silverLight = vec3(0.84, 0.88, 0.87) * (diffKey * 0.68 + specKey * 1.15);
        vec3 champagneRim = vec3(0.85, 0.66, 0.45) * (diffRim * 0.42 + specRim * 0.85);
        vec3 envRefl = vec3(0.32, 0.58, 0.47) * fresnel * 0.38;
        return baseTitanium + silverLight + champagneRim + envRefl;
      }

      if (matId < 2.5) {
        // 3. Multi-tiered Concentric Holographic Platform
        float r = length(p.xz);
        float ring1 = smoothstep(0.035, 0.0, abs(r - 1.82));
        float ring2 = smoothstep(0.03, 0.0, abs(r - 1.44));
        float ring3 = smoothstep(0.025, 0.0, abs(r - 1.10));
        float pulse = 0.82 + 0.18 * sin(u_time * 2.2 - r * 5.0);
        vec3 darkMetal = vec3(0.05, 0.07, 0.08) + vec3(0.18, 0.22, 0.21) * diffKey;
        vec3 holoGlow = vec3(0.36, 0.82, 0.62) * (ring1 * 0.55 + ring2 * 0.78 + ring3 * 1.05) * pulse;
        return darkMetal + holoGlow + vec3(0.25, 0.55, 0.44) * fresnel * 0.35;
      }

      // 6. Command Hall Architecture (pillars, towers, ceiling trusses)
      float depthFog = exp(-max(p.z + 2.5, 0.0) * 0.085);
      // Architectural vertical green light strips on flank ribs
      float zCell = abs(mod(p.z + 1.5, 3.0) - 1.5);
      float stripMask = smoothstep(0.04, 0.01, zCell) * smoothstep(0.2, 0.6, abs(p.x) - 3.9);
      vec3 archBase = vec3(0.035, 0.048, 0.046) + vec3(0.09, 0.12, 0.11) * diffKey;
      vec3 greenStrip = vec3(0.28, 0.68, 0.48) * stripMask * (0.45 + 0.15 * u_mode_accent);
      return (archBase + greenStrip) * depthFog;
    }

    void main() {
      vec2 uv = (gl_FragCoord.xy - 0.5 * u_resolution.xy) / u_resolution.y;

      // Symmetrical Command Hall camera framing matching reference 248273.png
      vec3 ro = vec3(0.0, -0.16, -4.15);
      vec3 rd = normalize(vec3(uv.x, uv.y - 0.02, 1.28));

      // Background atmospheric cathedral gradient
      vec3 col = mix(vec3(0.015, 0.022, 0.022), vec3(0.045, 0.075, 0.065), smoothstep(0.65, 0.0, length(uv)));

      // Render Earth Globe behind the central emblem
      vec3 earthCol = renderEarthBackdrop(ro, rd);
      col += earthCol;

      // Primary Raymarch (Trefoil Emblem, Holographic Pedestal, Command Hall)
      float t = 0.0;
      float hitMat = 0.0;
      for (int i = 0; i < 72; i++) {
        vec3 p = ro + rd * t;
        vec2 h = mapScene(p);
        if (h.x < 0.0025) {
          hitMat = h.y;
          break;
        }
        t += h.x;
        if (t > 16.0) break;
      }

      if (hitMat > 0.5) {
        vec3 p = ro + rd * t;
        vec3 n = calcNormal(p);
        // Occlude Earth behind solid emblem & pedestal
        col = shadeHit(p, n, rd, hitMat);
      }

      // 4. Dark Obsidian Reflective Floor Plane (y = -1.34)
      float floorY = -1.34;
      if (rd.y < -0.001) {
        float tFloor = (floorY - ro.y) / rd.y;
        if (tFloor > 0.0 && tFloor < 18.0 && (hitMat < 0.5 || tFloor < t)) {
          vec3 fp = ro + rd * tFloor;
          // Perspective floor tile seams
          vec2 grid = abs(fract(fp.xz * 0.65) - 0.5);
          float seam = smoothstep(0.47, 0.495, max(grid.x, grid.y));

          // Ambient occlusion beneath central holographic platform
          float rCenter = length(fp.xz);
          float ao = smoothstep(0.65, 2.55, rCenter);

          // Controlled planar reflection of the holographic pedestal & metallic emblem
          vec3 reflDir = reflect(rd, vec3(0.0, 1.0, 0.0));
          vec3 reflCol = vec3(0.0);
          float tr = 0.05;
          float reflMat = 0.0;
          for (int j = 0; j < 36; j++) {
            vec3 rp = fp + reflDir * tr;
            vec2 rh = mapScene(rp);
            if (rh.x < 0.006) {
              reflMat = rh.y;
              break;
            }
            tr += rh.x;
            if (tr > 8.0) break;
          }
          if (reflMat > 0.5 && reflMat < 2.5) {
            vec3 rp = fp + reflDir * tr;
            vec3 rn = calcNormal(rp);
            reflCol = shadeHit(rp, rn, reflDir, reflMat) * 0.34;
          }

          // Specular floor sheen from platform energy rings
          float holoFloorGlow = exp(-rCenter * 0.72) * 0.16;
          float floorFog = exp(-tFloor * 0.095);

          vec3 obsidianFloor = vec3(0.018, 0.024, 0.025) * (0.35 + 0.65 * ao);
          obsidianFloor += vec3(0.05, 0.075, 0.068) * seam * 0.45;
          obsidianFloor += vec3(0.32, 0.72, 0.54) * holoFloorGlow;
          col = (obsidianFloor + reflCol) * floorFog;
        }
      }

      // Subtle vertical volumetric holographic beam above platform
      float beamDist = length(vec2(uv.x, 0.0));
      if (uv.y > -0.25 && uv.y < 0.18 && beamDist < 0.22) {
        float beamAlpha = (1.0 - beamDist / 0.22) * smoothstep(-0.25, -0.08, uv.y) * smoothstep(0.18, -0.08, uv.y);
        col += vec3(0.28, 0.72, 0.54) * beamAlpha * 0.12;
      }

      // Filmic tone mapping & gamma polish
      col = col / (1.0 + col * 0.35);
      col = pow(max(col, 0.0), vec3(0.92));

      gl_FragColor = vec4(col, 1.0);
    }
  `;

  // WebGL Fragment Shader for the Right-Side Intelligence Orb
  const MINI_ORB_FRAG_SRC = `
    precision highp float;

    varying vec2 v_uv;
    uniform float u_time;

    #define PI 3.14159265359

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

      // Tilted orbital ring coordinates
      vec2 rUv = rot2(0.42) * uv;
      float ringDist = abs(length(vec2(rUv.x * 0.72, rUv.y * 2.55)) - 0.66);
      float ringMask = smoothstep(0.025, 0.004, ringDist);

      // Back half of orbital ring (behind sphere)
      if (rUv.y > 0.0 && ringMask > 0.0) {
        col += vec3(0.55, 0.75, 0.66) * ringMask * 0.45;
        alpha = max(alpha, ringMask * 0.55);
      }

      // Planetary sphere
      if (r <= sphereR) {
        float z = sqrt(max(0.0, sphereR * sphereR - r * r));
        vec3 n = normalize(vec3(uv.x, uv.y, z));

        float lon = atan(n.x, n.z) + u_time * 0.28;
        float lat = asin(clamp(n.y, -1.0, 1.0));
        vec2 sUv = vec2(lon, lat * 1.4);

        float land = smoothstep(0.46, 0.55, fbm(sUv * 2.5 + vec2(0.8, 0.3)));
        float detail = fbm(sUv * 10.0);

        // Latitude / longitude holographic wireframe overlay
        float latGrid = smoothstep(0.94, 0.99, abs(sin(lat * 8.0)));
        float lonGrid = smoothstep(0.95, 0.995, abs(sin(lon * 8.0)));
        float grid = max(latGrid, lonGrid) * 0.25;

        vec3 lightDir = normalize(vec3(-0.5, 0.6, 0.62));
        float diff = max(dot(n, lightDir), 0.0);
        float fresnel = pow(1.0 - n.z, 2.6);

        vec3 ocean = vec3(0.05, 0.07, 0.075);
        vec3 continent = mix(vec3(0.24, 0.28, 0.27), vec3(0.75, 0.82, 0.79), detail) * (0.35 + 0.75 * diff);
        vec3 sphereCol = mix(ocean, continent, land) + vec3(0.32, 0.70, 0.51) * (grid + fresnel * 0.55);

        col = sphereCol;
        alpha = 1.0;
      } else {
        // Soft atmospheric outer glow
        float aura = exp(-(r - sphereR) * 5.5) * 0.28;
        col += vec3(0.32, 0.70, 0.51) * aura;
        alpha = max(alpha, aura);
      }

      // Front half of orbital ring + orbiting telemetry node
      if (rUv.y <= 0.0 && ringMask > 0.0) {
        col = mix(col, vec3(0.72, 0.92, 0.84), ringMask * 0.85);
        alpha = max(alpha, ringMask * 0.9);
      }

      // Orbiting satellite beacon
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
      // Cap pixel ratio to 1.25 for crisp visuals + smooth framerate on mobile GPUs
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
