"""Headless Blender 5.1 Cycles (OptiX RTX) photorealistic promo renderer for FoS Bridge."""

from __future__ import annotations

import math
from pathlib import Path

import bmesh
import bpy
from mathutils import Matrix, Vector

ROOT = Path(__file__).resolve().parent.parent
ASSETS_DIR = ROOT / "store_assets"
IMG_DIR = ASSETS_DIR / "images"
FRAMES_DIR = ASSETS_DIR / "_tmp_blender_frames"
IMG_DIR.mkdir(parents=True, exist_ok=True)
FRAMES_DIR.mkdir(parents=True, exist_ok=True)

scene = bpy.context.scene
render = scene.render

# =========================================================================
# CYCLES OPTIX GPU + OPENIMAGEDENOISE CONFIGURATION
# =========================================================================
render.engine = "CYCLES"
render.image_settings.file_format = "PNG"

cycles_prefs = bpy.context.preferences.addons["cycles"].preferences
gpu_enabled = False
for backend in ("OPTIX", "CUDA", "HIP", "ONEAPI"):
    try:
        cycles_prefs.compute_device_type = backend
        cycles_prefs.get_devices()
        matched = [d for d in cycles_prefs.devices if d.type == backend]
        if matched:
            for d in cycles_prefs.devices:
                d.use = (d.type == backend)
            scene.cycles.device = "GPU"
            gpu_enabled = True
            print(f"CYCLES_GPU_READY: {backend} -> {[d.name for d in matched]}")
            break
    except Exception:
        continue

if not gpu_enabled:
    scene.cycles.device = "CPU"
    print("CYCLES_FALLBACK: CPU")

scene.cycles.use_adaptive_sampling = True
scene.cycles.adaptive_threshold = 0.02
scene.cycles.use_denoising = True
try:
    scene.cycles.denoiser = "OPTIX" if gpu_enabled else "OPENIMAGEDENOISE"
    scene.cycles.denoising_input_passes = "RGB_ALBEDO_NORMAL"
except Exception:
    pass
scene.cycles.max_bounces = 6
scene.cycles.diffuse_bounces = 3
scene.cycles.glossy_bounces = 3
scene.cycles.transmission_bounces = 4
scene.cycles.transparent_max_bounces = 6
scene.cycles.sample_clamp_indirect = 8.0

vs = scene.view_settings
try:
    vs.view_transform = "AgX"
    vs.look = "AgX - Medium High Contrast"
except Exception:
    pass


def _new_mat(name: str):
    mat = bpy.data.materials.new(name=name)
    if bpy.app.version < (5, 0, 0) and hasattr(mat, "use_nodes"):
        mat.use_nodes = True
    mat.node_tree.nodes.clear()
    return mat, mat.node_tree


def make_bsdf_mat(
    name,
    color,
    roughness=0.5,
    metallic=0.0,
    coat=0.0,
    subsurface=0.0,
    emission=None,
    emission_strength=0.0,
    bump_scale=0.0,
    bump_strength=0.0,
):
    mat, nt = _new_mat(name)
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    bsdf.inputs["Base Color"].default_value = color
    if "Roughness" in bsdf.inputs:
        bsdf.inputs["Roughness"].default_value = roughness
    if "Metallic" in bsdf.inputs:
        bsdf.inputs["Metallic"].default_value = metallic
    if "Coat Weight" in bsdf.inputs:
        bsdf.inputs["Coat Weight"].default_value = coat
    if subsurface > 0.0 and "Subsurface Weight" in bsdf.inputs:
        bsdf.inputs["Subsurface Weight"].default_value = subsurface
        if "Subsurface Scale" in bsdf.inputs:
            bsdf.inputs["Subsurface Scale"].default_value = 0.02
    if emission is not None and "Emission Color" in bsdf.inputs:
        bsdf.inputs["Emission Color"].default_value = emission
        bsdf.inputs["Emission Strength"].default_value = emission_strength
    if bump_scale > 0.0 and bump_strength > 0.0:
        tc = nt.nodes.new("ShaderNodeTexCoord")
        noise = nt.nodes.new("ShaderNodeTexNoise")
        noise.inputs["Scale"].default_value = bump_scale
        noise.inputs["Detail"].default_value = 8.0
        noise.inputs["Roughness"].default_value = 0.65
        bump = nt.nodes.new("ShaderNodeBump")
        bump.inputs["Strength"].default_value = bump_strength
        bump.inputs["Distance"].default_value = 0.004
        nt.links.new(tc.outputs["Object"], noise.inputs["Vector"])
        nt.links.new(noise.outputs["Fac"], bump.inputs["Height"])
        nt.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])
    nt.links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])
    return mat


def make_powder_steel_mat(name, color_a, color_b, metallic=0.85, rough_lo=0.22, rough_hi=0.38):
    mat, nt = _new_mat(name)
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    tc = nt.nodes.new("ShaderNodeTexCoord")
    noise = nt.nodes.new("ShaderNodeTexNoise")
    noise.inputs["Scale"].default_value = 28.0
    noise.inputs["Detail"].default_value = 10.0
    noise.inputs["Roughness"].default_value = 0.65

    col_ramp = nt.nodes.new("ShaderNodeValToRGB")
    col_ramp.color_ramp.elements[0].position = 0.3
    col_ramp.color_ramp.elements[0].color = color_a
    col_ramp.color_ramp.elements[1].position = 0.7
    col_ramp.color_ramp.elements[1].color = color_b

    mr = nt.nodes.new("ShaderNodeMapRange")
    mr.inputs["From Min"].default_value = 0.25
    mr.inputs["From Max"].default_value = 0.75
    mr.inputs["To Min"].default_value = rough_lo
    mr.inputs["To Max"].default_value = rough_hi

    bump = nt.nodes.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value = 0.035
    bump.inputs["Distance"].default_value = 0.002

    bsdf.inputs["Metallic"].default_value = metallic
    if "Coat Weight" in bsdf.inputs:
        bsdf.inputs["Coat Weight"].default_value = 0.15
    nt.links.new(tc.outputs["Object"], noise.inputs["Vector"])
    nt.links.new(noise.outputs["Fac"], col_ramp.inputs["Fac"])
    nt.links.new(col_ramp.outputs["Color"], bsdf.inputs["Base Color"])
    nt.links.new(noise.outputs["Fac"], mr.inputs["Value"])
    nt.links.new(mr.outputs["Result"], bsdf.inputs["Roughness"])
    nt.links.new(noise.outputs["Fac"], bump.inputs["Height"])
    nt.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])
    nt.links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])
    return mat


