// Relief patterns for calibrate-models.mjs, diamond (tread) plate, grille mesh and powder coat: draws each as
// tileable textures and lays them on a part at real-world scale. Everything is computed, so runs
// are repeatable.
import { TextureInfo } from "@gltf-transform/core";
import sharp from "sharp";

/**
 * The raised bars, in metres. Real ones are 25-30 mm long, but that is under 3 pixels at the
 * builder's default camera (17 m away), where they blur into plain gray.
 */
const BAR = { length: 0.08, width: 0.022, height: 0.0034, gap: 0.007 };
/** Width of the slope from the plate up to a bar's flat top. */
const FLANK = 0.0066;
/**
 * Brightness (linear) of the plate and of the grime around the bars' feet; the worn bars
 * are 1. This contrast is what still shows from afar, where the normals average out to flat
 * and the overhead light strip would turn an even plate white. Lower looks like black
 * plate, higher washes the pattern out.
 */
const TONE = { plate: 0.55, foot: 0.15 };
/**
 * The smallest square that repeats: one bar at +45° on its corners and one at -45° in its
 * middle, so each bar's ends point at the sides of its neighbors.
 */
const CELL = Math.SQRT2 * (BAR.length / 2 + BAR.width / 2 + BAR.gap);

const smoothstep = (lo, hi, x) => {
  const t = Math.min(1, Math.max(0, (x - lo) / (hi - lo)));
  return t * t * (3 - 2 * t);
};

/** How far a point (metres, from a bar's center, along and across it) is inside its lens outline. */
const insideBar = (along, across) =>
  (BAR.width / 2) * (1 - (2 * along / BAR.length) ** 2) - Math.abs(across);

/** Same for the nearest bar of the pattern; negative on the plate between bars. */
function inside(x, y) {
  // Position within the cell; no bar reaches past its own half of it.
  const u = x - Math.floor(x / CELL) * CELL;
  const v = y - Math.floor(y / CELL) * CELL;
  const bar = (cx, cy, turn) =>
    insideBar((u - cx + turn * (v - cy)) / Math.SQRT2, (v - cy - turn * (u - cx)) / Math.SQRT2);
  return Math.max(
    bar(CELL / 2, CELL / 2, -1),
    ...[0, CELL].flatMap((cx) => [bar(cx, 0, 1), bar(cx, CELL, 1)]),
  );
}

/**
 * Draws a pattern, `tile` being its [width, height] in metres, as PNGs: gray color, the normal
 * map, and occlusion / roughness / metalness in R / G / B. `height(x, y)` is the relief in
 * metres; `finish(x, y)` gives { tone, occlusion, roughness }, tone being linear brightness.
 */
async function drawTextures({ size, tile, height: relief, finish }) {
  const step = tile.map((side) => side / size);
  const spot = (col, row) => [(col + 0.5) * step[0], (row + 0.5) * step[1]];
  const height = Float64Array.from({ length: size * size }, (_, i) =>
    relief(...spot(i % size, Math.floor(i / size))),
  );
  const at = (col, row) => height[((row + size) % size) * size + ((col + size) % size)];

  const normal = Buffer.alloc(size * size * 3);
  const orm = Buffer.alloc(size * size * 3);
  const color = Buffer.alloc(size * size * 3);
  for (let row = 0; row < size; row++)
    for (let col = 0; col < size; col++) {
      // Image rows run down, glTF's green axis up: hence the sign of `up`.
      const right = (at(col - 1, row) - at(col + 1, row)) / (2 * step[0]);
      const up = (at(col, row + 1) - at(col, row - 1)) / (2 * step[1]);
      const scale = 127.5 / Math.hypot(right, up, 1);
      const i = (row * size + col) * 3;
      normal[i] = Math.round(127.5 + right * scale);
      normal[i + 1] = Math.round(127.5 + up * scale);
      normal[i + 2] = Math.round(127.5 + scale);
      const { tone, occlusion, roughness } = finish(...spot(col, row));
      orm[i] = Math.round(255 * occlusion);
      orm[i + 1] = Math.round(255 * roughness);
      orm[i + 2] = 255;
      const srgb = tone <= 0.0031308 ? 12.92 * tone : 1.055 * tone ** (1 / 2.4) - 0.055;
      color.fill(Math.round(255 * srgb), i, i + 3);
    }
  const png = (data) =>
    sharp(data, { raw: { width: size, height: size, channels: 3 } })
      .png({ compressionLevel: 9 })
      .toBuffer();
  return { color: await png(color), normal: await png(normal), orm: await png(orm) };
}

