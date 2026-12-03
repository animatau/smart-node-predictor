"""Properties, N-Panel UI, GPU floating topbar, and interactive operators."""

import math
import bpy
import blf
import gpu
from gpu_extras.batch import batch_for_shader

from .batch_import import get_map_mute_state
from .habits import get_smart_predictions
from .layout_utils import get_matching_socket
from .macros import (
    MACROS,
    create_smart_capsule,
    create_smart_frame,
    deploy_macro,
    execute_smart_action,
    insert_node,
    run_analysis,
    smart_organize_nodes,
)

# Shared runtime state for the GPU topbar
global_state = {
    "handler_pixel": None,
    "island_buttons": [],
    "hovered_btn": None,
    "keymaps": [],
    "analysis_cache": {
        "node_name": "",
        "linter": [],
        "fetch": [],
        "context": [],
        "time": 0.0,
    },
}


def _get_shader_node_items(self, context):
    excluded = {
        "ShaderNode",
        "ShaderNodeCustomGroup",
        "ShaderNodeTree",
        "ShaderNodeCategory",
        "ShaderNodeGroup",
    }
    items = []
    for type_name in dir(bpy.types):
        if type_name.startswith("ShaderNode") and type_name not in excluded:
            label = type_name.replace("ShaderNode", "").replace("Bsdf", " BSDF")
            if label:
                items.append((type_name, label, ""))
    return sorted(items, key=lambda item: item[1])


def _get_active_object_materials(self, context):
    obj = context.active_object
    items = []
    if obj and getattr(obj, "data", None) and hasattr(obj.data, "materials"):
        for mat in obj.data.materials:
            if mat:
                items.append((mat.name, mat.name, ""))
    if not items:
        items.append(("NONE", "No Materials Found", ""))
    return items


def _redraw_node_editors(self, context):
    for window in context.window_manager.windows:
        for area in window.screen.areas:
            if area.type == "NODE_EDITOR":
                area.tag_redraw()


class SNP_FavoriteItem(bpy.types.PropertyGroup):
    name: bpy.props.StringProperty()
    idname: bpy.props.StringProperty()


class SNP_Properties(bpy.types.PropertyGroup):
    show_floating_bar: bpy.props.BoolProperty(
        name="Show Floating Bar",
        default=True,
        description="Toggle the floating suggestion bar at the top of the Shader Editor",
        update=_redraw_node_editors,
    )
    enable_habits: bpy.props.BoolProperty(
        name="Learn My Habits",
        default=True,
        description="Adapts suggestions over time by tracking which nodes you connect frequently",
    )
    enable_autoheal: bpy.props.BoolProperty(
        name="Auto-Heal Delete",
        default=True,
        description="Reconnects neighboring nodes automatically when deleting a node with X or Del",
    )
    cleanup_unlinked_nodes: bpy.props.BoolProperty(
        name="Clean Unlinked Nodes",
        default=True,
        description="Automatically delete unlinked textures and nodes after building a material",
    )
    cleanup_empty_frames: bpy.props.BoolProperty(
        name="Clean Empty Frames",
        default=True,
        description="Automatically delete empty frames left behind after cleanup",
    )
    has_initialized_favorites: bpy.props.BoolProperty(default=False)

    favorites: bpy.props.CollectionProperty(type=SNP_FavoriteItem)
    active_favorite_index: bpy.props.IntProperty()
    search_node: bpy.props.EnumProperty(name="Node", items=_get_shader_node_items)
    active_debug_material: bpy.props.EnumProperty(
        name="Material", items=_get_active_object_materials
    )


class SNP_UL_FavoritesList(bpy.types.UIList):
    def draw_item(self, context, layout, data, item, icon, active_data, active_propname):
        layout.label(text=item.name, icon="NODE")


def _draw_toggle(layout, context, text, scope, map_type):
    muted = get_map_mute_state(context, scope, map_type)
    op = layout.operator(
        "node.snp_toggle_map",
        text=text,
        icon="HIDE_ON" if muted else "HIDE_OFF",
        emboss=False,
    )
    op.map_type = map_type
    op.scope = scope


