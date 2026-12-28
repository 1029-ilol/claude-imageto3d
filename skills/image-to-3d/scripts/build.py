"""Runs inside Blender: builds the mesh, saves .blend, .glb and preview.png."""
import bpy, json, math, sys, mathutils
import numpy as np

job = json.load(open(sys.argv[sys.argv.index('--') + 1]))
out, res, depth = job['out'], job['res'], job['depth']
bpy.ops.wm.read_factory_settings()
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o)

def load(path):
    """RGBA float array, row 0 = bottom, max side 2048, HDR tone mapped."""
    im = bpy.data.images.load(path)
    w, h = im.size
    k = 2048 / max(w, h)
    if k < 1:
        im.scale(max(1, int(w * k)), max(1, int(h * k))); w, h = im.size
    a = np.empty(w * h * 4, np.float32); im.pixels.foreach_get(a); a = a.reshape(h, w, 4).copy()
    if im.is_float and path.lower().endswith(('.hdr', '.exr', '.rgbe')):
        c = a[..., :3]
        lum = c[::4, ::4] @ np.array([.2126, .7152, .0722], np.float32)
        if c.max() > 1.5:
            c = np.maximum(c * (0.2 / np.exp(np.log(lum + 1e-4).mean())), 0)
            c = (c * (2.51 * c + .03)) / (c * (2.43 * c + .59) + .14)
        c = np.clip(c, 0, 1)
        a[..., :3] = np.where(c <= .0031308, c * 12.92, 1.055 * np.maximum(c, 1e-8) ** (1 / 2.4) - .055)
    bpy.data.images.remove(im)
    return np.clip(a, 0, 1)

def resize(a, w, h):
    ys = np.linspace(0, a.shape[0] - 1, h).astype(int); xs = np.linspace(0, a.shape[1] - 1, w).astype(int)
    return a[ys][:, xs]

def cutout(a):
    """True where the object is: from alpha, else from a plain background touching the border."""
    if (a[..., 3] < .5).mean() > .01:
        return a[..., 3] >= .5
    border = np.concatenate([a[0, :, :3], a[-1, :, :3], a[:, 0, :3], a[:, -1, :3]])
    bg = np.median(border, 0)
    if (np.abs(border - bg).max(1) < .1).mean() < .9:
        return np.ones(a.shape[:2], bool)  # a full photo, nothing to cut away
    like = np.abs(a[..., :3] - bg).max(2) < .12
    seen = np.zeros_like(like); seen[0], seen[-1], seen[:, 0], seen[:, -1] = like[0], like[-1], like[:, 0], like[:, -1]
    while True:
        g = seen.copy()
        g[1:] |= seen[:-1]; g[:-1] |= seen[1:]; g[:, 1:] |= seen[:, :-1]; g[:, :-1] |= seen[:, 1:]
        g &= like
        if (g == seen).all():
            return ~seen
        seen = g

def grow(m):
    g = m.copy()
    g[1:] |= m[:-1]; g[:-1] |= m[1:]; g[:, 1:] |= m[:, :-1]; g[:, :-1] |= m[:, 1:]
    return g

def bleed(a, m, steps=24):
    """Spread the object's own colour over its edge, so no background shows on the sides."""
    m = ~grow(grow(~m))
    if not m.any():
        return a
    c = np.where(m[..., None], a[..., :3], 0); known = m
    for _ in range(steps):
        total = np.zeros_like(c); count = np.zeros(m.shape)
        for ax, d in ((0, 1), (0, -1), (1, 1), (1, -1)):
            total += np.roll(c, d, ax); count += np.roll(known, d, ax)
        new = ~known & (count > 0)
        c[new] = total[new] / count[new][:, None]; known = known | new
    out_ = a.copy(); out_[..., :3] = np.where(known[..., None], c, c[m].mean(0)); out_[..., 3] = 1
    return out_

