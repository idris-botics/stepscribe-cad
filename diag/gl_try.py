"""Can a renderer draw off screen on this machine: on the main thread, on a worker thread, thirty times over?

    python gl_try.py <backend>          runs each case in its own process, so a crash in one does not hide the others
    python gl_try.py <backend> <case>   case: main | thread | repeat
"""

import subprocess
import sys
import threading
import time

import numpy as np

W, H = 1600, 1200


def torus(nu=200, nv=100):
    u = np.linspace(0, 2 * np.pi, nu, endpoint=False)
    v = np.linspace(0, 2 * np.pi, nv, endpoint=False)
    uu, vv = np.meshgrid(u, v, indexing="ij")
    pts = np.stack([(0.6 + 0.2 * np.cos(vv)) * np.cos(uu), (0.6 + 0.2 * np.cos(vv)) * np.sin(uu), 0.2 * np.sin(vv)], -1)
    idx = np.arange(nu * nv).reshape(nu, nv)
    a, b = idx, np.roll(idx, -1, 0)
    c, d = np.roll(b, -1, 1), np.roll(a, -1, 1)
    faces = np.concatenate([np.stack([a, b, c], -1).reshape(-1, 3), np.stack([a, c, d], -1).reshape(-1, 3)])
    return pts.reshape(-1, 3).astype("f4"), faces.astype("i4")


def pyrender_like(module):
    def make():
        import importlib

        import trimesh

        lib = importlib.import_module(module)
        pts, faces = torus()

        def draw():
            scene = lib.Scene()
            scene.add(lib.Mesh.from_trimesh(trimesh.Trimesh(pts, faces, process=False), smooth=False))
            pose = np.eye(4)
            pose[2, 3] = 2.5
            scene.add(lib.PerspectiveCamera(yfov=1.0), pose=pose)
            scene.add(lib.DirectionalLight(intensity=3), pose=pose)
            r = lib.OffscreenRenderer(W, H)
            try:
                _, depth = r.render(scene)
                return int((depth > 0).sum())
            finally:
                r.delete()

        return draw

    return make


def moderngl_backend():
    import moderngl

    pts, faces = torus()

    def draw():
        ctx = moderngl.create_standalone_context(require=330)
        try:
            prog = ctx.program(
                vertex_shader="#version 330\nin vec3 p; void main(){ gl_Position = vec4(p.x, p.y*1.333, p.z, 1.0); }",
                fragment_shader="#version 330\nout vec4 c; void main(){ c = vec4(0.1, 0.4, 0.7, 1.0); }",
            )
            vbo, ibo = ctx.buffer(pts.tobytes()), ctx.buffer(faces.tobytes())
            vao = ctx.vertex_array(prog, [(vbo, "3f", "p")], ibo)
            fbo = ctx.simple_framebuffer((W, H), components=4)
            fbo.use()
            ctx.clear(1, 1, 1, 1)
            vao.render()
            img = np.frombuffer(fbo.read(components=3), np.uint8).reshape(H, W, 3)
            covered = int((img != 255).any(axis=2).sum())
            for thing in (vao, vbo, ibo, fbo, prog):
                thing.release()
            return covered
        finally:
            ctx.release()

    return draw


def pygfx_backend():
    import pygfx as gfx
    from rendercanvas.offscreen import RenderCanvas

    pts, faces = torus()

    def draw():
        canvas = RenderCanvas(size=(W, H), pixel_ratio=1)
        renderer = gfx.WgpuRenderer(canvas)
        scene = gfx.Scene()
        scene.add(gfx.Mesh(gfx.Geometry(positions=pts, indices=faces), gfx.MeshBasicMaterial(color="#1a66b3")))
        camera = gfx.OrthographicCamera(2.2, 1.65)
        canvas.request_draw(lambda: renderer.render(scene, camera))
        img = np.asarray(canvas.draw())
        canvas.close()
        return f"image {img.shape}, {int((img[..., 3] > 0).sum())} pixels with alpha"

    return draw


BACKENDS = {"pyrender": pyrender_like("pyrender"), "pyribbit": pyrender_like("pyribbit"),
            "moderngl": moderngl_backend, "pygfx": pygfx_backend}


def case(backend, which):
    import psutil

    draw = BACKENDS[backend]()
    if which == "thread":
        box = {}

        def work():
            try:
                box["got"] = draw()
            except BaseException as exc:  # noqa: BLE001 - the failure is the finding
                box["error"] = f"{type(exc).__name__}: {str(exc)[:150]}"

        t = threading.Thread(target=work)
        t.start()
        t.join(90)
        print(box.get("error") or box.get("got", "no answer within 90 s"))
        sys.exit(0 if "got" in box else 1)
    start = time.perf_counter()
    got = draw()
    print(got, f"({1000 * (time.perf_counter() - start):.0f} ms first)")
    if which == "repeat":
        me = psutil.Process()

        def held():
            if sys.platform == "darwin":
                import ctypes
                import struct

                buf = ctypes.create_string_buffer(1024)
                ctypes.CDLL("/usr/lib/libSystem.B.dylib").proc_pid_rusage(me.pid, 2, buf)
                return struct.unpack_from("<Q", buf, 72)[0] / 2**20
            return me.memory_info().rss / 2**20

        before = held()
        start = time.perf_counter()
        for _ in range(30):
            draw()
        print(f"30 more drawings: {1000 * (time.perf_counter() - start) / 30:.0f} ms each, memory grew {held() - before:.0f} MB")


def main():
    backend = sys.argv[1]
    if len(sys.argv) > 2:
        return case(backend, sys.argv[2])
    for which in ("main", "thread", "repeat"):
        try:
            done = subprocess.run([sys.executable, __file__, backend, which], capture_output=True, text=True, timeout=200)
        except subprocess.TimeoutExpired:
            print(f"{backend:9s} {which:6s}: TIMEOUT after 200 s", flush=True)
            continue
        said = " | ".join(done.stdout.strip().splitlines()[-2:])
        errors = [ln for ln in done.stderr.strip().splitlines() if ln.strip()]
        tail = "" if done.returncode == 0 else f"  [exit {done.returncode}] {' / '.join(errors[-2:])[:220]}"
        print(f"{backend:9s} {which:6s}: {said}{tail}", flush=True)


if __name__ == "__main__":
    main()
