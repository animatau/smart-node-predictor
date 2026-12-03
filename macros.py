"""Shader node macros, context actions, node insertion, and visual organization."""

import os
import time
import bpy

from .habits import record_habit
from .layout_utils import (
    frame_nodes,
    get_abs_location,
    get_first_valid_socket,
    get_matching_socket,
    is_valid_connection,
    resolve_group_overlap,
    resolve_overlap,
    shift_downstream_nodes,
    shift_upstream_nodes,
)

MACROS = ("PBR Setup", "Normal Setup", "Metallic Setup", "AO Setup")


def run_analysis(tree, active, state):
    """Inspects the active node for quick linter fixes, PBR fetch, or context actions."""
    cache = state["analysis_cache"]
    if active.name == cache["node_name"] and time.time() - cache["time"] < 1.0:
        return cache["linter"], cache["fetch"], cache["context"]

    linter, fetch, ctx = [], [], []

    if active.bl_idname == "ShaderNodeTexImage":
        try:
            if active.image and active.image.colorspace_settings.name == "sRGB":
                non_color_targets = {
                    "Roughness",
                    "Metallic",
                    "Normal",
                    "Displacement",
                    "Specular",
                    "Alpha",
                    "Transmission Weight",
                    "Transmission",
                }
                for out in active.outputs:
                    for link in out.links:
                        if link.to_socket.name in non_color_targets or link.to_node.bl_idname in {
                            "ShaderNodeSeparateColor",
                            "ShaderNodeSeparateRGB",
                        }:
                            linter.append({"id": "fix_color_space", "name": "Set Non-Color"})
                            break
        except (AttributeError, RuntimeError):
            pass

        if getattr(active, "image", None):
            try:
                filepath = bpy.path.abspath(active.image.filepath)
                if os.path.exists(filepath):
                    base_name = os.path.basename(filepath).lower()
                    if any(tok in base_name for tok in ("diff", "color", "albedo")):
                        fetch.append({"id": "load_pbr", "name": "Load PBR Set"})
            except (AttributeError, OSError):
                pass

    elif active.bl_idname in {"ShaderNodeMix", "ShaderNodeMixShader"}:
        try:
            fac_sock = active.inputs[0]
            if (
                not fac_sock.is_linked
                and fac_sock.type == "VALUE"
                and abs(fac_sock.default_value - 0.5) < 0.01
            ):
                linter.append({"id": "fix_mix_fac", "name": "Add Fresnel"})
        except (AttributeError, IndexError):
            pass

    elif active.bl_idname == "ShaderNodeBsdfPrincipled":
        try:
            trans = active.inputs.get("Transmission Weight") or active.inputs.get("Transmission")
            if trans and trans.default_value > 0.5:
                ctx.append({"id": "fix_glass", "name": "Fix Glass Shadows"})
        except AttributeError:
            pass
        try:
            met = active.inputs.get("Metallic")
            if met and met.default_value > 0.5:
                ctx.append({"id": "add_edge_wear", "name": "Add Edge Wear"})
        except AttributeError:
            pass

    cache.update(
        {
            "node_name": active.name,
            "linter": linter,
            "fetch": fetch,
            "context": ctx,
            "time": time.time(),
        }
    )
    return linter, fetch, ctx


def _analyze_theme(nodes):
    counts = {"Texture": 0, "Math": 0, "Color": 0, "Shader": 0, "Vector": 0}
    for node in nodes:
        name = node.bl_idname.lower()
        if any(k in name for k in ("tex", "noise", "voronoi")):
            counts["Texture"] += 1
        elif "math" in name:
            counts["Math"] += 1
        elif any(k in name for k in ("color", "mix", "rgb", "ramp")):
            counts["Color"] += 1
        elif any(k in name for k in ("bsdf", "emission")):
            counts["Shader"] += 1
        elif any(k in name for k in ("mapping", "coord", "normal", "bump")):
            counts["Vector"] += 1

    best_theme = max(counts, key=counts.get)
    if counts[best_theme] == 0:
        return "Node Group", (0.3, 0.3, 0.3)

    themes = {
        "Texture": ("Texture Processing", (0.8, 0.4, 0.1)),
        "Math": ("Math Operations", (0.3, 0.3, 0.35)),
        "Color": ("Color Management", (0.8, 0.7, 0.2)),
        "Shader": ("Shader Network", (0.2, 0.6, 0.3)),
        "Vector": ("Vector & Mapping", (0.4, 0.2, 0.8)),
    }
    return themes[best_theme]


