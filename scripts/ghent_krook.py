"""De Krook, the library on the Schelde bend (Coussée & Goris with RCR Arquitectes, opened 2017), as true 3D voxels.

Model: ``data/raw/krook/De-Krook.glb``, a reconstruction from the published plans (architectuur.gent), registered on
the GRB footprint (OIDN 6057351); see ``data/raw/krook/LEESMIJ.md``.  Metres, glTF axes (Y up), local origin at
Lambert 72 E 105120, N 193400 and 11.15 m TAW (the entrance square):

    easting = 105120 + x     northing = 193400 - z     TAW = 11.15 + y

The map's columns (ground + one roof per cell) cannot hold this building: its floors are stacked plates that slide
past each other, cantilever over the square and the quay, and each carries a ring of bronze louvres in front of a
recessed glass line.  So it is voxelized in 3D here and stamped into the volume after the columns: every model
surface is sampled every 0.2 m and each 1 m voxel takes the material that covers most of it (louvres, glass, roof
and PV weigh more than the floor slabs they hide).  The interior (furniture, books, stairs, auditoria) is left out.
"""
from __future__ import annotations

import json
import struct
from pathlib import Path

import numpy as np
from scipy import ndimage

import ghent_area

MODEL = ghent_area.ROOT / "data/raw/krook/De-Krook.glb"
ORIGIN = (105120.0, 193400.0, 11.15)  # easting, northing, TAW of the model's (0, 0, 0)
CREDIT = "De Krook: 3D reconstruction from the published plans (Coussée & Goris, RCR Arquitectes) on the GRB footprint"
STEP = 0.2  # surface sampling, metres

# Voxel materials (viewer MAT ids): SOLID 0, GLASS 2, METAL 6, ROOF 12, LOUVRE 25
M_SOLID, M_GLASS, M_METAL, M_ROOF, M_LOUVRE = 0, 2, 6, 12, 25
# class name -> (rgb, viewer material, weight when several share a voxel)
CLASSES = {
    "louvre": ((150, 118, 82), M_LOUVRE, 3.0),   # the bronze-anodised aluminium louvre bands
    "glass": ((62, 76, 82), M_GLASS, 2.0),       # glass line with its mullions
    "steel": ((44, 42, 40), M_METAL, 0.8),       # portals, trusses, balustrades, terrace grilles
    "slab": ((150, 140, 124), M_SOLID, 0.6),     # floor plates, cores, quay
    "roof": ((148, 150, 146), M_ROOF, 2.0),      # light grey membrane, as on the aerial photos
    "rim": ((70, 70, 66), M_SOLID, 2.0),         # roof edge
    "box": ((176, 124, 76), M_LOUVRE, 2.5),       # the timber-toned louvred plant box on the roof
    "unit": ((196, 196, 190), M_SOLID, 2.0),     # rooflights and air handling units
    "pv": ((22, 34, 58), M_GLASS, 3.0),
}
# (node kind, material) -> class; (node kind, None) is that node's default; nodes not listed are left out
NODE_CLASS = {
    ("Vloer", None): "slab",
    ("Glasgevel", None): "glass", ("Glasgevel", "Beton"): "slab",
    ("Portalen", None): "steel", ("Portalen", "Licht"): None,
    ("Betonkernen", None): "slab", ("Betonkernen", "Dak"): "roof", ("Betonkernen", "Klei"): None,
    ("Balustrades", None): "steel",
    ("Terrasroosters", None): "steel", ("Terrasroosters", "Kaai"): "slab",
    ("Zonwering", None): "louvre",
    ("Drie vakwerkliggers", None): "steel",
    ("Plat dak", None): "rim", ("Plat dak", "Dak"): "roof",
    ("Zonnepanelen", None): "pv",
    ("Dakopbouw", None): "box", ("Dakopbouw", "Dak"): "roof", ("Dakopbouw", "Dakrand"): "rim", ("Dakopbouw", "Rooster"): "steel",
    ("Daklichten en luchtgroepen", None): "unit",
    ("Kaai", None): "slab", ("Kaaiverdieping", None): "slab",
}


def classify(node_name: str, material: str):
    kind = node_name.split("| ")[-1].strip()
    if (kind, material) in NODE_CLASS:
        return NODE_CLASS[(kind, material)]
    return NODE_CLASS.get((kind, None))


NAMES = list(CLASSES)


