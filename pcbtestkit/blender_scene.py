"""Runs inside Blender (R2.1, 1.4.0): ``blender -b --factory-startup -P blender_scene.py -- job.json``.

One Blender process renders every picture and frame of a run. PCB TestKit (:mod:`pcbtestkit.blender`) sends one JSON
request per line on stdin and reads one answer per request on stdout (a line that starts with ``PCBTK ``):

* ``{"op": "mesh", "name", "file", "groups": [{"rgb", "alpha", "nv", "nt"}]}``: a mesh, loaded once (the file holds
  every group's vertices as float32 x, y, z, then its triangles as uint32 vertex indices);
* ``{"op": "frame", "png", "w", "h", "camera": {...}, "light": [x, y, z], "objects": [[name, affine or null]]}``:
  one picture of the meshes placed by their 3 x 4 affine maps (null: where they are);
* ``{"op": "forget", "names": [...]}``: meshes no picture needs any more, removed;
* ``{"op": "quit"}``.

The job file holds the settings: ``engine`` (eevee | cycles), ``samples``, ``denoise``, ``device`` (auto | gpu |
cpu), ``bg_top`` and ``bg_bottom`` (the background's colours, 0-255). This file imports nothing from PCB TestKit: it
runs in Blender's own Python.
"""
import json
import math
import sys
import time

PREFIX = "PCBTK "


def say(obj):
    sys.stdout.write(PREFIX + json.dumps(obj) + "\n")
    sys.stdout.flush()


def lin(c):
    """sRGB (0-1) -> linear, what Blender's colours are."""
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


