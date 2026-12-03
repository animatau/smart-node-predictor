"""Single & batch PBR texture material builder and map mute/debugger operators."""

import os
import re
import bpy
from bpy_extras.io_utils import ImportHelper

from .layout_utils import (
    frame_nodes,
    get_abs_location,
    get_matching_socket,
    shift_upstream_nodes,
)

FRAME_LABELS_BY_MAP = {
    "COLOR": ("Base Color", "Base Color + AO", "Base Color (Anime PBR)"),
    "AO": ("Base Color + AO", "Ambient Occlusion"),
    "NORMAL": ("Normal Map",),
    "ALPHA": ("Alpha (Opacity)",),
    "METALLIC": ("Metallic",),
    "ROUGHNESS": ("Roughness",),
    "ADVANCED": ("M (Packed) Map", "B (Base/Tint) Mask"),
}

SMART_FRAME_NAMES = {
    "Mapping",
    "Base Color",
    "Base Color + AO",
    "Base Color (Anime PBR)",
    "Ambient Occlusion",
    "Alpha (Opacity)",
    "Metallic",
    "Roughness",
    "Normal Map",
    "M (Packed) Map",
    "B (Base/Tint) Mask",
    "Smart Texture Import",
}


def _parse_rules(operator):
    def parse_rule(raw):
        return [x.strip().lower() for x in raw.split(",") if x.strip()]

    return {
        "COLOR": parse_rule(operator.rule_color),
        "NORMAL": parse_rule(operator.rule_normal),
        "AO": parse_rule(operator.rule_ao),
        "METALLIC": parse_rule(operator.rule_metallic),
        "ROUGHNESS": parse_rule(operator.rule_roughness),
        "ALPHA": parse_rule(operator.rule_alpha),
        "M_MAP": parse_rule(operator.rule_m),
        "B_MAP": parse_rule(operator.rule_b),
    }


def _match_texture_files(filepaths, rules):
    matches = {}
    for filepath in filepaths:
        name_lower = os.path.splitext(os.path.basename(filepath))[0].lower()
        best_match = None
        for key, keywords in rules.items():
            for kw in keywords:
                if len(kw) <= 2:
                    if (
                        name_lower.endswith(kw)
                        or f"_{kw}" in name_lower
                        or f"-{kw}" in name_lower
                    ):
                        best_match = key
                        break
                elif kw in name_lower:
                    best_match = key
                    break
            if best_match:
                break
        if best_match:
            matches[best_match] = filepath
    return matches


def clear_previous_smart_nodes(tree):
    frames_to_delete = [
        n for n in tree.nodes if n.type == "FRAME" and n.label in SMART_FRAME_NAMES
    ]
    for frame in frames_to_delete:
        for child in [n for n in tree.nodes if n.parent == frame]:
            tree.nodes.remove(child)
        tree.nodes.remove(frame)


def garbage_collect_nodes(tree, cleanup_frames=True):
    garbage_types = {
        "ShaderNodeTexImage",
        "ShaderNodeNormalMap",
        "ShaderNodeSeparateColor",
        "ShaderNodeSeparateRGB",
        "ShaderNodeMix",
        "ShaderNodeMixRGB",
        "ShaderNodeMapping",
        "ShaderNodeTexCoord",
    }
    deleted_any = True
    while deleted_any:
        deleted_any = False
        for node in list(tree.nodes):
            if node.bl_idname in garbage_types and not any(
                len(out.links) > 0 for out in node.outputs
            ):
                tree.nodes.remove(node)
                deleted_any = True
                break

    if cleanup_frames:
        empty_frames = [
            n
            for n in tree.nodes
            if n.type == "FRAME" and not any(c.parent == n for c in tree.nodes)
        ]
        for frame in empty_frames:
            tree.nodes.remove(frame)


