// Diamond (tread) plate for calibrate-models.mjs: draws the pattern as tileable textures and
// lays them on a part at real-world scale. Everything is computed, so runs are repeatable.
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
const CELLS = 2; // per texture side
const SIZE = 512; // px
const TILE = CELL * CELLS; // metres per texture repeat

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

/** PNGs: gray color, the normal map, and occlusion / roughness / metalness in R / G / B. */
async function drawTextures() {
  const step = TILE / SIZE;
  const depth = Float64Array.from({ length: SIZE * SIZE }, (_, i) =>
    inside(((i % SIZE) + 0.5) * step, (Math.floor(i / SIZE) + 0.5) * step),
  );
  const at = (list, col, row) => list[((row + SIZE) % SIZE) * SIZE + ((col + SIZE) % SIZE)];
  const height = depth.map((d) => BAR.height * smoothstep(0, FLANK, d));

  const normal = Buffer.alloc(SIZE * SIZE * 3);
  const orm = Buffer.alloc(SIZE * SIZE * 3);
  const color = Buffer.alloc(SIZE * SIZE * 3);
  for (let row = 0; row < SIZE; row++)
    for (let col = 0; col < SIZE; col++) {
      // Image rows run down, glTF's green axis up: hence the sign of `up`.
      const right = (at(height, col - 1, row) - at(height, col + 1, row)) / (2 * step);
      const up = (at(height, col, row + 1) - at(height, col, row - 1)) / (2 * step);
      const scale = 127.5 / Math.hypot(right, up, 1);
      const i = (row * SIZE + col) * 3;
      normal[i] = Math.round(127.5 + right * scale);
      normal[i + 1] = Math.round(127.5 + up * scale);
      normal[i + 2] = Math.round(127.5 + scale);
      const d = at(depth, col, row);
      const top = smoothstep(0, FLANK, d);
      const foot = smoothstep(-0.006, 0, d) * (1 - smoothstep(0, FLANK * 0.7, d));
      orm[i] = Math.round(255 * (1 - 0.35 * foot));
      orm[i + 1] = Math.round(255 * (1 - 0.3 * top)); // bars are worn smoother
      orm[i + 2] = 255;
      const tone = (TONE.plate + (1 - TONE.plate) * top) * (1 - foot) + TONE.foot * foot;
      color.fill(Math.round(255 * (1.055 * tone ** (1 / 2.4) - 0.055)), i, i + 3); // sRGB
    }
  const png = (data) =>
    sharp(data, { raw: { width: SIZE, height: SIZE, channels: 3 } })
      .png({ compressionLevel: 9 })
      .toBuffer();
  return { color: await png(color), normal: await png(normal), orm: await png(orm) };
}

/** Puts the textures on `material`; a second run finds them by name. */
async function setTextures(doc, material) {
  const images = await drawTextures();
  const texture = (kind) => {
    const name = `diamond-plate-${kind}`;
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
 * Lays the texture flat on every face in world metres, so bars are one size everywhere.
 * Needs flat shading (each face its own corners), as the exporter writes boxes.
 */
function setUVs(doc, node, prim) {
  const m = node.getWorldMatrix();
  const position = prim.getAttribute("POSITION");
  const normal = prim.getAttribute("NORMAL");
  const turn = ([x, y, z]) => [0, 1, 2].map((k) => m[k] * x + m[4 + k] * y + m[8 + k] * z);
  const dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
  const unit = (a) => a.map((x) => x / Math.hypot(...a));
  const uv = new Float32Array(position.getCount() * 2);
  for (let i = 0; i < position.getCount(); i++) {
    const p = turn(position.getElement(i, [])).map((x, k) => x + m[12 + k]);
    const n = unit(turn(normal.getElement(i, [])));
    // The texture's right runs along the truck on faces that look sideways, else across it;
    // its up completes a right-handed frame, so no face shows the pattern inside out.
    const axis = Math.abs(n[0]) > 0.7 ? [0, 0, -Math.sign(n[0])] : [n[2] < -0.7 ? -1 : 1, 0, 0];
    const right = unit(axis.map((x, k) => x - n[k] * dot(axis, n)));
    const up = [
      n[1] * right[2] - n[2] * right[1],
      n[2] * right[0] - n[0] * right[2],
      n[0] * right[1] - n[1] * right[0],
    ];
    uv.set([dot(p, right) / TILE, -dot(p, up) / TILE], i * 2);
  }
  const accessor =
    prim.getAttribute("TEXCOORD_0") ??
    doc.createAccessor().setType("VEC2").setBuffer(position.getBuffer());
  prim.setAttribute("TEXCOORD_0", accessor.setNormalized(false).setArray(uv));
}

/** Turns every part in `material` into diamond plate. Color and factors stay the caller's. */
export async function applyDiamondPlate(doc, material) {
  await setTextures(doc, material);
  for (const node of doc.getRoot().listNodes())
    for (const prim of node.getMesh()?.listPrimitives() ?? [])
      if (prim.getMaterial() === material) setUVs(doc, node, prim);
}