class Stage:
    def __init__(self, job):
        import bpy
        self.bpy = bpy
        self.job = job
        self.meshes = {}            # name -> bpy mesh
        self.pool = {}              # name -> [objects]
        self.mats = {}              # (r, g, b, a) -> material
        self.notes = []
        bpy.ops.wm.read_factory_settings(use_empty=True)
        sc = bpy.context.scene
        self.scene = sc
        cam_data = bpy.data.cameras.new("cam")
        self.cam = bpy.data.objects.new("cam", cam_data)
        sc.collection.objects.link(self.cam)
        sc.camera = self.cam
        self.suns = []
        for name, energy in (("key", 3.2), ("head", 1.1)):
            ld = bpy.data.lights.new(name, "SUN")
            ld.energy = energy
            try:
                ld.angle = math.radians(4.0)            # soft shadow edges
            except AttributeError:
                pass
            ob = bpy.data.objects.new(name, ld)
            sc.collection.objects.link(ob)
            self.suns.append(ob)
        world = bpy.data.worlds.new("world")
        world.use_nodes = True
        bgn = world.node_tree.nodes.get("Background")
        if bgn is not None:
            bgn.inputs[0].default_value = (0.32, 0.32, 0.34, 1.0)     # soft light from every side
            bgn.inputs[1].default_value = 0.9
        sc.world = world
        r = sc.render
        r.film_transparent = True                       # the background is painted afterwards
        r.resolution_percentage = 100
        r.image_settings.file_format = "PNG"
        r.image_settings.color_mode = "RGBA"
        try:
            sc.view_settings.view_transform = "Standard"   # colours as they are (no filmic look)
            sc.view_settings.look = "None"
        except TypeError:
            pass
        self.engine(job.get("engine") or "eevee")

    # ---------------------------------------------------------------------------------------------------- #
    def engine(self, want):
        sc, job = self.scene, self.job
        samples = int(job.get("samples") or 0)
        if want == "cycles":
            sc.render.engine = "CYCLES"
            sc.cycles.samples = samples or 128
            try:
                sc.cycles.use_adaptive_sampling = True
                sc.cycles.use_denoising = bool(job.get("denoise", True))
            except AttributeError:
                pass
            dev = job.get("device") or "auto"
            sc.cycles.device = "CPU"
            if dev in ("auto", "gpu"):
                try:
                    prefs = self.bpy.context.preferences.addons["cycles"].preferences
                    for kind in ("OPTIX", "CUDA", "HIP", "METAL", "ONEAPI"):
                        try:
                            prefs.compute_device_type = kind
                        except TypeError:
                            continue
                        prefs.get_devices()
                        gpus = [d for d in prefs.devices if d.type == kind]
                        if gpus:
                            for d in prefs.devices:
                                d.use = d.type == kind
                            sc.cycles.device = "GPU"
                            self.notes.append("Cycles on the GPU (%s)" % kind)
                            break
                except Exception as e:  # noqa: BLE001 - the CPU then
                    self.notes.append("no GPU for Cycles: %r" % e)
            self.kind = "cycles"
            return
        for ident in ("BLENDER_EEVEE_NEXT", "BLENDER_EEVEE"):
            try:
                sc.render.engine = ident
                break
            except TypeError:
                continue
        try:
            sc.eevee.taa_render_samples = samples or 32
        except AttributeError:
            pass
        for attr, val in (("use_gtao", True), ("use_soft_shadows", True), ("use_shadows", True)):
            try:
                setattr(sc.eevee, attr, val)
            except (AttributeError, TypeError):
                pass
        self.kind = "eevee"

    def material(self, rgb, alpha):
        key = (round(rgb[0], 3), round(rgb[1], 3), round(rgb[2], 3), round(alpha, 3))
        m = self.mats.get(key)
        if m is None:
            m = self.bpy.data.materials.new("m%d" % len(self.mats))
            m.use_nodes = True
            p = m.node_tree.nodes.get("Principled BSDF")
            col = (lin(key[0]), lin(key[1]), lin(key[2]), 1.0)
            m.diffuse_color = (col[0], col[1], col[2], key[3])
            if p is not None:
                p.inputs["Base Color"].default_value = col
                for name, val in (("Roughness", 0.55), ("Metallic", 0.0), ("Alpha", key[3])):
                    if name in p.inputs:
                        p.inputs[name].default_value = val
            if key[3] < 0.98:
                for attr, val in (("blend_method", "BLEND"), ("surface_render_method", "BLENDED")):
                    try:
                        setattr(m, attr, val)
                    except (AttributeError, TypeError):
                        pass
            self.mats[key] = m
        return m

    # ---------------------------------------------------------------------------------------------------- #
    def add_mesh(self, req):
        from array import array
        with open(req["file"], "rb") as fh:
            data = fh.read()
        verts, faces, mat_idx, mats = [], [], [], []
        pos, base = 0, 0
        for gi, g in enumerate(req["groups"]):
            nv, nt = int(g["nv"]), int(g["nt"])
            fv = array("f")
            fv.frombytes(data[pos:pos + 12 * nv])
            pos += 12 * nv
            fi = array("I")
            fi.frombytes(data[pos:pos + 12 * nt])
            pos += 12 * nt
            if sys.byteorder != "little":
                fv.byteswap()
                fi.byteswap()
            verts += [(fv[i], fv[i + 1], fv[i + 2]) for i in range(0, 3 * nv, 3)]
            faces += [(base + fi[i], base + fi[i + 1], base + fi[i + 2]) for i in range(0, 3 * nt, 3)]
            mat_idx += [gi] * nt
            mats.append(self.material(g["rgb"], float(g.get("alpha", 1.0))))
            base += nv
        me = self.bpy.data.meshes.new(req["name"])
        me.from_pydata(verts, [], faces)
        for m in mats:
            me.materials.append(m)
        if mat_idx:
            me.polygons.foreach_set("material_index", mat_idx)
        me.update()
        self.meshes[req["name"]] = me
        self.pool[req["name"]] = []
        return {"ok": True, "triangles": len(faces)}

    def frame(self, req):
        from mathutils import Matrix
        bpy, sc = self.bpy, self.scene
        used = {}
        for name, aff in req["objects"]:
            me = self.meshes.get(name)
            if me is None:
                continue
            k = used.get(name, 0)
            used[name] = k + 1
            pool = self.pool[name]
            if k >= len(pool):
                ob = bpy.data.objects.new("%s.%d" % (name, k), me)
                sc.collection.objects.link(ob)
                pool.append(ob)
            ob = pool[k]
            a = aff or [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0]
            ob.matrix_world = Matrix((a[0:4], a[4:8], a[8:12], (0.0, 0.0, 0.0, 1.0)))
            ob.hide_render = False
        for name, pool in self.pool.items():
            for ob in pool[used.get(name, 0):]:
                ob.hide_render = True
        c = req["camera"]
        cd = self.cam.data
        m = c["matrix"]
        self.cam.matrix_world = Matrix((m[0:4], m[4:8], m[8:12], m[12:16]))
        cd.clip_start, cd.clip_end = c.get("clip", [0.1, 100000.0])
        cd.sensor_fit = "VERTICAL"                      # KiCad's camera fits the picture's height
        if c.get("ortho"):
            cd.type = "ORTHO"
            cd.ortho_scale = float(c["ortho_scale"])
        else:
            cd.type = "PERSP"
            cd.angle_y = math.radians(float(c["fov_y_deg"]))
        for ob, d in zip(self.suns, (req["light"], c["back"])):
            ob.matrix_world = _aim(Matrix, d)
        w, h = int(req["w"]), int(req["h"])
        sc.render.resolution_x, sc.render.resolution_y = w, h
        tmp = req["png"] + ".blender.png"
        sc.render.filepath = tmp
        t0 = time.time()
        try:
            bpy.ops.render.render(write_still=True)
        except Exception as e:  # noqa: BLE001 - Eevee without a GPU here: Cycles then
            if self.kind != "eevee":
                raise
            self.notes.append("Eevee could not render here (%r): Cycles instead" % e)
            self.engine("cycles")
            bpy.ops.render.render(write_still=True)
        secs = time.time() - t0
        self.paint(tmp, req["png"], w, h)
        return {"ok": True, "seconds": round(secs, 3), "engine": self.kind}

    def forget(self, req):
        bpy = self.bpy
        for name in req.get("names") or []:
            for ob in self.pool.pop(name, []):
                bpy.data.objects.remove(ob, do_unlink=True)
            me = self.meshes.pop(name, None)
            if me is not None:
                bpy.data.meshes.remove(me)
        return {"ok": True}

    def paint(self, src, dst, w, h):
        """The background (KiCad's: a gradient from top to bottom) under the transparent render, saved as dst."""
        import os
        bpy = self.bpy
        img = bpy.data.images.load(src)
        try:
            import numpy as np
            px = np.empty(w * h * 4, dtype=np.float32)
            img.pixels.foreach_get(px)
            px = px.reshape(h, w, 4)
            top = np.array(self.job.get("bg_top", [204, 204, 229]), dtype=np.float32) / 255.0
            bot = np.array(self.job.get("bg_bottom", [102, 102, 127]), dtype=np.float32) / 255.0
            t = np.linspace(0.0, 1.0, h, dtype=np.float32).reshape(h, 1, 1)     # row 0 is the bottom one
            bg = bot.reshape(1, 1, 3) + (top - bot).reshape(1, 1, 3) * t
            a = px[:, :, 3:4]
            px[:, :, :3] = px[:, :, :3] * a + bg * (1.0 - a)
            px[:, :, 3] = 1.0
            img.pixels.foreach_set(px.ravel())
        except ImportError:
            pass
        img.filepath_raw = dst
        img.file_format = "PNG"
        img.save()
        bpy.data.images.remove(img)
        try:
            os.remove(src)
        except OSError:
            pass


