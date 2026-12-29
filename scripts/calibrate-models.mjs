// Makes freshly exported catalog GLBs work in the builder. Run after replacing a file in
// public/models/; safe to repeat (git is the backup). Rewrites the files in place.
//   npm run models:calibrate                      every model
//   npm run models:calibrate -- "<file>.glb" ...  only these
// 1. Spec/gloss -> metal/rough: three.js ignores spec/gloss, so colors would be lost.
// 2. Names each model's paint material: the builder recolors by name (lib/paint.ts).
// 3. Parts with no material: three.js would render them with its fully metallic, fully
//    rough default, which reads as black in the studio lighting. In a painted body they
//    are its panels and join the paint; elsewhere they get a silver metal.
// 4. Door skins the exporter left as black plastic (`skins`) join the paint.
// 5. Drops KHR_materials_ior / _specular: step 1 leaves ior 1000 on every part, which makes
//    plastic, glass and rubber reflect like a dull mirror from every angle (flat, washed out).
// 6. Gives materials their real finish (`looks`, 3D-MODELING-GUIDELINES §3); the exports
//    have one roughness for everything, no metal, and a pink "Aluminio".
// 7. Moves the headlights' light sources (`lamps`) to their own glowing material, which
//    the lights button brightens (lib/truck-lights.ts).
// 8. Moves parts exported in the wrong material to the right one, by position (`moves`).
// 9. Turns triangles that face away from their normals (`rewind`): mirrored parts were
//    exported inside out, which makes the clearcoat hide the paint behind a gray reflection.
// 10. Replaces exported photo textures: `diamondPlate`, `grilleMesh`
//     and `powderCoat` finishes get a generated pattern (patterns.mjs).
// Budgets (triangles, materials) are not touched: see `npm run models:check`.
import { readFileSync, writeFileSync } from "node:fs";
import { NodeIO } from "@gltf-transform/core";
import { ALL_EXTENSIONS, KHRMaterialsClearcoat } from "@gltf-transform/extensions";
import { getBounds, metalRough, prune } from "@gltf-transform/functions";
import { MeshoptDecoder, MeshoptEncoder } from "meshoptimizer";
import { DECK_MATERIAL as DECK, PAINT_MATERIAL } from "../lib/paint.ts";
import { HEADLIGHT_MATERIAL } from "../lib/truck-lights.ts";
import { applyDiamondPlate, applyGrilleMesh, applyPowderCoat } from "./patterns.mjs";

const { vehicle, upfit } = PAINT_MATERIAL;
/**
 * Finishes by kind (§3). `color` is sRGB; without it the part keeps its exported color, and
 * without `alpha` its exported opacity. `clearcoat` adds a mirror-smooth outer layer.
 * `diamondPlate`, `grilleMesh` and `powderCoat` swap the exported textures for that
 * pattern, whose roughness map scales `roughness` down on the raised parts.
 */
const LOOK = {
  chrome: { color: "#E8EAED", metallic: 1, roughness: 0.12 },
  aluminum: { color: "#B8BEC6", metallic: 1, roughness: 0.35 },
  diamondPlate: { color: "#E8EAED", metallic: 1, roughness: 0.3, diamondPlate: true },
  alloyWheel: { color: "#C6CACF", metallic: 1, roughness: 0.28 },
  alloyWheelInset: { color: "#8E9399", metallic: 1, roughness: 0.4 },
  sheetMetal: { metallic: 1, roughness: 0.45 },
  glass: { color: "#0C131C", metallic: 0, roughness: 0.05 },
  lens: { metallic: 0, roughness: 0.05 },
  // See-through colored glass, with a clearcoat for the sharp highlight blending alone dulls.
  amberGlass: { color: "#FF9500", alpha: 0.6, metallic: 0, roughness: 0.05, clearcoat: true },
  orangeLens: { color: "#FF7A00", alpha: 0.55, metallic: 0, roughness: 0.05, clearcoat: true },
  glossBlack: { metallic: 0, roughness: 0.15 },
  satinBlack: { color: "#1F2022", metallic: 0, roughness: 0.42 },
  grilleMesh: { color: "#2A2C2F", metallic: 0, roughness: 0.9, grilleMesh: true },
  gold: { color: "#C8A44A", metallic: 0.4, roughness: 0.3 },
  blackPowderCoat: { color: "#5C5F64", metallic: 0, roughness: 0.7, powderCoat: true },
  plastic: { metallic: 0, roughness: 0.65 },
  rubber: { color: "#111214", metallic: 0, roughness: 0.9 },
};