def create_smart_frame(context):
    selected = context.selected_nodes
    if len(selected) < 2:
        return
    title, color = _analyze_theme(selected)
    bpy.ops.node.join()
    frame = context.active_node
    if frame and frame.type == "FRAME":
        frame.label = title
        frame.use_custom_color = True
        frame.color = color


def create_smart_capsule(context):
    selected = context.selected_nodes
    if len(selected) < 2:
        return
    title, color = _analyze_theme(selected)
    bpy.ops.node.group_make()
    group_node = context.active_node
    if group_node and group_node.type == "GROUP":
        group_node.label = title
        group_node.use_custom_color = True
        group_node.color = color
        if group_node.node_tree:
            group_node.node_tree.name = title


def _trace_to_bsdf(node, visited=None):
    if visited is None:
        visited = set()
    if node in visited:
        return None
    visited.add(node)

    if node.bl_idname in {"ShaderNodeBsdfPrincipled", "ShaderNodeEmission"}:
        return "BSDF"

    for out in node.outputs:
        for link in out.links:
            target_node = link.to_node
            target_sock = link.to_socket

            if target_node.bl_idname == "ShaderNodeBsdfPrincipled":
                if target_sock.name in {"Base Color", "Emission Color", "Subsurface Color"}:
                    return "ALBEDO"
                if target_sock.name in {"Roughness", "Metallic", "Specular", "IOR"}:
                    return "PBR"
                if target_sock.name in {"Normal", "Clearcoat Normal"}:
                    return "SURFACE"
                if target_sock.name in {"Alpha", "Transmission Weight", "Transmission"}:
                    return "ALPHA"
            elif target_node.bl_idname == "ShaderNodeOutputMaterial":
                if target_sock.name == "Displacement":
                    return "SURFACE"
            else:
                res = _trace_to_bsdf(target_node, visited)
                if res:
                    return res
    return None


def smart_organize_nodes(context):
    tree = context.space_data.edit_tree
    selected = context.selected_nodes
    if not selected or not tree:
        return

    groups = {
        "ALBEDO": [],
        "PBR": [],
        "SURFACE": [],
        "ALPHA": [],
        "COORD": [],
        "PROCEDURAL": [],
        "MATH": [],
    }

    for node in selected:
        if node.type in {"FRAME", "REROUTE"}:
            continue
        target = _trace_to_bsdf(node)
        if target:
            if target == "BSDF":
                continue
            groups[target].append(node)
        elif "Coord" in node.bl_idname or "Mapping" in node.bl_idname:
            groups["COORD"].append(node)
        elif "Tex" in node.bl_idname or "Noise" in node.bl_idname:
            groups["PROCEDURAL"].append(node)
        elif any(k in node.bl_idname for k in ("Math", "Mix", "RGB")):
            groups["MATH"].append(node)
        else:
            groups["PROCEDURAL"].append(node)

    group_meta = {
        "ALBEDO": ("Albedo & Color Network", (0.8, 0.5, 0.1)),
        "PBR": ("PBR Mask Engine", (0.3, 0.4, 0.5)),
        "SURFACE": ("Surface & Bump Details", (0.6, 0.2, 0.7)),
        "ALPHA": ("Alpha & Transparency", (0.2, 0.6, 0.5)),
        "COORD": ("UV & Vector Coordinates", (0.7, 0.2, 0.2)),
        "PROCEDURAL": ("Procedural Generators", (0.2, 0.6, 0.3)),
        "MATH": ("Math Operations", (0.3, 0.3, 0.35)),
    }

    for key, nodes in groups.items():
        if not nodes:
            continue
        for n in tree.nodes:
            n.select = False
        for n in nodes:
            n.select = True
        bpy.ops.node.join()
        frame = context.active_node
        if frame and frame.type == "FRAME":
            label, color = group_meta[key]
            frame.label = label
            frame.use_custom_color = True
            frame.color = color


