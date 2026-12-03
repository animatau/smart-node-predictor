"""Smart Node Predictor — Blender 4.0+ / 5.x Shader Editor Extension."""

import bpy

from .batch_import import (
    SNP_OT_BatchTextureImport,
    SNP_OT_SmartTextureImport,
    SNP_OT_ToggleMap,
)
from .habits import make_habits_timer
from .ui import (
    SNP_FavoriteItem,
    SNP_OT_AddAdvancedMap,
    SNP_OT_AddSearchedFavorite,
    SNP_OT_AddSelectedFavorite,
    SNP_OT_AutoHealDelete,
    SNP_OT_Hover,
    SNP_OT_RemoveFavorite,
    SNP_OT_TopbarClick,
    SNP_PT_Panel,
    SNP_Properties,
    SNP_UL_FavoritesList,
    draw_topbar_callback,
    global_state,
)

bl_info = {
    "name": "Smart Node Predictor",
    "author": "Animatau",
    "version": (1, 0, 0),
    "blender": (4, 0, 0),
    "location": "Node Editor > N-Panel > Smart Predictor",
    "description": "Context-aware shader node suggestions, macros, and batch PBR material setup.",
    "category": "Node",
}

CLASSES = (
    SNP_FavoriteItem,
    SNP_Properties,
    SNP_UL_FavoritesList,
    SNP_PT_Panel,
    SNP_OT_TopbarClick,
    SNP_OT_Hover,
    SNP_OT_AddSelectedFavorite,
    SNP_OT_AddSearchedFavorite,
    SNP_OT_RemoveFavorite,
    SNP_OT_AutoHealDelete,
    SNP_OT_AddAdvancedMap,
    SNP_OT_SmartTextureImport,
    SNP_OT_BatchTextureImport,
    SNP_OT_ToggleMap,
)

_habits_timer_cb = None


def register():
    global _habits_timer_cb

    for cls in CLASSES:
        bpy.utils.register_class(cls)
    bpy.types.Scene.snp_props = bpy.props.PointerProperty(type=SNP_Properties)

    global_state["handler_pixel"] = bpy.types.SpaceNodeEditor.draw_handler_add(
        draw_topbar_callback, (), "WINDOW", "POST_PIXEL"
    )

    _habits_timer_cb = make_habits_timer(global_state)
    if not bpy.app.timers.is_registered(_habits_timer_cb):
        bpy.app.timers.register(_habits_timer_cb)

    kc = bpy.context.window_manager.keyconfigs.addon
    if kc:
        km = kc.keymaps.get("Node Editor") or kc.keymaps.new(
            name="Node Editor", space_type="NODE_EDITOR"
        )
        global_state["keymaps"].extend(
            [
                (km, km.keymap_items.new("node.snp_topbar_click", type="LEFTMOUSE", value="PRESS")),
                (km, km.keymap_items.new("node.snp_hover", type="MOUSEMOVE", value="ANY")),
                (km, km.keymap_items.new("node.snp_autoheal_delete", type="DEL", value="PRESS")),
                (km, km.keymap_items.new("node.snp_autoheal_delete", type="X", value="PRESS")),
                (
                    km,
                    km.keymap_items.new(
                        "node.snp_smart_texture_import",
                        type="T",
                        value="PRESS",
                        ctrl=True,
                        alt=True,
                    ),
                ),
            ]
        )


def unregister():
    global _habits_timer_cb

    if _habits_timer_cb and bpy.app.timers.is_registered(_habits_timer_cb):
        bpy.app.timers.unregister(_habits_timer_cb)
    _habits_timer_cb = None

    if global_state.get("handler_pixel"):
        bpy.types.SpaceNodeEditor.draw_handler_remove(
            global_state["handler_pixel"], "WINDOW"
        )
        global_state["handler_pixel"] = None

    for km, kmi in global_state["keymaps"]:
        try:
            km.keymap_items.remove(kmi)
        except RuntimeError:
            pass
    global_state["keymaps"].clear()

    if hasattr(bpy.types.Scene, "snp_props"):
        del bpy.types.Scene.snp_props

    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)