def make_parquet_planks_mat(name):
    """Realistic oak floorboard parquet with plank seams, grain, and specular roughness variation."""
    mat, nt = _new_mat(name)
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    tc = nt.nodes.new("ShaderNodeTexCoord")

    # Plank grid via Brick texture (elongated boards along Y)
    mp_brick = nt.nodes.new("ShaderNodeMapping")
    mp_brick.inputs["Scale"].default_value = (1.0, 1.0, 1.0)
    brick = nt.nodes.new("ShaderNodeTexBrick")
    brick.offset = 0.5
    brick.offset_frequency = 2
    brick.squash = 1.0
    brick.inputs["Scale"].default_value = 1.2
    brick.inputs["Brick Width"].default_value = 0.22
    brick.inputs["Row Height"].default_value = 1.45
    brick.inputs["Mortar Size"].default_value = 0.004
    brick.inputs["Mortar Smooth"].default_value = 0.25
    brick.inputs["Color1"].default_value = (0.24, 0.145, 0.075, 1.0)
    brick.inputs["Color2"].default_value = (0.37, 0.235, 0.125, 1.0)
    brick.inputs["Mortar"].default_value = (0.04, 0.025, 0.015, 1.0)

    # Elongated wood fiber grain
    mp_grain = nt.nodes.new("ShaderNodeMapping")
    mp_grain.inputs["Scale"].default_value = (18.0, 1.4, 2.0)
    noise = nt.nodes.new("ShaderNodeTexNoise")
    noise.inputs["Scale"].default_value = 3.2
    noise.inputs["Detail"].default_value = 10.0
    noise.inputs["Roughness"].default_value = 0.65

    # Mix plank tone with subtle wood grain
    mix_col = nt.nodes.new("ShaderNodeMix")
    mix_col.data_type = "RGBA"
    mix_col.blend_type = "MULTIPLY"
    mix_col.inputs["Factor"].default_value = 0.35

    grain_ramp = nt.nodes.new("ShaderNodeValToRGB")
    grain_ramp.color_ramp.elements[0].position = 0.25
    grain_ramp.color_ramp.elements[0].color = (0.65, 0.58, 0.50, 1.0)
    grain_ramp.color_ramp.elements[1].position = 0.78
    grain_ramp.color_ramp.elements[1].color = (1.0, 0.96, 0.92, 1.0)

    # Roughness variation (matte in seams, satin-oiled wood on planks)
    mr = nt.nodes.new("ShaderNodeMapRange")
    mr.inputs["From Min"].default_value = 0.2
    mr.inputs["From Max"].default_value = 0.8
    mr.inputs["To Min"].default_value = 0.18
    mr.inputs["To Max"].default_value = 0.36

    # Combine plank seams + fine wood grain into Bump
    math_add = nt.nodes.new("ShaderNodeMath")
    math_add.operation = "MULTIPLY_ADD"
    math_add.inputs[1].default_value = -0.85

    bump = nt.nodes.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value = 0.16
    bump.inputs["Distance"].default_value = 0.004

    if "Coat Weight" in bsdf.inputs:
        bsdf.inputs["Coat Weight"].default_value = 0.18
    if "Coat Roughness" in bsdf.inputs:
        bsdf.inputs["Coat Roughness"].default_value = 0.18

    nt.links.new(tc.outputs["Object"], mp_brick.inputs["Vector"])
    nt.links.new(mp_brick.outputs["Vector"], brick.inputs["Vector"])
    nt.links.new(tc.outputs["Object"], mp_grain.inputs["Vector"])
    nt.links.new(mp_grain.outputs["Vector"], noise.inputs["Vector"])
    nt.links.new(noise.outputs["Fac"], grain_ramp.inputs["Fac"])
    nt.links.new(brick.outputs["Color"], mix_col.inputs[6])
    nt.links.new(grain_ramp.outputs["Color"], mix_col.inputs[7])
    nt.links.new(mix_col.outputs[2], bsdf.inputs["Base Color"])
    nt.links.new(noise.outputs["Fac"], mr.inputs["Value"])
    nt.links.new(mr.outputs["Result"], bsdf.inputs["Roughness"])
    nt.links.new(brick.outputs["Fac"], math_add.inputs[0])
    nt.links.new(noise.outputs["Fac"], math_add.inputs[2])
    nt.links.new(math_add.outputs["Value"], bump.inputs["Height"])
    nt.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])
    nt.links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])
    return mat


def make_wood_mat(name, col_a, col_b, scale_vec, roughness=0.30):
    mat, nt = _new_mat(name)
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    tc = nt.nodes.new("ShaderNodeTexCoord")
    mp = nt.nodes.new("ShaderNodeMapping")
    mp.inputs["Scale"].default_value = scale_vec
    noise = nt.nodes.new("ShaderNodeTexNoise")
    noise.inputs["Scale"].default_value = 3.2
    noise.inputs["Detail"].default_value = 10.0
    noise.inputs["Roughness"].default_value = 0.65
    ramp = nt.nodes.new("ShaderNodeValToRGB")
    ramp.color_ramp.elements[0].position = 0.28
    ramp.color_ramp.elements[0].color = col_a
    ramp.color_ramp.elements[1].position = 0.74
    ramp.color_ramp.elements[1].color = col_b
    mr = nt.nodes.new("ShaderNodeMapRange")
    mr.inputs["From Min"].default_value = 0.2
    mr.inputs["From Max"].default_value = 0.8
    mr.inputs["To Min"].default_value = max(0.12, roughness - 0.08)
    mr.inputs["To Max"].default_value = min(0.65, roughness + 0.10)
    bump = nt.nodes.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value = 0.05
    bump.inputs["Distance"].default_value = 0.003
    if "Coat Weight" in bsdf.inputs:
        bsdf.inputs["Coat Weight"].default_value = 0.16
    nt.links.new(tc.outputs["Object"], mp.inputs["Vector"])
    nt.links.new(mp.outputs["Vector"], noise.inputs["Vector"])
    nt.links.new(noise.outputs["Fac"], ramp.inputs["Fac"])
    nt.links.new(ramp.outputs["Color"], bsdf.inputs["Base Color"])
    nt.links.new(noise.outputs["Fac"], mr.inputs["Value"])
    nt.links.new(mr.outputs["Result"], bsdf.inputs["Roughness"])
    nt.links.new(noise.outputs["Fac"], bump.inputs["Height"])
    nt.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])
    nt.links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])
    return mat


def make_fabric_mat(name, col_a, col_b, scale=75.0, roughness=0.92, bump_strength=0.18, sheen=0.65, translucent=0.0):
    mat, nt = _new_mat(name)
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    tc = nt.nodes.new("ShaderNodeTexCoord")
    noise = nt.nodes.new("ShaderNodeTexNoise")
    noise.inputs["Scale"].default_value = scale
    noise.inputs["Detail"].default_value = 12.0
    noise.inputs["Roughness"].default_value = 0.80

    ramp = nt.nodes.new("ShaderNodeValToRGB")
    ramp.color_ramp.elements[0].position = 0.28
    ramp.color_ramp.elements[0].color = col_a
    ramp.color_ramp.elements[1].position = 0.72
    ramp.color_ramp.elements[1].color = col_b

    bump = nt.nodes.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value = bump_strength
    bump.inputs["Distance"].default_value = 0.003

    bsdf.inputs["Roughness"].default_value = roughness
    if "Sheen Weight" in bsdf.inputs:
        bsdf.inputs["Sheen Weight"].default_value = sheen

    nt.links.new(tc.outputs["Object"], noise.inputs["Vector"])
    nt.links.new(noise.outputs["Fac"], ramp.inputs["Fac"])
    nt.links.new(ramp.outputs["Color"], bsdf.inputs["Base Color"])
    nt.links.new(noise.outputs["Fac"], bump.inputs["Height"])
    nt.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])

    if translucent > 0.0:
        trans = nt.nodes.new("ShaderNodeBsdfTranslucent")
        nt.links.new(ramp.outputs["Color"], trans.inputs["Color"])
        mix_sh = nt.nodes.new("ShaderNodeMixShader")
        mix_sh.inputs["Fac"].default_value = translucent
        nt.links.new(bsdf.outputs["BSDF"], mix_sh.inputs[1])
        nt.links.new(trans.outputs["BSDF"], mix_sh.inputs[2])
        nt.links.new(mix_sh.outputs["Shader"], out.inputs["Surface"])
    else:
        nt.links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])
    return mat