def build_smart_material(tree, active, matches, cleanup=True, cleanup_frames=True):
    clear_previous_smart_nodes(tree)
    for in_sock in active.inputs:
        for link in in_sock.links:
            shift_upstream_nodes(link.from_node, -800)

    base_x, base_y = get_abs_location(active)
    tex_coord = tree.nodes.new("ShaderNodeTexCoord")
    mapping = tree.nodes.new("ShaderNodeMapping")
    tree.links.new(tex_coord.outputs["UV"], mapping.inputs["Vector"])
    tex_coord.location = (base_x - 1000, base_y)
    mapping.location = (base_x - 800, base_y)
    frame_nodes(tree, [tex_coord, mapping], "Mapping", (0.4, 0.2, 0.6))

    y_offset = 0

    def add_tex(filepath, y_off, is_color=False):
        tex = tree.nodes.new("ShaderNodeTexImage")
        tex.location = (base_x - 500, base_y + y_off)
        filename = os.path.basename(filepath)
        img = bpy.data.images.get(filename)
        if not img:
            try:
                img = bpy.data.images.load(filepath)
            except RuntimeError:
                img = None
        if img:
            tex.image = img
            if not is_color:
                try:
                    img.colorspace_settings.name = "Non-Color"
                except (AttributeError, TypeError):
                    pass
        tree.links.new(mapping.outputs["Vector"], tex.inputs["Vector"])
        return tex

    if "COLOR" in matches:
        color_nodes = []
        tex = add_tex(matches["COLOR"], y_offset, is_color=True)
        color_nodes.append(tex)
        y_offset -= 280
        target_in = get_matching_socket(active.inputs, name_fallback="Base Color")
        if target_in:
            tree.links.new(tex.outputs["Color"], target_in)
        if "AO" in matches:
            ao_tex = add_tex(matches["AO"], y_offset)
            color_nodes.append(ao_tex)
            y_offset -= 280
        frame_nodes(tree, color_nodes, "Base Color (Anime PBR)", (0.8, 0.6, 0.2))
    elif "AO" in matches:
        ao_tex = add_tex(matches["AO"], y_offset)
        y_offset -= 280
        frame_nodes(tree, [ao_tex], "Ambient Occlusion", (0.2, 0.2, 0.2))

    if "ALPHA" in matches:
        tex = add_tex(matches["ALPHA"], y_offset)
        y_offset -= 280
        target_in = get_matching_socket(active.inputs, name_fallback="Alpha")
        if target_in:
            tree.links.new(tex.outputs["Alpha"], target_in)
        frame_nodes(tree, [tex], "Alpha (Opacity)", (0.9, 0.9, 0.9))

    if "METALLIC" in matches:
        tex = add_tex(matches["METALLIC"], y_offset)
        y_offset -= 280
        target_in = get_matching_socket(active.inputs, name_fallback="Metallic")
        if target_in:
            tree.links.new(tex.outputs["Color"], target_in)
        frame_nodes(tree, [tex], "Metallic", (0.7, 0.7, 0.7))

    if "ROUGHNESS" in matches:
        tex = add_tex(matches["ROUGHNESS"], y_offset)
        y_offset -= 280
        target_in = get_matching_socket(active.inputs, name_fallback="Roughness")
        if target_in:
            tree.links.new(tex.outputs["Color"], target_in)
        frame_nodes(tree, [tex], "Roughness", (0.4, 0.4, 0.4))

    if "NORMAL" in matches:
        tex = add_tex(matches["NORMAL"], y_offset)
        y_offset -= 280
        normal_map = tree.nodes.new("ShaderNodeNormalMap")
        normal_map.location = (tex.location.x + 250, tex.location.y)
        tree.links.new(tex.outputs["Color"], normal_map.inputs["Color"])
        target_in = get_matching_socket(
            active.inputs, target_type="VECTOR", name_fallback="Normal"
        )
        if target_in:
            tree.links.new(normal_map.outputs["Normal"], target_in)
        frame_nodes(tree, [tex, normal_map], "Normal Map", (0.4, 0.4, 0.8))

    if "M_MAP" in matches:
        tex = add_tex(matches["M_MAP"], y_offset)
        y_offset -= 280
        sep = tree.nodes.new("ShaderNodeSeparateColor")
        sep.location = (tex.location.x + 200, tex.location.y)
        tree.links.new(tex.outputs["Color"], sep.inputs["Color"])
        met_in = get_matching_socket(active.inputs, name_fallback="Metallic")
        rough_in = get_matching_socket(active.inputs, name_fallback="Roughness")
        if met_in:
            tree.links.new(sep.outputs["Red"], met_in)
        if rough_in:
            tree.links.new(sep.outputs["Green"], rough_in)

        alpha_in = get_matching_socket(active.inputs, name_fallback="Alpha")
        if alpha_in:
            alpha_tex = add_tex(matches["M_MAP"], y_offset, is_color=False)
            y_offset -= 280
            tree.links.new(alpha_tex.outputs["Color"], alpha_in)
            frame_nodes(tree, [tex, sep, alpha_tex], "M (Packed) Map", (0.3, 0.7, 0.5))
        else:
            frame_nodes(tree, [tex, sep], "M (Packed) Map", (0.3, 0.7, 0.5))

    if "B_MAP" in matches:
        tex = add_tex(matches["B_MAP"], y_offset)
        y_offset -= 280
        sep = tree.nodes.new("ShaderNodeSeparateColor")
        sep.location = (tex.location.x + 200, tex.location.y)
        tree.links.new(tex.outputs["Color"], sep.inputs["Color"])
        frame_nodes(tree, [tex, sep], "B (Base/Tint) Mask", (0.8, 0.2, 0.2))

    if cleanup:
        garbage_collect_nodes(tree, cleanup_frames)