class SNP_PT_Panel(bpy.types.Panel):
    bl_label = "Smart Node Predictor"
    bl_category = "Smart Predictor"
    bl_space_type = "NODE_EDITOR"
    bl_region_type = "UI"

    def draw(self, context):
        layout = self.layout
        props = getattr(context.scene, "snp_props", None)
        if not props:
            return

        box = layout.box()
        box.label(text="Predictor Settings", icon="PREFERENCES")
        col = box.column(align=True)
        col.prop(props, "show_floating_bar", text="Show Floating Bar")
        col.prop(props, "enable_habits", text="Learn My Habits")

        box = layout.box()
        box.label(text="Favorites", icon="SOLO_ON")
        row = box.row()
        row.template_list(
            "SNP_UL_FavoritesList",
            "",
            props,
            "favorites",
            props,
            "active_favorite_index",
            rows=4,
        )
        col = row.column(align=True)
        col.operator("node.snp_remove_favorite", icon="REMOVE", text="")

        col = box.column(align=True)
        col.operator(
            "node.snp_add_selected_favorite",
            icon="RESTRICT_SELECT_OFF",
            text="Add Selected Node",
        )
        box.separator(factor=0.5)
        row = box.row(align=True)
        row.prop(props, "search_node", text="")
        row.operator("node.snp_add_searched_favorite", icon="ADD", text="Add")

        box = layout.box()
        box.label(text="Advanced Maps (Anime/PBR)", icon="TEXTURE")
        row = box.row()
        op = row.operator("node.snp_add_advanced_map", text="Add 'M' Map (Packed)")
        op.map_type = "M"
        row.label(text="R:Metal, G:Rough", icon="INFO")

        row = box.row()
        op = row.operator("node.snp_add_advanced_map", text="Add 'B' Map (Tint Mask)")
        op.map_type = "B"
        row.label(text="R:Skin/Tint Mask", icon="INFO")

        box = layout.box()
        box.label(text="Batch Processing", icon="FILE_FOLDER")
        row = box.row()
        row.scale_y = 1.4
        row.operator(
            "node.snp_batch_texture_import",
            text="Batch Auto-Material (Folder)",
            icon="IMPORT",
        )

        box = layout.box()
        box.label(text="Workflow Settings", icon="TOOL_SETTINGS")
        col = box.column(align=True)
        col.prop(props, "enable_autoheal", text="Auto-Heal Delete (X/DEL)")
        col.prop(props, "cleanup_unlinked_nodes", text="Auto-Clean Floating Nodes")
        col.prop(props, "cleanup_empty_frames", text="Auto-Clean Empty Frames")

        box = layout.box()
        box.label(text="Material Debugger", icon="VIEWZOOM")
        col = box.column(align=True)
        col.label(text="Global Toggles (All Materials):")
        row = col.row(align=True)
        _draw_toggle(row, context, "Color", "GLOBAL", "COLOR")
        _draw_toggle(row, context, "AO", "GLOBAL", "AO")
        _draw_toggle(row, context, "Normal", "GLOBAL", "NORMAL")
        _draw_toggle(row, context, "Alpha", "GLOBAL", "ALPHA")

        row = col.row(align=True)
        _draw_toggle(row, context, "Metallic", "GLOBAL", "METALLIC")
        _draw_toggle(row, context, "Roughness", "GLOBAL", "ROUGHNESS")

        box.separator()
        col = box.column(align=True)
        col.label(text="Local Toggles (Selected Material):")
        col.prop(props, "active_debug_material", text="")

        if props.active_debug_material != "NONE":
            row = col.row(align=True)
            _draw_toggle(row, context, "Color", "LOCAL", "COLOR")
            _draw_toggle(row, context, "AO", "LOCAL", "AO")
            _draw_toggle(row, context, "Normal", "LOCAL", "NORMAL")
            _draw_toggle(row, context, "Alpha", "LOCAL", "ALPHA")

            row = col.row(align=True)
            _draw_toggle(row, context, "Metallic", "LOCAL", "METALLIC")
            _draw_toggle(row, context, "Roughness", "LOCAL", "ROUGHNESS")
            _draw_toggle(row, context, "M/B Maps", "LOCAL", "ADVANCED")


# --- GPU FLOATING TOPBAR DRAWING ---


def _draw_circle(x, y, radius, color):
    segments = 24
    vertices = [
        (
            x + math.cos(i * 2.0 * math.pi / segments) * radius,
            y + math.sin(i * 2.0 * math.pi / segments) * radius,
        )
        for i in range(segments)
    ]
    indices = [(0, i, i + 1) for i in range(1, segments - 1)]
    shader = gpu.shader.from_builtin("UNIFORM_COLOR")
    batch = batch_for_shader(shader, "TRIS", {"pos": vertices}, indices=indices)
    shader.bind()
    shader.uniform_float("color", color)
    gpu.state.blend_set("ALPHA")
    batch.draw(shader)
    gpu.state.blend_set("NONE")