def _get_best_connection(active, new_node):
    is_source = any(
        k in new_node.bl_idname for k in ("Tex", "RGB", "Value", "ColorRamp")
    )
    is_processor = active.bl_idname not in {
        "ShaderNodeOutputMaterial",
        "ShaderNodeOutputWorld",
    }

    if is_source and is_processor:
        new_out = get_first_valid_socket(new_node.outputs)
        if new_out:
            for sock in active.inputs:
                if (
                    not sock.hide
                    and sock.enabled
                    and sock.type == new_out.type
                    and not sock.is_linked
                    and is_valid_connection(new_out, sock)
                ):
                    return ("BACKWARD", new_out, sock)
            active_in = get_matching_socket(active.inputs, target_type=new_out.type)
            if active_in and is_valid_connection(new_out, active_in):
                return ("BACKWARD", new_out, active_in)

    active_out = get_first_valid_socket(active.outputs)
    if active_out:
        new_in = get_matching_socket(new_node.inputs, target_type=active_out.type)
        if new_in and is_valid_connection(active_out, new_in):
            return ("FORWARD", active_out, new_in)

    new_out = get_first_valid_socket(new_node.outputs)
    if new_out:
        for sock in active.inputs:
            if (
                not sock.hide
                and sock.enabled
                and sock.type == new_out.type
                and not sock.is_linked
                and is_valid_connection(new_out, sock)
            ):
                return ("BACKWARD", new_out, sock)
        active_in = get_matching_socket(active.inputs, target_type=new_out.type)
        if active_in and is_valid_connection(new_out, active_in):
            return ("BACKWARD", new_out, active_in)

    return (None, None, None)


def deploy_macro(context, macro_name):
    tree = context.space_data.edit_tree
    active = context.active_node
    if not tree:
        return

    base_x, base_y = get_abs_location(active) if active else (0.0, 0.0)

    if macro_name == "PBR Setup":
        tex_coord = tree.nodes.new("ShaderNodeTexCoord")
        mapping = tree.nodes.new("ShaderNodeMapping")
        img_tex = tree.nodes.new("ShaderNodeTexImage")
        tree.links.new(tex_coord.outputs["UV"], mapping.inputs["Vector"])
        tree.links.new(mapping.outputs["Vector"], img_tex.inputs["Vector"])

        if active:
            tex_coord.location = (base_x - 760, base_y)
            mapping.location = (base_x - 540, base_y)
            img_tex.location = (base_x - 310, base_y)
            target_in = get_matching_socket(
                active.inputs, target_type="RGBA", name_fallback="Base Color"
            )
            if target_in:
                tree.links.new(img_tex.outputs["Color"], target_in)
            resolve_group_overlap(tree, [tex_coord, mapping, img_tex])
            frame_nodes(tree, [tex_coord, mapping, img_tex], "PBR Setup", (0.8, 0.4, 0.1))

    elif macro_name == "Bump Setup":
        img_tex = tree.nodes.new("ShaderNodeTexImage")
        bump = tree.nodes.new("ShaderNodeBump")
        tree.links.new(img_tex.outputs["Color"], bump.inputs["Height"])

        if active:
            img_tex.location = (base_x - 540, base_y)
            bump.location = (base_x - 240, base_y)
            target_in = get_matching_socket(
                active.inputs, target_type="VECTOR", name_fallback="Normal"
            )
            if target_in:
                tree.links.new(bump.outputs["Normal"], target_in)
            resolve_group_overlap(tree, [img_tex, bump])
            frame_nodes(tree, [img_tex, bump], "Bump Detail", (0.6, 0.2, 0.7))

    elif macro_name == "Normal Setup":
        img_tex = tree.nodes.new("ShaderNodeTexImage")
        normal_map = tree.nodes.new("ShaderNodeNormalMap")
        tree.links.new(img_tex.outputs["Color"], normal_map.inputs["Color"])

        if active:
            img_tex.location = (base_x - 540, base_y)
            normal_map.location = (base_x - 240, base_y)
            target_in = get_matching_socket(
                active.inputs, target_type="VECTOR", name_fallback="Normal"
            )
            if target_in:
                tree.links.new(normal_map.outputs["Normal"], target_in)
            resolve_group_overlap(tree, [img_tex, normal_map])
            frame_nodes(tree, [img_tex, normal_map], "Normal Map", (0.4, 0.2, 0.8))

    elif macro_name == "Metallic Setup":
        img_tex = tree.nodes.new("ShaderNodeTexImage")
        if active:
            img_tex.location = (base_x - 320, base_y)
            target_in = get_matching_socket(
                active.inputs, target_type="VALUE", name_fallback="Metallic"
            )
            if target_in:
                tree.links.new(img_tex.outputs["Color"], target_in)
            resolve_group_overlap(tree, [img_tex])
            frame_nodes(tree, [img_tex], "Metallic Map", (0.5, 0.5, 0.5))

    elif macro_name == "AO Setup":
        img_tex = tree.nodes.new("ShaderNodeTexImage")
        mix = tree.nodes.new("ShaderNodeMix")
        mix.data_type = "RGBA"
        mix.blend_type = "MULTIPLY"
        mix.inputs["Factor"].default_value = 1.0

        if active:
            img_tex.location = (base_x - 540, base_y)
            mix.location = (base_x - 240, base_y)
            color_inputs = [inp for inp in mix.inputs if inp.type == "RGBA" and not inp.hide]
            if len(color_inputs) >= 2:
                tree.links.new(img_tex.outputs["Color"], color_inputs[1])
                target_in = get_matching_socket(
                    active.inputs, target_type="RGBA", name_fallback="Base Color"
                )
                if target_in:
                    if target_in.is_linked:
                        tree.links.new(target_in.links[0].from_socket, color_inputs[0])
                    mix_out = get_matching_socket(mix.outputs, target_type="RGBA")
                    if mix_out:
                        tree.links.new(mix_out, target_in)
            resolve_group_overlap(tree, [img_tex, mix])
            frame_nodes(tree, [img_tex, mix], "Ambient Occlusion", (0.2, 0.2, 0.2))

    elif macro_name == "M Packed Map":
        img_tex = tree.nodes.new("ShaderNodeTexImage")
        sep_color = tree.nodes.new("ShaderNodeSeparateColor")
        tree.links.new(img_tex.outputs["Color"], sep_color.inputs["Color"])

        if active:
            img_tex.location = (base_x - 520, base_y)
            sep_color.location = (base_x - 220, base_y)
            met_in = get_matching_socket(
                active.inputs, target_type="VALUE", name_fallback="Metallic"
            )
            rough_in = get_matching_socket(
                active.inputs, target_type="VALUE", name_fallback="Roughness"
            )
            if met_in:
                tree.links.new(sep_color.outputs["Red"], met_in)
            if rough_in:
                tree.links.new(sep_color.outputs["Green"], rough_in)

            alpha_in = get_matching_socket(active.inputs, name_fallback="Alpha")
            if alpha_in:
                alpha_tex = tree.nodes.new("ShaderNodeTexImage")
                alpha_tex.location = (base_x - 520, base_y - 250)
                tree.links.new(alpha_tex.outputs["Color"], alpha_in)
                resolve_group_overlap(tree, [img_tex, sep_color, alpha_tex])
                frame_nodes(
                    tree,
                    [img_tex, sep_color, alpha_tex],
                    "M (Packed Material) Map",
                    (0.3, 0.7, 0.5),
                )
            else:
                resolve_group_overlap(tree, [img_tex, sep_color])
                frame_nodes(
                    tree, [img_tex, sep_color], "M (Packed Material) Map", (0.3, 0.7, 0.5)
                )

    elif macro_name == "B Tint Mask":
        img_tex = tree.nodes.new("ShaderNodeTexImage")
        sep_color = tree.nodes.new("ShaderNodeSeparateColor")
        tree.links.new(img_tex.outputs["Color"], sep_color.inputs["Color"])

        if active:
            img_tex.location = (base_x - 520, base_y)
            sep_color.location = (base_x - 220, base_y)
            resolve_group_overlap(tree, [img_tex, sep_color])
            frame_nodes(tree, [img_tex, sep_color], "B (Base/Tint) Mask", (0.8, 0.2, 0.2))