def make_arch_glass_mat(name):
    """Architectural window glass: crisp reflections without blocking sunlight or causing fireflies."""
    mat, nt = _new_mat(name)
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    lp = nt.nodes.new("ShaderNodeLightPath")
    trans = nt.nodes.new("ShaderNodeBsdfTransparent")
    trans.inputs["Color"].default_value = (0.98, 0.99, 1.0, 1.0)
    glossy = nt.nodes.new("ShaderNodeBsdfGlossy")
    glossy.inputs["Color"].default_value = (0.92, 0.96, 1.0, 1.0)
    glossy.inputs["Roughness"].default_value = 0.02
    fresnel = nt.nodes.new("ShaderNodeLayerWeight")
    fresnel.inputs["Blend"].default_value = 0.08
    mix_vis = nt.nodes.new("ShaderNodeMixShader")
    mix_sh = nt.nodes.new("ShaderNodeMixShader")

    nt.links.new(fresnel.outputs["Fresnel"], mix_vis.inputs["Fac"])
    nt.links.new(trans.outputs["BSDF"], mix_vis.inputs[1])
    nt.links.new(glossy.outputs["BSDF"], mix_vis.inputs[2])
    nt.links.new(lp.outputs["Is Shadow Ray"], mix_sh.inputs["Fac"])
    nt.links.new(mix_vis.outputs["Shader"], mix_sh.inputs[1])
    nt.links.new(trans.outputs["BSDF"], mix_sh.inputs[2])
    nt.links.new(mix_sh.outputs["Shader"], out.inputs["Surface"])
    return mat


def make_leather_mat(name):
    mat, nt = _new_mat(name)
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    tc = nt.nodes.new("ShaderNodeTexCoord")
    noise_macro = nt.nodes.new("ShaderNodeTexNoise")
    noise_macro.inputs["Scale"].default_value = 4.5
    noise_macro.inputs["Detail"].default_value = 6.0
    noise_pore = nt.nodes.new("ShaderNodeTexNoise")
    noise_pore.inputs["Scale"].default_value = 180.0
    noise_pore.inputs["Detail"].default_value = 8.0
    noise_pore.inputs["Roughness"].default_value = 0.7

    ramp = nt.nodes.new("ShaderNodeValToRGB")
    ramp.color_ramp.elements[0].position = 0.25
    ramp.color_ramp.elements[0].color = (0.24, 0.095, 0.032, 1.0)
    ramp.color_ramp.elements[1].position = 0.75
    ramp.color_ramp.elements[1].color = (0.40, 0.175, 0.068, 1.0)

    mr = nt.nodes.new("ShaderNodeMapRange")
    mr.inputs["From Min"].default_value = 0.25
    mr.inputs["From Max"].default_value = 0.75
    mr.inputs["To Min"].default_value = 0.24
    mr.inputs["To Max"].default_value = 0.44

    bump = nt.nodes.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value = 0.08
    bump.inputs["Distance"].default_value = 0.002

    if "Coat Weight" in bsdf.inputs:
        bsdf.inputs["Coat Weight"].default_value = 0.22
    if "Coat Roughness" in bsdf.inputs:
        bsdf.inputs["Coat Roughness"].default_value = 0.25

    nt.links.new(tc.outputs["Object"], noise_macro.inputs["Vector"])
    nt.links.new(tc.outputs["Object"], noise_pore.inputs["Vector"])
    nt.links.new(noise_macro.outputs["Fac"], ramp.inputs["Fac"])
    nt.links.new(ramp.outputs["Color"], bsdf.inputs["Base Color"])
    nt.links.new(noise_macro.outputs["Fac"], mr.inputs["Value"])
    nt.links.new(mr.outputs["Result"], bsdf.inputs["Roughness"])
    nt.links.new(noise_pore.outputs["Fac"], bump.inputs["Height"])
    nt.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])
    nt.links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])
    return mat


def add_box(coll, name, size, loc, mat, bevel=0.0, bevel_segs=2, smooth=False, rot_deg=(0, 0, 0), parent=None):
    mesh = bpy.data.meshes.new(f"{name}_Mesh")
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0, matrix=Matrix.Diagonal((size[0], size[1], size[2], 1.0)))
    if bevel > 0:
        bmesh.ops.bevel(bm, geom=bm.edges[:], offset=bevel, segments=bevel_segs, affect="EDGES", clamp_overlap=True)
    bm.to_mesh(mesh)
    bm.free()
    for p in mesh.polygons:
        p.use_smooth = smooth
    obj = bpy.data.objects.new(name, mesh)
    obj.location = loc
    obj.rotation_euler = tuple(math.radians(a) for a in rot_deg)
    obj.data.materials.append(mat)
    coll.objects.link(obj)
    if parent:
        obj.parent = parent
    return obj


def add_cyl(coll, name, r1, r2, depth, loc, mat, segs=32, cap_ends=True, bevel=0.0, smooth=True, rot_deg=(0, 0, 0), parent=None):
    mesh = bpy.data.meshes.new(f"{name}_Mesh")
    bm = bmesh.new()
    bmesh.ops.create_cone(bm, cap_ends=cap_ends, cap_tris=False, segments=segs, radius1=r1, radius2=r2, depth=depth)
    if bevel > 0:
        bmesh.ops.bevel(bm, geom=bm.edges[:], offset=bevel, segments=2, affect="EDGES", clamp_overlap=True)
    bm.to_mesh(mesh)
    bm.free()
    for p in mesh.polygons:
        p.use_smooth = smooth
    obj = bpy.data.objects.new(name, mesh)
    obj.location = loc
    obj.rotation_euler = tuple(math.radians(a) for a in rot_deg)
    obj.data.materials.append(mat)
    coll.objects.link(obj)
    if parent:
        obj.parent = parent
    return obj


def set_camera(loc, target, lens=23.0, dof_dist=None, fstop=5.6):
    cam = scene.camera
    cam.location = Vector(loc)
    cam.rotation_euler = (Vector(target) - cam.location).to_track_quat("-Z", "Y").to_euler()
    cam.data.lens = lens
    cam.data.clip_start = 0.05
    if dof_dist is not None:
        cam.data.dof.use_dof = True
        cam.data.dof.focus_distance = dof_dist
        cam.data.dof.aperture_fstop = fstop
    else:
        cam.data.dof.use_dof = False


def render_to(path: Path, w: int, h: int, samples: int) -> None:
    scene.cycles.samples = samples
    render.resolution_x = w
    render.resolution_y = h
    render.resolution_percentage = 100
    render.filepath = str(path)
    bpy.ops.render.render(write_still=True)


# =========================================================================
# PART 1: STAGE 0 (Clean Startup Scene with Studio Cube for Video Start)
# =========================================================================
world = scene.world
if world and world.node_tree:
    bg = world.node_tree.nodes.get("Background")
    if bg:
        bg.inputs["Color"].default_value = (0.10, 0.11, 0.13, 1.0)
        bg.inputs["Strength"].default_value = 0.7
vs.exposure = 0.0
# Skip re-rendering stage_0 and gallery_02 if already freshly rendered in Cycles
if not (FRAMES_DIR / "stage_0_empty.png").exists():
    set_camera((6.2, -5.8, 4.2), (0.0, 0.0, 0.3), lens=35.0)
    render_to(FRAMES_DIR / "stage_0_empty.png", 1300, 1038, samples=48)
    print("Rendered stage_0_empty.png (Cycles)")

# =========================================================================
# PART 2: GALLERY 02 — PHOTOREALISTIC CYCLES STEEL STRUCTURE (1920x1080)
# =========================================================================
if "Cube" in bpy.data.objects:
    bpy.data.objects.remove(bpy.data.objects["Cube"], do_unlink=True)
if "Light" in bpy.data.objects:
    bpy.data.objects.remove(bpy.data.objects["Light"], do_unlink=True)

steel_coll = bpy.data.collections.new("Struttura_5x4m")
scene.collection.children.link(steel_coll)