def _draw_rect(x, y, w, h, color):
    hw, hh = w / 2.0, h / 2.0
    vertices = [(x - hw, y - hh), (x + hw, y - hh), (x - hw, y + hh), (x + hw, y + hh)]
    shader = gpu.shader.from_builtin("UNIFORM_COLOR")
    batch = batch_for_shader(
        shader, "TRIS", {"pos": vertices}, indices=[(0, 1, 2), (1, 3, 2)]
    )
    shader.bind()
    shader.uniform_float("color", color)
    gpu.state.blend_set("ALPHA")
    batch.draw(shader)
    gpu.state.blend_set("NONE")


def _draw_rounded_rect(x, y, w, h, radius, color):
    hw, hh = w / 2.0 - radius, h / 2.0 - radius
    if hw < 0 or hh < 0:
        return
    for cx, cy in ((x - hw, y - hh), (x + hw, y - hh), (x - hw, y + hh), (x + hw, y + hh)):
        _draw_circle(cx, cy, radius, color)
    _draw_rect(x, y, w, h - radius * 2, color)
    _draw_rect(x, y, w - radius * 2, h, color)


def draw_topbar_callback():
    context = bpy.context
    if not getattr(context, "area", None) or context.area.type != "NODE_EDITOR":
        return

    props = getattr(context.scene, "snp_props", None)
    if props and not props.show_floating_bar:
        global_state["island_buttons"] = []
        return

    region = context.region
    active_node = getattr(context, "active_node", None)
    selected_nodes = getattr(context, "selected_nodes", [])
    is_multi_select = len(selected_nodes) > 1

    island_y = region.height - 40
    island_h, btn_h, gap, pad_x, divider_w, font_size = 60, 26, 8, 16, 20, 13
    groups = []

    if is_multi_select:
        vis_btns = [
            {"id": "Auto Organize", "name": "Auto Organize"},
            {"id": "Smart Frame", "name": "Smart Frame"},
            {"id": "Smart Capsule", "name": "Smart Capsule"},
        ]
        groups.append({"label": "Visual Grouping", "buttons": vis_btns, "type": "VISUAL"})
    else:
        tree = context.space_data.edit_tree
        linter, fetch, ctx = (
            run_analysis(tree, active_node, global_state)
            if (active_node and tree)
            else ([], [], [])
        )

        if linter:
            groups.append({"label": "Linter (Fixes)", "buttons": linter, "type": "LINTER"})
        elif fetch:
            groups.append({"label": "Smart Fetch", "buttons": fetch, "type": "FETCH"})
        elif ctx:
            groups.append({"label": "Context Actions", "buttons": ctx, "type": "CONTEXT"})
        else:
            preds_raw = get_smart_predictions(active_node.bl_idname) if active_node else []
            fav_list = [f.idname for f in props.favorites] if props else []
            preds_clean = [p for p in preds_raw if p not in fav_list][:3]

            has_output = any("Output" in n.bl_idname for n in tree.nodes) if tree else False
            if has_output:
                preds_clean = [p for p in preds_clean if "Output" not in p]

            has_macros = active_node and any(
                k in active_node.bl_idname for k in ("Bsdf", "Emission", "Output")
            )

            if preds_clean:
                sug_btns = [
                    {"id": p, "name": p.replace("ShaderNode", "").replace("Bsdf", "")}
                    for p in preds_clean
                ]
                groups.append({"label": "Suggestions", "buttons": sug_btns, "type": "SUGGEST"})

            if has_macros:
                mac_btns = [{"id": m, "name": m} for m in MACROS]
                groups.append({"label": "Quick Setups", "buttons": mac_btns, "type": "MACRO"})

            if props and len(props.favorites) > 0:
                fav_btns = [{"id": f.idname, "name": f.name} for f in props.favorites]
                groups.append({"label": "Favorites", "buttons": fav_btns, "type": "FAV"})

    if not groups:
        global_state["island_buttons"] = []
        return

    blf.size(0, font_size)
    for g in groups:
        for b in g["buttons"]:
            tw, _ = blf.dimensions(0, b["name"])
            b["tw"] = tw
            b["w"] = tw + 28
        g["w"] = sum(b["w"] for b in g["buttons"]) + (len(g["buttons"]) - 1) * gap

    total_w = pad_x * 2 + sum(g["w"] for g in groups) + (len(groups) - 1) * divider_w
    start_x = (region.width / 2.0) - (total_w / 2.0)

    _draw_rounded_rect(
        region.width / 2.0, island_y, total_w, island_h, island_h / 2.0, (0.09, 0.09, 0.1, 0.95)
    )
    _draw_rounded_rect(
        region.width / 2.0,
        island_y,
        total_w - 2,
        island_h - 2,
        (island_h - 2) / 2.0,
        (0.12, 0.12, 0.13, 1.0),
    )

    color_map = {
        "LINTER": ((0.7, 0.2, 0.1, 1.0), (0.8, 0.3, 0.2, 1.0)),
        "FETCH": ((0.1, 0.5, 0.3, 1.0), (0.2, 0.6, 0.4, 1.0)),
        "CONTEXT": ((0.6, 0.1, 0.4, 1.0), (0.7, 0.2, 0.5, 1.0)),
        "SUGGEST": ((0.0, 0.35, 0.85, 1.0), (0.1, 0.45, 0.95, 1.0)),
        "MACRO": ((0.4, 0.1, 0.6, 1.0), (0.5, 0.2, 0.7, 1.0)),
        "VISUAL": ((0.8, 0.5, 0.1, 1.0), (0.9, 0.6, 0.2, 1.0)),
        "FAV": ((0.2, 0.2, 0.22, 1.0), (0.25, 0.25, 0.27, 1.0)),
    }

    cx = start_x + pad_x
    clickable_rects = []

    for g in groups:
        blf.size(0, 11)
        blf.color(0, 0.6, 0.6, 0.65, 1.0)
        lw, _ = blf.dimensions(0, g["label"])
        blf.position(0, cx + g["w"] / 2.0 - lw / 2.0, island_y + 14, 0)
        blf.draw(0, g["label"])

        blf.size(0, font_size)
        for b in g["buttons"]:
            bw, bx, by = b["w"], cx + b["w"] / 2.0, island_y - 7
            is_hovered = global_state.get("hovered_btn") == b["id"]
            color_outer, color_inner = color_map.get(g["type"], color_map["FAV"])

            if is_hovered:
                color_outer = (1.0, 0.8, 0.1, 1.0)
                color_inner = (
                    min(1.0, color_inner[0] * 1.3),
                    min(1.0, color_inner[1] * 1.3),
                    min(1.0, color_inner[2] * 1.3),
                    1.0,
                )
                blf.color(0, 1.0, 1.0, 1.0, 1.0)
            else:
                blf.color(0, 0.78, 0.78, 0.78, 1.0)

            _draw_rounded_rect(bx, by, bw, btn_h, btn_h / 2.0, color_outer)
            _draw_rounded_rect(bx, by, bw - 2, btn_h - 2, (btn_h - 2) / 2.0, color_inner)

            blf.position(0, bx - b["tw"] / 2.0, by - 4, 0)
            blf.draw(0, b["name"])
            clickable_rects.append(
                {"x": bx, "y": by, "w": bw, "h": btn_h, "id": b["id"], "type": g["type"]}
            )
            cx += bw + gap

        if g != groups[-1]:
            div_x = cx - gap + divider_w / 2.0
            _draw_rect(div_x, island_y, 1, island_h - 16, (0.3, 0.3, 0.3, 0.4))
            cx += divider_w - gap

    global_state["island_buttons"] = clickable_rects