/**
 * Per file: `paint` is [name, the exporter's name for the material carrying the paint color];
 * `bare` says where material-less parts go ("paint" or the default "metal");
 * `skins` moves parts of a material into the paint when `test(size)` holds, size being
 * the part's [x, y, z] extent in metres. Unpainted models have no `paint`.
 * `looks` maps the exporter's material names to a finish; ones not listed only lose step 5's
 * extensions. `lamps` lists the materials the headlights' light sources were exported in, and
 * the box around them ([x, y, z] in metres, both sides of the truck) that tells them apart
 * from the other parts in those materials. Each of `moves` hands the triangles of the `from`
 * materials inside its box (none: all of them) over to material `to`, made if missing;
 * `whole` takes only connected pieces that fit inside the box. `rewind` fixes inside-out
 * triangles in every part of the model.
 */
const MODELS = {
  "RAM 2500HD CC.glb": {
    paint: [vehicle, "Paint metallic"],
    // Cab doors and side panels: tall, thin slabs; the exporter made them "plastico".
    skins: { from: "plastico", test: ([x, y, z]) => x < 0.4 && y > 1.1 && z > 0.9 },
    looks: {
      cromado: LOOK.chrome,
      Aluminio: LOOK.aluminum, // tow hooks and brake discs
      "*3": LOOK.alloyWheel,
      "*2": LOOK.alloyWheelInset,
      "Vidro Fume": LOOK.lens, // smoked side glass: keeps its own tint and opacity
      "lente branca": LOOK.lens, // also the windshield
      "lente laranja": LOOK.amberGlass, // roof marker lights
      "mirror-signal": LOOK.orangeLens, // made by `moves`
      "lente vermelha": LOOK.lens,
      "Black piano": LOOK.glossBlack,
      plastico: LOOK.plastic,
      Material4: LOOK.satinBlack, // front bumper, grille and its surround, mirrors; see `moves`
      PNEUBF1: LOOK.rubber,
    },
    moves: [
      // The rest of the front end, exported as gray plastic (shared with the interior) and
      // aluminum (shared with the brake discs), is the same satin black on the real truck.
      // Lower mesh, tow hooks and fog light bezels:
      { from: ["plastico", "Aluminio"], to: "Material4", min: [-0.9, 0.5, -2.75], max: [0.9, 0.7, -2.34] },
      // Lip under the bumper:
      { from: ["plastico"], to: "Material4", min: [-0.88, 0.29, -2.7], max: [0.88, 0.45, -2.18] },
      // Mirror housings and arms, left and right (the caps stay chrome). `whole`: the cab's
      // window trim passes through the same boxes.
      { from: ["plastico"], to: "Material4", whole: true, min: [-1.25, 1.27, -1.17], max: [-0.77, 1.53, -0.8] },
      { from: ["plastico"], to: "Material4", whole: true, min: [0.77, 1.27, -1.17], max: [1.25, 1.53, -0.8] },
      // Turn signals on the mirrors, exported in the roof lights' material.
      { from: ["lente laranja"], to: "mirror-signal", min: [-1.25, 1.4, -1], max: [1.25, 1.55, -0.8] },
      // Tread and sidewall are the same rubber: one material (budget, §2).
      { from: ["PNEUBF2"], to: "PNEUBF1" },
    ],
    lamps: { from: ["Aluminio"], min: [-0.95, 0.9, -2.6], max: [0.95, 1.15, -2.1] },
  },
  "Chevrolet express 3500.glb": {
    paint: [vehicle, "[0128_White]"],
    looks: {
      "[Color_008]": LOOK.glass, // windshield and side windows
      "000000 Black": LOOK.rubber,
      "<Maroon>": LOOK.alloyWheel,
      "696969ff": LOOK.sheetMetal, // lug nuts
      "[0038_Orange]": LOOK.amberGlass, // turn signals
      "[Gold]": LOOK.gold, // bowtie badge
      Material4: LOOK.satinBlack, // made by `moves`: the Ram's black trim, by the Ram's name
      [DECK]: LOOK.blackPowderCoat, // front bumper, made by `moves`
      "[Gray6]": LOOK.grilleMesh, // exported as flat panels
    },
    moves: [
      // Front bumper, top and face; first, as the next move takes the rest of its materials.
      { from: ["[Color_007]", "<Black>1"], to: DECK, min: [1.9, 0.3, -1.1], max: [2.9, 0.85, 0.9] },
      // Exported as four grays: window trim, door handles, grille surround, mirrors. All black
      // on the real van.
      { from: ["[Color_007]", "<Black>1", "[0135_DarkGray]", "[0136_Charcoal]"], to: "Material4" },
      // Wheel wells; the headlight housings in the same material stay gray.
      { from: ["<Concrete rough 02>4"], to: "Material4", min: [1.4, 0.3, -1], max: [2.45, 1, 0.8] },
      { from: ["[Color_002]"], to: "[Gold]" }, // the badge's border
      { from: ["323232ff Visible Black"], to: "<Maroon>" }, // hubs
      { from: ["808080ff"], to: "696969ff" }, // rear lug nuts, like the front ones
      { from: ["Glass_Mirror_01"], to: "[Color_008]" }, // right window, exported as a mirror
    ],
    // The left lamp shares the grille's material, the right one the windshield's.
    lamps: { from: ["[Gray6]", "[Color_008]"], min: [2.5, 0.87, -0.9], max: [2.66, 1.03, 0.72] },
  },
  "RAM 2500HD CC 696j Body.glb": {
    paint: [upfit, "Material1"],
    bare: "paint",
    looks: {
      [DECK]: LOOK.blackPowderCoat, // bed floor and front wall: same finish as the bumpers
      // Tops of the side boxes; the scene finds them by this name (DIAMOND_PLATE_MATERIAL).
      Metal_32_1K1: LOOK.diamondPlate,
    },
    moves: [
      { from: ["Metal_32_1K"], to: DECK },
      // Front wall of the bed, behind the cab.
      { from: [upfit], to: DECK, whole: true, min: [-0.63, 0.81, 0.93], max: [0.63, 1.47, 0.99] },
    ],
  },
  "RAM 2500HD CC 696j Utility Rack.glb": { paint: [upfit, "Material5"], rewind: true },
  "Chev express 3500 - KUV129SU.glb": {
    paint: [upfit, "Material1"],
    bare: "paint",
    looks: { [DECK]: LOOK.blackPowderCoat }, // rear bumper
    moves: [{ from: ["Metal_32_1K"], to: DECK }],
  },
  "Chev express 3500 - KUV129SU - Tri wing ladder rack.glb": { paint: [upfit, "<auto>"], rewind: true },
  // Built by scripts/blender/build-ram-regular-cab.py, which already names and finishes its materials.
  "RAM 2500HD RC Toolbox.glb": { looks: { Metal_32_1K1: LOOK.diamondPlate } },
  // Rear bumpers.
  "RAM 2500HD CC 696j Hitch Recess Bumper.glb": {
    looks: { [DECK]: LOOK.blackPowderCoat },
    moves: [{ from: ["Material4", "Metal_32_1K"], to: DECK }],
  },
  "RAM 2500HD CC 696j Step Bumper.glb": {
    looks: { [DECK]: LOOK.blackPowderCoat },
    moves: [{ from: ["Material4"], to: DECK }],
  },
  "RAM 2500HD CC 696j Straight Bumper.glb": {
    looks: { [DECK]: LOOK.blackPowderCoat },
    moves: [{ from: ["Material4"], to: DECK }],
  },
};
const METAL = { name: "unpainted-metal", color: [0.78, 0.8, 0.83, 1], roughness: 0.4 };


