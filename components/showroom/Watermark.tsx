"use client";
import { useTexture } from "@react-three/drei";
import { useThree } from "@react-three/fiber";
import { useLayoutEffect, useMemo } from "react";
import * as THREE from "three";

/**
 * The repeating logo laid over the 3D view, like the spec sheet's stamp. It is
 * drawn in the canvas itself, so every frame (and any screenshot of it) carries
 * it, and hiding page elements does not remove it.
 */
const MARK = {
  src: "/logo.webp",
  /** Logo width in CSS pixels; narrow screens get smaller logos. */
  width: 120,
  narrowWidth: 80,
  /** Room each logo takes, as multiples of its width and height. */
  spacingX: 2.2,
  spacingY: 3.2,
  opacity: 0.06,
} as const;

/** Narrow (phone) layout, as elsewhere in the showroom. */
const NARROW = 768;

/**
 * Seen by the view's camera only: contact shadows and reflections render the
 * scene with their own cameras, which leave this layer out.
 */
const LAYER = 1;
const NAME = "watermark";

/** The spec sheet's picture and the part outline's masks leave the watermark out. */
export const isWatermark = (o: THREE.Object3D) => o.name === NAME;

const vertexShader = /* glsl */ `
  void main() {
    // A full-screen quad: the camera never moves or scales it.
    gl_Position = vec4(position.xy, 0.0, 1.0);
  }
`;

const fragmentShader = /* glsl */ `
  uniform sampler2D map;
  uniform float dpr;
  uniform vec2 logo;
  uniform vec2 cell;
  uniform float opacity;

  void main() {
    // CSS pixels, turned 45 degrees so the rows run up to the right.
    vec2 p = gl_FragCoord.xy / dpr;
    p = vec2(p.x + p.y, p.y - p.x) * 0.70710678;
    // Every other row shifted half a logo along, as on the spec sheet.
    float row = floor(p.y / cell.y);
    p.x += mod(row, 2.0) * cell.x * 0.5;
    vec2 local = mod(p, cell) - (cell - logo) * 0.5;
    if (any(lessThan(local, vec2(0.0))) || any(greaterThan(local, logo))) discard;
    float a = texture2D(map, local / logo).a * opacity;
    gl_FragColor = vec4(1.0, 1.0, 1.0, a);
  }
`;

export default function Watermark() {
  const map = useTexture(MARK.src);
  const camera = useThree((s) => s.camera);
  const dpr = useThree((s) => s.viewport.dpr);
  const narrow = useThree((s) => s.size.width < NARROW);
  const invalidate = useThree((s) => s.invalidate);

  // Rebuilt when the pixel ratio or layout changes; three reuses the compiled shader.
  const material = useMemo(() => {
    const { width: w, height: h } = map.image as { width: number; height: number };
    const width = narrow ? MARK.narrowWidth : MARK.width;
    const height = (width * h) / w;
    return new THREE.ShaderMaterial({
      vertexShader,
      fragmentShader,
      uniforms: {
        map: { value: map },
        dpr: { value: dpr },
        logo: { value: new THREE.Vector2(width, height) },
        cell: { value: new THREE.Vector2(width * MARK.spacingX, height * MARK.spacingY) },
        opacity: { value: MARK.opacity },
      },
      transparent: true,
      depthTest: false,
      depthWrite: false,
      toneMapped: false,
    });
  }, [map, dpr, narrow]);
  useLayoutEffect(() => {
    invalidate();
    return () => material.dispose();
  }, [material, invalidate]);

  useLayoutEffect(() => {
    camera.layers.enable(LAYER);
    invalidate();
    return () => {
      camera.layers.disable(LAYER);
      invalidate();
    };
  }, [camera, invalidate]);

  return (
    <mesh
      name={NAME}
      layers={LAYER}
      material={material}
      frustumCulled={false}
      renderOrder={Infinity}
      raycast={() => null}
    >
      <planeGeometry args={[2, 2]} />
    </mesh>
  );
}