const DIAMOND_PLATE = {
  name: "diamond-plate",
  size: 512,
  tile: [CELL * 2, CELL * 2],
  height: (x, y) => BAR.height * smoothstep(0, FLANK, inside(x, y)),
  finish: (x, y) => {
    const d = inside(x, y);
    const top = smoothstep(0, FLANK, d);
    const foot = smoothstep(-0.006, 0, d) * (1 - smoothstep(0, FLANK * 0.7, d));
    return {
      tone: (TONE.plate + (1 - TONE.plate) * top) * (1 - foot) + TONE.foot * foot,
      occlusion: 1 - 0.35 * foot,
      roughness: 1 - 0.3 * top, // bars are worn smoother
    };
  },
};

/** One diamond opening of the grille mesh and the strand between two, in metres. */
const MESH = { width: 0.044, height: 0.028, strand: 0.0075, relief: 0.004 };

/** How far a point is from the middle of the nearest strand, as a share of its half width. */
function offStrand(x, y) {
  const u = x / MESH.width;
  const v = y / MESH.height;
  const nearest = (t) => Math.abs(t - Math.round(t));
  // Distance between neighboring strands, which cross the openings' corners.
  const pitch = (MESH.width * MESH.height) / Math.hypot(MESH.width, MESH.height);
  return (Math.min(nearest(u + v), nearest(u - v)) * pitch) / (MESH.strand / 2);
}

const GRILLE_MESH = {
  name: "grille-mesh",
  size: 256,
  tile: [MESH.width * 2, MESH.height * 2],
  height: (x, y) => MESH.relief * Math.sqrt(Math.max(0, 1 - offStrand(x, y) ** 2)), // round
  finish: (x, y) => {
    const strand = 1 - smoothstep(0.8, 1.15, offStrand(x, y));
    // The openings: dark, and with nothing to catch the light.
    return { tone: 0.04 + 0.96 * strand, occlusion: 0.05 + 0.95 * strand, roughness: 1 - 0.55 * strand };
  },
};

/** The orange-peel grain of textured powder coat, in metres; real grain (1 mm) would not show. */
const GRAIN = { size: 0.0025, count: 64, height: 0.0006 };

/** Repeatable pseudo-random value (0-1) of a grain. */
const random = (col, row) => {
  let h = Math.imul(col + 1, 374761393) ^ Math.imul(row + 1, 668265263);
  h = Math.imul(h ^ (h >>> 13), 1274126177);
  return ((h ^ (h >>> 16)) >>> 0) / 2 ** 32;
};

/** Smooth noise (0-1) that repeats every GRAIN.count grains. */
function grain(x, y) {
  const [u, v] = [x / GRAIN.size, y / GRAIN.size];
  const [col, row] = [Math.floor(u), Math.floor(v)];
  const at = (c, r) => random((c + GRAIN.count) % GRAIN.count, (r + GRAIN.count) % GRAIN.count);
  const mix = (a, b, t) => a + (b - a) * smoothstep(0, 1, t);
  return mix(
    mix(at(col, row), at(col + 1, row), u - col),
    mix(at(col, row + 1), at(col + 1, row + 1), u - col),
    v - row,
  );
}

const POWDER_COAT = {
  name: "powder-coat",
  size: 256,
  tile: [GRAIN.size * GRAIN.count, GRAIN.size * GRAIN.count],
  height: (x, y) => GRAIN.height * grain(x, y),
  finish: (x, y) => ({ tone: 0.25 + 0.75 * grain(x, y), occlusion: 1, roughness: 1 }),
};

/** Puts the textures on `material`; a second run finds them by name. */
async function setTextures(doc, material, pattern) {
  const images = await drawTextures(pattern);
  const texture = (kind) => {
    const name = `${pattern.name}-${kind}`;
    const found = doc.getRoot().listTextures().find((t) => t.getName() === name);
    return (found ?? doc.createTexture(name)).setImage(images[kind]).setMimeType("image/png");
  };
  const orm = texture("orm");
  material
    .setBaseColorTexture(texture("color"))
    .setNormalTexture(texture("normal"))
    .setNormalScale(1)
    .setMetallicRoughnessTexture(orm)
    .setOcclusionTexture(orm)
    .setOcclusionStrength(1);
  for (const info of [
    material.getBaseColorTextureInfo(),
    material.getNormalTextureInfo(),
    material.getMetallicRoughnessTextureInfo(),
    material.getOcclusionTextureInfo(),
  ])
    info
      .setTexCoord(0)
      .setWrapS(TextureInfo.WrapMode.REPEAT)
      .setWrapT(TextureInfo.WrapMode.REPEAT)
      .setMagFilter(TextureInfo.MagFilter.LINEAR)
      .setMinFilter(TextureInfo.MinFilter.LINEAR_MIPMAP_LINEAR);
}