const SPEC_EXTENSIONS = ["KHR_materials_ior", "KHR_materials_specular"];

/** "#RRGGBB" (sRGB) to the linear factors glTF stores. */
const linear = (hex) =>
  [1, 3, 5].map((i) => {
    const c = parseInt(hex.slice(i, i + 2), 16) / 255;
    return c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
  });

/** Labels each triangle with its connected piece: triangles that share corner positions. */
function pieces(position, tris) {
  const parent = new Map();
  const root = (k) => {
    while (parent.get(k) !== k) k = parent.get(k);
    return k;
  };
  const key = (i) => {
    const k = position.getElement(i, []).join();
    if (!parent.has(k)) parent.set(k, k);
    return root(k);
  };
  for (const [a, b, c] of tris) {
    parent.set(key(a), key(b));
    parent.set(key(b), key(c));
  }
  return tris.map(([a]) => key(a));
}

/**
 * Moves the triangles of `node` that lie wholly inside the box to `material`; with `whole`,
 * only those of connected pieces that lie wholly inside it. Returns how many.
 */
function moveTriangles(doc, node, prim, { min, max, whole }, material) {
  const m = node.getWorldMatrix();
  const position = prim.getAttribute("POSITION");
  const v = [];
  const inside = (i) => {
    position.getElement(i, v);
    return [0, 1, 2].every((k) => {
      const w = m[k] * v[0] + m[4 + k] * v[1] + m[8 + k] * v[2] + m[12 + k];
      return w >= min[k] && w <= max[k];
    });
  };
  const index = prim.getIndices();
  const count = (index ?? position).getCount();
  const at = (i) => (index ? index.getScalar(i) : i);
  const tris = [];
  for (let i = 0; i < count; i += 3) tris.push([at(i), at(i + 1), at(i + 2)]);
  let take = tris.map((tri) => tri.every(inside));
  if (whole && take.includes(true)) {
    const piece = pieces(position, tris);
    const crossing = new Set(piece.filter((_, i) => !take[i]));
    take = piece.map((p) => !crossing.has(p));
  }
  const moved = [];
  const kept = [];
  tris.forEach((tri, i) => (take[i] ? moved : kept).push(...tri));
  if (!moved.length) return 0;
  if (!kept.length) prim.setMaterial(material);
  else {
    const accessor = (list) =>
      doc
        .createAccessor()
        .setType("SCALAR")
        .setArray(new Uint32Array(list))
        .setBuffer(position.getBuffer());
    node.getMesh().addPrimitive(prim.clone().setIndices(accessor(moved)).setMaterial(material));
    prim.setIndices(accessor(kept));
  }
  return moved.length / 3;
}

