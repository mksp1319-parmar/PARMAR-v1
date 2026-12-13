"""Decode and validate glTF vertex skinning data without Blender."""
from __future__ import annotations

import math
import struct

_COMPONENTS = {
    5121: ("B", 1, False), 5123: ("H", 2, False),
    5125: ("I", 4, False), 5126: ("f", 4, True),
}
_WIDTHS = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4}


def _accessor_values(doc, binary, index):
    accessors = doc.get("accessors", [])
    views = doc.get("bufferViews", [])
    if not isinstance(index, int) or index < 0 or index >= len(accessors):
        raise ValueError(f"accessor index {index!r} is out of range")
    acc = accessors[index]
    if acc.get("sparse"):
        raise ValueError("sparse accessors are not supported by the skinning gate")
    view_index = acc.get("bufferView")
    if not isinstance(view_index, int) or not 0 <= view_index < len(views):
        raise ValueError(f"accessor {index} has no valid bufferView")
    view = views[view_index]
    component = acc.get("componentType")
    if component not in _COMPONENTS:
        raise ValueError(f"accessor {index} has unsupported componentType {component}")
    fmt, component_size, is_float = _COMPONENTS[component]
    width = _WIDTHS.get(acc.get("type"))
    count = acc.get("count")
    if not isinstance(width, int) or not isinstance(count, int) or count < 1:
        raise ValueError(f"accessor {index} has invalid type/count")
    element_size = width * component_size
    stride = view.get("byteStride", element_size)
    if not isinstance(stride, int) or stride < element_size or stride % component_size:
        raise ValueError(f"accessor {index} has invalid byteStride")
    start = view.get("byteOffset", 0) + acc.get("byteOffset", 0)
    view_start = view.get("byteOffset", 0)
    view_end = view_start + view.get("byteLength", 0)
    final_end = start + (count - 1) * stride + element_size
    if start < view_start or final_end > view_end or final_end > len(binary):
        raise ValueError(f"accessor {index} reads outside its bufferView/binary chunk")
    unpack = struct.Struct("<" + fmt * width).unpack_from
    rows = [unpack(binary, start + row * stride) for row in range(count)]
    if acc.get("normalized") and not is_float:
        maximum = {5121: 255.0, 5123: 65535.0, 5125: 4294967295.0}[component]
        rows = [tuple(value / maximum for value in row) for row in rows]
    return acc, component, rows