mat_steel = make_powder_steel_mat(
    "Steel_Beam_Powder",
    (0.055, 0.068, 0.085, 1.0),
    (0.095, 0.115, 0.140, 1.0),
    metallic=0.88,
    rough_lo=0.22,
    rough_hi=0.38,
)
mat_plate = make_powder_steel_mat(
    "Steel_Plate_Galv",
    (0.28, 0.30, 0.34, 1.0),
    (0.42, 0.44, 0.48, 1.0),
    metallic=0.94,
    rough_lo=0.18,
    rough_hi=0.32,
)
mat_bolt = make_bsdf_mat("Steel_Bolt", (0.58, 0.60, 0.64, 1.0), roughness=0.22, metallic=0.96)
mat_cyc = make_bsdf_mat("Studio_Cyclorama", (0.76, 0.78, 0.81, 1.0), roughness=0.62, bump_scale=40.0, bump_strength=0.015)


def create_hollow_beam(name, length, loc, rot_deg=(0, 0, 0)):
    mesh = bpy.data.meshes.new(f"{name}_Mesh")
    bm = bmesh.new()
    hx, oy, oz = length / 2.0, 0.025, 0.100
    iy, iz = oy - 0.004, oz - 0.004

    def ring(x, ry, rz):
        return [
            bm.verts.new((x, -ry, -rz)),
            bm.verts.new((x, ry, -rz)),
            bm.verts.new((x, ry, rz)),
            bm.verts.new((x, -ry, rz)),
        ]

    o0, i0, o1, i1 = ring(-hx, oy, oz), ring(-hx, iy, iz), ring(hx, oy, oz), ring(hx, iy, iz)
    for k in range(4):
        kn = (k + 1) % 4
        bm.faces.new((o0[k], o1[k], o1[kn], o0[kn]))
        bm.faces.new((i0[k], i0[kn], i1[kn], i1[k]))
        bm.faces.new((o0[k], o0[kn], i0[kn], i0[k]))
        bm.faces.new((o1[k], i1[k], i1[kn], o1[kn]))
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    # Subtle micro-bevel on edges so metallic specular highlights catch realistically in Cycles!
    bmesh.ops.bevel(bm, geom=bm.edges[:], offset=0.0018, segments=2, affect="EDGES", clamp_overlap=True)
    bm.to_mesh(mesh)
    bm.free()
    obj = bpy.data.objects.new(name, mesh)
    obj.location = loc
    obj.rotation_euler = tuple(math.radians(a) for a in rot_deg)
    obj.data.materials.append(mat_steel)
    steel_coll.objects.link(obj)


for sy in (-1, 1):
    create_hollow_beam(f"Beam_Long_{sy}", 5.0, (0.0, sy * 1.975, 2.90))
for sx in (-1, 1):
    create_hollow_beam(f"Beam_Short_{sx}", 3.9, (sx * 2.475, 0.0, 2.90), (0, 0, 90))
for x in (-1.5, -0.5, 0.5, 1.5):
    create_hollow_beam(f"Joist_{x}", 3.9, (x, 0.0, 2.90), (0, 0, 90))
for sx in (-1, 1):
    for sy in (-1, 1):
        cx, cy = sx * 2.40, sy * 1.975
        create_hollow_beam(f"Col_{sx}_{sy}", 2.788, (cx, cy, 0.012 + 2.788 / 2), (0, -90, 0))
        add_box(steel_coll, f"Plate_{sx}_{sy}", (0.30, 0.16, 0.012), (cx, cy, 0.006), mat_plate, bevel=0.002)
        # 4 realistic hex anchor bolts per corner base plate
        for bx in (-0.115, 0.115):
            for by in (-0.052, 0.052):
                add_cyl(steel_coll, f"Bolt_{sx}_{sy}_{bx}_{by}", 0.011, 0.011, 0.016, (cx + bx, cy + by, 0.018), mat_bolt, segs=6, smooth=False)

# Smooth curved studio cyclorama backdrop
cyc_mesh = bpy.data.meshes.new("Cyclorama_Mesh")
bm = bmesh.new()
profile_pts = []
for i in range(16):
    if i < 6:
        y = -12.0 + i * 3.2
        z = 0.0
    else:
        ang = (i - 5) / 10.0 * (math.pi / 2.0)
        y = 4.0 + 4.5 * math.sin(ang)
        z = 4.5 * (1.0 - math.cos(ang))
    profile_pts.append((y, z))
profile_pts.append((8.5, 12.0))
v_left = [bm.verts.new((-18.0, y, z)) for y, z in profile_pts]
v_right = [bm.verts.new((18.0, y, z)) for y, z in profile_pts]
for i in range(len(profile_pts) - 1):
    bm.faces.new((v_left[i], v_right[i], v_right[i + 1], v_left[i + 1]))
bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
bm.to_mesh(cyc_mesh)
bm.free()
for p in cyc_mesh.polygons:
    p.use_smooth = True
cyc_obj = bpy.data.objects.new("Studio_Cyclorama", cyc_mesh)
cyc_obj.rotation_euler = (0, 0, math.radians(-42))
cyc_obj.data.materials.append(mat_cyc)
steel_coll.objects.link(cyc_obj)


def add_area_light(coll, name, loc, target, energy, color, sx, sy):
    ld = bpy.data.lights.new(f"{name}_Data", type="AREA")
    ld.energy = energy
    ld.color = color
    ld.shape = "RECTANGLE"
    ld.size = sx
    ld.size_y = sy
    lo = bpy.data.objects.new(name, ld)
    lo.location = loc
    lo.rotation_euler = (Vector(target) - Vector(loc)).to_track_quat("-Z", "Y").to_euler()
    coll.objects.link(lo)
    return lo


# Studio 3-point softbox lighting for steel structure
add_area_light(steel_coll, "Key_Softbox", (5.5, -5.0, 6.8), (0.0, 0.0, 1.5), 1400.0, (1.0, 0.96, 0.90), 4.5, 3.0)
add_area_light(steel_coll, "Fill_Softbox", (-6.5, -3.5, 4.2), (0.0, 0.0, 1.5), 650.0, (0.84, 0.91, 1.0), 5.0, 3.5)
add_area_light(steel_coll, "Rim_Softbox", (-3.5, 6.0, 5.2), (0.0, 0.0, 1.8), 900.0, (0.95, 0.97, 1.0), 4.0, 2.0)

if world and world.node_tree:
    bg = world.node_tree.nodes.get("Background")
    if bg:
        bg.inputs["Color"].default_value = (0.72, 0.76, 0.82, 1.0)
        bg.inputs["Strength"].default_value = 0.45

if not (IMG_DIR / "gallery_02_steel_structure.png").exists():
    vs.exposure = -0.15
    set_camera((8.0, -7.3, 4.45), (0.0, 0.0, 1.38), lens=36.0, dof_dist=10.8, fstop=8.0)
    render_to(IMG_DIR / "gallery_02_steel_structure.png", 1920, 1080, samples=160)
    print("Rendered gallery_02_steel_structure.png (Cycles 160spp)")

# Clean up steel collection
for obj in list(steel_coll.objects):
    bpy.data.objects.remove(obj, do_unlink=True)
bpy.data.collections.remove(steel_coll)

# =========================================================================
# PART 3: PHOTOREALISTIC CYCLES LIVING ROOM (ArchViz Quality!)
# =========================================================================
room_coll = bpy.data.collections.new("Soggiorno_Moderno")
scene.collection.children.link(room_coll)