def execute_smart_action(context, action_id):
    tree = context.space_data.edit_tree
    active = context.active_node
    if not active or not tree:
        return

    base_x, base_y = get_abs_location(active)

    if action_id == "fix_color_space":
        if getattr(active, "image", None):
            try:
                active.image.colorspace_settings.name = "Non-Color"
            except (AttributeError, TypeError):
                pass

    elif action_id == "fix_mix_fac":
        fresnel = tree.nodes.new("ShaderNodeFresnel")
        fresnel.location = (base_x - 220, base_y)
        tree.links.new(fresnel.outputs[0], active.inputs[0])
        resolve_overlap(tree, fresnel)

    elif action_id == "load_pbr":
        rough = tree.nodes.new("ShaderNodeTexImage")
        bump = tree.nodes.new("ShaderNodeBump")
        rough.location = (base_x, base_y - 260)
        bump.location = (base_x + 280, base_y - 260)
        resolve_group_overlap(tree, [rough, bump])

    elif action_id == "fix_glass":
        lp = tree.nodes.new("ShaderNodeLightPath")
        math_node = tree.nodes.new("ShaderNodeMath")
        math_node.operation = "MAXIMUM"
        transp = tree.nodes.new("ShaderNodeBsdfTransparent")
        mix = tree.nodes.new("ShaderNodeMixShader")

        mix.location = (base_x + 300, base_y)
        transp.location = (base_x, base_y - 260)
        lp.location = (base_x - 200, base_y + 240)
        math_node.location = (base_x, base_y + 240)

        tree.links.new(lp.outputs["Is Shadow Ray"], math_node.inputs[0])
        tree.links.new(lp.outputs["Is Reflection Ray"], math_node.inputs[1])
        tree.links.new(math_node.outputs[0], mix.inputs[0])
        tree.links.new(active.outputs[0], mix.inputs[1])
        tree.links.new(transp.outputs[0], mix.inputs[2])

        for out in active.outputs:
            for link in list(out.links):
                if link.to_node != mix:
                    tree.links.new(mix.outputs[0], link.to_socket)
        resolve_overlap(tree, mix)

    elif action_id in {"add_edge_wear", "add_procedural_dirt"}:
        geo = tree.nodes.new("ShaderNodeNewGeometry")
        ramp = tree.nodes.new("ShaderNodeValToRGB")
        mix = tree.nodes.new("ShaderNodeMix")
        mix.data_type = "RGBA"
        mix.blend_type = "MULTIPLY"

        geo.location = (base_x - 620, base_y)
        ramp.location = (base_x - 420, base_y)
        mix.location = (base_x - 210, base_y)

        source_out = (
            geo.outputs["Pointiness"]
            if action_id == "add_edge_wear"
            else geo.outputs["Position"]
        )
        tree.links.new(source_out, ramp.inputs["Fac"])

        color_inputs = [inp for inp in mix.inputs if inp.type == "RGBA" and not inp.hide]
        if len(color_inputs) >= 2:
            tree.links.new(ramp.outputs["Color"], color_inputs[1])
            target_in = get_matching_socket(active.inputs, name_fallback="Base Color")
            if target_in:
                if target_in.is_linked:
                    tree.links.new(target_in.links[0].from_socket, color_inputs[0])
                mix_out = get_matching_socket(mix.outputs, target_type="RGBA")
                if mix_out:
                    tree.links.new(mix_out, target_in)
            resolve_group_overlap(tree, [geo, ramp, mix])