def get_map_mute_state(context, scope, map_type):
    obj = context.active_object
    if not obj or not getattr(obj, "data", None) or not hasattr(obj.data, "materials"):
        return False

    if scope == "GLOBAL":
        mats = [m for m in obj.data.materials if m and m.use_nodes]
    else:
        props = getattr(context.scene, "snp_props", None)
        if not props or props.active_debug_material == "NONE":
            return False
        mat = bpy.data.materials.get(props.active_debug_material)
        mats = [mat] if (mat and mat.use_nodes) else []

    target_labels = FRAME_LABELS_BY_MAP.get(map_type, ())
    for mat in mats:
        for node in mat.node_tree.nodes:
            if node.type == "FRAME" and node.label in target_labels:
                for child in mat.node_tree.nodes:
                    if getattr(child, "parent", None) != node:
                        continue
                    if map_type == "AO" and child.type in {"MIX", "MIX_RGB"}:
                        return not any(out.links for out in child.outputs)
                    if map_type == "COLOR" and child.type == "TEX_IMAGE":
                        is_ao = any(
                            l.to_node.type in {"MIX", "MIX_RGB"}
                            and (
                                l.to_socket.name in {"B", "Color2"}
                                or list(l.to_node.inputs).index(l.to_socket) == 2
                            )
                            for out in child.outputs
                            for l in out.links
                        )
                        if not is_ao:
                            return child.mute
                    elif map_type not in {"AO", "COLOR"} and child.type in {
                        "TEX_IMAGE",
                        "NORMAL_MAP",
                        "MIX",
                        "SEPARATE_COLOR",
                        "MIX_RGB",
                    }:
                        return child.mute
    return False


class _NamingRulesMixin:
    rule_color: bpy.props.StringProperty(
        name="Base Color", default="_d, _c, color, albedo, diffuse, basecolor"
    )
    rule_normal: bpy.props.StringProperty(name="Normal", default="_n, normal, nrm")
    rule_ao: bpy.props.StringProperty(
        name="AO / Occlusion", default="_o, ao, occlusion, ambient"
    )
    rule_metallic: bpy.props.StringProperty(
        name="Metallic", default="_metal, metallic"
    )
    rule_roughness: bpy.props.StringProperty(
        name="Roughness", default="_r, rough, roughness"
    )
    rule_alpha: bpy.props.StringProperty(
        name="Alpha / Opacity", default="_a, alpha, opacity"
    )
    rule_m: bpy.props.StringProperty(
        name="M (Packed Map)", default="_m, mask, packed"
    )
    rule_b: bpy.props.StringProperty(
        name="B (Tint Mask)", default="_b, base, tint"
    )

    def draw_rules(self, layout):
        box = layout.box()
        box.label(text="Smart Naming Rules", icon="SORTALPHA")
        box.prop(self, "rule_color")
        box.prop(self, "rule_normal")
        box.prop(self, "rule_ao")
        box.prop(self, "rule_metallic")
        box.prop(self, "rule_roughness")
        box.prop(self, "rule_alpha")
        box.separator()
        box.label(text="Advanced / Anime Maps", icon="TEXTURE")
        box.prop(self, "rule_m")
        box.prop(self, "rule_b")