def read_glb(path: Path = MODEL):
    """Triangles per class: ``{class: (n, 3, 3) float64}`` in model metres; parts no class takes (the interior) are
    left out, and so are the names of parts nothing classified (returned second, for the build log)."""
    raw = path.read_bytes()
    magic, _version, _length = struct.unpack_from("<III", raw, 0)
    if magic != 0x46546C67:
        raise ValueError(f"Not a GLB: {path}")
    json_len, _ = struct.unpack_from("<II", raw, 12)
    gltf = json.loads(raw[20:20 + json_len])
    bin_off = 20 + json_len + 8
    sizes = {5120: 1, 5121: 1, 5122: 2, 5123: 2, 5125: 4, 5126: 4}
    types = {5120: "<i1", 5121: "<u1", 5122: "<i2", 5123: "<u2", 5125: "<u4", 5126: "<f4"}
    widths = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4}

    def accessor(i):
        acc = gltf["accessors"][i]
        view = gltf["bufferViews"][acc["bufferView"]]
        n, k, ct = acc["count"], widths[acc["type"]], acc["componentType"]
        start = bin_off + view.get("byteOffset", 0) + acc.get("byteOffset", 0)
        stride = view.get("byteStride", 0) or k * sizes[ct]
        if stride == k * sizes[ct]:
            return np.frombuffer(raw, types[ct], n * k, start).reshape(n, k)
        rows = np.frombuffer(raw, np.uint8, (n - 1) * stride + k * sizes[ct], start)
        return np.lib.stride_tricks.as_strided(rows.view(types[ct]), (n, k), (stride, sizes[ct])).copy()

    def matrix(node):
        if "matrix" in node:
            return np.array(node["matrix"], np.float64).reshape(4, 4).T
        m = np.eye(4)
        x, y, z, w = node.get("rotation", (0, 0, 0, 1))
        m[:3, :3] = [[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
                     [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                     [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]]
        m[:3, :3] *= np.array(node.get("scale", (1, 1, 1)))[None, :]
        m[:3, 3] = node.get("translation", (0, 0, 0))
        return m

    out: dict[str, list] = {}
    unclassified: set = set()

    def walk(i, parent):
        node = gltf["nodes"][i]
        world = parent @ matrix(node)
        if "mesh" in node:
            for prim in gltf["meshes"][node["mesh"]]["primitives"]:
                if prim.get("mode", 4) != 4:
                    continue
                pos = accessor(prim["attributes"]["POSITION"]).astype(np.float64)
                pos = pos @ world[:3, :3].T + world[:3, 3]
                idx = accessor(prim["indices"]).reshape(-1) if "indices" in prim else np.arange(len(pos))
                material = gltf["materials"][prim["material"]]["name"] if "material" in prim else ""
                cls = classify(node.get("name", ""), material)
                if cls is None:
                    unclassified.add(node.get("name", "").split("| ")[-1])
                    continue
                out.setdefault(cls, []).append(pos[idx.reshape(-1, 3)])
        for child in node.get("children", ()):
            walk(child, world)

    scene = gltf["scenes"][gltf.get("scene", 0)]
    for root in scene["nodes"]:
        walk(root, np.eye(4))
    return {cls: np.concatenate(parts) for cls, parts in out.items()}, sorted(unclassified)


def sample(tri: np.ndarray, step: float = STEP):
    """Points over each triangle, about ``step`` apart, with the area each stands for.  Rows run along the longest
    edge, so a long thin louvre slat costs its length, not its length squared."""
    tri = np.asarray(tri, np.float64)
    e = np.stack([np.linalg.norm(tri[:, 1] - tri[:, 0], axis=1), np.linalg.norm(tri[:, 2] - tri[:, 1], axis=1),
                  np.linalg.norm(tri[:, 0] - tri[:, 2], axis=1)], 1)
    longest = e.argmax(1)  # rotate the vertices so that a-b is the longest edge
    roll = np.stack([longest, (longest + 1) % 3, (longest + 2) % 3], 1)
    tri = np.take_along_axis(tri, roll[:, :, None], 1)
    a, b, c = tri[:, 0], tri[:, 1], tri[:, 2]
    cross = np.cross(b - a, c - a)
    area = 0.5 * np.linalg.norm(cross, axis=1)
    base = np.linalg.norm(b - a, axis=1)
    height = 2 * area / np.maximum(base, 1e-9)
    ns = np.clip(np.ceil(base / step), 1, 2000).astype(np.int64)
    nt = np.clip(np.ceil(height / step), 1, 2000).astype(np.int64)
    grid = (ns + 1) * (nt + 1)
    owner = np.repeat(np.arange(len(tri)), grid)
    local = np.arange(len(owner)) - np.repeat(np.cumsum(grid) - grid, grid)
    i, j = local // (nt[owner] + 1), local % (nt[owner] + 1)
    s_, t_ = i / ns[owner], j / nt[owner]
    keep = s_ + t_ <= 1 + 1e-9
    owner, s_, t_ = owner[keep], s_[keep], t_[keep]
    count = np.bincount(owner, minlength=len(tri))
    pts = a[owner] + s_[:, None] * (b - a)[owner] + t_[:, None] * (c - a)[owner]
    return pts, (area / np.maximum(count, 1))[owner]


def voxels(west: int, north: int, base: float):
    """The building as 1 m voxels on the map grid: ``(z, y, x, class)`` int arrays (x east of ``west``, y south of
    ``north``, z = floor(TAW - base)), or None when the model file is missing."""
    if not MODEL.exists():
        return None
    by_class, _ = read_glb()
    keys, weights = [], []
    for cls, tri in by_class.items():
        p, w = sample(tri)
        east, northing, taw = ORIGIN[0] + p[:, 0], ORIGIN[1] - p[:, 2], ORIGIN[2] + p[:, 1]
        ix = np.floor(east - west).astype(np.int64)
        iy = np.floor(north - northing).astype(np.int64)
        iz = np.floor(taw - base).astype(np.int64)
        k = NAMES.index(cls)
        keys.append(((iz * 100000 + iy) * 100000 + ix) * 16 + k)
        weights.append(w * CLASSES[cls][2])
    keys, weights = np.concatenate(keys), np.concatenate(weights)
    unique, inverse = np.unique(keys, return_inverse=True)
    score = np.bincount(inverse, weights)
    cell, cls = unique // 16, unique % 16
    order = np.lexsort((-score, cell))  # per voxel, the class with the highest weighted area first
    first = np.ones(len(order), bool)
    first[1:] = cell[order][1:] != cell[order][:-1]
    cell, cls = cell[order][first], cls[order][first]
    x = cell % 100000
    y = (cell // 100000) % 100000
    z = cell // 10000000000
    return z.astype(np.int32), y.astype(np.int32), x.astype(np.int32), cls.astype(np.int32)


def palette_entries():
    """``[r, g, b, material]`` per class, in class order: append to the map palette and offset the class ids."""
    return [[*CLASSES[name][0], CLASSES[name][1]] for name in NAMES]


def zone(z, y, x, depth: int, width: int) -> np.ndarray:
    """Map cells the building stands on or over (its plan projection, closed), where the map's own block goes."""
    mask = np.zeros((depth, width), bool)
    ok = (y >= 0) & (y < depth) & (x >= 0) & (x < width)
    mask[y[ok], x[ok]] = True
    return ndimage.binary_fill_holes(ndimage.binary_closing(mask, iterations=2))


# The site round the library (2017) is newer than the DHMV II LiDAR, and the city's terrain STL has it at quay level
# (6-8 m TAW): the Miriam Makebaplein is a concrete deck at the entrance level over the bike park, and two footbridges
# leave it, the Albertina Sisulubrug over the Muinkschelde and the Steve Bikobrug over the Reep.  Outlines from OSM
# (and the plaza from the model's generator), heights from the model: the square at its reference level.
SQUARE_TAW = ORIGIN[2] - 0.014  # top of the square's paving (model: plaza paving at -0.014)
PLAZA = [(-14.76, -50.1), (11.64, -54.1), (4.5, -74.7), (-16.9, -74.7)]  # model x east, y north (generator coords)
SQUARE_WAYS, BRIDGES = ("Miriam Makebaplein",), ("Albertina Sisulubrug", "Steve Bikobrug")
BIKE_PARK = "Fietsparking De Krook"
PILLAR_STEP = 6  # metres between the square's columns


def _osm_shapes(path: Path, west: int, north: int):
    from pyproj import Transformer
    from shapely.geometry import LineString, Polygon
    if not path.exists():
        return []
    project = Transformer.from_crs(4326, 31370, always_xy=True)
    out = []
    for item in json.loads(path.read_text())["elements"]:
        tags = item.get("tags", {})
        name = tags.get("name", "")
        if item["type"] != "way" or len(item.get("geometry", [])) < 2 or name not in SQUARE_WAYS + BRIDGES + (BIKE_PARK,):
            continue
        e, n = project.transform([p["lon"] for p in item["geometry"]], [p["lat"] for p in item["geometry"]])
        pts = list(zip(np.asarray(e) - west, north - np.asarray(n)))
        closed = len(pts) >= 4 and pts[0] == pts[-1] and (tags.get("area") == "yes" or tags.get("man_made") == "bridge"
                                                         or tags.get("amenity") == "bicycle_parking")
        out.append((name, tags, Polygon(pts).buffer(0) if closed else LineString(pts)))
    return out


def site(west: int, north: int, depth: int, width: int, ground: np.ndarray, osm: Path, osm_bridges: Path):
    """``(deck, pillars, racks)`` on the map grid: deck heights in metres TAW (NaN elsewhere) for the square and its
    two bridges; the square's columns and the bike park's rack rows (bool masks, standing on the ground under it)."""
    from rasterio.features import rasterize
    from shapely.geometry import Point, Polygon
    from shapely.ops import unary_union

    deck = np.full((depth, width), np.nan, np.float32)
    shapes = {(name, id(geom)): (name, tags, geom) for name, tags, geom in _osm_shapes(osm_bridges, west, north)}
    shapes.update({(name, id(geom)): (name, tags, geom) for name, tags, geom in _osm_shapes(osm, west, north)})
    shapes = list(shapes.values())
    plaza = Polygon([(ORIGIN[0] + x - west, north - (ORIGIN[1] + y)) for x, y in PLAZA])
    park = [g for name, _, g in shapes if name == BIKE_PARK and g.geom_type == "Polygon"]
    square = unary_union([plaza] + park + [g if g.geom_type == "Polygon" else g.buffer(2.5, cap_style=2, join_style=2)
                                          for name, _, g in shapes if name in SQUARE_WAYS])
    raster = lambda geom: rasterize([(geom, 1)], out_shape=(depth, width), fill=0, dtype=np.uint8).astype(bool)
    on_square = raster(square) & (ground < SQUARE_TAW - 1.0)
    deck[on_square] = SQUARE_TAW
    for name in BRIDGES:  # outline if OSM has one, else the way at 4 m; level from the square down to the far bank
        parts = [g for n, _, g in shapes if n == name]
        outline = [g for g in parts if g.geom_type == "Polygon"]
        body = unary_union(outline) if outline else unary_union([g.buffer(2.0, cap_style=2) for g in parts])
        if body.is_empty:
            continue
        axis = max((g for g in parts if g.geom_type == "LineString"), key=lambda g: g.length, default=None)
        if axis is None:
            continue
        a, b = Point(axis.coords[0]), Point(axis.coords[-1])
        if a.distance(square) > b.distance(square):
            a, b = b, a
        bx, by = int(b.x), int(b.y)
        far = float(np.nanmax(ground[max(0, by - 3):by + 4, max(0, bx - 3):bx + 4]))
        far = min(SQUARE_TAW, max(far, SQUARE_TAW - 2.5))
        cells = raster(body) & ~on_square
        yy, xx = np.nonzero(cells)
        if not len(yy):
            continue
        ax_, ay_, bx_, by_ = a.x, a.y, b.x, b.y
        v = np.array([bx_ - ax_, by_ - ay_])
        t = np.clip(((xx + 0.5 - ax_) * v[0] + (yy + 0.5 - ay_) * v[1]) / max(float(v @ v), 1e-6), 0, 1)
        h = SQUARE_TAW + (far - SQUARE_TAW) * t
        keep = h - ground[yy, xx] >= 1.0
        deck[yy[keep], xx[keep]] = h[keep]
    # columns under the square on a grid, and rows of racks in the bike park (along its long side)
    under = on_square & (SQUARE_TAW - ground >= 2.5)
    yy, xx = np.ogrid[0:depth, 0:width]
    pillars = under & (xx % PILLAR_STEP == 0) & (yy % PILLAR_STEP == 0) & ndimage.binary_erosion(under, iterations=1)
    racks = np.zeros((depth, width), bool)
    for g in park:
        inner = raster(g.buffer(-1.0)) & under & ~pillars
        racks |= inner & (yy % 3 == 0)
    return deck, pillars, racks