mat_wall = make_bsdf_mat("Int_Wall", (0.76, 0.73, 0.68, 1.0), roughness=0.84, bump_scale=35.0, bump_strength=0.025)
mat_ceiling = make_bsdf_mat("Int_Ceiling", (0.88, 0.87, 0.85, 1.0), roughness=0.90)
mat_baseboard = make_bsdf_mat("Int_Baseboard", (0.84, 0.82, 0.78, 1.0), roughness=0.38)
mat_parquet = make_parquet_planks_mat("Int_Parquet_Planks")
mat_oak = make_wood_mat("Int_Oak", (0.24, 0.14, 0.068, 1.0), (0.40, 0.255, 0.135, 1.0), (1.0, 14.0, 1.0), roughness=0.32)
mat_walnut = make_wood_mat("Int_Walnut", (0.075, 0.036, 0.017, 1.0), (0.175, 0.092, 0.045, 1.0), (1.2, 12.0, 1.2), roughness=0.25)
mat_metal = make_powder_steel_mat("Int_Metal", (0.025, 0.025, 0.028, 1.0), (0.045, 0.048, 0.052, 1.0), metallic=0.90, rough_lo=0.22, rough_hi=0.34)
mat_brass = make_bsdf_mat("Int_Brass", (0.78, 0.59, 0.26, 1.0), roughness=0.20, metallic=0.96)
mat_glass = make_arch_glass_mat("Int_Window_Glass")
mat_curtain = make_fabric_mat("Int_Curtain", (0.82, 0.79, 0.74, 1.0), (0.90, 0.88, 0.84, 1.0), scale=85.0, roughness=0.90, bump_strength=0.10, sheen=0.45, translucent=0.38)
mat_sofa = make_fabric_mat("Int_Sofa", (0.38, 0.35, 0.31, 1.0), (0.48, 0.44, 0.39, 1.0), scale=85.0, roughness=0.92, bump_strength=0.18, sheen=0.65)
mat_rug = make_fabric_mat("Int_Rug", (0.50, 0.46, 0.40, 1.0), (0.60, 0.56, 0.49, 1.0), scale=140.0, roughness=0.96, bump_strength=0.28, sheen=0.40)
mat_pt = make_fabric_mat("Int_PT", (0.48, 0.16, 0.085, 1.0), (0.60, 0.22, 0.125, 1.0), scale=70.0, sheen=0.7)
mat_ps = make_fabric_mat("Int_PS", (0.20, 0.30, 0.22, 1.0), (0.28, 0.39, 0.30, 1.0), scale=70.0, sheen=0.7)
mat_pc = make_fabric_mat("Int_PC", (0.76, 0.72, 0.65, 1.0), (0.86, 0.83, 0.77, 1.0), scale=70.0, sheen=0.6)
mat_armchair = make_leather_mat("Int_Armchair_Leather")
mat_tv = make_bsdf_mat("Int_TV", (0.008, 0.010, 0.012, 1.0), roughness=0.04, metallic=0.05, coat=0.95)
mat_ceramic = make_bsdf_mat("Int_Ceramic", (0.88, 0.86, 0.82, 1.0), roughness=0.16, coat=0.55, bump_scale=60.0, bump_strength=0.015)
mat_terracotta = make_bsdf_mat("Int_Terracotta", (0.52, 0.22, 0.125, 1.0), roughness=0.72, bump_scale=90.0, bump_strength=0.08)
mat_leaf = make_bsdf_mat("Int_Leaf", (0.055, 0.18, 0.045, 1.0), roughness=0.28, coat=0.28, subsurface=0.22)
mat_shade = make_fabric_mat("Int_Shade", (0.94, 0.86, 0.72, 1.0), (0.98, 0.92, 0.80, 1.0), scale=90.0, roughness=0.88, bump_strength=0.06, translucent=0.55)
mat_led = make_bsdf_mat("Int_LED_Warm", (1.0, 0.76, 0.42, 1.0), roughness=0.3, emission=(1.0, 0.72, 0.36, 1.0), emission_strength=14.0)
mat_soil = make_bsdf_mat("Int_Soil", (0.045, 0.030, 0.018, 1.0), roughness=0.96, bump_scale=120.0, bump_strength=0.25)
mat_b1 = make_bsdf_mat("Int_B1", (0.08, 0.15, 0.24, 1.0), roughness=0.60)
mat_b2 = make_bsdf_mat("Int_B2", (0.78, 0.72, 0.62, 1.0), roughness=0.68)

# Physical Sky (Nishita) World outside the large West window!
if world and world.node_tree:
    nt = world.node_tree
    nt.nodes.clear()
    w_out = nt.nodes.new("ShaderNodeOutputWorld")
    w_bg = nt.nodes.new("ShaderNodeBackground")
    sky = nt.nodes.new("ShaderNodeTexSky")
    for stype in ("NISHITA", "MULTIPLE_SCATTERING", "SINGLE_SCATTERING"):
        try:
            sky.sky_type = stype
            break
        except Exception:
            continue
    if hasattr(sky, "sun_disc"):
        sky.sun_disc = True
    if hasattr(sky, "sun_elevation"):
        sky.sun_elevation = math.radians(21.0)
    if hasattr(sky, "sun_rotation"):
        # Aim sun from West (-X, slightly South) straight into the room (+X, +Y)!
        sky.sun_rotation = math.radians(108.0)
    if hasattr(sky, "sun_intensity"):
        sky.sun_intensity = 1.25
    if hasattr(sky, "air_density"):
        sky.air_density = 1.2
    if hasattr(sky, "dust_density"):
        sky.dust_density = 1.4
    w_bg.inputs["Strength"].default_value = 0.75
    nt.links.new(sky.outputs["Color"], w_bg.inputs["Color"])
    nt.links.new(w_bg.outputs["Background"], w_out.inputs["Surface"])

# Window portal + warm directional golden-hour sun streaming cleanly through West window!
win_portal = add_area_light(room_coll, "Window_Daylight", (-2.88, 0.05, 1.45), (0.6, 0.15, 0.85), 115.0, (0.90, 0.95, 1.0), 2.1, 2.0)
add_area_light(room_coll, "Ceiling_Fill", (0.3, 0.0, 2.80), (0.0, 0.1, 0.0), 22.0, (1.0, 0.94, 0.86), 2.2, 1.8)
sun_d = bpy.data.lights.new("Golden_Sun_Data", type="SUN")
sun_d.energy = 4.2
sun_d.color = (1.0, 0.88, 0.70)
sun_d.angle = math.radians(1.8)
sun_o = bpy.data.objects.new("Golden_Sun", sun_d)
sun_o.location = (-6.0, -1.5, 4.0)
sun_o.rotation_euler = (Vector((0.9, 0.4, 0.0)) - Vector((-4.5, -0.5, 2.5))).to_track_quat("-Z", "Y").to_euler()
room_coll.objects.link(sun_o)

# Clean modern architectural terrace & glass/metal balcony railing outside West window
mat_ext_deck = make_bsdf_mat("Ext_Terrace_Stone", (0.58, 0.56, 0.52, 1.0), roughness=0.72, bump_scale=25.0, bump_strength=0.05)
mat_ext_wall = make_bsdf_mat("Ext_Wall_Warm", (0.80, 0.77, 0.72, 1.0), roughness=0.82)
mat_ext_rail = make_bsdf_mat("Ext_Rail_Dark", (0.06, 0.065, 0.075, 1.0), roughness=0.35, metallic=0.85)
mat_voile = make_fabric_mat("Int_Sheer_Voile", (0.94, 0.93, 0.91, 1.0), (0.98, 0.97, 0.95, 1.0), scale=160.0, roughness=0.88, bump_strength=0.04, sheen=0.3, translucent=0.72)

add_box(room_coll, "Ext_Terrace", (14.0, 18.0, 0.10), (-9.8, 0.0, -0.08), mat_ext_deck)
add_box(room_coll, "Ext_Parapet_Low", (0.20, 16.0, 0.52), (-5.8, 0.0, 0.24), mat_ext_wall)
add_box(room_coll, "Ext_Handrail", (0.05, 16.0, 0.04), (-5.8, 0.0, 1.05), mat_ext_rail)
for ry in (-3.0, -1.5, 0.0, 1.5, 3.0):
    add_box(room_coll, f"Ext_Post_{ry}", (0.04, 0.04, 0.55), (-5.8, ry, 0.77), mat_ext_rail)