def soften(V, F, rounds):
    """Smooth without shrinking (Taubin)."""
    e = np.concatenate([F[:, [i, (i + 1) % 4]] for i in range(4)]); e = np.concatenate([e, e[:, ::-1]])
    n = np.maximum(np.bincount(e[:, 0], minlength=len(V)), 1)[:, None]
    for _ in range(rounds):
        for k in (.6, -.62):
            s = np.stack([np.bincount(e[:, 0], V[e[:, 1], ax], len(V)) for ax in range(3)], 1)
            V = V + k * (s / n - V)
    return V

def material(name, a):
    h, w = a.shape[:2]
    im = bpy.data.images.new(name, w, h, alpha=True); im.pixels.foreach_set(a.astype(np.float32).ravel()); im.pack()
    m = bpy.data.materials.new(name); m.use_nodes = True
    n = m.node_tree.nodes; bsdf = n['Principled BSDF']; bsdf.inputs['Roughness'].default_value = .9
    t = n.new('ShaderNodeTexImage'); t.image = im; t.extension = 'EXTEND'
    m.node_tree.links.new(t.outputs['Color'], bsdf.inputs['Base Color']); n.active = t
    return m

def mesh(verts, faces, uvs, mats, index):
    me = bpy.data.meshes.new('model'); me.from_pydata(verts, [], faces)
    me.uv_layers.new().data.foreach_set('uv', np.array(uvs, np.float32).ravel())
    for m in mats:
        me.materials.append(m)
    me.polygons.foreach_set('material_index', np.array(index, np.int32)); me.update()
    o = bpy.data.objects.new('model', me); bpy.context.scene.collection.objects.link(o)
    return o

def slab(img, mask, thick, round_edges, heights):
    """Front and back surfaces over the masked cells of a grid, joined at the outline."""
    h, w = img.shape[:2]
    nx = res if w >= h else max(8, int(res * w / h)); ny = max(8, int(nx * h / w))
    sm = resize(img, nx, ny); m = resize(mask[..., None], nx, ny)[..., 0]
    if not m.any():
        sys.exit('The picture is empty after removing the background.')
    if round_edges:  # thickness grows with the distance from the outline
        d = np.zeros(m.shape); p = np.pad(d, 1)
        for _ in range(3 * max(nx, ny)):  # a soap film over the outline: round everywhere, no terraces
            p[1:-1, 1:-1] = np.where(m, (p[:-2, 1:-1] + p[2:, 1:-1] + p[1:-1, :-2] + p[1:-1, 2:] + 1) / 4, 0)
        front = np.sqrt(p[1:-1, 1:-1] / p.max()) * thick / 2 + .001
        back = -front
    else:  # brightness becomes height, flat back
        lum = resize(heights, nx, ny)[..., :3] @ np.array([.299, .587, .114])
        lum = (lum - lum.min()) / max(np.ptp(lum), 1e-6)
        if job.get('invert'):
            lum = 1 - lum
        for _ in range(2):
            p = np.pad(lum, 1, mode='edge')
            lum = (p[:-2, 1:-1] + p[2:, 1:-1] + p[1:-1, :-2] + p[1:-1, 2:] + 4 * lum) / 8
        front = lum * thick; back = np.full(lum.shape, -.08 * thick - .02)
    sx, sz = 2.0, 2.0 * h / w
    verts, faces, uvs, ids = [], [], [], {}
    def vert(i, j, side):
        key = (i, j, side)
        if key not in ids:
            ids[key] = len(verts)
            y = -(front if side == 0 else back)[j, i]
            verts.append(((i / (nx - 1) - .5) * sx, float(y), (j / (ny - 1) - .5) * sz))
        return ids[key]
    cell = m[:-1, :-1] & m[1:, :-1] & m[:-1, 1:] & m[1:, 1:]
    for j, i in zip(*np.nonzero(cell)):
        q = [(i, j), (i + 1, j), (i + 1, j + 1), (i, j + 1)]
        uv = [(a_ / (nx - 1), b_ / (ny - 1)) for a_, b_ in q]
        faces.append([vert(a_, b_, 0) for a_, b_ in q]); uvs += uv
        faces.append([vert(a_, b_, 1) for a_, b_ in q[::-1]]); uvs += uv[::-1]
        for k, (dj, di) in enumerate([(-1, 0), (0, 1), (1, 0), (0, -1)]):
            y2, x2 = j + dj, i + di
            if not (0 <= y2 < ny - 1 and 0 <= x2 < nx - 1 and cell[y2, x2]):
                p, r = q[k], q[(k + 1) % 4]
                faces.append([vert(*r, 0), vert(*p, 0), vert(*p, 1), vert(*r, 1)])
                uvs += [(c / (nx - 1), e / (ny - 1)) for c, e in (r, p, p, r)]
    if round_edges:
        verts = soften(np.array(verts), np.array(faces), 20).tolist(); img = bleed(img, mask)
    o = mesh(verts, faces, uvs, [material('front', img)], [0] * len(faces))
    if round_edges:
        o.data.polygons.foreach_set('use_smooth', np.ones(len(faces), bool))
    return o