# --- OPERATORS ---


class SNP_OT_TopbarClick(bpy.types.Operator):
    bl_idname = "node.snp_topbar_click"
    bl_label = "Smart Predictor Click"
    bl_options = {"REGISTER", "UNDO"}

    def invoke(self, context, event):
        props = getattr(context.scene, "snp_props", None)
        if props and not props.show_floating_bar:
            return {"PASS_THROUGH"}

        mx, my = event.mouse_region_x, event.mouse_region_y
        for btn in global_state.get("island_buttons", []):
            if abs(mx - btn["x"]) < btn["w"] / 2.0 and abs(my - btn["y"]) < btn["h"] / 2.0:
                if btn["type"] in {"FAV", "SUGGEST"}:
                    insert_node(context, btn["id"])
                elif btn["type"] == "MACRO":
                    deploy_macro(context, btn["id"])
                elif btn["type"] in {"LINTER", "CONTEXT", "FETCH"}:
                    execute_smart_action(context, btn["id"])
                elif btn["type"] == "VISUAL":
                    if btn["id"] == "Smart Frame":
                        create_smart_frame(context)
                    elif btn["id"] == "Smart Capsule":
                        create_smart_capsule(context)
                    elif btn["id"] == "Auto Organize":
                        smart_organize_nodes(context)
                else:
                    insert_node(context, btn["id"])

                # Push a single clean Undo step so the whole macro/action reverts in one Ctrl+Z
                try:
                    bpy.ops.ed.undo_push(message=f"Smart Predictor: {btn['id']}")
                except RuntimeError:
                    pass

                if context.area:
                    context.area.tag_redraw()
                return {"FINISHED"}
        return {"PASS_THROUGH"}


