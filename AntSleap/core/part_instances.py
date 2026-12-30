"""2D contour identity. Names in the taxonomy are always categories.

The first outline keeps the legacy key. Other keys use a reserved separator
(colons are invalid in structure names). The integer pair is local to an
image and category. Neither number encodes a side or a biological position.
"""
from __future__ import annotations

import copy
import re
from collections import defaultdict

from .training_truth import LABEL_PART_METADATA_FIELD, resolve_part_training_trust

_SUFFIX = re.compile(r"(.+)::([1-9][0-9]*)[.]([1-9][0-9]*)", re.S)
CONTOUR_IDS = "contour_ids_v1"


def contour_key(category, instance=1, fragment=1):
    if not isinstance(category, str) or not category.strip() or "::" in category:
        raise ValueError("invalid_contour_category")
    if any(type(i) is not int or i < 1 for i in (instance, fragment)):
        raise ValueError("invalid_contour_index")
    return category if (instance, fragment) == (1, 1) else f"{category}::{instance}.{fragment}"


def identity(key):
    match = _SUFFIX.fullmatch(str(key))
    if match:
        return match[1], int(match[2]), int(match[3])
    return key, 1, 1


def category_of(key):
    return identity(key)[0]


def caption(key, *, numbered=False):
    name, instance, fragment = identity(key)
    if not numbered and instance == fragment == 1:
        return name
    return f"{name} #{instance}" + (f" · {fragment}" if fragment != 1 else "")


def group_contours(keys):
    """Return {category: {instance: [ordered contour keys]}}."""
    groups = {}
    for key in sorted(keys, key=identity):
        name, instance, _ = identity(key)
        groups.setdefault(name, {}).setdefault(instance, []).append(key)
    return groups


def contour_decisions(entry):
    """A partially reviewed instance must not become a truncated positive mask."""
    parts = entry.get("parts") or {}
    if not isinstance(parts, dict):
        return {}
    decisions = {key: resolve_part_training_trust(entry, key) for key in parts}
    for instances in group_contours(parts).values():
        for keys in instances.values():
            if len(keys) < 2 or all(decisions[key]["eligible"] for key in keys):
                continue
            for key in keys:
                if decisions[key]["eligible"]:
                    decisions[key] = dict(decisions[key], eligible=False, reason="incomplete_instance_review")
    return decisions


def training_trajectories(entry, category, parent=None):
    """Keep image splits intact while sampling each reviewed contour separately."""
    trajectories = entry.get("trajectories")
    if not isinstance(trajectories, dict):
        return
    decisions = contour_decisions(entry)
    for key, payload in trajectories.items():
        if category_of(key) != category:
            continue
        decision = decisions.get(key) or resolve_part_training_trust(entry, key)
        if not decision["eligible"]:
            continue
        frames = payload.get("frames") if isinstance(payload, dict) else payload
        context = payload.get("parent_context") if isinstance(payload, dict) else None
        context = context if isinstance(context, dict) else {}
        if not isinstance(frames, list) or not frames:
            continue
        if parent and category_of(str(context.get("parent_part") or "").strip()) != parent:
            continue
        yield key, frames, context


def instance_keys(keys, selected):
    name, index, _ = identity(selected)
    return group_contours(keys).get(name, {}).get(index, [])


def next_key(keys, selected, *, fragment=False):
    name, index, _ = identity(selected)
    instances = group_contours(keys).get(name, {})
    if fragment:
        if index not in instances:
            raise ValueError("missing_instance")
        return contour_key(name, index, identity(instances[index][-1])[2] + 1)
    return contour_key(name, max(instances, default=0) + 1)


def expand_legacy_polygons(entry):
    """Unpack legacy JSON outlines once, including their shared review status."""
    parts = entry.setdefault("parts", {})
    if not isinstance(parts, dict):
        return
    multi = entry.pop("part_polygons", None)
    multi = dict(multi) if isinstance(multi, dict) else {}
    for name, points in list(parts.items()):
        if (isinstance(points, list) and points and isinstance(points[0], list)
                and points[0] and isinstance(points[0][0], (tuple, list))):
            multi.setdefault(name, points)
            del parts[name]
    for name, polygons in multi.items():
        if not isinstance(polygons, list) or not polygons:
            continue
        for index, points in enumerate(polygons, 1):
            key = contour_key(name, index)
            if key not in parts or not parts[key]:
                parts[key] = points
            if key != name:
                for field in (LABEL_PART_METADATA_FIELD, "descriptions", "description_sources", "auto_box_meta"):
                    bucket = entry.get(field)
                    if isinstance(bucket, dict) and name in bucket:
                        bucket.setdefault(key, copy.deepcopy(bucket[name]))


def outline_keys(entry):
    return set().union(*(entry.get(field) or {} for field in (
        "parts", "boxes", "auto_boxes", "shrink_loose_boxes", "trajectories"
    )))


def annotation_keys(entry):
    return outline_keys(entry).union(*(entry.get(field) or {} for field in (
        "descriptions", "description_sources", "auto_box_meta", LABEL_PART_METADATA_FIELD,
    )))


def storage_metadata(metadata, rows):
    result = dict(metadata)
    if rows and (len(rows) > 1 or rows[0][0] != (1, 1)):
        result[CONTOUR_IDS] = [pair for pair, _ in rows]
    return result


def storage_polygons(entry, clean):
    """Return SQLite rows grouped by category while retaining local identities."""
    parts = entry.get("parts") or {}
    grouped = defaultdict(list)
    for key, points in parts.items():
        name, instance, fragment = identity(key)
        pts = clean(points)
        if name and pts:
            grouped[name].append(((instance, fragment), pts))
    for rows in grouped.values():
        rows.sort(key=lambda row: row[0])
    return grouped


def training_record(parts, boxes, scope):
    """Keep one record per image. Retain contour identities within each class."""
    wanted = set(scope)
    return {
        "parts": {key: pts for key, pts in parts.items() if category_of(key) in wanted},
        "boxes": {key: box for key, box in boxes.items() if key in parts and category_of(key) in wanted},
    }
