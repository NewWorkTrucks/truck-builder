export type HeroTheme = "dark" | "light";

const FILL_POSITION = [-4, 3, 8] as const;

/** Scene values from DESIGN.md §3 (3D scene) and §5. Keyed by theme. */
export const SCENE_THEMES = {
  dark: {
    disc: { color: "#9c9c9c", roughness: 0.55, metalness: 0.4 },
    ring: { color: "#ffee02", emissive: "#1E3A57", emissiveIntensity: 1.4 },
    tick: { color: "#ffee02", emissive: "#1E3A57", emissiveIntensity: 0.6 },
    hemi: { sky: "#DFE8F5", ground: "#1A1D22", intensity: 0.75 },
    key: { color: "#FFFFFF", intensity: 1.5 },
    rim: { color: "#9CC8FF", intensity: 0.7 },
    fill: { color: "#FFFFFF", intensity: 0.35, position: FILL_POSITION },
    exposure: 1.05,
  },
  light: {
    disc: { color: "#c9c9c9", roughness: 0.55, metalness: 0.15 },
    ring: { color: "#ffee02", emissive: "#1E3A57", emissiveIntensity: 0.5 },
    tick: { color: "#ffee02", emissive: "#000000", emissiveIntensity: 0 },
    hemi: { sky: "#FFFFFF", ground: "#C4CCD8", intensity: 0.85 },
    key: { color: "#FFFFFF", intensity: 1.35 },
    rim: { color: "#DCE6FF", intensity: 0.55 },
    fill: { color: "#FFFFFF", intensity: 0.35, position: FILL_POSITION },
    exposure: 0.95,
  },
} as const;

/**
 * Lights for the orbit view (builder and quote preview), where paint must match
 * its swatch. A key and a softer fill from opposite sides, and little light
 * from everywhere at once, which clips white paint and hides the body lines. The studio reflections (`environment`) do the rest.
 */
export const ORBIT_LIGHTS = {
  hemi: { sky: "#DFE8F5", ground: "#1A1D22", intensity: 0.35 },
  key: { color: "#FFFFFF", intensity: 1.6 },
  rim: { color: "#9CC8FF", intensity: 0.4 },
  // Opposite the key: buyers see the truck from every side, and white paint
  // facing away from the key would otherwise read as gray.
  fill: { color: "#FFFFFF", intensity: 1.2, position: [4, 4, -9] },
  environment: 0.85,
} as const;

export const KEY_POSITION = [6, 10, 5] as const;
export const RIM_POSITION = [-8, 5, -6] as const;

export const CAMERA = {
  fov: 26,
  target: [0, 1.0, 0] as const,
  desktop: [8.2, 4.6, 8.2] as const,
  /** 4:3 canvas on small screens: pull back so the full turntable fits. */
  mobile: [9.5, 5.2, 9.5] as const,
};

export const DISC = { radius: 4.3, height: 0.12 };

export const MOTION = {
  initialRotation: -0.35,
  autoRotate: 0.28, // rad/s
  resumeAfterMs: 1500,
  /** Auto-rotate stops on its own this long after load or the last interaction (3D-MODELING-GUIDELINES §4). */
  stopAfterMs: 10_000,
  /** Camera preset transitions (3D-MODELING-GUIDELINES §5: ≤ 0.8 s). */
  viewTransitionMs: 600,
  dragSensitivity: 0.008, // rad per px
  keyStep: 0.15, // rad per press
};

/** Shadow map is capped to leave GPU headroom for video calls (DESIGN.md §6, 4a). Frame rate and pixel ratio: lib/render-budget.ts. */
export const SHADOW = { map: 1024, extent: 7, bias: -0.0005 };
/** Frame rate while auto-rotating; otherwise the scene renders on demand (DESIGN.md §6, 4a). */
export const AUTO_ROTATE_FPS = 30;

/**
 * The vehicle's black trim (front end, mirrors) on the turntable (homepage). The stage's rim lights
 * cast no shadows, so they reach the grille through the truck, and its strong reflections
 * turn black to gray. Toned down here on the trim alone: the lights shape the white body.
 * `material` and `backing` (the panel behind the grille slats) are names in the GLB.
 */
export const TURNTABLE_TRIM = {
  material: "Material4",
  backing: "Geom3D_grillblack",
  look: { color: "#18191B", metalness: 0, roughness: 0.42, specularIntensity: 0.3 },
} as const;

/** The configuration shown in the hero. Chips in ShowroomHero describe this. */
export const HERO_BUILD = {
  vehicleId: "ram-2500hd-cc",
  upfitIds: ["ram-696j-body", "ram-696j-utility-rack", "ram-696j-step-bumper"],
};