class SNP_OT_Hover(bpy.types.Operator):
    bl_idname = "node.snp_hover"
    bl_label = "Smart Predictor Hover"

    def invoke(self, context, event):
        props = getattr(context.scene, "snp_props", None)
        if props and not props.show_floating_bar:
            return {"PASS_THROUGH"}

        mx, my = event.mouse_region_x, event.mouse_region_y
        hovered_id = None
        for btn in global_state.get("island_buttons", []):
            if abs(mx - btn["x"]) < btn["w"] / 2.0 and abs(my - btn["y"]) < btn["h"] / 2.0:
                hovered_id = btn["id"]
                break

        if global_state.get("hovered_btn") != hovered_id:
            global_state["hovered_btn"] = hovered_id
            if context.area:
                context.area.tag_redraw()
        return {"PASS_THROUGH"}


class SNP_OT_AddSelectedFavorite(bpy.types.Operator):
    bl_idname = "node.snp_add_selected_favorite"
    bl_label = "Add Selected to Favorites"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        props = getattr(context.scene, "snp_props", None)
        node = getattr(context, "active_node", None)
        if not props or not node:
            return {"CANCELLED"}
        if any(f.idname == node.bl_idname for f in props.favorites):
            return {"FINISHED"}
        item = props.favorites.add()
        item.idname = node.bl_idname
        item.name = node.bl_idname.replace("ShaderNode", "").replace("Bsdf", "")
        return {"FINISHED"}


class SNP_OT_AddSearchedFavorite(bpy.types.Operator):
    bl_idname = "node.snp_add_searched_favorite"
    bl_label = "Add Searched to Favorites"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        props = getattr(context.scene, "snp_props", None)
        if not props or not props.search_node:
            return {"CANCELLED"}
        if any(f.idname == props.search_node for f in props.favorites):
            return {"FINISHED"}
        item = props.favorites.add()
        item.idname = props.search_node
        item.name = props.search_node.replace("ShaderNode", "").replace("Bsdf", "")
        return {"FINISHED"}


class SNP_OT_RemoveFavorite(bpy.types.Operator):
    bl_idname = "node.snp_remove_favorite"
    bl_label = "Remove Favorite"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        props = getattr(context.scene, "snp_props", None)
        if not props or len(props.favorites) == 0:
            return {"CANCELLED"}
        idx = props.active_favorite_index
        if 0 <= idx < len(props.favorites):
            props.favorites.remove(idx)
            if idx >= len(props.favorites):
                props.active_favorite_index = max(0, len(props.favorites) - 1)
        return {"FINISHED"}


class SNP_OT_AutoHealDelete(bpy.types.Operator):
    bl_idname = "node.snp_autoheal_delete"
    bl_label = "Auto Heal Delete"
    bl_options = {"UNDO", "INTERNAL"}

    def execute(self, context):
        props = getattr(context.scene, "snp_props", None)
        if props and props.enable_autoheal:
            tree = context.space_data.edit_tree
            if tree:
                for node in list(context.selected_nodes):
                    in_sock = get_matching_socket(node.inputs)
                    out_sock = get_matching_socket(node.outputs)
                    if in_sock and out_sock and in_sock.is_linked and out_sock.is_linked:
                        from_sock = in_sock.links[0].from_socket
                        to_sockets = [link.to_socket for link in out_sock.links]
                        tree.nodes.remove(node)
                        for target in to_sockets:
                            tree.links.new(from_sock, target)
                    else:
                        tree.nodes.remove(node)
        else:
            bpy.ops.node.delete()
        return {"FINISHED"}


class SNP_OT_AddAdvancedMap(bpy.types.Operator):
    bl_idname = "node.snp_add_advanced_map"
    bl_label = "Add Advanced Map"
    bl_description = "Adds a specialized texture setup (M or B maps)"
    bl_options = {"REGISTER", "UNDO"}

    map_type: bpy.props.StringProperty()

    def execute(self, context):
        if self.map_type == "M":
            deploy_macro(context, "M Packed Map")
        elif self.map_type == "B":
            deploy_macro(context, "B Tint Mask")
        return {"FINISHED"}