# Distant architectural sunlit building facade softly blurred by DoF in background
add_box(room_coll, "Ext_Distant_Facade", (0.4, 24.0, 12.0), (-16.5, 0.0, 5.5), mat_ext_wall)
for fz in (1.8, 4.6, 7.4):
    add_box(room_coll, f"Ext_Ledge_{fz}", (0.65, 24.0, 0.24), (-16.3, 0.0, fz), mat_ext_deck)

vs.exposure = -0.10
set_camera((2.28, -2.35, 1.36), (-0.20, 0.68, 0.96), lens=24.0, dof_dist=3.6, fstop=5.6)

# --- STAGE 1: ROOM SHELL + PLANK PARQUET + WINDOW GLASS + CURTAINS + BOISERIE ---
W, D, H, T = 5.50, 4.60, 2.85, 0.15
add_box(room_coll, "Floor", (W, 5.05, 0.08), (0.0, -0.18, -0.04), mat_parquet)
add_box(room_coll, "Ceiling", (W + 2 * T, 5.25, 0.12), (0.0, -0.18, H + 0.06), mat_ceiling)
add_box(room_coll, "Wall_N", (W + 2 * T, T, H), (0.0, D / 2 + T / 2, H / 2), mat_wall)
add_box(room_coll, "Wall_S", (W + 2 * T, T, H), (0.0, -2.65, H / 2), mat_wall)
add_box(room_coll, "Wall_E", (T, 5.05, H), (W / 2 + T / 2, -0.18, H / 2), mat_wall)

win_y0, win_y1, win_z0, win_z1 = -1.10, 1.20, 0.35, 2.55
add_box(room_coll, "Wall_W_S", (T, win_y0 - (-2.65), H), (-W / 2 - T / 2, (-2.65 + win_y0) / 2, H / 2), mat_wall)
add_box(room_coll, "Wall_W_N", (T, D / 2 - win_y1, H), (-W / 2 - T / 2, (win_y1 + D / 2) / 2, H / 2), mat_wall)
add_box(room_coll, "Wall_W_Bot", (T, win_y1 - win_y0, win_z0), (-W / 2 - T / 2, (win_y0 + win_y1) / 2, win_z0 / 2), mat_wall)
add_box(room_coll, "Wall_W_Top", (T, win_y1 - win_y0, H - win_z1), (-W / 2 - T / 2, (win_y0 + win_y1) / 2, (win_z1 + H) / 2), mat_wall)

win_cx, win_cy, win_w, win_h, ft = -W / 2 - 0.03, (win_y0 + win_y1) / 2, win_y1 - win_y0, win_z1 - win_z0, 0.045
add_box(room_coll, "Frame_B", (0.09, win_w, ft), (win_cx, win_cy, win_z0 + ft / 2), mat_metal, bevel=0.002)
add_box(room_coll, "Frame_T", (0.09, win_w, ft), (win_cx, win_cy, win_z1 - ft / 2), mat_metal, bevel=0.002)
add_box(room_coll, "Frame_S", (0.09, ft, win_h), (win_cx, win_y0 + ft / 2, (win_z0 + win_z1) / 2), mat_metal, bevel=0.002)
add_box(room_coll, "Frame_N", (0.09, ft, win_h), (win_cx, win_y1 - ft / 2, (win_z0 + win_z1) / 2), mat_metal, bevel=0.002)
add_box(room_coll, "Frame_M", (0.07, 0.035, win_h - 2 * ft), (win_cx, win_cy, (win_z0 + win_z1) / 2), mat_metal, bevel=0.002)
# Subtle reflective architectural glass panes
add_box(room_coll, "Window_Glass", (0.006, win_w - 2 * ft, win_h - 2 * ft), (win_cx, win_cy, (win_z0 + win_z1) / 2), mat_glass)
add_box(room_coll, "Curtain_Rod", (0.024, win_w + 0.78, 0.024), (-W / 2 + 0.08, win_cy, win_z1 + 0.14), mat_metal, bevel=0.003)

for cname, ys, ye in (("Curtain_L", win_y0 - 0.34, win_y0 + 0.22), ("Curtain_R", win_y1 - 0.22, win_y1 + 0.34)):
    mesh = bpy.data.meshes.new(cname)
    bm = bmesh.new()
    verts = []
    for r in range(16):
        z = 0.015 + (r / 15.0) * (win_z1 + 0.11)
        row = []
        for c in range(28):
            ty = c / 27.0
            # Natural gravity drape folds
            fold = 0.048 * math.sin(ty * math.pi * 6.0) * (0.85 + 0.25 * (1.0 - r / 15.0))
            row.append(bm.verts.new((-W / 2 + 0.095 + fold, ys + ty * (ye - ys), z)))
        verts.append(row)
    for r in range(15):
        for c in range(27):
            bm.faces.new((verts[r][c], verts[r][c + 1], verts[r + 1][c + 1], verts[r + 1][c]))
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(mesh)
    bm.free()
    for p in mesh.polygons:
        p.use_smooth = True
    obj = bpy.data.objects.new(cname, mesh)
    obj.data.materials.append(mat_curtain)
    room_coll.objects.link(obj)
    obj.modifiers.new("Solidify", "SOLIDIFY").thickness = 0.005

add_box(room_coll, "Base_N", (W, 0.018, 0.08), (0.0, D / 2 - 0.009, 0.04), mat_baseboard, bevel=0.002)
add_box(room_coll, "Base_E", (0.018, 5.0, 0.08), (W / 2 - 0.009, -0.18, 0.04), mat_baseboard, bevel=0.002)
add_box(room_coll, "Base_W", (0.018, 5.0, 0.08), (-W / 2 + 0.009, -0.18, 0.04), mat_baseboard, bevel=0.002)

slat_n, slat_w, slat_g = 24, 0.042, 0.032
tot_bw = slat_n * (slat_w + slat_g)
add_box(room_coll, "Boiserie_Back", (tot_bw + 0.06, 0.014, H - 0.08), (0.0, D / 2 - 0.007, 0.08 + (H - 0.08) / 2), mat_metal)
for i in range(slat_n):
    sx = -tot_bw / 2.0 + slat_w / 2.0 + i * (slat_w + slat_g)
    add_box(room_coll, f"Slat_{i:02d}", (slat_w, 0.030, H - 0.08), (sx, D / 2 - 0.028, 0.08 + (H - 0.08) / 2), mat_oak, bevel=0.003)

render_to(FRAMES_DIR / "stage_1_room.png", 1300, 1038, samples=64)
print("Rendered stage_1_room.png (Cycles)")

# --- STAGE 2: HERO FURNITURE ---
add_box(room_coll, "Rug", (3.10, 2.30, 0.016), (-0.05, 0.15, 0.008), mat_rug, bevel=0.007, smooth=True)