def _aim(Matrix, d):
    """A sun shining along -d (its own -Z axis points away from the light's direction d)."""
    x, y, z = d
    n = math.sqrt(x * x + y * y + z * z) or 1.0
    z_ax = (x / n, y / n, z / n)
    up = (0.0, 0.0, 1.0) if abs(z_ax[2]) < 0.95 else (0.0, 1.0, 0.0)
    x_ax = (up[1] * z_ax[2] - up[2] * z_ax[1], up[2] * z_ax[0] - up[0] * z_ax[2], up[0] * z_ax[1] - up[1] * z_ax[0])
    ln = math.sqrt(sum(c * c for c in x_ax)) or 1.0
    x_ax = tuple(c / ln for c in x_ax)
    y_ax = (z_ax[1] * x_ax[2] - z_ax[2] * x_ax[1], z_ax[2] * x_ax[0] - z_ax[0] * x_ax[2],
            z_ax[0] * x_ax[1] - z_ax[1] * x_ax[0])
    return Matrix(((x_ax[0], y_ax[0], z_ax[0], 0.0), (x_ax[1], y_ax[1], z_ax[1], 0.0),
                   (x_ax[2], y_ax[2], z_ax[2], 0.0), (0.0, 0.0, 0.0, 1.0)))


def main():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    with open(argv[0], encoding="utf-8") as fh:
        job = json.load(fh)
    try:
        import bpy
        stage = Stage(job)
        say({"ok": True, "ready": True, "version": bpy.app.version_string, "engine": stage.kind})
    except Exception as e:  # noqa: BLE001
        say({"ok": False, "error": "Blender could not set up the scene: %r" % e})
        return
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
            op = req.get("op")
            if op == "quit":
                say({"ok": True, "bye": True})
                break
            ans = stage.add_mesh(req) if op == "mesh" else stage.frame(req) if op == "frame" else \
                stage.forget(req) if op == "forget" else {"ok": False, "error": "unknown request %r" % op}
        except Exception as e:  # noqa: BLE001 - one bad picture: say so, keep going
            ans = {"ok": False, "error": repr(e)}
        if stage.notes:
            ans["notes"], stage.notes = stage.notes, []
        say(ans)


if __name__ == "__main__":
    main()
