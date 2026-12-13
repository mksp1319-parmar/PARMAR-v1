/* PARMAR Home spatial environment.
 * Procedural Canvas 2D perspective renderer adapted to the existing Home UI.
 * It is not WebGL/true 3D. Existing globe, knot, state, composer and APIs stay intact.
 */
(() => {
  "use strict";
  if (window.matchMedia?.("(max-width: 760px)").matches) return;
  const root = document.getElementById("section-home");
  const architecture = root?.querySelector(".home-reference-architecture");
  const hall = document.getElementById("parmar-home-environment");
  const orb = document.getElementById("parmar-home-intelligence-orb");
  if (!root || !architecture || !hall || !orb) return;
  const hallCtx = hall.getContext("2d");
  if (!hallCtx) return;
  const reduced = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches ?? false;
  const seeded = (seed) => { let n = seed >>> 0; return () => ((n = (n * 1664525 + 1013904223) >>> 0) / 4294967296); };
  const random = seeded(248273);
  const stars = Array.from({ length: 110 }, () => ({ x: random(), y: random() * .68, r: .25 + random() * .85, a: .12 + random() * .35 }));
  const land = Array.from({ length: 720 }, () => {
    const lat = Math.asin(random() * 2 - 1), lon = random() * Math.PI * 2;
    const shape = Math.sin(lon * 1.7 + Math.sin(lat * 3.1)) + Math.cos(lat * 4.2 - lon * .8) + Math.sin(lon * 3.2 + lat * 2.4);
    return { lat, lon, land: shape > .45, size: .55 + random() * 1.15 };
  });
  let width = 1, height = 1, dpr = 1, frame = 0, angle = 0, visible = true;
  const resize = () => {
    const rect = architecture.getBoundingClientRect();
    width = Math.max(1, rect.width); height = Math.max(1, rect.height);
    dpr = Math.min(window.devicePixelRatio || 1, 1.6);
    hall.width = Math.round(width * dpr); hall.height = Math.round(height * dpr);
    hallCtx.setTransform(dpr, 0, 0, dpr, 0, 0); drawHall();
  };
  function drawHall() {
    const c = hallCtx, w = width, h = height, horizon = h * .49;
    c.clearRect(0, 0, w, h);
    const sky = c.createLinearGradient(0, 0, 0, h);
    sky.addColorStop(0, "rgba(5,8,9,.10)"); sky.addColorStop(.5, "rgba(7,12,13,.24)"); sky.addColorStop(1, "rgba(3,5,6,.68)");
    c.fillStyle = sky; c.fillRect(0, 0, w, h);
    const glow = c.createRadialGradient(w * .5, horizon * .75, 2, w * .5, horizon, w * .55);
    glow.addColorStop(0, "rgba(185,120,69,.17)"); glow.addColorStop(.45, "rgba(185,120,69,.065)"); glow.addColorStop(1, "rgba(4,7,8,0)");
    c.fillStyle = glow; c.fillRect(0, 0, w, h);
    c.save(); c.lineWidth = 1;
    for (let i = -7; i <= 7; i++) {
      const x = w * .5 + i * w * .105;
      c.strokeStyle = i % 2 ? "rgba(217,208,194,.10)" : "rgba(185,120,69,.20)";
      c.beginPath(); c.moveTo(w * .5 + i * w * .018, -h * .08); c.lineTo(x, horizon + h * .13); c.stroke();
    }
    for (let j = 0; j < 8; j++) {
      const y = -h * .04 + j * h * .073, spread = w * (.18 + j * .12);
      c.strokeStyle = "rgba(217,208,194," + (.12 - j * .009) + ")";
      c.beginPath(); c.moveTo(w * .5 - spread, y); c.lineTo(w * .5 + spread, y); c.stroke();
    }
    for (const side of [-1, 1]) for (let i = 0; i < 4; i++) {
      const x = w * (.5 + side * (.25 + i * .075)), top = h * (.08 + i * .025), base = horizon + h * (.18 + i * .018);
      c.fillStyle = "rgba(8,13,14,.48)"; c.fillRect(x - w * .009, top, w * .018, base - top);
      c.strokeStyle = "rgba(185,120,69,.24)"; c.strokeRect(x - w * .009, top, w * .018, base - top);
      c.beginPath(); c.moveTo(x - w * .035, top); c.lineTo(x + w * .035, top); c.stroke();
    }
    // Layered ceiling trusses and diagonal braces create a deeper command-hall silhouette.
    for (const side of [-1, 1]) {
      for (let i = 0; i < 5; i++) {
        const nearX = w * (.5 + side * (.24 + i * .105));
        const farX = w * (.5 + side * (.075 + i * .058));
        const topY = h * (.035 + i * .026);
        const baseY = horizon + h * (.035 + i * .026);
        c.lineWidth = 1.4 + i * .22;
        c.strokeStyle = "rgba(4,8,9,.92)";
        c.beginPath(); c.moveTo(farX, topY); c.lineTo(nearX, baseY); c.stroke();
        c.lineWidth = 1;
        c.strokeStyle = "rgba(172,194,184," + (.19 - i * .018) + ")";
        c.beginPath(); c.moveTo(farX, topY); c.lineTo(nearX, baseY); c.stroke();
        c.strokeStyle = "rgba(179,205,191,.13)";
        c.beginPath();
        c.moveTo(farX, topY + h * .012);
        c.lineTo(nearX, baseY - h * .018);
        c.stroke();
      }
      for (let j = 0; j < 4; j++) {
        const y = h * (.11 + j * .085);
        const inner = w * (.5 + side * (.12 + j * .035));
        const outer = w * (.5 + side * (.43 + j * .035));
        c.lineWidth = 3.5;
        c.strokeStyle = "rgba(3,6,7,.86)";
        c.beginPath(); c.moveTo(inner, y); c.lineTo(outer, y + h * .11); c.stroke();
        c.lineWidth = 1;
        c.strokeStyle = "rgba(217,208,194,.18)";
        c.beginPath(); c.moveTo(inner, y); c.lineTo(outer, y + h * .11); c.stroke();
      }
      // Recessed tower faces and narrow illuminated window bands.
      for (let i = 0; i < 5; i++) {
        const x = w * (.5 + side * (.27 + i * .047));
        const top = h * (.28 + (4 - i) * .012);
        const bottom = horizon + h * (.19 - i * .012);
        const towerW = w * (.018 + i * .002);
        c.fillStyle = "rgba(5,9,10,.58)";
        c.fillRect(x - towerW / 2, top, towerW, bottom - top);
        c.strokeStyle = "rgba(185,120,69,.22)";
        c.strokeRect(x - towerW / 2, top, towerW, bottom - top);
        c.fillStyle = "rgba(185,120,69,.16)";
        for (let row = 0; row < 5; row++) {
          c.fillRect(x - towerW * .28, top + h * (.025 + row * .032), towerW * .56, Math.max(1, h * .003));
        }
      }
    }
    c.restore();
    const floor = c.createLinearGradient(0, horizon, 0, h);
    floor.addColorStop(0, "rgba(15,22,22,.10)"); floor.addColorStop(.35, "rgba(13,18,19,.35)"); floor.addColorStop(1, "rgba(2,4,5,.78)");
    c.fillStyle = floor; c.beginPath(); c.moveTo(0, horizon); c.lineTo(w, horizon); c.lineTo(w, h); c.lineTo(0, h); c.closePath(); c.fill();
    c.save(); c.beginPath(); c.rect(0, horizon, w, h - horizon); c.clip();
    for (let i = -10; i <= 10; i++) {
      c.strokeStyle = "rgba(217,208,194,.12)"; c.beginPath(); c.moveTo(w * .5 + i * 2, horizon); c.lineTo(w * .5 + i * w * .105, h); c.stroke();
    }
    for (let k = 1; k <= 13; k++) {
      const p = k / 13, y = horizon + (h - horizon) * p * p;
      c.strokeStyle = "rgba(217,208,194," + (.04 + p * .055) + ")";
      c.beginPath(); c.moveTo(0, y); c.lineTo(w, y); c.stroke();
    }
    // Soft elongated floor reflections anchor the distant architecture to the polished deck.
    for (let side = -1; side <= 1; side += 2) {
      const reflection = c.createLinearGradient(w * (.5 + side * .12), horizon, w * (.5 + side * .12), h);
      reflection.addColorStop(0, "rgba(185,120,69,.16)");
      reflection.addColorStop(.35, "rgba(185,120,69,.055)");
      reflection.addColorStop(1, "rgba(185,120,69,0)");
      c.fillStyle = reflection;
      c.beginPath();
      c.moveTo(w * (.5 + side * .105), horizon);
      c.lineTo(w * (.5 + side * .13), h);
      c.lineTo(w * (.5 + side * .18), h);
      c.lineTo(w * (.5 + side * .13), horizon);
      c.closePath();
      c.fill();
    }
    c.restore();
    for (const star of stars) {
      c.fillStyle = "rgba(232,229,223," + star.a + ")";
      c.beginPath(); c.arc(star.x * w, star.y * h, star.r, 0, Math.PI * 2); c.fill();
    }
    const vignette = c.createRadialGradient(w * .5, h * .42, h * .12, w * .5, h * .45, w * .72);
    vignette.addColorStop(.55, "rgba(0,0,0,0)"); vignette.addColorStop(1, "rgba(0,0,0,.42)");
    c.fillStyle = vignette; c.fillRect(0, 0, w, h);
  }

  // NASA Blue Marble texture rendered on a lit WebGL sphere (not a flat SVG map).
  const earthTextureUrl = "https://assets.science.nasa.gov/dynamicimage/assets/science/psd/solar/earth/assets/images/blue-marble-2048.png";
  const earthRenderers = [];
  function createEarthRenderer(canvas) {
    const gl = canvas.getContext("webgl", { alpha: true, antialias: true, premultipliedAlpha: false }) ||
      canvas.getContext("experimental-webgl");
    if (!gl) return null;
    const vertex = "attribute vec3 p; attribute vec2 uv; uniform mat4 mvp; varying vec2 vUv; varying vec3 vN; void main(){vUv=uv;vN=normalize(p);gl_Position=mvp*vec4(p,1.0);}";
    const fragment = "precision mediump float; varying vec2 vUv; varying vec3 vN; uniform sampler2D earth; uniform float spin; void main(){vec2 uv=vec2(fract(vUv.x+spin),vUv.y);vec3 tex=texture2D(earth,uv).rgb;vec3 n=normalize(vN);vec3 light=normalize(vec3(-0.55,0.28,0.78));float diffuse=max(dot(n,light),0.0);float night=0.16+0.84*diffuse;float rim=pow(1.0-max(dot(n,vec3(0.0,0.0,1.0)),0.0),3.0);vec3 color=tex*(0.18+0.98*diffuse);color+=vec3(0.12,0.30,0.42)*rim*0.42;color*=night;gl_FragColor=vec4(color,1.0);}";
    function shader(type,src){const sh=gl.createShader(type);gl.shaderSource(sh,src);gl.compileShader(sh);if(!gl.getShaderParameter(sh,gl.COMPILE_STATUS))throw new Error(gl.getShaderInfoLog(sh));return sh;}
    const program=gl.createProgram();gl.attachShader(program,shader(gl.VERTEX_SHADER,vertex));gl.attachShader(program,shader(gl.FRAGMENT_SHADER,fragment));gl.linkProgram(program);
    if(!gl.getProgramParameter(program,gl.LINK_STATUS))return null;
    const positions=[],uvs=[],indices=[],latBands=48,lonBands=72;
    for(let y=0;y<=latBands;y++){const v=y/latBands,lat=(v-.5)*Math.PI;for(let x=0;x<=lonBands;x++){const u=x/lonBands,lon=u*Math.PI*2;positions.push(Math.cos(lat)*Math.sin(lon),Math.sin(lat),Math.cos(lat)*Math.cos(lon));uvs.push(u,1-v);}}
    for(let y=0;y<latBands;y++)for(let x=0;x<lonBands;x++){const a=y*(lonBands+1)+x,b=a+lonBands+1;indices.push(a,b,a+1,b,b+1,a+1);}
    function buffer(target,data){const b=gl.createBuffer();gl.bindBuffer(target,b);gl.bufferData(target,data,target===gl.ELEMENT_ARRAY_BUFFER?gl.STATIC_DRAW:gl.STATIC_DRAW);return b;}
    const pb=buffer(gl.ARRAY_BUFFER,new Float32Array(positions)),ub=buffer(gl.ARRAY_BUFFER,new Float32Array(uvs)),ib=buffer(gl.ELEMENT_ARRAY_BUFFER,new Uint16Array(indices));
    const texture=gl.createTexture();gl.bindTexture(gl.TEXTURE_2D,texture);gl.texImage2D(gl.TEXTURE_2D,0,gl.RGBA,1,1,0,gl.RGBA,gl.UNSIGNED_BYTE,new Uint8Array([12,30,44,255]));
    gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_WRAP_S,gl.REPEAT);gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_WRAP_T,gl.CLAMP_TO_EDGE);gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_MIN_FILTER,gl.LINEAR_MIPMAP_LINEAR);gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_MAG_FILTER,gl.LINEAR);
    const image=new Image();image.crossOrigin="anonymous";image.onload=()=>{gl.bindTexture(gl.TEXTURE_2D,texture);gl.pixelStorei(gl.UNPACK_FLIP_Y_WEBGL,true);gl.texImage2D(gl.TEXTURE_2D,0,gl.RGBA,gl.RGBA,gl.UNSIGNED_BYTE,image);gl.generateMipmap(gl.TEXTURE_2D);};image.src=earthTextureUrl;
    const loc={p:gl.getAttribLocation(program,"p"),uv:gl.getAttribLocation(program,"uv"),mvp:gl.getUniformLocation(program,"mvp"),earth:gl.getUniformLocation(program,"earth"),spin:gl.getUniformLocation(program,"spin")};
    function draw(t){const dpr=Math.min(window.devicePixelRatio||1,1.5),w=Math.max(1,canvas.clientWidth),h=Math.max(1,canvas.clientHeight);if(canvas.width!==Math.round(w*dpr)||canvas.height!==Math.round(h*dpr)){canvas.width=Math.round(w*dpr);canvas.height=Math.round(h*dpr);}gl.viewport(0,0,canvas.width,canvas.height);gl.clearColor(0,0,0,0);gl.clear(gl.COLOR_BUFFER_BIT|gl.DEPTH_BUFFER_BIT);gl.enable(gl.DEPTH_TEST);gl.enable(gl.CULL_FACE);gl.useProgram(program);
      const aspect=w/h,scale=aspect>1?1/aspect:1;const m=new Float32Array([scale,0,0,0,0,1,0,0,0,0,scale,0,0,0,0,1]);gl.uniformMatrix4fv(loc.mvp,false,m);
      gl.bindBuffer(gl.ARRAY_BUFFER,pb);gl.enableVertexAttribArray(loc.p);gl.vertexAttribPointer(loc.p,3,gl.FLOAT,false,0,0);gl.bindBuffer(gl.ARRAY_BUFFER,ub);gl.enableVertexAttribArray(loc.uv);gl.vertexAttribPointer(loc.uv,2,gl.FLOAT,false,0,0);gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER,ib);gl.activeTexture(gl.TEXTURE0);gl.bindTexture(gl.TEXTURE_2D,texture);gl.uniform1i(loc.earth,0);gl.uniform1f(loc.spin,t*.000012);gl.drawElements(gl.TRIANGLES,indices.length,gl.UNSIGNED_SHORT,0);}
    return {draw};
  }
  const planetDetail=architecture.querySelector(".home-planet-detail");
  const planetImage=planetDetail?.querySelector(".home-planet-globe");
  if(planetDetail&&planetImage){const globe=document.createElement("canvas");globe.className="home-earth-webgl";globe.setAttribute("aria-hidden","true");planetImage.hidden=true;planetDetail.insertBefore(globe,planetImage);const r=createEarthRenderer(globe);if(r)earthRenderers.push(r);}
  const orbRenderer=createEarthRenderer(orb);if(orbRenderer)earthRenderers.push(orbRenderer);
  function drawOrb(){for(const r of earthRenderers)r.draw(performance.now());}
  const systemStatusSources = {
    runtime: document.getElementById("home-readiness-state"),
    provider: document.getElementById("provider-status"),
    review: document.getElementById("approval-state")
  };
  const systemStatusValues = {
    runtime: root.querySelector('[data-home-status-value="runtime"]'),
    provider: root.querySelector('[data-home-status-value="provider"]'),
    review: root.querySelector('[data-home-status-value="review"]')
  };
  const syncSystemStatus = () => {
    for (const key of Object.keys(systemStatusSources)) {
      const source = systemStatusSources[key];
      const target = systemStatusValues[key];
      const value = source?.textContent?.trim();
      const next = value && value !== "—" ? value : "Unavailable";
      if (target && target.textContent !== next) target.textContent = next;
    }
  };
  const statusObserver = new MutationObserver(syncSystemStatus);
  statusObserver.observe(root, { childList: true, subtree: true, characterData: true });
  syncSystemStatus();
  let observer;
  const start = () => {
    if (frame || reduced || !visible || document.hidden) return;
    const tick = () => {
      frame = 0; if (!visible || document.hidden) return;
      angle += .004; drawOrb(); frame = requestAnimationFrame(tick);
    };
    frame = requestAnimationFrame(tick);
  };
  const stop = () => { if (frame) cancelAnimationFrame(frame); frame = 0; };
  const onVisibility = () => document.hidden ? stop() : start();
  if ("IntersectionObserver" in window) {
    observer = new IntersectionObserver((entries) => { visible = entries.some((entry) => entry.isIntersecting); if (visible) start(); else stop(); });
    observer.observe(root);
  }
  const resizeObserver = "ResizeObserver" in window ? new ResizeObserver(resize) : null;
  resizeObserver?.observe(architecture); window.addEventListener("resize", resize);
  document.addEventListener("visibilitychange", onVisibility);
  resize(); drawOrb(); start();
  window.addEventListener("pagehide", () => {
    stop(); observer?.disconnect(); resizeObserver?.disconnect(); statusObserver.disconnect();
    window.removeEventListener("resize", resize); document.removeEventListener("visibilitychange", onVisibility);
  }, { once: true });
})();