def box_crop(a, m):
    ys, xs = np.nonzero(m)
    s = (slice(ys.min(), ys.max() + 1), slice(xs.min(), xs.max() + 1))
    return a[s], m[s]

# view -> (normal, horizontal axis, its sign, vertical axis, its sign), looking at the object from that side
AXES = {'front': ((0, -1, 0), 0, 1, 2, 1), 'back': ((0, 1, 0), 0, -1, 2, 1), 'right': ((1, 0, 0), 1, 1, 2, 1),
        'left': ((-1, 0, 0), 1, -1, 2, 1), 'top': ((0, 0, 1), 0, 1, 1, 1), 'bottom': ((0, 0, -1), 0, 1, 1, -1)}

def sizes(shapes):
    """Width, depth and height that fit every view."""
    size = [None] * 3
    for v in ('front', 'back', 'right', 'left', 'top', 'bottom'):
        if v in shapes:
            _, hx, _, vx, _ = AXES[v]
            h, w = shapes[v]
            if size[hx] is None and size[vx] is None:
                size[hx], size[vx] = 1.0, h / w
            elif size[hx] is None:
                size[hx] = size[vx] * w / h
            elif size[vx] is None:
                size[vx] = size[hx] * h / w
    return np.array([s or max(x for x in size if x) for s in size])