def validate_skinning(doc, binary, epsilon=1e-6, sum_tolerance=0.05):
    """Return auditable skinning statistics and issues for all skinned primitives."""
    nodes = doc.get("nodes", [])
    skins = doc.get("skins", [])
    meshes = doc.get("meshes", [])
    mesh_users = {}
    for node_index, node in enumerate(nodes):
        if "mesh" in node and "skin" in node:
            mesh_users.setdefault(node["mesh"], []).append((node_index, node["skin"]))
    issues, reports = [], []
    if not binary:
        return {"status": "UNAVAILABLE", "issues": ["GLB has no binary chunk for vertex data"], "primitives": []}
    for mesh_index, mesh in enumerate(meshes):
        users = mesh_users.get(mesh_index, [])
        if not users and len(skins) == 1:
            users = [(None, 0)]
        if not users:
            issues.append(f"mesh[{mesh_index}] is not attached to a node with a skin")
            continue
        for primitive_index, primitive in enumerate(mesh.get("primitives", [])):
            attrs = primitive.get("attributes", {})
            try:
                if not all(key in attrs for key in ("POSITION", "JOINTS_0", "WEIGHTS_0")):
                    raise ValueError("POSITION, JOINTS_0 and WEIGHTS_0 are required")
                pos_acc, _, positions = _accessor_values(doc, binary, attrs["POSITION"])
                joint_acc, joint_type, joint_rows = _accessor_values(doc, binary, attrs["JOINTS_0"])
                weight_acc, weight_type, weight_rows = _accessor_values(doc, binary, attrs["WEIGHTS_0"])
                if pos_acc.get("type") != "VEC3" or pos_acc.get("componentType") != 5126:
                    raise ValueError("POSITION must be VEC3 float")
                if joint_acc.get("type") != "VEC4" or joint_type not in (5121, 5123):
                    raise ValueError("JOINTS_0 must be VEC4 unsigned byte/short")
                if weight_acc.get("type") != "VEC4" or not (
                    weight_type == 5126 or (weight_type in (5121, 5123) and weight_acc.get("normalized"))
                ):
                    raise ValueError("WEIGHTS_0 must be VEC4 float or normalized unsigned byte/short")
                count = len(positions)
                if len(joint_rows) != count or len(weight_rows) != count:
                    raise ValueError("POSITION/JOINTS_0/WEIGHTS_0 vertex counts differ")
                if any(not math.isfinite(float(component)) for position in positions for component in position):
                    raise ValueError("POSITION contains non-finite coordinates")
                for node_index, skin_index in users:
                    if not isinstance(skin_index, int) or not 0 <= skin_index < len(skins):
                        raise ValueError(f"node {node_index} references invalid skin {skin_index!r}")
                    skin = skins[skin_index]
                    joint_nodes = skin.get("joints", [])
                    joint_names = []
                    for node_ref in joint_nodes:
                        if not isinstance(node_ref, int) or not 0 <= node_ref < len(nodes):
                            raise ValueError(f"skin[{skin_index}] contains invalid joint node index")
                        joint_names.append(nodes[node_ref].get("name", ""))
                    from riven_pipeline.photorealism.validate_candidate import BODY_REGIONS
                    region_vertices = {}
                    zero_weight_vertices = 0
                    min_sum, max_sum = float("inf"), 0.0
                    for vertex_index, (joints, weights) in enumerate(zip(joint_rows, weight_rows)):
                        if any(not math.isfinite(float(weight)) or weight < 0 or weight > 1.00001 for weight in weights):
                            raise ValueError(f"vertex {vertex_index} has non-finite/out-of-range weights")
                        total = sum(float(weight) for weight in weights)
                        min_sum, max_sum = min(min_sum, total), max(max_sum, total)
                        if total <= epsilon:
                            zero_weight_vertices += 1
                            continue
                        if abs(total - 1.0) > sum_tolerance:
                            raise ValueError(f"vertex {vertex_index} weights sum to {total:.5f}, expected ~1")
                        for joint_slot, weight in zip(joints, weights):
                            if not isinstance(joint_slot, int) or joint_slot < 0 or joint_slot >= len(joint_names):
                                raise ValueError(f"vertex {vertex_index} references invalid skin joint slot {joint_slot}")
                            if weight <= epsilon:
                                continue
                            name = joint_names[joint_slot].casefold()
                            normalized_name = "".join(ch for ch in name if ch.isalnum())
                            for region, aliases in BODY_REGIONS.items():
                                if any(alias in normalized_name for alias in aliases):
                                    region_vertices.setdefault(region, set()).add(vertex_index)
                    named_regions = {
                        region for region, aliases in BODY_REGIONS.items()
                        if any(
                            any(alias in "".join(ch for ch in name.casefold() if ch.isalnum()) for alias in aliases)
                            for name in joint_names
                        )
                    }
                    unweighted_regions = sorted(named_regions - set(region_vertices))
                    if unweighted_regions:
                        raise ValueError("named body joints have no weighted vertices: " + ", ".join(unweighted_regions))
                    if zero_weight_vertices:
                        raise ValueError(f"{zero_weight_vertices} vertices have no effective skin weights")
                    reports.append({
                        "mesh_index": mesh_index, "primitive_index": primitive_index,
                        "node_index": node_index, "skin_index": skin_index,
                        "vertex_count": count, "zero_weight_vertex_count": zero_weight_vertices,
                        "named_regions": sorted(named_regions),
                        "weight_sum_min": min_sum, "weight_sum_max": max_sum,
                        "weighted_vertex_count_by_region": {
                            region: len(indices) for region, indices in sorted(region_vertices.items())
                        },
                    })
            except (ValueError, IndexError, KeyError, TypeError, struct.error) as exc:
                issues.append(f"mesh[{mesh_index}].primitive[{primitive_index}]: {exc}")
    named_by_skin = {}
    weighted_by_skin = {}
    for report in reports:
        skin_index = report["skin_index"]
        named_by_skin.setdefault(skin_index, set()).update(report["named_regions"])
        weighted = {
            region for region, vertex_count in report["weighted_vertex_count_by_region"].items()
            if vertex_count > 0
        }
        weighted_by_skin.setdefault(skin_index, set()).update(weighted)
    for skin_index, named_regions in named_by_skin.items():
        missing_weighted = sorted(named_regions - weighted_by_skin.get(skin_index, set()))
        if missing_weighted:
            issues.append(
                f"skin[{skin_index}] has named body joints without vertex-weight coverage: "
                + ", ".join(missing_weighted)
            )
    return {"status": "FAIL" if issues else ("PASS" if reports else "UNAVAILABLE"),
            "issues": issues, "primitives": reports}
