"""Usage habit persistence and context-aware shader node prediction."""

import json
import os
import bpy

DEFAULT_PREDICTIONS = {
    "ShaderNodeTexImage": ["ShaderNodeMapping", "ShaderNodeMath"],
    "ShaderNodeBsdfPrincipled": ["ShaderNodeTexImage", "ShaderNodeBump", "ShaderNodeMix"],
    "ShaderNodeMath": ["ShaderNodeMath", "ShaderNodeColorRamp", "ShaderNodeValToRGB"],
    "ShaderNodeVectorMath": ["ShaderNodeVectorMath", "ShaderNodeMapping"],
    "ShaderNodeMix": ["ShaderNodeMix", "ShaderNodeTexImage", "ShaderNodeMath"],
    "ShaderNodeColorRamp": ["ShaderNodeMath", "ShaderNodeMix", "ShaderNodeTexImage"],
    "ShaderNodeVolumeInfo": ["ShaderNodeMath", "ShaderNodeColorRamp", "ShaderNodeBsdfPrincipled"],
}

DEFAULT_FAVORITES = (
    "ShaderNodeMath",
    "ShaderNodeColorRamp",
    "ShaderNodeMix",
)


def get_habits_file():
    data_dir = bpy.utils.user_resource("DATAFILES", create=True)
    return os.path.join(data_dir, "snp_habits.json")


def load_habits():
    filepath = get_habits_file()
    if os.path.exists(filepath):
        try:
            with open(filepath, "r", encoding="utf-8") as handle:
                data = json.load(handle)
                if isinstance(data, dict):
                    return data
        except (OSError, json.JSONDecodeError):
            pass
    return {}


def save_habits(habits):
    try:
        with open(get_habits_file(), "w", encoding="utf-8") as handle:
            json.dump(habits, handle, indent=2)
    except OSError:
        pass


def record_habit(from_id, to_id):
    habits = load_habits()
    pair_map = habits.setdefault(from_id, {})
    pair_map[to_id] = pair_map.get(to_id, 0) + 1
    save_habits(habits)


def get_smart_predictions(active_id):
    habits = load_habits()
    base_preds = DEFAULT_PREDICTIONS.get(active_id, [])

    if active_id not in habits:
        return list(base_preds)

    sorted_habits = sorted(
        habits[active_id].items(),
        key=lambda item: item[1],
        reverse=True,
    )
    learned_preds = [item[0] for item in sorted_habits]

    combined = []
    for node_id in learned_preds + base_preds:
        if node_id not in combined:
            combined.append(node_id)
    return combined


def make_habits_timer(state):
    """Returns a Blender timer callback that initializes favorites and tracks node connections."""

    def update_habits_timer():
        scene = getattr(bpy.context, "scene", None)
        props = getattr(scene, "snp_props", None)

        if props and not props.has_initialized_favorites:
            props.has_initialized_favorites = True
            if len(props.favorites) == 0:
                for idname in DEFAULT_FAVORITES:
                    item = props.favorites.add()
                    item.idname = idname
                    item.name = idname.replace("ShaderNode", "")

        if not props or not props.enable_habits:
            return 2.0

        known_links = state.setdefault("known_links", set())
        for mat in bpy.data.materials:
            if not mat.node_tree:
                continue
            for link in mat.node_tree.links:
                link_id = f"{mat.name}_{link.from_node.name}_{link.to_node.name}"
                if link_id not in known_links:
                    if state.get("habits_initialized"):
                        record_habit(link.from_node.bl_idname, link.to_node.bl_idname)
                        record_habit(link.to_node.bl_idname, link.from_node.bl_idname)
                        for window in bpy.context.window_manager.windows:
                            for area in window.screen.areas:
                                if area.type == "NODE_EDITOR":
                                    area.tag_redraw()
                    known_links.add(link_id)

        state["habits_initialized"] = True
        return 2.0

    return update_habits_timer