sofa = bpy.data.objects.new("Sofa_Root", None)
sofa.location = (-0.30, -0.78, 0.0)
room_coll.objects.link(sofa)
add_box(room_coll, "Sofa_Base", (2.18, 0.94, 0.16), (0, 0, 0.21), mat_sofa, bevel=0.025, smooth=True, parent=sofa)
add_box(room_coll, "Sofa_Chaise", (0.86, 0.72, 0.16), (-0.82, 0.84, 0.21), mat_sofa, bevel=0.025, smooth=True, parent=sofa)
add_box(room_coll, "Sofa_Back", (2.18, 0.18, 0.60), (0, -0.39, 0.48), mat_sofa, bevel=0.035, smooth=True, parent=sofa)
add_box(room_coll, "Sofa_ArmL", (0.16, 0.96, 0.46), (-1.17, 0, 0.41), mat_sofa, bevel=0.03, smooth=True, parent=sofa)
add_box(room_coll, "Sofa_ArmR", (0.16, 0.96, 0.46), (1.17, 0, 0.41), mat_sofa, bevel=0.03, smooth=True, parent=sofa)
add_box(room_coll, "Sofa_Seat1", (0.72, 1.50, 0.16), (-0.73, 0.44, 0.37), mat_sofa, bevel=0.048, bevel_segs=5, smooth=True, parent=sofa)
add_box(room_coll, "Sofa_Seat2", (0.72, 0.78, 0.16), (0.00, 0.08, 0.37), mat_sofa, bevel=0.048, bevel_segs=5, smooth=True, parent=sofa)
add_box(room_coll, "Sofa_Seat3", (0.72, 0.78, 0.16), (0.73, 0.08, 0.37), mat_sofa, bevel=0.048, bevel_segs=5, smooth=True, parent=sofa)
for idx, cx in enumerate((-0.73, 0.00, 0.73)):
    add_box(room_coll, f"Sofa_BC_{idx}", (0.70, 0.18, 0.40), (cx, -0.22, 0.63), mat_sofa, bevel=0.058, bevel_segs=5, smooth=True, rot_deg=(-10, 0, 0), parent=sofa)
for lx, ly in ((-1.15, -0.38), (1.15, -0.38), (1.15, 0.38), (-0.42, 0.38), (-1.15, 1.12), (-0.45, 1.12)):
    add_cyl(room_coll, f"Sofa_Leg_{lx}_{ly}", 0.022, 0.017, 0.14, (lx, ly, 0.07), mat_walnut, segs=18, parent=sofa)

for pname, sz, loc, rot, pmat in (
    ("Pil_T", (0.42, 0.14, 0.40), (-0.86, -0.06, 0.59), (-16, 8, 22), mat_pt),
    ("Pil_S", (0.38, 0.13, 0.36), (0.82, -0.06, 0.57), (-18, -6, -18), mat_ps),
    ("Pil_C", (0.36, 0.12, 0.34), (0.52, -0.04, 0.55), (-14, 4, -8), mat_pc),
):
    mesh = bpy.data.meshes.new(pname)
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    bmesh.ops.subdivide_edges(bm, edges=bm.edges[:], cuts=3, use_grid_fill=True)
    for v in bm.verts:
        x, y, z = v.co
        v.co = Vector((x * sz[0], y * sz[1] * (1.0 + 0.38 * (1.0 - min(1.0, (x * x + z * z) * 1.4))), z * sz[2]))
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(mesh)
    bm.free()
    for p in mesh.polygons:
        p.use_smooth = True
    obj = bpy.data.objects.new(pname, mesh)
    obj.location = loc
    obj.rotation_euler = tuple(math.radians(a) for a in rot)
    obj.data.materials.append(pmat)
    room_coll.objects.link(obj)
    obj.parent = sofa
    obj.modifiers.new("Subsurf", "SUBSURF").levels = 2

tbl = bpy.data.objects.new("Table_Root", None)
tbl.location = (0.28, 0.35, 0.0)
room_coll.objects.link(tbl)
add_cyl(room_coll, "Table_Top", 0.48, 0.48, 0.036, (0, 0, 0.38), mat_oak, segs=64, bevel=0.008, parent=tbl)
for ang in (0, 120, 240):
    r = math.radians(ang)
    add_cyl(room_coll, f"Table_Leg_{ang}", 0.015, 0.015, 0.365, (0.32 * math.cos(r), 0.32 * math.sin(r), 0.182), mat_metal, segs=20, parent=tbl)
add_cyl(room_coll, "Table_Sub", 0.28, 0.28, 0.028, (-0.42, -0.26, 0.31), mat_walnut, segs=48, bevel=0.006, parent=tbl)
for ang in (30, 150, 270):
    r = math.radians(ang)
    add_cyl(room_coll, f"Table_SubLeg_{ang}", 0.012, 0.012, 0.296, (-0.42 + 0.18 * math.cos(r), -0.26 + 0.18 * math.sin(r), 0.148), mat_metal, segs=16, parent=tbl)

tv_y = 2.02
add_box(room_coll, "TV_Cab", (2.30, 0.44, 0.36), (0.0, tv_y, 0.34), mat_walnut, bevel=0.008)
for i in range(4):
    dx = -0.84 + i * 0.56
    add_box(room_coll, f"TV_Door_{i}", (0.545, 0.02, 0.325), (dx, tv_y - 0.225, 0.34), mat_walnut, bevel=0.004)
    add_box(room_coll, f"TV_Pull_{i}", (0.10, 0.014, 0.012), (dx, tv_y - 0.242, 0.46), mat_brass, bevel=0.002)
for lx in (-1.05, 0.0, 1.05):
    add_box(room_coll, f"TV_Foot_{lx}", (0.03, 0.38, 0.16), (lx, tv_y, 0.08), mat_metal, bevel=0.002)
add_box(room_coll, "TV_Bezel", (1.46, 0.026, 0.84), (0.0, 2.22, 1.24), mat_metal, bevel=0.004)
add_box(room_coll, "TV_Screen", (1.43, 0.008, 0.81), (0.0, 2.205, 1.24), mat_tv)

chair = bpy.data.objects.new("Chair_Root", None)
chair.location = (1.72, -0.05, 0.0)
chair.rotation_euler = (0.0, 0.0, math.radians(-135))
room_coll.objects.link(chair)
add_box(room_coll, "Chair_Seat", (0.68, 0.66, 0.14), (0, 0, 0.41), mat_armchair, bevel=0.048, bevel_segs=5, smooth=True, parent=chair)
add_box(room_coll, "Chair_Back", (0.66, 0.14, 0.48), (0, -0.28, 0.68), mat_armchair, bevel=0.048, bevel_segs=5, smooth=True, rot_deg=(-14, 0, 0), parent=chair)
for sx in (-0.36, 0.36):
    add_box(room_coll, f"Chair_Arm_{sx}", (0.045, 0.62, 0.035), (sx, -0.02, 0.59), mat_oak, bevel=0.009, smooth=True, parent=chair)
    add_cyl(room_coll, f"Chair_LF_{sx}", 0.018, 0.014, 0.59, (sx, 0.26, 0.295), mat_oak, segs=20, parent=chair)
    add_cyl(room_coll, f"Chair_LB_{sx}", 0.018, 0.014, 0.59, (sx, -0.28, 0.295), mat_oak, segs=20, rot_deg=(-6, 0, 0), parent=chair)

render_to(FRAMES_DIR / "stage_2_furniture.png", 1300, 1038, samples=64)
print("Rendered stage_2_furniture.png (Cycles)")

# --- STAGE 3: PLANT, TRANSLUCENT GLOWING LAMP, WARM LED STRIPS, DECOR ---
lamp = bpy.data.objects.new("Lamp_Root", None)
lamp.location = (-2.05, -0.95, 0.0)
room_coll.objects.link(lamp)
add_cyl(room_coll, "Lamp_Base", 0.19, 0.18, 0.025, (0, 0, 0.0125), mat_metal, segs=40, parent=lamp)
add_cyl(room_coll, "Lamp_Pole", 0.012, 0.012, 1.48, (0, 0, 0.75), mat_metal, segs=20, parent=lamp)
add_cyl(room_coll, "Lamp_Brass", 0.020, 0.020, 0.06, (0, 0, 1.46), mat_brass, segs=20, parent=lamp)
sh = add_cyl(room_coll, "Lamp_Shade", 0.24, 0.19, 0.34, (0, 0, 1.62), mat_shade, segs=48, cap_ends=False, parent=lamp)
sh.modifiers.new("Solidify", "SOLIDIFY").thickness = 0.003

