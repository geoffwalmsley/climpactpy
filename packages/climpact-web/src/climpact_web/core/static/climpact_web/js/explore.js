/* Explore (#469): the map of the world's stations, and a station at a glance.
 *
 * The map is a canvas in Web Mercator, drawn from the bundled coastlines
 * (explore/world.json, scripts/build-explore-map.py) and the stations of NOAA's list
 * (/explore/stations.json): it asks no other server for anything. A station's panel is
 * filled from its summary (/explore/station/<id>, climpact_web.explore.summary), which
 * the server makes the first time anyone opens the station.
 *
 * No inline styles are written as text (the Content Security Policy): positions are set
 * through the style object, and the charts are SVG with classes of css/explore.css.
 */
(function () {
  "use strict";

  var root = document.querySelector("[data-explore]");
  if (!root) return;

  var urls = JSON.parse(document.getElementById("explore-urls").textContent);
  var T = JSON.parse(document.getElementById("explore-strings").textContent);
  var lang = document.documentElement.lang || "en";
  var reduced = window.matchMedia("(prefers-reduced-motion: reduce)");
  var narrow = window.matchMedia("(max-width: 760px)");

  // ---- small helpers ---------------------------------------------------------------------

  function el(tag, cls, text) {
    var node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text != null) node.textContent = text;
    return node;
  }
  var SVG = "http://www.w3.org/2000/svg";
  function svg(tag, attrs, parent) {
    var node = document.createElementNS(SVG, tag);
    for (var key in attrs) node.setAttribute(key, attrs[key]);
    if (parent) parent.appendChild(node);
    return node;
  }
  function say(text) {
    var values = Array.prototype.slice.call(arguments, 1);
    return text.replace(/%s/g, function () {
      return values.shift();
    });
  }
  var formats = {};
  function fmt(value, decimals) {
    decimals = decimals || 0;
    if (!formats[decimals]) {
      formats[decimals] = new Intl.NumberFormat(lang, {
        minimumFractionDigits: decimals,
        maximumFractionDigits: decimals,
      });
    }
    return formats[decimals].format(value).replace("-", "−");
  }
  function signed(value, decimals) {
    return (value >= 0 ? "+" : "") + fmt(value, decimals);
  }
  function unit(name) {
    return T.units[name] || name;
  }
  function withUnit(value, decimals, name) {
    return fmt(value, decimals) + "\u00a0" + unit(name);
  }
  function clamp(value, low, high) {
    return Math.max(low, Math.min(high, value));
  }
  function key(text) {
    return text
      .toLowerCase()
      .normalize("NFKD")
      .replace(/[\u0300-\u036f]/g, "")
      .replace(/[^\p{L}\p{N}]+/gu, " ")
      .trim();
  }

  // ---- the projection --------------------------------------------------------------------

  function lonX(lon) {
    return (lon + 180) / 360;
  }
  function latY(lat) {
    var phi = (clamp(lat, -85, 85) * Math.PI) / 180;
    return 0.5 - Math.log(Math.tan(Math.PI / 4 + phi / 2)) / (2 * Math.PI);
  }
  var Y_MIN = latY(84.5);
  var Y_MAX = latY(-80);
  var Y_HOME = latY(74) + (latY(-58) - latY(74)) / 2; // the world, without the ice

  // ---- the map ---------------------------------------------------------------------------

  var canvas = root.querySelector("[data-map]");
  var ctx = canvas.getContext("2d");
  var tip = root.querySelector("[data-tip]");
  var inView = root.querySelector("[data-in-view]");
  var intro = root.querySelector("[data-intro]");
  var W = 0;
  var H = 0;
  var dpr = 1;
  var minS = 1;
  var maxS = 1;
  var view = { x: lonX(12), y: Y_HOME, s: 1 };
  var colours = {};
  var world = null; // {land, lakes, borders: Path2D, places}
  var st = null; // the stations, as columns
  var minYears = 30;
  var hovered = -1;
  var selected = -1;
  var selectedAt = 0;
  var frame = 0;
  var anim = null;

  function readColours() {
    var style = getComputedStyle(root);
    [
      "ocean", "land", "coast", "border", "lake", "label", "label-halo", "blend",
    ].forEach(function (name) {
      colours[name] = style.getPropertyValue("--ex-map-" + name).trim();
    });
    colours.dots = [1, 3, 4].map(function (n) {
      return style.getPropertyValue("--ex-dot-" + n).trim();
    });
    colours.ring = style.getPropertyValue("--ex-dot-ring").trim();
    colours.selected = style.getPropertyValue("--ex-dot-selected").trim();
    colours.text = style.getPropertyValue("--ex-text").trim();
    colours.font = style.getPropertyValue("--ex-font").trim();
  }

  function resize() {
    var box = root.getBoundingClientRect();
    var first = W === 0;
    var zoom = first ? 0 : Math.log2(view.s / minS);
    W = Math.max(box.width, 1);
    H = Math.max(box.height, 1);
    dpr = Math.min(window.devicePixelRatio || 1, 2);
    canvas.width = Math.round(W * dpr);
    canvas.height = Math.round(H * dpr);
    // The whole world fills the window: no wider than one turn, no taller than the land.
    minS = Math.max(W, H / (latY(-58) - latY(74)));
    maxS = minS * Math.pow(2, 8); // as near as the 1:50m coastline bears
    view.s = minS * Math.pow(2, zoom);
    settle();
    invalidate();
  }

  function settle() {
    view.s = clamp(view.s, minS, maxS);
    view.x = view.x - Math.floor(view.x);
    var half = H / 2 / view.s;
    view.y = Y_MIN + half > Y_MAX - half ? (Y_MIN + Y_MAX) / 2 : clamp(view.y, Y_MIN + half, Y_MAX - half);
  }

  function zoomLevel() {
    return Math.log2(view.s / minS);
  }

  /* Where a point of the world is on the screen: the copy of the world nearest the centre. */
  function screenX(x) {
    var dx = x - view.x;
    dx -= Math.round(dx);
    return dx * view.s + W / 2;
  }
  function screenY(y) {
    return (y - view.y) * view.s + H / 2;
  }

  function path(shapes, scale, closed) {
    var out = new Path2D();
    shapes.forEach(function (flat) {
      var lon = 0;
      var lat = 0;
      for (var i = 0; i < flat.length; i += 2) {
        lon += flat[i];
        lat += flat[i + 1];
        var x = lonX(lon / scale);
        var y = latY(lat / scale);
        if (i === 0) out.moveTo(x, y);
        else out.lineTo(x, y);
      }
      if (closed) out.closePath();
    });
    return out;
  }

  function invalidate() {
    if (!frame) frame = requestAnimationFrame(draw);
  }

  function draw(now) {
    frame = 0;
    if (anim) step(now);
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.globalCompositeOperation = "source-over";
    ctx.fillStyle = colours.ocean;
    ctx.fillRect(0, 0, W, H);
    if (world) drawWorld();
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    if (world && !st) drawPlaces();
    if (st) drawStations(now);
    if (anim || (selected >= 0 && !reduced.matches && now - selectedAt < 2400)) invalidate();
  }

  function drawWorld() {
    var s = view.s;
    var half = W / 2 / s;
    for (var k = Math.floor(view.x - half); k <= Math.floor(view.x + half); k++) {
      ctx.setTransform(s * dpr, 0, 0, s * dpr, (W / 2 + (k - view.x) * s) * dpr, (H / 2 - view.y * s) * dpr);
      ctx.fillStyle = colours.land;
      ctx.fill(world.land);
      ctx.lineWidth = 1 / s;
      ctx.strokeStyle = colours.coast;
      ctx.stroke(world.land);
      ctx.fillStyle = colours.lake;
      ctx.fill(world.lakes);
      ctx.stroke(world.lakes);
      ctx.strokeStyle = colours.border;
      ctx.stroke(world.borders);
    }
  }

  function overlaps(boxes, box) {
    for (var i = 0; i < boxes.length; i++) {
      var b = boxes[i];
      if (box[0] < b[2] && box[2] > b[0] && box[1] < b[3] && box[3] > b[1]) return true;
    }
    return false;
  }

  function label(text, x, y, align, colour, boxes, weight) {
    var width = ctx.measureText(text).width;
    var left = align === "center" ? x - width / 2 : x;
    var box = [left - 6, y - 10, left + width + 6, y + 8];
    if (overlaps(boxes, box)) return false;
    boxes.push(box);
    ctx.textAlign = align;
    ctx.lineWidth = 3.5;
    ctx.strokeStyle = colours["label-halo"];
    ctx.strokeText(text, x, y);
    ctx.fillStyle = colour;
    ctx.fillText(text, x, y);
    return true;
  }

  var labelBoxes = [];
  function drawPlaces() {
    var most = zoomLevel() * 1.25 + 0.6; // Natural Earth's rank: the largest places first
    labelBoxes = [];
    if (selected >= 0) {
      // Nothing is written under the chosen station's mark.
      var sx = screenX(st.x[selected]);
      var sy = screenY(st.y[selected]);
      labelBoxes.push([sx - 18, sy - 18, sx + 18, sy + 18]);
    }
    ctx.font = "500 12px " + colours.font;
    ctx.textBaseline = "middle";
    ctx.lineJoin = "round";
    for (var i = 0; i < world.places.length; i++) {
      var place = world.places[i];
      if (place.rank > most) break;
      var x = screenX(place.x);
      var y = screenY(place.y);
      if (x < -60 || x > W + 60 || y < 70 || y > H - 20) continue;
      label(place.name, x, y, "center", colours.label, labelBoxes);
    }
  }

  function radius() {
    return clamp(1.1 + 0.55 * zoomLevel(), 1.1, 6.5);
  }

  function drawStations(now) {
    var r = radius();
    var n = st.n;
    var s = view.s;
    var xs = st.x;
    var ys = st.y;
    var count = 0;
    var drawn = [];
    ctx.globalCompositeOperation = colours.blend || "source-over";
    // Far out, where the dots run together, each one counts for less.
    ctx.globalAlpha = clamp(0.6 + 0.14 * zoomLevel(), 0.6, 1);
    for (var bucket = 0; bucket < 3; bucket++) {
      var size = r * (1 + bucket * 0.16);
      ctx.fillStyle = colours.dots[bucket];
      ctx.beginPath();
      for (var i = 0; i < n; i++) {
        if (st.bucket[i] !== bucket || st.years[i] < minYears) continue;
        var dx = xs[i] - view.x;
        dx -= Math.round(dx);
        var x = dx * s + W / 2;
        if (x < -8 || x > W + 8) continue;
        var y = (ys[i] - view.y) * s + H / 2;
        if (y < -8 || y > H + 8) continue;
        ctx.moveTo(x + size, y);
        ctx.arc(x, y, size, 0, 6.2832);
        count++;
        if (drawn.length < 80) drawn.push(i);
      }
      ctx.fill();
    }
    ctx.globalCompositeOperation = "source-over";
    ctx.globalAlpha = 1;
    if (world) drawPlaces();
    else labelBoxes = [];
    if (r > 3) {
      // Near enough to tell the dots apart: a ring, so neighbours don't run together.
      ctx.strokeStyle = colours.ring;
      ctx.lineWidth = 1;
      ctx.beginPath();
      for (var j = 0; j < drawn.length && count <= 80; j++) {
        var at = drawn[j];
        var size2 = r * (1 + st.bucket[at] * 0.16);
        ctx.moveTo(screenX(xs[at]) + size2, screenY(ys[at]));
        ctx.arc(screenX(xs[at]), screenY(ys[at]), size2, 0, 6.2832);
      }
      ctx.stroke();
    }
    if (count <= 60 && zoomLevel() > 3.5) {
      ctx.font = "600 12px " + colours.font;
      ctx.textBaseline = "middle";
      drawn
        .slice()
        .sort(function (a, b) {
          return st.years[b] - st.years[a];
        })
        .forEach(function (i) {
          if (i === selected) return;
          label(st.name[i], screenX(xs[i]) + r + 7, screenY(ys[i]), "left", colours.text, labelBoxes);
        });
    }
    if (hovered >= 0 && hovered !== selected) mark(hovered, r + 3.5, 2, 0);
    if (selected >= 0) {
      var pulse = reduced.matches ? 1 : Math.min((now - selectedAt) / 2400, 1);
      mark(selected, r + 5, 2.5, pulse);
    }
    var text = zoomLevel() > 0.6 ? say(T.in_view, fmt(count)) : "";
    if (inView.textContent !== text) inView.textContent = text;
  }

  function mark(i, size, width, pulse) {
    var x = screenX(st.x[i]);
    var y = screenY(st.y[i]);
    if (pulse < 1 && pulse > 0) {
      var wave = (pulse * 2) % 1;
      ctx.globalAlpha = 0.5 * (1 - wave);
      ctx.strokeStyle = colours.selected;
      ctx.lineWidth = 2;
      ctx.beginPath();
      ctx.arc(x, y, size + wave * 26, 0, 6.2832);
      ctx.stroke();
      ctx.globalAlpha = 1;
    }
    if (pulse) {
      ctx.fillStyle = colours.selected;
      ctx.beginPath();
      ctx.arc(x, y, size - 2, 0, 6.2832);
      ctx.fill();
      ctx.strokeStyle = colours.ring;
      ctx.lineWidth = 2;
      ctx.stroke();
    }
    ctx.strokeStyle = colours.selected;
    ctx.lineWidth = width;
    ctx.beginPath();
    ctx.arc(x, y, size + (pulse ? 3 : 0), 0, 6.2832);
    ctx.stroke();
  }

  // ---- moving the map --------------------------------------------------------------------

  function ease(t) {
    return t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2;
  }

  /* Glide to a view. A long way goes up and over: out, across and in again. */
  function flyTo(target, duration) {
    var s = clamp(target.s || view.s, minS, maxS);
    var dx = target.x - view.x;
    dx -= Math.round(dx);
    var dy = target.y - view.y;
    if (reduced.matches || duration === 0) {
      anim = null;
      view.x += dx;
      view.y += dy;
      view.s = s;
      settle();
      invalidate();
      return;
    }
    var far = (Math.hypot(dx, dy) * Math.min(view.s, s)) / (0.7 * Math.min(W, H));
    anim = {
      x: view.x, y: view.y, ls: Math.log(view.s),
      dx: dx, dy: dy, dls: Math.log(s) - Math.log(view.s),
      up: clamp(Math.log2(Math.max(far, 1)), 0, 7) * Math.LN2,
      start: 0,
      duration: duration || clamp(500 + 260 * Math.log2(1 + far), 500, 2200),
    };
    invalidate();
  }

  function step(now) {
    if (!anim.start) anim.start = now;
    var t = clamp((now - anim.start) / anim.duration, 0, 1);
    var u = anim.glide ? 1 - Math.pow(1 - t, 3) : ease(t);
    view.x = anim.x + anim.dx * u;
    view.y = anim.y + anim.dy * u;
    view.s = Math.exp(anim.ls + anim.dls * u - anim.up * Math.sin(Math.PI * t));
    settle();
    if (t >= 1) anim = null;
  }

  function zoomAt(px, py, s, animate) {
    s = clamp(s, minS, maxS);
    var wx = view.x + (px - W / 2) / view.s;
    var wy = view.y + (py - H / 2) / view.s;
    var target = { x: wx - (px - W / 2) / s, y: wy - (py - H / 2) / s, s: s };
    if (animate) return flyTo(target, 260);
    anim = null;
    view.x = target.x;
    view.y = target.y;
    view.s = s;
    settle();
    invalidate();
  }

  /* The middle of the map that the station's panel leaves free. */
  function freeCentre() {
    var panel = root.querySelector("[data-panel]");
    if (panel.hidden) return [W / 2, H / 2];
    if (narrow.matches) return [W / 2, (H - panel.offsetHeight) / 2 + 20];
    return [(W - panel.offsetWidth - 16) / 2, H / 2];
  }

  function show(x, y, s, duration) {
    s = clamp(s, minS, maxS);
    var centre = freeCentre();
    flyTo({ x: x + (W / 2 - centre[0]) / s, y: y + (H / 2 - centre[1]) / s, s: s }, duration);
  }

  // ---- finding the station under the pointer ----------------------------------------------

  var GRID = 512;
  function index() {
    var starts = new Int32Array(GRID * GRID + 1);
    var cells = new Int32Array(st.n);
    var i;
    for (i = 0; i < st.n; i++) {
      cells[i] = Math.min(GRID - 1, Math.floor(st.x[i] * GRID)) + GRID * Math.min(GRID - 1, Math.floor(st.y[i] * GRID));
      starts[cells[i] + 1]++;
    }
    for (i = 0; i < GRID * GRID; i++) starts[i + 1] += starts[i];
    var fill = starts.slice(0, GRID * GRID);
    var items = new Int32Array(st.n);
    for (i = 0; i < st.n; i++) items[fill[cells[i]]++] = i;
    st.starts = starts;
    st.items = items;
  }

  function stationAt(px, py) {
    if (!st) return -1;
    var reach = Math.max(radius() + 6, 11);
    var wx = view.x + (px - W / 2) / view.s;
    var wy = view.y + (py - H / 2) / view.s;
    var span = reach / view.s;
    var best = -1;
    var bestDistance = reach * reach;
    var x0 = Math.floor((wx - span) * GRID);
    var x1 = Math.floor((wx + span) * GRID);
    var y0 = Math.max(0, Math.floor((wy - span) * GRID));
    var y1 = Math.min(GRID - 1, Math.floor((wy + span) * GRID));
    for (var cy = y0; cy <= y1; cy++) {
      for (var cx = x0; cx <= x1; cx++) {
        var cell = (((cx % GRID) + GRID) % GRID) + GRID * cy;
        for (var k = st.starts[cell]; k < st.starts[cell + 1]; k++) {
          var i = st.items[k];
          if (st.years[i] < minYears) continue;
          var dx = screenX(st.x[i]) - px;
          var dy = screenY(st.y[i]) - py;
          var d = dx * dx + dy * dy;
          // Of two as near, the longer record: it is drawn on top.
          if (d < bestDistance || (d === bestDistance && best >= 0 && st.years[i] > st.years[best])) {
            best = i;
            bestDistance = d;
          }
        }
      }
    }
    return best;
  }

  function span(i) {
    return st.first[i] + "–" + st.last[i] + " · " + say(T.years, st.years[i]);
  }

  function hover(i, px, py) {
    if (i !== hovered) {
      hovered = i;
      canvas.classList.toggle("is-over", i >= 0);
      invalidate();
      if (i >= 0) {
        tip.textContent = "";
        tip.appendChild(el("strong", "", st.name[i]));
        tip.appendChild(el("span", "", st.countries[st.country[i]]));
        tip.appendChild(el("span", "", span(i)));
      }
    }
    tip.hidden = i < 0;
    if (i >= 0) {
      var x = screenX(st.x[i]) + 16;
      var y = screenY(st.y[i]) + 16;
      if (x + tip.offsetWidth > W - 8) x = screenX(st.x[i]) - 16 - tip.offsetWidth;
      if (y + tip.offsetHeight > H - 8) y = screenY(st.y[i]) - 16 - tip.offsetHeight;
      tip.style.transform = "translate(" + Math.round(x) + "px," + Math.round(y) + "px)";
    }
  }

  // ---- the pointer, the wheel and the keys ------------------------------------------------

  var pointers = new Map();
  var drag = null;
  var pinch = null;

  function point(event) {
    var box = canvas.getBoundingClientRect();
    return [event.clientX - box.left, event.clientY - box.top];
  }

  function gone() {
    if (intro) intro.classList.add("is-gone");
  }

  canvas.addEventListener("pointerdown", function (event) {
    if (event.button > 0) return;
    canvas.setPointerCapture(event.pointerId);
    var p = point(event);
    pointers.set(event.pointerId, p);
    anim = null;
    if (pointers.size === 1) {
      drag = { px: p[0], py: p[1], x: view.x, y: view.y, moved: false, trail: [[performance.now(), p[0], p[1]]] };
    } else if (pointers.size === 2) {
      var both = Array.from(pointers.values());
      pinch = { d: Math.hypot(both[0][0] - both[1][0], both[0][1] - both[1][1]), s: view.s };
      drag = null;
    }
  });

  canvas.addEventListener("pointermove", function (event) {
    var p = point(event);
    if (pointers.has(event.pointerId)) pointers.set(event.pointerId, p);
    if (pinch && pointers.size === 2) {
      var both = Array.from(pointers.values());
      var d = Math.hypot(both[0][0] - both[1][0], both[0][1] - both[1][1]);
      zoomAt((both[0][0] + both[1][0]) / 2, (both[0][1] + both[1][1]) / 2, (pinch.s * d) / pinch.d);
      gone();
      return;
    }
    if (drag) {
      var dx = p[0] - drag.px;
      var dy = p[1] - drag.py;
      if (!drag.moved && Math.hypot(dx, dy) < 4) return;
      if (!drag.moved) {
        drag.moved = true;
        canvas.classList.add("is-dragging");
        hover(-1);
        gone();
      }
      view.x = drag.x - dx / view.s;
      view.y = drag.y - dy / view.s;
      settle();
      drag.trail.push([performance.now(), p[0], p[1]]);
      if (drag.trail.length > 6) drag.trail.shift();
      invalidate();
      return;
    }
    if (event.pointerType === "mouse") hover(stationAt(p[0], p[1]), p[0], p[1]);
  });

  function release(event) {
    var p = pointers.get(event.pointerId);
    pointers.delete(event.pointerId);
    if (pointers.size < 2) pinch = null;
    if (!drag || !p) return;
    var was = drag;
    drag = null;
    canvas.classList.remove("is-dragging");
    if (!was.moved) {
      if (event.type === "pointerup") {
        var i = stationAt(p[0], p[1]);
        if (i >= 0) select(i, { fly: true, push: true });
      }
      return;
    }
    // Let go while moving: the map carries on a little.
    var first = was.trail[0];
    var last = was.trail[was.trail.length - 1];
    var dt = last[0] - first[0];
    if (reduced.matches || dt < 16 || performance.now() - last[0] > 60) return;
    var vx = (last[1] - first[1]) / dt;
    var vy = (last[2] - first[2]) / dt;
    if (Math.hypot(vx, vy) < 0.25) return;
    flyGlide(vx, vy);
  }
  canvas.addEventListener("pointerup", release);
  canvas.addEventListener("pointercancel", release);
  canvas.addEventListener("pointerleave", function () {
    if (!drag) hover(-1);
  });

  function flyGlide(vx, vy) {
    var s = view.s;
    anim = {
      x: view.x, y: view.y, ls: Math.log(s), dls: 0, up: 0, start: 0, duration: 700,
      dx: (-vx * 260) / s, dy: (-vy * 260) / s,
    };
    anim.glide = true; // it slows from the start
    invalidate();
  }

  canvas.addEventListener(
    "wheel",
    function (event) {
      event.preventDefault();
      var p = point(event);
      var notch = event.deltaMode === 1 || Math.abs(event.deltaY) >= 60; // a mouse's wheel
      var delta = event.deltaMode === 1 ? event.deltaY * 30 : event.deltaY;
      var factor = Math.exp(-delta * (event.ctrlKey ? 0.012 : notch ? 0.0035 : 0.004));
      zoomAt(p[0], p[1], view.s * factor, notch);
      hover(-1);
      gone();
    },
    { passive: false }
  );

  canvas.addEventListener("dblclick", function (event) {
    var p = point(event);
    if (stationAt(p[0], p[1]) < 0) zoomAt(p[0], p[1], view.s * 2, true);
  });

  canvas.addEventListener("keydown", function (event) {
    var move = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] }[event.key];
    if (move) {
      flyTo({ x: view.x + (move[0] * 120) / view.s, y: view.y + (move[1] * 120) / view.s, s: view.s }, 180);
    } else if (event.key === "+" || event.key === "=") {
      zoomAt(W / 2, H / 2, view.s * 2, true);
    } else if (event.key === "-" || event.key === "_") {
      zoomAt(W / 2, H / 2, view.s / 2, true);
    } else {
      return;
    }
    event.preventDefault();
    gone();
  });

  root.querySelectorAll("[data-zoom]").forEach(function (button) {
    button.addEventListener("click", function () {
      var how = button.getAttribute("data-zoom");
      var centre = freeCentre();
      if (how === "world") flyTo({ x: lonX(12), y: Y_HOME, s: minS });
      else zoomAt(centre[0], centre[1], view.s * (how === "in" ? 2 : 0.5), true);
    });
  });

  root.querySelectorAll("[data-min-years]").forEach(function (button) {
    button.addEventListener("click", function () {
      minYears = Number(button.getAttribute("data-min-years"));
      root.querySelectorAll("[data-min-years]").forEach(function (other) {
        other.setAttribute("aria-pressed", String(other === button));
      });
      invalidate();
    });
  });

  // ---- search ----------------------------------------------------------------------------

  var input = root.querySelector("[data-search-input]");
  var results = root.querySelector("[data-search-results]");
  var searchTimer = 0;
  var searchCount = 0;
  var options = [];
  var active = -1;

  function recent() {
    try {
      return JSON.parse(localStorage.getItem("climpact-explore-recent") || "[]");
    } catch (error) {
      return [];
    }
  }
  function remember(id) {
    var ids = recent().filter(function (other) {
      return other !== id;
    });
    ids.unshift(id);
    try {
      localStorage.setItem("climpact-explore-recent", JSON.stringify(ids.slice(0, 8)));
    } catch (error) {
      /* private browsing: nothing is kept */
    }
  }

  function matching(text) {
    var found = [];
    for (var i = 0; i < st.n; i++) {
      var at = st.key[i].indexOf(text);
      if (at < 0) continue;
      var starts = at === 0 || st.key[i][at - 1] === " ";
      found.push([starts ? (at === 0 ? 0 : 1) : 2, -st.years[i], i]);
    }
    found.sort(function (a, b) {
      return a[0] - b[0] || a[1] - b[1];
    });
    return found.slice(0, 6).map(function (row) {
      return row[2];
    });
  }

  function listResults(groups) {
    results.textContent = "";
    options = [];
    active = -1;
    groups.forEach(function (group) {
      if (!group.items.length) return;
      results.appendChild(el("p", "explore__results-title", group.title));
      group.items.forEach(function (item) {
        var button = el("button", "explore__result");
        button.type = "button";
        button.setAttribute("role", "option");
        button.id = "explore-option-" + options.length;
        button.appendChild(el("span", "", item.name));
        if (item.note) button.appendChild(el("small", "", item.note));
        button.addEventListener("click", function () {
          closeResults();
          input.value = "";
          item.go();
        });
        results.appendChild(button);
        options.push(button);
      });
    });
    if (!options.length) results.appendChild(el("p", "explore__results-empty", T.nothing));
    results.hidden = false;
    input.setAttribute("aria-expanded", "true");
  }

  function closeResults() {
    results.hidden = true;
    input.setAttribute("aria-expanded", "false");
    input.removeAttribute("aria-activedescendant");
  }

  function stationItem(i) {
    return {
      name: st.name[i],
      note: st.countries[st.country[i]] + " · " + say(T.years, st.years[i]),
      go: function () {
        select(i, { fly: true, push: true });
      },
    };
  }

  function search() {
    if (!st) return;
    var text = key(input.value);
    var mine = ++searchCount;
    if (text.length < 2) {
      var seen = recent()
        .map(function (id) {
          return st.at[id];
        })
        .filter(function (i) {
          return i != null;
        });
      if (seen.length) listResults([{ title: T.seen, items: seen.map(stationItem) }]);
      else closeResults();
      return;
    }
    var stations = { title: T.stations, items: matching(text).map(stationItem) };
    listResults([stations]);
    fetch(urls.places + "?q=" + encodeURIComponent(input.value))
      .then(function (response) {
        return response.json();
      })
      .then(function (data) {
        if (mine !== searchCount) return;
        var places = data.places.map(function (place) {
          return {
            name: place.name,
            go: function () {
              gone();
              show(lonX(place.lon), latY(place.lat), minS * 64);
              canvas.focus({ preventScroll: true });
            },
          };
        });
        listResults([{ title: T.places, items: places }, stations]);
      })
      .catch(function () {});
  }

  input.addEventListener("input", function () {
    clearTimeout(searchTimer);
    searchTimer = setTimeout(search, 140);
  });
  input.addEventListener("focus", search);
  input.addEventListener("keydown", function (event) {
    if (event.key === "Escape") {
      closeResults();
      return;
    }
    if (!options.length || results.hidden) return;
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      active = (active + (event.key === "ArrowDown" ? 1 : -1) + options.length) % options.length;
      options.forEach(function (option, n) {
        option.setAttribute("aria-selected", String(n === active));
      });
      input.setAttribute("aria-activedescendant", options[active].id);
      options[active].scrollIntoView({ block: "nearest" });
    } else if (event.key === "Enter") {
      event.preventDefault();
      options[Math.max(active, 0)].click();
    }
  });
  document.addEventListener("pointerdown", function (event) {
    if (!root.querySelector("[data-search]").contains(event.target)) closeResults();
  });

  root.querySelector("[data-surprise]").addEventListener("click", function () {
    if (!st) return;
    var long = [];
    for (var i = 0; i < st.n; i++) if (st.years[i] >= Math.max(80, minYears) && st.last[i] >= 2020) long.push(i);
    if (long.length) select(long[Math.floor(Math.random() * long.length)], { fly: true, push: true });
  });

  // ---- a station --------------------------------------------------------------------------

  var panel = root.querySelector("[data-panel]");
  var summaries = {};
  var loading = 0;
  var pollTimer = 0;
  var shown = null; // the summary in the panel, for drawing it again at another width
  var title = document.title;

  function select(i, how) {
    how = how || {};
    gone();
    hover(-1);
    selected = i;
    selectedAt = performance.now();
    remember(st.id[i]);
    root.classList.add("has-panel");
    panel.hidden = false;
    shell(i);
    if (how.push) history.pushState({ station: st.id[i] }, "", "?station=" + st.id[i]);
    document.title = st.name[i] + " · " + title;
    if (how.fly !== false) {
      var s = zoomLevel() < 4 ? minS * 20 : view.s;
      show(st.x[i], st.y[i], s, how.jump ? 0 : undefined);
    }
    invalidate();
    load(i);
  }

  function close(push) {
    selected = -1;
    shown = null;
    loading++;
    clearTimeout(pollTimer);
    panel.hidden = true;
    root.classList.remove("has-panel");
    document.title = title;
    if (push) history.pushState({}, "", location.pathname);
    invalidate();
  }

  var body = null;
  function shell(i) {
    panel.textContent = "";
    var scroll = el("div", "explore__panel-scroll");
    var head = el("div", "explore__panel-head");
    var name = el("h2", "", st.name[i]);
    name.tabIndex = -1;
    head.appendChild(name);
    var shut = el("button", "explore__close");
    shut.type = "button";
    shut.setAttribute("aria-label", T.close);
    var cross = svg("svg", { viewBox: "0 0 24 24", width: 16, height: 16, "aria-hidden": "true" }, shut);
    svg("path", { d: "M6 6l12 12M18 6L6 18", fill: "none", stroke: "currentColor", "stroke-width": 2.4, "stroke-linecap": "round" }, cross);
    shut.addEventListener("click", function () {
      close(true);
      canvas.focus({ preventScroll: true });
    });
    head.appendChild(shut);
    scroll.appendChild(head);

    var where = [st.countries[st.country[i]]];
    if (st.elevation[i] != null) where.push(say(T.elevation, fmt(st.elevation[i])));
    where.push(coordinates(st.lat[i], st.lon[i]));
    scroll.appendChild(el("p", "explore__where", where.join(" · ")));
    var record = el("p", "explore__where");
    record.appendChild(el("b", "", say(T.years, st.years[i])));
    record.appendChild(document.createTextNode(" " + say(T.of_weather, st.first[i], st.last[i])));
    scroll.appendChild(record);

    body = el("div");
    scroll.appendChild(body);
    panel.appendChild(scroll);
  }

  function coordinates(lat, lon) {
    return (
      fmt(Math.abs(lat), 2) + "°" + (lat >= 0 ? "N" : "S") + ", " +
      fmt(Math.abs(lon), 2) + "°" + (lon >= 0 ? "E" : "W")
    );
  }

  function token() {
    var field = root.querySelector("[data-workspace-form] [name=csrfmiddlewaretoken]");
    return field ? field.value : "";
  }

  // ---- a person, not a script (the hosted site, once a visit) ------------------------------

  var sitekey = root.getAttribute("data-sitekey");
  var humanScript = null; // a promise, once Cloudflare's script is asked for
  var humanWidget = null; // the widget on the page, if one is

  function dark() {
    var chosen = document.documentElement.getAttribute("data-theme");
    if (chosen === "dark" || chosen === "light") return chosen === "dark";
    return window.matchMedia("(prefers-color-scheme: dark)").matches;
  }

  function forgetHuman() {
    if (humanWidget === null) return;
    try {
      window.turnstile.remove(humanWidget);
    } catch (e) {
      /* gone with its box */
    }
    humanWidget = null;
  }

  // A Turnstile token, from a widget put in `place`. It shows only if Cloudflare has
  // something to ask; most visitors see nothing.
  function humanToken(place) {
    if (!humanScript) {
      humanScript = new Promise(function (resolve, reject) {
        var script = document.createElement("script");
        script.src = root.getAttribute("data-human-script");
        script.async = true;
        script.onload = resolve;
        script.onerror = function () {
          humanScript = null;
          reject(new Error("turnstile"));
        };
        document.head.appendChild(script);
      });
    }
    return humanScript.then(function () {
      return new Promise(function (resolve, reject) {
        forgetHuman();
        var box = el("div", "explore__human");
        place.appendChild(box);
        var late = setTimeout(function () {
          forgetHuman();
          reject(new Error("turnstile"));
        }, 60000);
        function done(value) {
          clearTimeout(late);
          setTimeout(function () {
            forgetHuman(); // not inside Turnstile's own call
            box.remove();
          }, 0);
          if (value) resolve(value);
          else reject(new Error("turnstile"));
        }
        humanWidget = window.turnstile.render(box, {
          sitekey: sitekey,
          language: root.getAttribute("data-human-language") || "auto",
          theme: dark() ? "dark" : "light",
          size: "flexible",
          appearance: "interaction-only",
          callback: done,
          "error-callback": function () {
            done("");
            return true;
          },
        });
      });
    });
  }

  function ask(i, post, human) {
    var sent = { method: post ? "POST" : "GET", credentials: "same-origin" };
    if (post) sent.headers = { "X-CSRFToken": token() };
    if (human) sent.body = new URLSearchParams({ "cf-turnstile-response": human });
    var address = (post ? urls.make : urls.station).replace("STATION", st.id[i]);
    return fetch(address, sent).then(function (response) {
      if (!response.ok) throw new Error(response.status);
      return response.json();
    });
  }

  function load(i) {
    var mine = ++loading;
    var posted = false;
    var asked = 0;
    var checked = 0;
    forgetHuman();
    clearTimeout(pollTimer);
    if (summaries[st.id[i]]) return summary(i, summaries[st.id[i]]);
    waiting(i, { stage: "queued", percent: 0 });

    function answer(data) {
      if (mine !== loading) return;
      if (data.state === "ready") {
        summaries[st.id[i]] = data.summary;
        summary(i, data.summary);
      } else if (data.state === "working") {
        waiting(i, data);
        pollTimer = setTimeout(function () {
          ask(i).then(answer, failed);
        }, 1000);
      } else if (data.state === "human" && sitekey && ++checked <= 2) {
        // The hosted site checks once a visit that a person is asking.
        waiting(i, { stage: "human", percent: 0 });
        humanToken(body.querySelector(".explore__waiting")).then(
          function (human) {
            if (mine === loading) ask(i, true, human).then(answer, failed);
          },
          function () {
            failed(T.not_checked);
          }
        );
      } else if (data.state === "refused" && data.retry && ++asked <= 12) {
        // The site is busy with other stations: this one waits its turn here.
        waiting(i, { stage: "queued", percent: 0 });
        pollTimer = setTimeout(function () {
          ask(i, true).then(answer, failed);
        }, data.retry * 1000);
      } else if (!posted) {
        posted = true;
        ask(i, true).then(answer, failed);
      } else {
        failed(data.message);
      }
    }
    function failed(message) {
      if (mine !== loading) return;
      body.textContent = "";
      var box = el("div", "explore__failed");
      box.appendChild(el("p", "", typeof message === "string" && message ? message : T.failed));
      var again = el("button", "explore__button", T.try_again);
      again.type = "button";
      again.addEventListener("click", function () {
        load(i);
      });
      box.appendChild(again);
      body.appendChild(box);
    }
    ask(i).then(answer, failed);
  }

  function waiting(i, data) {
    var text = data.worker_missing
      ? T.worker_missing
      : data.stage === "human"
        ? T.checking
        : data.stage === "calculate"
          ? T.calculating
          : data.stage === "download"
            ? say(T.getting, st.years[i])
            : T.queued;
    var box = body.querySelector(".explore__waiting");
    if (!box) {
      body.textContent = "";
      box = el("div", "explore__waiting");
      box.setAttribute("role", "status");
      box.appendChild(el("p", "explore__waiting-text"));
      var bar = el("div", "explore__bar");
      bar.appendChild(el("i"));
      box.appendChild(bar);
      box.appendChild(el("p", "explore__waiting-note", T.waiting_note));
      body.appendChild(box);
      var skeleton = el("div", "explore__skeleton");
      for (var n = 0; n < 5; n++) skeleton.appendChild(el("i"));
      skeleton.setAttribute("aria-hidden", "true");
      body.appendChild(skeleton);
    }
    box.querySelector(".explore__waiting-text").textContent = text;
    box.querySelector(".explore__bar i").style.inlineSize = Math.max(4, data.percent || 0) + "%";
  }

  // ---- the station's summary ---------------------------------------------------------------

  function section(heading, note) {
    var box = el("div", "explore__section");
    box.appendChild(el("h3", "", heading));
    if (note) box.appendChild(el("small", "", note));
    return box;
  }

  // What "now" is called: "Last 10 years", or the years themselves where the station's
  // last ones with a value ended long ago.
  function nowWords(t) {
    return t.recent_span ? t.recent_span.join("–") : say(T.last_years, t.recent);
  }

  function summary(i, data) {
    shown = { i: i, data: data };
    body.textContent = "";
    var old = panel.querySelector(".explore__deeper");
    if (old) old.remove();
    if (data.temperature) temperature(data.temperature);
    else if (!data.cards.length) body.appendChild(el("p", "explore__gaps", T.gaps));

    var groups = [["heat", T.heat], ["cold", T.cold], ["rain", T.rain]];
    var period = data.temperature && data.temperature.baseline ? data.temperature.baseline.join("–") : "";
    var recentYears = data.temperature && data.temperature.recent;
    var lately = recentYears && nowWords(data.temperature);
    var compared = !recentYears ? T.whole_record : period ? say(T.compared, lately, period) : lately;
    groups.forEach(function (group) {
      var cards = data.cards.filter(function (card) {
        return card.group === group[0];
      });
      if (!cards.length) return;
      body.appendChild(section(group[1], compared));
      var grid = el("div", "explore__cards");
      cards.forEach(function (card) {
        grid.appendChild(cardOf(card, period, recentYears));
      });
      body.appendChild(grid);
    });

    if (data.records.length) {
      body.appendChild(section(T.records));
      var list = el("ul", "explore__records");
      var day = new Intl.DateTimeFormat(lang, { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" });
      data.records.forEach(function (record) {
        var item = el("li");
        item.appendChild(el("span", "", record.title));
        item.appendChild(el("b", "", withUnit(record.value, 1, record.unit)));
        item.appendChild(el("span", "", day.format(new Date(record.date + "T00:00:00Z"))));
        list.appendChild(item);
      });
      body.appendChild(list);
    }

    if (data.months) {
      body.appendChild(section(T.usual_year, data.months.from + "–" + data.months.to));
      body.appendChild(months(data.months));
    }

    var near = nearby(i, 5);
    if (near.length) {
      body.appendChild(section(T.nearby));
      var places = el("ul", "explore__nearby");
      near.forEach(function (other) {
        var item = el("li");
        var button = el("button");
        button.type = "button";
        button.appendChild(el("b", "", st.name[other[1]]));
        button.appendChild(el("span", "", say(T.years, st.years[other[1]])));
        button.appendChild(el("span", "", say(T.km, fmt(other[0]))));
        button.addEventListener("click", function () {
          select(other[1], { fly: true, push: true });
        });
        item.appendChild(button);
        places.appendChild(item);
      });
      body.appendChild(places);
    }

    var source = el("p", "explore__source");
    var when = new Intl.DateTimeFormat(lang, { day: "numeric", month: "long", year: "numeric", timeZone: "UTC" });
    source.appendChild(document.createTextNode(say(T.source, when.format(new Date(data.downloaded + "T00:00:00Z"))) + " "));
    if (data.source_url) {
      var link = el("a", "", T.noaa_record);
      link.href = data.source_url;
      link.rel = "noopener";
      source.appendChild(link);
    }
    body.appendChild(source);

    var deeper = el("div", "explore__deeper");
    var words = el("p");
    words.appendChild(el("b", "", T.deeper_title));
    words.appendChild(document.createTextNode(data.index_count ? say(T.deeper_text, data.index_count) : T.deeper_gaps));
    deeper.appendChild(words);
    var open = el("button", "explore__button", T.open_workspace);
    open.type = "button";
    open.addEventListener("click", function () {
      var form = root.querySelector("[data-workspace-form]");
      form.querySelector("[name=choose]").value = data.id;
      form.submit();
    });
    deeper.appendChild(open);
    panel.appendChild(deeper);
  }

  function nearby(i, most) {
    var lat = (st.lat[i] * Math.PI) / 180;
    var out = [];
    for (var j = 0; j < st.n; j++) {
      if (j === i) continue;
      var dLat = ((st.lat[j] - st.lat[i]) * Math.PI) / 180;
      if (Math.abs(dLat) > 0.08) continue; // more than 500 km north or south
      var dLon = ((st.lon[j] - st.lon[i]) * Math.PI) / 180;
      var a =
        Math.sin(dLat / 2) * Math.sin(dLat / 2) +
        Math.cos(lat) * Math.cos((st.lat[j] * Math.PI) / 180) * Math.sin(dLon / 2) * Math.sin(dLon / 2);
      var km = 12742 * Math.asin(Math.sqrt(a));
      if (km <= 500) out.push([Math.round(km), j]);
    }
    out.sort(function (a, b) {
      return a[0] - b[0];
    });
    return out.slice(0, most);
  }

  // The year's mean temperature: the headline and the stripes.
  var STRIPES = [
    "#08306b", "#08519c", "#2171b5", "#4292c6", "#6baed6", "#9ecae1", "#c6dbef", "#deebf7",
    "#fee0d2", "#fcbba1", "#fc9272", "#fb6a4a", "#ef3b2c", "#cb181d", "#a50f15", "#67000d",
  ];

  function temperature(t) {
    body.appendChild(el("p", "explore__headline", t.headline));
    var box = el("div", "explore__stripes");
    body.appendChild(box);
    var n = t.values.length;
    var width = box.clientWidth || 400;
    var height = 76;
    var chart = svg("svg", { viewBox: "0 0 " + width + " " + height, preserveAspectRatio: "none", role: "img", "aria-label": t.headline }, box);
    var sizes = t.values
      .filter(function (v) {
        return v != null;
      })
      .map(function (v) {
        return Math.abs(v - t.reference);
      })
      .sort(function (a, b) {
        return a - b;
      });
    var reach = Math.max(0.8, sizes[Math.floor(sizes.length * 0.97)] || 0);
    var step = width / n;
    t.values.forEach(function (v, k) {
      var attrs = { x: (k * step).toFixed(2), y: 0, width: (step + 0.6).toFixed(2), height: height };
      if (v == null) attrs["class"] = "ex-stripe-gap";
      else attrs.fill = STRIPES[clamp(Math.floor((((v - t.reference) / reach + 1) / 2) * 16), 0, 15)];
      svg("rect", attrs, chart);
    });
    var cursor = svg("rect", { "class": "ex-stripe-cursor", y: 1, width: Math.max(step, 3).toFixed(2), height: height - 2, visibility: "hidden" }, chart);

    var years = el("div", "explore__stripes-years");
    years.appendChild(el("span", "", t.first));
    var readout = el("span", "");
    readout.setAttribute("data-readout", "");
    years.appendChild(readout);
    years.appendChild(el("span", "", t.first + n - 1));
    body.appendChild(years);
    box.addEventListener("pointermove", function (event) {
      var left = box.getBoundingClientRect().left;
      var k = clamp(Math.floor(((event.clientX - left) / box.clientWidth) * n), 0, n - 1);
      cursor.setAttribute("x", (k * step).toFixed(2));
      cursor.setAttribute("visibility", "visible");
      var v = t.values[k];
      readout.textContent =
        t.first + k + " · " + (v == null ? T.no_value : withUnit(v, 1, "°C") + " (" + signed(v - t.reference, 1) + ")");
    });
    box.addEventListener("pointerleave", function () {
      cursor.setAttribute("visibility", "hidden");
      readout.textContent = "";
    });

    body.appendChild(el("p", "explore__note", t.baseline ? say(T.stripes_baseline, t.baseline.join("–")) : T.stripes_record));
    var facts = el("ul", "explore__facts");
    function fact(text, strong) {
      var item = el("li");
      item.appendChild(document.createTextNode(text + " "));
      item.appendChild(el("b", "", strong));
      facts.appendChild(item);
    }
    if (t.now != null) fact(nowWords(t), withUnit(t.now, 1, "°C"));
    fact(T.warmest_year, t.warmest_year + " (" + withUnit(t.warmest_value, 1, "°C") + ")");
    if (t.trend) fact(T.trend, t.trend_words);
    if (t.warmest_since_2000 != null && t.warmest_since_2000 >= 5) {
      var item = el("li", "", say(T.warmest_since, t.warmest_since_2000));
      facts.appendChild(item);
    }
    body.appendChild(facts);
  }

  // An index: its number, its series and its trend; opened, with axes and what it means.
  function cardOf(card, period, recentYears) {
    var box = el("div", "explore__card");
    box.setAttribute("data-group", card.group);
    box.setAttribute("role", "button");
    box.tabIndex = 0;
    box.setAttribute("aria-expanded", "false");
    var heading = el("p", "explore__card-title");
    heading.appendChild(el("span", "", card.title));
    box.appendChild(heading);

    var now = card.now != null;
    var value = el("p", "explore__card-value", fmt(now ? card.now : card.mean, card.decimals));
    value.appendChild(el("small", "", unit(card.unit)));
    box.appendChild(value);
    var then = "";
    if (!now) {
      then = recentYears ? T.whole_record : "";
    } else if (card.then != null) {
      var before = fmt(card.then, card.decimals);
      then = before === fmt(card.now, card.decimals) ? T.same : say(card.now > card.then ? T.up_from : T.down_from, before);
    }
    box.appendChild(el("p", "explore__card-then", then));

    var chart = el("div", "explore__card-chart");
    box.appendChild(chart);
    var readout = el("span", "explore__readout");
    readout.hidden = true;
    box.appendChild(readout);

    var trend = el("p", "explore__card-trend");
    trend.setAttribute("data-direction", card.trend ? card.trend.direction : "none");
    trend.appendChild(el("i", "explore__arrow"));
    trend.appendChild(el("span", "", card.trend_words));
    box.appendChild(trend);

    var more = el("div", "explore__card-more");
    more.hidden = true;
    more.appendChild(el("p", "", card.about));
    var facts = [say(T.years_with_data, card.years)];
    if (card.trend) {
      facts.push(
        say(
          T.trend_fit,
          signed(card.trend.slope, card.decimals + 1),
          unit(card.unit),
          signed(card.trend.lower, card.decimals + 1),
          signed(card.trend.upper, card.decimals + 1),
          card.trend.from,
          card.trend.to
        )
      );
    }
    more.appendChild(el("p", "", facts.join(" ")));
    // The key names only what this chart draws.
    var key = [T.chart_key];
    if (card.trend && card.trend.significant) key.push(T.chart_key_trend);
    if (card.then != null && period) key.push(say(T.chart_key_then, period));
    more.appendChild(el("p", "", key.join(" ")));
    var about = el("p");
    about.appendChild(el("span", "explore__code", card.code));
    if (urls.index) {
      about.appendChild(document.createTextNode(" "));
      var link = el("a", "", say(T.about_index, card.code));
      link.href = urls.index.replace("INDEX", card.index);
      about.appendChild(link);
    }
    more.appendChild(about);
    box.appendChild(more);

    function drawChart() {
      series(chart, readout, card, box.getAttribute("aria-expanded") === "true", period);
    }
    function toggle() {
      var open = box.getAttribute("aria-expanded") !== "true";
      box.setAttribute("aria-expanded", String(open));
      more.hidden = !open;
      drawChart();
      if (open) box.scrollIntoView({ block: "nearest", behavior: reduced.matches ? "auto" : "smooth" });
    }
    box.addEventListener("click", function (event) {
      if (event.target.closest("a")) return;
      if (box.getAttribute("aria-expanded") === "true" && event.target.closest(".explore__card-chart, .explore__card-more")) return;
      toggle();
    });
    box.addEventListener("keydown", function (event) {
      if (event.target !== box || (event.key !== "Enter" && event.key !== " ")) return;
      event.preventDefault();
      toggle();
    });
    requestAnimationFrame(drawChart);
    return box;
  }

  function ticks(low, high, most) {
    var raw = (high - low) / most;
    var power = Math.pow(10, Math.floor(Math.log10(raw)));
    var size = [1, 2, 5, 10].map(function (m) {
      return m * power;
    }).filter(function (m) {
      return m >= raw;
    })[0];
    var out = [];
    for (var v = Math.ceil(low / size) * size; v <= high + size * 1e-9; v += size) out.push(Math.round(v / size) * size);
    return out;
  }

  function series(host, readout, card, big, period) {
    host.textContent = "";
    var width = host.clientWidth || 160;
    var height = big ? 190 : 44;
    var left = big ? 38 : 2;
    var right = big ? 10 : 2;
    var top = big ? 10 : 4;
    var bottom = big ? 22 : 4;
    var values = card.values;
    var n = values.length;
    var valid = values.filter(function (v) {
      return v != null;
    });
    var low = Math.min.apply(null, valid);
    var high = Math.max.apply(null, valid);
    if (high === low) high = low + 1;
    var pad = (high - low) * 0.08;
    low -= pad;
    high += pad;
    var marks = big ? ticks(low, high, 4) : [];
    function x(k) {
      return left + (n > 1 ? k / (n - 1) : 0.5) * (width - left - right);
    }
    function y(v) {
      return top + (1 - (v - low) / (high - low)) * (height - top - bottom);
    }
    var chart = svg("svg", { viewBox: "0 0 " + width + " " + height, height: height, role: "img", "aria-label": card.title + ": " + card.trend_words }, host);

    if (big) {
      marks.forEach(function (v) {
        svg("line", { "class": "ex-rule", x1: left, x2: width - right, y1: y(v), y2: y(v) }, chart);
        var text = svg("text", { "class": "ex-tick", x: left - 7, y: y(v) + 4, "text-anchor": "end" }, chart);
        text.textContent = fmt(v, Math.abs(v) < 10 && marks[1] - marks[0] < 1 ? 1 : 0);
      });
      var every = n > 90 ? 20 : n > 45 ? 10 : 5;
      for (var year = Math.ceil(card.first / every) * every; year < card.first + n; year += every) {
        var text = svg("text", { "class": "ex-tick", x: x(year - card.first), y: height - 5, "text-anchor": "middle" }, chart);
        text.textContent = year;
      }
      if (card.then != null && period) {
        // The years "then" is the average of: a band at its level.
        var years = period.split("–").map(Number);
        var from = clamp(years[0] - card.first, 0, n - 1);
        var to = clamp(years[1] - card.first, 0, n - 1);
        svg("rect", { "class": "ex-base", x: x(from), y: y(card.then) - 1.5, width: Math.max(x(to) - x(from), 1), height: 3, rx: 1.5 }, chart);
      }
    }

    function line(points, cls, alone) {
      var d = "";
      var pen = false;
      points.forEach(function (v, k) {
        if (v == null) {
          pen = false;
          return;
        }
        d += (pen ? "L" : "M") + x(k).toFixed(1) + " " + y(v).toFixed(1);
        // A year alone between gaps has no line to either side: a point.
        if (alone && !pen && (k === n - 1 || points[k + 1] == null)) {
          svg("circle", { "class": "ex-point", cx: x(k), cy: y(v), r: 1.2 }, chart);
        }
        pen = true;
      });
      svg("path", { "class": cls, d: d }, chart);
    }
    line(values, "ex-line ex-line--years", true);
    line(
      values.map(function (v, k) {
        var sum = 0;
        var count = 0;
        for (var j = Math.max(0, k - 5); j <= Math.min(n - 1, k + 5); j++) {
          if (values[j] != null) {
            sum += values[j];
            count++;
          }
        }
        return count >= 6 ? sum / count : null;
      }),
      "ex-line ex-line--smooth"
    );

    if (big && card.trend && card.trend.significant) {
      var a = card.trend.from - card.first;
      var b = card.trend.to - card.first;
      var end = card.trend.intercept + (card.trend.slope / 10) * (b - a);
      svg("line", { "class": "ex-trend", x1: x(a), y1: y(card.trend.intercept), x2: x(b), y2: y(end) }, chart);
    }

    var rule = svg("line", { "class": "ex-cursor", y1: top, y2: height - bottom, visibility: "hidden" }, chart);
    var dot = svg("circle", { "class": "ex-cursor-dot", r: 4, visibility: "hidden" }, chart);
    host.onpointermove = function (event) {
      var box = host.getBoundingClientRect();
      var k = clamp(Math.round(((event.clientX - box.left - left) / (width - left - right)) * (n - 1)), 0, n - 1);
      // The nearest year with a value.
      for (var off = 0; off < n && values[k] == null; off++) {
        if (values[k - off] != null) k -= off;
        else if (values[k + off] != null) k += off;
      }
      if (values[k] == null) return;
      rule.setAttribute("x1", x(k));
      rule.setAttribute("x2", x(k));
      dot.setAttribute("cx", x(k));
      dot.setAttribute("cy", y(values[k]));
      rule.setAttribute("visibility", "visible");
      dot.setAttribute("visibility", "visible");
      readout.textContent = card.first + k + " · " + withUnit(values[k], card.decimals, card.unit);
      readout.hidden = false;
    };
    host.onpointerleave = function () {
      rule.setAttribute("visibility", "hidden");
      dot.setAttribute("visibility", "hidden");
      readout.hidden = true;
    };
  }

  // A usual year: each month's daily highs and lows as a bar, and its rain below.
  function months(m) {
    var box = el("div", "explore__months");
    var keyLine = el("p", "explore__months-key");
    var parts = [["is-temp", T.highs_lows]];
    if (m.rain) parts.push(["is-rain", T.rain_month]); // a record can lack the rain's months
    parts.forEach(function (pair) {
      var item = el("span");
      item.appendChild(el("i", pair[0]));
      item.appendChild(document.createTextNode(pair[1]));
      keyLine.appendChild(item);
    });
    var readout = el("span", "explore__readout");
    readout.hidden = true;
    box.appendChild(keyLine);
    box.appendChild(readout);
    requestAnimationFrame(function () {
      var width = box.clientWidth - 28 || 380;
      var chart = svg("svg", { viewBox: "0 0 " + width + " 168", height: 168, role: "img", "aria-label": T.usual_year }, box);
      var band = width / 12;
      var low = Math.min.apply(null, m.low);
      var high = Math.max.apply(null, m.high);
      var wettest = (m.rain && Math.max.apply(null, m.rain)) || 1;
      var names = new Intl.DateTimeFormat(lang, { month: "short", timeZone: "UTC" });
      var letters = new Intl.DateTimeFormat(lang, { month: "narrow", timeZone: "UTC" });
      function y(v) {
        return 16 + (1 - (v - low) / (high - low || 1)) * 74;
      }
      var warmest = m.high.indexOf(high);
      var coldest = m.low.indexOf(low);
      var rainiest = m.rain ? m.rain.indexOf(wettest) : -1;
      for (var k = 0; k < 12; k++) {
        var cx = band * (k + 0.5);
        var bar = Math.min(band * 0.46, 16);
        svg("rect", { "class": "ex-high-low", x: cx - bar / 2, y: y(m.high[k]), width: bar, height: Math.max(y(m.low[k]) - y(m.high[k]), 3), rx: Math.min(bar / 2, 4) }, chart);
        var tall = m.rain ? (m.rain[k] / wettest) * 30 : 0;
        if (m.rain) svg("rect", { "class": "ex-rain", x: cx - bar / 2, y: 148 - tall, width: bar, height: Math.max(tall, 1), rx: Math.min(bar / 2, 2) }, chart);
        var letter = svg("text", { "class": "ex-tick", x: cx, y: 164, "text-anchor": "middle" }, chart);
        letter.textContent = letters.format(new Date(Date.UTC(2001, k, 15)));
        var words = [];
        if (k === warmest) words.push([fmt(m.high[k]) + "°", y(m.high[k]) - 5]);
        if (k === coldest) words.push([fmt(m.low[k]) + "°", y(m.low[k]) + 13]);
        if (k === rainiest) words.push([withUnit(m.rain[k], 0, "mm"), 148 - tall - 5]);
        words.forEach(function (word) {
          var text = svg("text", { "class": "ex-tick", x: cx, y: word[1], "text-anchor": "middle" }, chart);
          text.textContent = word[0];
        });
      }
      chart.addEventListener("pointermove", function (event) {
        var k = clamp(Math.floor(((event.clientX - chart.getBoundingClientRect().left) / width) * 12), 0, 11);
        readout.textContent =
          names.format(new Date(Date.UTC(2001, k, 15))) + " · " + fmt(m.low[k]) + " – " +
          withUnit(m.high[k], 0, "°C") + (m.rain ? " · " + withUnit(m.rain[k], 0, "mm") : "");
        readout.hidden = false;
      });
      chart.addEventListener("pointerleave", function () {
        readout.hidden = true;
      });
    });
    return box;
  }

  // ---- starting --------------------------------------------------------------------------

  function fromAddress(jump) {
    var asked = new URLSearchParams(location.search);
    var id = asked.get("station");
    var i = id && st ? st.at[id] : null;
    if (i != null) select(i, { fly: true, jump: jump });
    else if (selected >= 0) close(false);
    // What the landing page's search found no station for (#475): the map's own search,
    // with the words in it.
    if (jump && i == null && asked.get("q")) {
      input.value = asked.get("q");
      input.focus();
    }
  }

  function takeStations(data) {
    var n = data.id.length;
    st = data;
    st.n = n;
    st.x = new Float64Array(n);
    st.y = new Float64Array(n);
    st.years = new Uint16Array(n);
    st.bucket = new Uint8Array(n);
    st.key = new Array(n);
    st.at = {};
    for (var i = 0; i < n; i++) {
      st.x[i] = lonX(data.lon[i]);
      st.y[i] = latY(data.lat[i]);
      st.years[i] = data.last[i] - data.first[i] + 1;
      st.bucket[i] = st.years[i] >= 100 ? 2 : st.years[i] >= 60 ? 1 : 0;
      st.key[i] = key(data.name[i]);
      st.at[data.id[i]] = i;
    }
    index();
    invalidate();
    fromAddress(true);
  }

  readColours();
  resize();
  new ResizeObserver(function () {
    var before = W;
    resize();
    if (shown && before && before !== W) summary(shown.i, shown.data); // the charts, at the new width
  }).observe(root);
  document.addEventListener("climpact:themechange", function () {
    readColours();
    invalidate();
  });
  window.matchMedia("(prefers-color-scheme: dark)").addEventListener("change", function () {
    readColours();
    invalidate();
  });
  window.addEventListener("popstate", function () {
    fromAddress(false);
  });
  document.addEventListener("keydown", function (event) {
    if (event.key === "Escape" && selected >= 0 && results.hidden) close(true);
  });

  fetch(root.getAttribute("data-world"))
    .then(function (response) {
      return response.json();
    })
    .then(function (data) {
      world = {
        land: path(data.land, data.scale, true),
        lakes: path(data.lakes, data.scale, true),
        borders: path(data.borders, data.scale, false),
        places: data.places.map(function (place) {
          return { name: place[0], x: lonX(place[1]), y: latY(place[2]), rank: place[3] };
        }),
      };
      invalidate();
    });

  fetch(urls.stations, { credentials: "same-origin" })
    .then(function (response) {
      if (!response.ok) throw new Error(response.status);
      return response.json();
    })
    .then(takeStations)
    .catch(function () {});
})();