class SNP_OT_SmartTextureImport(_NamingRulesMixin, bpy.types.Operator, ImportHelper):
    bl_idname = "node.snp_smart_texture_import"
    bl_label = "Smart Texture Import"
    bl_description = "Import multiple textures and auto-connect based on naming rules"
    bl_options = {"REGISTER", "UNDO"}

    filter_glob: bpy.props.StringProperty(
        default="*.jpg;*.jpeg;*.png;*.tif;*.tiff;*.bmp;*.targa;*.tga",
        options={"HIDDEN"},
    )
    files: bpy.props.CollectionProperty(
        type=bpy.types.OperatorFileListElement, options={"HIDDEN", "SKIP_SAVE"}
    )
    directory: bpy.props.StringProperty(
        subtype="DIR_PATH", options={"HIDDEN", "SKIP_SAVE"}
    )

    def draw(self, context):
        self.draw_rules(self.layout)

    def execute(self, context):
        if not self.files:
            return {"CANCELLED"}
        tree = context.space_data.edit_tree
        active = context.active_node
        if not tree or not active or active.bl_idname != "ShaderNodeBsdfPrincipled":
            self.report({"WARNING"}, "Please select a Principled BSDF node first.")
            return {"CANCELLED"}

        rules = _parse_rules(self)
        filepaths = [os.path.join(self.directory, f.name) for f in self.files]
        matches = _match_texture_files(filepaths, rules)

        props = getattr(context.scene, "snp_props", None)
        cleanup = props.cleanup_unlinked_nodes if props else True
        cleanup_frames = props.cleanup_empty_frames if props else True
        build_smart_material(tree, active, matches, cleanup, cleanup_frames)
        return {"FINISHED"}


class SNP_OT_BatchTextureImport(_NamingRulesMixin, bpy.types.Operator, ImportHelper):
    bl_idname = "node.snp_batch_texture_import"
    bl_label = "Batch Auto-Material"
    bl_description = (
        "Select a folder. Auto-matches and builds node trees for all materials on the active object."
    )
    bl_options = {"REGISTER", "UNDO"}

    directory: bpy.props.StringProperty(
        subtype="DIR_PATH", options={"HIDDEN", "SKIP_SAVE"}
    )
    filter_folder: bpy.props.BoolProperty(default=True, options={"HIDDEN"})

    def draw(self, context):
        self.draw_rules(self.layout)

    def execute(self, context):
        obj = context.active_object
        if not obj or not getattr(obj, "data", None) or not hasattr(obj.data, "materials"):
            self.report({"WARNING"}, "No active object with materials found.")
            return {"CANCELLED"}

        if not os.path.isdir(self.directory):
            return {"CANCELLED"}

        rules = _parse_rules(self)
        all_files = os.listdir(self.directory)
        prefixes = ("mi_", "m_", "t_", "mat_", "tex_")
        props = getattr(context.scene, "snp_props", None)
        cleanup = props.cleanup_unlinked_nodes if props else True
        cleanup_frames = props.cleanup_empty_frames if props else True

        def strip_prefix(text):
            low = text.lower()
            for prefix in prefixes:
                if low.startswith(prefix):
                    return low[len(prefix) :]
            return low

        def find_mat_files(search_name):
            return [f for f in all_files if search_name in strip_prefix(f)]

        processed = 0
        for mat in obj.data.materials:
            if not mat or not mat.use_nodes:
                continue
            active = next(
                (n for n in mat.node_tree.nodes if n.bl_idname == "ShaderNodeBsdfPrincipled"),
                None,
            )
            if not active:
                continue

            clean_mat = strip_prefix(mat.name)
            mat_files = find_mat_files(clean_mat)
            if not mat_files:
                stripped = re.sub(r"_\d+$", "", clean_mat)
                if stripped != clean_mat:
                    mat_files = find_mat_files(stripped)
            if not mat_files:
                continue

            filepaths = [os.path.join(self.directory, f) for f in mat_files]
            matches = _match_texture_files(filepaths, rules)
            if matches:
                build_smart_material(mat.node_tree, active, matches, cleanup, cleanup_frames)
                processed += 1

        self.report({"INFO"}, f"Batch processed {processed} materials.")
        return {"FINISHED"}