def insert_node(context, node_id):
    tree = context.space_data.edit_tree
    active = context.active_node
    if not tree:
        return

    if active and active.bl_idname == "ShaderNodeBsdfPrincipled" and node_id == "ShaderNodeNormalMap":
        deploy_macro(context, "Normal Setup")
        return

    props = getattr(context.scene, "snp_props", None)
    if active and props and props.enable_habits:
        record_habit(active.bl_idname, node_id)

    new_node = tree.nodes.new(type=node_id)
    if active:
        ax, ay = get_abs_location(active)
        new_node.location = (ax, ay)
        conn_dir, out_sock, in_sock = _get_best_connection(active, new_node)

        if conn_dir == "FORWARD":
            new_node.location.x = ax + active.width + 50
            if out_sock.is_linked:
                target_socket = out_sock.links[0].to_socket
                target_node = out_sock.links[0].to_node
                req_x = new_node.location.x + new_node.width + 50
                if target_node.location.x < req_x:
                    shift_downstream_nodes(target_node, req_x - target_node.location.x)
                tree.links.new(out_sock, in_sock)
                out_new = get_matching_socket(
                    new_node.outputs, target_type=target_socket.type
                )
                if out_new and is_valid_connection(out_new, target_socket):
                    tree.links.new(out_new, target_socket)
            else:
                tree.links.new(out_sock, in_sock)

        elif conn_dir == "BACKWARD":
            new_node.location.x = ax - new_node.width - 50
            if in_sock.is_linked:
                target_socket = in_sock.links[0].from_socket
                target_node = target_socket.node
                req_x = new_node.location.x - target_node.width - 50
                if target_node.location.x > req_x:
                    shift_upstream_nodes(target_node, req_x - target_node.location.x)
                in_new = get_first_valid_socket(new_node.inputs)
                if in_new and is_valid_connection(target_socket, in_new):
                    tree.links.new(target_socket, in_new)
                tree.links.new(out_sock, in_sock)
            else:
                tree.links.new(out_sock, in_sock)

        resolve_overlap(tree, new_node)

    for node in tree.nodes:
        node.select = False
    new_node.select = True
    tree.nodes.active = new_node