def hull(imgs, masks):
    """Keep the voxels that lie inside every silhouette."""
    crops = {v: box_crop(imgs[v], masks[v]) for v in imgs}
    size = sizes({v: m.shape for v, (_, m) in crops.items()})
    n = np.maximum(8, (size / size.max() * min(res, 160)).astype(int))
    grid = np.indices(n).astype(np.float32) + .5
    norm = [grid[k] / n[k] for k in range(3)]
    solid = np.ones(n, bool)
    for v, (_, m) in crops.items():
        _, hx, hs, vx, vs = AXES[v]
        u = norm[hx] if hs > 0 else 1 - norm[hx]; t = norm[vx] if vs > 0 else 1 - norm[vx]
        solid &= m[(t * (m.shape[0] - 1)).round().astype(int), (u * (m.shape[1] - 1)).round().astype(int)]
    if not solid.any():
        sys.exit('The views do not agree: nothing is inside all silhouettes. Check which side is which.')
    pad = np.pad(solid, 1)
    verts, faces, normals, ids = [], [], [], {}
    for axis in range(3):
        for sign in (1, -1):
            exposed = solid & ~np.roll(pad, -sign, axis)[1:-1, 1:-1, 1:-1]
            a1, a2 = (axis + 1) % 3, (axis + 2) % 3
            corners = [(0, 0), (1, 0), (1, 1), (0, 1)][::1 if sign > 0 else -1]
            for cell in np.argwhere(exposed):
                face = []
                for c1, c2 in corners:
                    p = cell.copy(); p[axis] += sign > 0; p[a1] += c1; p[a2] += c2
                    key = tuple(p)
                    if key not in ids:
                        ids[key] = len(verts); verts.append(p / n)
                    face.append(ids[key])
                faces.append(face); nm = [0, 0, 0]; nm[axis] = sign; normals.append(nm)
    V = np.array(verts, float); F = np.array(faces)
    V = soften(V * n, F, 45) / n
    names = list(crops); N = np.array([AXES[v][0] for v in names])
    smooth = np.cross(V[F[:, 2]] - V[F[:, 0]], V[F[:, 3]] - V[F[:, 1]])
    best = (smooth @ N.T).argmax(1)
    uvs = []
    for f, k in zip(faces, best):
        _, hx, hs, vx, vs = AXES[names[k]]
        for i in f:
            uvs.append((V[i, hx] if hs > 0 else 1 - V[i, hx], V[i, vx] if vs > 0 else 1 - V[i, vx]))
    pos = (V - .5) * size * (2 / size.max())
    o = mesh(pos.tolist(), faces, uvs, [material(v, bleed(*crops[v])) for v in names], best)
    o.data.polygons.foreach_set('use_smooth', np.ones(len(faces), bool))
    return o

def box(imgs):
    """A box with each picture on its own face."""
    verts, faces, uvs, mats, index = [], [], [], [], []
    size = sizes({v: a.shape[:2] for v, a in imgs.items()}); size = size / size.max()
    plain = np.ones((4, 4, 4)); plain[..., :3] = np.mean([a[..., :3].mean((0, 1)) for a in imgs.values()], 0)
    for v, a in {**imgs, **{v: plain for v in AXES if v not in imgs}}.items():  # sides without a picture are plain
        nrm, hx, hs, vx, vs = AXES[v]
        axis = [k for k in range(3) if nrm[k]][0]
        quad = []
        for u, t in [(0, 0), (1, 0), (1, 1), (0, 1)]:
            p = [0, 0, 0]; p[axis] = nrm[axis]; p[hx] = (u * 2 - 1) * hs; p[vx] = (t * 2 - 1) * vs
            quad.append([p[k] * size[k] for k in range(3)])
        base = len(verts); verts += quad
        order = [0, 1, 2, 3]
        e1 = mathutils.Vector(quad[1]) - mathutils.Vector(quad[0]); e2 = mathutils.Vector(quad[2]) - mathutils.Vector(quad[0])
        if e1.cross(e2).dot(mathutils.Vector(nrm)) < 0:
            order = order[::-1]
        faces.append([base + i for i in order]); uvs += [[(0, 0), (1, 0), (1, 1), (0, 1)][i] for i in order]
        index.append(len(mats)); mats.append(material(v, a))
    return mesh(verts, faces, uvs, mats, index)

def panorama(a):
    """A 360 picture: ground below, sky dome around (seen from inside)."""
    nu, nv, eye, far = 256, 128, .4, 8.0
    verts, uvs, faces, luv = [], [], [], []
    for j in range(nv + 1):
        v = j / nv; lat = (v - .5) * math.pi
        for i in range(nu + 1):
            u = i / nu; t = (.5 - u) * 2 * math.pi
            d = (math.cos(lat) * math.cos(t), math.cos(lat) * math.sin(t), math.sin(lat))
            r = far if d[2] >= 0 else min(far, eye / max(1e-6, -d[2]))
            verts.append((d[0] * r, d[1] * r, eye + d[2] * r)); uvs.append((u, v))
    for j in range(nv):
        for i in range(nu):
            f = (j * (nu + 1) + i, j * (nu + 1) + i + 1, (j + 1) * (nu + 1) + i + 1, (j + 1) * (nu + 1) + i)
            faces.append(f); luv += [uvs[k] for k in f]
    return mesh(verts, faces, luv, [material('panorama', a)], [0] * len(faces))