class SNP_OT_ToggleMap(bpy.types.Operator):
    bl_idname = "node.snp_toggle_map"
    bl_label = "Toggle Map"
    bl_options = {"REGISTER", "UNDO"}

    map_type: bpy.props.StringProperty()
    scope: bpy.props.StringProperty()

    def execute(self, context):
        obj = context.active_object
        if not obj or not getattr(obj, "data", None) or not hasattr(obj.data, "materials"):
            return {"CANCELLED"}

        if self.scope == "GLOBAL":
            mats = [m for m in obj.data.materials if m and m.use_nodes]
        else:
            props = getattr(context.scene, "snp_props", None)
            if not props or props.active_debug_material == "NONE":
                return {"CANCELLED"}
            mat = bpy.data.materials.get(props.active_debug_material)
            mats = [mat] if (mat and mat.use_nodes) else []

        target_labels = FRAME_LABELS_BY_MAP.get(self.map_type, ())
        target_nodes = []
        ao_data = []

        for mat in mats:
            for node in mat.node_tree.nodes:
                if node.type != "FRAME" or node.label not in target_labels:
                    continue
                if self.map_type == "AO":
                    mix_node = next(
                        (
                            c
                            for c in mat.node_tree.nodes
                            if getattr(c, "parent", None) == node
                            and c.type in {"MIX", "MIX_RGB"}
                        ),
                        None,
                    )
                    base_tex = None
                    if mix_node:
                        for child in mat.node_tree.nodes:
                            if getattr(child, "parent", None) == node and child.type == "TEX_IMAGE":
                                is_b = any(
                                    l.to_node == mix_node
                                    and (
                                        l.to_socket.name in {"B", "Color2"}
                                        or list(l.to_node.inputs).index(l.to_socket) == 2
                                    )
                                    for out in child.outputs
                                    for l in out.links
                                )
                                if not is_b:
                                    base_tex = child
                    if mix_node and base_tex:
                        ao_data.append((mat.node_tree, mix_node, base_tex))
                else:
                    for child in mat.node_tree.nodes:
                        if getattr(child, "parent", None) != node:
                            continue
                        if self.map_type == "COLOR" and child.type == "TEX_IMAGE":
                            is_ao = any(
                                l.to_node.type in {"MIX", "MIX_RGB"}
                                and (
                                    l.to_socket.name in {"B", "Color2"}
                                    or list(l.to_node.inputs).index(l.to_socket) == 2
                                )
                                for out in child.outputs
                                for l in out.links
                            )
                            if not is_ao:
                                target_nodes.append(child)
                        elif self.map_type not in {"AO", "COLOR"} and child.type in {
                            "TEX_IMAGE",
                            "NORMAL_MAP",
                            "MIX",
                            "SEPARATE_COLOR",
                            "MIX_RGB",
                        }:
                            target_nodes.append(child)

        if self.map_type == "AO" and ao_data:
            is_bypassed = not any(out.links for out in ao_data[0][1].outputs)
            for tree, mix, base in ao_data:
                if is_bypassed:
                    target_socket, link_to_remove = None, None
                    for out in base.outputs:
                        for link in out.links:
                            if link.to_node != mix:
                                target_socket, link_to_remove = link.to_socket, link
                                break
                    if target_socket and link_to_remove:
                        tree.links.remove(link_to_remove)
                        mix_out = next(
                            (o for o in mix.outputs if o.type == "RGBA"),
                            mix.outputs[0],
                        )
                        tree.links.new(mix_out, target_socket)
                else:
                    target_socket, link_to_remove = None, None
                    for out in mix.outputs:
                        if out.links:
                            link_to_remove = out.links[0]
                            target_socket = link_to_remove.to_socket
                            break
                    if target_socket and link_to_remove:
                        tree.links.remove(link_to_remove)
                        tree.links.new(base.outputs[0], target_socket)
        elif target_nodes:
            new_state = not target_nodes[0].mute
            for node in target_nodes:
                node.mute = new_state

        for window in context.window_manager.windows:
            for area in window.screen.areas:
                if area.type == "NODE_EDITOR":
                    area.tag_redraw()
        return {"FINISHED"}