/**
 * Reverses the triangles of `prim` whose winding opposes their stored normals. Returns how many.
 * Tested in the mesh's own space, whatever node uses it: three.js already swaps front and back
 * for mirrored (negative scale) nodes, so a mesh shared with an unmirrored one stays right.
 */
function rewindTriangles(doc, prim) {
  const position = prim.getAttribute("POSITION");
  const normal = prim.getAttribute("NORMAL");
  if (!normal) return 0;
  const index = prim.getIndices();
  const list = Uint32Array.from({ length: (index ?? position).getCount() }, (_, i) =>
    index ? index.getScalar(i) : i,
  );
  let n = 0;
  for (let i = 0; i < list.length; i += 3) {
    const tri = [...list.subarray(i, i + 3)];
    const [a, b, c] = tri.map((v) => position.getElement(v, []));
    const u = b.map((x, k) => x - a[k]);
    const v = c.map((x, k) => x - a[k]);
    const face = [u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0]];
    const normals = tri.map((t) => normal.getElement(t, []));
    const facing = face.reduce((sum, x, k) => sum + x * (normals[0][k] + normals[1][k] + normals[2][k]), 0);
    if (facing >= 0) continue;
    list[i + 1] = tri[2];
    list[i + 2] = tri[1];
    n++;
  }
  // A new list: the old one may be shared with other parts.
  if (n)
    prim.setIndices(
      doc.createAccessor().setType("SCALAR").setArray(list).setBuffer(position.getBuffer()),
    );
  return n;
}

await MeshoptDecoder.ready;
await MeshoptEncoder.ready;
const io = new NodeIO()
  .registerExtensions(ALL_EXTENSIONS)
  .registerDependencies({ "meshopt.decoder": MeshoptDecoder, "meshopt.encoder": MeshoptEncoder });

const only = process.argv.slice(2);
const unknown = only.filter((file) => !MODELS[file]);
if (unknown.length) throw new Error(`Not in MODELS: ${unknown.join(", ")}`);