# Real warm incandescent bulb inside the translucent linen lamp shade
bulb_data = bpy.data.lights.new("Lamp_Bulb_Data", type="POINT")
bulb_data.energy = 110.0
bulb_data.color = (1.0, 0.68, 0.34)
bulb_data.shadow_soft_size = 0.08
bulb_obj = bpy.data.objects.new("Lamp_Bulb", bulb_data)
bulb_obj.location = (-2.05, -0.95, 1.60)
room_coll.objects.link(bulb_obj)

# Real physical recessed LED strips along BOTH edges of the wooden TV boiserie!
add_box(room_coll, "LED_Strip_L", (0.016, 0.012, 2.65), (-tot_bw / 2.0 - 0.032, D / 2 - 0.012, 1.45), mat_led)
add_box(room_coll, "LED_Strip_R", (0.016, 0.012, 2.65), (tot_bw / 2.0 + 0.032, D / 2 - 0.012, 1.45), mat_led)

# Indoor plant
plant = bpy.data.objects.new("Plant_Root", None)
plant.location = (1.58, 1.82, 0.0)
room_coll.objects.link(plant)
add_cyl(room_coll, "Pot", 0.16, 0.22, 0.42, (0, 0, 0.21), mat_terracotta, segs=48, bevel=0.006, parent=plant)
add_cyl(room_coll, "Soil", 0.20, 0.20, 0.03, (0, 0, 0.39), mat_soil, segs=32, parent=plant)
for idx, (loc, h, rot) in enumerate((
    ((0, 0, 0.78), 0.85, (4, -6, 0)),
    ((0.06, -0.04, 0.92), 0.75, (-12, 14, 25)),
    ((-0.07, 0.05, 0.85), 0.68, (14, -16, -20)),
)):
    add_cyl(room_coll, f"Stem_{idx}", 0.016, 0.008, h, loc, mat_walnut, segs=12, rot_deg=rot, parent=plant)

pts_leaf = [
    (0.0, 0.0, 0.0), (0.08, 0.08, 0.02), (0.0, 0.10, 0.01), (-0.08, 0.08, 0.02),
    (0.10, 0.20, 0.01), (0.0, 0.22, -0.005), (-0.10, 0.20, 0.01), (0.0, 0.32, -0.04),
]
for idx, (loc, rot, sc) in enumerate((
    ((0.0, 0.0, 1.18), (22, 0, 15), 1.15), ((0.02, -0.02, 1.15), (30, 8, 95), 1.10),
    ((-0.02, 0.02, 1.12), (28, -5, 185), 1.20), ((0.01, 0.01, 1.08), (35, 4, 265), 1.05),
    ((0.12, -0.08, 1.24), (24, -10, 45), 1.00), ((0.10, -0.10, 1.18), (38, 6, 130), 0.95),
    ((0.14, -0.06, 1.28), (15, 0, 320), 0.90), ((-0.14, 0.09, 1.14), (26, 8, 210), 1.05),
    ((-0.12, 0.11, 1.08), (34, -6, 295), 1.00), ((-0.05, -0.04, 0.88), (42, 0, 60), 0.95),
    ((0.06, 0.05, 0.92), (40, 0, 160), 0.95), ((-0.06, 0.02, 0.76), (45, 0, 240), 0.85),
    ((0.04, -0.06, 0.72), (48, 0, 350), 0.85), ((0.0, 0.0, 1.26), (12, 0, 225), 0.90),
)):
    mesh = bpy.data.meshes.new(f"Leaf_{idx}")
    bm = bmesh.new()
    v = [bm.verts.new(Vector(p) * sc) for p in pts_leaf]
    bm.faces.new((v[0], v[1], v[2]))
    bm.faces.new((v[0], v[2], v[3]))
    bm.faces.new((v[1], v[4], v[5], v[2]))
    bm.faces.new((v[2], v[5], v[6], v[3]))
    bm.faces.new((v[4], v[7], v[5]))
    bm.faces.new((v[5], v[7], v[6]))
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(mesh)
    bm.free()
    for p in mesh.polygons:
        p.use_smooth = True
    obj = bpy.data.objects.new(f"Leaf_{idx}", mesh)
    obj.location = loc
    obj.rotation_euler = tuple(math.radians(a) for a in rot)
    obj.data.materials.append(mat_leaf)
    room_coll.objects.link(obj)
    obj.parent = plant
    obj.modifiers.new("Subsurf", "SUBSURF").levels = 2
    obj.modifiers.new("Solidify", "SOLIDIFY").thickness = 0.003


def add_vase(name, loc, sxy, sz, mat):
    mesh = bpy.data.meshes.new(name)
    bm = bmesh.new()
    prof = [(0.045, 0.0), (0.070, 0.05), (0.082, 0.12), (0.062, 0.19), (0.038, 0.24), (0.044, 0.27)]
    rings = [[bm.verts.new((r * sxy * math.cos(2 * math.pi * s / 40), r * sxy * math.sin(2 * math.pi * s / 40), z * sz)) for s in range(40)] for r, z in prof]
    for ri in range(len(rings) - 1):
        for s in range(40):
            sn = (s + 1) % 40
            bm.faces.new((rings[ri][s], rings[ri][sn], rings[ri + 1][sn], rings[ri + 1][s]))
    bm.faces.new(rings[0][::-1])
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(mesh)
    bm.free()
    for p in mesh.polygons:
        p.use_smooth = True
    obj = bpy.data.objects.new(name, mesh)
    obj.location = loc
    obj.data.materials.append(mat)
    room_coll.objects.link(obj)
    obj.modifiers.new("Solidify", "SOLIDIFY").thickness = 0.008


add_vase("Vase_Tbl", (0.16, 0.42, 0.398), 1.0, 0.95, mat_ceramic)
add_box(room_coll, "Book_1", (0.28, 0.21, 0.028), (0.42, 0.26, 0.412), mat_b1, bevel=0.003, rot_deg=(0, 0, 14))
add_box(room_coll, "Book_2", (0.24, 0.18, 0.024), (0.41, 0.27, 0.438), mat_b2, bevel=0.003, rot_deg=(0, 0, -6))
add_vase("Vase_TV", (-0.88, 1.98, 0.52), 0.85, 1.15, mat_terracotta)
add_box(room_coll, "Book_TV", (0.26, 0.19, 0.026), (0.85, 1.98, 0.533), mat_b2, bevel=0.002, rot_deg=(0, 0, -8))
add_cyl(room_coll, "Candle", 0.04, 0.04, 0.11, (0.68, 1.95, 0.575), mat_ceramic, segs=32)

# Render Gallery 01 Hero Living Room in FULL Cycles 160 samples (1920x1080)!
render_to(IMG_DIR / "gallery_01_living_room.png", 1920, 1080, samples=160)
print("Rendered gallery_01_living_room.png (Cycles 160spp)")

# Render Stage 3 (1300x1038 @ 64spp)
render_to(FRAMES_DIR / "stage_3_complete.png", 1300, 1038, samples=64)
print("Rendered stage_3_complete.png (Cycles)")

# --- STAGE 4: 48 SMOOTH CAMERA GLIDE FRAMES IN CYCLES OPTIX (28spp OptiX denoised!) ---
start_loc = Vector((2.28, -2.35, 1.36))
end_loc = Vector((1.72, -2.05, 1.30))
start_tgt = Vector((-0.20, 0.68, 0.96))
end_tgt = Vector((-0.38, 0.85, 1.00))

num_glide = 48
for f in range(num_glide):
    t = f / float(num_glide - 1)
    s = t * t * (3.0 - 2.0 * t)
    set_camera(start_loc.lerp(end_loc, s), start_tgt.lerp(end_tgt, s), lens=24.0, dof_dist=3.5, fstop=5.6)
    render_to(FRAMES_DIR / f"glide_{f:03d}.png", 1300, 1038, samples=28)

print(f"ALL CYCLES RTX PROMO RENDERS COMPLETE ({num_glide} glide frames + 4 stages + 2 HD gallery images)!")