def terrain(a):
    """A 360 picture taken standing on the ground: that ground as a solid block. Blue-grey areas become water."""
    h, w = a.shape[:2]; n = min(res * 2, 360); half, eye, scale = 18.0, 1.7, 1 / 9
    g = np.linspace(-half, half, n + 1); X, Y = np.meshgrid(g, g)
    U = (.5 - np.arctan2(Y, X) / (2 * np.pi)) % 1; V = np.arctan2(-eye, np.hypot(X, Y)) / np.pi + .5
    c = a[np.clip((V * h).astype(int), 0, h - 1), np.clip((U * w).astype(int), 0, w - 1)]
    water = (c[..., 0] / (c[..., 2] + 1e-3) < 1.22) & (np.hypot(X, Y) > 3) & (c[..., 1] < c[..., 2] * 1.25)
    if water.mean() > .8:
        water[:] = False  # grey ground such as asphalt, not a sea
    def blur(z, k):
        for _ in range(k):
            p = np.pad(z, 1, mode='edge')
            z = (p[:-2, 1:-1] + p[2:, 1:-1] + p[1:-1, :-2] + p[1:-1, 2:]) / 4
        return z
    def noise(cells, seed):
        q = np.random.default_rng(seed).random((cells + 1, cells + 1)) - .5; t = np.linspace(0, cells, n + 1)
        i = np.minimum(t.astype(int), cells - 1); f = t - i; f = f * f * (3 - 2 * f)
        low = q[i][:, i] * (1 - f) + q[i][:, i + 1] * f; high = q[i + 1][:, i] * (1 - f) + q[i + 1][:, i + 1] * f
        return low * (1 - f[:, None]) + high * f[:, None]
    dry = np.clip(1 - blur(water.astype(float), 60) * 2.5, 0, 1)
    Z = dry * (.55 + 1.1 * noise(5, 1) + .45 * noise(14, 2) + .12 * noise(45, 3))
    Z = blur(np.where(water, np.minimum(Z, 0) - .05 + .04 * np.sin(X * 2.6 + 4 * noise(8, 5)), Z), 3)
    verts = (np.dstack([X, Y, Z]).reshape(-1, 3) * scale).tolist(); faces, luv = [], []
    uv = np.dstack([U, V]).reshape(-1, 2)
    for j in range(n):
        for i in range(n):
            f = [j * (n + 1) + i, j * (n + 1) + i + 1, (j + 1) * (n + 1) + i + 1, (j + 1) * (n + 1) + i]
            q = uv[f].copy()
            if np.ptp(q[:, 0]) > .5:
                q[q[:, 0] < .5, 0] += 1
            faces.append(f); luv += q.tolist()
    top = len(faces)
    rim = list(range(n + 1)) + [j * (n + 1) + n for j in range(1, n + 1)] + \
        [n * (n + 1) + i for i in range(n - 1, -1, -1)] + [j * (n + 1) for j in range(n - 1, 0, -1)]
    base = len(verts); verts += [[verts[k][0], verts[k][1], -2.2 * scale] for k in rim]; m = len(rim)
    for k in range(m):
        k2 = (k + 1) % m; faces.append([rim[k], base + k, base + k2, rim[k2]]); luv += [(0, 0)] * 4
    faces.append([base + k for k in range(m - 1, -1, -1)]); luv += [(0, 0)] * m
    side = np.ones((4, 4, 4)); ground = c[~water][:, :3] if (~water).any() else c[..., :3].reshape(-1, 3)
    side[..., :3] = ground.mean(0) * .55
    mats = [material('ground', a), material('side', side)]
    mats[0].node_tree.nodes.active.extension = 'REPEAT'
    o = mesh(verts, faces, luv, mats, [0] * top + [1] * (len(faces) - top))
    o.data.polygons.foreach_set('use_smooth', np.arange(len(faces)) < top)
    return o

