"""Mesh-agnostic helpers for activating canonical facial visemes.

Kept free of Blender imports so the ownership and neutral-reset behavior can
be regression-tested in ordinary Python environments.
"""

CANONICAL_VISEMES = (
    "viseme_CH",
    "viseme_DD",
    "viseme_E",
    "viseme_FF",
    "viseme_I",
    "viseme_O",
    "viseme_PP",
    "viseme_RR",
    "viseme_SS",
    "viseme_TH",
    "viseme_U",
    "viseme_aa",
    "viseme_kk",
    "viseme_nn",
)


def _key_blocks(mesh_object):
    shape_keys = getattr(getattr(mesh_object, "data", None), "shape_keys", None)
    return getattr(shape_keys, "key_blocks", None)


def collect_viseme_meshes(mesh_objects, viseme_names=CANONICAL_VISEMES):
    """Return each canonical viseme mapped to every mesh that owns its key."""
    owners = {name: [] for name in viseme_names}
    for mesh_object in mesh_objects:
        key_blocks = _key_blocks(mesh_object)
        if key_blocks is None:
            continue
        names = {getattr(key, "name", None) for key in key_blocks}
        for name in viseme_names:
            if name in names:
                owners[name].append(mesh_object)
    return owners


def missing_visemes(owners):
    """Return canonical viseme names that have no owning mesh."""
    return [name for name, meshes in owners.items() if not meshes]


def reset_visemes(mesh_objects, viseme_names=CANONICAL_VISEMES):
    """Set every canonical viseme key to neutral on every mesh that has it."""
    canonical = set(viseme_names)
    for mesh_object in mesh_objects:
        key_blocks = _key_blocks(mesh_object)
        if key_blocks is None:
            continue
        for key in key_blocks:
            if getattr(key, "name", None) in canonical:
                key.value = 0.0


def activate_viseme(mesh_objects, viseme, viseme_names=CANONICAL_VISEMES):
    """Neutralize all canonical keys, then activate the requested key on all owners.

    Returns the names of all mesh objects receiving the active viseme.
    Raises ValueError with an actionable message if the viseme is absent.
    """
    if viseme not in viseme_names:
        raise ValueError(f"Unknown canonical viseme: {viseme}")

    owners = collect_viseme_meshes(mesh_objects, viseme_names)
    if not owners[viseme]:
        missing = ", ".join(missing_visemes(owners))
        raise ValueError(
            f"Viseme {viseme} is missing from all mesh objects. "
            f"Missing canonical visemes: {missing}"
        )

    reset_visemes(mesh_objects, viseme_names)
    owner_ids = {id(mesh) for mesh in owners[viseme]}
    for mesh_object in mesh_objects:
        if id(mesh_object) not in owner_ids:
            continue
        for key in _key_blocks(mesh_object):
            if getattr(key, "name", None) == viseme:
                key.value = 1.0

    return [getattr(mesh, "name", "<unnamed>") for mesh in owners[viseme]]