/**
 * Gives each triangle of a smoothly shaded part its own corners, so the texture can lie flat on
 * it; the normals, and so the shading, stay. Parts exported with flat shading already have them.
 */
function splitCorners(doc, prim) {
  const index = prim.getIndices();
  if (!index) return;
  const position = prim.getAttribute("POSITION");
  const normal = prim.getAttribute("NORMAL");
  const list = Array.from({ length: index.getCount() }, (_, i) => index.getScalar(i));
  const smooth = list.some((v, i) => {
    if (i % 3) return false;
    const face = faceNormal(list.slice(i, i + 3).map((k) => position.getElement(k, [])));
    // A sliver has no direction of its own.
    return face && list.slice(i, i + 3).some((k) => Math.abs(dot(normal.getElement(k, []), face)) < 0.99);
  });
  if (!smooth) return;
  for (const name of prim.listSemantics()) {
    const old = prim.getAttribute(name);
    const width = old.getElementSize();
    const array = new Float32Array(list.length * width);
    list.forEach((v, i) => array.set(old.getElement(v, []), i * width));
    prim.setAttribute(
      name,
      doc.createAccessor().setType(old.getType()).setArray(array).setBuffer(old.getBuffer()),
    );
  }
  prim.setIndices(null);
}

const dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
const cross = (a, b) => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
const unit = (a) => a.map((x) => x / Math.hypot(...a));

/** Direction a triangle faces, by its winding; null when it has no area. */
function faceNormal([a, b, c]) {
  const n = cross(b.map((x, k) => x - a[k]), c.map((x, k) => x - a[k]));
  return Math.hypot(...n) > 1e-12 ? unit(n) : null;
}

/** Lays the texture flat on every face in world metres, so the pattern is one size everywhere. */
function setUVs(doc, node, prim, tile) {
  splitCorners(doc, prim);
  const m = node.getWorldMatrix();
  const position = prim.getAttribute("POSITION");
  const normal = prim.getAttribute("NORMAL");
  const turn = ([x, y, z]) => [0, 1, 2].map((k) => m[k] * x + m[4 + k] * y + m[8 + k] * z);
  const place = (i) => turn(position.getElement(i, [])).map((x, k) => x + m[12 + k]);
  const uv = new Float32Array(position.getCount() * 2);
  for (let i = 0; i < position.getCount(); i++) {
    const p = place(i);
    let n = unit(turn(normal.getElement(i, [])));
    if (!prim.getIndices()) {
      // Split corners keep their smooth normals: use the triangle's own direction, on their side.
      const first = i - (i % 3);
      const face = faceNormal([place(first), place(first + 1), place(first + 2)]);
      if (face) n = dot(face, n) < 0 ? face.map((x) => -x) : face;
    }
    // The texture's right runs along the truck on faces that look sideways, else across it;
    // its up completes a right-handed frame, so no face shows the pattern inside out.
    const axis = Math.abs(n[0]) > 0.7 ? [0, 0, -Math.sign(n[0])] : [n[2] < -0.7 ? -1 : 1, 0, 0];
    const right = unit(axis.map((x, k) => x - n[k] * dot(axis, n)));
    const up = cross(n, right);
    uv.set([dot(p, right) / tile[0], -dot(p, up) / tile[1]], i * 2);
  }
  // Its own list: moved parts share theirs with the part they came from.
  prim.setAttribute(
    "TEXCOORD_0",
    doc.createAccessor().setType("VEC2").setArray(uv).setBuffer(position.getBuffer()),
  );
}

/** Gives every part in `material` the pattern. Color and factors stay the caller's. */
async function applyPattern(doc, material, pattern) {
  await setTextures(doc, material, pattern);
  for (const node of doc.getRoot().listNodes())
    for (const prim of node.getMesh()?.listPrimitives() ?? [])
      if (prim.getMaterial() === material) setUVs(doc, node, prim, pattern.tile);
}

export const applyDiamondPlate = (doc, material) => applyPattern(doc, material, DIAMOND_PLATE);
export const applyGrilleMesh = (doc, material) => applyPattern(doc, material, GRILLE_MESH);
export const applyPowderCoat = (doc, material) => applyPattern(doc, material, POWDER_COAT);