imgs = {v: load(p) for v, p in job['images'].items()}
mode = job['mode']
if mode in ('auto', 'inflate', 'hull', 'relief'):
    masks = {v: cutout(a) for v, a in imgs.items()} if mode != 'relief' else {v: np.ones(a.shape[:2], bool) for v, a in imgs.items()}
first = next(iter(imgs))
if mode == 'auto':
    a = imgs[first]; cut = masks[first].mean() < .97
    if len(imgs) > 1:
        mode = 'hull' if all(m.mean() < .97 for m in masks.values()) else 'box'
    elif job['images'][first].lower().endswith(('.hdr', '.exr', '.rgbe')) and abs(a.shape[1] / a.shape[0] - 2) < .05:
        mode = 'terrain'
    else:
        mode = 'relief' if job.get('depth_map') or not cut else 'inflate'
if mode == 'hull':
    obj = hull(imgs, masks)
elif mode == 'box':
    obj = box(imgs)
elif mode == 'panorama':
    obj = panorama(imgs[first])
elif mode == 'terrain':
    obj = terrain(imgs[first])
else:
    obj = slab(imgs[first], masks[first], depth * 2, mode == 'inflate',
               load(job['depth_map']) if job.get('depth_map') else imgs[first])

sc = bpy.context.scene
bpy.context.view_layer.objects.active = obj; obj.select_set(True)
bpy.ops.export_scene.gltf(filepath=out + '/model.glb', use_selection=True)
pts = np.array([v.co for v in obj.data.vertices]); mid = mathutils.Vector((pts.max(0) + pts.min(0)) / 2)
radius = float(np.linalg.norm(pts.max(0) - pts.min(0)) / 2)
direction = mathutils.Vector((.7, -1, .5)).normalized()
cam = bpy.data.cameras.new('cam'); cam.lens = 50
c = bpy.data.objects.new('cam', cam); sc.collection.objects.link(c); sc.camera = c
if mode == 'panorama':
    c.location = (0, 0, .4); c.rotation_euler = (math.radians(90), 0, 0); cam.lens = 18
else:
    c.location = mid + direction * radius * 3.3
    c.rotation_euler = (mid - c.location).to_track_quat('-Z', 'Y').to_euler()
sun = bpy.data.objects.new('sun', bpy.data.lights.new('sun', 'SUN')); sun.data.energy = 2.5
sun.rotation_euler = (math.radians(45), 0, math.radians(25)); sc.collection.objects.link(sun)
w = bpy.data.worlds.new('w'); sc.world = w; w.use_nodes = True
bg = w.node_tree.nodes['Background']; bg.inputs['Color'].default_value = (.35, .4, .48, 1)
sc.view_settings.view_transform = 'Standard'
sc.render.engine = 'BLENDER_EEVEE'; sc.eevee.taa_render_samples = 8
sc.render.resolution_x, sc.render.resolution_y = 960, 720
sc.render.filepath = out + '/preview.png'; bpy.ops.render.render(write_still=True)
for screen in bpy.data.screens:  # open already textured, in 3D
    for area in screen.areas:
        if area.type == 'VIEW_3D':
            s = area.spaces.active; s.shading.type = 'MATERIAL'
            r3 = s.region_3d; r3.view_perspective = 'PERSP'; r3.view_location = mid; r3.view_distance = radius * 3.3
            r3.view_rotation = direction.to_track_quat('Z', 'Y')
bpy.ops.wm.save_as_mainfile(filepath=out + '/model.blend', compress=True)
print('IMG3D ' + json.dumps({'mode': mode, 'views': list(imgs), 'faces': len(obj.data.polygons), 'out': out,
                             'files': ['model.blend', 'model.glb', 'preview.png']}))
