# RAM 2500HD Regular Cab: design

Approved 2026-12-30. Goal: buyers can configure the Ram 2500 Tradesman Regular Cab, 8 ft box, looking like the truck in the three reference photos, without the ladder rack.

## Decisions
- **Vehicle** "RAM 2500HD Regular Cab" (`ram-2500hd-rc`), next to the two current ones. Bright White by default, same seven Ram colors.
- **Toolbox** is an optional upfit: a diamond plate crossover box behind the cab. Not painted. Needs a new upfit category.
- **No logos**: no grille lettering, tailgate or wheel emblems, badges, toolbox label, dealer stickers or plate.
- **No roof rack, no amber roof lights.** Black grille, bumpers, mirrors and door handles.
- **Headlights and taillights** work with the lights button.
- 696J body, rack and bumpers are not offered: they are made for the crew cab.
- The photo comparison is shown to the user **before** the model goes into the builder.

## Approaches
1. **Reuse the crew cab model's front, model the rest in Blender (picked).** Matches the existing Ram, no purchase.
2. Buy a model: cost, license checks, cleanup.
3. Model everything: most work, front no better.

## Dimensions (Ram 2024 spec sheet, Regular Cab 140.5 in WB, 8 ft box, 4x2)
| | mm |
| --- | --- |
| Wheelbase | 3560 |
| Overall length | 5892 |
| Overall height | 1981 |
| Track front / rear | 1745 / 1729 |
| Box length at floor | 2496.5 |
| Box width | 1686.9 |
| Tailgate opening | 1535.3 |

Sheet metal width 2017 (79.4 in, dealer listings; the sheet's 2120 is measured at the front seat). Anything not listed is read off the photos.

## Files
- `scripts/blender/build-ram-regular-cab.py`: builds both GLBs from `RAM 2500HD CC.glb`.
- Origin at ground level, centered, +X forward (3D-MODELING-GUIDELINES §2). Reuses the material names the scene knows. Budget: 80k triangles, 15 materials.
