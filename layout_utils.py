"""Node layout, socket matching, world-space bounds, and overlap resolution utilities."""


def get_first_valid_socket(sockets):
    for sock in sockets:
        if not sock.hide and sock.enabled:
            return sock
    return None


def get_matching_socket(sockets, target_type=None, name_fallback=None):
    if target_type:
        for sock in sockets:
            if not sock.hide and sock.enabled and sock.type == target_type:
                return sock
    if name_fallback:
        needle = name_fallback.lower()
        for sock in sockets:
            if not sock.hide and sock.enabled and needle in sock.name.lower():
                return sock
    return get_first_valid_socket(sockets)


def is_valid_connection(out_sock, in_sock):
    if out_sock.type == "SHADER" and in_sock.type != "SHADER":
        return False
    if in_sock.type == "SHADER" and out_sock.type != "SHADER":
        return False
    return True


def get_abs_location(node):
    """Returns true node-editor coordinates by walking any parent Frame hierarchy."""
    x, y = node.location.x, node.location.y
    parent = getattr(node, "parent", None)
    while parent:
        x += parent.location.x
        y += parent.location.y
        parent = getattr(parent, "parent", None)
    return x, y


def get_node_size(node):
    width = node.width if getattr(node, "width", 0) > 10 else 160.0
    dims = getattr(node, "dimensions", None)
    if dims and dims.y > 10:
        height = dims.y
    else:
        height = 220.0 if node.type == "TEX_IMAGE" else 130.0
    return width, height


def shift_downstream_nodes(start_node, shift_x, visited=None):
    if visited is None:
        visited = set()
    if start_node in visited:
        return
    visited.add(start_node)
    start_node.location.x += shift_x
    for out in start_node.outputs:
        for link in out.links:
            shift_downstream_nodes(link.to_node, shift_x, visited)


def shift_upstream_nodes(start_node, shift_x, visited=None):
    if visited is None:
        visited = set()
    if start_node in visited:
        return
    visited.add(start_node)
    start_node.location.x += shift_x
    for in_sock in start_node.inputs:
        for link in in_sock.links:
            shift_upstream_nodes(link.from_node, shift_x, visited)


def resolve_overlap(tree, target_node, ignore_nodes=None, margin=28.0):
    """Nudges a single node downward tightly beneath any overlapping non-frame node."""
    ignore = set(ignore_nodes) if ignore_nodes else set()
    ignore.add(target_node)
    tw, th = get_node_size(target_node)

    for _ in range(20):
        tx1, ty1 = get_abs_location(target_node)
        tx2, ty2 = tx1 + tw + margin, ty1 - th - margin
        moved = False

        for node in tree.nodes:
            if node in ignore or node.type == "FRAME":
                continue
            ox1, oy1 = get_abs_location(node)
            ow, oh = get_node_size(node)
            ox2, oy2 = ox1 + ow + margin, oy1 - oh - margin

            if not (tx2 <= ox1 or tx1 >= ox2 or ty2 >= oy1 or ty1 <= oy2):
                target_node.location.y += oy2 - ty1
                moved = True
                break

        if not moved:
            break


def resolve_group_overlap(tree, group_nodes, margin=34.0):
    """Slides an entire newly spawned macro row downward together so it tucks cleanly under existing nodes."""
    if not group_nodes:
        return
    ignore = set(group_nodes)

    for _ in range(20):
        gx1 = min(get_abs_location(n)[0] for n in group_nodes)
        gy1 = max(get_abs_location(n)[1] for n in group_nodes)
        gx2 = max(get_abs_location(n)[0] + get_node_size(n)[0] for n in group_nodes) + margin
        gy2 = min(get_abs_location(n)[1] - get_node_size(n)[1] for n in group_nodes) - margin
        moved = False

        for node in tree.nodes:
            if node in ignore or node.type == "FRAME":
                continue
            ox1, oy1 = get_abs_location(node)
            ow, oh = get_node_size(node)
            ox2, oy2 = ox1 + ow + margin, oy1 - oh - margin

            if not (gx2 <= ox1 or gx1 >= ox2 or gy2 >= oy1 or gy1 <= oy2):
                dy = oy2 - gy1
                for gn in group_nodes:
                    gn.location.y += dy
                moved = True
                break

        if not moved:
            break


def frame_nodes(tree, nodes, label, color=(0.5, 0.5, 0.5)):
    frame = tree.nodes.new("NodeFrame")
    frame.label = label
    frame.use_custom_color = True
    frame.color = color
    for node in nodes:
        node.parent = frame
    return frame