for (const [file, { paint, bare, skins, looks = {}, moves = [], lamps, rewind }] of Object.entries(MODELS)) {
  if (only.length && !only.includes(file)) continue;
  const path = `public/models/${file}`;
  const doc = await io.readBinary(readFileSync(path));
  await doc.transform(metalRough());
  const root = doc.getRoot();
  const notes = [];

  let paintMat = null;
  if (paint) {
    const [name, source] = paint;
    paintMat = root.listMaterials().find((m) => m.getName() === name) ?? null;
    if (paintMat) notes.push(`"${name}" already named`);
    else {
      const found = root.listMaterials().filter((m) => m.getName() === source);
      if (found.length === 1) {
        paintMat = found[0].setName(name);
        notes.push(`"${source}" -> "${name}"`);
      } else notes.push(`!! no single "${source}" to name "${name}" (found ${found.length})`);
    }
  }

  // Parts of one mesh node each; a node may carry several parts.
  const prims = root.listNodes().flatMap((node) => {
    const mesh = node.getMesh();
    if (!mesh) return [];
    const b = getBounds(node);
    const size = [0, 1, 2].map((i) => b.max[i] - b.min[i]);
    return mesh.listPrimitives().map((prim) => ({ prim, size }));
  });

  if (skins && paintMat) {
    let n = 0;
    for (const { prim, size } of prims) {
      if (prim.getMaterial()?.getName() === skins.from && skins.test(size)) {
        prim.setMaterial(paintMat);
        n++;
      }
    }
    if (n) notes.push(`${n} "${skins.from}" door skins -> "${paintMat.getName()}"`);
  }

  // Material-less parts (and ones an earlier run gave the silver metal).
  const toPaint = bare === "paint" && paintMat;
  let metal = null;
  let count = 0;
  for (const { prim } of prims) {
    const name = prim.getMaterial()?.getName();
    if (name && name !== METAL.name) continue;
    if (toPaint) prim.setMaterial(paintMat);
    else if (!name) {
      metal ??= doc
        .createMaterial(METAL.name)
        .setBaseColorFactor(METAL.color)
        .setMetallicFactor(1)
        .setRoughnessFactor(METAL.roughness);
      prim.setMaterial(metal);
    } else continue;
    count++;
  }
  if (count) notes.push(`${count} material-less parts -> "${toPaint ? paintMat.getName() : METAL.name}"`);

  for (const ext of root.listExtensionsUsed())
    if (SPEC_EXTENSIONS.includes(ext.extensionName)) ext.dispose();

  // Before the finishes, so materials made here get theirs.
  const everywhere = { min: [-Infinity, -Infinity, -Infinity], max: [Infinity, Infinity, Infinity] };
  for (const { from, to: name, ...box } of moves) {
    let to = root.listMaterials().find((m) => m.getName() === name);
    let n = 0;
    for (const node of root.listNodes())
      for (const prim of node.getMesh()?.listPrimitives() ?? []) {
        const mat = prim.getMaterial();
        if (!from.includes(mat?.getName())) continue;
        // Starts as a copy, to keep blending and double-sidedness.
        to ??= mat.clone().setName(name);
        n += moveTriangles(doc, node, prim, { ...everywhere, ...box }, to);
      }
    if (n) notes.push(`${n} triangles -> "${name}"`);
  }

  for (const [name, look] of Object.entries(looks)) {
    const mats = root.listMaterials().filter((m) => m.getName() === name);
    if (!mats.length) notes.push(`!! no "${name}" to finish`);
    for (const mat of mats) {
      const alpha = look.alpha ?? mat.getBaseColorFactor()[3];
      if (look.color) mat.setBaseColorFactor([...linear(look.color), alpha]);
      if (look.clearcoat)
        mat.setExtension(
          "KHR_materials_clearcoat",
          doc
            .createExtension(KHRMaterialsClearcoat)
            .createClearcoat()
            .setClearcoatFactor(1)
            .setClearcoatRoughnessFactor(0.02),
        );
      mat.setMetallicFactor(look.metallic).setRoughnessFactor(look.roughness);
      if (look.diamondPlate) await applyDiamondPlate(doc, mat);
      if (look.grilleMesh) await applyGrilleMesh(doc, mat);
      if (look.powderCoat) await applyPowderCoat(doc, mat);
    }
  }

  if (lamps) {
    let lampMat = root.listMaterials().find((m) => m.getName() === HEADLIGHT_MATERIAL);
    if (lampMat) notes.push(`"${HEADLIGHT_MATERIAL}" already split`);
    else {
      lampMat = doc.createMaterial(HEADLIGHT_MATERIAL);
      let n = 0;
      for (const node of root.listNodes())
        for (const prim of node.getMesh()?.listPrimitives() ?? [])
          if (lamps.from.includes(prim.getMaterial()?.getName()))
            n += moveTriangles(doc, node, prim, lamps, lampMat);
      notes.push(`${n || "!! no"} headlight triangles -> "${HEADLIGHT_MATERIAL}"`);
    }
    lampMat
      .setBaseColorFactor([...linear("#F4F6FA"), 1])
      .setEmissiveFactor(linear("#FFFAF0"))
      // Like the exported materials: the Express's lamp faces point inwards.
      .setDoubleSided(true)
      .setMetallicFactor(0)
      .setRoughnessFactor(0.2);
  }

  if (rewind) {
    let n = 0;
    for (const mesh of root.listMeshes())
      for (const prim of mesh.listPrimitives()) n += rewindTriangles(doc, prim);
    if (n) notes.push(`${n} inside-out triangles turned`);
  }

  // Index lists replaced above.
  await doc.transform(prune({ keepAttributes: true, keepLeaves: true, keepSolidTextures: true }));
  writeFileSync(path, await io.writeBinary(doc));
  console.log(`${file}\n   ${notes.join("; ") || "nothing to do"}`);
}
